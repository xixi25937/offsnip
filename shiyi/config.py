"""配置管理：路径常量、配置读写、游戏词典读写"""

import os
import json
import copy

# ============================================================
# 路径常量
# ============================================================

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(PACKAGE_DIR)
DATA_DIR = os.path.join(PROJECT_ROOT, 'data')

CONFIG_FILE = os.path.join(PROJECT_ROOT, 'config.json')
DEFAULT_DICT_FILE = os.path.join(DATA_DIR, 'game_dict.json')

# ============================================================
# 预设配置（常规页：性能 / 综合 / 精细）
# ============================================================
# 性能：最快翻译，降低 OCR 负载，放宽容差，牺牲少量准确度
# 综合：平衡速度与准确度（默认值）
# 精细：最高准确度，高分辨率 OCR，严格合并与画面检测
PRESETS = {
    'fast': {
        'preset': 'fast',
        'ocr_warmup': True,
        'frame_hash': True,
        'dyn_interval': True,
        'filter_url_meaningless': True,
        'capture_engine': 'dxgi',
        'enable_cache': True,
        'enable_incremental_ocr': True,
        'enable_multi_scale': True,
        'enable_temporal_filter': True,
        'temporal_confirm_frames': 1,
        'dirty_block_size': 48,
        'dirty_threshold': 10,
        'multi_scale_detect_width': 480,
        'ocr_max_width': 960,
        'ocr_box_thresh': 65,
        'ocr_unclip_ratio': 15,
        'ocr_text_score': 40,
        'ocr_conf_threshold': 45,
        'ocr_max_width_subtitle': 640,
        'ocr_box_thresh_subtitle': 70,
        'ocr_unclip_ratio_subtitle': 12,
        'ocr_text_score_subtitle': 45,
        'subtitle_interval_ms': 150,
        'fullscreen_interval_ms': 250,
        'frame_hash_threshold': 6,
        'frame_confirm_frames': 2,
        'merge_rel_gap': 140,
        'merge_hard_cut_gap': 220,
        'merge_rel_indent': 170,
        'merge_size_diff': 50,
        'merge_x_overlap': 40,
    },
    'balanced': {
        'preset': 'balanced',
        'ocr_warmup': True,
        'frame_hash': True,
        'dyn_interval': True,
        'filter_url_meaningless': True,
        'capture_engine': 'dxgi',
        'enable_cache': True,
        'enable_incremental_ocr': True,
        'enable_multi_scale': True,
        'enable_temporal_filter': True,
        'temporal_confirm_frames': 2,
        'dirty_block_size': 32,
        'dirty_threshold': 8,
        'multi_scale_detect_width': 640,
        'ocr_max_width': 1152,
        'ocr_box_thresh': 55,
        'ocr_unclip_ratio': 18,
        'ocr_text_score': 45,
        'ocr_conf_threshold': 40,
        'ocr_max_width_subtitle': 800,
        'ocr_box_thresh_subtitle': 65,
        'ocr_unclip_ratio_subtitle': 15,
        'ocr_text_score_subtitle': 50,
        'subtitle_interval_ms': 200,
        'fullscreen_interval_ms': 350,
        'frame_hash_threshold': 4,
        'frame_confirm_frames': 2,
        'merge_rel_gap': 120,
        'merge_hard_cut_gap': 200,
        'merge_rel_indent': 150,
        'merge_size_diff': 40,
        'merge_x_overlap': 45,
    },
    'accurate': {
        'preset': 'accurate',
        'ocr_warmup': True,
        'frame_hash': True,
        'dyn_interval': True,
        'filter_url_meaningless': True,
        'capture_engine': 'dxgi',
        'enable_cache': True,
        'enable_incremental_ocr': True,
        'enable_multi_scale': True,
        'enable_temporal_filter': True,
        'temporal_confirm_frames': 3,
        'dirty_block_size': 24,
        'dirty_threshold': 5,
        'multi_scale_detect_width': 800,
        'ocr_max_width': 1280,
        'ocr_box_thresh': 45,
        'ocr_unclip_ratio': 20,
        'ocr_text_score': 50,
        'ocr_conf_threshold': 35,
        'ocr_max_width_subtitle': 960,
        'ocr_box_thresh_subtitle': 55,
        'ocr_unclip_ratio_subtitle': 18,
        'ocr_text_score_subtitle': 55,
        'subtitle_interval_ms': 300,
        'fullscreen_interval_ms': 500,
        'frame_hash_threshold': 3,
        'frame_confirm_frames': 3,
        'merge_rel_gap': 100,
        'merge_hard_cut_gap': 180,
        'merge_rel_indent': 130,
        'merge_size_diff': 30,
        'merge_x_overlap': 50,
    },
}

