# -*- coding: utf-8 -*-
"""ui/fonts.py 与 ui/glass.py 的离线单测（stdlib unittest，不联网、不依赖真实壁纸）。

覆盖：
* 字体 fallback：无 Tk root 时回退微软雅黑；有 Tk root 时 detect 返回 MiSans 或雅黑；
* FixedText：构造 / 更新 / 移动 / 改色 / 销毁（需要 Tk，无 GUI 环境自动 skip）；
* glass 纯函数：_rounded_mask、_highlight_mask、_border_mask、
  _build_wallpaper_screen（stretch/fit/fill/tile/center 尺寸）、render_solid_card；
* WallpaperBackdrop：无壁纸路径时返回 None / 稳定兜底，render_card 不崩溃。

运行：
    D:\\chaoxing\\.venv\\Scripts\\python.exe -m unittest tests.test_fonts_glass -v
"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from ui import fonts as font_mod  # noqa: E402
from ui import glass as glass_mod  # noqa: E402


# ---------------------------------------------------------------- Tk 辅助


def _try_create_root():
    """尝试创建隐藏 Tk root；无 GUI 环境返回 None（调用方 skip）。"""
    try:
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        return root
    except Exception:
        return None


class _TkTestCase(unittest.TestCase):
    """每个测试类自己创建/销毁 Tk root。"""

    root = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.root = _try_create_root()
        if cls.root is None:
            raise unittest.SkipTest("当前环境无法创建 Tk 窗口（无 GUI / Tk 不可用），跳过")

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.root is not None:
            try:
                cls.root.destroy()
            except Exception:
                pass
            cls.root = None


# ---------------------------------------------------------------- 字体 fallback（无 Tk）


class TestFontsFallback(unittest.TestCase):
    """无 Tk root 时 detect() 必须回退微软雅黑且不报错。"""

    def setUp(self) -> None:
        # 保存字体模块状态，避免污染其它用例
        self._saved = {
            "_regular": font_mod._regular,
            "_medium": font_mod._medium,
            "_demibold": font_mod._demibold,
            "_semibold": font_mod._semibold,
            "_has_misans": font_mod._has_misans,
            "FONT_FAMILIES": copy.deepcopy(font_mod.FONT_FAMILIES),
            "_FONT_CACHE": dict(font_mod._FONT_CACHE),
        }
        import tkinter

        self._tk = tkinter
        self._saved_default_root = tkinter.__dict__.get("_default_root")

    def tearDown(self) -> None:
        for name, value in self._saved.items():
            setattr(font_mod, name, value)
        font_mod._FONT_CACHE.clear()
        font_mod._FONT_CACHE.update(self._saved.get("_FONT_CACHE", {}))
        self._tk._default_root = self._saved_default_root

    def test_detect_without_root_uses_yahei(self):
        # 模拟"没有默认 Tk root"的状态
        self._tk._default_root = None
        result = font_mod.detect()
        self.assertFalse(result["has_misans"])
        self.assertEqual(result["regular"], font_mod._FALLBACK)
        self.assertEqual(result["medium"], font_mod._FALLBACK)
        self.assertEqual(result["demibold"], font_mod._FALLBACK)
        self.assertEqual(result["semibold"], font_mod._FALLBACK)
        self.assertEqual(font_mod._FALLBACK, "Microsoft YaHei UI")

    def test_font_tuple_fallback(self):
        self._tk._default_root = None
        font_mod.detect()
        font_mod._FONT_CACHE.clear()
        spec = font_mod.font(13, "semibold")
        self.assertIsInstance(spec, tuple)
        self.assertEqual(spec[0], "Microsoft YaHei UI")
        self.assertIn(13, spec)
        self.assertNotIn("MiSans", "".join(str(part) for part in spec))
        # regular 与 demibold 都要能构造
        self.assertEqual(font_mod.font(20, "regular")[0], "Microsoft YaHei UI")
        self.assertEqual(font_mod.font(20, "demibold")[0], "Microsoft YaHei UI")

    def test_missing_hint_mentions_misans(self):
        self._tk._default_root = None
        font_mod._has_misans = None
        hint = font_mod.missing_hint()
        self.assertIn("MiSans", hint)
        self.assertIn("微软雅黑", hint)

    def test_mono_font(self):
        spec = font_mod.mono_font(24)
        self.assertEqual(spec[0], "Consolas")
        self.assertEqual(spec[1], 24)
        self.assertEqual(spec[2], "bold")


class TestFontsWithRoot(_TkTestCase):
    """有 Tk root 时 detect 返回 MiSans 或雅黑（fixture 不依赖真实字体）。"""

    def setUp(self) -> None:
        self._saved_has = font_mod._has_misans
        self._saved_families = copy.deepcopy(font_mod.FONT_FAMILIES)

    def tearDown(self) -> None:
        font_mod._has_misans = self._saved_has
        font_mod.FONT_FAMILIES = self._saved_families
        font_mod._FONT_CACHE.clear()

    def test_detect_returns_usable_families(self):
        result = font_mod.detect(self.root)
        self.assertIsInstance(result, dict)
        for key in ("regular", "medium", "demibold", "semibold"):
            self.assertIn(key, result)
            self.assertIsInstance(result[key], str)
            self.assertTrue(result[key].strip(), f"{key} 字体家族为空")
        self.assertIsInstance(result["has_misans"], bool)
        # 要么全部 MiSans 系，要么全部回退雅黑，不能混用
        used_misans = any("misans" in result[key].lower()
                          for key in ("regular", "medium", "demibold", "semibold"))
        used_yahei = any("yahei" in result[key].lower()
                         for key in ("regular", "medium", "demibold", "semibold"))
        self.assertFalse(used_misans and used_yahei,
                         f"字体家族混用：{result}")
        self.assertTrue(used_misans or result["regular"] == font_mod._FALLBACK)

    def test_font_tuple_family_matches_detect(self):
        result = font_mod.detect(self.root)
        font_mod._FONT_CACHE.clear()
        spec = font_mod.font(16, "semibold")
        expected = result["semibold"] if result["has_misans"] else font_mod._FALLBACK
        self.assertEqual(spec[0], expected)
        self.assertEqual(spec[1], 16)

    def test_missing_hint_consistent(self):
        font_mod.detect(self.root)
        hint = font_mod.missing_hint()
        if font_mod.has_misans():
            self.assertEqual(hint, "")
        else:
            self.assertTrue(hint)


# ---------------------------------------------------------------- FixedText（需要 Tk）


class TestFixedText(_TkTestCase):
    """Canvas 固定字距文本：构造/更新/移动/改色/销毁。"""

    def setUp(self) -> None:
        import tkinter as tk

        self.canvas = tk.Canvas(self.root, width=400, height=120,
                                bg="#000000", highlightthickness=0)
        self.canvas.pack()
        self.root.update_idletasks()
        font_mod.detect(self.root)
        self.font_spec = font_mod.font(20, "demibold")

    def tearDown(self) -> None:
        try:
            self.canvas.destroy()
        except Exception:
            pass

    def _texts(self, fixed) -> list[str]:
        return [self.canvas.itemcget(item, "text") for item in fixed._items]

    def test_create_items_per_char(self):
        text = "1天 08:59:40"
        widget = font_mod.FixedText(self.canvas, 12, 30, text,
                                    font_tuple=self.font_spec, fill="#FFFFFF")
        self.assertEqual(len(widget._items), len(text))
        self.assertEqual(self._texts(widget), list(text))
        self.assertEqual(len(self.canvas.find_all()), len(text))
        self.assertGreater(widget.width, 0)

    def test_digits_have_equal_width(self):
        one = font_mod.FixedText(self.canvas, 10, 10, "11:11:11", self.font_spec)
        two = font_mod.FixedText(self.canvas, 10, 60, "88:88:88", self.font_spec)
        self.assertEqual(one.width, two.width, "数字应等宽，倒计时才不会抖动")
        self.assertGreater(one.width, 0)

    def test_set_updates_items(self):
        widget = font_mod.FixedText(self.canvas, 10, 10, "00:00:01", self.font_spec)
        widget.set("1天 02:03:04")
        self.assertEqual(len(widget._items), len("1天 02:03:04"))
        self.assertEqual(self._texts(widget), list("1天 02:03:04"))
        # 变短时多余 canvas item 被删除
        widget.set("10")
        self.assertEqual(len(widget._items), 2)
        self.assertEqual(len(self.canvas.find_all()), 2)
        self.assertEqual(self._texts(widget), ["1", "0"])

    def test_move_and_fill(self):
        widget = font_mod.FixedText(self.canvas, 10, 10, "123", self.font_spec,
                                    fill="#112233")
        widget.move(60, 70)
        coords = self.canvas.coords(widget._items[0])
        self.assertEqual(coords, [60, 70])
        widget.set_fill("#ABCDEF")
        for item in widget._items:
            self.assertEqual(self.canvas.itemcget(item, "fill"), "#ABCDEF")
        self.assertEqual(widget.fill, "#ABCDEF")

    def test_destroy_removes_items(self):
        widget = font_mod.FixedText(self.canvas, 10, 10, "12:34", self.font_spec)
        self.assertGreater(len(self.canvas.find_all()), 0)
        widget.destroy()
        self.assertEqual(widget._items, [])
        self.assertEqual(len(self.canvas.find_all()), 0)
        # 重复销毁不报错
        widget.destroy()

    def test_helper_returns_instance(self):
        widget = font_mod.fixed_text(self.canvas, 5, 6, "07:08", self.font_spec,
                                     fill="#FFD166")
        self.assertIsInstance(widget, font_mod.FixedText)
        self.assertEqual(widget.x, 5)
        self.assertEqual(widget.y, 6)
        self.assertEqual(widget.fill, "#FFD166")


# ---------------------------------------------------------------- glass 纯函数


class TestGlassConstants(unittest.TestCase):
    def test_magic_bg(self):
        self.assertEqual(glass_mod.MAGIC_BG, "#010203")
        self.assertEqual(glass_mod._MAGIC_RGB, (1, 2, 3))

    def test_default_parameters(self):
        self.assertGreater(glass_mod.DEFAULT_RADIUS, 0)
        self.assertGreater(glass_mod.DEFAULT_BLUR, 0)
        self.assertTrue(0.0 <= glass_mod.DEFAULT_TINT_STRENGTH <= 1.0)


class TestRoundedMask(unittest.TestCase):
    def test_shape_and_corners(self):
        mask = glass_mod._rounded_mask(100, 60, 12)
        self.assertEqual(mask.mode, "L")
        self.assertEqual(mask.size, (100, 60))
        self.assertGreater(mask.getpixel((50, 30)), 240)   # 中心不透明
        self.assertLess(mask.getpixel((0, 0)), 30)         # 圆角处透明
        self.assertLess(mask.getpixel((99, 0)), 30)
        self.assertLess(mask.getpixel((0, 59)), 30)
        self.assertLess(mask.getpixel((99, 59)), 30)

    def test_radius_zero_is_square(self):
        mask = glass_mod._rounded_mask(40, 30, 0)
        for point in ((0, 0), (39, 0), (0, 29), (39, 29)):
            self.assertGreater(mask.getpixel(point), 240)

    def test_radius_clamped_no_crash(self):
        mask = glass_mod._rounded_mask(20, 10, 999)
        self.assertEqual(mask.size, (20, 10))
        self.assertLess(mask.getpixel((0, 0)), 30)

    def test_highlight_and_border_masks(self):
        hl = glass_mod._highlight_mask(80, 50, 0.2)
        self.assertEqual(hl.size, (80, 50))
        self.assertGreaterEqual(hl.getpixel((0, 0)), hl.getpixel((79, 49)))
        none_hl = glass_mod._highlight_mask(80, 50, 0)
        self.assertEqual(none_hl.getpixel((0, 0)), 0)
        bd = glass_mod._border_mask(60, 40, 10, 0.3)
        self.assertEqual(bd.size, (60, 40))
        self.assertGreater(bd.getpixel((30, 0)), bd.getpixel((30, 20)))
        empty_bd = glass_mod._border_mask(60, 40, 10, 0)
        self.assertEqual(empty_bd.getpixel((30, 0)), 0)


class TestWallpaperLayout(unittest.TestCase):
    """_build_wallpaper_screen 各适配方式输出尺寸与填充。"""

    def setUp(self) -> None:
        self.src = Image.new("RGB", (200, 100), (200, 50, 50))
        self.screen = (400, 300)
        self.bg = (7, 8, 9)

    def _build(self, style: int, tile: int = 0) -> Image.Image:
        return glass_mod._build_wallpaper_screen(
            self.src, style, tile, self.screen, self.bg)

    def test_stretch(self):
        out = self._build(glass_mod._STYLE_STRETCH)
        self.assertEqual(out.size, self.screen)
        self.assertEqual(out.mode, "RGB")
        self.assertEqual(out.getpixel((0, 0)), (200, 50, 50))

    def test_fit(self):
        out = self._build(glass_mod._STYLE_FIT)
        self.assertEqual(out.size, self.screen)
        # 200x100 fit 到 400x300 → 400x200 居中，上下留底色
        self.assertEqual(out.getpixel((0, 0)), self.bg)
        self.assertEqual(out.getpixel((0, 299)), self.bg)
        self.assertEqual(out.getpixel((200, 150)), (200, 50, 50))

    def test_fill(self):
        out = self._build(glass_mod._STYLE_FILL)
        self.assertEqual(out.size, self.screen)
        # fill：等比放大到覆盖并居中裁剪，四角都是壁纸内容
        self.assertEqual(out.getpixel((0, 0)), (200, 50, 50))
        self.assertEqual(out.getpixel((399, 299)), (200, 50, 50))

    def test_tile(self):
        out = self._build(glass_mod._STYLE_STRETCH, tile=1)
        self.assertEqual(out.size, self.screen)
        self.assertEqual(out.getpixel((0, 0)), (200, 50, 50))
        self.assertEqual(out.getpixel((210, 110)), (200, 50, 50))
        # 平铺空白处（图片恰好整除，这里不会出现底色；换小图验证）
        small = Image.new("RGB", (150, 70), (10, 200, 10))
        out2 = glass_mod._build_wallpaper_screen(
            small, glass_mod._STYLE_STRETCH, 1, self.screen, self.bg)
        self.assertEqual(out2.getpixel((160, 80)), (10, 200, 10))

    def test_center(self):
        out = self._build(0)
        self.assertEqual(out.size, self.screen)
        self.assertEqual(out.getpixel((0, 0)), self.bg)
        self.assertEqual(out.getpixel((100, 100)), (200, 50, 50))

    def test_degenerate_image(self):
        out = glass_mod._build_wallpaper_screen(
            Image.new("RGB", (1, 1)), glass_mod._STYLE_FILL, 0,
            self.screen, self.bg)
        self.assertEqual(out.size, self.screen)


class TestSolidCard(unittest.TestCase):
    """壁纸不可用时的纯色卡片：尺寸正确、圆角外是 MAGIC 色。"""

    def test_solid_card_rounded(self):
        backdrop = glass_mod.WallpaperBackdrop()
        img = backdrop.render_solid_card(120, 80, 16)
        self.assertEqual(img.mode, "RGB")
        self.assertEqual(img.size, (120, 80))
        self.assertEqual(img.getpixel((0, 0)), (1, 2, 3))
        self.assertEqual(img.getpixel((119, 79)), (1, 2, 3))
        self.assertNotEqual(img.getpixel((60, 40)), (1, 2, 3))

    def test_solid_card_no_radius(self):
        backdrop = glass_mod.WallpaperBackdrop()
        img = backdrop.render_solid_card(70, 30, 0)
        self.assertEqual(img.size, (70, 30))
        self.assertNotEqual(img.getpixel((0, 0)), (1, 2, 3))
        self.assertNotEqual(img.getpixel((69, 29)), (1, 2, 3))

    def test_tiny_card_no_crash(self):
        backdrop = glass_mod.WallpaperBackdrop()
        img = backdrop.render_solid_card(8, 8, 0)
        self.assertEqual(img.size, (8, 8))


class TestWallpaperBackdropFallback(unittest.TestCase):
    """无壁纸/读壁纸失败时不崩溃，自动退化为纯色卡片。"""

    def test_full_image_none_without_wallpaper(self):
        from unittest import mock

        with mock.patch.object(glass_mod, "_wallpaper_path", return_value=""), \
             mock.patch.object(glass_mod, "_desktop_layer_candidates", return_value=[]):
            backdrop = glass_mod.WallpaperBackdrop()
            self.assertIsNone(backdrop.full_image(force=True))

    def test_dynamic_wallpaper_capture_preferred(self):
        """动态壁纸（Wallpaper Engine 等）时优先用壳层窗口截图，而不是旧壁纸文件。"""
        from unittest import mock

        fake = Image.new("RGB", (64, 36), (40, 80, 120))
        with mock.patch.object(glass_mod, "_wallpaper_path", return_value=""), \
             mock.patch.object(glass_mod, "_desktop_layer_candidates", return_value=[123]), \
             mock.patch.object(glass_mod, "_print_window_image",
                               return_value=fake):
            backdrop = glass_mod.WallpaperBackdrop()
            img = backdrop.full_image(force=True)
            self.assertIsNotNone(img)
            self.assertTrue(backdrop._dynamic)

    def test_render_card_falls_back_to_solid(self):
        from unittest import mock

        with mock.patch.object(glass_mod, "_wallpaper_path", return_value=""), \
             mock.patch.object(glass_mod, "_desktop_layer_candidates", return_value=[]):
            backdrop = glass_mod.WallpaperBackdrop()
            img = backdrop.render_card(0, 0, 100, 60, 12)
            self.assertIsNotNone(img)
            self.assertEqual(img.mode, "RGB")
            self.assertEqual(img.size, (100, 60))
            self.assertEqual(img.getpixel((0, 0)), (1, 2, 3))
            self.assertNotEqual(img.getpixel((50, 30)), (1, 2, 3))

    def test_render_card_with_fake_wallpaper(self):
        from unittest import mock

        fake_screen = Image.new("RGB", (800, 600), (30, 60, 90))
        backdrop = glass_mod.WallpaperBackdrop()
        with mock.patch.object(glass_mod.WallpaperBackdrop, "full_image",
                               lambda self, force=False: fake_screen):
            img = backdrop.render_card(700, 500, 200, 150, 14)
            self.assertEqual(img.size, (200, 150))
            self.assertEqual(img.getpixel((0, 0)), (1, 2, 3))
            self.assertNotEqual(img.getpixel((100, 75)), (1, 2, 3))
            # 窗口超出屏幕范围时不崩溃
            img2 = backdrop.render_card(-40, 590, 120, 80, 10)
            self.assertEqual(img2.size, (120, 80))

    def test_glass_available_handles_errors(self):
        from unittest import mock

        class BrokenBackdrop:
            def full_image(self, force: bool = False):
                raise RuntimeError("boom")

        with mock.patch.object(glass_mod, "get_backdrop", return_value=BrokenBackdrop()):
            self.assertFalse(glass_mod.glass_available())

        class NoWallpaperBackdrop:
            def full_image(self, force: bool = False):
                return None

        with mock.patch.object(glass_mod, "get_backdrop", return_value=NoWallpaperBackdrop()):
            self.assertFalse(glass_mod.glass_available())

        class OkBackdrop:
            def full_image(self, force: bool = False):
                return Image.new("RGB", (10, 10))

        with mock.patch.object(glass_mod, "get_backdrop", return_value=OkBackdrop()):
            self.assertTrue(glass_mod.glass_available())


if __name__ == "__main__":
    unittest.main(verbosity=2)
