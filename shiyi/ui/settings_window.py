"""设置窗口 - 主页三模式 + 左导航设置面板"""

import os

from PySide6.QtCore import Qt, QTimer, QSize, QRect, QPropertyAnimation, QEasingCurve, Signal
from PySide6.QtGui import QFont, QColor, QPainter, QPen, QBrush, QPixmap, QIcon, QLinearGradient, QAction
from PySide6.QtWidgets import (
    QWidget, QLabel, QVBoxLayout, QPushButton, QComboBox, QHBoxLayout,
    QSystemTrayIcon, QMenu, QFrame, QRadioButton, QButtonGroup,
    QInputDialog, QMessageBox, QLineEdit, QDialog,
    QGridLayout, QCheckBox, QSlider, QScrollArea, QSizePolicy
)

from shiyi.config import config, save_config, DEFAULT_CONFIG, PRESETS, PROJECT_ROOT
from shiyi.i18n import tr
from shiyi.translation import PROVIDERS, translate_one, translate_pool
from shiyi.capture import (
    enum_visible_windows, capture_fullscreen, capture_region,
    get_window_rect, frame_hash, frame_hash_distance
)
from shiyi.logo import load_logo_icon, load_logo_icon_tight

# 黄金级引擎可用性检测（仅用于设置页显示状态）
try:
    from shiyi.dxgi_capture import is_available as _dxgi_is_available
    _DXGI_AVAILABLE = _dxgi_is_available()
except ImportError:
    _DXGI_AVAILABLE = False
try:
    from shiyi.translate_cache import get_batch as _cache_get_batch  # noqa: F401
    _CACHE_AVAILABLE = True
except ImportError:
    _CACHE_AVAILABLE = False
try:
    from shiyi.ocr_advanced import multi_scale_ocr  # noqa: F401
    _ADV_OCR_AVAILABLE = True
except ImportError:
    _ADV_OCR_AVAILABLE = False


# ============================================================
# 对话框辅助：修复 WA_TranslucentBackground 主窗口弹出黑窗问题
# ============================================================
# 根因：主窗口设置了 WA_TranslucentBackground，导致其子 QMessageBox /
# QInputDialog 在 Windows DWM 中被当作透明窗口渲染 → 显示为黑色。
# 解决：对话框仍挂在父窗口下（保持模态 & 置顶），但通过强制清除透明
#       属性 + 应用不透明背景样式来覆盖继承的透明渲染。

_DIALOG_QSS = """
QMessageBox, QInputDialog, QDialog {
    background-color: #ffffff;
    border: 1px solid #d0d5dd;
    border-radius: 6px;
}
QLabel { color: #1a2736; }
QPushButton {
    background-color: #f2f4f7;
    border: 1px solid #d0d5dd;
    border-radius: 4px;
    padding: 6px 20px;
    color: #1a2736;
    min-width: 70px;
}
QPushButton:hover { background-color: #e5e8ec; }
QPushButton:pressed { background-color: #d5d9de; }
QComboBox {
    background: #fff;
    border: 1px solid #d0d5dd;
    border-radius: 4px;
    padding: 4px 8px;
    color: #1a2736;
}
QComboBox::drop-down { border: none; }
QLineEdit {
    background: #fff;
    border: 1px solid #d0d5dd;
    border-radius: 4px;
    padding: 4px 8px;
    color: #1a2736;
}
"""


def _center_dialog_on_parent(dlg, parent):
    """将对话框居中到父窗口屏幕位置"""
    if parent is None:
        return
    try:
        pw = parent.frameGeometry()
        cx = pw.center().x()
        cy = pw.center().y()
        cw = dlg.sizeHint()
        dlg.move(cx - cw.width() // 2, cy - cw.height() // 2)
    except Exception:
        pass


def _force_opaque_topmost(dlg):
    """强制对话框：独立顶层 + 不透明背景 + 显示前置

    根因 1：主窗口设置了 WA_TranslucentBackground，在 Windows DWM 下
    子窗口无法真正脱离透明渲染，必须让对话框成为独立顶层窗口。
    根因 2：主窗口设置了 WindowStaysOnTopHint，对话框必须同样设置
    该标志，否则会被主窗口遮挡而看不见，导致“弹窗失效 / 主窗口卡死”
    （ApplicationModal 阻塞了事件循环，但对话框被遮住无法操作）。
    必须在 show() / exec() 之前调用 setWindowFlags，避免运行中改
    flags 触发原生窗口重建导致闪烁或崩溃。
    注意：PySide6 中 QPalette 的枚举属性名变为小写（QPalette.Window →
    QPalette.window），直接用 setStyleSheet 设置背景即可，无需 QPalette。
    """
    # 关键：在 show() 之前设置 flags（包含置顶），避免运行中改 flags
    dlg.setWindowFlags(dlg.windowFlags() | Qt.WindowStaysOnTopHint | Qt.Window)
    dlg.setAttribute(Qt.WA_TranslucentBackground, False)
    dlg.setAttribute(Qt.WA_NoSystemBackground, False)
    dlg.setAutoFillBackground(True)
    # 不透明背景通过 QSS 控制，避免 PySide6/PyQt5 间 QPalette 枚举名差异
    dlg.setStyleSheet(_DIALOG_QSS)
    # 设为应用模态，阻塞主窗口直到对话框关闭
    dlg.setWindowModality(Qt.ApplicationModal)


def _show_message_box(parent, icon, title, text, buttons=QMessageBox.Ok, default=QMessageBox.Ok):
    """包装 QMessageBox：独立顶层窗口 + 置顶 + 不透明背景

    注意：PySide6 中 QMessageBox(icon, title, text, buttons, parent) 这种
    5 位置参数的 PyQt5 写法已不再支持 —— icon/title/text 之后有 `/`
    位置参数分隔符，buttons 与 parent 必须用关键字传。
    为避免版本差异引发 TypeError（弹窗静默失败），统一改用 setter。

    关键：parent 必须传入（不能为 None），否则在 Windows DWM 下与
    透明无边框主窗口的 z-order 不可控，对话框可能被遮挡。
    """
    msg = QMessageBox(parent=parent)
    msg.setIcon(icon)
    msg.setWindowTitle(title)
    msg.setText(text)
    msg.setStandardButtons(buttons)
    msg.setDefaultButton(default)
    _force_opaque_topmost(msg)
    _center_dialog_on_parent(msg, parent)
    return msg.exec()


def _show_input_dialog(parent, title, label, items=None, default=0, editable=False):
    """包装 QInputDialog：独立顶层窗口 + 置顶 + 不透明背景"""
    dlg = QInputDialog(parent=None)
    dlg.setWindowTitle(title)
    dlg.setLabelText(label)
    if items is not None:
        dlg.setComboBoxItems(items)
        # 关键：让 ComboBox 不可编辑（与 editable 参数语义一致）
        # PySide6 中 setComboBoxItems 默认会让 ComboBox 可编辑，需显式关闭
        dlg.setComboBoxEditable(editable)
        if items and 0 <= default < len(items):
            dlg.setTextValue(items[default])
    _force_opaque_topmost(dlg)
    _center_dialog_on_parent(dlg, parent)
    result = dlg.exec()
    return dlg.textValue(), result == QDialog.Accepted


from shiyi.worker import TranslationWorker, reset_dedup_state
from shiyi.hotkeys import GlobalHotkeyManager
from shiyi.ui.overlay import TranslationOverlay
from shiyi.ui.region_selector import RegionSelector
from shiyi.ui.text_extract_dialog import FloatingActionBar, TextExtractDialog


# ============================================================
# 品牌配置
# ============================================================

_PROVIDER_COLORS = {
    'local':       '#0E9F6E',
    'ai':           '#10A37F',
    'baidu':       '#2932E1',
    'youdao':      '#E8380D',
    'deepl':       '#0F2B46',
    'google_free': '#4285F4',
    'mymemory':    '#7B1FA2',
}
_PROVIDER_SHORT = {
    'local':       '本地',
    'ai':           'AI',
    'baidu':       'du',
    'youdao':      'yd',
    'deepl':       'D',
    'google_free': 'G',
    'mymemory':    'M',
}


# ============================================================
# 自定义圆角带阴影容器：替代 QGraphicsDropShadowEffect
# ============================================================

class _RoundedShadowFrame(QFrame):
    """自定义绘制圆角+外阴影的 QFrame。

    目的：替换 QGraphicsDropShadowEffect。
    问题背景：QGraphicsDropShadowEffect + WA_TranslucentBackground 在
    Windows 平台下存在致命的脏矩形残影 bug —— 当子控件 hover/切状态
    触发 setStyleSheet 重绘时，原绘制位置会残留旧内容（看起来像"复制了一份"）。
    解决方式：在 paintEvent 中：
      1. 用 CompositionMode_Clear 先把自身区域彻底清成透明
      2. 绘制多层柔和阴影（QGraphicsDropShadow 的模糊本质就是多层渐变叠加）
      3. 绘制内部圆角渐变背景（相当于 QSS 中 QFrame#container 的样式）
    """

    SHADOW_MARGIN = 24          # 外阴影边距（比模糊半径稍大，防止阴影被裁）
    BORDER_RADIUS = 20          # 圆角半径（与设计保持一致）
    SHADOW_BLUR = 40            # 阴影模糊扩散
    SHADOW_OFFSET_Y = 8         # 阴影垂直偏移
    SHADOW_COLOR = QColor(74, 144, 226, 55)  # 蓝色调阴影

    def __init__(self, parent=None):
        super().__init__(parent)
        # 自身也不接受系统背景，所有绘制都由 paintEvent 完成
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setObjectName('roundedShadowFrame')

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)

        w, h = self.width(), self.height()
        margin = self.SHADOW_MARGIN
        r = self.BORDER_RADIUS

        # Step 1: 清屏（防止 QWidget 自带的背景合成产生残影）
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.fillRect(self.rect(), QBrush(QColor(0, 0, 0, 0)))
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)

        # Step 2: 绘制外阴影 —— 用 6 层逐渐透明的圆角矩形模拟高斯模糊
        # 原理：QGraphicsDropShadowEffect 的 blur 本质就是多层同心圆角叠加
        content_rect = QRect(margin, margin,
                             w - 2 * margin, h - 2 * margin)
        layers = [
            (self.SHADOW_BLUR,     0.10),
            (self.SHADOW_BLUR//2,  0.16),
            (self.SHADOW_BLUR//3,  0.24),
            (self.SHADOW_BLUR//5,  0.32),
            (6,                    0.24),
            (3,                    0.18),
        ]
        sh_r = self.SHADOW_COLOR.red()
        sh_g = self.SHADOW_COLOR.green()
        sh_b = self.SHADOW_COLOR.blue()
        for expand, alpha in layers:
            alpha_int = int(self.SHADOW_COLOR.alpha() * alpha * 1.6)
            col = QColor(sh_r, sh_g, sh_b, min(255, alpha_int))
            p.setBrush(QBrush(col))
            p.setPen(Qt.NoPen)
            shadow_rect = content_rect.adjusted(
                -expand, -expand + self.SHADOW_OFFSET_Y,
                expand, expand + self.SHADOW_OFFSET_Y
            )
            p.drawRoundedRect(shadow_rect, r + expand * 0.6, r + expand * 0.6)

        # Step 3: 绘制内部圆角渐变背景（与原 QSS 保持一致）
        grad_start = QColor(246, 249, 252)
        grad_end = QColor(238, 243, 249)
        lg = QLinearGradient(0, 0, 0, h)
        lg.setColorAt(0.0, grad_start)
        lg.setColorAt(1.0, grad_end)
        p.setBrush(QBrush(lg))
        # 再画一个极细的白色内描边
        p.setPen(QPen(QColor(255, 255, 255, 180), 1))
        p.drawRoundedRect(content_rect, r, r)

        p.end()

    def get_content_margins(self):
        """返回内部内容区域的 margin（调用方布局使用）"""
        return self.SHADOW_MARGIN, self.SHADOW_MARGIN, self.SHADOW_MARGIN, self.SHADOW_MARGIN


# ============================================================
# 图标绘制
# ============================================================

def _load_provider_icon(provider_key, size=40):
    """优先从 assets/providers/ 加载图标，回退到代码绘制

    支持的图标格式：.png / .jpg / .jpeg / .ico / .svg
    命名规则：{provider_key}.png，如 baidu.png, deepl.png, ai.png
    """
    providers_dir = os.path.join(PROJECT_ROOT, 'assets', 'providers')
    for ext in ('.png', '.jpg', '.jpeg', '.ico'):
        p = os.path.join(providers_dir, f'{provider_key}{ext}')
        if os.path.exists(p):
            pm = QPixmap(p)
            if not pm.isNull():
                return QIcon(pm.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation))
    # 回退：代码绘制彩色圆形 + 缩写
    color = QColor(_PROVIDER_COLORS.get(provider_key, '#4a90e2'))
    text = _PROVIDER_SHORT.get(provider_key, '?')
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setBrush(QBrush(color))
    p.setPen(Qt.NoPen)
    p.drawEllipse(0, 0, size, size)
    p.setPen(QPen(QColor('white')))
    font = QFont('Arial', max(10, int(size * 0.4)), QFont.Bold)
    p.setFont(font)
    p.drawText(pix.rect(), Qt.AlignCenter, text)
    p.end()
    return QIcon(pix)


def _make_mode_icon(mode, size=56, color='#4a90e2'):
    """绘制三模式图标，color 控制图标主色"""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)

    c = QColor(color)
    pen = QPen(c, max(2, int(size * 0.05)))
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    m = int(size * 0.22)
    iw = size - 2 * m

    if mode == 'fullscreen':
        h = int(iw * 0.6)
        p.drawRoundedRect(m, m, iw, h, 3, 3)
        # 底部两个小支架
        p.setBrush(QBrush(c))
        leg_w = max(2, int(size * 0.06))
        leg_h = max(2, int(size * 0.05))
        cx = m + iw // 2
        p.drawRect(cx - leg_w - 1, m + h + 1, leg_w, leg_h)
        p.drawRect(cx + 1, m + h + 1, leg_w, leg_h)
    elif mode == 'window':
        p.drawRoundedRect(m, m, iw, iw, 3, 3)
        p.setBrush(QBrush(c))
        p.drawRect(m, m, iw, max(3, int(size * 0.1)))
    elif mode == 'extract':
        p.drawRoundedRect(m + 2, m, iw - 4, iw, 3, 3)
        line_pen = QPen(c, max(2, int(size * 0.045)))
        p.setPen(line_pen)
        for frac, w_frac in ((0.30, 0.56), (0.52, 0.56), (0.74, 0.36)):
            y_ln = m + int(iw * frac)
            p.drawLine(m + 7, y_ln, m + 7 + int(iw * w_frac), y_ln)
    else:
        dash = QPen(c, max(1.5, size * 0.035), Qt.DashLine)
        p.setPen(dash)
        p.drawRect(m, m, iw, iw)
        p.setPen(pen)
        c2 = max(3, int(size * 0.06))
        lines = [
            (m, m, m + c2, m), (m, m, m, m + c2),
            (m + iw, m, m + iw - c2, m), (m + iw, m, m + iw, m + c2),
            (m, m + iw, m + c2, m + iw), (m, m + iw, m, m + iw - c2),
            (m + iw, m + iw, m + iw - c2, m + iw), (m + iw, m + iw, m + iw, m + iw - c2),
        ]
        for x1, y1, x2, y2 in lines:
            p.drawLine(x1, y1, x2, y2)
    p.end()
    return QIcon(pix)


def _make_gear_icon(size=20):
    """绘制简洁齿轮图标"""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    cx, cy = size / 2, size / 2
    outer_r = size * 0.42
    inner_r = size * 0.22
    pen = QPen(QColor('#888'), max(1.5, size * 0.08))
    p.setPen(pen)
    p.drawEllipse(int(cx - outer_r), int(cy - outer_r), int(outer_r * 2), int(outer_r * 2))
    p.drawEllipse(int(cx - inner_r), int(cy - inner_r), int(inner_r * 2), int(inner_r * 2))
    for i, (dx, dy) in enumerate([
        (outer_r - 1, -2), (outer_r - 1, 2),
        (-2, outer_r - 1), (2, outer_r - 1),
        (-outer_r + 1, -2), (-outer_r + 1, 2),
        (-2, -outer_r + 1), (2, -outer_r + 1),
    ]):
        x1 = int(cx + dx)
        y1 = int(cy + dy)
        if i % 2 == 0:
            x2 = x1 + 3 if dx > 0 else x1 - 3 if dx < 0 else x1
            y2 = y1
        else:
            x2 = x1
            y2 = y1 + 3 if dy > 0 else y1 - 3 if dy < 0 else y1
        p.drawLine(x1, y1, x2, y2)
    p.end()
    return QIcon(pix)


def _draw_nav_icon(icon_type, size=22, color='#6b7785'):
    """绘制左侧导航图标，color 控制图标主色"""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    c = QColor(color)
    pen = QPen(c, 2)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if icon_type == 'provider':
        # 翻译源：语言翻译图标
        p.drawRoundedRect(1, 2, 14, 11, 2, 2)
        p.setBrush(QBrush(c))
        p.setPen(Qt.NoPen)
        p.drawRect(4, 5, 2, 5)
        p.drawRect(10, 7, 2, 5)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(c, 2))
        # 箭头
        p.drawLine(14, 4, 18, 4)
        p.drawLine(16, 2, 18, 4)
        p.drawLine(16, 6, 18, 4)
    elif icon_type == 'perf':
        # 性能：仪表盘
        cx, cy = size / 2, size - 4
        r = 7
        p.drawArc(int(cx - r), int(cy - r - 2), int(r * 2), int(r * 2), 200 * 16, 140 * 16)
        p.setBrush(QBrush(c))
        p.setPen(Qt.NoPen)
        p.drawEllipse(int(cx - 1.5), int(cy - r - 4), 3, 3)
    elif icon_type == 'ui':
        # 界面：窗口
        light_c = QColor(color)
        light_c.setAlpha(60)
        p.setBrush(QBrush(light_c))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(2, 2, 18, 16, 3, 3)
        p.setBrush(QBrush(c))
        p.drawEllipse(4, 5, 2, 2)
        p.drawEllipse(7, 5, 2, 2)
        p.drawEllipse(10, 5, 2, 2)
        p.setBrush(Qt.NoBrush)
        sep_c = QColor(color)
        sep_c.setAlpha(80)
        p.setPen(QPen(sep_c, 1))
        p.drawLine(2, 9, 20, 9)

    p.end()
    return QIcon(pix)


