"""后台翻译工作线程 - GPU DirectML 加速 OCR"""

import time
import hashlib
import re
import numpy as np
from concurrent.futures import as_completed

from PySide6.QtCore import QThread, Signal

from shiyi.translation import translate_one, is_target_language, translate_pool
from shiyi.capture import (
    get_window_rect, capture_fullscreen, capture_region,
    get_dpi_scale, logical_to_physical_rect,
)
from shiyi.config import config
from shiyi.state import TranslationState

# 全局翻译状态实例（封装原模块级全局变量）
_state = TranslationState()

# 黄金级引擎
try:
    from shiyi.dxgi_capture import (
        is_available as _dxgi_available,
        capture_fullscreen_dxgi,
        capture_region_dxgi,
        compute_dirty_rects,
        merge_nearby_rects,
        warmup as _dxgi_warmup,
    )
    _HAS_DXGI = _dxgi_available()
except ImportError:
    _HAS_DXGI = False

try:
    from shiyi.translate_cache import get_batch as _cache_get_batch
    from shiyi.translate_cache import put_batch as _cache_put_batch
    from shiyi.translate_cache import clear as _cache_clear
    _HAS_CACHE = True
except ImportError:
    _HAS_CACHE = False

try:
    from shiyi.ocr_advanced import multi_scale_ocr, temporal_filter, reset_temporal_filter
    _HAS_ADV_OCR = True
except ImportError:
    _HAS_ADV_OCR = False

# 语言字符判定（反向过滤）
_re_chinese = re.compile(r'[\u4E00-\u9FFF]')
_re_english = re.compile(r'[a-zA-Z]')
_re_japanese = re.compile(r'[\u3040-\u309F\u30A0-\u30FF]')
_re_korean = re.compile(r'[\uAC00-\uD7AF\u1100-\u11FF]')


def _count_lang_chars(text, lang):
    if lang == 'zh-CN':
        return len(_re_chinese.findall(text))
    elif lang == 'en':
        return len(_re_english.findall(text))
    elif lang == 'ja':
        return len(_re_japanese.findall(text))
    elif lang == 'ko':
        return len(_re_korean.findall(text))
    return len(text)


_MATH_FUNCS = frozenset({
    'sin', 'cos', 'tan', 'cot', 'sec', 'csc',
    'arcsin', 'arccos', 'arctan', 'asin', 'acos', 'atan',
    'sinh', 'cosh', 'tanh', 'log', 'ln', 'lg', 'exp',
    'lim', 'sup', 'inf', 'det', 'dim', 'gcd', 'lcm', 'mod', 'sqrt',
    'argmax', 'argmin', 'sgn', 'erf', 'deg', 'rad',
})
_COMMON_2CHAR_WORDS = frozenset({
    'ok', 'no', 'on', 'go', 'up', 'in', 'to', 'by', 'or', 'of', 'at', 'as',
    'is', 'it', 'if', 'do', 'be', 'we', 'us', 'my', 'me', 'an', 'so', 'hi',
    'hd', 'sd', 'tv', 'ai', 'ui', 'ux', 'pc', 'os', 'id', 'ip', 'io', 'qa',
    'hr', 'pr', 'ad', 'uk', 'cn', 'jp', 'kr', 'eu', 'gb', 'mb', 'kb',
})
_re_math_unicode = re.compile(r'[√∫∬∮∑∏∂∇∞≈≤≥≠≪≫∝±÷×²³⁴⁵⁶⁷⁸⁹⁰¹⁻⁺α-ωΑ-Ωℏ]')


def _is_math_expression(t):
    """判断是否为数学/物理公式片段（如 a = h/p、= arcsin、hc、a√E2+2mec2E、av 2mE），避免误翻译并覆盖公式。"""
    if not t or _re_chinese.search(t):
        return False
    words = re.findall(r'[a-zA-Z]+', t)
    prose_words = [w for w in words if len(w) >= 4 and w.lower() not in _MATH_FUNCS]
    # 含 2 个及以上常规英文词属于正文句子，不按公式过滤
    if len(prose_words) >= 2:
        return False

    # 1. 含数学专用符号或希腊字母（√ ∫ ∑ ≈ ≤ ≥ ≪ α-ω λ θ 等）
    if _re_math_unicode.search(t):
        return True
    # 2. 含等号的简短代数方程（如 a = h/p, t = arcsin, = arcsin, E = mc2）
    if '=' in t and len(prose_words) == 0:
        return True
    # 3. 纯数学函数表达式（如 arcsin, sin x, cos(t), ln x）
    if words and any(w.lower() in _MATH_FUNCS for w in words) and all(
        len(w) <= 2 or w.lower() in _MATH_FUNCS for w in words
    ):
        return True
    # 4. 紧凑代数/物理项：含 +/^/* 运算，或数字与字母紧连（如 avE2+2mec2E, av 2mE, 2m0c2Ek）且无普通英文词
    if len(prose_words) == 0 and len(t) <= 36:
        if any(op in t for op in ('+', '^', '*')) and re.search(r'[a-zA-Z]', t):
            return True
        if re.match(r'^[a-zA-Z0-9_()^]{1,6}\s*/\s*[a-zA-Z0-9_()^]{1,6}$', t):
            parts = [p.strip('()^') for p in t.split('/', 1)]
            if all(len(p) <= 2 or any(ch.isdigit() for ch in p) for p in parts):
                return True
        if re.search(r'(?:\d[a-zA-Z]|[a-zA-Z]\d)', t) and not re.search(r'[a-z]{3,}', t):
            return True
    # 5. 两字母非英语常用词（如 hc, mv, dx, dt, av, mc）多为物理/数学乘积变量
    if len(t) == 2 and t.isascii() and t.isalpha() and t.lower() not in _COMMON_2CHAR_WORDS:
        return True
    return False


