"""翻译模块单元测试"""

import unittest

from shiyi.translation import (
    split_sentences, is_target_language, translate_one, translate_local, _lookup_glossary,
)
from shiyi.capture import logical_to_physical_rect


class TestSplitSentences(unittest.TestCase):
    def test_short_text(self):
        self.assertEqual(split_sentences('Hello'), ['Hello'])

    def test_no_split_under_limit(self):
        text = 'Hello world. How are you?'
        self.assertEqual(split_sentences(text), [text])

    def test_long_text_split(self):
        text = 'Hello world. ' * 100
        result = split_sentences(text, max_len=480)
        self.assertTrue(len(result) > 1)
        for part in result:
            self.assertTrue(len(part) <= 480)

    def test_chinese_punctuation(self):
        text = '你好世界。 ' * 100
        result = split_sentences(text, max_len=480)
        self.assertTrue(len(result) > 1)


class TestIsTargetLanguage(unittest.TestCase):
    def test_english(self):
        self.assertTrue(is_target_language('Hello', 'en'))

    def test_chinese(self):
        self.assertTrue(is_target_language('你好', 'zh-CN'))

    def test_japanese(self):
        self.assertTrue(is_target_language('こんにちは', 'ja'))

    def test_korean(self):
        self.assertTrue(is_target_language('안녕하세요', 'ko'))

    def test_non_target(self):
        self.assertFalse(is_target_language('你好', 'en'))

    def test_unknown_lang(self):
        self.assertTrue(is_target_language('text', 'xx'))


