"""截图翻译浮动操作条 & 文字提取窗口（支持原文 / 译文 / 双语对照提取与一键复制）"""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QPushButton, QLabel,
    QPlainTextEdit, QFrame,
)

from shiyi.capture import exclude_from_capture
from shiyi.i18n import tr


def _format_paragraphs(items):
    """将文本列表格式化为干净易读的段落文本。"""
    cleaned = [t.strip() for t in (items or []) if t and t.strip()]
    return '\n\n'.join(cleaned)


def _format_bilingual(orig_items, trans_items):
    """格式化双语对照文本。"""
    lines = []
    n = max(len(orig_items or []), len(trans_items or []))
    for i in range(n):
        o = (orig_items[i].strip() if orig_items and i < len(orig_items) and orig_items[i] else '')
        t = (trans_items[i].strip() if trans_items and i < len(trans_items) and trans_items[i] else '')
        if o and t and o != t:
            lines.append(f'{o}\n{t}')
        elif t or o:
            lines.append(t or o)
    return '\n\n'.join(lines)


class FloatingActionBar(QWidget):
    """截图翻译完成后贴合选区边缘显示的轻量浮动操作条（不入截屏）。"""

    open_extract_requested = Signal()
    realtime_toggled = Signal(bool)
    auto_dismiss_toggled = Signal(bool)
    resnip_requested = Signal()
    close_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._orig_texts = []
        self._trans_texts = []
        self._region = None
        self._realtime = False
        self._auto_dismiss = True

        flags = Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(2, 2, 2, 2)

        pill = QFrame(self)
        pill.setObjectName('floatPill')
        pill.setStyleSheet('''
            QFrame#floatPill {
                background-color: rgba(24, 29, 38, 242);
                border: 1px solid rgba(255, 255, 255, 40);
                border-radius: 10px;
            }
            QLabel {
                color: #b8c4d4;
                background: transparent;
                font-family: 'Microsoft YaHei';
                font-size: 11px;
                padding: 0 4px;
            }
            QPushButton {
                color: #edf2f7;
                background: rgba(255, 255, 255, 18);
                border: 1px solid rgba(255, 255, 255, 22);
                border-radius: 6px;
                padding: 4px 10px;
                font-family: 'Microsoft YaHei';
                font-size: 11px;
            }
            QPushButton:hover {
                background: rgba(74, 144, 226, 210);
                border-color: rgba(120, 180, 255, 220);
            }
            QPushButton:disabled {
                color: #6b7785;
                background: rgba(255, 255, 255, 8);
            }
            QPushButton#btnPrimary {
                background: #3b82f6;
                border-color: #60a5fa;
                color: #ffffff;
                font-weight: bold;
            }
            QPushButton#btnPrimary:hover {
                background: #2563eb;
            }
            QPushButton#btnRealtime[active="true"] {
                background: #0e9f6e;
                border-color: #34d399;
                color: #ffffff;
                font-weight: bold;
            }
            QPushButton#btnRealtime[active="true"]:hover {
                background: #057a55;
            }
            QPushButton#btnAutoDismiss[active="true"] {
                background: rgba(74, 144, 226, 75);
                border-color: rgba(120, 180, 255, 160);
                color: #eaf4ff;
            }
            QPushButton#btnClose {
                padding: 4px 8px;
                background: rgba(231, 76, 60, 45);
                border-color: rgba(231, 76, 60, 90);
            }
            QPushButton#btnClose:hover {
                background: #e74c3c;
            }
        ''')
        lay = QHBoxLayout(pill)
        lay.setContentsMargins(8, 5, 6, 5)
        lay.setSpacing(6)

        self.lbl_status = QLabel(tr('识别中...'))
        self.lbl_status.setFixedWidth(96)
        self.lbl_status.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.lbl_status)

        self.btn_copy_trans = QPushButton(tr('复制译文'))
        self.btn_copy_trans.setObjectName('btnPrimary')
        self.btn_copy_trans.setFixedWidth(72)
        self.btn_copy_trans.setCursor(Qt.PointingHandCursor)
        self.btn_copy_trans.clicked.connect(self._copy_trans)
        lay.addWidget(self.btn_copy_trans)

        self.btn_copy_orig = QPushButton(tr('复制原文'))
        self.btn_copy_orig.setFixedWidth(72)
        self.btn_copy_orig.setCursor(Qt.PointingHandCursor)
        self.btn_copy_orig.clicked.connect(self._copy_orig)
        lay.addWidget(self.btn_copy_orig)

        self.btn_extract = QPushButton(tr('提取文字'))
        self.btn_extract.setFixedWidth(68)
        self.btn_extract.setCursor(Qt.PointingHandCursor)
        self.btn_extract.clicked.connect(self.open_extract_requested.emit)
        lay.addWidget(self.btn_extract)

        self.btn_realtime = QPushButton(tr('实时: 关'))
        self.btn_realtime.setObjectName('btnRealtime')
        self.btn_realtime.setFixedWidth(68)
        self.btn_realtime.setCursor(Qt.PointingHandCursor)
        self.btn_realtime.setToolTip(tr('切换单次翻译 / 实时持续刷新'))
        self.btn_realtime.clicked.connect(self._on_realtime_clicked)
        lay.addWidget(self.btn_realtime)

        self.btn_auto_dismiss = QPushButton(tr('点退: 开'))
        self.btn_auto_dismiss.setObjectName('btnAutoDismiss')
        self.btn_auto_dismiss.setFixedWidth(68)
        self.btn_auto_dismiss.setCursor(Qt.PointingHandCursor)
        self.btn_auto_dismiss.setToolTip(tr('点击页面/超链接后自动退出翻译浮层（单次模式生效）'))
        self.btn_auto_dismiss.clicked.connect(self._on_auto_dismiss_clicked)
        lay.addWidget(self.btn_auto_dismiss)

        self.btn_resnip = QPushButton(tr('重截'))
        self.btn_resnip.setFixedWidth(48)
        self.btn_resnip.setCursor(Qt.PointingHandCursor)
        self.btn_resnip.clicked.connect(self.resnip_requested.emit)
        lay.addWidget(self.btn_resnip)

        self.btn_close = QPushButton('✕')
        self.btn_close.setObjectName('btnClose')
        self.btn_close.setFixedWidth(30)
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.setToolTip(tr('关闭浮层'))
        self.btn_close.clicked.connect(self.close_requested.emit)
        lay.addWidget(self.btn_close)

        outer.addWidget(pill)
        self.setFixedSize(self.sizeHint())
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._restore_btn_labels)
        self.hide()

    def showEvent(self, event):
        super().showEvent(event)
        exclude_from_capture(self)

    def set_status(self, text):
        # 固定宽度截断显示，绝不触发 adjustSize/重新定位，彻底杜绝功能栏左右跳动
        fm = self.lbl_status.fontMetrics()
        elided = fm.elidedText(str(text), Qt.ElideRight, self.lbl_status.width() - 6)
        self.lbl_status.setText(elided)
        self.lbl_status.setToolTip(str(text))

    def set_realtime(self, enabled):
        self._realtime = bool(enabled)
        self.btn_realtime.setText(tr('实时: 开') if self._realtime else tr('实时: 关'))
        self.btn_realtime.setProperty('active', 'true' if self._realtime else 'false')
        self.btn_realtime.style().unpolish(self.btn_realtime)
        self.btn_realtime.style().polish(self.btn_realtime)

    def _on_realtime_clicked(self):
        self.set_realtime(not self._realtime)
        self.realtime_toggled.emit(self._realtime)

    def set_auto_dismiss(self, enabled):
        self._auto_dismiss = bool(enabled)
        self.btn_auto_dismiss.setText(tr('点退: 开') if self._auto_dismiss else tr('点退: 关'))
        self.btn_auto_dismiss.setProperty('active', 'true' if self._auto_dismiss else 'false')
        self.btn_auto_dismiss.style().unpolish(self.btn_auto_dismiss)
        self.btn_auto_dismiss.style().polish(self.btn_auto_dismiss)

    def _on_auto_dismiss_clicked(self):
        self.set_auto_dismiss(not self._auto_dismiss)
        self.auto_dismiss_toggled.emit(self._auto_dismiss)

    def set_texts(self, orig_texts=None, trans_texts=None):
        if orig_texts is not None:
            self._orig_texts = list(orig_texts)
        if trans_texts is not None:
            self._trans_texts = list(trans_texts)
        self.btn_copy_orig.setEnabled(bool(self._orig_texts))
        self.btn_copy_trans.setEnabled(bool(self._trans_texts))

    def position_near_rect(self, rx, ry, rw, rh):
        self._region = (rx, ry, rw, rh)
        bw, bh = self.width(), self.height()
        screen = QGuiApplication.primaryScreen().availableGeometry()
        x = rx + rw - bw
        x = max(screen.left() + 6, min(x, screen.right() - bw - 6))
        y = ry + rh + 8
        if y + bh > screen.bottom() - 6:
            y = ry - bh - 8
        if y < screen.top() + 6:
            y = screen.bottom() - bh - 12
        self.move(int(x), int(y))

    def _copy_orig(self):
        txt = _format_paragraphs(self._orig_texts)
        if not txt:
            return
        QGuiApplication.clipboard().setText(txt)
        self.btn_copy_orig.setText(tr('已复制 ✓'))
        self._flash_timer.start(1200)

    def _copy_trans(self):
        txt = _format_paragraphs(self._trans_texts)
        if not txt:
            return
        QGuiApplication.clipboard().setText(txt)
        self.btn_copy_trans.setText(tr('已复制 ✓'))
        self._flash_timer.start(1200)

    def _restore_btn_labels(self):
        self.btn_copy_orig.setText(tr('复制原文'))
        self.btn_copy_trans.setText(tr('复制译文'))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close_requested.emit()
        super().keyPressEvent(event)