DEFAULT_CONFIG = {
    # 界面语言与首次启动标记
    'language': 'zh',                # 软件界面语言: 'zh' | 'en'
    'first_run_completed': True,    # 是否完成首次引导（默认直达主界面）

    # 常规 - 预设
    'preset': 'balanced',

    # 翻译源
    'translation_source': 'local',
    'baidu': {'appid': '', 'secret': ''},
    'youdao': {'appid': '', 'secret': ''},
    'deepl': {'api_key': ''},
    'ai': {'base_url': '', 'api_key': '', 'model': ''},
    'src_lang': 'en',
    'dest_lang': 'zh-CN',
    'use_glossary': True,
    'game_dict': {},

    # 性能 - 开关项
    'ocr_warmup': True,
    'ocr_use_gpu': True,
    'frame_hash': True,
    'dyn_interval': True,
    'filter_url_meaningless': True,

    # 全局快捷键（最小化到托盘后依然可用）
    'hotkey_screenshot_translate': 'Alt+Q',
    'hotkey_extract_text': 'Alt+W',
    'hotkey_toggle_live': 'F6',

    # 性能 - 黄金级引擎
    'capture_engine': 'mss',           # 截图引擎: 'dxgi' | 'mss'
    'enable_cache': True,              # 翻译结果 SQLite 缓存
    'enable_incremental_ocr': True,    # 增量 OCR（脏矩形）
    'enable_multi_scale': False,       # 多尺度 OCR（原生分辨率对软件界面更准更快）
    'enable_temporal_filter': False,   # 时空滤波（关闭以首帧立即显示）
    'temporal_confirm_frames': 1,      # 时空滤波确认帧数
    'dirty_block_size': 32,            # 脏矩形网格大小
    'dirty_threshold': 8,              # 脏矩形 MAD 阈值
    'multi_scale_detect_width': 640,  # 多尺度检测阶段宽度

    # 性能 - OCR 全屏参数
    'ocr_max_width': 1600,
    'ocr_box_thresh': 55,
    'ocr_unclip_ratio': 15,
    'ocr_text_score': 55,
    'ocr_conf_threshold': 50,

    # 性能 - OCR 字幕/选区参数
    'ocr_max_width_subtitle': 1600,
    'ocr_box_thresh_subtitle': 55,
    'ocr_unclip_ratio_subtitle': 14,
    'ocr_text_score_subtitle': 55,

    # 性能 - 循环速度
    'subtitle_interval_ms': 600,
    'fullscreen_interval_ms': 600,
    'frame_hash_threshold': 4,
    'frame_confirm_frames': 2,

    # 性能 - 段落合并（收紧避免把不同按钮/搜索栏合并到一起）
    'merge_rel_gap': 60,
    'merge_hard_cut_gap': 110,
    'merge_rel_indent': 80,
    'merge_size_diff': 25,
    'merge_x_overlap': 65,

    # 界面 - 弹层样式（完全不透明覆盖 + 贴合背景色）
    'match_original_font': True,
    'overlay_opacity': 100,
    'font_scale': 86,
    'overlay_border_radius': 0,
    'overlay_pad_x': 4,
    'overlay_pad_y': 2,
    'overlay_min_gap': 0,
    'overlay_pos_tolerance': 30,

    # 选区模式 - 一句话模式 / 是否开启持续实时刷新 / 点击页面(超链接)自动退出单次浮层
    'sentence_mode': False,
    'realtime_mode': False,
    'auto_dismiss_on_click': True,
}

# ============================================================
# 配置读写
# ============================================================


def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                cfg = json.load(f)
                merged = copy.deepcopy(DEFAULT_CONFIG)
                for k, v in cfg.items():
                    if k in merged and isinstance(merged[k], dict) and isinstance(v, dict):
                        merged[k].update(v)
                    else:
                        merged[k] = v
                # 老用户兼容：config.json 存在但没有 first_run_completed 字段，
                # 说明之前已使用过，自动标记为已完成，避免每次启动都弹引导
                if 'first_run_completed' not in cfg:
                    merged['first_run_completed'] = True
                # 老用户兼容：没有 language 字段时默认中文
                if 'language' not in cfg:
                    merged['language'] = 'zh'
                return merged
        except Exception:
            pass
    return copy.deepcopy(DEFAULT_CONFIG)


def save_config(cfg):
    with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def load_game_dict():
    if os.path.exists(DEFAULT_DICT_FILE):
        try:
            with open(DEFAULT_DICT_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_game_dict(d):
    with open(DEFAULT_DICT_FILE, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=2)


# ============================================================
# 全局状态
# ============================================================

config = load_config()
game_dict = load_game_dict()
