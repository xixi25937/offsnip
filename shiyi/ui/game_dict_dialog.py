"""游戏术语词典编辑窗口"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QWidget, QLabel, QVBoxLayout, QPushButton, QGroupBox,
                             QFormLayout, QLineEdit, QTextEdit, QHBoxLayout,
                             QMessageBox)

from shiyi.config import game_dict, save_game_dict
from shiyi.i18n import tr


class GameDictDialog(QWidget):
    """游戏术语词典编辑"""

    dict_changed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('游戏术语词典'))
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.Window)
        self.setFixedSize(500, 500)
        self._init_ui()
        self._load_dict()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        hint = QLabel(tr('添加游戏中的固定术语，翻译时会自动替换：'))
        hint.setStyleSheet('color: #888; background: transparent;')
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # 输入区
        input_group = QGroupBox(tr('添加新术语'))
        input_group.setStyleSheet('''
            QGroupBox { border: 1px solid #e0e0e0; border-radius: 6px;
                        margin-top: 10px; padding-top: 14px; }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 6px; }
        ''')
        form = QFormLayout(input_group)
        form.setSpacing(8)

        self.en_input = QLineEdit()
        self.en_input.setPlaceholderText(tr('英文术语，如 Headshot'))
        self._style_line(self.en_input)
        form.addRow(tr('英文：'), self.en_input)

        self.zh_input = QLineEdit()
        self.zh_input.setPlaceholderText(tr('中文译名，如 爆头'))
        self._style_line(self.zh_input)
        form.addRow(tr('中文：'), self.zh_input)

        btn_add = QPushButton(tr('添加'))
        btn_add.setCursor(Qt.PointingHandCursor)
        btn_add.setStyleSheet('''
            QPushButton { color: white; background: #4a90e2; border: none;
                         padding: 6px 16px; border-radius: 4px; }
            QPushButton:hover { background: #357abd; }
        ''')
        btn_add.clicked.connect(self._add_term)
        form.addRow(btn_add)

        layout.addWidget(input_group)

        # 词典列表
        list_label = QLabel(tr('当前词典：'))
        list_label.setStyleSheet('color: #333; background: transparent; font-weight: bold;')
        layout.addWidget(list_label)

        self.list_text = QTextEdit()
        self.list_text.setReadOnly(True)
        self.list_text.setPlaceholderText(tr('（暂无术语）'))
        self.list_text.setStyleSheet('''
            QTextEdit { border: 1px solid #e0e0e0; border-radius: 6px;
                       padding: 8px; background: #fafafa; font-family: Consolas; }
        ''')
        layout.addWidget(self.list_text, 1)

        # 底部按钮
        bottom = QHBoxLayout()
        btn_clear = QPushButton(tr('清空词典'))
        btn_clear.setCursor(Qt.PointingHandCursor)
        btn_clear.setStyleSheet('''
            QPushButton { color: #999; background: #f5f5f5; border: none;
                         padding: 6px 12px; border-radius: 4px; }
            QPushButton:hover { background: #e8e8e8; }
        ''')
        btn_clear.clicked.connect(self._clear_dict)
        btn_close = QPushButton(tr('关闭'))
        btn_close.setCursor(Qt.PointingHandCursor)
        btn_close.setStyleSheet('''
            QPushButton { color: #666; background: #f5f5f5; border: none;
                         padding: 6px 12px; border-radius: 4px; }
            QPushButton:hover { background: #e8e8e8; }
        ''')
        btn_close.clicked.connect(self.close)
        bottom.addWidget(btn_clear)
        bottom.addStretch()
        bottom.addWidget(btn_close)
        layout.addLayout(bottom)

    def _style_line(self, line):
        line.setStyleSheet('''
            QLineEdit { padding: 6px 8px; border: 1px solid #d0d0d0;
                       border-radius: 4px; background: white; }
            QLineEdit:focus { border-color: #4a90e2; }
        ''')

    def _load_dict(self):
        self._refresh_list()

    def _refresh_list(self):
        lines = []
        for en, zh in sorted(game_dict.items()):
            lines.append(f'{en} → {zh}')
        self.list_text.setPlainText('\n'.join(lines))

    def _add_term(self):
        en = self.en_input.text().strip()
        zh = self.zh_input.text().strip()
        if not en or not zh:
            QMessageBox.warning(self, tr('提示'), tr('请填写英文和中文术语'))
            return
        if en in game_dict:
            ret = QMessageBox.question(
                self, tr('确认'), tr('术语 "{en}" 已存在，是否覆盖？', en=en),
                QMessageBox.Yes | QMessageBox.No
            )
            if ret != QMessageBox.Yes:
                return
        game_dict[en] = zh
        save_game_dict(game_dict)
        self._refresh_list()
        self.en_input.clear()
        self.zh_input.clear()
        self.dict_changed.emit(game_dict)

    def _clear_dict(self):
        if not game_dict:
            return
        ret = QMessageBox.question(
            self, tr('确认'), tr('确定清空所有术语？'),
            QMessageBox.Yes | QMessageBox.No
        )
        if ret == QMessageBox.Yes:
            game_dict.clear()
            save_game_dict(game_dict)
            self._refresh_list()
            self.dict_changed.emit(game_dict)
