"""软件界面多语言支持（i18n）

设计：
  - 使用中文原文作为 key，tr('中文') 返回当前语言对应的文本
  - 中文模式下直接返回原文（零开销），英文模式查翻译表
  - 翻译表集中在 _TRANSLATIONS 中，便于维护
  - 支持 format 参数：tr('已选区域: {w}×{h}').format(w=100, h=200)
"""

from shiyi.config import config

SUPPORTED_LANGS = {
    'zh': '中文',
    'en': 'English',
}

# 当前语言（从 config 初始化）
_current_lang = 'zh'


def init_language():
    """从 config 初始化当前语言（应用启动时调用）"""
    global _current_lang
    _current_lang = config.get('language', 'zh')
    if _current_lang not in SUPPORTED_LANGS:
        _current_lang = 'zh'


def set_language(lang):
    """切换当前语言并持久化到 config"""
    global _current_lang
    if lang in SUPPORTED_LANGS:
        _current_lang = lang
        config['language'] = lang
        from shiyi.config import save_config
        save_config(config)


def get_language():
    return _current_lang


def tr(text, **kwargs):
    """翻译中文文本到当前语言

    用法：
      tr('时译')                  # 中文→'时译'，英文→'ShiYi'
      tr('已选区域: {w}×{h}', w=100, h=200)
    """
    if _current_lang == 'zh':
        result = text
    else:
        result = _TRANSLATIONS.get(text, {}).get(_current_lang, text)
    if kwargs:
        try:
            return result.format(**kwargs)
        except Exception:
            return result
    return result


# ============================================================
# 翻译表：{中文原文: {'en': 'English text'}}
# 中文模式下不查表，直接返回原文
# ============================================================