def _is_url_or_meaningless(text):
    """判断是否为 URL、路径、代码片段等无需翻译的内容"""
    if not text:
        return True
    t = text.strip()
    if not t:
        return True
    # URL（http/https/ftp/www）
    if re.match(r'^(https?|ftp|file)://', t, re.IGNORECASE):
        return True
    if re.match(r'^www\.', t, re.IGNORECASE):
        return True
    # 域名（如 example.com / sub.example.co.jp）
    if re.match(r'^[\w-]+(\.[\w-]+)+\w$', t) and '.' in t:
        return True
    # 文件路径（含 / 或 \ 且有扩展名）
    if re.search(r'[\w]+\.[a-z]{2,4}$', t) and ('/' in t or '\\' in t):
        return True
    # 纯邮箱
    if re.match(r'^[\w.+-]+@[\w-]+\.[\w.-]+$', t):
        return True
    # 纯代码符号（如 ===, ---, ###, >>>, 代码片段）
    if re.match(r'^[=\-#*<>{}()\[\]|/\\~`!@#$%^&+]{2,}$', t):
        return True
    # 纯数字 + 特殊符号（如版本号 1.2.3, 时间 12:30, 电话）
    if re.match(r'^[\d\.\-:/\s]+$', t) and not re.search(r'[a-zA-Z\u4e00-\u9fff]', t):
        return True
    # 纯单个字符或极短无意义符号
    if len(t) == 1 and not (t.isalpha() or '\u4e00' <= t <= '\u9fff'):
        return True
    # 下划线连接的代码标识符（如 user_name, api_key）
    if '_' in t and re.match(r'^[a-zA-Z][a-zA-Z0-9_]*$', t) and len(t) > 3:
        return True
    # 含多个选项参数的命令行指令（如 ffmpeg -i in.mov -c:v libx265 ...）
    if len(re.findall(r'(?:^|\s)-[a-zA-Z][a-zA-Z0-9:_-]*(?=\s|$)', t)) >= 2:
        return True
    # 简单代码赋值语句（如 spam = 1, text = "# ..."）
    if re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*\s*=\s*[\d\'"#\[\{(]', t):
        return True
    # 数学/物理公式片段（避免把公式误翻为"反正弦"或用纯文本遮盖 LaTeX 排版）
    if _is_math_expression(t):
        return True
    return False


def _should_translate(text, src_lang, dest_lang):
    if not text or not text.strip():
        return False

    stripped = text.strip()
    total = len(stripped)
    if total < 2:
        return False

    # 过滤 URL、路径、代码、纯符号等无意义内容（可关闭）
    if config.get('filter_url_meaningless', True) and _is_url_or_meaningless(stripped):
        return False

    # 自动检测模式：翻译所有非目标语言的文本
    if src_lang == 'auto':
        dest_count = _count_lang_chars(stripped, dest_lang)
        if dest_count > 0 and dest_count >= max(1, total * 0.3):
            return False  # 主要是目标语言，不翻译
        return True

    src_count = _count_lang_chars(stripped, src_lang)
    dest_count = _count_lang_chars(stripped, dest_lang)

    # 如果文本主要是目标语言，不翻译
    if dest_count > 0 and dest_count >= max(1, src_count):
        return False

    # 如果文本不包含源语言字符，也不包含目标语言字符，保留（可能是特殊文本）
    if src_count == 0 and dest_count == 0:
        return True

    if total > 0:
        src_ratio = src_count / total
        if src_ratio < 0.2 and src_count < 2:
            return False

    return is_target_language(text, src_lang)


def _texts_hash(texts):
    return hashlib.md5('|'.join(sorted(texts)).encode('utf-8')).hexdigest()


def _texts_similarity(texts1, texts2):
    """计算两个文本列表的相似度（0-1），基于相同文本占比

    用于避免 OCR 微小差异（标点、空格、多/少字符）触发翻译刷新。
    返回交集大小 / 较大集合大小。
    """
    if not texts1 and not texts2:
        return 1.0
    if not texts1 or not texts2:
        return 0.0
    set1 = set(texts1)
    set2 = set(texts2)
    same = len(set1 & set2)
    return same / max(len(set1), len(set2))


def reset_dedup_state():
    """重置文本去重状态，在停止翻译时调用，避免下次启动误判"""
    _state.reset()
    if _HAS_ADV_OCR:
        reset_temporal_filter()


