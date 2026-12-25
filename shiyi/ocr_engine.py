"""高性能本地 OCR 推理引擎（GPU CUDA 静态分桶 + GPU ArgMax 零冗余传输 + CPU 线程优化回退）

核心推理端优化：
  1. 自动发现本地 CUDA 12 / cuDNN 9 DLL，优先启用 ONNX Runtime CUDAExecutionProvider
  2. 识别网络按宽度分桶 (320/640/1280/2048/2560) 并固定静态 batch 形状，
     彻底消除 ORT CUDA 单槽 cuDNN 计划缓存抖动（单帧识别耗时从 ~2.0s 降至 ~0.2s）
  3. 优先加载带图内 ArgMax/ReduceMax 的 ch_PP-OCRv4_rec_argmax.onnx，
     将 GPU→CPU 回传量从 ~235MB 降至 <0.1MB
  4. 检测端改用 limit_type='max' + 纯 float32 归一化（避免小选区被强制放大 10-20 倍像素，
     并消除 numpy float64 隐式提升开销），跳过无用方向分类器 cls
  5. 水平框直接切片裁剪（替代逐框 warpPerspective），仅倾斜框回退透视变换
  6. 无 CUDA 环境自动回退至调优 CPUExecutionProvider（锁定 P-core 线程数 + 内存池）
"""

import os
import sys
import glob
import time
import threading
from pathlib import Path

import cv2
import numpy as np

from shiyi.config import DATA_DIR

_DLL_HANDLES = []
_DLL_REGISTERED = False

# GPU 静态分桶配置：固定 (batch_size, 3, 48, bucket_w) 保证 100% 命中 cuDNN 计划缓存
_GPU_BUCKETS = (320, 640, 1280, 2048, 2560)
_GPU_BUCKET_BS = {320: 16, 640: 8, 1280: 4, 2048: 4, 2560: 2}
_WARMUP_BUCKETS = (320, 640, 1280)


def _register_cuda_dll_dirs():
    """在创建 CUDA Session 前注册本地 CUDA / cuDNN 9 DLL 搜索路径。"""
    global _DLL_REGISTERED
    if _DLL_REGISTERED or os.name != 'nt':
        return
    _DLL_REGISTERED = True

    candidates = []
    # 1. 项目自带或当前 Python 环境标准 nvidia/* pip 包路径
    candidates.append(os.path.join(DATA_DIR, 'cuda'))
    site_pkgs = os.path.join(sys.prefix, 'Lib', 'site-packages')
    for sub in ('nvidia\\cudnn\\bin', 'nvidia\\cuda_runtime\\bin', 'nvidia\\cublas\\bin'):
        candidates.append(os.path.join(site_pkgs, sub))

    # 2. 系统已安装的 CUDA Toolkit（优先 CUDA_PATH 与最新的 v12.*）
    cuda_env = os.environ.get('CUDA_PATH')
    if cuda_env:
        candidates.append(os.path.join(cuda_env, 'bin'))
    toolkit_glob = sorted(
        glob.glob(r'C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.*\bin'),
        reverse=True,
    )
    candidates.extend(toolkit_glob)

    # 3. 若以上路径均未包含 cudnn64_9.dll，尝试复用同 conda 根目录下的现成 cuDNN 9 DLL
    has_cudnn9 = any(os.path.isfile(os.path.join(d, 'cudnn64_9.dll')) for d in candidates)
    if not has_cudnn9:
        conda_envs = os.path.join(sys.prefix, 'envs')
        if os.path.isdir(conda_envs):
            for pattern in (
                os.path.join(conda_envs, '*', 'Lib', 'site-packages', 'nvidia', 'cudnn', 'bin'),
                os.path.join(conda_envs, '*', 'Lib', 'site-packages', 'torch', 'lib'),
            ):
                for d in sorted(glob.glob(pattern)):
                    if os.path.isfile(os.path.join(d, 'cudnn64_9.dll')):
                        candidates.append(d)
                        has_cudnn9 = True
                        break
                if has_cudnn9:
                    break

    cur_path = os.environ.get('PATH', '')
    added = []
    for d in candidates:
        if not d or not os.path.isdir(d):
            continue
        norm = os.path.normpath(d)
        if norm in added:
            continue
        added.append(norm)
        try:
            _DLL_HANDLES.append(os.add_dll_directory(norm))
        except Exception:
            pass
        if norm.lower() not in cur_path.lower():
            cur_path = norm + os.pathsep + cur_path
    os.environ['PATH'] = cur_path

    try:
        import onnxruntime as ort
        if hasattr(ort, 'preload_dlls'):
            ort.preload_dlls(cuda=True, cudnn=True)
    except Exception:
        pass


