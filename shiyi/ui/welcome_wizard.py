"""首次启动引导对话框

三步流程：
  1. 选择软件界面语言（中文 / English）
  2. 选择默认翻译源
  3. 选择翻译预设（性能 / 综合 / 精细）

完成后写入 config['first_run_completed'] = True
「恢复默认」按钮也会复用此对话框，让用户重新走一遍设置。
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QColor, QPixmap, QIcon, QLinearGradient, QBrush
from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QStackedWidget, QFrame, QSizePolicy, QLayout
)

from shiyi.config import config, save_config, PRESETS, PROJECT_ROOT
from shiyi.i18n import tr, set_language, get_language, SUPPORTED_LANGS
from shiyi.translation import PROVIDERS
from shiyi.logo import load_logo_icon_tight


# 翻译源元数据（从 translation.py 中提取，附加图标与简要说明）
# 注：翻译源的 name/desc 在 translation.py 中是中文，这里通过 tr() 做多语言
_PROVIDER_ORDER = ['local', 'mymemory', 'baidu', 'youdao', 'deepl', 'ai']
_PROVIDER_DESC = {
    'local': {
        'zh': '完全本地离线运行（CTranslate2），无需联网和密钥',
        'en': 'Fully offline local translation (CTranslate2), no key needed',
    },
    'mymemory': {
        'zh': '无需配置即用，适合快速体验',
        'en': 'No config needed, quick to try',
    },
    'baidu': {
        'zh': '国内速度快，免费额度 1万字符/月',
        'en': 'Fast in China, 10k chars/month free',
    },
    'youdao': {
        'zh': '国内稳定，免费额度 48万字符/月',
        'en': 'Stable in China, 480k chars/month free',
    },
    'deepl': {
        'zh': '翻译质量最高，适合长文/文学',
        'en': 'Best quality, good for long text',
    },
    'ai': {
        'zh': '翻译质量最佳，支持上下文理解',
        'en': 'Best quality, context-aware',
    },
}

_PRESET_ORDER = ['fast', 'balanced', 'accurate']
_PRESET_META = {
    'fast': {
        'name_zh': '性能', 'name_en': 'Performance',
        'desc_zh': '最快翻译速度，降低 OCR 负载',
        'desc_en': 'Fastest speed, lower OCR load',
    },
    'balanced': {
        'name_zh': '综合', 'name_en': 'Balanced',
        'desc_zh': '平衡速度与准确度（推荐）',
        'desc_en': 'Speed and accuracy balanced (recommended)',
    },
    'accurate': {
        'name_zh': '精细', 'name_en': 'Accurate',
        'desc_zh': '最高准确度，高分辨率 OCR',
        'desc_en': 'Highest accuracy, high-res OCR',
    },
}


class _OptionCard(QFrame):
    """可点击的选项卡片：图标 + 标题 + 描述 + 选中状态

    注意：不使用 QButtonGroup（PySide6 中 addButton 只接受 QAbstractButton
    子类，不接受 QFrame）。改用 clicked 信号 + 回调手动管理互斥选中。
    """
    clicked = Signal(object)  # 发送自身引用

    def __init__(self, icon, title, desc, parent=None):
        super().__init__(parent)
        self._selected = False
        self.setFixedHeight(72)
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName('optionCard')

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(14)

        if icon is not None:
            icon_lbl = QLabel()
            icon_lbl.setPixmap(icon.pixmap(40, 40))
            icon_lbl.setFixedSize(40, 40)
            lay.addWidget(icon_lbl)

        txt = QVBoxLayout()
        txt.setSpacing(2)
        self.title_lbl = QLabel(title)
        self.title_lbl.setFont(QFont('Microsoft YaHei', 11, QFont.Bold))
        self.title_lbl.setStyleSheet('color: #1a2736; background: transparent;')
        txt.addWidget(self.title_lbl)

        self.desc_lbl = QLabel(desc)
        self.desc_lbl.setFont(QFont('Microsoft YaHei', 9))
        self.desc_lbl.setStyleSheet('color: #7a8492; background: transparent;')
        self.desc_lbl.setWordWrap(True)
        txt.addWidget(self.desc_lbl)
        lay.addLayout(txt, 1)

        self._check = QLabel('●')
        self._check.setFont(QFont('Arial', 14))
        self._check.setFixedSize(24, 24)
        self._check.setAlignment(Qt.AlignCenter)
        self._check.setStyleSheet('color: transparent; background: transparent;')
        lay.addWidget(self._check)

        self._update_style()

    def _update_style(self):
        if self._selected:
            self.setStyleSheet('''
                QFrame#optionCard {
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                        stop:0 #eaf3fc, stop:1 #f0f7fd);
                    border: 2px solid #4a90e2;
                    border-radius: 12px;
                }
            ''')
            self._check.setStyleSheet('color: #4a90e2; background: transparent;')
        else:
            self.setStyleSheet('''
                QFrame#optionCard {
                    background: #ffffff;
                    border: 1.5px solid #e4e8ed;
                    border-radius: 12px;
                }
                QFrame#optionCard:hover {
                    border-color: #b5c9e0;
                    background: #f8fafd;
                }
            ''')
            self._check.setStyleSheet('color: transparent; background: transparent;')

    def set_selected(self, selected):
        self._selected = selected
        self._update_style()

    def is_selected(self):
        return self._selected

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self)
        super().mousePressEvent(event)


class WelcomeWizard(QDialog):
    """首次启动引导：语言 → 翻译源 → 预设

    完成后通过 QApplication.exit(RESTART_EXIT_CODE) 触发应用重启，
    确保语言切换、预设参数等配置在全新进程中生效。
    """

    # 自定义退出码：表示需要重启应用
    RESTART_EXIT_CODE = 1001

    completed = Signal()  # 用户完成引导后发出

    WIZARD_WIDTH = 600
    WIZARD_HEIGHT = 520

    def __init__(self, parent=None, is_reset=False):
        super().__init__(parent)
        # 对话框为独立顶层窗口，避免继承主窗口透明属性
        self.setWindowFlags(Qt.Window | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setAttribute(Qt.WA_NoSystemBackground, False)
        self.setWindowIcon(load_logo_icon_tight(64))
        # 设置窗口标题，避免默认显示 "python"
        self.setWindowTitle(tr('初始化设置'))

        self._is_reset = is_reset
        self._current_step = 0
        self._lang_choice = get_language()
        self._provider_choice = config.get('translation_source', 'mymemory')
        self._preset_choice = config.get('preset', 'balanced')

        self._init_ui()
        self._retranslate()
        # 关键：在 _init_ui 完成后再设固定尺寸，确保所有子控件
        # 的 sizeHint 已计算完毕，不会覆盖固定尺寸约束
        self.setFixedSize(self.WIZARD_WIDTH, self.WIZARD_HEIGHT)
        self._center_on_screen()

    def sizeHint(self):
        """重写：锁定 sizeHint，防止 QStackedWidget 切换页面时
        因子控件 sizeHint 变化导致对话框大小抖动"""
        from PySide6.QtCore import QSize
        return QSize(self.WIZARD_WIDTH, self.WIZARD_HEIGHT)

    def minimumSizeHint(self):
        """重写：锁定 minimumSizeHint，与 sizeHint 保持一致"""
        from PySide6.QtCore import QSize
        return QSize(self.WIZARD_WIDTH, self.WIZARD_HEIGHT)

    def _center_on_screen(self):
        """将对话框居中到屏幕中央"""
        try:
            screen = self.screen().availableGeometry()
        except Exception:
            from PySide6.QtGui import QGuiApplication
            screen = QGuiApplication.primaryScreen().availableGeometry()
        self.move(
            screen.center().x() - self.width() // 2,
            screen.center().y() - self.height() // 2
        )

    # ============================================================
    # UI 构建
    # ============================================================

    def _init_ui(self):
        self.setStyleSheet('''
            QDialog { background: #f7f9fc; }
            QLabel { background: transparent; }
            QPushButton {
                font-family: 'Microsoft YaHei';
            }
        ''')

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        # 关键：使用 SetFixedSize 约束，禁止 layout 根据子控件的
        # sizeHint 变化而调整对话框大小
        outer.setSizeConstraint(QLayout.SetFixedSize)

        # ===== 标题区 =====
        header = QFrame()
        header.setFixedHeight(110)
        header.setStyleSheet('''
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #4a90e2, stop:1 #5ba0f2);
                border: none;
                border-top-left-radius: 0px;
                border-top-right-radius: 0px;
            }
        ''')
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(32, 24, 32, 20)
        h_lay.setSpacing(16)

        logo_lbl = QLabel()
        logo_lbl.setPixmap(load_logo_icon_tight(56).pixmap(56, 56))
        logo_lbl.setFixedSize(56, 56)
        h_lay.addWidget(logo_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(4)
        self.title_main = QLabel()
        self.title_main.setFont(QFont('Microsoft YaHei', 18, QFont.Bold))
        self.title_main.setStyleSheet('color: white; background: transparent;')
        title_col.addWidget(self.title_main)

        self.title_sub = QLabel()
        self.title_sub.setFont(QFont('Microsoft YaHei', 9))
        self.title_sub.setStyleSheet('color: rgba(255,255,255,200); background: transparent;')
        title_col.addWidget(self.title_sub)
        h_lay.addLayout(title_col, 1)
        outer.addWidget(header)

        # ===== 步骤指示器 =====
        self._step_indicators = []
        step_bar = QHBoxLayout()
        step_bar.setContentsMargins(32, 16, 32, 8)
        step_bar.setSpacing(8)
        for i in range(3):
            dot = QLabel()
            dot.setFixedSize(10, 10)
            dot.setStyleSheet('background: #d0d5dd; border-radius: 5px;')
            self._step_indicators.append(dot)
            step_bar.addWidget(dot)
            if i < 2:
                line = QFrame()
                line.setFixedHeight(2)
                line.setStyleSheet('background: #d0d5dd;')
                step_bar.addWidget(line, 1)
        outer.addLayout(step_bar)

        # ===== 内容区（QStackedWidget） =====
        # 关键：给 QStackedWidget 设固定最小/最大宽度，避免切换页面时
        # 因子页面宽度 sizeHint 不同导致窗口宽度抖动
        content_width = 600
        self._stack = QStackedWidget()
        self._stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._stack.setMinimumWidth(content_width)
        self._stack.setMaximumWidth(content_width)
        outer.addWidget(self._stack, 1)

        # 三个页面
        self._page_lang = self._build_lang_page()
        self._page_provider = self._build_provider_page()
        self._page_preset = self._build_preset_page()
        # 给所有页面设置相同的固定宽度 + sizePolicy，避免宽度 sizeHint 差异
        for page in (self._page_lang, self._page_provider, self._page_preset):
            page.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            page.setMinimumWidth(content_width)
            page.setMaximumWidth(content_width)
        self._stack.addWidget(self._page_lang)
        self._stack.addWidget(self._page_provider)
        self._stack.addWidget(self._page_preset)

        # ===== 按钮区 =====
        btn_bar = QHBoxLayout()
        btn_bar.setContentsMargins(32, 8, 32, 24)
        btn_bar.setSpacing(12)

        self._btn_back = QPushButton()
        self._btn_back.setFixedHeight(40)
        self._btn_back.setCursor(Qt.PointingHandCursor)
        self._btn_back.setStyleSheet('''
            QPushButton {
                color: #5a6674; background: #ffffff;
                border: 1.5px solid #d0d5dd; border-radius: 10px;
                padding: 0 24px; font-size: 10pt;
            }
            QPushButton:hover { border-color: #b5c9e0; background: #f8fafd; }
            QPushButton:disabled { color: #c5cdd6; border-color: #e4e8ed; }
        ''')
        self._btn_back.clicked.connect(self._go_back)
        btn_bar.addWidget(self._btn_back)

        btn_bar.addStretch()

        self._btn_skip = QPushButton()
        self._btn_skip.setFixedHeight(40)
        self._btn_skip.setCursor(Qt.PointingHandCursor)
        self._btn_skip.setStyleSheet('''
            QPushButton {
                color: #8a95a3; background: transparent;
                border: none; padding: 0 16px; font-size: 10pt;
            }
            QPushButton:hover { color: #5a6674; }
        ''')
        self._btn_skip.clicked.connect(self._finish)
        btn_bar.addWidget(self._btn_skip)

        self._btn_next = QPushButton()
        self._btn_next.setFixedHeight(40)
        self._btn_next.setCursor(Qt.PointingHandCursor)
        self._btn_next.setStyleSheet('''
            QPushButton {
                color: white;
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #4a90e2, stop:1 #5ba0f2);
                border: none; border-radius: 10px;
                padding: 0 32px; font-size: 10pt; font-weight: bold;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #357abd, stop:1 #4a90e2);
            }
        ''')
        self._btn_next.clicked.connect(self._go_next)
        btn_bar.addWidget(self._btn_next)

        outer.addLayout(btn_bar)

        self._update_step()

    def _build_lang_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(32, 8, 32, 16)
        lay.setSpacing(12)

        self._lang_step_title = QLabel()
        self._lang_step_title.setFont(QFont('Microsoft YaHei', 13, QFont.Bold))
        self._lang_step_title.setStyleSheet('color: #1a2736;')
        lay.addWidget(self._lang_step_title)

        self._lang_step_desc = QLabel()
        self._lang_step_desc.setFont(QFont('Microsoft YaHei', 9))
        self._lang_step_desc.setStyleSheet('color: #7a8492;')
        lay.addWidget(self._lang_step_desc)
        lay.addSpacing(8)

        self._lang_cards = {}
        for lang_code, lang_name in SUPPORTED_LANGS.items():
            card = _OptionCard(
                icon=None,
                title=lang_name,
                desc={'zh': '软件界面将使用此语言', 'en': 'Interface will use this language'}[lang_code],
            )
            card.setProperty('lang_code', lang_code)
            card.clicked.connect(lambda c, cards=self._lang_cards: self._select_exclusive(c, cards))
            lay.addWidget(card)
            self._lang_cards[lang_code] = card
            if lang_code == self._lang_choice:
                card.set_selected(True)

        lay.addStretch()
        return page

    def _build_provider_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(32, 8, 32, 16)
        lay.setSpacing(12)

        self._prov_step_title = QLabel()
        self._prov_step_title.setFont(QFont('Microsoft YaHei', 13, QFont.Bold))
        self._prov_step_title.setStyleSheet('color: #1a2736;')
        lay.addWidget(self._prov_step_title)

        self._prov_step_desc = QLabel()
        self._prov_step_desc.setFont(QFont('Microsoft YaHei', 9))
        self._prov_step_desc.setStyleSheet('color: #7a8492;')
        self._prov_step_desc.setWordWrap(True)
        lay.addWidget(self._prov_step_desc)
        lay.addSpacing(8)

        # 加载翻译源图标
        from shiyi.ui.settings_window import _load_provider_icon

        self._prov_cards = {}
        for key in _PROVIDER_ORDER:
            if key not in PROVIDERS:
                continue
            info = PROVIDERS[key]
            desc = _PROVIDER_DESC.get(key, {}).get(self._lang_choice, info.get('desc', ''))
            icon = _load_provider_icon(key, 40)
            card = _OptionCard(icon=icon, title=info['name'], desc=desc)
            card.setProperty('provider_key', key)
            card.clicked.connect(lambda c, cards=self._prov_cards: self._select_exclusive(c, cards))
            lay.addWidget(card)
            self._prov_cards[key] = card
            if key == self._provider_choice:
                card.set_selected(True)

        lay.addStretch()
        return page

    def _build_preset_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(32, 8, 32, 16)
        lay.setSpacing(12)

        self._preset_step_title = QLabel()
        self._preset_step_title.setFont(QFont('Microsoft YaHei', 13, QFont.Bold))
        self._preset_step_title.setStyleSheet('color: #1a2736;')
        lay.addWidget(self._preset_step_title)

        self._preset_step_desc = QLabel()
        self._preset_step_desc.setFont(QFont('Microsoft YaHei', 9))
        self._preset_step_desc.setStyleSheet('color: #7a8492;')
        self._preset_step_desc.setWordWrap(True)
        lay.addWidget(self._preset_step_desc)
        lay.addSpacing(8)

        self._preset_cards = {}
        for key in _PRESET_ORDER:
            meta = _PRESET_META[key]
            name = meta[f'name_{self._lang_choice}']
            desc = meta[f'desc_{self._lang_choice}']
            if key == 'balanced':
                desc += f"  ·  {tr('推荐')}"
            card = _OptionCard(icon=None, title=name, desc=desc)
            card.setProperty('preset_key', key)
            card.clicked.connect(lambda c, cards=self._preset_cards: self._select_exclusive(c, cards))
            lay.addWidget(card)
            self._preset_cards[key] = card
            if key == self._preset_choice:
                card.set_selected(True)

        lay.addStretch()
        return page

    # ============================================================
    # 卡片互斥选中
    # ============================================================

    def _select_exclusive(self, clicked_card, cards_dict):
        """点击某个卡片时，取消同组其他卡片的选中状态"""
        for card in cards_dict.values():
            card.set_selected(card is clicked_card)

    # ============================================================
    # 多语言：刷新所有可见文本
    # ============================================================

    def _retranslate(self):
        """根据当前语言刷新所有文本（语言切换后调用）"""
        # 窗口标题
        self.setWindowTitle(tr('初始化设置'))
        # 标题区
        if self._is_reset:
            self.title_main.setText(tr('初始化设置'))
            self.title_sub.setText(tr('重新进行初始设置'))
        else:
            self.title_main.setText(f"{tr('欢迎使用')} 时译")
            self.title_sub.setText(tr('首次使用请完成简单设置（约 30 秒）'))

        # 步骤 1：语言
        self._lang_step_title.setText(tr('选择软件界面语言'))
        self._lang_step_desc.setText(tr('稍后可在设置中修改'))

        # 步骤 2：翻译源
        self._prov_step_title.setText(tr('选择默认翻译源'))
        self._prov_step_desc.setText(tr('稍后可在设置中修改'))
        # 刷新翻译源卡片描述
        for key, card in self._prov_cards.items():
            desc = _PROVIDER_DESC.get(key, {}).get(self._lang_choice, '')
            card.desc_lbl.setText(desc)

        # 步骤 3：预设
        self._preset_step_title.setText(tr('选择翻译预设'))
        self._preset_step_desc.setText(tr('稍后可在设置中修改'))
        for key, card in self._preset_cards.items():
            meta = _PRESET_META[key]
            desc = meta[f'desc_{self._lang_choice}']
            if key == 'balanced':
                desc += f"  ·  {tr('推荐')}"
            card.desc_lbl.setText(desc)

        # 按钮
        self._btn_back.setText(tr('上一步'))
        self._btn_skip.setText(tr('跳过'))
        self._btn_next.setText(tr('下一步'))

        self._update_step()

    # ============================================================
    # 步骤切换逻辑
    # ============================================================

    def _update_step(self):
        """刷新步骤指示器和按钮状态"""
        # 步骤指示器
        for i, dot in enumerate(self._step_indicators):
            if i <= self._current_step:
                dot.setStyleSheet('background: #4a90e2; border-radius: 5px;')
            else:
                dot.setStyleSheet('background: #d0d5dd; border-radius: 5px;')

        # 切换页面
        self._stack.setCurrentIndex(self._current_step)

        # 按钮状态
        self._btn_back.setEnabled(self._current_step > 0)
        if self._current_step == 2:
            self._btn_next.setText(tr('完成'))
            self._btn_skip.hide()
        else:
            self._btn_next.setText(tr('下一步'))
            self._btn_skip.show()

    def _go_next(self):
        if self._current_step < 2:
            # 记录当前步骤的选择
            self._collect_step_choice(self._current_step)
            self._current_step += 1
            # 第一步选择语言后，立即应用语言切换（让后续步骤显示对应语言）
            if self._current_step == 1 and self._lang_choice != get_language():
                set_language(self._lang_choice)
                self._retranslate()
            self._update_step()
        else:
            self._collect_step_choice(self._current_step)
            self._finish()

    def _go_back(self):
        if self._current_step > 0:
            self._current_step -= 1
            self._update_step()

    def _collect_step_choice(self, step):
        """收集当前步骤的选择"""
        if step == 0:
            for lang_code, card in self._lang_cards.items():
                if card.is_selected():
                    self._lang_choice = lang_code
                    break
        elif step == 1:
            for key, card in self._prov_cards.items():
                if card.is_selected():
                    self._provider_choice = key
                    break
        elif step == 2:
            for key, card in self._preset_cards.items():
                if card.is_selected():
                    self._preset_choice = key
                    break

    def _finish(self):
        """完成引导：保存所有选择到 config，然后触发应用重启

        重启原因：语言切换、预设参数等需要全新进程才能确保所有 UI 文本、
        OCR 参数、缓存等完全重新加载，避免半刷新状态。
        """
        # 收集最后一步的选择（跳过/完成时）
        self._collect_step_choice(0)
        self._collect_step_choice(1)
        self._collect_step_choice(2)

        # 应用语言（如果还没应用）
        if self._lang_choice != get_language():
            set_language(self._lang_choice)

        # 保存翻译源和预设
        config['translation_source'] = self._provider_choice
        config['preset'] = self._preset_choice

        # 应用预设参数
        preset_params = PRESETS.get(self._preset_choice, {})
        for k, v in preset_params.items():
            config[k] = v

        # 标记完成
        config['first_run_completed'] = True
        save_config(config)

        self.completed.emit()
        # 关闭对话框，触发应用重启
        from PySide6.QtWidgets import QApplication
        QApplication.exit(self.RESTART_EXIT_CODE)