def _merge_lines_into_paragraphs(boxes_texts):
    """将相邻多行文本合并为段落 - 自适应相对行距

    核心改进：用相对行距（line_gap / line_height）替代绝对像素阈值，
    适应不同字号场景（小字行距 8px vs 大字行距 30px）。

    合并条件（全部基于相对比值）：
      - 同列判定：x 重叠 ≥ 50%（双方）
      - 相对行距：line_gap / h_avg ∈ [-0.3, 1.2]（段落内行距通常 ≤ 1.2 倍行高）
      - 硬断阈值：line_gap / h_avg > 2.0（绝对段落分隔）
      - 字号差：≤ 40%
      - 左缩进差：≤ 行高 × 1.5（相对）
      - x 重叠二次检查：≥ 45%
      - 句末标点：前一行以 .!?。！？ 结尾且下一行非小写开头 → 断开
    """
    if len(boxes_texts) <= 1:
        return [(boxes_texts[0][0], boxes_texts[0][1], [0])] if boxes_texts else []

    # 计算每行信息
    lines = []
    for idx, (box, text) in enumerate(boxes_texts):
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        x1, y1 = min(xs), min(ys)
        x2, y2 = max(xs), max(ys)
        lines.append({
            'idx': idx,
            'box': box,
            'text': text,
            'x1': x1, 'y1': y1, 'x2': x2, 'y2': y2,
            'h': max(1, y2 - y1),  # 防止除0
            'w': max(1, x2 - x1),
        })

    # ========== 阶段1：按水平位置分区 ==========
    lines_by_x = sorted(lines, key=lambda l: l['x1'])
    n = len(lines_by_x)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        pi, pj = find(i), find(j)
        if pi != pj:
            parent[pi] = pj

    def _x_overlap_ratio(li, lj):
        overlap_x1 = max(li['x1'], lj['x1'])
        overlap_x2 = min(li['x2'], lj['x2'])
        overlap = max(0, overlap_x2 - overlap_x1)
        wi, wj = li['w'], lj['w']
        if wi <= 0 or wj <= 0:
            return 0.0
        return min(overlap / wi, overlap / wj)

    for i in range(n):
        for j in range(i + 1, n):
            li, lj = lines_by_x[i], lines_by_x[j]
            if _x_overlap_ratio(li, lj) >= 0.5:
                union(i, j)

    col_map = {}
    for i in range(n):
        root = find(i)
        col_map.setdefault(root, []).append(lines_by_x[i])
    columns = list(col_map.values())

    # ========== 阶段2：列内垂直合并（相对行距自适应） ==========
    def _text_compatible(t1, t2):
        if not t1 or not t2:
            return True
        def script_type(t):
            if any('\u4e00' <= c <= '\u9fff' for c in t):
                return 'cn'
            if any(c.isalpha() and ord(c) < 128 for c in t):
                return 'en'
            if any(c.isdigit() for c in t):
                return 'num'
            return 'other'
        s1, s2 = script_type(t1), script_type(t2)
        if s1 == 'num' and s2 == 'num':
            return False
        if s1 == 'num' or s2 == 'num':
            num_t = t1 if s1 == 'num' else t2
            return len(num_t.strip()) <= 3
        if s1 != s2:
            shorter = t1 if len(t1) <= len(t2) else t2
            return len(shorter.strip()) <= 2
        return True

    def _ends_with_sentence(text):
        t = text.strip()
        return bool(t) and t[-1] in '.!?。！？；;…—'

    def _starts_lowercase(text):
        t = text.lstrip()
        return bool(t) and 'a' <= t[0] <= 'z'

    result = []
    for col in columns:
        col.sort(key=lambda l: (l['y1'], l['x1']))

        merged = []
        current_group = [col[0]]
        for line in col[1:]:
            prev = current_group[-1]
            h_avg = (prev['h'] + line['h']) / 2
            line_gap = line['y1'] - prev['y2']
            # 相对行距：line_gap / h_avg
            rel_gap = line_gap / h_avg if h_avg > 0 else 999
            size_diff = abs(line['h'] - prev['h']) / max(1, h_avg)
            # 相对左缩进差：indent_diff / h_avg
            indent_diff = abs(line['x1'] - prev['x1'])
            rel_indent = indent_diff / h_avg if h_avg > 0 else 999
            x_overlap = _x_overlap_ratio(prev, line)

            text_ok = _text_compatible(prev['text'], line['text'])
            paragraph_break_by_punct = (
                _ends_with_sentence(prev['text'])
                and not _starts_lowercase(line['text'])
            )

            # 相对行距合并条件（从 config 读取阈值，滑块存整数需转换）
            rel_gap_max = _to_float(config.get('merge_rel_gap', 120), 100, 1.2)
            rel_gap_hard_cut = _to_float(config.get('merge_hard_cut_gap', 200), 100, 2.0)
            rel_indent_max = _to_float(config.get('merge_rel_indent', 150), 100, 1.5)
            size_diff_max = _to_float(config.get('merge_size_diff', 40), 100, 0.4)
            x_overlap_min = _to_float(config.get('merge_x_overlap', 45), 100, 0.45)

            same_paragraph = (
                -0.3 <= rel_gap <= rel_gap_max
                and rel_indent <= rel_indent_max
                and size_diff <= size_diff_max
                and x_overlap >= x_overlap_min
                and text_ok
                and not paragraph_break_by_punct
            )
            # 绝对硬断：行距超过硬断阈值
            if rel_gap > rel_gap_hard_cut:
                same_paragraph = False

            if same_paragraph:
                current_group.append(line)
            else:
                merged.append(current_group)
                current_group = [line]
        if current_group:
            merged.append(current_group)

        # 将合并组转为输出格式
        for group in merged:
            if len(group) == 1:
                l = group[0]
                result.append((l['box'], l['text'], [l['idx']]))
            else:
                x1 = min(l['x1'] for l in group)
                y1 = min(l['y1'] for l in group)
                y2 = max(l['y2'] for l in group)
                x2 = max(l['x2'] for l in group)
                merged_box = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
                parts = []
                for i, l in enumerate(group):
                    t = l['text'].strip()
                    if not t:
                        continue
                    if i == 0:
                        parts.append(t)
                    else:
                        prev_t = parts[-1]
                        if prev_t and t and (prev_t[-1].isalnum() and t[0].isalnum()):
                            parts.append(' ' + t)
                        else:
                            parts.append(t)
                merged_text = ''.join(parts)
                indices = [l['idx'] for l in group]
                result.append((merged_box, merged_text, indices))

    result.sort(key=lambda r: (r[0][0][1], r[0][0][0]))
    return result


def _get_ocr():
    """获取高速本地 OCR 引擎（优先 GPU CUDA 静态分桶，自动回退至调优 CPU）。"""
    if _state.ocr_model is None:
        try:
            from shiyi.ocr_engine import FastOCREngine
            _state.ocr_model = FastOCREngine(prefer_gpu=config.get('ocr_use_gpu', True))
            return _state.ocr_model
        except Exception as e:
            print(f'[OCR] FastOCREngine 初始化失败，回退 RapidOCR: {e}')
        from rapidocr_onnxruntime import RapidOCR
        _state.ocr_model = RapidOCR(
            use_angle_cls=False,
            print_verbose=False,
        )
        model = _state.ocr_model
        try:
            model.use_angle_cls = False
            model.use_cls = False
        except Exception:
            pass
    return _state.ocr_model


def _to_float(val, divisor, default):
    """将 config 中的值转为浮点数

    滑块存整数（如 55 代表 0.55），config.json 可能存小数（0.55）。
    - 若值 > 1：认为是滑块整数，除以 divisor
    - 若值 <= 1：直接使用
    """
    try:
        v = float(val)
    except (TypeError, ValueError):
        return default
    if v > 1:
        return v / divisor
    return v


def _ocr_kwargs(mode='fullscreen'):
    """OCR 参数：从 config 读取，根据模式选择字幕/全屏参数集

    滑块存储为整数（如 55 → 0.55），需做转换。
    """
    if mode in ('region', 'window'):
        return dict(
            box_thresh=_to_float(config.get('ocr_box_thresh_subtitle', 65), 100, 0.65),
            unclip_ratio=_to_float(config.get('ocr_unclip_ratio_subtitle', 15), 10, 1.5),
            text_score=_to_float(config.get('ocr_text_score_subtitle', 50), 100, 0.5),
        )
    return dict(
        box_thresh=_to_float(config.get('ocr_box_thresh', 55), 100, 0.55),
        unclip_ratio=_to_float(config.get('ocr_unclip_ratio', 18), 10, 1.8),
        text_score=_to_float(config.get('ocr_text_score', 45), 100, 0.45),
    )


def _ocr_max_width(mode='fullscreen'):
    """根据模式返回 OCR 最大宽度（从 config 读取）"""
    if mode in ('region', 'window'):
        return int(config.get('ocr_max_width_subtitle', 800))
    return int(config.get('ocr_max_width', 1152))


