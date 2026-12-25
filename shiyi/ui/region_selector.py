"""区域选择器"""

from PySide6.QtCore import Qt, Signal, QRect
from PySide6.QtGui import QColor, QPen, QPainter, QGuiApplication, QFont
from PySide6.QtWidgets import QWidget


class RegionSelector(QWidget):
    region_selected = Signal(int, int, int, int)
    cancelled = Signal()

    def __init__(self, hint_text='拖动框选区域 · Esc 取消'):
        super().__init__()
        flags = Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setCursor(Qt.CrossCursor)

        screen = QGuiApplication.primaryScreen().geometry()
        self.setGeometry(screen)
        self._origin = None
        self._current = None
        self._hint_text = hint_text

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._origin = event.pos()
            self._current = event.pos()
            self.update()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton and self._origin is not None:
            self._current = event.pos()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._origin is not None and self._current is not None:
            x1 = min(self._origin.x(), self._current.x())
            y1 = min(self._origin.y(), self._current.y())
            x2 = max(self._origin.x(), self._current.x())
            y2 = max(self._origin.y(), self._current.y())
            w, h = x2 - x1, y2 - y1
            if w > 10 and h > 10:
                gx = self.geometry().x() + x1
                gy = self.geometry().y() + y1
                self.region_selected.emit(gx, gy, w, h)
            else:
                self.cancelled.emit()
            self.close()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.cancelled.emit()
            self.close()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 100))
        if self._hint_text and self._origin is None:
            painter.setRenderHint(QPainter.Antialiasing, True)
            f = QFont('Microsoft YaHei', 11, QFont.Bold)
            painter.setFont(f)
            fm = painter.fontMetrics()
            tw = fm.horizontalAdvance(self._hint_text) + 32
            th = 36
            bx = (self.width() - tw) // 2
            by = 28
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(22, 28, 38, 220))
            painter.drawRoundedRect(bx, by, tw, th, 10, 10)
            painter.setPen(QColor(245, 248, 252))
            painter.drawText(QRect(bx, by, tw, th), Qt.AlignCenter, self._hint_text)
        if self._origin is not None and self._current is not None:
            x1 = min(self._origin.x(), self._current.x())
            y1 = min(self._origin.y(), self._current.y())
            x2 = max(self._origin.x(), self._current.x())
            y2 = max(self._origin.y(), self._current.y())
            painter.setCompositionMode(QPainter.CompositionMode_Clear)
            painter.fillRect(x1, y1, x2 - x1, y2 - y1, QColor(0, 0, 0, 0))
            painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
            pen = QPen(QColor(74, 144, 226), 2)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(x1, y1, x2 - x1, y2 - y1)
