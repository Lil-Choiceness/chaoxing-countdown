# -*- coding: utf-8 -*-
"""ui/deskwin.py 的离线单测（stdlib unittest，不联网）。

覆盖：
* clamp_position：四角/负坐标/超大窗口/自定义工作区/边距；正常情况窗口矩形完整落在工作区内；
* work_area() / screen_size()：返回合法尺寸（宽高 > 0、left/top >= 0、工作区不超过屏幕）；
* get_root_hwnd()：None / 异常对象 / 无效句柄时不崩溃，返回 0；
* DesktopLayerLock：无窗口（None / 假控件）时安全失败不抛异常；
  有 Tk 环境时验证真实窗口 enable/disable 往返（无 Tk 自动 skip）。

运行：
    D:\\chaoxing\\.venv\\Scripts\\python.exe -m unittest tests.test_deskwin -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:  # Windows-only 模块；导入失败时整组跳过
    from ui import deskwin  # noqa: E402
    _IMPORT_ERROR = None
except Exception as exc:  # pragma: no cover
    deskwin = None
    _IMPORT_ERROR = exc


class _DeskwinTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if deskwin is None:
            raise unittest.SkipTest(f"ui.deskwin 不可用（非 Windows？）：{_IMPORT_ERROR}")


# ---------------------------------------------------------------- clamp_position


class TestClampPosition(_DeskwinTestCase):
    AREA = (0, 0, 1920, 1040)   # 模拟 1080p 屏去掉任务栏的工作区

    def assert_fully_inside(self, pos, w, h, area, margin=0):
        x, y = pos
        left, top, right, bottom = area
        self.assertIsInstance(x, int)
        self.assertIsInstance(y, int)
        self.assertGreaterEqual(x, left + margin, f"x={x} 超出工作区左边界")
        self.assertGreaterEqual(y, top + margin, f"y={y} 超出工作区上边界")
        self.assertLessEqual(x + w, right - margin, f"窗口右边超出工作区: x+w={x + w}")
        self.assertLessEqual(y + h, bottom - margin, f"窗口下边超出工作区: y+h={y + h}")

    def test_inside_unchanged(self):
        pos = deskwin.clamp_position(100, 80, 380, 560, area=self.AREA)
        self.assertEqual(pos, (100, 80))
        self.assert_fully_inside(pos, 380, 560, self.AREA)

    def test_top_left_corner(self):
        for x, y in ((-1, -1), (-500, -500), (-99999, 0), (0, -1)):
            pos = deskwin.clamp_position(x, y, 380, 560, area=self.AREA)
            self.assertEqual(pos, (0, 0), f"({x},{y}) 应贴左上角")
            self.assert_fully_inside(pos, 380, 560, self.AREA)

    def test_bottom_right_corner(self):
        for x, y in ((5000, 5000), (1920, 1040), (1921, 1041)):
            pos = deskwin.clamp_position(x, y, 380, 560, area=self.AREA)
            self.assertEqual(pos, (1920 - 380, 1040 - 560), f"({x},{y}) 应贴右下角")
            self.assert_fully_inside(pos, 380, 560, self.AREA)

    def test_partially_outside(self):
        pos = deskwin.clamp_position(1700, 900, 380, 560, area=self.AREA)
        self.assertEqual(pos, (1540, 480))
        pos = deskwin.clamp_position(-10, 100, 380, 560, area=self.AREA)
        self.assertEqual(pos, (0, 100))
        self.assert_fully_inside(pos, 380, 560, self.AREA)

    def test_custom_area_with_offset(self):
        area = (100, 50, 1100, 750)
        self.assertEqual(deskwin.clamp_position(0, 0, 380, 560, area=area), (100, 50))
        self.assertEqual(deskwin.clamp_position(9999, 9999, 380, 560, area=area),
                         (1100 - 380, 750 - 560))
        self.assert_fully_inside(deskwin.clamp_position(500, 300, 380, 560, area=area),
                                 380, 560, area)

    def test_oversized_window(self):
        """窗口比工作区还大时贴左上角（无法完整显示，但不崩）。"""
        area = (0, 0, 800, 600)
        pos = deskwin.clamp_position(999, 999, 5000, 5000, area=area)
        self.assertEqual(pos, (0, 0))
        pos = deskwin.clamp_position(-999, -999, 5000, 5000, area=area)
        self.assertEqual(pos, (0, 0))
        # 恰好等于工作区也算"不小于可用区域"，贴左上角
        self.assertEqual(deskwin.clamp_position(50, 60, 800, 600, area=area), (0, 0))

    def test_margin(self):
        area = (0, 0, 1000, 800)
        pos = deskwin.clamp_position(-999, 9999, 380, 560, area=area, margin=16)
        self.assertEqual(pos, (16, 800 - 16 - 560))
        pos = deskwin.clamp_position(9999, -9999, 380, 560, area=area, margin=16)
        self.assertEqual(pos, (1000 - 16 - 380, 16))
        self.assert_fully_inside(pos, 380, 560, area, margin=16)

    def test_bad_types_default_to_area_origin(self):
        area = (0, 0, 1920, 1040)
        for x, y in ((None, None), ("abc", "def"), (object(), object())):
            pos = deskwin.clamp_position(x, y, 380, 560, area=area)
            self.assertEqual(pos, (0, 0), f"非法坐标 {x!r},{y!r} 应落回工作区原点")

    def test_float_and_string_numbers(self):
        self.assertEqual(deskwin.clamp_position(10.9, 20.1, 380, 560, area=self.AREA),
                         (10, 20))
        self.assertEqual(deskwin.clamp_position("30", "40", 380, 560, area=self.AREA),
                         (30, 40))

    def test_tiny_window(self):
        self.assertEqual(deskwin.clamp_position(5000, 5000, 1, 1, area=self.AREA),
                         (1919, 1039))
        self.assertEqual(deskwin.clamp_position(-5, -5, 1, 1, area=self.AREA), (0, 0))

    def test_zero_size_window_normalized(self):
        pos = deskwin.clamp_position(-10, -10, 0, 0, area=self.AREA)
        self.assertEqual(pos, (0, 0))
        self.assertIsInstance(pos[0], int)


# ---------------------------------------------------------------- work_area / screen_size


class TestScreenMetrics(_DeskwinTestCase):
    def test_work_area_valid(self):
        left, top, right, bottom = deskwin.work_area()
        self.assertIsInstance(left, int)
        self.assertIsInstance(top, int)
        self.assertGreater(right, left)
        self.assertGreater(bottom, top)
        self.assertGreaterEqual(left, 0)
        self.assertGreaterEqual(top, 0)
        # 工作区不能比屏幕还大（主屏任务栏只会占用边缘）
        sw, sh = deskwin.screen_size()
        self.assertLessEqual(right - left, sw)
        self.assertLessEqual(bottom - top, sh)

    def test_screen_size_valid(self):
        sw, sh = deskwin.screen_size()
        self.assertIsInstance(sw, int)
        self.assertIsInstance(sh, int)
        self.assertGreater(sw, 200)
        self.assertGreater(sh, 200)

    def test_default_area_clamp_stays_on_screen(self):
        """不传 area 时用真实工作区，越界坐标应被收回。"""
        pos = deskwin.clamp_position(10 ** 6, 10 ** 6, 380, 560)
        left, top, right, bottom = deskwin.work_area()
        x, y = pos
        self.assertGreaterEqual(x, left)
        self.assertGreaterEqual(y, top)
        self.assertLessEqual(x + 380, right)
        self.assertLessEqual(y + 560, bottom)


# ---------------------------------------------------------------- get_root_hwnd


class TestGetRootHwnd(_DeskwinTestCase):
    def test_none_returns_zero(self):
        self.assertEqual(deskwin.get_root_hwnd(None), 0)

    def test_plain_object_returns_zero(self):
        self.assertEqual(deskwin.get_root_hwnd(object()), 0)
        self.assertEqual(deskwin.get_root_hwnd("window"), 0)
        self.assertEqual(deskwin.get_root_hwnd(123), 0)

    def test_winfo_id_raises_returns_zero(self):
        class Boom:
            def winfo_id(self):
                raise RuntimeError("no window")

        self.assertEqual(deskwin.get_root_hwnd(Boom()), 0)

    def test_invalid_hwnd_returns_int(self):
        class FakeWindow:
            def winfo_id(self):
                return 0

        hwnd = deskwin.get_root_hwnd(FakeWindow())
        self.assertIsInstance(hwnd, int)
        self.assertEqual(hwnd, 0)


# ---------------------------------------------------------------- DesktopLayerLock


class TestDesktopLayerLockSafeFailure(_DeskwinTestCase):
    """无窗口时所有操作都必须安全失败（返回 False / 不抛异常）。"""

    def test_none_widget(self):
        lock = deskwin.DesktopLayerLock(None)
        self.assertEqual(lock.hwnd, 0)
        self.assertFalse(lock.enabled)
        self.assertFalse(lock.enable())
        # 以下都不应抛异常
        lock.demote()
        lock.disable()
        lock.ensure_bottom_after()
        self.assertFalse(lock.enabled)

    def test_fake_widget_without_hwnd(self):
        class FakeWidget:
            def __init__(self):
                self.after_calls = []

            def after(self, delay, callback):
                self.after_calls.append((delay, callback))
                callback()          # 模拟 Tk 调度：立即执行
                return "after-id"

        widget = FakeWidget()
        lock = deskwin.DesktopLayerLock(widget)
        self.assertEqual(lock.hwnd, 0)
        self.assertFalse(lock.enable())
        lock.ensure_bottom_after(delay_ms=10)
        self.assertEqual(len(widget.after_calls), 1)
        self.assertEqual(widget.after_calls[0][0], 10)
        self.assertFalse(lock.enabled)

    def test_fake_widget_after_raises(self):
        class BrokenAfter:
            def after(self, delay, callback):
                raise RuntimeError("Tk destroyed")

        lock = deskwin.DesktopLayerLock(BrokenAfter())
        lock.ensure_bottom_after()      # 内部 try/except，不应抛出
        self.assertFalse(lock.enabled)

    def test_enable_false_does_not_touch_window(self):
        lock = deskwin.DesktopLayerLock(None, enable=False)
        self.assertFalse(lock.enabled)
        self.assertFalse(lock.enable())


class TestDesktopLayerLockWithTk(_DeskwinTestCase):
    """有 Tk 环境时验证真实窗口的 enable/disable 往返（无 GUI 自动 skip）。"""

    def setUp(self):
        try:
            import tkinter as tk

            self.root = tk.Tk()
            self.root.withdraw()
            self.root.update_idletasks()
        except Exception as exc:
            self.skipTest(f"当前环境无法创建 Tk 窗口：{exc}")

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:
            pass

    def test_real_window_enable_disable(self):
        hwnd = deskwin.get_root_hwnd(self.root)
        self.assertGreater(hwnd, 0, "Tk 窗口应能取到顶层 HWND")

        lock = deskwin.DesktopLayerLock(self.root, enable=False)
        self.assertEqual(lock.hwnd, hwnd)
        self.assertFalse(lock.enabled)

        self.assertTrue(lock.enable(), "有窗口时 enable() 应成功")
        self.assertTrue(lock.enabled)
        # 底层锁定会加 TOOLWINDOW 扩展样式
        ex_style = int(deskwin._get_window_long(hwnd, deskwin.GWL_EXSTYLE) or 0)
        self.assertTrue(ex_style & deskwin.WS_EX_TOOLWINDOW,
                        f"扩展样式应包含 WS_EX_TOOLWINDOW: 0x{ex_style:x}")
        # 下沉/延迟下沉不应抛异常
        lock.demote()
        lock.ensure_bottom_after(delay_ms=1)
        self.root.update()

        lock.disable()
        self.assertFalse(lock.enabled)
        # 解除锁定不应崩溃，可重复调用
        lock.disable()
        self.assertFalse(lock.enabled)


if __name__ == "__main__":
    unittest.main(verbosity=2)