def sample_box_bg_color(img, box):
    """Sample median RGB background from a 2-3px outer ring around an OCR box."""
    if img is None or box is None or len(img.shape) < 3:
        return None
    h, w = img.shape[:2]
    xs = [p[0] for p in box]
    ys = [p[1] for p in box]
    x1 = max(0, int(np.floor(min(xs))))
    y1 = max(0, int(np.floor(min(ys))))
    x2 = min(w - 1, int(np.ceil(max(xs))))
    y2 = min(h - 1, int(np.ceil(max(ys))))
    if x2 <= x1 or y2 <= y1:
        return None

    strips = []
    # Sample 1-3px outside each edge (clamped to image bounds)
    if y1 > 0:
        strips.append(img[max(0, y1 - 3):y1, max(0, x1 - 2):min(w, x2 + 3), :3].reshape(-1, 3))
    if y2 + 1 < h:
        strips.append(img[y2 + 1:min(h, y2 + 4), max(0, x1 - 2):min(w, x2 + 3), :3].reshape(-1, 3))
    if x1 > 0:
        strips.append(img[y1:y2 + 1, max(0, x1 - 3):x1, :3].reshape(-1, 3))
    if x2 + 1 < w:
        strips.append(img[y1:y2 + 1, x2 + 1:min(w, x2 + 4), :3].reshape(-1, 3))

    samples = [s for s in strips if s.size > 0]
    if samples:
        ring = np.concatenate(samples, axis=0)
    else:
        ring = np.array([
            img[y1, x1, :3], img[y1, x2, :3],
            img[y2, x1, :3], img[y2, x2, :3],
        ])
    med = np.median(ring, axis=0)
    return (int(round(med[0])), int(round(med[1])), int(round(med[2])))


def sample_box_fg_color(img, box, bg_color=None):
    """检测框内原文是否为蓝/紫超链接文字，返回高对比度链接字色（普通正文返回 None）。"""
    if img is None or box is None or len(img.shape) < 3:
        return None
    h, w = img.shape[:2]
    xs = [p[0] for p in box]
    ys = [p[1] for p in box]
    x1 = max(0, int(np.floor(min(xs))))
    y1 = max(0, int(np.floor(min(ys))))
    x2 = min(w, int(np.ceil(max(xs))))
    y2 = min(h, int(np.ceil(max(ys))))
    if x2 - x1 < 4 or y2 - y1 < 4:
        return None
    if bg_color is None:
        bg_color = sample_box_bg_color(img, box)
    if bg_color is None:
        return None

    patch = img[y1:y2, x1:x2, :3].astype(np.float32)
    bg = np.array(bg_color, dtype=np.float32)
    diff = np.linalg.norm(patch - bg, axis=2)
    thr = max(40.0, float(np.percentile(diff, 84)))
    ink = patch[diff >= thr]
    if len(ink) < 8:
        return None

    r, g, b = ink[:, 0], ink[:, 1], ink[:, 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    chroma = mx - mn
    sat = chroma / np.maximum(1.0, mx)
    is_blue = (b > r + 40.0) & (b >= 120.0) & (chroma >= 52.0) & (sat >= 0.40)
    is_purple = (r > g + 26.0) & (b > g + 34.0) & (b >= 115.0) & (chroma >= 50.0) & (sat >= 0.36)
    bg_lum = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]
    if float(is_blue.mean()) >= 0.50:
        return '#58B4FF' if bg_lum < 145 else '#1A64D6'
    if float(is_purple.mean()) >= 0.50:
        return '#C084FC' if bg_lum < 145 else '#7C3AED'
    return None


_re_list_start = re.compile(r'^(?:[•·■▪▸►]\s*|\-\s|\*\s|\d+(?:\.\d+)*\.?\s+\S)')
_re_bullet_item = re.compile(r'^[•·■▪▸►]\s*(?!\d+(?:\.\d+)+\b)')
_re_code_line = re.compile(r'^(?:#|//|/\*|\$\s|>>>\s|\.\.\.\s)')


def _join_wrapped_lines(prev_t, cur_t):
    prev_s = prev_t.rstrip()
    cur_s = cur_t.lstrip()
    if not prev_s:
        return cur_s
    if not cur_s:
        return prev_s
    # 断行连字符（如 compres- + sion -> compression）
    if re.search(r'[a-z]{2}-$', prev_s) and re.match(r'^[a-z]{2,}', cur_s):
        return prev_s[:-1] + cur_s
    if cur_s[0] in ',.;:!?)%]':
        return prev_s + cur_s
    return prev_s + ' ' + cur_s