class TextExtractDialog(QWidget):
    """文字提取窗口：自由切换 原文 / 译文 / 双语对照，支持编辑与一键复制。"""

    resnip_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._orig_texts = []
        self._trans_texts = []
        self._view_mode = 'orig'  # 'orig' | 'trans' | 'bilingual'
        self._pinned = True

        self.setWindowTitle(tr('提取文字 · 本地离线'))
        self.setWindowFlags(Qt.Window | Qt.WindowStaysOnTopHint)
        self.resize(560, 440)
        self.setMinimumSize(420, 300)
        self.setStyleSheet('''
            QWidget {
                background-color: #f7f9fc;
                color: #1a2736;
                font-family: 'Microsoft YaHei';
            }
            QPushButton {
                background: #ffffff;
                border: 1px solid #d5dde7;
                border-radius: 8px;
                padding: 6px 14px;
                font-size: 12px;
                color: #2a3540;
            }
            QPushButton:hover {
                background: #eef5ff;
                border-color: #9dc2ef;
            }
            QPushButton:disabled {
                color: #9aa4b2;
                background: #f0f3f7;
            }
            QPushButton[active="true"] {
                background: #4a90e2;
                border-color: #357abd;
                color: #ffffff;
                font-weight: bold;
            }
            QPushButton#btnPrimary {
                background: #4a90e2;
                border-color: #357abd;
                color: #ffffff;
                font-weight: bold;
            }
            QPushButton#btnPrimary:hover {
                background: #357abd;
            }
            QPlainTextEdit {
                background: #ffffff;
                border: 1px solid #d5dde7;
                border-radius: 10px;
                padding: 10px;
                font-family: 'Microsoft YaHei';
                font-size: 13px;
                color: #161a22;
                selection-background-color: #cce2ff;
                selection-color: #161a22;
            }
        ''')

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # 顶部视图切换栏
        top = QHBoxLayout()
        top.setSpacing(6)
        self.btn_tab_orig = QPushButton(tr('原文'))
        self.btn_tab_trans = QPushButton(tr('译文'))
        self.btn_tab_bi = QPushButton(tr('双语对照'))
        for btn, mode in (
            (self.btn_tab_orig, 'orig'),
            (self.btn_tab_trans, 'trans'),
            (self.btn_tab_bi, 'bilingual'),
        ):
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, m=mode: self.set_view_mode(m))
            top.addWidget(btn)

        top.addStretch(1)

        self.btn_pin = QPushButton(tr('置顶'))
        self.btn_pin.setCursor(Qt.PointingHandCursor)
        self.btn_pin.clicked.connect(self._toggle_pin)
        top.addWidget(self.btn_pin)
        root.addLayout(top)

        # 文本编辑/选择框
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText(tr('框选屏幕区域后，提取的原文或译文会显示在这里，可直接编辑或复制...'))
        root.addWidget(self.editor, 1)

        # 状态提示
        self.lbl_status = QLabel(tr('就绪'))
        self.lbl_status.setStyleSheet('color: #6b7785; font-size: 11px;')
        root.addWidget(self.lbl_status)

        # 底部一键操作栏
        bot = QHBoxLayout()
        bot.setSpacing(8)
        self.btn_copy_orig = QPushButton(tr('复制原文'))
        self.btn_copy_orig.setCursor(Qt.PointingHandCursor)
        self.btn_copy_orig.clicked.connect(self.copy_original)
        bot.addWidget(self.btn_copy_orig)

        self.btn_copy_trans = QPushButton(tr('复制译文'))
        self.btn_copy_trans.setObjectName('btnPrimary')
        self.btn_copy_trans.setCursor(Qt.PointingHandCursor)
        self.btn_copy_trans.clicked.connect(self.copy_translated)
        bot.addWidget(self.btn_copy_trans)

        self.btn_copy_cur = QPushButton(tr('复制当前'))
        self.btn_copy_cur.setCursor(Qt.PointingHandCursor)
        self.btn_copy_cur.clicked.connect(self.copy_current)
        bot.addWidget(self.btn_copy_cur)

        bot.addStretch(1)

        self.btn_resnip = QPushButton(tr('重新截图'))
        self.btn_resnip.setCursor(Qt.PointingHandCursor)
        self.btn_resnip.clicked.connect(self.resnip_requested.emit)
        bot.addWidget(self.btn_resnip)
        root.addLayout(bot)

        self._update_tab_styles()
        self._update_pin_style()

    def showEvent(self, event):
        super().showEvent(event)
        exclude_from_capture(self)

    def _toggle_pin(self):
        self._pinned = not self._pinned
        flags = Qt.Window | (Qt.WindowStaysOnTopHint if self._pinned else Qt.Widget)
        self.setWindowFlags(flags)
        self._update_pin_style()
        self.show()

    def _update_pin_style(self):
        self.btn_pin.setProperty('active', 'true' if self._pinned else 'false')
        self.btn_pin.style().unpolish(self.btn_pin)
        self.btn_pin.style().polish(self.btn_pin)

    def _update_tab_styles(self):
        for btn, mode in (
            (self.btn_tab_orig, 'orig'),
            (self.btn_tab_trans, 'trans'),
            (self.btn_tab_bi, 'bilingual'),
        ):
            btn.setProperty('active', 'true' if self._view_mode == mode else 'false')
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def set_status(self, text):
        self.lbl_status.setText(text)

    def set_data(self, orig_texts, trans_texts=None, view_mode=None):
        self._orig_texts = list(orig_texts or [])
        if trans_texts is not None:
            self._trans_texts = list(trans_texts)
        else:
            self._trans_texts = []
        if view_mode in ('orig', 'trans', 'bilingual'):
            self._view_mode = view_mode
        self._refresh_view()

    def set_translated_texts(self, trans_texts):
        self._trans_texts = list(trans_texts or [])
        self._refresh_view()

    def set_view_mode(self, mode):
        self._view_mode = mode
        self._refresh_view()

    def _refresh_view(self):
        self._update_tab_styles()
        self.btn_copy_orig.setEnabled(bool(self._orig_texts))
        self.btn_copy_trans.setEnabled(bool(self._trans_texts))
        if self._view_mode == 'orig':
            self.editor.setPlainText(_format_paragraphs(self._orig_texts))
        elif self._view_mode == 'trans':
            if self._trans_texts:
                self.editor.setPlainText(_format_paragraphs(self._trans_texts))
            elif self._orig_texts:
                self.editor.setPlainText(tr('本地翻译中，请稍候...'))
            else:
                self.editor.setPlainText('')
        else:
            self.editor.setPlainText(_format_bilingual(self._orig_texts, self._trans_texts))

    def copy_original(self):
        txt = _format_paragraphs(self._orig_texts)
        if txt:
            QGuiApplication.clipboard().setText(txt)
            self.lbl_status.setText(tr('已复制原文（{n} 字）', n=len(txt)))

    def copy_translated(self):
        txt = _format_paragraphs(self._trans_texts)
        if txt:
            QGuiApplication.clipboard().setText(txt)
            self.lbl_status.setText(tr('已复制译文（{n} 字）', n=len(txt)))

    def copy_current(self):
        txt = self.editor.toPlainText().strip()
        if txt:
            QGuiApplication.clipboard().setText(txt)
            self.lbl_status.setText(tr('已复制当前内容（{n} 字）', n=len(txt)))