def _find_ocr_models():
    """定位检测模型与识别模型路径（优先使用图内 ArgMax 优化版识别模型）。"""
    import rapidocr_onnxruntime
    rapid_models = Path(rapidocr_onnxruntime.__file__).resolve().parent / 'models'
    det_path = str(rapid_models / 'ch_PP-OCRv4_det_infer.onnx')
    opt_rec = os.path.join(DATA_DIR, 'models', 'ch_PP-OCRv4_rec_argmax.onnx')
    rec_path = opt_rec if os.path.isfile(opt_rec) else str(rapid_models / 'ch_PP-OCRv4_rec_infer.onnx')
    return det_path, rec_path


def _order_points_clockwise(pts):
    x_sorted = pts[np.argsort(pts[:, 0]), :]
    left_most = x_sorted[:2, :]
    right_most = x_sorted[2:, :]
    tl, bl = left_most[np.argsort(left_most[:, 1]), :]
    tr, br = right_most[np.argsort(right_most[:, 1]), :]
    return np.array([tl, tr, br, bl], dtype=np.float32)


def _sorted_boxes(dt_boxes):
    n = len(dt_boxes)
    if n <= 1:
        return list(dt_boxes)
    boxes = sorted(dt_boxes, key=lambda x: (x[0][1], x[0][0]))
    for i in range(n - 1):
        for j in range(i, -1, -1):
            if abs(boxes[j + 1][0][1] - boxes[j][0][1]) < 10 and boxes[j + 1][0][0] < boxes[j][0][0]:
                boxes[j], boxes[j + 1] = boxes[j + 1], boxes[j]
            else:
                break
    return boxes