def merge_article_items(items, bg_colors=None, fg_colors=None):
    """保守合并同一段落内的折行正文/标题，返回 [(box, text, line_h), ...]。

    仅合并满足宽行、同列对齐、紧致均匀行距且背景/链接色一致的折行文本；
    绝不合并侧边栏导航、表格、按钮、代码块、列表项、超链接与下方说明、双栏跨栏或段落之间。
    """
    if len(items) <= 1:
        out = []
        for box, text in items:
            ys = [p[1] for p in box]
            out.append((box, text, max(1.0, max(ys) - min(ys))))
        return out

    lines = []
    for idx, (box, text) in enumerate(items):
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
        bg = bg_colors[idx] if (bg_colors and idx < len(bg_colors)) else None
        fg = fg_colors[idx] if (fg_colors and idx < len(fg_colors)) else None
        lines.append({
            'box': box, 'text': text.strip(), 'bg': bg, 'fg': fg,
            'x1': x1, 'y1': y1, 'x2': x2, 'y2': y2,
            'w': max(1.0, x2 - x1), 'h': max(1.0, y2 - y1),
            'cx': 0.5 * (x1 + x2),
        })
    lines.sort(key=lambda l: (l['y1'], l['x1']))

    def _is_code_like(t):
        return bool(_re_code_line.match(t)) or _is_url_or_meaningless(t) or ' = ' in t

    def _bg_compatible(b1, b2):
        if b1 is None or b2 is None:
            return True
        return max(abs(b1[0] - b2[0]), abs(b1[1] - b2[1]), abs(b1[2] - b2[2])) <= 28

    groups = []  # each: {'lines': [...], 'gaps': [...]}
    for ln in lines:
        if _is_code_like(ln['text']) or _re_list_start.match(ln['text']):
            groups.append({'lines': [ln], 'gaps': []})
            continue

        best_g = None
        best_gap = None
        for g in reversed(groups):
            prev = g['lines'][-1]
            if _is_code_like(prev['text']):
                continue
            gh = sorted(x['h'] for x in g['lines'])[len(g['lines']) // 2]
            if abs(ln['h'] - gh) / max(1.0, gh) > 0.36:
                continue
            gap = ln['y1'] - prev['y2']
            rel_gap = gap / max(1.0, gh)
            if gap > 0.42 * gh or rel_gap < -0.38:
                continue
            # 防止把紧邻的新段落合并（行距相对组内中位行距突增）
            if g['gaps']:
                med_gap = sorted(g['gaps'])[len(g['gaps']) // 2]
                if gap - med_gap > max(5.5, 0.26 * gh):
                    continue
            # 水平同列重叠（严防双栏论文跨栏合并，同时兼容段末短行）
            ov_x = min(prev['x2'], ln['x2']) - max(prev['x1'], ln['x1'])
            if ov_x / max(1.0, min(prev['w'], ln['w'])) < 0.70:
                continue
            if not _bg_compatible(prev['bg'], ln['bg']):
                continue
            # 防止把蓝色超链接与紧邻下方的普通灰色说明行合并
            if prev['fg'] != ln['fg']:
                continue

            indent_delta = ln['x1'] - prev['x1']
            is_title_wrap = (
                prev['h'] >= 24 and ln['h'] >= 24
                and prev['w'] >= 180
                and not prev['text'].endswith(('.', '!', '?', '。', '！', '？', ':', '：'))
                and (abs(indent_delta) <= 1.2 * gh or abs(ln['cx'] - prev['cx']) <= 24)
            )
            # 普通正文要求上一行是折行宽行，过滤侧边栏导航/按钮/表单/窄表格
            is_prose_prev = (
                prev['w'] >= max(220.0, 10.5 * gh)
                and len(prev['text']) >= 28
                and not prev['text'].endswith((':', '：'))
            )
            if not (is_title_wrap or is_prose_prev):
                continue
            # 首行缩进/列表悬挂缩进（仅在 group 只有 1 行时允许左偏或右偏衔接）
            if is_prose_prev:
                if len(g['lines']) == 1:
                    is_bullet_head = bool(_re_bullet_item.match(prev['text']))
                    min_id = -max(28.0, 1.5 * gh)
                    max_id = 32.0 if is_bullet_head else 6.0
                    if not (min_id <= indent_delta <= max_id):
                        continue
                else:
                    left_ref = g['lines'][-1]['x1']
                    if abs(ln['x1'] - left_ref) > max(10.0, 0.55 * gh):
                        continue
            # 句末标点且下一行缩进或上一行明显短于当前行/间距偏大时断开
            if prev['text'].endswith(('.', '!', '?', '。', '！', '？')):
                if indent_delta > 6.0 or prev['w'] < ln['w'] * 0.85 or (not g['gaps'] and gap >= 6.0):
                    continue
            # 若存在居中标题配非居中正文则断开（排除完全左对齐的段末短孤行如 "containers."/"alike."）
            is_short_orphan = (ln['w'] < 120.0 and ov_x / max(1.0, ln['w']) >= 0.90 and abs(indent_delta) <= 10.0)
            if not is_title_wrap and not is_short_orphan and abs(ln['cx'] - prev['cx']) > max(prev['w'], ln['w']) * 0.48:
                continue
            # 确保两行之间没有其他已识别框横向插入
            blocked = False
            for og in groups:
                if og is g:
                    continue
                for ol in og['lines']:
                    if (ol['y1'] >= prev['y2'] - 2 and ol['y2'] <= ln['y1'] + 2
                            and min(ol['x2'], prev['x2']) > max(ol['x1'], prev['x1']) + 4):
                        blocked = True
                        break
                if blocked:
                    break
            if blocked:
                continue
            if best_g is None or gap < best_gap:
                best_g = g
                best_gap = gap

        if best_g is not None:
            best_g['lines'].append(ln)
            best_g['gaps'].append(best_gap)
        else:
            groups.append({'lines': [ln], 'gaps': []})

    out = []
    for g in groups:
        gl = g['lines']
        if len(gl) == 1:
            l = gl[0]
            out.append((l['box'], l['text'], l['h']))
        else:
            x1 = min(l['x1'] for l in gl)
            y1 = min(l['y1'] for l in gl)
            x2 = max(l['x2'] for l in gl)
            y2 = max(l['y2'] for l in gl)
            m_box = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
            m_text = gl[0]['text']
            for l in gl[1:]:
                m_text = _join_wrapped_lines(m_text, l['text'])
            gh = sorted(l['h'] for l in gl)[len(gl) // 2]
            out.append((m_box, m_text, gh))
    out.sort(key=lambda r: (min(p[1] for p in r[0]), min(p[0] for p in r[0])))
    return out


class TranslationWorker(QThread):
    result_ready = Signal(list, str, object, object)
    batch_start = Signal(int, object, object)
    ocr_ready = Signal(list)
    batch_pairs = Signal(list, list)
    finished_status = Signal(str)
    finished_error = Signal(str)
    batch_done = Signal()
    overlay_geometry = Signal(int, int, int, int)
    progress = Signal(int, int)
    skipped = Signal()

    def __init__(self, src_lang, dest_lang, mode='fullscreen',
                 target_hwnd=None, region=None, provider=None,
                 one_shot=False, extract_all_langs=False, parent=None):
        super().__init__(parent)
        self.src_lang = src_lang
        self.dest_lang = dest_lang
        self.mode = mode
        self.target_hwnd = target_hwnd
        self.region = region
        self.provider = provider
        self.one_shot = one_shot
        self.extract_all_langs = extract_all_langs
        self._abort = False

    def run(self):
        start_time = time.time()
        try:
            # === 0. DXGI 预热（避免首帧 None 返回）===
            if _HAS_DXGI:
                _dxgi_warmup()

            # === 1. 截图（DXGI 优先，回退 mss）===
            use_dxgi = _HAS_DXGI and config.get('capture_engine', 'mss') == 'dxgi'
            dpr = get_dpi_scale()

            if self.mode == 'window' and self.target_hwnd:
                px, py, pw, ph = get_window_rect(self.target_hwnd)
                if pw <= 0 or ph <= 0:
                    self.finished_error.emit('目标窗口不可用')
                    return
                lx, ly = int(round(px / dpr)), int(round(py / dpr))
                lw, lh = max(1, int(round(pw / dpr))), max(1, int(round(ph / dpr)))
                self.overlay_geometry.emit(lx, ly, lw, lh)
                img = None
                if use_dxgi:
                    img = capture_region_dxgi(px, py, pw, ph)
                if img is None:
                    img = capture_region(px, py, pw, ph)
                offset_x, offset_y = lx, ly

            elif self.mode == 'region' and self.region:
                lx, ly, lw, lh = self.region
                px, py, pw, ph = logical_to_physical_rect(lx, ly, lw, lh, dpr)
                self.overlay_geometry.emit(lx, ly, lw, lh)
                img = None
                if use_dxgi:
                    img = capture_region_dxgi(px, py, pw, ph)
                if img is None:
                    img = capture_region(px, py, pw, ph)
                offset_x, offset_y = lx, ly

            else:
                img = None
                if use_dxgi:
                    img = capture_fullscreen_dxgi()
                if img is None:
                    img = capture_fullscreen()
                offset_x, offset_y = 0, 0

            if self._abort:
                return

            # === 1.5 增量 OCR：帧差检测 + 真增量识别 ===
            prev_frame = _state.prev_frame
            prev_ocr_results = _state.prev_ocr_results
            incremental_active = (not self.one_shot
                                  and config.get('enable_incremental_ocr', True) and _HAS_DXGI
                                  and self.mode == 'fullscreen' and prev_frame is not None)

            dirty_rects = []
            if incremental_active:
                block_size = config.get('dirty_block_size', 32)
                threshold = config.get('dirty_threshold', 8)
                dirty_rects = compute_dirty_rects(prev_frame, img, block_size, threshold)
                if not dirty_rects:
                    self.finished_status.emit('画面无变化，跳过 OCR')
                    return

            # 保存当前帧用于下一轮差分
            _state.prev_frame = img.copy()

            if self._abort:
                return

            # === 2. OCR 识别 ===
            self.finished_status.emit('OCR 识别中...')
            ocr_model = _get_ocr()
            ocr_kwargs = _ocr_kwargs(self.mode)

            # 判断是否走增量 OCR：脏区域占比 < 50% 才划算
            h_img, w_img = img.shape[:2]
            total_area = h_img * w_img
            dirty_area = sum(r[2] * r[3] for r in dirty_rects)
            use_incremental = (incremental_active and dirty_rects
                               and dirty_area < total_area * 0.5
                               and prev_ocr_results is not None)

            if use_incremental:
                # === 真增量 OCR：只对脏区域裁剪跑 OCR ===
                # 合并相近脏矩形，避免对零碎小区域单独跑 OCR
                merged = merge_nearby_rects(dirty_rects, gap=80)
                # 限制最多处理 8 个区域，过多则退化为全屏
                if len(merged) > 8:
                    use_incremental = False
                else:
                    new_results = []  # 仅脏区域的新 OCR 结果
                    import cv2
                    max_width = _ocr_max_width(self.mode)
                    for (rx, ry, rw, rh) in merged:
                        # 边界保护
                        rx = max(0, int(rx)); ry = max(0, int(ry))
                        rw = max(1, int(rw)); rh = max(1, int(rh))
                        if rx + rw > w_img: rw = w_img - rx
                        if ry + rh > h_img: rh = h_img - ry
                        if rw < 8 or rh < 8:
                            continue
                        # 裁剪脏区域
                        crop = img[ry:ry+rh, rx:rx+rw]
                        # 区域内缩放
                        c_scale = 1.0
                        if rw > max_width:
                            c_scale = max_width / rw
                            crop = cv2.resize(crop, (int(rw * c_scale), int(rh * c_scale)),
                                              interpolation=cv2.INTER_AREA)
                        if not crop.flags['C_CONTIGUOUS']:
                            crop = np.ascontiguousarray(crop)
                        sub_result, _ = ocr_model(crop, **ocr_kwargs)
                        if sub_result:
                            for item in sub_result:
                                if not item or len(item) < 2:
                                    continue
                                box, text = item[0], item[1]
                                conf = item[2] if len(item) >= 3 else 1.0
                                # box 坐标映射回原图：加上区域偏移并除以缩放
                                mapped_box = [[p[0] / c_scale + rx, p[1] / c_scale + ry]
                                              for p in box]
                                new_results.append((mapped_box, text, conf))

                    # 合并：保留上一帧结果中"不在任何脏矩形内"的条目
                    result = []
                    if prev_ocr_results:
                        for item in prev_ocr_results:
                            if not item or len(item) < 2:
                                continue
                            box = item[0]
                            # 取框中心点判断是否在脏区域内
                            cx = sum(p[0] for p in box) / len(box)
                            cy = sum(p[1] for p in box) / len(box)
                            in_dirty = False
                            for (rx, ry, rw, rh) in merged:
                                if rx <= cx <= rx + rw and ry <= cy <= ry + rh:
                                    in_dirty = True
                                    break
                            if not in_dirty:
                                result.append(item)
                    # 加上脏区域的新结果
                    result.extend(new_results)
                    # 多尺度模式下 scale=1.0（box 已是原图坐标）
                    scale = 1.0
            else:
                # === 全屏 OCR（无增量或脏区域过大时退化）===
                # 多尺度 OCR：低分辨率检测 + 局部高分辨率识别
                scale = 1.0  # 多尺度模式下 box 已映射回原图，scale=1.0
                if config.get('enable_multi_scale', True) and _HAS_ADV_OCR:
                    detect_w = config.get('multi_scale_detect_width', 640)
                    ms_results = multi_scale_ocr(ocr_model, img, ocr_kwargs,
                                                 detect_width=detect_w)
                    # 转换为 RapidOCR 兼容格式
                    result = []
                    for box, text, conf in ms_results:
                        result.append((box, text, conf))
                else:
                    # 标准 OCR
                    max_width = _ocr_max_width(self.mode)
                    h_img, w_img = img.shape[:2]
                    scale = 1.0
                    if w_img > max_width:
                        scale = max_width / w_img
                        new_w = max_width
                        new_h = int(h_img * scale)
                        import cv2
                        ocr_img = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_AREA)
                    else:
                        ocr_img = img
                    if not ocr_img.flags['C_CONTIGUOUS']:
                        ocr_img = np.ascontiguousarray(ocr_img)
                    result, _ = ocr_model(ocr_img, **ocr_kwargs)

            # 保存当前帧 OCR 结果供下一轮增量使用
            if incremental_active and result:
                _state.prev_ocr_results = [(item[0], item[1], item[2] if len(item) >= 3 else 1.0)
                                     for item in result if item and len(item) >= 2][:200]

            if self._abort:
                return

            # === 3. 过滤（仅对同位置重复框去重，保留不同位置上的相同文本）===
            kept_entries = []
            to_translate = []
            raw_texts = []

            if result:
                for item in result:
                    if not item or len(item) < 2:
                        continue
                    box, text = item[0], item[1]
                    conf = item[2] if len(item) >= 3 else 1.0
                    try:
                        conf = float(conf)
                    except (TypeError, ValueError):
                        conf = 1.0
                    if not text or not text.strip():
                        continue
                    if not self.extract_all_langs:
                        # 过滤掉纯单字符图标/符号误识别（如 Q / p / _ / + / 7）
                        if len(re.findall(r'[a-zA-Z\u4e00-\u9fff]', text)) < 2:
                            continue
                        if conf < _to_float(config.get('ocr_conf_threshold', 50), 100, 0.5):
                            continue
                        if not _should_translate(text, self.src_lang, self.dest_lang):
                            continue
                    else:
                        if conf < 0.40:
                            continue
                    text_key = text.strip()
                    if scale != 1.0:
                        box = [[p[0] / scale, p[1] / scale] for p in box]
                    cx = sum(p[0] for p in box) / len(box)
                    cy = sum(p[1] for p in box) / len(box)
                    is_dup = any(
                        old_t == text_key and abs(cx - old_cx) <= 8 and abs(cy - old_cy) <= 8
                        for old_cx, old_cy, old_t in kept_entries
                    )
                    if is_dup:
                        continue
                    kept_entries.append((cx, cy, text_key))
                    raw_texts.append(text_key)
                    to_translate.append((box, text))

            if not to_translate:
                self.finished_status.emit('未检测到需翻译的文字')
                self.batch_done.emit()
                return

            # === 3.3 时空滤波：连续帧确认，过滤 OCR 抖动（选区模式跳过以首帧即显示）===
            if self.mode != 'region' and config.get('enable_temporal_filter', False) and _HAS_ADV_OCR:
                min_frames = config.get('temporal_confirm_frames', 2)
                confirmed_texts = temporal_filter(raw_texts, min_frames)
                # 只保留确认的文本
                to_translate = [(b, t) for b, t in to_translate if t in confirmed_texts]
                raw_texts = [t for _, t in to_translate]
                if not to_translate:
                    self.finished_status.emit('等待文本稳定确认...')
                    self.batch_done.emit()
                    return

            # === 3.5 合并相邻行成段落 ===
            item_line_heights = None
            if config.get('sentence_mode', False) and self.mode == 'region':
                # 一句话模式：选区内所有文本合并为一句，整体翻译
                all_texts = [t for _, t in to_translate]
                all_boxes = [b for b, _ in to_translate]
                xs = [p[0] for box in all_boxes for p in box]
                ys = [p[1] for box in all_boxes for p in box]
                merged_box = [[min(xs), min(ys)], [max(xs), min(ys)],
                              [max(xs), max(ys)], [min(xs), max(ys)]]
                merged_text = ' '.join(all_texts)
                to_translate = [(merged_box, merged_text)]
                merge_map = [(merged_text, list(range(len(all_texts))))]
                raw_texts = [merged_text]
            else:
                item_bgs = [sample_box_bg_color(img, b) for b, _ in to_translate]
                item_fgs = [sample_box_fg_color(img, b, bg) for (b, _), bg in zip(to_translate, item_bgs)]
                merged_items = merge_article_items(to_translate, bg_colors=item_bgs, fg_colors=item_fgs)
                to_translate = [(b, t) for b, t, _ in merged_items]
                item_line_heights = [lh for _, _, lh in merged_items]
                merge_map = [(t, [i]) for i, (_, t) in enumerate(to_translate)]
                raw_texts = [t for _, t in to_translate]

            # === 4. 文本哈希去重（单次截图翻译/文字提取跳过去重）===
            if not self.one_shot:
                cur_texts_hash = _texts_hash(raw_texts)
                if cur_texts_hash == _state.last_texts_hash:
                    self.finished_status.emit('内容无变化，跳过翻译')
                    return

                if _state.last_texts and _texts_similarity(raw_texts, _state.last_texts) >= 0.85:
                    self.finished_status.emit('内容相似，跳过翻译')
                    return

                _state.last_texts_hash = cur_texts_hash
                _state.last_texts = raw_texts

            total = len(to_translate)
            texts_only = [t for _, t in to_translate]
            self.ocr_ready.emit(texts_only)

            all_screen_boxes = [
                [[p[0] / dpr + offset_x, p[1] / dpr + offset_y] for p in b]
                for b, _ in to_translate
            ]
            screen_line_heights = (
                [lh / dpr for lh in item_line_heights] if item_line_heights else None
            )
            self.batch_start.emit(total, all_screen_boxes, screen_line_heights)
            self.finished_status.emit(f'翻译中 ({total} 段)...')

            # === 5. 翻译（带缓存）===
            final_translations = [None] * total

            # 5.1 查询翻译缓存（按 provider 隔离，避免离线/在线缓存串用）
            cache_src = f'{self.src_lang}|{self.provider or config.get("translation_source", "local")}'
            cached_translations = [None] * len(texts_only)
            missed_indices = list(range(len(texts_only)))
            # 文字提取模式下，已是目标语言或纯符号的条目直接保留原文，不浪费翻译算力
            if self.extract_all_langs:
                for i, txt in enumerate(texts_only):
                    if not _should_translate(txt, self.src_lang, self.dest_lang):
                        cached_translations[i] = txt
                need_idx = [i for i in range(total) if cached_translations[i] is None]
                if need_idx and config.get('enable_cache', True) and _HAS_CACHE:
                    sub_cached, sub_missed = _cache_get_batch(
                        [texts_only[i] for i in need_idx], cache_src, self.dest_lang)
                    for pos, i in enumerate(need_idx):
                        if sub_cached[pos] is not None:
                            cached_translations[i] = sub_cached[pos]
                    missed_indices = [need_idx[pos] for pos in sub_missed]
                else:
                    missed_indices = need_idx
            elif config.get('enable_cache', True) and _HAS_CACHE:
                cached_translations, missed_indices = _cache_get_batch(
                    texts_only, cache_src, self.dest_lang)

            # 5.2 先输出缓存命中的结果
            done = 0
            for i in range(len(to_translate)):
                if cached_translations[i] is not None:
                    if self._abort:
                        return
                    box, text = to_translate[i]
                    final_translations[i] = cached_translations[i]
                    bg_color = sample_box_bg_color(img, box)
                    fg_color = sample_box_fg_color(img, box, bg_color)
                    screen_box = [[p[0] / dpr + offset_x, p[1] / dpr + offset_y] for p in box]
                    self.result_ready.emit(screen_box, cached_translations[i], bg_color, fg_color)
                    done += 1
                    self.progress.emit(done, total)

            # 5.3 翻译未命中的部分
            missed_texts = [texts_only[i] for i in missed_indices]
            missed_boxes = [to_translate[i][0] for i in missed_indices]
            cache_writes_text = []
            cache_writes_trans = []

            if not missed_texts:
                # 全部命中缓存
                if self._abort:
                    return
                elapsed = time.time() - start_time
                self.batch_pairs.emit(
                    texts_only,
                    [t if t is not None else o for o, t in zip(texts_only, final_translations)],
                )
                self.finished_status.emit(f'完成 ({elapsed:.1f}s, 缓存命中)')
                self.batch_done.emit()
                return

            self.finished_status.emit(f'翻译中 ({len(missed_texts)}/{total} 段未缓存)...')

            if self.provider == 'local':
                from shiyi.translation import translate_local_batch
                self.finished_status.emit(f'本地 HY-MT1.5 翻译中 ({len(missed_texts)} 项)...')
                translated_list = translate_local_batch(
                    missed_texts, self.src_lang, self.dest_lang
                )
                for j, (idx, text) in enumerate(zip(missed_indices, missed_texts)):
                    if self._abort:
                        return
                    translated = translated_list[j] if j < len(translated_list) else text
                    final_translations[idx] = translated
                    box = missed_boxes[j]
                    bg_color = sample_box_bg_color(img, box)
                    fg_color = sample_box_fg_color(img, box, bg_color)
                    screen_box = [[p[0] / dpr + offset_x, p[1] / dpr + offset_y] for p in box]
                    self.result_ready.emit(screen_box, translated, bg_color, fg_color)
                    done += 1
                    self.progress.emit(done, total)
                    cache_writes_text.append(text)
                    cache_writes_trans.append(translated)
            elif self.provider == 'ai':
                ai_cfg = config.get('ai', {})
                api_key = ai_cfg.get('api_key', '')
                base_url = ai_cfg.get('base_url', '')
                model = ai_cfg.get('model', '')

                if api_key and model:
                    from shiyi.translation import translate_ai_batch
                    self.finished_status.emit(f'AI 翻译中 ({len(missed_texts)} 段)...')
                    translated_list = translate_ai_batch(
                        missed_texts, self.src_lang, self.dest_lang,
                        api_key=api_key, base_url=base_url, model=model
                    )
                    if translated_list is None:
                        translated_list = []
                        for t in missed_texts:
                            r = translate_one(t, self.src_lang, self.dest_lang, 'mymemory')
                            translated_list.append(r if r else t)

                    # 写入缓存 + 输出结果
                    for j, (idx, text) in enumerate(zip(missed_indices, missed_texts)):
                        if self._abort:
                            return
                        translated = translated_list[j] if j < len(translated_list) else text
                        final_translations[idx] = translated
                        box = missed_boxes[j]
                        bg_color = sample_box_bg_color(img, box)
                        fg_color = sample_box_fg_color(img, box, bg_color)
                        screen_box = [[p[0] / dpr + offset_x, p[1] / dpr + offset_y] for p in box]
                        self.result_ready.emit(screen_box, translated, bg_color, fg_color)
                        done += 1
                        self.progress.emit(done, total)
                        cache_writes_text.append(text)
                        cache_writes_trans.append(translated)
                else:
                    for idx, text in zip(missed_indices, missed_texts):
                        if self._abort:
                            return
                        translated = translate_one(text, self.src_lang, self.dest_lang, 'mymemory')
                        final_translations[idx] = translated
                        box = missed_boxes[missed_indices.index(idx)]
                        bg_color = sample_box_bg_color(img, box)
                        fg_color = sample_box_fg_color(img, box, bg_color)
                        screen_box = [[p[0] / dpr + offset_x, p[1] / dpr + offset_y] for p in box]
                        self.result_ready.emit(screen_box, translated, bg_color, fg_color)
                        done += 1
                        self.progress.emit(done, total)
                        cache_writes_text.append(text)
                        cache_writes_trans.append(translated)
            else:
                # 非AI翻译源：并行翻译未命中的
                futures = {}
                for j, (idx, text) in enumerate(zip(missed_indices, missed_texts)):
                    if self._abort:
                        return
                    fut = translate_pool.submit(
                        translate_one, text, self.src_lang, self.dest_lang, self.provider
                    )
                    futures[fut] = (j, idx, text, missed_boxes[j])

                try:
                    for fut in as_completed(futures, timeout=120):
                        if self._abort:
                            return
                        j, idx, text, box = futures[fut]
                        try:
                            translated = fut.result(timeout=5)
                        except Exception:
                            translated = text
                        final_translations[idx] = translated
                        bg_color = sample_box_bg_color(img, box)
                        fg_color = sample_box_fg_color(img, box, bg_color)
                        screen_box = [[p[0] / dpr + offset_x, p[1] / dpr + offset_y] for p in box]
                        self.result_ready.emit(screen_box, translated, bg_color, fg_color)
                        done += 1
                        self.progress.emit(done, total)
                        cache_writes_text.append(text)
                        cache_writes_trans.append(translated)
                except TimeoutError:
                    for fut, (j, idx, text, box) in futures.items():
                        if not fut.done():
                            if self._abort:
                                return
                            final_translations[idx] = text
                            bg_color = sample_box_bg_color(img, box)
                            fg_color = sample_box_fg_color(img, box, bg_color)
                            screen_box = [[p[0] / dpr + offset_x, p[1] / dpr + offset_y] for p in box]
                            self.result_ready.emit(screen_box, text, bg_color, fg_color)
                            done += 1
                            self.progress.emit(done, total)

            # 5.4 写入缓存
            if config.get('enable_cache', True) and _HAS_CACHE and cache_writes_text:
                _cache_put_batch(cache_writes_text, cache_writes_trans,
                                 cache_src, self.dest_lang)

            if self._abort:
                return

            self.batch_pairs.emit(
                texts_only,
                [t if t is not None else o for o, t in zip(texts_only, final_translations)],
            )
            elapsed = time.time() - start_time
            self.finished_status.emit(f'完成 ({elapsed:.1f}s)')
            self.batch_done.emit()

        except Exception as e:
            import traceback
            traceback.print_exc()
            if not self._abort:
                self.finished_error.emit(str(e)[:200])

    def abort(self):
        self._abort = True