_TRANSLATIONS = {
    # ===== 品牌 / 通用 =====
    '时译': {'en': 'ShiYi'},
    '实时屏幕翻译工具': {'en': 'Real-time Screen Translator'},
    '设置': {'en': 'Settings'},
    '确定': {'en': 'OK'},
    '取消': {'en': 'Cancel'},
    '是': {'en': 'Yes'},
    '否': {'en': 'No'},
    '应用': {'en': 'Apply'},
    '关闭': {'en': 'Close'},
    '保存': {'en': 'Save'},
    '下一步': {'en': 'Next'},
    '上一步': {'en': 'Back'},
    '完成': {'en': 'Finish'},
    '跳过': {'en': 'Skip'},
    '提示': {'en': 'Tip'},
    '错误': {'en': 'Error'},
    '警告': {'en': 'Warning'},


    # ===== 主窗口 =====
    '选择翻译模式': {'en': 'Select Translation Mode'},
    '· 支持全屏 / 窗口 / 选区': {'en': '· Fullscreen / Window / Region'},
    '全屏翻译': {'en': 'Fullscreen'},
    '翻译整个屏幕内容': {'en': 'Translate entire screen'},
    '应用窗口翻译': {'en': 'App Window'},
    '翻译指定窗口内容': {'en': 'Translate a specific window'},
    '选取翻译': {'en': 'Region'},
    '框选区域进行翻译': {'en': 'Select an area to translate'},
    '一句话模式': {'en': 'Single sentence'},
    '框内所有文本合并为一句翻译': {'en': 'Merge all text in region into one sentence'},
    '重新选框': {'en': 'Reselect region'},
    '重新选择窗口': {'en': 'Reselect window'},
    '▶  开始翻译': {'en': '▶  Start Translation'},
    '⏹  停止翻译': {'en': '⏹  Stop Translation'},
    '已停止': {'en': 'Stopped'},
    '准备中...': {'en': 'Preparing...'},
    '翻译中...': {'en': 'Translating...'},
    'F6 切换翻译': {'en': 'F6 toggle'},
    '翻译已开始，设置窗口已隐藏\n右键托盘图标可恢复': {
        'en': 'Translation started, window hidden.\nRight-click tray icon to restore.'
    },
    '已选区域: {w}×{h}  点击「开始翻译」': {
        'en': 'Region: {w}×{h}  Click "Start Translation"'
    },
    '未找到可用窗口': {'en': 'No available windows found'},
    '请选择要翻译的窗口：': {'en': 'Select a window to translate:'},
    '选择应用窗口': {'en': 'Select App Window'},


    # ===== 翻译模式预设 =====
    '性能': {'en': 'Performance'},
    '综合': {'en': 'Balanced'},
    '精细': {'en': 'Accurate'},
    '性能模式：最快翻译速度，降低 OCR 负载': {
        'en': 'Performance: fastest speed, lower OCR load'
    },
    '综合模式：平衡速度与准确度（推荐）': {
        'en': 'Balanced: speed and accuracy (recommended)'
    },
    '精细模式：最高准确度，高分辨率 OCR': {
        'en': 'Accurate: highest accuracy, high-res OCR'
    },
    '推荐': {'en': 'Recommended'},


    # ===== 设置页导航 =====
    '常规': {'en': 'General'},
    '翻译源': {'en': 'Providers'},
    '性能': {'en': 'Performance'},
    '界面': {'en': 'Interface'},
    '开发者': {'en': 'Developer'},
    '返回': {'en': 'Back'},


    # ===== 设置页 - 常规 =====
    '翻译预设': {'en': 'Translation Preset'},
    '选择预设后会自动调整下方参数，也可手动微调': {
        'en': 'Selecting a preset auto-adjusts parameters below. Manual tuning also available.'
    },
    '黄金级引擎（高级）': {'en': 'Gold Engine (Advanced)'},
    '截图引擎': {'en': 'Screenshot Engine'},
    'DXGI 高速（推荐）': {'en': 'DXGI Fast (Recommended)'},
    'mss 兼容（旧方案）': {'en': 'mss Compatible (Legacy)'},
    '翻译结果缓存': {'en': 'Translation Cache'},
    '增量 OCR': {'en': 'Incremental OCR'},
    '多尺度识别': {'en': 'Multi-scale Recognition'},
    '时空滤波': {'en': 'Temporal-Spatial Filter'},
    '确认帧数': {'en': 'Confirm Frames'},
    '脏矩形网格大小': {'en': 'Dirty Rect Grid Size'},
    '脏矩形 MAD 阈值': {'en': 'Dirty Rect MAD Threshold'},
    '多尺度检测宽度': {'en': 'Multi-scale Detect Width'},


    # ===== 设置页 - 翻译源 =====
    '当前翻译源': {'en': 'Current Provider'},
    'API 配置': {'en': 'API Configuration'},
    '测试翻译': {'en': 'Test Translation'},
    '测试结果': {'en': 'Test Result'},
    'AppID': {'en': 'AppID'},
    '密钥': {'en': 'Secret Key'},
    'API Key': {'en': 'API Key'},
    '模型': {'en': 'Model'},
    '接口地址': {'en': 'Endpoint URL'},
    '源语言': {'en': 'Source Language'},
    '目标语言': {'en': 'Target Language'},
    '自动检测': {'en': 'Auto Detect'},


    # ===== 设置页 - 性能 =====
    'OCR 预热': {'en': 'OCR Warmup'},
    '启动后台线程提前加载 OCR 模型，避免首次翻译卡顿': {
        'en': 'Preload OCR model in background to avoid first-translation lag'
    },
    '画面变化检测': {'en': 'Frame Change Detection'},
    '全屏模式下仅在画面变化时重新翻译，节省资源': {
        'en': 'Only retranslate when screen changes (fullscreen mode), saves resources'
    },
    '动态循环间隔': {'en': 'Dynamic Loop Interval'},
    '根据处理速度动态调整截图间隔': {
        'en': 'Dynamically adjust screenshot interval based on processing speed'
    },
    '过滤 URL/代码': {'en': 'Filter URL/Code'},
    '过滤 URL、路径、代码符号等无意义内容': {
        'en': 'Filter URLs, paths, code symbols and other meaningless content'
    },
    'OCR 参数': {'en': 'OCR Parameters'},
    '循环速度': {'en': 'Loop Speed'},
    '段落合并': {'en': 'Paragraph Merge'},


    # ===== 设置页 - 界面 =====
    '翻译弹层样式': {'en': 'Overlay Style'},
    '字号比例': {'en': 'Font Scale'},
    '弹层背景透明度': {'en': 'Overlay Opacity'},
    '弹层背景圆角大小': {'en': 'Overlay Border Radius'},
    '水平内边距': {'en': 'Horizontal Padding'},
    '垂直内边距': {'en': 'Vertical Padding'},
    '最小间距': {'en': 'Min Gap'},
    '位置容差': {'en': 'Position Tolerance'},
    '匹配原文字号': {'en': 'Match original font size'},


    # ===== 初始化 =====
    '初始化': {'en': 'Initialize'},
    '初始化设置': {'en': 'Initialize Settings'},
    '重新进行初始设置': {'en': 'Re-run initial setup'},
    '确定要将所有设置恢复为默认值吗？\n\n此操作会重置：\n• 翻译源设置\n• 性能参数（OCR、循环、合并）\n• 界面样式（字号、边距、圆角）\n\n翻译源密钥也会被清空，请提前备份。': {
        'en': 'Are you sure you want to reset all settings to defaults?\n\nThis will reset:\n• Translation provider settings\n• Performance parameters (OCR, loop, merge)\n• Interface style (font, padding, radius)\n\nAPI keys will also be cleared. Please back up first.'
    },
    '已初始化': {'en': 'Initialized'},
    '所有设置已恢复为默认值。': {'en': 'All settings have been restored to defaults.'},


    # ===== 欢迎引导 =====
    '欢迎使用': {'en': 'Welcome to'},
    '首次使用请完成简单设置（约 30 秒）': {
        'en': 'Complete a quick setup for first-time use (about 30 seconds)'
    },
    '选择软件界面语言': {'en': 'Choose interface language'},
    '选择默认翻译源': {'en': 'Choose default translation provider'},
    '选择翻译预设': {'en': 'Choose translation preset'},
    '稍后可在设置中修改': {'en': 'Can be changed later in settings'},
    '完成设置，开始使用': {'en': 'Setup complete, start using'},
    '已保存您的偏好设置': {'en': 'Your preferences have been saved'},


    # ===== 托盘菜单 =====
    '显示主窗口': {'en': 'Show Main Window'},
    '退出': {'en': 'Quit'},


    # ===== 翻译源名称（与 translation.py 中 PROVIDERS 对应）=====
    '本地离线 (HY-MT1.5)': {'en': 'Local Offline (HY-MT1.5)'},
    'AI 翻译': {'en': 'AI Translation'},
    '百度翻译': {'en': 'Baidu Translate'},
    '有道翻译': {'en': 'Youdao Translate'},
    'DeepL': {'en': 'DeepL'},
    'MyMemory 免费': {'en': 'MyMemory Free'},
    'Google 免费（需代理）': {'en': 'Google Free (proxy required)'},


    # ===== 语言代码显示名 =====
    '自动': {'en': 'Auto'},
    '英语': {'en': 'English'},
    '日语': {'en': 'Japanese'},
    '韩语': {'en': 'Korean'},
    '中文': {'en': 'Chinese'},
    '法语': {'en': 'French'},
    '德语': {'en': 'German'},
    '西班牙语': {'en': 'Spanish'},


    # ===== 设置页 - 补充 =====
    '← 返回': {'en': '← Back'},
    '初始化': {'en': 'Initialize'},
    '翻译引擎': {'en': 'Translation Engine'},
    'API 密钥': {'en': 'API Key'},
    '地址': {'en': 'URL'},
    '快速预设:': {'en': 'Quick Presets:'},
    '豆包': {'en': 'Doubao'},
    '✓ 此翻译源无需配置 API Key，可直接使用': {
        'en': '✓ This provider requires no API Key. Ready to use.'
    },
    '百度 AppID': {'en': 'Baidu AppID'},
    '百度 Secret Key': {'en': 'Baidu Secret Key'},
    '有道 AppID（应用ID）': {'en': 'Youdao AppID'},
    '有道 Secret Key（应用密钥）': {'en': 'Youdao Secret Key'},
    '注册地址：https://ai.youdao.com/console/  免费额度 48 万字符/月': {
        'en': 'Register: https://ai.youdao.com/console/  Free quota: 480K chars/month'
    },


    # ===== 预设方案描述 =====
    '最快翻译速度，降低 OCR 分辨率与检测灵敏度': {
        'en': 'Fastest speed, lower OCR resolution and detection sensitivity'
    },
    '速度与准确度平衡，适合大多数场景': {
        'en': 'Balanced speed and accuracy, suitable for most scenarios'
    },
    '最高准确度，高分辨率 OCR，严格检测': {
        'en': 'Highest accuracy, high-res OCR, strict detection'
    },
    '选择预设方案，一键应用对应的性能与翻译参数': {
        'en': 'Choose a preset to apply performance and translation parameters'
    },
    '点击选择预设方案，自动覆盖性能页中的相关参数。': {
        'en': 'Click to select a preset. Related parameters in the Performance tab will be overridden.'
    },


    # ===== 黄金级引擎 =====
    '可用': {'en': 'Available'},
    '未安装': {'en': 'Not Installed'},
    '缓存可用': {'en': 'Cache Available'},
    '缓存缺失': {'en': 'Cache Missing'},
    '多尺度可用': {'en': 'Multi-scale Available'},
    '多尺度缺失': {'en': 'Multi-scale Missing'},
    '黄金级引擎通过 DXGI 高速截图、增量 OCR、多尺度识别与翻译缓存，显著提升全屏翻译的速度与准确率。若关闭所有开关，将回退到旧的 mss + RapidOCR 方案。': {
        'en': 'The Gold Engine significantly improves fullscreen translation speed and accuracy through DXGI fast capture, incremental OCR, multi-scale recognition, and translation cache. If all options are disabled, it falls back to the legacy mss + RapidOCR solution.'
    },
    '未安装 dxcam，无法使用 DXGI 引擎': {
        'en': 'dxcam not installed. DXGI engine unavailable.'
    },
    '依赖模块未安装，无法启用': {
        'en': 'Dependency not installed. Cannot enable.'
    },
    'SQLite 持久化缓存翻译结果，重复内容 0 延迟': {
        'en': 'SQLite persistent cache for translation results. Zero latency for repeated content.'
    },
    '增量 OCR（脏矩形）': {'en': 'Incremental OCR (Dirty Rect)'},
    '仅识别屏幕变化区域，全屏翻译速度提升显著': {
        'en': 'Only recognizes changed screen areas. Significantly speeds up fullscreen translation.'
    },
    '低分辨率快速检测 + 小字体区域高清重识别': {
        'en': 'Low-res fast detection + high-res re-recognition for small font areas'
    },
    '连续多帧确认文本稳定性，过滤 OCR 单帧抖动': {
        'en': 'Confirms text stability across multiple frames, filtering single-frame OCR jitter'
    },


    # ===== 性能页滑块 =====
    '时空滤波确认帧数': {'en': 'Temporal Filter Confirm Frames'},
    '连续多少帧识别到相同文本才输出；1=立即输出，3=最稳定但延迟略增': {
        'en': 'Consecutive frames with same text before output. 1=instant, 3=most stable but slightly delayed'
    },
    '增量 OCR 的检测网格大小；越小越精细但 CPU 占用更高': {
        'en': 'Detection grid size for incremental OCR. Smaller = finer but higher CPU usage'
    },
    '像素差均值超过此值才判定为变化；越小越敏感，越大越抗噪': {
        'en': 'Pixel difference threshold for change detection. Smaller = more sensitive, larger = more noise-resistant'
    },
    '低分辨率检测阶段的目标宽度；越小越快但可能漏小字': {
        'en': 'Target width for low-res detection. Smaller = faster but may miss small text'
    },
    'OCR 参数 - 全屏模式': {'en': 'OCR Parameters - Fullscreen'},
    '分辨率上限 (像素)': {'en': 'Max Resolution (px)'},
    '更小 = 更快，但可能降低小字识别率；1088~1280 为推荐范围': {
        'en': 'Smaller = faster, but may reduce small text recognition. Recommended: 1088-1280'
    },
    '检测阈值 (box_thresh)': {'en': 'Detection Threshold (box_thresh)'},
    '越高 = 越快但可能漏字；0.50~0.65 为推荐范围': {
        'en': 'Higher = faster but may miss text. Recommended: 0.50-0.65'
    },
    '框扩展比 (unclip_ratio)': {'en': 'Box Expansion Ratio (unclip_ratio)'},
    '检测框扩展倍数；1.5~2.0 为推荐范围': {
        'en': 'Detection box expansion factor. Recommended: 1.5-2.0'
    },
    '文本置信度 (text_score)': {'en': 'Text Confidence (text_score)'},
    '低于此值的识别结果被过滤；0.40~0.55 为推荐范围': {
        'en': 'Results below this value are filtered. Recommended: 0.40-0.55'
    },
    '结果过滤阈值 (conf)': {'en': 'Result Filter Threshold (conf)'},
    'OCR 置信度低于此值的结果被丢弃；0.30~0.50 为推荐范围': {
        'en': 'OCR results below this confidence are discarded. Recommended: 0.30-0.50'
    },
    'OCR 参数 - 字幕模式（选区/窗口）': {'en': 'OCR Parameters - Subtitle (Region/Window)'},
    '字幕区域小，640~960px 足够且更快': {
        'en': 'Subtitle areas are small. 640-960px is sufficient and faster'
    },
    '字幕字体大，可用高阈值加速；0.60~0.70 为推荐范围': {
        'en': 'Subtitle fonts are large. Higher threshold speeds up. Recommended: 0.60-0.70'
    },
    '字幕字体大，减少框扩展加速；1.3~1.8 为推荐范围': {
        'en': 'Subtitle fonts are large. Less expansion speeds up. Recommended: 1.3-1.8'
    },
    '0.45~0.55 为推荐范围': {'en': 'Recommended: 0.45-0.55'},
    '字幕模式循环间隔 (ms)': {'en': 'Subtitle Loop Interval (ms)'},
    '选区/窗口模式的基础检测间隔；越小越快但 CPU 占用越高': {
        'en': 'Base detection interval for region/window mode. Smaller = faster but higher CPU'
    },
    '全屏模式循环间隔 (ms)': {'en': 'Fullscreen Loop Interval (ms)'},
    '全屏模式的基础检测间隔': {'en': 'Base detection interval for fullscreen mode'},
    '画面变化敏感度 (MAD阈值)': {'en': 'Frame Change Sensitivity (MAD Threshold)'},
    '全屏模式专用；越小越敏感（2=极敏感，8=迟钝）；字幕模式跳过此检测': {
        'en': 'Fullscreen only. Smaller = more sensitive (2=very sensitive, 8=sluggish). Skipped in subtitle mode.'
    },
    '帧确认数': {'en': 'Frame Confirm Count'},
    '连续多少帧变化才触发翻译；1=立即触发，2=避免单帧噪声；字幕模式固定为1': {
        'en': 'Consecutive changed frames before translation. 1=instant, 2=avoids single-frame noise. Fixed to 1 in subtitle mode.'
    },
    '段落合并算法': {'en': 'Paragraph Merge Algorithm'},
    '相对行距阈值 (rel_gap)': {'en': 'Relative Line Gap Threshold (rel_gap)'},
    '行距/行高的最大比值；1.0=紧贴，1.5=宽松，2.0=极宽松；越大越容易合并': {
        'en': 'Max ratio of line gap to line height. 1.0=tight, 1.5=loose, 2.0=very loose. Larger = easier to merge.'
    },
    '硬断阈值 (hard_cut)': {'en': 'Hard Break Threshold (hard_cut)'},
    '行距超过此值时绝对断开；应大于相对行距阈值': {
        'en': 'Absolute break when line gap exceeds this value. Should be larger than relative gap threshold.'
    },
    '左缩进差阈值 (rel_indent)': {'en': 'Left Indent Diff Threshold (rel_indent)'},
    '左缩进差/行高的最大比值；1.5=允许1.5倍行高的缩进差': {
        'en': 'Max ratio of indent diff to line height. 1.5=allows 1.5x line height indent diff.'
    },
    '字号差阈值 (size_diff)': {'en': 'Font Size Diff Threshold (size_diff)'},
    '相邻行字号差最大比值；0.4=允许40%字号差异': {
        'en': 'Max font size ratio between adjacent lines. 0.4=allows 40% size difference.'
    },
    '水平重叠阈值 (x_overlap)': {'en': 'Horizontal Overlap Threshold (x_overlap)'},
    '相邻行水平重叠最小比值；0.45=需45%重叠才合并': {
        'en': 'Min horizontal overlap ratio between adjacent lines. 0.45=requires 45% overlap to merge.'
    },
    '{v}帧': {'en': '{v} frames'},


    # ===== 界面页补充 =====
    '匹配原字体大小': {'en': 'Match Original Font Size'},
    '背景不透明度': {'en': 'Background Opacity'},
    '弹层背景透明度，值越大越不透明；85% 为默认': {
        'en': 'Overlay background transparency. Higher = more opaque. Default: 85%'
    },
    '翻译文字大小缩放；100% = 与原字号完全一致': {
        'en': 'Translation text size scale. 100% = same as original'
    },
    '背景圆角': {'en': 'Background Radius'},
    '弹层背景圆角大小；0 = 直角，10 = 中等圆角': {
        'en': 'Overlay background corner radius. 0=square, 10=medium round'
    },
    '水平边距 (X)': {'en': 'Horizontal Padding (X)'},
    '弹层左右内边距；值越大越宽': {
        'en': 'Left/right padding of overlay. Larger = wider'
    },
    '垂直边距 (Y)': {'en': 'Vertical Padding (Y)'},
    '弹层上下内边距；值越大越高': {
        'en': 'Top/bottom padding of overlay. Larger = taller'
    },
    '弹层最小间距': {'en': 'Overlay Min Gap'},
    '相邻弹层之间的最小距离；防止叠加': {
        'en': 'Min distance between adjacent overlays. Prevents overlapping.'
    },
    '位置复用容差': {'en': 'Position Reuse Tolerance'},
    '同位置文字判定距离；值越大越容易复用旧标签（减少闪烁）': {
        'en': 'Distance threshold for same-position text. Larger = easier to reuse old labels (less flicker)'
    },
    '快捷键': {'en': 'Shortcuts'},
    '开始/停止翻译': {'en': 'Start/Stop Translation'},
    '停止当前翻译任务': {'en': 'Stop current translation task'},


    # ===== 托盘与状态补充 =====
    '时译 - 实时屏幕翻译': {'en': 'ShiYi - Real-time Translation'},
    '显示设置窗口': {'en': 'Show Settings Window'},
    '开始/停止翻译 (F6)': {'en': 'Start/Stop Translation (F6)'},
    '已最小化到托盘': {'en': 'Minimized to tray'},
    '翻译进度 {done}/{total} ({pct}%)': {'en': 'Progress {done}/{total} ({pct}%)'},
    '错误: {err}': {'en': 'Error: {err}'},
    '🔄  重新选框': {'en': '🔄  Reselect region'},
    '🔄  重新选择窗口': {'en': '🔄  Reselect window'},


    # ===== 开发者页 =====
    '开发者选项': {'en': 'Developer Options'},
    '以下选项用于开发者调试或发布前恢复出厂状态，普通用户请勿使用。': {
        'en': 'These options are for developer debugging or factory reset before release. Not for regular users.'
    },
    '恢复出厂设置': {'en': 'Factory Reset'},
    '将应用恢复到首次启动时的状态：\n• 清空所有配置（翻译源密钥、参数设置等）\n• 清空翻译结果缓存（SQLite）\n• 所有参数恢复默认值\n• 当前设置面板立即刷新': {
        'en': 'Restore the app to first-launch state:\n• Clear all settings (provider keys, parameters, etc.)\n• Clear translation result cache (SQLite)\n• All parameters restored to defaults\n• Settings panel refreshes immediately'
    },
    '确认恢复出厂设置？': {'en': 'Confirm Factory Reset?'},
    '此操作将清空所有设置和翻译缓存。\n\n请确认：\n• 所有翻译源 API 密钥将被删除\n• 所有自定义参数将恢复默认\n• 翻译缓存数据库将清空\n\n此操作无法撤销，是否继续？': {
        'en': 'This will clear all settings and translation cache.\n\nConfirm:\n• All API keys will be deleted\n• All custom parameters restored to defaults\n• Translation cache database will be cleared\n\nThis cannot be undone. Continue?'
    },
    '已恢复出厂设置': {'en': 'Factory Reset Complete'},
    '所有设置已恢复为默认值。': {
        'en': 'All settings have been restored to defaults.'
    },
    '调试信息': {'en': 'Debug Info'},
}

# 初始化语言
init_language()