class FastOCREngine:
    """兼容 RapidOCR.__call__ 接口的高速本地 OCR 引擎。"""

    def __init__(self, prefer_gpu=True):
        self._lock = threading.Lock()
        self.det_path, self.rec_path = _find_ocr_models()
        self.backend = 'cpu'
        self._cuda_opts = None
        self._rec_buckets = {}
        self._cpu_rec_sess = None
        self._warmed = False

        if prefer_gpu:
            _register_cuda_dll_dirs()

        import onnxruntime as ort
        self._ort = ort

        self._det_sess = self._create_session(self.det_path, prefer_gpu=prefer_gpu)
        self.backend = 'cuda' if 'CUDAExecutionProvider' in self._det_sess.get_providers() else 'cpu'
        self._det_in_name = self._det_sess.get_inputs()[0].name

        # 初始化首个识别会话并读取内置词表与输出模式
        if self.backend == 'cuda':
            first_rec = self._get_gpu_rec_session(_GPU_BUCKETS[0])
        else:
            first_rec = self._create_session(self.rec_path, prefer_gpu=False)
            self._cpu_rec_sess = first_rec

        self._rec_in_name = first_rec.get_inputs()[0].name
        self._rec_fused_argmax = len(first_rec.get_outputs()) >= 2

        from rapidocr_onnxruntime.ch_ppocr_det.utils import DBPostProcess
        from rapidocr_onnxruntime.ch_ppocr_rec.utils import CTCLabelDecode

        meta = first_rec.get_modelmeta().custom_metadata_map
        char_list = meta['character'].splitlines() if 'character' in meta else None
        self._ctc = CTCLabelDecode(character=char_list)
        self._post = DBPostProcess(
            thresh=0.3,
            box_thresh=0.55,
            max_candidates=1000,
            unclip_ratio=1.5,
            use_dilation=True,
            score_mode='fast',
        )
        print(f'[OCR] FastOCREngine 就绪: backend={self.backend}, fused_argmax={self._rec_fused_argmax}')

    def _create_session(self, model_path, prefer_gpu=True):
        ort = self._ort
        so = ort.SessionOptions()
        so.log_severity_level = 4
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

        avail = ort.get_available_providers()
        if prefer_gpu and 'CUDAExecutionProvider' in avail:
            cuda_opts = {
                'device_id': 0,
                'arena_extend_strategy': 'kSameAsRequested',
                'gpu_mem_limit': 1536 * 1024 * 1024,
                'cudnn_conv_algo_search': 'HEURISTIC',
                'do_copy_in_default_stream': True,
            }
            try:
                sess = ort.InferenceSession(
                    model_path,
                    sess_options=so,
                    providers=[('CUDAExecutionProvider', cuda_opts), 'CPUExecutionProvider'],
                )
                if 'CUDAExecutionProvider' in sess.get_providers():
                    return sess
            except Exception as e:
                print(f'[OCR] CUDA 初始化回退到 CPU: {e}')

        # CPU 调优回退：锁定合理物理核数，避免 20 线程混合核同步抖动
        so_cpu = ort.SessionOptions()
        so_cpu.log_severity_level = 4
        so_cpu.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        so_cpu.enable_cpu_mem_arena = True
        so_cpu.intra_op_num_threads = min(8, max(4, (os.cpu_count() or 8) // 2))
        so_cpu.inter_op_num_threads = 1
        so_cpu.add_session_config_entry('session.intra_op.allow_spinning', '0')
        return ort.InferenceSession(model_path, sess_options=so_cpu, providers=['CPUExecutionProvider'])

    def _get_gpu_rec_session(self, bucket_w):
        sess = self._rec_buckets.get(bucket_w)
        if sess is None:
            sess = self._create_session(self.rec_path, prefer_gpu=True)
            self._rec_buckets[bucket_w] = sess
        return sess

    def warmup(self):
        """后台预热检测网络与常用识别分桶，消除首次截图冷启动延迟。"""
        with self._lock:
            if self._warmed:
                return
            try:
                self._det_sess.run(None, {self._det_in_name: np.zeros((1, 3, 640, 960), dtype=np.float32)})
                if self.backend == 'cuda':
                    for bw in _WARMUP_BUCKETS:
                        sess = self._get_gpu_rec_session(bw)
                        bs = _GPU_BUCKET_BS[bw]
                        sess.run(None, {self._rec_in_name: np.zeros((bs, 3, 48, bw), dtype=np.float32)})
                else:
                    self._cpu_rec_sess.run(None, {self._rec_in_name: np.zeros((2, 3, 48, 320), dtype=np.float32)})
            except Exception as e:
                print(f'[OCR] 预热异常: {e}')
            self._warmed = True

    def _preprocess_det(self, img, limit_side_len=1280):
        h, w = img.shape[:2]
        pad_top = 0
        work = img
        # 极窄单行选区加对称边缘留白，确保检测网络不漏检
        if h <= 36 or (w / max(1, h) > 8.0 and h < 80):
            target_h = max(int(w / 8.0), 48)
            pad_top = max(12, (target_h - h) // 2)
            work = cv2.copyMakeBorder(img, pad_top, pad_top, 0, 0, cv2.BORDER_REPLICATE)
            h, w = work.shape[:2]

        ratio = min(1.0, float(limit_side_len) / max(h, w)) if max(h, w) > limit_side_len else 1.0
        rh = max(32, int(round(h * ratio / 32.0) * 32))
        rw = max(32, int(round(w * ratio / 32.0) * 32))
        resized = cv2.resize(work, (rw, rh), interpolation=cv2.INTER_AREA if ratio < 1.0 else cv2.INTER_LINEAR)
        # 纯 float32 归一化，避免 RapidOCR 默认 float64 隐式提升开销
        inp = resized.astype(np.float32)
        inp *= (1.0 / 127.5)
        inp -= 1.0
        inp = np.ascontiguousarray(inp.transpose(2, 0, 1))[np.newaxis, ...]
        return inp, work, pad_top

    @staticmethod
    def _extract_crops(work_img, boxes):
        h, w = work_img.shape[:2]
        crops = []
        valid_boxes = []
        for box in boxes:
            b = _order_points_clockwise(box.astype(np.float32))
            b[:, 0] = np.clip(b[:, 0], 0, w - 1)
            b[:, 1] = np.clip(b[:, 1], 0, h - 1)
            bw = int(max(np.linalg.norm(b[0] - b[1]), np.linalg.norm(b[2] - b[3])))
            bh = int(max(np.linalg.norm(b[0] - b[3]), np.linalg.norm(b[1] - b[2])))
            if bw <= 3 or bh <= 3:
                continue
            skew = max(
                abs(b[0, 1] - b[1, 1]), abs(b[2, 1] - b[3, 1]),
                abs(b[0, 0] - b[3, 0]), abs(b[1, 0] - b[2, 0]),
            )
            if skew <= 3.0:
                x1, y1 = max(0, int(np.floor(b[:, 0].min()))), max(0, int(np.floor(b[:, 1].min())))
                x2, y2 = min(w, int(np.ceil(b[:, 0].max()))), min(h, int(np.ceil(b[:, 1].max())))
                if x2 - x1 <= 3 or y2 - y1 <= 3:
                    continue
                crop = work_img[y1:y2, x1:x2]
            else:
                pts_std = np.array([[0, 0], [bw, 0], [bw, bh], [0, bh]], dtype=np.float32)
                M = cv2.getPerspectiveTransform(b, pts_std)
                crop = cv2.warpPerspective(
                    work_img, M, (bw, bh),
                    borderMode=cv2.BORDER_REPLICATE, flags=cv2.INTER_CUBIC,
                )
            if crop.shape[0] * 1.0 / max(1, crop.shape[1]) >= 1.5:
                crop = np.rot90(crop)
            crops.append(crop)
            valid_boxes.append(b)
        return valid_boxes, crops

    def _decode_outputs(self, outputs, valid_count):
        if self._rec_fused_argmax:
            idxs = outputs[0][:valid_count]
            probs = outputs[1][:valid_count]
            return self._ctc.decode(idxs, probs, is_remove_duplicate=True)
        return self._ctc(outputs[0][:valid_count])

    def _run_rec_gpu(self, crops):
        by_bucket = {bw: [] for bw in _GPU_BUCKETS}
        for idx, c in enumerate(crops):
            ch, cw = c.shape[:2]
            rw = max(1, int(np.ceil(48.0 * cw / max(1, ch))))
            bw = next((b for b in _GPU_BUCKETS if rw <= b), _GPU_BUCKETS[-1])
            by_bucket[bw].append((idx, c, min(bw, rw)))

        results = [('', 0.0)] * len(crops)
        for bw, items in by_bucket.items():
            if not items:
                continue
            sess = self._get_gpu_rec_session(bw)
            bs = _GPU_BUCKET_BS[bw]
            for beg in range(0, len(items), bs):
                chunk = items[beg:beg + bs]
                # 严格保持 (bs, 3, 48, bw) 静态形状，且右侧填充严格为 0.0
                batch = np.zeros((bs, 3, 48, bw), dtype=np.float32)
                for bi, (_, c, rw) in enumerate(chunk):
                    rc = cv2.resize(c, (rw, 48), interpolation=cv2.INTER_LINEAR).astype(np.float32)
                    rc *= (1.0 / 127.5)
                    rc -= 1.0
                    batch[bi, :, :, :rw] = rc.transpose(2, 0, 1)
                outs = sess.run(None, {self._rec_in_name: batch})
                for (orig_idx, _, _), dec in zip(chunk, self._decode_outputs(outs, len(chunk))):
                    results[orig_idx] = dec
        return results

    def _run_rec_cpu(self, crops):
        n = len(crops)
        whs = [c.shape[1] / float(max(1, c.shape[0])) for c in crops]
        order = np.argsort(np.array(whs))
        results = [('', 0.0)] * n
        bs = 6
        for beg in range(0, n, bs):
            end = min(n, beg + bs)
            max_wh = max(320.0 / 48.0, max(whs[order[i]] for i in range(beg, end)))
            img_w = int(48 * max_wh)
            batch = np.zeros((end - beg, 3, 48, img_w), dtype=np.float32)
            for bi, idx in enumerate(order[beg:end]):
                c = crops[idx]
                rw = min(img_w, max(1, int(np.ceil(48.0 * whs[idx]))))
                rc = cv2.resize(c, (rw, 48), interpolation=cv2.INTER_LINEAR).astype(np.float32)
                rc *= (1.0 / 127.5)
                rc -= 1.0
                batch[bi, :, :, :rw] = rc.transpose(2, 0, 1)
            outs = self._cpu_rec_sess.run(None, {self._rec_in_name: batch})
            for rno, dec in enumerate(self._decode_outputs(outs, end - beg)):
                results[order[beg + rno]] = dec
        return results

    def __call__(self, img, **kwargs):
        if img is None:
            return None, None
        if isinstance(img, (str, Path)):
            img = cv2.imread(str(img))
            if img is None:
                return None, None
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        elif img.shape[2] == 4:
            img = img[:, :, :3]

        box_thresh = float(kwargs.get('box_thresh', 0.55))
        unclip_ratio = float(kwargs.get('unclip_ratio', 1.5))
        text_score = float(kwargs.get('text_score', 0.50))
        limit_side_len = int(kwargs.get('limit_side_len', 1280))

        with self._lock:
            t0 = time.perf_counter()
            self._post.box_thresh = box_thresh
            self._post.unclip_ratio = unclip_ratio

            raw_h, raw_w = img.shape[:2]
            inp, work, pad_top = self._preprocess_det(img, limit_side_len=limit_side_len)
            pred = self._det_sess.run(None, {self._det_in_name: inp})[0]
            dt_boxes, _ = self._post(pred, work.shape[:2])
            det_elapse = time.perf_counter() - t0
            if dt_boxes is None or len(dt_boxes) == 0:
                return None, None

            valid_boxes, crops = self._extract_crops(work, dt_boxes)
            if not crops:
                return None, None

            # 按阅读顺序排序后再识别
            paired = sorted(
                zip(valid_boxes, crops),
                key=lambda x: (x[0][0][1], x[0][0][0]),
            )
            valid_boxes = [p[0] for p in paired]
            crops = [p[1] for p in paired]
            # 行内同行从左到右微调排序
            for i in range(len(valid_boxes) - 1):
                for j in range(i, -1, -1):
                    if (abs(valid_boxes[j + 1][0][1] - valid_boxes[j][0][1]) < 10
                            and valid_boxes[j + 1][0][0] < valid_boxes[j][0][0]):
                        valid_boxes[j], valid_boxes[j + 1] = valid_boxes[j + 1], valid_boxes[j]
                        crops[j], crops[j + 1] = crops[j + 1], crops[j]
                    else:
                        break

            t1 = time.perf_counter()
            rec_res = self._run_rec_gpu(crops) if self.backend == 'cuda' else self._run_rec_cpu(crops)
            rec_elapse = time.perf_counter() - t1

            ocr_res = []
            for b, (text, score) in zip(valid_boxes, rec_res):
                if float(score) < text_score:
                    continue
                if pad_top:
                    b = b.copy()
                    b[:, 1] = np.clip(b[:, 1] - pad_top, 0, raw_h - 1)
                ocr_res.append([b.tolist(), text, float(score)])
            if not ocr_res:
                return None, None
            return ocr_res, [det_elapse, 0.0, rec_elapse]
