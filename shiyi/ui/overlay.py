"""翻译覆盖层 - 文字自适应尺寸，位置稳定"""

import math

from PySide6.QtCore import Qt, QRect, QSize
from PySide6.QtGui import QFont, QFontMetrics, QGuiApplication
from PySide6.QtWidgets import QWidget, QLabel

from shiyi.capture import make_click_through, exclude_from_capture
from shiyi.config import config

LABEL_MAX_W = 1200     # 单个翻译弹层最大宽度
LABEL_MIN_W = 24       # 最小宽度（短词紧密覆盖）
QSS_H_OVERHEAD = 6     # QSS padding-left+right (3+3)


def _pad_x():
    return int(config.get('overlay_pad_x', 4))

def _pad_y():
    return int(config.get('overlay_pad_y', 3))

def _label_gap():
    return int(config.get('overlay_min_gap', 0))

def _pos_tolerance():
    return int(config.get('overlay_pos_tolerance', 30))

def _border_radius():
    return int(config.get('overlay_border_radius', 0))

def _opacity():
    """返回背景不透明度 alpha (0-255)，100% 时严格为 255"""
    v = int(config.get('overlay_opacity', 100))
    return max(30, min(255, int(round(255 * v / 100))))


def _make_label_stylesheet(bg_color=None, fg_color=None):
    """根据采样背景色生成 QLabel 样式：完全覆盖原文，自动保留超链接色或选择黑白对比字色"""
    a = _opacity()
    r_rad = _border_radius()
    if bg_color is not None and len(bg_color) == 3:
        r, g, b = int(bg_color[0]), int(bg_color[1]), int(bg_color[2])
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        fg = fg_color or ('#F5F7FA' if lum < 145 else '#161A22')
    else:
        r, g, b = 22, 26, 34
        fg = fg_color or '#F5F7FA'
    return f'''
        QLabel {{
            color: {fg};
            background-color: rgba({r}, {g}, {b}, {a});
            padding: 0px 3px;
            border-radius: {r_rad}px;
            border: none;
        }}
    '''
# 最大横向偏移（防止标签被挤到屏幕另一侧）
MAX_X_OFFSET = 200