# ============================================================
# 模式卡片
# ============================================================

class ModeCard(QFrame):
    clicked = Signal(str)

    def __init__(self, mode_key, title, desc, parent=None):
        super().__init__(parent)
        self.mode_key = mode_key
        self._selected = False
        self.setObjectName(f'modeCard_{mode_key}')
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(140)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 10)
        layout.setSpacing(5)
        layout.setAlignment(Qt.AlignHCenter | Qt.AlignTop)

        # 顶部图标胶囊（更大，让细节清晰）
        self.icon_wrap = QFrame()
        self.icon_wrap.setObjectName(f'iconWrap_{mode_key}')
        self.icon_wrap.setFixedSize(64, 64)
        icon_wrap_lay = QVBoxLayout(self.icon_wrap)
        icon_wrap_lay.setContentsMargins(0, 0, 0, 0)
        icon_wrap_lay.setAlignment(Qt.AlignCenter)
        self._icon_white = _make_mode_icon(mode_key, 52, color='#ffffff')
        self._icon_blue = _make_mode_icon(mode_key, 52, color='#4a90e2')
        self.icon_label = QLabel()
        self.icon_label.setAlignment(Qt.AlignCenter)
        icon_wrap_lay.addWidget(self.icon_label)
        layout.addWidget(self.icon_wrap, 0, Qt.AlignCenter)

        title_l = QLabel(title)
        title_l.setFont(QFont('Microsoft YaHei', 11, QFont.Bold))
        title_l.setAlignment(Qt.AlignCenter)
        layout.addWidget(title_l)

        desc_l = QLabel(desc)
        desc_l.setFont(QFont('Microsoft YaHei', 8))
        desc_l.setStyleSheet('color: #8a95a3;')
        desc_l.setAlignment(Qt.AlignCenter)
        layout.addWidget(desc_l)

        self._update_style()

    def set_selected(self, selected):
        self._selected = selected
        self._update_style()

    def _update_style(self):
        key = self.mode_key
        obj = self.objectName()
        if self._selected:
            self.setStyleSheet(f'''
                ModeCard#{obj} {{
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 #ffffff, stop:1 #eef5ff);
                    border: 2px solid #4a90e2;
                    border-radius: 16px;
                }}
                ModeCard#{obj} > QLabel {{ background: transparent; color: #2a3540; }}
                ModeCard#{obj} QFrame#iconWrap_{key} {{
                    background: #4a90e2;
                    border-radius: 16px;
                }}
                ModeCard#{obj} QFrame#iconWrap_{key} QLabel {{ background: transparent; }}
            ''')
            self.icon_label.setPixmap(self._icon_white.pixmap(52, 52))
        else:
            self.setStyleSheet(f'''
                ModeCard#{obj} {{
                    background: #ffffff;
                    border: 1.5px solid #e4e8ed;
                    border-radius: 16px;
                }}
                ModeCard#{obj}:hover {{
                    background: #f5f8fc;
                    border: 1.5px solid #c5d8ed;
                }}
                ModeCard#{obj} > QLabel {{ background: transparent; color: #2a3540; }}
                ModeCard#{obj} QFrame#iconWrap_{key} {{
                    background: #eef3f9;
                    border-radius: 16px;
                }}
                ModeCard#{obj} QFrame#iconWrap_{key} QLabel {{ background: transparent; }}
            ''')
            self.icon_label.setPixmap(self._icon_blue.pixmap(52, 52))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.mode_key)
            event.accept()
        super().mousePressEvent(event)


# ============================================================
# 设置面板（左导航）
# ============================================================

class NavButton(QFrame):
    clicked = Signal()

    def __init__(self, icon_type, text, parent=None):
        super().__init__(parent)
        self._selected = False
        self._icon_type = icon_type
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(42)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(0)

        # 选中态左边条
        self.indicator = QFrame()
        self.indicator.setFixedWidth(3)
        self.indicator.setStyleSheet('background: #4a90e2; border-radius: 2px;')
        self.indicator.hide()
        lay.addWidget(self.indicator)

        # 内容器
        inner = QHBoxLayout()
        inner.setContentsMargins(10, 6, 14, 6)
        inner.setSpacing(10)

        self.icon_lbl = QLabel()
        self.icon_lbl.setFixedSize(22, 22)
        self._icon_gray = _draw_nav_icon(icon_type, 22, color='#6b7785')
        self._icon_blue = _draw_nav_icon(icon_type, 22, color='#4a90e2')
        self.icon_lbl.setPixmap(self._icon_gray.pixmap(22, 22))
        inner.addWidget(self.icon_lbl)
        self.text_lbl = QLabel(text)
        self.text_lbl.setFont(QFont('Microsoft YaHei', 10))
        inner.addWidget(self.text_lbl)
        inner.addStretch()

        lay.addLayout(inner, 1)

        self._update_style()

    def set_selected(self, selected):
        self._selected = selected
        self._update_style()

    def _update_style(self):
        if self._selected:
            self.indicator.show()
            self.setStyleSheet('''
                NavButton {
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                        stop:0 #eaf3fc, stop:1 #f4f8fd);
                    border: none;
                    border-radius: 10px;
                }
                NavButton > QLabel { background: transparent; color: #4a90e2; }
            ''')
            self.text_lbl.setFont(QFont('Microsoft YaHei', 10, QFont.Bold))
            self.icon_lbl.setPixmap(self._icon_blue.pixmap(22, 22))
        else:
            self.indicator.hide()
            self.setStyleSheet('''
                NavButton {
                    background: transparent;
                    border: none;
                    border-radius: 10px;
                }
                NavButton:hover {
                    background: #eef3f9;
                }
                NavButton > QLabel { background: transparent; color: #6b7785; }
            ''')
            self.text_lbl.setFont(QFont('Microsoft YaHei', 10))
            self.icon_lbl.setPixmap(self._icon_gray.pixmap(22, 22))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()
        super().mousePressEvent(event)