class TestLocalOfflineAndDPI(unittest.TestCase):
    def test_glossary_lookup_case_insensitive(self):
        self.assertEqual(_lookup_glossary('bitrate'), '比特率')
        self.assertEqual(_lookup_glossary('Frame Rate:'), '帧率：')

    def test_local_offline_translation(self):
        res = translate_local('Compress video without losing quality', 'en', 'zh-CN')
        self.assertIsNotNone(res)
        self.assertTrue(any('\u4e00' <= ch <= '\u9fff' for ch in res), f'Expected Chinese, got: {res}')

    def test_translate_one_local_provider(self):
        res = translate_one('Start Encode', 'en', 'zh-CN', provider='local')
        self.assertEqual(res, '开始编码')

    def test_dpi_conversion(self):
        self.assertEqual(logical_to_physical_rect(100, 200, 400, 80, dpr=1.25), (125, 250, 500, 100))

    def test_sample_box_bg_color_dark_and_light(self):
        import numpy as np
        from shiyi.worker import sample_box_bg_color
        box = [[20, 20], [80, 20], [80, 40], [20, 40]]
        dark = np.full((60, 100, 3), (24, 28, 36), dtype=np.uint8)
        dark[25:35, 30:70] = (240, 240, 240)
        self.assertEqual(sample_box_bg_color(dark, box), (24, 28, 36))
        light = np.full((60, 100, 3), (245, 247, 250), dtype=np.uint8)
        light[25:35, 30:70] = (20, 20, 20)
        self.assertEqual(sample_box_bg_color(light, box), (245, 247, 250))

    def test_overlay_opaque_coverage_and_auto_contrast(self):
        from PySide6.QtWidgets import QApplication
        from shiyi.ui.overlay import TranslationOverlay, _make_label_stylesheet
        app = QApplication.instance() or QApplication([])
        self.assertIn('rgba(20, 24, 32, 255)', _make_label_stylesheet((20, 24, 32)))
        self.assertIn('#F5F7FA', _make_label_stylesheet((20, 24, 32)))
        self.assertIn('rgba(245, 247, 250, 255)', _make_label_stylesheet((245, 247, 250)))
        self.assertIn('#161A22', _make_label_stylesheet((245, 247, 250)))
        ov = TranslationOverlay()
        ov.set_geometry(0, 0, 400, 200)
        ov.add_result([[50, 50], [110, 50], [110, 68], [50, 68]], '视频编码', bg_color=(30, 34, 42))
        lbl = ov.labels[0]
        g = lbl.geometry()
        self.assertLessEqual(g.left(), 46)
        self.assertLessEqual(g.top(), 48)
        self.assertGreaterEqual(g.right(), 113)
        self.assertGreaterEqual(g.bottom(), 69)
        ov.hide_overlay()
        ov.close()

    def test_parse_batch_response_explicit_numbering(self):
        from shiyi.translation import _parse_batch_response
        raw = "2. 第二条\nextra continuation line\n1. 第一条\n4. 第四条"
        self.assertEqual(_parse_batch_response(raw, 4), ['第一条', '第二条', '', '第四条'])

    def test_overlay_uniform_font_tiers_and_neighbor_avoidance(self):
        from PySide6.QtWidgets import QApplication
        from shiyi.ui.overlay import TranslationOverlay
        app = QApplication.instance() or QApplication([])
        ov = TranslationOverlay()
        ov.set_geometry(0, 0, 600, 300)
        # Jittered body line heights (14px..17px) + heading directly below line 2
        boxes = [
            [[20, 20], [180, 20], [180, 34], [20, 34]],
            [[20, 50], [180, 50], [180, 66], [20, 66]],
            [[20, 82], [180, 82], [180, 99], [20, 99]],
            [[20, 102], [180, 102], [180, 126], [20, 126]],
        ]
        ov.begin_batch(len(boxes), boxes=boxes)
        ov.add_result(boxes[0], '第一行正文内容')
        ov.add_result(boxes[1], '第二行正文内容')
        ov.add_result(boxes[2], '获取有关账户、设置、隐私和广告的详细步骤说明')
        ov.add_result(boxes[3], '暴力内容政策')
        body_sizes = {ov.labels[0].font().pixelSize(), ov.labels[1].font().pixelSize(), ov.labels[2].font().pixelSize()}
        self.assertEqual(len(body_sizes), 1, f'Expected uniform body font size, got {body_sizes}')
        # Line 3 must expand right instead of colliding downward into heading line 4
        self.assertLessEqual(ov.labels[2].geometry().bottom(), ov.labels[3].geometry().top() - 1)
        ov.hide_overlay()
        ov.close()

    def test_merge_article_items_prose_and_guards(self):
        from shiyi.worker import merge_article_items
        # Wrapped prose with hyphenated break merges cleanly and preserves single-line height
        prose = [
            ([[40, 100], [500, 100], [500, 120], [40, 120]], 'Modern real-time screen video compres-'),
            ([[40, 123], [480, 123], [480, 143], [40, 143]], 'sion preserves crisp text edges.'),
            # Second column 27px to the right must NOT merge across gutter
            ([[527, 100], [980, 100], [980, 120], [527, 120]], 'Second column intro sentence here'),
            ([[527, 123], [960, 123], [960, 143], [527, 143]], 'continues in the right column.'),
        ]
        merged = merge_article_items(prose)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0][1], 'Modern real-time screen video compression preserves crisp text edges.')
        self.assertAlmostEqual(merged[0][2], 20.0)
        self.assertEqual(merged[1][1], 'Second column intro sentence here continues in the right column.')
        # Different backgrounds must NOT merge
        bgs = [(255, 255, 255), (220, 235, 255)]
        diff_bg = merge_article_items(prose[:2], bg_colors=bgs)
        self.assertEqual(len(diff_bg), 2)
        # Short sidebar items must NOT merge
        sidebar = [
            ([[20, 20], [110, 20], [110, 38], [20, 38]], 'Contents'),
            ([[20, 40], [120, 40], [120, 58], [20, 58]], 'History'),
        ]
        self.assertEqual(len(merge_article_items(sidebar)), 2)
        # Dense table rows (wide gap relative to height) must NOT merge
        table = [
            ([[20, 20], [320, 20], [320, 33], [20, 33]], 'Modern high efficiency compression'),
            ([[20, 47], [320, 47], [320, 60], [20, 60]], 'Avoid audio drift during editing'),
        ]
        self.assertEqual(len(merge_article_items(table)), 2)

    def test_cli_and_code_assignment_filter(self):
        from shiyi.worker import _is_url_or_meaningless
        self.assertTrue(_is_url_or_meaningless('ffmpeg -i input.mov -c:v libx265 -crf 23 output.mp4'))
        self.assertTrue(_is_url_or_meaningless('spam = 1'))
        self.assertTrue(_is_url_or_meaningless('text = "# hello"'))
        self.assertFalse(_is_url_or_meaningless('Real-time screen-content video compression works well.'))
        # Math / physics formulas must NOT be translated or overwritten
        for formula in (
            'a = h/p', 't = arcsin', '= arcsin', 'hc', 'a√E2+2mec2E',
            'avE2+2mec2E', 'av 2mE', 'sin θ = λ', 'Δpx = h/λ²', 'E ≪ mec²',
        ):
            self.assertTrue(_is_url_or_meaningless(formula), f'Expected formula to be skipped: {formula}')
        # Real UI labels, buttons, and English prose with numbers must NOT be skipped
        for valid in ('OK', 'Go', 'On', 'No', 'Yes/No', 'Main 10 profile', 'Audio Bitrate', 'By Hannah Park · Published October 14, 2026'):
            self.assertFalse(_is_url_or_meaningless(valid), f'Expected valid text to be kept: {valid}')

    def test_overlay_2col_isolation_nav_and_multiline_align(self):
        from PySide6.QtWidgets import QApplication
        from shiyi.ui.overlay import TranslationOverlay
        app = QApplication.instance() or QApplication([])
        ov = TranslationOverlay()
        ov.set_geometry(0, 0, 1160, 880)
        # 2-column gutter = 27px (566 -> 593): left paragraph must not be truncated by right col
        left_p = [[36, 342], [566, 342], [566, 431], [36, 431]]
        right_p = [[593, 381], [1098, 381], [1098, 452], [593, 452]]
        # Tight top nav items (2px gap: 854 -> 856) must not overlap
        nav1 = [[791, 16], [854, 16], [854, 33], [791, 33]]
        nav2 = [[856, 16], [1064, 16], [1064, 33], [856, 33]]
        # Multiline callout where AlignTop differs from AlignVCenter heightForWidth
        callout = [[226, 487], [855, 487], [855, 530], [226, 530]]
        ov.begin_batch(5, boxes=[left_p, right_p, nav1, nav2, callout], line_heights=[21.0, 20.0, 17.0, 17.0, 20.0])
        ov.add_result(left_p, '因为人类观众在观看技术演示时，往往会更加关注易于阅读的文字内容。', bg_color=(255, 255, 255), line_h=21.0)
        ov.add_result(right_p, '在突然滚动或窗口切换时，时间阻尼机制可防止比特率出现峰值。', bg_color=(255, 255, 255), line_h=20.0)
        ov.add_result(nav1, '文章/论文', bg_color=(255, 255, 255), line_h=17.0)
        ov.add_result(nav2, '基准值 预设设置 关于', bg_color=(255, 255, 255), line_h=17.0)
        ov.add_result(callout, '在调用FFmpeg或HandBrake时，务必明确指定色彩参数、转换特性和矩阵系数。如果缺少这些标签，系统会进行默认的转换处理，这可能会导致在Chrome、VLC和QuickTime等播放器中出现问题。', bg_color=(240, 249, 255), line_h=20.0)
        self.assertGreaterEqual(ov.labels[0].geometry().bottom(), 430)
        self.assertFalse(ov.labels[2].geometry().intersects(ov.labels[3].geometry()))
        c_lbl = ov.labels[4]
        self.assertLessEqual(c_lbl.heightForWidth(c_lbl.width()), c_lbl.height() + 1)
        ov.hide_overlay()
        ov.close()

    def test_global_hotkey_parse_and_register(self):
        from shiyi.hotkeys import parse_hotkey, GlobalHotkeyManager, MOD_ALT, MOD_CONTROL, MOD_SHIFT
        self.assertEqual(parse_hotkey('Alt+Q'), (MOD_ALT, ord('Q')))
        self.assertEqual(parse_hotkey('Alt+W'), (MOD_ALT, ord('W')))
        self.assertEqual(parse_hotkey('Ctrl+Shift+A'), (MOD_CONTROL | MOD_SHIFT, ord('A')))
        self.assertEqual(parse_hotkey('F6'), (0, 0x75))
        self.assertIsNone(parse_hotkey(''))
        self.assertIsNone(parse_hotkey('Alt+'))
        mgr = GlobalHotkeyManager()
        # Use an uncommon combination for test registration so it never collides with system hotkeys
        ok, hid = mgr.register('Ctrl+Alt+Shift+F12', lambda: None)
        self.assertTrue(ok)
        self.assertIsNotNone(hid)
        mgr.unregister_all()

    def test_text_extract_dialog_and_floating_bar(self):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QGuiApplication
        from shiyi.ui.text_extract_dialog import (
            TextExtractDialog, FloatingActionBar, _format_paragraphs, _format_bilingual,
        )
        app = QApplication.instance() or QApplication([])
        orig = ['High Efficiency Video Coding', 'Main 10 profile']
        trans = ['高效视频编码', '主 10 配置文件']
        self.assertEqual(_format_paragraphs(orig), 'High Efficiency Video Coding\n\nMain 10 profile')
        self.assertIn('High Efficiency Video Coding\n高效视频编码', _format_bilingual(orig, trans))

        dlg = TextExtractDialog()
        dlg.set_data(orig, trans, view_mode='orig')
        self.assertEqual(dlg.editor.toPlainText(), 'High Efficiency Video Coding\n\nMain 10 profile')
        dlg.set_view_mode('trans')
        self.assertEqual(dlg.editor.toPlainText(), '高效视频编码\n\n主 10 配置文件')
        dlg.set_view_mode('bilingual')
        self.assertIn('Main 10 profile\n主 10 配置文件', dlg.editor.toPlainText())
        dlg.copy_original()
        self.assertEqual(QGuiApplication.clipboard().text(), 'High Efficiency Video Coding\n\nMain 10 profile')
        dlg.copy_translated()
        self.assertEqual(QGuiApplication.clipboard().text(), '高效视频编码\n\n主 10 配置文件')
        dlg.close()

        bar = FloatingActionBar()
        bar.set_texts(orig, trans)
        bar.position_near_rect(100, 100, 400, 200)
        geo0 = bar.geometry()
        bar.set_status('OCR 识别中...')
        self.assertEqual(bar.geometry(), geo0)
        bar.set_status('内容无变化，跳过翻译（超长提示文本）')
        self.assertEqual(bar.geometry(), geo0)
        toggled = []
        bar.realtime_toggled.connect(toggled.append)
        bar.set_realtime(False)
        self.assertIn('关', bar.btn_realtime.text())
        self.assertEqual(bar.geometry(), geo0)
        bar._on_realtime_clicked()
        self.assertEqual(toggled, [True])
        self.assertIn('开', bar.btn_realtime.text())
        self.assertEqual(bar.geometry(), geo0)
        ad_toggled = []
        bar.auto_dismiss_toggled.connect(ad_toggled.append)
        bar.set_auto_dismiss(True)
        self.assertIn('开', bar.btn_auto_dismiss.text())
        bar._on_auto_dismiss_clicked()
        self.assertEqual(ad_toggled, [False])
        self.assertIn('关', bar.btn_auto_dismiss.text())
        self.assertEqual(bar.geometry(), geo0)
        bar._copy_orig()
        self.assertEqual(bar.geometry(), geo0)
        self.assertEqual(QGuiApplication.clipboard().text(), 'High Efficiency Video Coding\n\nMain 10 profile')
        bar._copy_trans()
        self.assertEqual(bar.geometry(), geo0)
        self.assertEqual(QGuiApplication.clipboard().text(), '高效视频编码\n\n主 10 配置文件')
        bar.close()

    def test_fast_ocr_engine_gpu_and_strip(self):
        import numpy as np
        import cv2
        from shiyi.ocr_engine import FastOCREngine
        eng = FastOCREngine(prefer_gpu=True)
        eng.warmup()
        self.assertIn(eng.backend, ('cuda', 'cpu'))
        # Render a crisp narrow single-line strip to verify letterbox & recognition
        img = np.full((34, 340, 3), 255, dtype=np.uint8)
        cv2.putText(img, 'Local Offline OCR', (12, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (20, 20, 20), 2, cv2.LINE_AA)
        res, elapse = eng(img)
        self.assertIsNotNone(res)
        self.assertTrue(any('OCR' in item[1] or 'Offline' in item[1] for item in res), f'Got: {res}')
        self.assertEqual(len(elapse), 3)

    def test_hyperlink_color_detection_and_merge_isolation(self):
        import numpy as np
        from shiyi.worker import sample_box_fg_color, merge_article_items
        from shiyi.ui.overlay import _make_label_stylesheet
        box = [[10, 10], [110, 10], [110, 30], [10, 30]]
        # Dark page with YouTube blue link (#3EA6FF)
        dark_link = np.full((40, 120, 3), (15, 15, 15), dtype=np.uint8)
        dark_link[14:26, 20:100] = (62, 166, 255)
        self.assertEqual(sample_box_fg_color(dark_link, box, (15, 15, 15)), '#58B4FF')
        # Light page with Wikipedia blue link (#3366CC)
        light_link = np.full((40, 120, 3), (255, 255, 255), dtype=np.uint8)
        light_link[14:26, 20:100] = (51, 102, 204)
        self.assertEqual(sample_box_fg_color(light_link, box, (255, 255, 255)), '#1A64D6')
        # White text on blue primary button must stay neutral (None -> white)
        blue_btn = np.full((40, 120, 3), (37, 99, 235), dtype=np.uint8)
        blue_btn[14:26, 20:100] = (255, 255, 255)
        self.assertIsNone(sample_box_fg_color(blue_btn, box, (37, 99, 235)))
        # Link color stylesheet override
        self.assertIn('color: #58B4FF;', _make_label_stylesheet((15, 15, 15), fg_color='#58B4FF'))
        # Hyperlink line must NOT merge with gray description line directly below it
        items = [
            ([[40, 100], [420, 100], [420, 118], [40, 118]], 'View or change your Google Account settings'),
            ([[40, 121], [420, 121], [420, 139], [40, 139]], 'You will be redirected to your Google Account page'),
        ]
        merged = merge_article_items(items, bg_colors=[(15, 15, 15), (15, 15, 15)], fg_colors=['#58B4FF', None])
        self.assertEqual(len(merged), 2)
        # 1 heading + 1 merged 4-line paragraph: heading must get larger font tier than body
        from PySide6.QtWidgets import QApplication
        from shiyi.ui.overlay import TranslationOverlay
        app = QApplication.instance() or QApplication([])
        ov = TranslationOverlay()
        ov.set_geometry(0, 0, 800, 400)
        h_box = [[40, 40], [500, 40], [500, 70], [40, 70]]
        p_box = [[40, 90], [600, 90], [600, 162], [40, 162]]
        ov.begin_batch(2, boxes=[h_box, p_box], line_heights=[30.0, 16.0])
        self.assertAlmostEqual(ov._body_h, 16.0)
        self.assertGreater(ov._tier_font_px(30.0), ov._tier_font_px(16.0))
        ov.close()


if __name__ == '__main__':
    unittest.main()