class TranslationOverlay(QWidget):
    def __init__(self):
        super().__init__()
        self.labels = []
        self._old_labels = []
        self._visible = False
        self._stale_labels = {}  # id(label) → label, 待确认是否复用
        self._batch_rects = []   # 当前批次全部 OCR 框（屏幕逻辑坐标）
        self._batch_line_heights = []  # 每框对应的单行行高（避免多行段落拉大字号）
        self._lh_map = {}        # box 整数键 -> 单行行高
        self._body_h = None      # 当前批次中位行高（字号分层基准）
        self._body_px = None     # 当前批次统一正文字号（pixelSize）
        self._probe = None       # 复用隐藏子 QLabel，确保测量与渲染一致

        flags = Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.hide()

    def set_geometry(self, x, y, w, h):
        self.setGeometry(x, y, w, h)

    def set_fullscreen(self):
        screen = QGuiApplication.primaryScreen().geometry()
        self.setGeometry(screen)

    def begin_batch(self, count, boxes=None, line_heights=None):
        """新批次开始：记录全批框用于邻居避让与统一字号分层，并将旧标签标记为待复用候选"""
        self._old_labels = self.labels[:]
        self._stale_labels = {id(lbl): lbl for lbl in self._old_labels}
        self.labels = []
        self._batch_rects = []
        self._batch_line_heights = []
        self._lh_map = {}
        self._body_h = None
        self._body_px = None
        if boxes:
            weighted_heights = []
            for idx, b in enumerate(boxes):
                if not b:
                    continue
                xs = [p[0] for p in b]
                ys = [p[1] for p in b]
                rect = (min(xs), min(ys), max(xs), max(ys))
                self._batch_rects.append(rect)
                box_h = max(1.0, rect[3] - rect[1])
                lh = (line_heights[idx] if (line_heights and idx < len(line_heights) and line_heights[idx])
                      else box_h)
                self._batch_line_heights.append(lh)
                key = (round(rect[0]), round(rect[1]), round(rect[2]), round(rect[3]))
                self._lh_map[key] = lh
                if lh >= 8:
                    # 合并后的多行段落按大致行数计权，避免「1标题+1段落」误把标题当正文字号基准
                    n_lines = max(1, min(12, int(round(box_h / max(1.0, lh)))))
                    weighted_heights.extend([lh] * n_lines)
            heights = sorted(weighted_heights)
            if heights:
                self._body_h = heights[len(heights) // 2]
                font_scale = int(config.get('font_scale', 86)) / 100.0
                self._body_px = max(12, min(15, int(round(self._body_h * 0.80 * font_scale / 0.86))))

    def _tier_font_px(self, line_h):
        """按整批中位单行行高分档量化字号，杜绝每行因 OCR 框高抖动而大小不一"""
        if not config.get('match_original_font', True):
            return 13
        if self._body_h and self._body_px:
            ratio = line_h / max(1.0, self._body_h)
            if ratio >= 1.45:
                return min(22, self._body_px + 5)
            if ratio >= 1.25:
                return min(19, self._body_px + 3)
            if ratio >= 1.16:
                return min(17, self._body_px + 2)
            if ratio <= 0.76:
                return max(11, self._body_px - 2)
            return self._body_px
        return max(11, min(19, int(round(min(max(line_h, 12), 26) * 0.80))))

    def _neighbor_limits(self, bx1, by1, bx2, by2, ox, oy, screen_w, screen_h):
        """计算上下右邻居边界（覆盖层局部坐标），紧邻/微重叠框按中点切分严禁重叠"""
        pad_y = max(2, _pad_y())
        avail_top = 0
        avail_right = screen_w - 2
        avail_bottom = screen_h - 2
        by_mid = 0.5 * (by1 + by2)
        for (rx1, ry1, rx2, ry2) in self._batch_rects:
            lx1, ly1, lx2, ly2 = rx1 - ox, ry1 - oy, rx2 - ox, ry2 - oy
            if (abs(lx1 - bx1) <= 2 and abs(ly1 - by1) <= 2
                    and abs(lx2 - bx2) <= 2 and abs(ly2 - by2) <= 2):
                continue
            # 同行右侧邻居（预留邻居左 pad_x + 1px，避免紧邻导航项相交）
            if ly1 < by2 - 2 and ly2 > by1 + 2 and lx1 >= bx2 - 4:
                avail_right = min(avail_right, int(math.floor(lx1)) - max(4, _pad_x()) - 1)
            # 严格水平有交集的上下邻居（避免双栏论文 27px 栏间距误判到对栏）
            if lx1 < bx2 - 2 and lx2 > bx1 + 2:
                ry_mid = 0.5 * (ly1 + ly2)
                if ry_mid > by_mid + 2:
                    gap = ly1 - by2
                    if gap >= 2 * pad_y + 1:
                        limit_b = int(math.floor(ly1)) - pad_y - 1
                    else:
                        limit_b = int(math.floor(0.5 * (by2 + ly1))) - 1
                    avail_bottom = min(avail_bottom, limit_b)
                elif ry_mid < by_mid - 2:
                    gap = by1 - ly2
                    if gap >= 2 * pad_y + 1:
                        limit_t = int(math.ceil(ly2)) + pad_y
                    else:
                        limit_t = int(math.floor(0.5 * (ly2 + by1)))
                    avail_top = max(avail_top, limit_t)
        return max(0, avail_top), max(bx1 + LABEL_MIN_W, avail_right), max(avail_top + 10, avail_bottom)

    def finish_batch(self):
        """所有新结果到达后，清理未被复用的旧标签"""
        for lbl in self._stale_labels.values():
            try:
                lbl.setParent(None)
                lbl.deleteLater()
            except Exception:
                pass
        self._stale_labels = {}
        self._old_labels = []

    def _find_matching_label(self, translated, x, y):
        """在旧标签中查找匹配：文本相同 + 位置接近"""
        tol = _pos_tolerance()
        for lid, lbl in self._stale_labels.items():
            if lbl.text() == translated:
                geo = lbl.geometry()
                lbl_cx = geo.x() + geo.width() // 2
                lbl_cy = geo.y() + geo.height() // 2
                if abs(lbl_cx - x) < tol and abs(lbl_cy - y) < tol:
                    return lid, lbl
        return None, None

    def _overlaps_existing(self, rect):
        """检查 rect 是否与已放置的标签重叠"""
        gap = _label_gap()
        for lbl in self.labels:
            existing = lbl.geometry()
            expanded = existing.adjusted(-gap, -gap, gap, gap)
            if rect.intersects(expanded):
                return True
        return False

    def _find_non_overlapping_pos(self, x, y, w, h):
        """仅在极近范围内微调，避免把标签推到其他行造成错位"""
        screen_h = self.height()
        for offset in range(2, min(14, max(0, screen_h - y - h)) + 1, 2):
            test_rect = QRect(x, y + offset, w, h)
            if not self._overlaps_existing(test_rect):
                return x, y + offset
        return x, y

    def _make_font(self, px):
        f = QFont('Microsoft YaHei')
        f.setPixelSize(px)
        f.setStyleStrategy(QFont.PreferAntialias)
        return f

    def _measure_label_size(self, text_str, font, style, width, word_wrap, align=Qt.AlignLeft | Qt.AlignVCenter):
        if self._probe is None:
            self._probe = QLabel(self)
            self._probe.hide()
        probe = self._probe
        probe.setText(text_str)
        probe.setFont(font)
        probe.setStyleSheet(style)
        probe.setAlignment(align)
        probe.setWordWrap(word_wrap)
        probe.ensurePolished()
        if word_wrap:
            probe.setMinimumWidth(width)
            probe.setMaximumWidth(width)
            h = probe.heightForWidth(width)
            w = width
        else:
            probe.setMinimumWidth(0)
            probe.setMaximumWidth(LABEL_MAX_W)
            sh = probe.sizeHint()
            w, h = sh.width(), sh.height()
        return w, h

    def _compute_label_geometry(self, translated, min_x, min_y, max_x, max_y, ox, oy, style=None, line_h=None):
        """使用统一分档字号 + 邻居避让边界；多行段落原框内折行，紧邻单行自动缩字不截断不重叠"""
        pad_x = max(4, _pad_x())
        pad_y = max(2, _pad_y())
        screen_w = max(1, self.width())
        screen_h = max(1, self.height())
        if style is None:
            style = _make_label_stylesheet(None)

        bx1 = math.floor(min_x) - ox
        by1 = math.floor(min_y) - oy
        bx2 = math.ceil(max_x) - ox
        by2 = math.ceil(max_y) - oy

        avail_top, avail_right, avail_bottom = self._neighbor_limits(
            bx1, by1, bx2, by2, ox, oy, screen_w, screen_h
        )
        cover_x = max(0, bx1 - pad_x)
        cover_y = max(avail_top, max(0, by1 - pad_y))
        cover_x2 = min(screen_w, min(avail_right, bx2 + pad_x) if bx2 + pad_x > avail_right else bx2 + pad_x)
        cover_y2 = min(avail_bottom, min(screen_h, by2 + pad_y))
        cover_w = max(LABEL_MIN_W, cover_x2 - cover_x)
        cover_h = max(10, cover_y2 - cover_y)
        if cover_x + cover_w > screen_w:
            cover_x = max(0, screen_w - cover_w)

        eff_lh = float(line_h) if line_h else float(max(1, by2 - by1))
        is_multiline = (by2 - by1) >= max(eff_lh * 1.45, eff_lh + 10.0)
        tier_px = self._tier_font_px(eff_lh)
        max_single_w = max(cover_w, min(avail_right - cover_x, cover_w + 160, LABEL_MAX_W))
        max_down_h = max(cover_h, avail_bottom - cover_y)
        text_str = str(translated)

        if is_multiline:
            align = Qt.AlignLeft | Qt.AlignTop
            # 合并后的多行段落：保持原段落列宽内换行，字号从分档字号向下微调直到完整装入
            para_w = max(cover_w, min(avail_right - cover_x, cover_w + 12, LABEL_MAX_W))
            chosen = None
            for px in range(tier_px, 9, -1):
                f = self._make_font(px)
                _, wh = self._measure_label_size(text_str, f, style, para_w, True, align=align)
                if wh + 2 <= max_down_h:
                    chosen = (px, para_w, max(cover_h, wh + 2))
                    break
            if chosen is not None:
                font_px, final_w, final_h = chosen
            else:
                font_px = 9
                f9 = self._make_font(9)
                _, wh = self._measure_label_size(text_str, f9, style, para_w, True, align=align)
                final_w = para_w
                final_h = min(max_down_h, max(cover_h, wh + 2))
            word_wrap = True
        else:
            align = Qt.AlignLeft | Qt.AlignVCenter
            # 1) 优先用统一分档字号单行显示（必须同时满足宽高不裁切、不压邻居）
            f_tier = self._make_font(tier_px)
            sw_t, sh_t = self._measure_label_size(text_str, f_tier, style, cover_w, False)
            if sw_t <= max_single_w and sh_t <= max_down_h:
                font_px = tier_px
                final_w = min(max(cover_w, sw_t), LABEL_MAX_W)
                final_h = min(max_down_h, max(cover_h, sh_t))
                word_wrap = False
            else:
                # 2) 单行微缩字号（下探到 9px，适配极紧行距侧边栏/双栏）
                chosen = None
                for px in range(tier_px - 1, 8, -1):
                    f = self._make_font(px)
                    sw, sh = self._measure_label_size(text_str, f, style, cover_w, False)
                    if sw <= max_single_w and sh <= max_down_h:
                        chosen = (px, min(max(cover_w, sw), LABEL_MAX_W), min(max_down_h, max(cover_h, sh)))
                        break
                if chosen is not None:
                    font_px, final_w, final_h = chosen
                    word_wrap = False
                else:
                    # 3) 检查换行是否能放进下方可用高度
                    wrap_px = max(10, tier_px - 1)
                    f_wrap = self._make_font(wrap_px)
                    wrap_w = max(cover_w, min(avail_right - cover_x, cover_w + 48))
                    wrap_w = min(wrap_w, LABEL_MAX_W)
                    _, wrap_h = self._measure_label_size(text_str, f_wrap, style, wrap_w, True)
                    if wrap_h + 2 <= max_down_h:
                        font_px = wrap_px
                        final_w = wrap_w
                        final_h = max(cover_h, wrap_h + 2)
                        word_wrap = True
                    else:
                        # 4) 下方空间极紧：强制 9px 单行限高限宽，避免撞邻居
                        font_px = 9
                        f9 = self._make_font(9)
                        sw9, sh9 = self._measure_label_size(text_str, f9, style, cover_w, False)
                        final_w = min(max(cover_w, min(sw9, max_single_w)), LABEL_MAX_W)
                        final_h = min(max_down_h, max(cover_h, min(sh9, max_down_h)))
                        word_wrap = False

        final_x = max(0, min(cover_x, screen_w - final_w))
        final_y = max(0, min(cover_y, screen_h - final_h))
        return final_x, final_y, final_w, final_h, font_px, word_wrap, align

    def add_result(self, box, translated, bg_color=None, line_h=None, fg_color=None):
        if not translated:
            return

        ox = self.geometry().x()
        oy = self.geometry().y()

        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)

        if line_h is None:
            key = (round(min_x), round(min_y), round(max_x), round(max_y))
            line_h = self._lh_map.get(key)

        style = _make_label_stylesheet(bg_color, fg_color=fg_color)
        # 计算精确覆盖几何信息（不偏移出原框）
        final_x, final_y, final_w, final_h, font_px, word_wrap, align = self._compute_label_geometry(
            translated, min_x, min_y, max_x, max_y, ox, oy, style=style, line_h=line_h
        )

        # 尝试复用旧标签（文本相同 + 位置接近）
        matched_id, matched_lbl = self._find_matching_label(
            translated, final_x + final_w // 2, final_y + final_h // 2
        )
        if matched_lbl is not None:
            del self._stale_labels[matched_id]
            matched_lbl.setFont(self._make_font(font_px))
            matched_lbl.setStyleSheet(style)
            matched_lbl.setAlignment(align)
            matched_lbl.setWordWrap(word_wrap)
            matched_lbl.setFixedSize(final_w, final_h)
            matched_lbl.setGeometry(QRect(final_x, final_y, final_w, final_h))
            self.labels.append(matched_lbl)
            return

        # 新建标签
        label = QLabel(str(translated), self)
        label.setFont(self._make_font(font_px))
        label.setStyleSheet(style)
        label.setAlignment(align)
        label.setWordWrap(word_wrap)
        label.setFixedSize(final_w, final_h)
        label.setGeometry(QRect(final_x, final_y, final_w, final_h))
        self.labels.append(label)
        label.show()

        if not self._visible:
            self.show()
            make_click_through(self)
            exclude_from_capture(self)
            self._visible = True

    def hide_overlay(self):
        self.hide()
        self._visible = False
        for lbl in self.labels:
            try:
                lbl.setParent(None)
                lbl.deleteLater()
            except Exception:
                pass
        self.labels = []
        for lbl in self._old_labels:
            try:
                lbl.setParent(None)
                lbl.deleteLater()
            except Exception:
                pass
        self._old_labels = []
        self._stale_labels = {}