class SettingsPanel(QFrame):
    def __init__(self, parent=None, on_back=None, logo_icon=None):
        super().__init__(parent)
        self._on_back_callback = on_back
        self._logo_icon = logo_icon
        self.setObjectName('settingsPanel')
        # 与主窗口同样的无残影配置：避免 Windows 下透明窗口背景与 QSS 渐变合成残影
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)
        self.setStyleSheet('''
            QFrame#settingsPanel QLabel { background: transparent; }
            QFrame#settingsPanel QComboBox {
                padding: 7px 12px; border: 1px solid #e0e6ed; border-radius: 8px;
                background: #ffffff; color: #3a3a3a; font-size: 9pt;
            }
            QFrame#settingsPanel QComboBox:hover { border-color: #c5d8ed; background: #f5f8fc; }
            QFrame#settingsPanel QComboBox::drop-down { border: none; width: 20px; }
            QFrame#settingsPanel QComboBox::down-arrow {
                image: none; border-left: 3px solid transparent;
                border-right: 3px solid transparent; border-top: 4px solid #8a95a3;
                margin-right: 6px;
            }
            QFrame#settingsPanel QLineEdit {
                padding: 7px 12px; border: 1px solid #e0e6ed; border-radius: 8px;
                background: #ffffff; color: #3a3a3a; font-size: 9pt;
            }
            QFrame#settingsPanel QLineEdit:focus { border-color: #4a90e2; background: #fafcff; }
            QFrame#settingsPanel QCheckBox { color: #3a3a3a; spacing: 8px; font-size: 9pt; }
            QFrame#settingsPanel QCheckBox::indicator {
                width: 18px; height: 18px; border-radius: 5px;
                border: 1.5px solid #c5cdd6; background: white;
            }
            QFrame#settingsPanel QCheckBox::indicator:checked {
                border-color: #4a90e2; background: #4a90e2;
            }
            QFrame#settingsPanel QCheckBox::indicator:hover {
                border-color: #4a90e2;
            }
            QFrame#settingsPanel QSlider::groove:horizontal {
                border: none; height: 4px; background: #e0e4e8; border-radius: 2px;
            }
            QFrame#settingsPanel QSlider::sub-page:horizontal {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #4a90e2, stop:1 #5ba0f2);
                border-radius: 2px;
            }
            QFrame#settingsPanel QSlider::handle:horizontal {
                background: white; width: 16px; height: 16px; margin: -6px 0;
                border-radius: 8px; border: 2px solid #4a90e2;
            }
            QFrame#settingsPanel QSlider::handle:horizontal:hover {
                border-color: #357abd;
            }
            QFrame#settingsPanel QPushButton#cardBtn {
                background: white; border: 1px solid #e4e8ed;
                border-radius: 12px; padding: 14px 16px;
            }
            QFrame#settingsPanel QPushButton#cardBtn:hover {
                border-color: #c5d8ed; background: #fafcff;
            }
        ''')

        self._provider_btns = {}
        self._nav_buttons = {}
        self._current_tab = 'general'
        self.current_provider = config.get('translation_source', 'baidu')

        self._build_ui()
        self._refresh_provider_ui(self.current_provider)
        self._rebuild_api_form(self.current_provider)

    def paintEvent(self, event):
        """SettingsPanel 的 paintEvent：清透明 + 手动绘制圆角渐变背景。"""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        # Step 1: 清透明
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.fillRect(self.rect(), QBrush(QColor(0, 0, 0, 0)))
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        # Step 2: 绘制圆角渐变背景
        lg = QLinearGradient(0, 0, 0, self.height())
        lg.setColorAt(0.0, QColor(246, 249, 252))
        lg.setColorAt(1.0, QColor(238, 243, 249))
        p.setBrush(QBrush(lg))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(self.rect(), 20, 20)
        p.end()

    def _build_ui(self):
        main_hbox = QHBoxLayout(self)
        main_hbox.setContentsMargins(0, 0, 0, 0)
        main_hbox.setSpacing(0)

        # ============== 左侧导航 ==============
        nav_frame = QFrame()
        nav_frame.setObjectName('navFrame')
        nav_frame.setFixedWidth(140)
        nav_frame.setStyleSheet('''
            QFrame#navFrame {
                background: #ffffff;
                border-radius: 20px 0 0 20px;
                border: none;
            }
        ''')
        nav_lay = QVBoxLayout(nav_frame)
        nav_lay.setContentsMargins(12, 16, 12, 16)
        nav_lay.setSpacing(6)

        # 返回按钮
        back_btn = QPushButton(tr('← 返回'))
        back_btn.setCursor(Qt.PointingHandCursor)
        back_btn.setStyleSheet('''
            QPushButton { color: #4a90e2; background: transparent; border: none;
                         font-size: 10px; padding: 4px; text-align: left; }
            QPushButton:hover { color: #357abd; }
        ''')
        back_btn.clicked.connect(lambda: self._on_back_callback() if self._on_back_callback else self.hide())
        nav_lay.addWidget(back_btn)

        nav_lay.addSpacing(10)

        # 品牌行（直接显示 logo，不带蓝色外框）
        nav_brand_row = QHBoxLayout()
        nav_brand_row.setContentsMargins(2, 0, 2, 0)
        nav_brand_row.setSpacing(8)
        nav_logo_lbl = QLabel()
        nav_logo_lbl.setPixmap(self._logo_icon.pixmap(30, 30))
        nav_logo_lbl.setAlignment(Qt.AlignCenter)
        nav_logo_lbl.setStyleSheet('background: transparent;')
        nav_brand_row.addWidget(nav_logo_lbl)
        nl_txt = QLabel(tr('时译'))
        nl_txt.setFont(QFont('Microsoft YaHei', 12, QFont.Bold))
        nl_txt.setStyleSheet('color: #1a2736; background: transparent;')
        nav_brand_row.addWidget(nl_txt)
        nav_brand_row.addStretch()
        nav_lay.addLayout(nav_brand_row)

        nav_lay.addSpacing(10)

        # 导航项
        for key, text in [('general', tr('常规')), ('provider', tr('翻译源')), ('perf', tr('性能')), ('ui', tr('界面')), ('developer', tr('开发者'))]:
            btn = NavButton(key, text)
            btn.clicked.connect(lambda k=key: self._switch_tab(k))
            self._nav_buttons[key] = btn
            nav_lay.addWidget(btn)

        nav_lay.addStretch()

        # 初始化按钮
        reset_btn = QPushButton(tr('初始化'))
        reset_btn.setCursor(Qt.PointingHandCursor)
        reset_btn.setStyleSheet('''
            QPushButton {
                color: #e74c3c; background: #fdf2f0; border: 1px solid #f5d5d0;
                font-size: 10px; padding: 6px 10px; border-radius: 8px; text-align: center;
            }
            QPushButton:hover { background: #fae4de; color: #c0392b; }
        ''')
        reset_btn.clicked.connect(self._on_reset_defaults)
        nav_lay.addWidget(reset_btn)

        main_hbox.addWidget(nav_frame)

        # 竖分隔线
        sep_v = QFrame()
        sep_v.setFrameShape(QFrame.VLine)
        sep_v.setStyleSheet('color: transparent; background: transparent; max-width: 4px;')
        main_hbox.addWidget(sep_v)

        # ============== 右侧内容区（滚动） ==============
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet('''
            QScrollArea { background: transparent; border: none; }
            QScrollBar:vertical {
                background: transparent; width: 6px; margin: 2px;
            }
            QScrollBar::handle:vertical {
                background: rgba(74,144,226,120); border-radius: 3px; min-height: 30px;
            }
            QScrollBar::handle:vertical:hover { background: rgba(74,144,226,180); }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
        ''')

        content_frame = QFrame()
        content_frame.setStyleSheet('background: transparent;')
        content_frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        content_lay = QVBoxLayout(content_frame)
        content_lay.setContentsMargins(20, 18, 20, 18)
        content_lay.setSpacing(14)

        # 标题栏
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_row.setContentsMargins(0, 0, 0, 0)

        self.tab_title = QLabel(tr('常规'))
        self.tab_title.setFont(QFont('Microsoft YaHei', 15, QFont.Bold))
        self.tab_title.setStyleSheet('color: #1a2736; letter-spacing: 1px;')
        title_row.addWidget(self.tab_title)

        title_row.addStretch()
        content_lay.addLayout(title_row)

        # 动态内容堆叠
        self.content_container = QVBoxLayout()
        self.content_container.setSpacing(10)
        content_lay.addLayout(self.content_container, 1)

        scroll.setWidget(content_frame)
        main_hbox.addWidget(scroll, 1)

        # 初始化导航选中
        self._switch_tab('general')

    # ============== 导航切换 ==============

    def _switch_tab(self, tab_key):
        self._current_tab = tab_key
        for k, btn in self._nav_buttons.items():
            btn.set_selected(k == tab_key)
        # 清空内容
        while self.content_container.count():
            item = self.content_container.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
            elif item.layout():
                while item.layout().count():
                    s = item.layout().takeAt(0)
                    sw = s.widget()
                    if sw is not None:
                        sw.setParent(None)
                        sw.deleteLater()

        if tab_key == 'general':
            self.tab_title.setText(tr('常规'))
            self._build_general_tab()
        elif tab_key == 'provider':
            self.tab_title.setText(tr('翻译源'))
            self._build_provider_tab()
        elif tab_key == 'perf':
            self.tab_title.setText(tr('性能'))
            self._build_perf_tab()
        elif tab_key == 'developer':
            self.tab_title.setText(tr('开发者'))
            self._build_developer_tab()
        else:
            self.tab_title.setText(tr('界面'))
            self._build_ui_tab()

    # ============== 常规页 ==============

    _PRESET_INFO = {
        'fast': {
            'name': '性能',
            'desc': '最快翻译速度，降低 OCR 分辨率与检测灵敏度',
            'detail': 'OCR↓ · 阈值↑ · 间隔↓',
            'color': '#27ae60',
            'bg': '#eafaf1',
        },
        'balanced': {
            'name': '综合',
            'desc': '速度与准确度平衡，适合大多数场景',
            'detail': '中等分辨率 · 标准阈值',
            'color': '#4a90e2',
            'bg': '#eaf3fc',
        },
        'accurate': {
            'name': '精细',
            'desc': '最高准确度，高分辨率 OCR，严格检测',
            'detail': 'OCR↑ · 阈值↓ · 多帧确认↑',
            'color': '#e67e22',
            'bg': '#fef5ea',
        },
    }

    def _build_general_tab(self):
        c = self.content_container

        # 副标题
        sub = QLabel(tr('选择预设方案，一键应用对应的性能与翻译参数'))
        sub.setFont(QFont('Microsoft YaHei', 9))
        sub.setStyleSheet('color: #7a8492;')
        sub.setWordWrap(True)
        sub.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        c.addWidget(sub)

        current_preset = config.get('preset', 'balanced')
        self._preset_radios = {}
        self._preset_cards = {}
        self._preset_group = QButtonGroup(self)
        self._preset_group.setExclusive(True)

        for key in ['fast', 'balanced', 'accurate']:
            info = self._PRESET_INFO[key]
            is_selected = current_preset == key

            card = QFrame()
            card.setObjectName(f'preset_card_{key}')
            card.setFixedHeight(72)
            card.setCursor(Qt.PointingHandCursor)

            card_lay = QHBoxLayout(card)
            card_lay.setContentsMargins(0, 0, 0, 0)
            card_lay.setSpacing(0)

            # 彩色左边条
            strip = QFrame()
            strip.setFixedWidth(5)
            strip.setStyleSheet(f'background: {info["color"]}; border-radius: 2px;')
            card_lay.addWidget(strip)

            # 内容区
            content = QHBoxLayout()
            content.setContentsMargins(14, 10, 14, 10)
            content.setSpacing(10)

            # 文字列
            txt_col = QVBoxLayout()
            txt_col.setSpacing(2)

            t_lbl = QLabel(tr(info['name']))
            t_lbl.setFont(QFont('Microsoft YaHei', 11, QFont.Bold))
            t_lbl.setStyleSheet('color: #2a3540; background: transparent;')
            txt_col.addWidget(t_lbl)

            d_lbl = QLabel(tr(info['desc']))
            d_lbl.setFont(QFont('Microsoft YaHei', 8))
            d_lbl.setStyleSheet('color: #7a8492; background: transparent;')
            d_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            txt_col.addWidget(d_lbl)

            content.addLayout(txt_col, 1)

            # 打勾选择框（QCheckBox + QButtonGroup 实现互斥）
            cb = QCheckBox()
            cb.setChecked(is_selected)
            cb.setCursor(Qt.PointingHandCursor)
            cb.setStyleSheet(f'''
                QCheckBox {{ spacing: 0; }}
                QCheckBox::indicator {{
                    width: 22px; height: 22px; border-radius: 6px;
                    border: 2px solid #c5cdd6; background: white;
                }}
                QCheckBox::indicator:checked {{
                    border: 2px solid {info['color']};
                    background: {info['color']};
                }}
                QCheckBox::indicator:hover {{
                    border-color: {info['color']};
                }}
            ''')
            self._preset_group.addButton(cb)
            self._preset_radios[key] = cb
            content.addWidget(cb)

            card_lay.addLayout(content, 1)

            self._preset_cards[key] = card
            self._update_preset_card_style(key)

            # 点击卡片任意位置都可选择
            card.mousePressEvent = lambda e, k=key: self._select_preset(k)
            c.addWidget(card)

        # 提示
        tip = QLabel(tr('点击选择预设方案，自动覆盖性能页中的相关参数。'))
        tip.setFont(QFont('Microsoft YaHei', 8))
        tip.setStyleSheet('color: #a0aab8; background: transparent;')
        tip.setWordWrap(True)
        c.addWidget(tip)

    def _update_preset_card_style(self, key):
        """更新预设卡片样式（选中/未选中）"""
        info = self._PRESET_INFO[key]
        card = self._preset_cards[key]
        rb = self._preset_radios[key]
        if rb.isChecked():
            card.setStyleSheet(f'''
                QFrame#preset_card_{key} {{
                    background: {info['bg']};
                    border-radius: 12px;
                    border: 1.5px solid {info['color']};
                }}
            ''')
        else:
            card.setStyleSheet(f'''
                QFrame#preset_card_{key} {{
                    background: #ffffff;
                    border-radius: 12px;
                    border: 1px solid #e4e8ed;
                }}
                QFrame#preset_card_{key}:hover {{
                    border: 1px solid {info['color']};
                    background: #fafcff;
                }}
            ''')

    def _select_preset(self, key):
        """选择预设方案并立即应用"""
        self._preset_radios[key].setChecked(True)
        # 更新所有卡片样式
        for k in self._preset_cards:
            self._update_preset_card_style(k)
        # 立即应用
        self._apply_preset(key)

    def _apply_preset(self, key):
        """应用预设到 config 并保存"""
        preset = PRESETS.get(key)
        if not preset:
            return
        for k, v in preset.items():
            config[k] = v
        save_config(config)

    def _make_card(self):
        """创建统一风格的白色卡片（仅作用于卡片本身，不影响子控件）"""
        card = QFrame()
        card.setObjectName('settingCard')
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        card.setStyleSheet('''
            QFrame#settingCard {
                background: #ffffff;
                border-radius: 14px;
                border: 1px solid #e4e8ed;
            }
            QFrame#settingCard:hover {
                border-color: #c5d8ed;
            }
        ''')
        return card



    def _build_provider_tab(self):
        c = self.content_container

        # 引擎标题
        lbl = QLabel(tr('翻译引擎'))
        lbl.setFont(QFont('Microsoft YaHei', 8))
        lbl.setStyleSheet('color: #8a95a3;')
        c.addWidget(lbl)

        # 引擎图标行
        row = QHBoxLayout()
        row.setSpacing(10)
        for key in PROVIDERS:
            btn = QPushButton()
            btn.setIcon(_load_provider_icon(key, 40))
            btn.setIconSize(QSize(40, 40))
            btn.setFixedSize(48, 48)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(PROVIDERS[key]['name'])
            btn.setProperty('provider_key', key)
            btn.setStyleSheet('''
                QPushButton {
                    border: 2px solid transparent;
                    border-radius: 26px;
                    padding: 0; background: transparent;
                }
                QPushButton:hover { border: 2px solid #c5d8ed; background: #f5f8fc; }
            ''')
            btn.clicked.connect(lambda checked, k=key: self._on_provider_clicked(k))
            self._provider_btns[key] = btn
            row.addWidget(btn)
        row.addStretch()
        c.addLayout(row)

        # 引擎名
        self.provider_name_label = QLabel('')
        self.provider_name_label.setFont(QFont('Microsoft YaHei', 9))
        self.provider_name_label.setStyleSheet('color: #6b7785;')
        self.provider_name_label.setAlignment(Qt.AlignCenter)
        self.provider_name_label.setWordWrap(True)
        self.provider_name_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        c.addWidget(self.provider_name_label)

        # API 容器
        self.api_container = QFrame()
        self.api_container.setStyleSheet('background: transparent;')
        self.api_layout = QVBoxLayout(self.api_container)
        self.api_layout.setContentsMargins(0, 0, 0, 0)
        self.api_layout.setSpacing(8)
        c.addWidget(self.api_container)

        # 测试
        t_row = QHBoxLayout()
        t_btn = QPushButton(tr('测试翻译'))
        t_btn.setCursor(Qt.PointingHandCursor)
        t_btn.setStyleSheet('''
            QPushButton { color: #4a90e2; background: #eaf3fc; border: 1px solid #d0dff0;
                         padding: 7px 18px; border-radius: 8px; font-size: 9pt; }
            QPushButton:hover { background: #dceaf7; border-color: #b0cce6; }
        ''')
        t_btn.clicked.connect(self._test_translation)
        t_row.addStretch()
        t_row.addWidget(t_btn)
        t_row.addStretch()
        c.addLayout(t_row)

        c.addStretch()

        # 刷新引擎高亮
        self._refresh_provider_ui(self.current_provider)
        self._rebuild_api_form(self.current_provider)

    def _on_provider_clicked(self, key):
        self.current_provider = key
        self._refresh_provider_ui(key)
        self._rebuild_api_form(key)
        config['translation_source'] = key
        save_config(config)

    def _refresh_provider_ui(self, key):
        for k, btn in self._provider_btns.items():
            if k == key:
                btn.setStyleSheet('''
                    QPushButton {
                        border: 2.5px solid #4a90e2;
                        border-radius: 26px;
                        padding: 0; background: #eaf3fc;
                    }
                ''')
            else:
                btn.setStyleSheet('''
                    QPushButton {
                        border: 2px solid transparent;
                        border-radius: 26px;
                        padding: 0; background: transparent;
                    }
                    QPushButton:hover { border: 2px solid #c5d8ed; background: #f5f8fc; }
                ''')
        name = tr(PROVIDERS.get(key, {}).get('name', key))
        desc = tr(PROVIDERS.get(key, {}).get('desc', ''))
        if hasattr(self, 'provider_name_label'):
            self.provider_name_label.setText(f'{name}  —  {desc}')

    def _rebuild_api_form(self, provider_key):
        if not hasattr(self, 'api_layout'):
            return
        while self.api_layout.count():
            item = self.api_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                while item.layout().count():
                    s = item.layout().takeAt(0)
                    if s.widget():
                        s.widget().deleteLater()

        needs_key = PROVIDERS.get(provider_key, {}).get('needs_key', False)
        if not needs_key:
            tip = QLabel(tr('✓ 此翻译源无需配置 API Key，可直接使用'))
            tip.setStyleSheet('color: #27ae60; font-size: 9px; padding: 4px;')
            self.api_layout.addWidget(tip)
            return

        k_lbl = QLabel(tr('API 密钥'))
        k_lbl.setFont(QFont('Microsoft YaHei', 8))
        k_lbl.setStyleSheet('color: #8a95a3;')
        self.api_layout.addWidget(k_lbl)

        if provider_key == 'baidu':
            r1 = QHBoxLayout()
            r1.setSpacing(6)
            l1 = QLabel('AppID'); l1.setFixedWidth(42); l1.setStyleSheet('color: #7a8492; font-size: 9px;')
            e1 = QLineEdit(); e1.setPlaceholderText(tr('百度 AppID'))
            e1.setText(config.get('baidu', {}).get('appid', ''))
            e1.textChanged.connect(lambda v: config.__setitem__('baidu', {**config.get('baidu', {}), 'appid': v}))
            r1.addWidget(l1); r1.addWidget(e1)
            self.api_layout.addLayout(r1)

            r2 = QHBoxLayout()
            r2.setSpacing(6)
            l2 = QLabel('Secret'); l2.setFixedWidth(42); l2.setStyleSheet('color: #7a8492; font-size: 9px;')
            e2 = QLineEdit(); e2.setPlaceholderText(tr('百度 Secret Key')); e2.setEchoMode(QLineEdit.Password)
            e2.setText(config.get('baidu', {}).get('secret', ''))
            e2.textChanged.connect(lambda v: config.__setitem__('baidu', {**config.get('baidu', {}), 'secret': v}))
            r2.addWidget(l2); r2.addWidget(e2)
            self.api_layout.addLayout(r2)

        elif provider_key == 'youdao':
            r1 = QHBoxLayout()
            r1.setSpacing(6)
            l1 = QLabel('AppID'); l1.setFixedWidth(42); l1.setStyleSheet('color: #7a8492; font-size: 9px;')
            e1 = QLineEdit(); e1.setPlaceholderText(tr('有道 AppID（应用ID）'))
            e1.setText(config.get('youdao', {}).get('appid', ''))
            e1.textChanged.connect(lambda v: config.__setitem__('youdao', {**config.get('youdao', {}), 'appid': v}))
            r1.addWidget(l1); r1.addWidget(e1)
            self.api_layout.addLayout(r1)

            r2 = QHBoxLayout()
            r2.setSpacing(6)
            l2 = QLabel('Secret'); l2.setFixedWidth(42); l2.setStyleSheet('color: #7a8492; font-size: 9px;')
            e2 = QLineEdit(); e2.setPlaceholderText(tr('有道 Secret Key（应用密钥）')); e2.setEchoMode(QLineEdit.Password)
            e2.setText(config.get('youdao', {}).get('secret', ''))
            e2.textChanged.connect(lambda v: config.__setitem__('youdao', {**config.get('youdao', {}), 'secret': v}))
            r2.addWidget(l2); r2.addWidget(e2)
            self.api_layout.addLayout(r2)

            tip = QLabel(tr('注册地址：https://ai.youdao.com/console/  免费额度 48 万字符/月'))
            tip.setStyleSheet('color: #a0aab8; font-size: 8px; padding: 2px;')
            self.api_layout.addWidget(tip)

        elif provider_key == 'deepl':
            r = QHBoxLayout()
            r.setSpacing(6)
            l3 = QLabel('Key'); l3.setFixedWidth(42); l3.setStyleSheet('color: #7a8492; font-size: 9px;')
            e3 = QLineEdit(); e3.setPlaceholderText('DeepL API Key'); e3.setEchoMode(QLineEdit.Password)
            e3.setText(config.get('deepl', {}).get('api_key', ''))
            e3.textChanged.connect(lambda v: config.__setitem__('deepl', {'api_key': v}))
            r.addWidget(l3); r.addWidget(e3)
            self.api_layout.addLayout(r)

        elif provider_key == 'ai':
            ai_cfg = config.get('ai', {})

            # API 地址
            r1 = QHBoxLayout()
            r1.setSpacing(6)
            la = QLabel(tr('地址')); la.setFixedWidth(42); la.setStyleSheet('color: #7a8492; font-size: 9px;')
            ea = QLineEdit(); ea.setPlaceholderText('https://api.openai.com/v1')
            ea.setText(ai_cfg.get('base_url', ''))
            ea.textChanged.connect(lambda v: config.__setitem__('ai', {**config.get('ai', {}), 'base_url': v}))
            r1.addWidget(la); r1.addWidget(ea)
            self.api_layout.addLayout(r1)

            # API Key
            r2 = QHBoxLayout()
            r2.setSpacing(6)
            lk = QLabel('Key'); lk.setFixedWidth(42); lk.setStyleSheet('color: #7a8492; font-size: 9px;')
            ek = QLineEdit(); ek.setPlaceholderText('sk-...'); ek.setEchoMode(QLineEdit.Password)
            ek.setText(ai_cfg.get('api_key', ''))
            ek.textChanged.connect(lambda v: config.__setitem__('ai', {**config.get('ai', {}), 'api_key': v}))
            r2.addWidget(lk); r2.addWidget(ek)
            self.api_layout.addLayout(r2)

            # 模型
            r3 = QHBoxLayout()
            r3.setSpacing(6)
            lm = QLabel(tr('模型')); lm.setFixedWidth(42); lm.setStyleSheet('color: #7a8492; font-size: 9px;')
            em = QLineEdit(); em.setPlaceholderText('gpt-4o-mini / deepseek-chat / doubao-...')
            em.setText(ai_cfg.get('model', ''))
            em.textChanged.connect(lambda v: config.__setitem__('ai', {**config.get('ai', {}), 'model': v}))
            r3.addWidget(lm); r3.addWidget(em)
            self.api_layout.addLayout(r3)

            # 预设快捷按钮
            preset_row = QHBoxLayout()
            preset_row.setSpacing(6)
            preset_lbl = QLabel(tr('快速预设:'))
            preset_lbl.setStyleSheet('color: #a0aab8; font-size: 8px;')
            preset_row.addWidget(preset_lbl)

            for name, url, model in [
                ('OpenAI', 'https://api.openai.com/v1', 'gpt-4o-mini'),
                ('DeepSeek', 'https://api.deepseek.com/v1', 'deepseek-chat'),
                ('豆包', 'https://ark.cn-beijing.volces.com/api/v3', 'doubao-pro-32k'),
            ]:
                btn = QPushButton(tr(name))
                btn.setCursor(Qt.PointingHandCursor)
                btn.setStyleSheet('''
                    QPushButton { color: #10A37F; background: #eaf7f2; border: 1px solid #c5e8d6;
                                 padding: 4px 10px; border-radius: 6px; font-size: 9pt; }
                    QPushButton:hover { background: #d4efdf; border-color: #a8d8be; }
                ''')
                btn.clicked.connect(lambda checked, u=url, m=model, e=ea, em=em: (
                    e.setText(u), em.setText(m)
                ))
                preset_row.addWidget(btn)
            preset_row.addStretch()
            self.api_layout.addLayout(preset_row)

    def _test_translation(self):
        text = 'Hello, world!'
        result = translate_one(text, 'en', 'zh-CN', self.current_provider)
        _show_message_box(self, QMessageBox.Information, tr('测试结果'),
                          f'"{text}" → "{result}"')

    # ============== 性能页 ==============

    def _build_perf_tab(self):
        c = self.content_container

        # ========== 开关项 ==========
        items = [
            ('OCR 预热', '启动后台线程提前加载 OCR 模型，避免首次翻译卡顿',
                'ocr_warmup', True),
            ('画面变化检测', '全屏模式下仅在画面变化时重新翻译，节省资源',
                'frame_hash', True),
            ('动态循环间隔', '根据处理速度动态调整截图间隔',
                'dyn_interval', True),
            ('过滤 URL/代码', '过滤 URL、路径、代码符号等无意义内容',
                'filter_url_meaningless', True),
        ]

        for title, desc, key, default in items:
            card = self._make_card()
            card_lay = QHBoxLayout(card)
            card_lay.setContentsMargins(16, 14, 16, 14)
            card_lay.setSpacing(14)

            txt_col = QVBoxLayout()
            txt_col.setSpacing(2)
            t_lbl = QLabel(tr(title))
            t_lbl.setFont(QFont('Microsoft YaHei', 10, QFont.Bold))
            t_lbl.setStyleSheet('color: #2a3540;')
            d_lbl = QLabel(tr(desc))
            d_lbl.setFont(QFont('Microsoft YaHei', 8))
            d_lbl.setStyleSheet('color: #7a8492;')
            d_lbl.setWordWrap(True)
            d_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            txt_col.addWidget(t_lbl)
            txt_col.addWidget(d_lbl)
            card_lay.addLayout(txt_col, 1)

            cb = QCheckBox()
            cb.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            cb.setFixedSize(34, 34)
            cb.setMinimumSize(34, 34)
            val = config.get(key, default)
            cb.setChecked(val)
            cb.toggled.connect(lambda b, k=key: self._on_perf_toggle(k, b))
            card_lay.addWidget(cb, 0, Qt.AlignTop)

            c.addWidget(card)

        # ========== 黄金级引擎（高级） ==========
        gold_card = self._make_card()
        gold_lay = QVBoxLayout(gold_card)
        gold_lay.setContentsMargins(16, 14, 16, 14)
        gold_lay.setSpacing(8)

        gold_title_row = QHBoxLayout()
        gold_title_row.setSpacing(8)
        gold_title = QLabel(tr('黄金级引擎（高级）'))
        gold_title.setFont(QFont('Microsoft YaHei', 10, QFont.Bold))
        gold_title.setStyleSheet('color: #2a3540;')
        gold_title_row.addWidget(gold_title)
        gold_title_row.addStretch()
        # 引擎可用性状态徽标
        dxgi_badge = tr('可用') if _DXGI_AVAILABLE else tr('未安装')
        dxgi_badge_color = '#10a37f' if _DXGI_AVAILABLE else '#c0392b'
        cache_badge = tr('缓存可用') if _CACHE_AVAILABLE else tr('缓存缺失')
        cache_badge_color = '#10a37f' if _CACHE_AVAILABLE else '#c0392b'
        adv_badge = tr('多尺度可用') if _ADV_OCR_AVAILABLE else tr('多尺度缺失')
        adv_badge_color = '#10a37f' if _ADV_OCR_AVAILABLE else '#c0392b'
        for txt, col in (('DXGI: ' + dxgi_badge, dxgi_badge_color),
                         (cache_badge, cache_badge_color),
                         (adv_badge, adv_badge_color)):
            b_lbl = QLabel(txt)
            b_lbl.setFont(QFont('Microsoft YaHei', 8))
            b_lbl.setStyleSheet(
                f'color: {col}; background: {col}1a; padding: 2px 8px; '
                f'border-radius: 8px; border: 1px solid {col}40;'
            )
            gold_title_row.addWidget(b_lbl)
        gold_lay.addLayout(gold_title_row)

        gold_desc = QLabel(
            '黄金级引擎通过 DXGI 高速截图、增量 OCR、多尺度识别与翻译缓存，'
            '显著提升全屏翻译的速度与准确率。若关闭所有开关，将回退到旧的 mss + RapidOCR 方案。'
        )
        gold_desc.setFont(QFont('Microsoft YaHei', 8))
        gold_desc.setStyleSheet('color: #7a8492;')
        gold_desc.setWordWrap(True)
        gold_desc.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        gold_lay.addWidget(gold_desc)

        # 截图引擎选择（单选）
        cap_row = QHBoxLayout()
        cap_row.setSpacing(10)
        cap_lbl = QLabel(tr('截图引擎'))
        cap_lbl.setStyleSheet('color: #5a6674; font-size: 9pt;')
        cap_lbl.setMinimumWidth(120)
        cap_lbl.setMaximumWidth(120)
        cap_row.addWidget(cap_lbl)
        self._cap_engine_group = QButtonGroup(self)
        self._cap_engine_group.setExclusive(True)
        cur_engine = config.get('capture_engine', 'dxgi')
        for key, name in (('dxgi', tr('DXGI 高速（推荐）')),
                          ('mss', tr('mss 兼容（旧方案）'))):
            rb = QRadioButton(name)
            rb.setFont(QFont('Microsoft YaHei', 9))
            # DXGI 不可用时禁用对应选项
            if key == 'dxgi' and not _DXGI_AVAILABLE:
                rb.setEnabled(False)
                rb.setToolTip(tr('未安装 dxcam，无法使用 DXGI 引擎'))
            else:
                rb.setChecked(cur_engine == key)
            rb.toggled.connect(lambda checked, k=key: self._on_capture_engine_change(k, checked))
            self._cap_engine_group.addButton(rb)
            cap_row.addWidget(rb)
        cap_row.addStretch()
        gold_lay.addLayout(cap_row)

        # 黄金级引擎开关项（内联卡片）
        gold_items = [
            ('翻译结果缓存', 'SQLite 持久化缓存翻译结果，重复内容 0 延迟',
                'enable_cache', True, _CACHE_AVAILABLE),
            ('增量 OCR（脏矩形）', '仅识别屏幕变化区域，全屏翻译速度提升显著',
                'enable_incremental_ocr', True, _DXGI_AVAILABLE),
            ('多尺度识别', '低分辨率快速检测 + 小字体区域高清重识别',
                'enable_multi_scale', True, _ADV_OCR_AVAILABLE),
            ('时空滤波', '连续多帧确认文本稳定性，过滤 OCR 单帧抖动',
                'enable_temporal_filter', True, _ADV_OCR_AVAILABLE),
        ]
        for title, desc, key, default, dep_ok in gold_items:
            row = QHBoxLayout()
            row.setSpacing(10)
            t_col = QVBoxLayout()
            t_col.setSpacing(2)
            tl = QLabel(tr(title))
            tl.setFont(QFont('Microsoft YaHei', 9, QFont.Bold))
            tl.setStyleSheet('color: #2a3540;')
            dl = QLabel(tr(desc))
            dl.setFont(QFont('Microsoft YaHei', 8))
            dl.setStyleSheet('color: #7a8492;')
            dl.setWordWrap(True)
            dl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            t_col.addWidget(tl)
            t_col.addWidget(dl)
            row.addLayout(t_col, 1)
            cb = QCheckBox()
            cb.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            cb.setFixedSize(34, 34)
            cb.setMinimumSize(34, 34)
            val = bool(config.get(key, default))
            cb.setChecked(val)
            if not dep_ok:
                cb.setEnabled(False)
                cb.setToolTip(tr('依赖模块未安装，无法启用'))
            cb.toggled.connect(lambda b, k=key: self._on_perf_toggle(k, b))
            row.addWidget(cb, 0, Qt.AlignTop)
            gold_lay.addLayout(row)

        # 黄金级引擎参数滑块
        self._add_slider_to_layout(gold_lay, tr('时空滤波确认帧数'),
            'temporal_confirm_frames', 1, 5, 2, 1,
            fmt=lambda v: tr('{v}帧', v=v),
            tip=tr('连续多少帧识别到相同文本才输出；1=立即输出，3=最稳定但延迟略增'))
        self._add_slider_to_layout(gold_lay, tr('脏矩形网格大小'),
            'dirty_block_size', 16, 64, 32, 4,
            fmt=lambda v: f'{v}px',
            tip=tr('增量 OCR 的检测网格大小；越小越精细但 CPU 占用更高'))
        self._add_slider_to_layout(gold_lay, tr('脏矩形 MAD 阈值'),
            'dirty_threshold', 3, 20, 8, 1,
            fmt=lambda v: str(v),
            tip=tr('像素差均值超过此值才判定为变化；越小越敏感，越大越抗噪'))
        self._add_slider_to_layout(gold_lay, tr('多尺度检测宽度'),
            'multi_scale_detect_width', 480, 960, 640, 32,
            fmt=lambda v: f'{v}px',
            tip=tr('低分辨率检测阶段的目标宽度；越小越快但可能漏小字'))

        c.addWidget(gold_card)

        # ========== OCR 全屏参数 ==========
        ocr_fs_card = self._make_card()
        ocr_fs_lay = QVBoxLayout(ocr_fs_card)
        ocr_fs_lay.setContentsMargins(16, 14, 16, 14)
        ocr_fs_lay.setSpacing(8)
        fs_title = QLabel(tr('OCR 参数 - 全屏模式'))
        fs_title.setFont(QFont('Microsoft YaHei', 10, QFont.Bold))
        fs_title.setStyleSheet('color: #2a3540;')
        ocr_fs_lay.addWidget(fs_title)

        # 全屏分辨率上限
        self._add_slider_to_layout(ocr_fs_lay, tr('分辨率上限 (像素)'),
            'ocr_max_width', 768, 1536, 1152, 64,
            fmt=lambda v: f'{v}px',
            tip=tr('更小 = 更快，但可能降低小字识别率；1088~1280 为推荐范围'))

        # 全屏 box_thresh
        self._add_slider_to_layout(ocr_fs_lay, tr('检测阈值 (box_thresh)'),
            'ocr_box_thresh', 30, 80, 55, 1,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('越高 = 越快但可能漏字；0.50~0.65 为推荐范围'))

        # 全屏 unclip_ratio
        self._add_slider_to_layout(ocr_fs_lay, tr('框扩展比 (unclip_ratio)'),
            'ocr_unclip_ratio', 10, 25, 18, 1,
            fmt=lambda v: f'{v/10:.1f}',
            tip=tr('检测框扩展倍数；1.5~2.0 为推荐范围'))

        # 全屏 text_score
        self._add_slider_to_layout(ocr_fs_lay, tr('文本置信度 (text_score)'),
            'ocr_text_score', 30, 70, 45, 1,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('低于此值的识别结果被过滤；0.40~0.55 为推荐范围'))

        # OCR 置信度过滤阈值
        self._add_slider_to_layout(ocr_fs_lay, tr('结果过滤阈值 (conf)'),
            'ocr_conf_threshold', 20, 70, 40, 1,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('OCR 置信度低于此值的结果被丢弃；0.30~0.50 为推荐范围'))

        c.addWidget(ocr_fs_card)

        # ========== OCR 字幕参数 ==========
        ocr_sub_card = self._make_card()
        ocr_sub_lay = QVBoxLayout(ocr_sub_card)
        ocr_sub_lay.setContentsMargins(16, 14, 16, 14)
        ocr_sub_lay.setSpacing(8)
        sub_title = QLabel(tr('OCR 参数 - 字幕模式（选区/窗口）'))
        sub_title.setFont(QFont('Microsoft YaHei', 10, QFont.Bold))
        sub_title.setStyleSheet('color: #2a3540;')
        ocr_sub_lay.addWidget(sub_title)

        # 字幕分辨率上限
        self._add_slider_to_layout(ocr_sub_lay, tr('分辨率上限 (像素)'),
            'ocr_max_width_subtitle', 512, 1152, 800, 64,
            fmt=lambda v: f'{v}px',
            tip=tr('字幕区域小，640~960px 足够且更快'))

        # 字幕 box_thresh
        self._add_slider_to_layout(ocr_sub_lay, tr('检测阈值 (box_thresh)'),
            'ocr_box_thresh_subtitle', 40, 85, 65, 1,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('字幕字体大，可用高阈值加速；0.60~0.70 为推荐范围'))

        # 字幕 unclip_ratio
        self._add_slider_to_layout(ocr_sub_lay, tr('框扩展比 (unclip_ratio)'),
            'ocr_unclip_ratio_subtitle', 10, 25, 15, 1,
            fmt=lambda v: f'{v/10:.1f}',
            tip=tr('字幕字体大，减少框扩展加速；1.3~1.8 为推荐范围'))

        # 字幕 text_score
        self._add_slider_to_layout(ocr_sub_lay, tr('文本置信度 (text_score)'),
            'ocr_text_score_subtitle', 35, 75, 50, 1,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('0.45~0.55 为推荐范围'))

        c.addWidget(ocr_sub_card)

        # ========== 循环速度 ==========
        speed_card = self._make_card()
        speed_lay = QVBoxLayout(speed_card)
        speed_lay.setContentsMargins(16, 14, 16, 14)
        speed_lay.setSpacing(8)
        speed_title = QLabel(tr('循环速度'))
        speed_title.setFont(QFont('Microsoft YaHei', 10, QFont.Bold))
        speed_title.setStyleSheet('color: #2a3540;')
        speed_lay.addWidget(speed_title)

        # 字幕模式循环间隔
        self._add_slider_to_layout(speed_lay, tr('字幕模式循环间隔 (ms)'),
            'subtitle_interval_ms', 100, 500, 200, 10,
            fmt=lambda v: f'{v}ms',
            tip=tr('选区/窗口模式的基础检测间隔；越小越快但 CPU 占用越高'))

        # 全屏模式循环间隔
        self._add_slider_to_layout(speed_lay, tr('全屏模式循环间隔 (ms)'),
            'fullscreen_interval_ms', 200, 1000, 350, 10,
            fmt=lambda v: f'{v}ms',
            tip=tr('全屏模式的基础检测间隔'))

        # 画面变化敏感度
        self._add_slider_to_layout(speed_lay, tr('画面变化敏感度 (MAD阈值)'),
            'frame_hash_threshold', 2, 15, 4, 1,
            fmt=lambda v: str(v),
            tip=tr('全屏模式专用；越小越敏感（2=极敏感，8=迟钝）；字幕模式跳过此检测'))

        # 帧确认数
        self._add_slider_to_layout(speed_lay, tr('帧确认数'),
            'frame_confirm_frames', 1, 5, 2, 1,
            fmt=lambda v: tr('{v}帧', v=v),
            tip=tr('连续多少帧变化才触发翻译；1=立即触发，2=避免单帧噪声；字幕模式固定为1'))

        c.addWidget(speed_card)

        # ========== 段落合并 ==========
        merge_card = self._make_card()
        merge_lay = QVBoxLayout(merge_card)
        merge_lay.setContentsMargins(16, 14, 16, 14)
        merge_lay.setSpacing(8)
        merge_title = QLabel(tr('段落合并算法'))
        merge_title.setFont(QFont('Microsoft YaHei', 10, QFont.Bold))
        merge_title.setStyleSheet('color: #2a3540;')
        merge_lay.addWidget(merge_title)

        # 相对行距合并阈值
        self._add_slider_to_layout(merge_lay, tr('相对行距阈值 (rel_gap)'),
            'merge_rel_gap', 50, 200, 120, 5,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('行距/行高的最大比值；1.0=紧贴，1.5=宽松，2.0=极宽松；越大越容易合并'))

        # 硬断阈值
        self._add_slider_to_layout(merge_lay, tr('硬断阈值 (hard_cut)'),
            'merge_hard_cut_gap', 150, 350, 200, 10,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('行距超过此值时绝对断开；应大于相对行距阈值'))

        # 左缩进差
        self._add_slider_to_layout(merge_lay, tr('左缩进差阈值 (rel_indent)'),
            'merge_rel_indent', 50, 300, 150, 10,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('左缩进差/行高的最大比值；1.5=允许1.5倍行高的缩进差'))

        # 字号差
        self._add_slider_to_layout(merge_lay, tr('字号差阈值 (size_diff)'),
            'merge_size_diff', 20, 80, 40, 5,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('相邻行字号差最大比值；0.4=允许40%字号差异'))

        # x重叠
        self._add_slider_to_layout(merge_lay, tr('水平重叠阈值 (x_overlap)'),
            'merge_x_overlap', 20, 80, 45, 5,
            fmt=lambda v: f'{v/100:.2f}',
            tip=tr('相邻行水平重叠最小比值；0.45=需45%重叠才合并'))

        c.addWidget(merge_card)

        c.addStretch()

    def _add_slider_to_layout(self, layout, title, config_key, min_val, max_val, default, step, fmt=None, tip=None):
        """通用滑块组件：添加到指定 layout

        Args:
            layout: 目标 QVBoxLayout
            title: 显示标题
            config_key: config 字典中的键名
            min_val, max_val, default, step: 滑块参数
            fmt: 格式化函数 v -> str
            tip: 提示文字
        """
        row = QHBoxLayout()
        row.setSpacing(10)
        lbl = QLabel(title)
        lbl.setStyleSheet('color: #5a6674; font-size: 9pt;')
        lbl.setMinimumWidth(100)
        lbl.setMaximumWidth(120)
        slider = QSlider(Qt.Horizontal)
        slider.setMinimum(min_val)
        slider.setMaximum(max_val)
        slider.setSingleStep(step)
        cur_val = int(config.get(config_key, default))
        slider.setValue(cur_val)
        val_lbl = QLabel(fmt(cur_val) if fmt else str(cur_val))
        val_lbl.setFixedWidth(60)
        val_lbl.setAlignment(Qt.AlignCenter)
        val_lbl.setStyleSheet('''
            color: #2c6cb0; font-weight: bold; font-size: 9pt;
            background: #eaf3fc; padding: 3px 8px; border-radius: 6px;
        ''')

        def on_change(v):
            val_lbl.setText(fmt(v) if fmt else str(v))
            config[config_key] = v
            save_config(config)

        slider.valueChanged.connect(on_change)
        row.addWidget(lbl)
        row.addWidget(slider, 1)
        row.addWidget(val_lbl)
        layout.addLayout(row)

        if tip:
            tip_lbl = QLabel(tip)
            tip_lbl.setFont(QFont('Microsoft YaHei', 8))
            tip_lbl.setStyleSheet('color: #a0aab8;')
            tip_lbl.setWordWrap(True)
            tip_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            layout.addWidget(tip_lbl)

    def _on_perf_toggle(self, key, value):
        config[key] = value
        save_config(config)

    def _on_capture_engine_change(self, engine_key, checked):
        """截图引擎切换：dxgi / mss

        仅在单选按钮被选中时写入配置。切换到 mss 时建议同步关闭
        增量 OCR（依赖 DXGI 帧差），但保留其他黄金级能力（缓存、多尺度、时空滤波）。
        """
        if not checked:
            return
        config['capture_engine'] = engine_key
        if engine_key == 'mss' and config.get('enable_incremental_ocr', True):
            config['enable_incremental_ocr'] = False
        save_config(config)

    # ============== 初始化 ==============

    def _on_reset_defaults(self):
        """点击「初始化」后弹出引导对话框，完成后自动重启应用

        重启原因：语言切换、预设参数等需要全新进程才能确保所有 UI 文本、
        OCR 参数、缓存等完全重新加载，避免半刷新状态。
        """
        from shiyi.ui.welcome_wizard import WelcomeWizard
        # 先重置 config 到默认值（但保留 first_run_completed，避免重复弹窗）
        import copy
        defaults = copy.deepcopy(DEFAULT_CONFIG)
        first_run_flag = config.get('first_run_completed', True)
        config.clear()
        config.update(defaults)
        config['first_run_completed'] = first_run_flag
        save_config(config)

        # 弹出引导对话框（is_reset=True 显示「初始化设置」标题）
        # self 是 SettingsPanel，self.window() 是主窗口 SettingsWindow
        main_win = self.window()
        wizard = WelcomeWizard(main_win, is_reset=True)
        # 隐藏主窗口（含 SettingsPanel），让引导对话框独占屏幕
        main_win.hide()
        # wizard._finish() 会通过 QApplication.exit(RESTART_EXIT_CODE) 触发应用重启
        # exec() 返回后进程即将退出，无需执行后续 UI 操作
        wizard.exec()
        return

    # ============== 界面页 ==============

    def _build_ui_tab(self):
        c = self.content_container

        # 翻译弹层样式
        style_card = self._make_card()
        s_lay = QVBoxLayout(style_card)
        s_lay.setContentsMargins(16, 14, 16, 14)
        s_lay.setSpacing(8)

        t = QLabel(tr('翻译弹层样式'))
        t.setFont(QFont('Microsoft YaHei', 10, QFont.Bold))
        t.setStyleSheet('color: #2a3540;')
        s_lay.addWidget(t)

        # 匹配原字体大小
        match_font_row = QHBoxLayout()
        match_font_row.setSpacing(10)
        mf_lbl = QLabel(tr('匹配原字体大小'))
        mf_lbl.setStyleSheet('color: #6b7785; font-size: 9px;')
        mf_lbl.setMinimumWidth(115)
        match_font_cb = QCheckBox()
        match_font_cb.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        match_font_cb.setFixedSize(34, 34)
        match_font_cb.setMinimumSize(34, 34)
        match_font_cb.setChecked(config.get('match_original_font', True))
        match_font_cb.toggled.connect(lambda v: (
            config.__setitem__('match_original_font', v),
            save_config(config),
        ))
        match_font_row.addWidget(mf_lbl)
        match_font_row.addWidget(match_font_cb)
        match_font_row.addStretch()
        s_lay.addLayout(match_font_row)

        # 背景不透明度
        self._add_slider_to_layout(s_lay, tr('背景不透明度'),
            'overlay_opacity', 30, 100, 100, 1,
            fmt=lambda v: f'{v}%',
            tip=tr('弹层背景透明度，值越大越不透明；100% 完全遮盖原文'))

        # 字号比例
        self._add_slider_to_layout(s_lay, tr('字号比例'),
            'font_scale', 50, 150, 72, 1,
            fmt=lambda v: f'{v}%',
            tip=tr('翻译文字大小缩放；100% = 与原字号完全一致'))

        # 背景圆角
        self._add_slider_to_layout(s_lay, tr('背景圆角'),
            'overlay_border_radius', 0, 20, 5, 1,
            fmt=lambda v: f'{v}px',
            tip=tr('弹层背景圆角大小；0 = 直角，10 = 中等圆角'))

        # 水平 padding
        self._add_slider_to_layout(s_lay, tr('水平边距 (X)'),
            'overlay_pad_x', 4, 30, 14, 1,
            fmt=lambda v: f'{v}px',
            tip=tr('弹层左右内边距；值越大越宽'))

        # 垂直 padding
        self._add_slider_to_layout(s_lay, tr('垂直边距 (Y)'),
            'overlay_pad_y', 2, 30, 12, 1,
            fmt=lambda v: f'{v}px',
            tip=tr('弹层上下内边距；值越大越高'))

        # 弹层最小间距
        self._add_slider_to_layout(s_lay, tr('弹层最小间距'),
            'overlay_min_gap', 0, 30, 4, 1,
            fmt=lambda v: f'{v}px',
            tip=tr('相邻弹层之间的最小距离；防止叠加'))

        # 位置容差（复用）
        self._add_slider_to_layout(s_lay, tr('位置复用容差'),
            'overlay_pos_tolerance', 10, 80, 30, 2,
            fmt=lambda v: f'{v}px',
            tip=tr('同位置文字判定距离；值越大越容易复用旧标签（减少闪烁）'))

        c.addWidget(style_card)

        # 快捷方式说明
        sc_card = self._make_card()
        sc_lay = QVBoxLayout(sc_card)
        sc_lay.setContentsMargins(16, 14, 16, 14)
        sc_lay.setSpacing(8)

        st = QLabel(tr('快捷键'))
        st.setFont(QFont('Microsoft YaHei', 10, QFont.Bold))
        sc_lay.addWidget(st)

        for sc, desc in [('F6', tr('开始/停止翻译')), ('Esc', tr('停止当前翻译任务'))]:
            r = QHBoxLayout()
            k_lbl = QLabel(sc)
            k_lbl.setFont(QFont('Consolas', 9, QFont.Bold))
            k_lbl.setStyleSheet('''
                color: #4a90e2; background: #eaf3fc;
                padding: 3px 8px; border-radius: 4px;
            ''')
            k_lbl.setFixedWidth(40)
            d_lbl = QLabel(desc)
            d_lbl.setStyleSheet('color: #6b7785; font-size: 9px;')
            r.addWidget(k_lbl)
            r.addWidget(d_lbl)
            r.addStretch()
            sc_lay.addLayout(r)
        c.addWidget(sc_card)

        c.addStretch()

    # ============== 开发者页 ==============

    def _build_developer_tab(self):
        c = self.content_container

        # 警告提示
        warn_card = self._make_card()
        w_lay = QVBoxLayout(warn_card)
        w_lay.setContentsMargins(16, 14, 16, 14)
        w_lay.setSpacing(6)

        w_title = QHBoxLayout()
        w_icon = QLabel('⚠️')
        w_icon.setFixedWidth(24)
        w_t = QLabel(tr('开发者选项'))
        w_t.setFont(QFont('Microsoft YaHei', 11, QFont.Bold))
        w_t.setStyleSheet('color: #c0392b;')
        w_title.addWidget(w_icon)
        w_title.addWidget(w_t)
        w_title.addStretch()
        w_lay.addLayout(w_title)

        w_desc = QLabel(tr('以下选项用于开发者调试或发布前恢复出厂状态，普通用户请勿使用。'))
        w_desc.setStyleSheet('color: #6b7785; font-size: 9px;')
        w_desc.setWordWrap(True)
        w_lay.addWidget(w_desc)
        c.addWidget(warn_card)

        # 恢复出厂设置
        reset_card = self._make_card()
        r_lay = QVBoxLayout(reset_card)
        r_lay.setContentsMargins(16, 14, 16, 14)
        r_lay.setSpacing(10)

        rt = QLabel(tr('恢复出厂设置'))
        rt.setFont(QFont('Microsoft YaHei', 10, QFont.Bold))
        rt.setStyleSheet('color: #2a3540;')
        r_lay.addWidget(rt)

        rd = QLabel(tr('将应用恢复到首次启动时的状态：\n• 清空所有配置（翻译源密钥、参数设置等）\n• 清空翻译结果缓存（SQLite）\n• 所有参数恢复默认值\n• 当前设置面板立即刷新'))
        rd.setStyleSheet('color: #6b7785; font-size: 9px;')
        rd.setWordWrap(True)
        r_lay.addWidget(rd)

        r_btn_row = QHBoxLayout()
        r_btn_row.addStretch()
        reset_btn = QPushButton(tr('恢复出厂设置'))
        reset_btn.setCursor(Qt.PointingHandCursor)
        reset_btn.setFixedHeight(38)
        reset_btn.setStyleSheet('''
            QPushButton {
                color: #ffffff; background: qlineargradient(x1:0,y1:0,x2:0,y2:1,
                    stop:0 #e74c3c, stop:1 #c0392b);
                border: none; border-radius: 10px;
                font-size: 11px; font-weight: bold;
                padding: 0 20px;
            }
            QPushButton:hover { background: qlineargradient(x1:0,y1:0,x2:0,y2:1,
                    stop:0 #e03e2e, stop:1 #ae2b1c); }
            QPushButton:pressed { background: #c0392b; }
        ''')
        reset_btn.clicked.connect(self._on_factory_reset)
        r_btn_row.addWidget(reset_btn)
        r_lay.addLayout(r_btn_row)
        c.addWidget(reset_card)

        # 调试信息
        dbg_card = self._make_card()
        d_lay = QVBoxLayout(dbg_card)
        d_lay.setContentsMargins(16, 14, 16, 14)
        d_lay.setSpacing(8)

        dt = QLabel(tr('调试信息'))
        dt.setFont(QFont('Microsoft YaHei', 10, QFont.Bold))
        dt.setStyleSheet('color: #2a3540;')
        d_lay.addWidget(dt)

        from shiyi import __version__
        from shiyi.dxgi_capture import is_available as dxgi_ok
        from shiyi.translate_cache import stats as cache_stats
        info_lines = [
            f'版本: v{__version__}',
            f'DXGI 可用: {"是" if dxgi_ok() else "否"}',
            f'当前翻译源: {config.get("translation_source", "unknown")}',
            f'截图引擎: {config.get("capture_engine", "unknown")}',
            f'界面语言: {config.get("language", "zh")}',
        ]
        try:
            cs = cache_stats()
            info_lines.append(f'翻译缓存: {cs["entries"]} 条 / {cs["size_kb"]} KB')
        except Exception:
            info_lines.append('翻译缓存: 不可用')
        for line in info_lines:
            il = QLabel(line)
            il.setStyleSheet('color: #5a6674; font-size: 9px; font-family: Consolas;')
            d_lay.addWidget(il)
        c.addWidget(dbg_card)

        c.addStretch()

    def _on_factory_reset(self):
        """恢复出厂设置：清空配置 + 清缓存，不重启

        与「初始化」按钮的区别：
          - 初始化：弹出引导对话框，用户可以选择语言/翻译源/预设后再应用
          - 恢复出厂：直接全部清空到默认值，不重启，当前面板立即刷新
        """
        from PySide6.QtWidgets import QMessageBox

        # 1. 二次确认
        confirm = _show_message_box(
            self,
            QMessageBox.Warning,
            tr('确认恢复出厂设置？'),
            tr('此操作将清空所有设置和翻译缓存。\n\n请确认：\n• 所有翻译源 API 密钥将被删除\n• 所有自定义参数将恢复默认\n• 翻译缓存数据库将清空\n\n此操作无法撤销，是否继续？'),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if confirm != QMessageBox.Yes:
            return

        # 2. 清空 config 到纯默认值
        import copy
        defaults = copy.deepcopy(DEFAULT_CONFIG)
        config.clear()
        config.update(defaults)
        save_config(config)

        # 3. 清空 SQLite 翻译缓存
        try:
            from shiyi.translate_cache import clear as clear_cache
            clear_cache()
        except Exception:
            pass

        # 4. 清空游戏词典（内存中的）
        try:
            from shiyi.config import game_dict as _gd
            _gd.clear()
        except Exception:
            pass

        # 5. 刷新当前设置面板，让 UI 显示默认值
        self._switch_tab(self._current_tab)

        # 6. 提示完成（不重启）
        _show_message_box(
            self,
            QMessageBox.Information,
            tr('已恢复出厂设置'),
            tr('所有设置已恢复为默认值。'),
            QMessageBox.Ok,
            QMessageBox.Ok
        )


# ============================================================
# 主窗口
# ============================================================

class SettingsWindow(QWidget):
    _warmup_ready = Signal(str)

    def __init__(self):
        super().__init__()
        self.overlay = TranslationOverlay()
        self.float_bar = FloatingActionBar()
        self.extract_dialog = TextExtractDialog()
        self.running = False
        self.worker = None
        self.snapshot_worker = None
        self._snapshot_active = False
        self._pending_pick_action = 'live_region'  # 'live_region' | 'screenshot_translate' | 'extract_text'
        self._restore_main_on_cancel = False
        self._last_orig_texts = []
        self._last_trans_texts = []
        self._drag_pos = None
        self.target_hwnd = None
        self.region = None
        self.region_selector = None
        self.mode = 'region'
        self.logo_icon = load_logo_icon(64)
        self.logo_icon_tight = load_logo_icon_tight(64)
        self.setWindowIcon(self.logo_icon)

        self.float_bar.open_extract_requested.connect(self._open_extract_from_last)
        self.float_bar.realtime_toggled.connect(self._on_float_bar_realtime_toggled)
        self.float_bar.auto_dismiss_toggled.connect(self._on_auto_dismiss_changed)
        self.float_bar.resnip_requested.connect(self.trigger_screenshot_translate)
        self.float_bar.close_requested.connect(self._clear_snapshot_overlay)
        self.extract_dialog.resnip_requested.connect(self.trigger_extract_text)
        self._warmup_ready.connect(self._on_warmup_ready)

        # 单次截图翻译后监听外部点击（如点超链接/按钮），可按开关自动退出译文浮层
        self._snapshot_started_at = 0.0
        self._ext_btn_down = False
        self._ext_press_in_ui = False
        self._click_watch_timer = QTimer(self)
        self._click_watch_timer.setInterval(60)
        self._click_watch_timer.timeout.connect(self._poll_external_click)

        self.initUI()
        self.init_tray()
        self.hotkey_mgr = GlobalHotkeyManager()
        self._register_global_hotkeys()
        QTimer.singleShot(100, self._preload_ocr)

    def paintEvent(self, event):
        """自定义 paintEvent：彻底清除背景，避免 Windows 下透明窗口出现残影。

        关键要点：
          1. 不调用 super().paintEvent(event)：QWidget 的默认 paintEvent 会根据
             WA_OpaquePaintEvent / WA_NoSystemBackground 做系统级合成，而这些
             属性在 Windows DWM 下不一定可靠，容易留下"复制残影"。
          2. 只用 CompositionMode_Clear 把整窗画成全透明，子控件的 paintEvent
             会紧接着在上面正常绘制。
        """
        p = QPainter(self)
        # 清屏为全透明，不保留任何旧像素
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.fillRect(self.rect(), QBrush(QColor(0, 0, 0, 0)))
        p.end()

    def _preload_ocr(self):
        try:
            import threading
            def _warmup():
                backend = 'cpu'
                try:
                    from shiyi.worker import _get_ocr, _ocr_kwargs
                    ocr = _get_ocr()
                    backend = getattr(ocr, 'backend', 'cpu')
                    if hasattr(ocr, 'warmup'):
                        ocr.warmup()
                    else:
                        import numpy as np
                        dummy = np.zeros((480, 800, 3), dtype=np.uint8)
                        ocr(dummy, **_ocr_kwargs())
                except Exception as e:
                    print(f'[预热] OCR 预热异常: {e}')
                if config.get('translation_source', 'local') == 'local':
                    try:
                        from shiyi.translation import _ensure_llama_server
                        _ensure_llama_server()
                    except Exception:
                        pass
                tag = 'GPU' if backend == 'cuda' else 'CPU'
                self._warmup_ready.emit(tag)
            threading.Thread(target=_warmup, daemon=True).start()
        except Exception:
            pass

    def _on_warmup_ready(self, backend_tag):
        if not self.running and not self._snapshot_active:
            self.status_dot.setStyleSheet('background: #10a37f; border-radius: 4px;')
            self.status_label.setText(tr('本地离线就绪 ({tag} OCR)', tag=backend_tag))

    def _register_global_hotkeys(self):
        self.hotkey_mgr.unregister_all()
        hk_trans = config.get('hotkey_screenshot_translate', 'Alt+Q')
        hk_extract = config.get('hotkey_extract_text', 'Alt+W')
        hk_live = config.get('hotkey_toggle_live', 'F6')
        failed = []
        if hk_trans and not self.hotkey_mgr.register(hk_trans, self.trigger_screenshot_translate)[0]:
            failed.append(hk_trans)
        if hk_extract and not self.hotkey_mgr.register(hk_extract, self.trigger_extract_text)[0]:
            failed.append(hk_extract)
        if hk_live and not self.hotkey_mgr.register(hk_live, self._on_toggle_hotkey)[0]:
            failed.append(hk_live)
        if failed:
            self.status_label.setText(tr('部分快捷键被占用: {keys}', keys=', '.join(failed)))

    def _on_toggle_hotkey(self):
        if self._snapshot_active and not self.running:
            self._clear_snapshot_overlay()
            return
        self.toggle_translation()

    def initUI(self):
        self.setWindowTitle(tr('时译'))
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)
        self.setAttribute(Qt.WA_PaintOnScreen, False)
        # 主窗口可拉伸，设置面板打开时自动加宽
        self._main_size = (560, 620)
        self._settings_size = (780, 660)
        self.setMinimumSize(560, 620)

        self.setStyleSheet('''
            QWidget { background: transparent; font-family: 'Microsoft YaHei'; }
        ''')

        # ========== 核心容器：自定义绘制圆角背景 + 外阴影 ==========
        # 注意：不再使用 QGraphicsDropShadowEffect，它和 WA_TranslucentBackground
        # 在 Windows 下组合会触发严重的脏矩形残影 bug（hover 时控件出现"复制残影"）
        container = _RoundedShadowFrame()
        container.setObjectName('container')
        # _RoundedShadowFrame 自带 24px 阴影边距，内部内容布局只需要设置正常的 UI 边距
        # 注意：此处不设置 QSS 背景，背景已由 paintEvent 绘制

        # 把 container 放到主窗口上，使用独立 layout 居中
        outer_wrapper = QVBoxLayout(self)
        outer_wrapper.setContentsMargins(0, 0, 0, 0)
        outer_wrapper.setSpacing(0)
        outer_wrapper.addWidget(container)

        sm = container.SHADOW_MARGIN
        cl = QVBoxLayout(container)
        # 阴影边距（24px）+ 更紧凑的 UI 内容内边距
        cl.setContentsMargins(sm + 18, sm + 14, sm + 18, sm + 14)
        cl.setSpacing(10)

        # ========== 顶部标题栏 ==========
        header = QHBoxLayout()
        header.setSpacing(12)

        # 品牌 logo （直接显示，不带蓝色外框）
        logo_inner = QLabel()
        logo_inner.setPixmap(self.logo_icon_tight.pixmap(48, 48))
        logo_inner.setAlignment(Qt.AlignCenter)
        logo_inner.setStyleSheet('background: transparent;')
        header.addWidget(logo_inner)

        # 文字区
        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        app_name = QLabel(tr('时译'))
        app_name.setFont(QFont('Microsoft YaHei', 16, QFont.Bold))
        app_name.setStyleSheet('color: #1a2736; letter-spacing: 1px;')
        title_col.addWidget(app_name)

        tagline = QLabel(tr('实时屏幕翻译工具'))
        tagline.setFont(QFont('Microsoft YaHei', 9))
        tagline.setStyleSheet('color: #8a95a3;')
        title_col.addWidget(tagline)
        header.addLayout(title_col)

        header.addStretch()

        # 设置按钮
        gear_btn = QPushButton()
        gear_btn.setIcon(_make_gear_icon(20))
        gear_btn.setIconSize(QSize(20, 20))
        gear_btn.setFixedSize(34, 34)
        gear_btn.setCursor(Qt.PointingHandCursor)
        gear_btn.setToolTip(tr('设置'))
        gear_btn.setStyleSheet('''
            QPushButton {
                border: 1px solid #e4e8ed;
                border-radius: 10px;
                background: #ffffff;
                padding: 0;
            }
            QPushButton:hover {
                background: #eaf3fc;
                border-color: #b5c9e0;
            }
        ''')
        gear_btn.clicked.connect(self._show_settings)
        header.addWidget(gear_btn)

        # 放后台（最小化到托盘）按钮
        min_btn = QPushButton('—')
        min_btn.setFixedSize(34, 34)
        min_btn.setCursor(Qt.PointingHandCursor)
        min_btn.setToolTip(tr('最小化到后台托盘'))
        min_btn.setStyleSheet('''
            QPushButton {
                border: 1px solid #e4e8ed;
                border-radius: 10px;
                background: #ffffff;
                color: #5a6674;
                font-size: 13px;
                font-weight: bold;
                padding: 0;
            }
            QPushButton:hover {
                background: #eaf3fc;
                border-color: #b5c9e0;
                color: #2a3540;
            }
        ''')
        min_btn.clicked.connect(self.minimize_to_tray)
        header.addWidget(min_btn)

        # 关闭到托盘按钮（彻底退出请右键托盘图标）
        close_btn = QPushButton('✕')
        close_btn.setFixedSize(34, 34)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setToolTip(tr('隐藏到后台运行（右键托盘退出）'))
        close_btn.setStyleSheet('''
            QPushButton {
                border: 1px solid #e4e8ed;
                border-radius: 10px;
                background: #ffffff;
                color: #6b7785;
                font-size: 13px;
                padding: 0;
            }
            QPushButton:hover {
                background: #fdecec;
                border-color: #f5b7b1;
                color: #c0392b;
            }
        ''')
        close_btn.clicked.connect(self.minimize_to_tray)
        header.addWidget(close_btn)

        cl.addLayout(header)

        # 装饰分隔
        deco = QFrame()
        deco.setFixedHeight(1)
        deco.setStyleSheet('background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 transparent, stop:0.2 #d8e2ef, stop:0.8 #d8e2ef, stop:1 transparent);')
        cl.addWidget(deco)

        # ========== 副标题 ==========
        sub_row = QHBoxLayout()
        sub_row.setSpacing(6)
        sub = QLabel(tr('选择翻译模式'))
        sub.setFont(QFont('Microsoft YaHei', 10, QFont.Bold))
        sub.setStyleSheet('color: #2a3540;')
        sub_row.addWidget(sub)

        sub_hint = QLabel(tr('· 支持全屏 / 窗口 / 选区'))
        sub_hint.setFont(QFont('Microsoft YaHei', 8))
        sub_hint.setStyleSheet('color: #9aa4b2;')
        sub_row.addWidget(sub_hint)
        sub_row.addStretch()
        cl.addLayout(sub_row)

        # ========== 语言选择行 ==========
        lang_row = QHBoxLayout()
        lang_row.setSpacing(10)

        self.src_combo = QComboBox()
        self.src_combo.addItems(['auto', 'en', 'ja', 'ko', 'zh-CN', 'fr', 'de', 'es'])
        self.src_combo.setCurrentText(config.get('src_lang', 'auto'))
        self.src_combo.setStyleSheet('''
            QComboBox {
                padding: 8px 12px;
                padding-right: 36px;
                border: 1px solid #e0e6ed;
                border-radius: 10px;
                background: #ffffff;
                color: #3a3a3a;
                font-size: 10pt;
                font-weight: bold;
                min-height: 20px;
            }
            QComboBox:hover { border-color: #c5d8ed; background: #f5f8fc; }
            QComboBox::drop-down {
                border: none;
                width: 32px;
                subcontrol-origin: padding;
                subcontrol-position: center right;
            }
            QComboBox::down-arrow {
                image: none;
                border-left: 3px solid transparent;
                border-right: 3px solid transparent;
                border-top: 4px solid #8a95a3;
                width: 0;
                height: 0;
            }
            QComboBox QAbstractItemView {
                border: 1px solid #e0e6ed;
                border-radius: 10px;
                background: #ffffff;
                padding: 4px;
                outline: 0;
                selection-background-color: #eef5ff;
                selection-color: #2a3540;
            }
        ''')

        arrow = QLabel('→')
        arrow.setStyleSheet('color: #b5c0cc; font-size: 14px; font-weight: bold;')
        arrow.setAlignment(Qt.AlignCenter)

        self.dest_combo = QComboBox()
        self.dest_combo.addItems(['zh-CN', 'en', 'ja', 'ko', 'fr', 'de', 'es'])
        self.dest_combo.setCurrentText(config.get('dest_lang', 'zh-CN'))
        self.dest_combo.setStyleSheet(self.src_combo.styleSheet())

        lang_row.addWidget(self.src_combo, 1)
        lang_row.addWidget(arrow)
        lang_row.addWidget(self.dest_combo, 1)
        cl.addLayout(lang_row)

        # ========== 模式卡片网格 ==========
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)

        hk_trans = config.get('hotkey_screenshot_translate', 'Alt+Q')
        hk_extract = config.get('hotkey_extract_text', 'Alt+W')

        self.card_region = ModeCard('region', tr('截图翻译 ({hk})', hk=hk_trans), tr('快捷键框选 · 可选单次/实时'))
        self.card_extract = ModeCard('extract', tr('提取文字 ({hk})', hk=hk_extract), tr('框选提取原文 / 译文 / 双语'))
        self.card_fullscreen = ModeCard('fullscreen', tr('全屏翻译'), tr('翻译整个屏幕内容'))
        self.card_window = ModeCard('window', tr('应用窗口翻译'), tr('翻译指定窗口内容'))

        self.card_region.clicked.connect(self._on_mode_selected)
        self.card_extract.clicked.connect(self._on_mode_selected)
        self.card_fullscreen.clicked.connect(self._on_mode_selected)
        self.card_window.clicked.connect(self._on_mode_selected)

        grid.addWidget(self.card_region, 0, 0)
        grid.addWidget(self.card_extract, 0, 1)
        grid.addWidget(self.card_fullscreen, 1, 0)
        grid.addWidget(self.card_window, 1, 1)

        cl.addLayout(grid)

        # ========== 底部开关与选区操作栏 ==========
        action_bar = QHBoxLayout()
        action_bar.setContentsMargins(0, 0, 4, 0)
        action_bar.setSpacing(12)

        # 是否实时翻译开关（默认关闭：单次截图不占后台算力；开启则持续跟踪刷新）
        self.realtime_cb = QCheckBox(tr('实时翻译'))
        self.realtime_cb.setFont(QFont('Microsoft YaHei', 9))
        self.realtime_cb.setChecked(config.get('realtime_mode', False))
        self.realtime_cb.setToolTip(tr('勾选后持续实时刷新译文；取消则仅单次截图翻译（省资源）'))
        self.realtime_cb.setStyleSheet('color: #0e9f6e; font-size: 9pt; font-weight: bold;')
        self.realtime_cb.toggled.connect(self._on_realtime_mode_changed)
        action_bar.addWidget(self.realtime_cb)

        # 点击页面（如点超链接/切页）后自动退出单次翻译浮层
        self.auto_dismiss_cb = QCheckBox(tr('点击自动退出'))
        self.auto_dismiss_cb.setFont(QFont('Microsoft YaHei', 9))
        self.auto_dismiss_cb.setChecked(config.get('auto_dismiss_on_click', True))
        self.auto_dismiss_cb.setToolTip(tr('单次截图翻译后，点击网页超链接或页面其他区域时自动关闭译文浮层'))
        self.auto_dismiss_cb.setStyleSheet('color: #5a6674; font-size: 9pt;')
        self.auto_dismiss_cb.toggled.connect(self._on_auto_dismiss_changed)
        action_bar.addWidget(self.auto_dismiss_cb)

        # 一句话模式 checkbox
        self.sentence_cb = QCheckBox(tr('一句话模式'))
        self.sentence_cb.setFont(QFont('Microsoft YaHei', 9))
        self.sentence_cb.setChecked(config.get('sentence_mode', False))
        self.sentence_cb.setToolTip(tr('选区内所有文本合并为一句整体翻译'))
        self.sentence_cb.setStyleSheet('color: #4a90e2; font-size: 9pt;')
        self.sentence_cb.toggled.connect(lambda v: (
            config.__setitem__('sentence_mode', v),
            save_config(config),
        ))
        action_bar.addWidget(self.sentence_cb)

        action_bar.addStretch(1)

        # 重新选框 / 重新选窗按钮（共用样式）
        reselect_style = '''
            QPushButton { color: #4a90e2; background: transparent; border: 1px solid #4a90e2;
                         border-radius: 13px; padding: 2px 12px; }
            QPushButton:hover { background: #e8f0fb; }
            QPushButton:pressed { background: #d5e5f5; }
        '''
        self._reselect_slot = QWidget()
        slot_lay = QHBoxLayout(self._reselect_slot)
        slot_lay.setContentsMargins(0, 0, 0, 0)
        slot_lay.setSpacing(0)

        self.btn_reselect_region = QPushButton(tr('🔄  重新选框'))
        self.btn_reselect_region.setFont(QFont('Microsoft YaHei', 9))
        self.btn_reselect_region.setCursor(Qt.PointingHandCursor)
        self.btn_reselect_region.setFixedHeight(26)
        self.btn_reselect_region.setStyleSheet(reselect_style)
        self.btn_reselect_region.clicked.connect(self.pick_region)
        slot_lay.addWidget(self.btn_reselect_region)

        self.btn_reselect_window = QPushButton(tr('🔄  重新选择窗口'))
        self.btn_reselect_window.setFont(QFont('Microsoft YaHei', 9))
        self.btn_reselect_window.setCursor(Qt.PointingHandCursor)
        self.btn_reselect_window.setFixedHeight(26)
        self.btn_reselect_window.setStyleSheet(reselect_style)
        self.btn_reselect_window.clicked.connect(self.pick_window)
        self.btn_reselect_window.hide()
        slot_lay.addWidget(self.btn_reselect_window)

        action_bar.addWidget(self._reselect_slot)
        cl.addLayout(action_bar)
        self._on_mode_selected('region', auto_pick=False)

        # ========== 开始翻译按钮 ==========
        self.btn_toggle = QPushButton(tr('▶  单次翻译'))
        self.btn_toggle.setFont(QFont('Microsoft YaHei', 12, QFont.Bold))
        self.btn_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_toggle.setFixedHeight(48)
        self._sync_toggle_button_label()
        self.btn_toggle.setStyleSheet('''
            QPushButton {
                color: white;
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #4a90e2, stop:1 #5ba0f2);
                border: none;
                border-radius: 14px;
                padding: 0 28px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #357abd, stop:1 #4a90e2);
            }
            QPushButton:pressed {
                background: #2c6cb0;
            }
            QPushButton:disabled {
                background: #c5cdd6;
                color: #ffffff;
            }
        ''')
        self.btn_toggle.clicked.connect(self.toggle_translation)
        cl.addWidget(self.btn_toggle)

        # ========== 状态条 ==========
        status_frame = QFrame()
        status_frame.setObjectName('statusBar')
        status_frame.setStyleSheet('''
            QFrame#statusBar {
                background: #eaf0f7;
                border-radius: 12px;
                border: 1px solid #e4e8ed;
            }
        ''')
        sf_lay = QHBoxLayout(status_frame)
        sf_lay.setContentsMargins(14, 6, 14, 6)
        sf_lay.setSpacing(8)

        self.status_dot = QLabel()
        self.status_dot.setFixedSize(8, 8)
        self.status_dot.setStyleSheet('background: #95a5b5; border-radius: 4px;')
        sf_lay.addWidget(self.status_dot)

        self.status_label = QLabel(tr('已停止'))
        self.status_label.setFont(QFont('Microsoft YaHei', 9))
        self.status_label.setStyleSheet('color: #6b7785; background: transparent;')
        sf_lay.addWidget(self.status_label, 1)

        hk_t = config.get('hotkey_screenshot_translate', 'Alt+Q')
        hk_e = config.get('hotkey_extract_text', 'Alt+W')
        hk_l = config.get('hotkey_toggle_live', 'F6')
        sf_hint = QLabel(f'{hk_t} 截图翻译 · {hk_e} 提取文字 · {hk_l} 持续')
        sf_hint.setFont(QFont('Microsoft YaHei', 8))
        sf_hint.setStyleSheet('color: #8a95a3; background: transparent;')
        sf_hint.setAlignment(Qt.AlignRight)
        sf_lay.addWidget(sf_hint)

        cl.addWidget(status_frame)

        # ========== 设置面板（叠加层） ==========
        self.settings_panel = SettingsPanel(container, on_back=self._hide_settings, logo_icon=self.logo_icon_tight)
        self.settings_panel.setGeometry(0, 0, self.width(), self.height())
        self.settings_panel.hide()

    def _show_settings(self):
        # 停止旧动画
        self._stop_anim()
        # 加宽窗口给设置面板足够空间
        self.resize(self._settings_size[0], self._settings_size[1])
        self.settings_panel.setGeometry(0, 0, self.width(), self.height())
        self.settings_panel.show()
        self.settings_panel.raise_()
        self.settings_panel.setFocus()

    def _hide_settings(self):
        # 停止旧动画
        self._stop_anim()
        self.settings_panel.hide()
        # 恢复主窗口尺寸
        self.resize(self._main_size[0], self._main_size[1])

    def _stop_anim(self):
        """停止当前动画并清理"""
        if hasattr(self, '_setting_anim') and self._setting_anim is not None:
            try:
                self._setting_anim.stop()
            except Exception:
                pass
            try:
                self._setting_anim.finished.disconnect()
            except (TypeError, RuntimeError):
                pass
            self._setting_anim = None

    def _on_mode_selected(self, mode_key, auto_pick=True):
        self.mode = mode_key
        self.card_fullscreen.set_selected(mode_key == 'fullscreen')
        self.card_window.set_selected(mode_key == 'window')
        self.card_region.set_selected(mode_key == 'region')
        self.card_extract.set_selected(mode_key == 'extract')

        # 切换显示「重新选框」「重新选窗」按钮和「一句话模式」
        if mode_key == 'region':
            self.btn_reselect_region.show()
            self.btn_reselect_window.hide()
            self.sentence_cb.show()
        elif mode_key == 'window':
            self.btn_reselect_region.hide()
            self.btn_reselect_window.show()
            self.sentence_cb.hide()
        else:
            self.btn_reselect_region.hide()
            self.btn_reselect_window.hide()
            self.sentence_cb.hide()
        if not auto_pick:
            return
        if mode_key == 'region':
            self.trigger_screenshot_translate()
        elif mode_key == 'extract':
            self.trigger_extract_text()
        elif mode_key == 'window' and not self.target_hwnd:
            self.pick_window()

    def _start_region_pick(self, action, hint_text):
        # 避免重入或残留旧浮层干扰选区
        if self.region_selector is not None and self.region_selector.isVisible():
            return
        self._pending_pick_action = action
        self._restore_main_on_cancel = self.isVisible()
        if self._snapshot_active:
            self._clear_snapshot_overlay()
        self.hide()
        self.region_selector = RegionSelector(hint_text=hint_text)
        self.region_selector.region_selected.connect(self.on_region_selected)
        self.region_selector.cancelled.connect(self._on_region_cancelled)
        self.region_selector.show()
        self.region_selector.raise_()
        self.region_selector.activateWindow()

    def trigger_screenshot_translate(self):
        """快捷键 / 点击触发：单次截图原位翻译 + 浮动复制/提取工具条。"""
        hk = config.get('hotkey_screenshot_translate', 'Alt+Q')
        self._start_region_pick(
            'screenshot_translate',
            tr('截图翻译 ({hk}) · 拖动框选区域 · Esc 取消', hk=hk),
        )

    def trigger_extract_text(self):
        """快捷键 / 点击触发：框选截图提取原文 / 译文 / 双语对照。"""
        hk = config.get('hotkey_extract_text', 'Alt+W')
        self._start_region_pick(
            'extract_text',
            tr('提取文字 ({hk}) · 拖动框选区域 · Esc 取消', hk=hk),
        )

    def pick_region(self):
        self._start_region_pick('live_region', tr('框选持续翻译区域 · Esc 取消'))

    def _on_region_cancelled(self):
        self.region_selector = None
        if self._restore_main_on_cancel:
            self.show()
            self.activateWindow()
            self.raise_()

    def on_region_selected(self, x, y, w, h):
        self.region_selector = None
        self.region = (x, y, w, h)
        action = self._pending_pick_action
        if action == 'screenshot_translate':
            self._run_screenshot_translate((x, y, w, h))
        elif action == 'extract_text':
            self._run_extract_text((x, y, w, h))
        else:
            self.status_label.setText(tr('已选区域: {w}×{h}，正在翻译...', w=w, h=h))
            if not self.running:
                self.start_translation()
            else:
                self.dispatch_worker()

    def _abort_snapshot_worker(self):
        if self.snapshot_worker and self.snapshot_worker.isRunning():
            self.snapshot_worker.abort()
            self.snapshot_worker.wait(1500)
        self.snapshot_worker = None

    def _sync_toggle_button_label(self):
        if self.running:
            self.btn_toggle.setText(tr('⏹  停止实时翻译'))
        elif config.get('realtime_mode', False):
            self.btn_toggle.setText(tr('▶  开始实时翻译'))
        else:
            self.btn_toggle.setText(tr('▶  单次翻译'))

    def _sync_realtime_controls(self, enabled):
        enabled = bool(enabled)
        self.realtime_cb.blockSignals(True)
        self.realtime_cb.setChecked(enabled)
        self.realtime_cb.blockSignals(False)
        if hasattr(self, 'act_tray_realtime'):
            self.act_tray_realtime.blockSignals(True)
            self.act_tray_realtime.setChecked(enabled)
            self.act_tray_realtime.blockSignals(False)
        self._sync_toggle_button_label()
        self.float_bar.set_realtime(enabled)

    def _on_realtime_mode_changed(self, enabled):
        config['realtime_mode'] = bool(enabled)
        save_config(config)
        self._sync_realtime_controls(enabled)

    def _on_tray_realtime_toggled(self, enabled):
        if self.running or self._snapshot_active:
            self._on_float_bar_realtime_toggled(enabled)
        else:
            self._on_realtime_mode_changed(enabled)

    def _sync_auto_dismiss_controls(self, enabled):
        enabled = bool(enabled)
        if hasattr(self, 'auto_dismiss_cb'):
            self.auto_dismiss_cb.blockSignals(True)
            self.auto_dismiss_cb.setChecked(enabled)
            self.auto_dismiss_cb.blockSignals(False)
        if hasattr(self, 'act_tray_auto_dismiss'):
            self.act_tray_auto_dismiss.blockSignals(True)
            self.act_tray_auto_dismiss.setChecked(enabled)
            self.act_tray_auto_dismiss.blockSignals(False)
        self.float_bar.set_auto_dismiss(enabled)

    def _on_auto_dismiss_changed(self, enabled):
        config['auto_dismiss_on_click'] = bool(enabled)
        save_config(config)
        self._sync_auto_dismiss_controls(enabled)
        if enabled and self._snapshot_active and not self.running:
            self._start_click_watch()
        else:
            self._stop_click_watch()

    def _point_inside_own_ui(self, pt):
        for w in (self.float_bar, self.extract_dialog, self):
            if w is not None and w.isVisible():
                if w.frameGeometry().adjusted(-6, -6, 6, 6).contains(pt):
                    return True
        return False

    def _start_click_watch(self):
        import time
        self._snapshot_started_at = time.monotonic()
        self._ext_btn_down = False
        self._ext_press_in_ui = False
        if config.get('auto_dismiss_on_click', True) and not self.running:
            self._click_watch_timer.start()

    def _stop_click_watch(self):
        self._click_watch_timer.stop()
        self._ext_btn_down = False
        self._ext_press_in_ui = False

    def _poll_external_click(self):
        if not self._snapshot_active or self.running or not config.get('auto_dismiss_on_click', True):
            self._stop_click_watch()
            return
        import time, ctypes
        if time.monotonic() - self._snapshot_started_at < 0.35:
            return
        from PySide6.QtGui import QCursor
        u32 = ctypes.windll.user32
        down = bool((u32.GetAsyncKeyState(0x01) & 0x8000) or (u32.GetAsyncKeyState(0x04) & 0x8000))
        pt = QCursor.pos()
        if down and not self._ext_btn_down:
            self._ext_btn_down = True
            self._ext_press_in_ui = self._point_inside_own_ui(pt)
        elif not down and self._ext_btn_down:
            self._ext_btn_down = False
            was_in_ui = self._ext_press_in_ui
            self._ext_press_in_ui = False
            if not was_in_ui and not self._point_inside_own_ui(pt):
                self._clear_snapshot_overlay()

    def _on_float_bar_realtime_toggled(self, enabled):
        config['realtime_mode'] = bool(enabled)
        save_config(config)
        self._sync_realtime_controls(enabled)
        if enabled:
            self._stop_click_watch()
            self._abort_snapshot_worker()
            already_shown = bool(self.overlay.labels)
            self._snapshot_active = False
            self.start_translation(show_tray_tip=False, seed_current_frame=already_shown)
            self.float_bar.set_realtime(True)
            self.float_bar.set_status(tr('实时监控中'))
            self.float_bar.show()
            self.float_bar.raise_()
        else:
            if self.running:
                self.stop_translation(keep_overlay=True, show_main=False)
            self._snapshot_active = True
            self.float_bar.set_realtime(False)
            self.float_bar.set_status(tr('单次模式'))
            self.float_bar.show()
            self.float_bar.raise_()
            self._start_click_watch()

    def _clear_snapshot_overlay(self):
        self._stop_click_watch()
        self._abort_snapshot_worker()
        self._snapshot_active = False
        if self.running:
            self.stop_translation(keep_overlay=False, show_main=False)
        self.float_bar.hide()
        self.overlay.hide_overlay()

    def _position_float_bar_for_mode(self):
        if self.mode == 'region' and self.region:
            self.float_bar.position_near_rect(*self.region)
        elif self.mode == 'window' and self.target_hwnd:
            try:
                from shiyi.capture import get_dpi_scale
                px, py, pw, ph = get_window_rect(self.target_hwnd)
                dpr = get_dpi_scale()
                self.float_bar.position_near_rect(
                    int(round(px / dpr)), int(round(py / dpr)),
                    max(1, int(round(pw / dpr))), max(1, int(round(ph / dpr))),
                )
            except Exception:
                screen = self.screen().availableGeometry()
                self.float_bar.position_near_rect(screen.x(), screen.y(), screen.width(), screen.height() - 60)
        else:
            screen = self.screen().availableGeometry()
            self.float_bar.position_near_rect(screen.x(), screen.y(), screen.width(), screen.height() - 60)

    def _run_screenshot_translate(self, region):
        """执行截图翻译：根据 realtime_mode 决定单次截图或实时持续跟踪。"""
        self.mode = 'region'
        self.region = region
        if config.get('realtime_mode', False):
            self._abort_snapshot_worker()
            self._snapshot_active = False
            self.start_translation(show_tray_tip=False)
            return
        self._run_oneshot_translate(mode='region', region=region)

    def _run_oneshot_translate(self, mode='region', region=None, target_hwnd=None):
        """执行单次本地翻译（不启动后台轮询）：原位覆盖译文 + 悬浮控制条。"""
        if self.running:
            self.stop_translation(keep_overlay=False, show_main=False)
        self._abort_snapshot_worker()
        self._snapshot_active = True
        self._last_orig_texts = []
        self._last_trans_texts = []
        self.overlay.hide_overlay()
        if mode == 'fullscreen':
            self.overlay.set_fullscreen()
        self.hide()

        self.float_bar.set_realtime(False)
        self.float_bar.set_auto_dismiss(config.get('auto_dismiss_on_click', True))
        self.float_bar.set_texts([], [])
        self.float_bar.set_status(tr('识别中...'))
        self._position_float_bar_for_mode()
        self.float_bar.show()
        self.float_bar.raise_()
        self._start_click_watch()

        provider = self.settings_panel.current_provider
        src = self.src_combo.currentText()
        dest = self.dest_combo.currentText()
        worker = TranslationWorker(
            src, dest, mode=mode, region=region, target_hwnd=target_hwnd,
            provider=provider, one_shot=True, extract_all_langs=False,
        )
        worker.overlay_geometry.connect(self.on_overlay_geometry)
        worker.batch_start.connect(self.on_batch_start)
        worker.result_ready.connect(self.on_result_ready)
        worker.ocr_ready.connect(self._on_snapshot_ocr_ready)
        worker.batch_pairs.connect(self._on_snapshot_pairs)
        worker.batch_done.connect(self._on_snapshot_done)
        worker.finished_status.connect(self._on_snapshot_status)
        worker.finished_error.connect(self._on_snapshot_error)
        self.snapshot_worker = worker
        worker.start()

    def _on_snapshot_ocr_ready(self, orig_texts):
        self._last_orig_texts = list(orig_texts)
        self.float_bar.set_texts(orig_texts=self._last_orig_texts)
        self.float_bar.set_status(tr('翻译中 ({n} 段)...', n=len(orig_texts)))

    def _on_snapshot_pairs(self, orig_texts, trans_texts):
        self._last_orig_texts = list(orig_texts)
        self._last_trans_texts = list(trans_texts)
        self.float_bar.set_texts(self._last_orig_texts, self._last_trans_texts)

    def _on_snapshot_done(self):
        self.overlay.finish_batch()
        self.float_bar.raise_()

    def _on_snapshot_status(self, msg):
        self.status_label.setText(msg)
        if self._snapshot_active:
            self.float_bar.set_status(msg)

    def _on_snapshot_error(self, err):
        self.status_label.setText(tr('错误: {err}', err=err))
        if self._snapshot_active:
            self.float_bar.set_status(tr('失败: {err}', err=err[:40]))

    def _run_extract_text(self, region):
        """执行截图提取文字：先极速展示原文，后台同步补齐译文，可自由切换复制。"""
        self._abort_snapshot_worker()
        self._last_orig_texts = []
        self._last_trans_texts = []

        self.extract_dialog.set_data([], [], view_mode='orig')
        self.extract_dialog.set_status(tr('本地 OCR 识别中...'))
        self.extract_dialog.show()
        self.extract_dialog.raise_()
        self.extract_dialog.activateWindow()

        provider = self.settings_panel.current_provider
        src = self.src_combo.currentText()
        dest = self.dest_combo.currentText()
        worker = TranslationWorker(
            src, dest, mode='region', region=region,
            provider=provider, one_shot=True, extract_all_langs=True,
        )
        worker.ocr_ready.connect(self._on_extract_ocr_ready)
        worker.batch_pairs.connect(self._on_extract_pairs)
        worker.finished_status.connect(self._on_extract_status)
        worker.finished_error.connect(self._on_extract_error)
        self.snapshot_worker = worker
        worker.start()

    def _on_extract_ocr_ready(self, orig_texts):
        self._last_orig_texts = list(orig_texts)
        self.extract_dialog.set_data(self._last_orig_texts, [])
        self.extract_dialog.set_status(tr('已提取原文 ({n} 段)，正在本地生成译文...', n=len(orig_texts)))

    def _on_extract_pairs(self, orig_texts, trans_texts):
        self._last_orig_texts = list(orig_texts)
        self._last_trans_texts = list(trans_texts)
        self.extract_dialog.set_translated_texts(self._last_trans_texts)
        self.extract_dialog.set_status(tr('共 {n} 段 · 原文与译文均已就绪，可切换视图或一键复制', n=len(orig_texts)))

    def _on_extract_status(self, msg):
        self.status_label.setText(msg)
        if '未检测到' in msg:
            self.extract_dialog.set_status(msg)

    def _on_extract_error(self, err):
        self.status_label.setText(tr('错误: {err}', err=err))
        self.extract_dialog.set_status(tr('错误: {err}', err=err))

    def _open_extract_from_last(self):
        view = 'trans' if self._last_trans_texts else 'orig'
        self.extract_dialog.set_data(self._last_orig_texts, self._last_trans_texts, view_mode=view)
        if self._last_orig_texts or self._last_trans_texts:
            self.extract_dialog.set_status(
                tr('共 {n} 段 · 可自由切换原文 / 译文 / 双语并复制', n=max(len(self._last_orig_texts), len(self._last_trans_texts)))
            )
        self.extract_dialog.show()
        self.extract_dialog.raise_()
        self.extract_dialog.activateWindow()

    def pick_window(self):
        windows = enum_visible_windows()
        if not windows:
            _show_message_box(self, QMessageBox.Information, tr('提示'), tr('未找到可用窗口'))
            return
        titles = [t[1] for t in windows]
        title, ok = _show_input_dialog(
            self, tr('选择应用窗口'), tr('请选择要翻译的窗口：'), items=titles, default=0, editable=False
        )
        if ok and title:
            for hwnd, t in windows:
                if t == title:
                    self.target_hwnd = hwnd
                    break

    def _is_in_drag_area(self, pos):
        """判断点击位置是否在可拖动区域（标题栏）

        可拖动区域：从窗口顶部到标题栏底部（不含设置按钮区域）。
        通过排除可交互控件（按钮、卡片、输入框）来避免误拖动。
        """
        # 获取点击位置的子控件
        child = self.childAt(pos)
        if child is None:
            # 点击在透明区域或 container 边距区，允许拖动
            return True
        # 排除交互控件：按钮、卡片、输入框、复选框、滑块
        from PySide6.QtWidgets import (
            QPushButton, QComboBox, QCheckBox, QSlider, QLineEdit,
            QRadioButton, QScrollArea, QScrollBar
        )
        # 向上查找：可能是嵌套在 QLabel 里的图标等，需要检查父控件
        current = child
        while current is not None and current is not self:
            if isinstance(current, (QPushButton, QComboBox, QCheckBox, QSlider,
                                    QLineEdit, QRadioButton, QScrollArea, QScrollBar)):
                return False
            current = current.parentWidget() if hasattr(current, 'parentWidget') else None
        # 标题栏区域：logo + 标题 + 副标题（QLabel/QFrame）
        # 检查是否在标题栏 Y 范围内（顶部 ~80px 以内，含阴影边距）
        sm = 24  # SHADOW_MARGIN
        title_area_bottom = sm + 14 + 48 + 14  # 阴影 + 上边距 + logo高度 + 下间距
        if pos.y() <= title_area_bottom:
            return True
        # 其他非交互区域（如装饰分隔线、空白区）也允许拖动
        # 排除 ModeCard（可点击卡片）
        if isinstance(child, ModeCard):
            return False
        # QLabel 默认允许拖动（标题、副标题、装饰文字）
        from PySide6.QtWidgets import QLabel, QFrame
        if isinstance(child, (QLabel, QFrame)):
            return True
        return False

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._is_in_drag_area(event.position().toPoint()):
            self._drag_pos = event.globalPosition() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton and self._drag_pos is not None:
            self.move((event.globalPosition() - self._drag_pos).toPoint())
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.settings_panel.isVisible():
            self.settings_panel.setGeometry(0, 0, self.width(), self.height())

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_F6:
            self.toggle_translation()
        elif event.key() == Qt.Key_Escape:
            if self.settings_panel.isVisible():
                self._hide_settings()
            elif self.running:
                self.stop_translation()
            else:
                self.minimize_to_tray()
        super().keyPressEvent(event)

    def init_tray(self):
        self.tray = QSystemTrayIcon(self.logo_icon, self)
        self.tray.setToolTip(tr('时译 - 本地离线截图翻译'))
        menu = QMenu()
        hk_t = config.get('hotkey_screenshot_translate', 'Alt+Q')
        hk_e = config.get('hotkey_extract_text', 'Alt+W')
        hk_l = config.get('hotkey_toggle_live', 'F6')

        act_snip = QAction(tr('截图翻译 ({hk})', hk=hk_t), self)
        act_snip.triggered.connect(self.trigger_screenshot_translate)
        act_extract = QAction(tr('提取文字 ({hk})', hk=hk_e), self)
        act_extract.triggered.connect(self.trigger_extract_text)
        act_open_extract = QAction(tr('打开文字提取窗口'), self)
        act_open_extract.triggered.connect(self._open_extract_from_last)
        self.act_tray_realtime = QAction(tr('实时持续翻译'), self)
        self.act_tray_realtime.setCheckable(True)
        self.act_tray_realtime.setChecked(config.get('realtime_mode', False))
        self.act_tray_realtime.toggled.connect(self._on_tray_realtime_toggled)
        self.act_tray_auto_dismiss = QAction(tr('点击页面自动退出译文'), self)
        self.act_tray_auto_dismiss.setCheckable(True)
        self.act_tray_auto_dismiss.setChecked(config.get('auto_dismiss_on_click', True))
        self.act_tray_auto_dismiss.toggled.connect(self._on_auto_dismiss_changed)
        act_toggle = QAction(tr('开始/停止翻译 ({hk})', hk=hk_l), self)
        act_toggle.triggered.connect(self.toggle_translation)
        act_show = QAction(tr('显示主窗口'), self)
        act_show.triggered.connect(self.restore_from_tray)
        act_quit = QAction(tr('退出'), self)
        act_quit.triggered.connect(self.quit_app)

        menu.addAction(act_snip)
        menu.addAction(act_extract)
        menu.addAction(act_open_extract)
        menu.addSeparator()
        menu.addAction(self.act_tray_realtime)
        menu.addAction(self.act_tray_auto_dismiss)
        menu.addAction(act_toggle)
        menu.addAction(act_show)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.restore_from_tray)
        self.tray.show()

    def toggle_translation(self):
        config['src_lang'] = self.src_combo.currentText()
        config['dest_lang'] = self.dest_combo.currentText()
        config['translation_source'] = self.settings_panel.current_provider
        save_config(config)

        if self.mode == 'extract':
            self.trigger_extract_text()
            return
        if self.mode == 'window' and not self.target_hwnd:
            self.pick_window()
            if not self.target_hwnd:
                return
        if self.mode == 'region' and not self.region:
            self.trigger_screenshot_translate()
            return

        if self.running:
            self.stop_translation()
        elif config.get('realtime_mode', False):
            self.start_translation()
        else:
            self._run_oneshot_translate(
                mode=self.mode, region=self.region, target_hwnd=self.target_hwnd,
            )

    def _capture_mode_frame_hash(self):
        """对当前模式区域做 1ms 轻量哈希，静态画面直接跳过 OCR 避免闪烁与耗电。"""
        try:
            if self.mode == 'region' and self.region:
                from shiyi.capture import get_dpi_scale, logical_to_physical_rect
                px, py, pw, ph = logical_to_physical_rect(*self.region, get_dpi_scale())
                img = capture_region(px, py, pw, ph)
            elif self.mode == 'window' and self.target_hwnd:
                px, py, pw, ph = get_window_rect(self.target_hwnd)
                if pw <= 0 or ph <= 0:
                    return None
                img = capture_region(px, py, pw, ph)
            else:
                img = capture_fullscreen()
            return frame_hash(img)
        except Exception:
            return None

    def start_translation(self, show_tray_tip=True, seed_current_frame=False):
        self._stop_click_watch()
        self.running = True
        self._sync_toggle_button_label()
        self.btn_toggle.setStyleSheet('''
            QPushButton {
                color: white;
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #e74c3c, stop:1 #f55b4b);
                border: none;
                border-radius: 14px;
                padding: 0 28px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #c0392b, stop:1 #e74c3c);
            }
            QPushButton:pressed {
                background: #a5281b;
            }
            QPushButton:disabled {
                background: #c5cdd6;
                color: #ffffff;
            }
        ''')
        self.status_dot.setStyleSheet('background: #4a90e2; border-radius: 4px;')
        self.status_label.setText(tr('准备中...'))
        if self.mode == 'fullscreen':
            self.overlay.set_fullscreen()
        self.hide()
        self.float_bar.set_realtime(True)
        self.float_bar.set_auto_dismiss(config.get('auto_dismiss_on_click', True))
        self.float_bar.set_status(tr('实时监控中'))
        if not self.float_bar.isVisible():
            self._position_float_bar_for_mode()
        self.float_bar.show()
        self.float_bar.raise_()
        if show_tray_tip:
            self.tray.showMessage(
                tr('时译'), tr('实时翻译已开始，主窗口已隐藏到托盘'),
                QSystemTrayIcon.Information, 2500
            )
        self._last_frame_hash = self._capture_mode_frame_hash() if seed_current_frame else None
        self._pending_change_frames = 0  # 连续变化帧计数
        self._dispatch_started_at = None
        self._last_process_ms = 500  # 上次处理耗时估计，用于动态间隔

        use_dyn = config.get('dyn_interval', True)
        if use_dyn:
            # 字幕场景（选区/窗口）：从 config 读取激进循环间隔
            # 全屏场景：从 config 读取保守间隔
            if self.mode in ('region', 'window'):
                self._base_interval = int(config.get('subtitle_interval_ms', 200))
            else:
                self._base_interval = int(config.get('fullscreen_interval_ms', 350))
        else:
            self._base_interval = 1000
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check_and_dispatch)
        self.timer.start(self._base_interval)
        if not seed_current_frame:
            self.check_and_dispatch()

    def stop_translation(self, keep_overlay=False, show_main=True):
        self.running = False
        self._sync_toggle_button_label()
        self.btn_toggle.setStyleSheet('''
            QPushButton {
                color: white;
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #4a90e2, stop:1 #5ba0f2);
                border: none;
                border-radius: 14px;
                padding: 0 28px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #357abd, stop:1 #4a90e2);
            }
            QPushButton:pressed {
                background: #2c6cb0;
            }
            QPushButton:disabled {
                background: #c5cdd6;
                color: #ffffff;
            }
        ''')
        self.status_dot.setStyleSheet('background: #95a5b5; border-radius: 4px;')
        self.status_label.setText(tr('已停止'))
        if hasattr(self, 'timer'):
            self.timer.stop()
        if self.worker and self.worker.isRunning():
            self.worker.abort()
        # 重置去重状态，避免下次启动时误判为"内容无变化"
        reset_dedup_state()
        if not keep_overlay:
            self.float_bar.hide()
            self.overlay.hide_overlay()
        if show_main:
            self.show()
            self.activateWindow()
            self.raise_()

    def dispatch_worker(self):
        if self.worker and self.worker.isRunning():
            return
        provider = self.settings_panel.current_provider
        src = self.src_combo.currentText()
        dest = self.dest_combo.currentText()
        self.worker = TranslationWorker(
            src, dest, mode=self.mode,
            target_hwnd=self.target_hwnd,
            region=self.region, provider=provider
        )
        self.worker.result_ready.connect(self.on_result_ready)
        self.worker.batch_start.connect(self.on_batch_start)
        self.worker.batch_pairs.connect(self._on_live_pairs)
        self.worker.batch_done.connect(self.on_batch_done)
        self.worker.finished_status.connect(self.on_status)
        self.worker.finished_error.connect(self.on_error)
        self.worker.overlay_geometry.connect(self.on_overlay_geometry)
        self.worker.progress.connect(self.on_progress)
        self.worker.start()

    def on_overlay_geometry(self, x, y, w, h):
        self.overlay.set_geometry(x, y, w, h)

    def on_batch_start(self, count, boxes=None, line_heights=None):
        self.overlay.begin_batch(count, boxes=boxes, line_heights=line_heights)

    def on_result_ready(self, box, translated, bg_color=None, fg_color=None):
        self.overlay.add_result(box, translated, bg_color=bg_color, fg_color=fg_color)

    def _on_live_pairs(self, orig_texts, trans_texts):
        self._last_orig_texts = list(orig_texts)
        self._last_trans_texts = list(trans_texts)
        if self.float_bar.isVisible():
            self.float_bar.set_texts(self._last_orig_texts, self._last_trans_texts)

    def check_and_dispatch(self):
        if not self.running:
            return
        if self.worker and self.worker.isRunning():
            return
        is_subtitle_mode = self.mode in ('region', 'window')
        if config.get('frame_hash', True):
            cur_hash = self._capture_mode_frame_hash()
            if cur_hash is None:
                return
            if self._last_frame_hash is not None:
                dist = frame_hash_distance(cur_hash, self._last_frame_hash)
                frame_thresh = 2 if is_subtitle_mode else int(config.get('frame_hash_threshold', 4))
                if dist < frame_thresh:
                    self._pending_change_frames = 0
                    return
                confirm_frames = 1 if is_subtitle_mode else int(config.get('frame_confirm_frames', 2))
                self._pending_change_frames += 1
                if self._pending_change_frames < confirm_frames:
                    self._last_frame_hash = cur_hash
                    return
            self._last_frame_hash = cur_hash
            self._pending_change_frames = 0

        # 记录开始时间，用于动态间隔调整
        import time
        self._dispatch_started_at = time.time()
        self.dispatch_worker()

    def _update_interval(self, process_ms):
        """根据单次处理耗时动态调整下一次 timer 间隔"""
        if not config.get('dyn_interval', True):
            return
        # 字幕场景：激进区间 100ms ~ 1000ms（字幕一出现就翻译）
        # 全屏场景：保守区间 150ms ~ 2000ms
        is_subtitle_mode = self.mode in ('region', 'window')
        if is_subtitle_mode:
            min_int, max_int = 100, 1000
            target = max(min_int, min(max_int, int(process_ms * 0.15 + 100)))
        else:
            min_int, max_int = 150, 2000
            target = max(min_int, min(max_int, int(process_ms * 0.25 + 200)))
        if hasattr(self, 'timer') and self.timer is not None:
            try:
                self.timer.setInterval(target)
            except Exception:
                pass

    def on_batch_done(self):
        self.overlay.finish_batch()
        if self.float_bar.isVisible():
            self.float_bar.raise_()
        # 计算本次处理耗时，更新动态间隔
        import time
        if getattr(self, '_dispatch_started_at', None) is not None:
            process_ms = (time.time() - self._dispatch_started_at) * 1000
            self._last_process_ms = process_ms
            self._update_interval(process_ms)

    def on_progress(self, done, total):
        if self.running and total > 0:
            pct = int(done * 100 / total)
            self.status_label.setText(tr('翻译进度 {done}/{total} ({pct}%)', done=done, total=total, pct=pct))

    def on_status(self, msg):
        self.status_label.setText(msg)
        if self.running and self.float_bar.isVisible():
            if '翻译中' in msg:
                self.float_bar.set_status(tr('翻译更新中...'))
            elif '完成' in msg:
                self.float_bar.set_status(tr('实时监控中'))
            elif '跳过' in msg or 'OCR' in msg:
                self.float_bar.set_status(tr('实时监控中'))
            else:
                self.float_bar.set_status(msg)

    def on_error(self, err):
        self.status_label.setText(tr('错误: {err}', err=err))

    def notify_background_ready(self):
        hk_t = config.get('hotkey_screenshot_translate', 'Alt+Q')
        hk_e = config.get('hotkey_extract_text', 'Alt+W')
        self.tray.showMessage(
            tr('时译已在后台运行'),
            tr('{t} 截图翻译 · {e} 提取文字\n单击右下角托盘图标可打开主界面', t=hk_t, e=hk_e),
            QSystemTrayIcon.Information, 3000,
        )

    def minimize_to_tray(self):
        self.hide()
        self.notify_background_ready()

    def quit_app(self):
        from PySide6.QtWidgets import QApplication
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def restore_from_tray(self, reason=None):
        if reason == QSystemTrayIcon.Context:
            return
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def closeEvent(self, event):
        if hasattr(self, 'hotkey_mgr'):
            self.hotkey_mgr.unregister_all()
        self._clear_snapshot_overlay()
        self.stop_translation(keep_overlay=False, show_main=False)
        if self.worker and self.worker.isRunning():
            self.worker.wait(3000)
        save_config(config)
        self.tray.hide()
        self.float_bar.close()
        self.extract_dialog.close()
        self.overlay.close()
        translate_pool.shutdown(wait=False)
        try:
            from shiyi.translation import _stop_llama_server
            _stop_llama_server()
        except Exception:
            pass
        event.accept()
