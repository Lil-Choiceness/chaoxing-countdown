# -*- coding: utf-8 -*-
"""验证「桌面层」窗口层级：启动 app.py --demo，再开一个普通窗口压在它上面，
检查主窗是否位于普通窗口之下（z-order）、非置顶、并完整显示在屏幕工作区内。

原理：
* EnumWindows 按 z-order 从上到下返回可见顶层窗口；
* GetWindowLongPtrW(GWL_EXSTYLE) 读扩展样式判断 WS_EX_TOPMOST / WS_EX_TOOLWINDOW；
* 主窗矩形用 GetWindowRect，与 SystemParametersInfo(SPI_GETWORKAREA) 的工作区比较；
* 用「启动前的窗口快照」区分本次启动的主窗，避免误匹配标题里含「作业倒计时」的其它窗口。

用法：
    D:\\chaoxing\\.venv\\Scripts\\python.exe scripts\\verify_desktop_layer.py
    python scripts\\verify_desktop_layer.py --timeout 30
"""
from __future__ import annotations

import argparse
import ctypes
import re
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
APP_TITLE = "作业倒计时"
# 应用主窗标题形如「作业倒计时 1.0.0」；排除聊天工具等标题里带「作业倒计时」的普通窗口
APP_TITLE_RE = re.compile(r"^作业倒计时(?:\s+\d+(?:\.\d+)*)?$")
TEST_TITLE = "作业倒计时-层级验证(普通窗口)"

user32 = ctypes.WinDLL("user32", use_last_error=True)
EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
SPI_GETWORKAREA = 0x0030
CREATE_NO_WINDOW = 0x08000000


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def set_dpi_aware() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def work_area() -> tuple[int, int, int, int]:
    rect = RECT()
    user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0)
    return rect.left, rect.top, rect.right, rect.bottom


def ex_style(hwnd: int) -> int:
    fn = getattr(user32, "GetWindowLongPtrW", None) or user32.GetWindowLongW
    fn.restype = ctypes.c_ssize_t
    return int(fn(wintypes.HWND(hwnd), GWL_EXSTYLE) or 0)


def enum_zorder() -> list[dict]:
    """按 z-order 从上到下返回可见、有标题的顶层窗口。"""
    result: list[dict] = []

    def callback(hwnd, _lparam):
        try:
            if user32.IsWindowVisible(hwnd):
                title = window_title(hwnd)
                if title:
                    result.append({"hwnd": int(hwnd), "title": title,
                                   "ex": ex_style(int(hwnd))})
        except Exception:
            pass
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return result


def is_app_title(title: str) -> bool:
    return bool(APP_TITLE_RE.match((title or "").strip()))


def find_app_window(windows: list[dict], exclude_hwnds: set[int] | None = None) -> dict | None:
    """找到标题符合主窗格式、且不在排除集合里的窗口（区分本次启动的实例）。"""
    exclude_hwnds = exclude_hwnds or set()
    for item in windows:
        if item["hwnd"] in exclude_hwnds:
            continue
        if is_app_title(item["title"]):
            return item
    return None


def find_by_title(windows: list[dict], needle: str) -> dict | None:
    for item in windows:
        if needle.lower() in item["title"].lower():
            return item
    return None


def kill_tree(pid: int) -> None:
    """结束 app 进程树（venv python.exe 可能再起一个 base python 子进程）。"""
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True, timeout=15)
    except Exception:
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                           capture_output=True, timeout=10)
        except Exception:
            pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="验证桌面层窗口层级（z-order）与工作区钳制")
    parser.add_argument("--timeout", type=float, default=25.0,
                        help="等待主窗出现的秒数（默认 25）")
    parser.add_argument("--python", default=str(DEFAULT_PYTHON), help="解释器路径")
    args = parser.parse_args(argv)

    set_dpi_aware()
    failures: list[str] = []
    app_proc = None
    root = None
    try:
        # 启动前快照：已有同标题窗口（其它实例）不参与判断
        known_hwnds = {w["hwnd"] for w in enum_zorder() if is_app_title(w["title"])}
        if known_hwnds:
            print(f"      启动前已有 {len(known_hwnds)} 个同标题窗口（其它实例），将忽略")

        print(f"[1/4] 启动 app.py --demo（{args.python}）…")
        app_proc = subprocess.Popen(
            [args.python, "app.py", "--demo"],
            cwd=str(ROOT),
            creationflags=CREATE_NO_WINDOW,
        )
        app_win = None
        deadline = time.time() + args.timeout
        while time.time() < deadline:
            if app_proc.poll() is not None:
                print(f"[FAIL] app.py 提前退出，退出码 {app_proc.returncode}")
                return 1
            time.sleep(0.3)
            app_win = find_app_window(enum_zorder(), known_hwnds)
            if app_win is not None:
                break
        if app_win is None:
            print(f"[FAIL] {args.timeout:.0f}s 内没有找到主窗（标题形如「{APP_TITLE} 1.0.0」）")
            return 1
        app_hwnd = app_win["hwnd"]
        print(f"      找到本次启动的主窗：{app_win['title']!r} hwnd=0x{app_hwnd:x}")

        # 普通窗口压在上面
        print("[2/4] 创建一个普通窗口并把主窗盖住…")
        import tkinter as tk

        root = tk.Tk()
        root.title(TEST_TITLE)
        al, at, ar, ab = window_rect(app_hwnd)
        w, h = max(320, ar - al), max(240, ab - at)
        root.geometry(f"{w}x{h}+{al}+{at}")
        root.update_idletasks()
        root.update()
        time.sleep(0.5)
        root.update()

        # z-order 检查：按 hwnd 定位本次启动的主窗
        print("[3/4] 检查 z-order 与窗口样式…")
        z = enum_zorder()
        app_win = next((item for item in z if item["hwnd"] == app_hwnd), None)
        test_win = find_by_title(z, TEST_TITLE)
        if app_win is None or test_win is None:
            print(f"[FAIL] z-order 枚举里没找到窗口（app={app_win}, test={test_win}）")
            return 1
        app_index = z.index(app_win)
        test_index = z.index(test_win)
        print(f"      普通窗口 index={test_index}（0=最上层），主窗 index={app_index}")
        if app_index <= test_index:
            failures.append(f"主窗应位于普通窗口之下，实际 index {app_index} <= {test_index}")
        else:
            print("      [PASS] 主窗在普通窗口之下（桌面层生效）")

        if app_win["ex"] & WS_EX_TOPMOST:
            failures.append("主窗带 WS_EX_TOPMOST（置顶样式），桌面层失效")
        else:
            print("      [PASS] 主窗不是置顶窗口（WS_EX_TOPMOST=0）")
        if app_win["ex"] & WS_EX_TOOLWINDOW:
            print("      [PASS] 主窗带 WS_EX_TOOLWINDOW（不出现在 Alt+Tab，符合小组件定位）")
        else:
            print("      [WARN] 主窗未设置 WS_EX_TOOLWINDOW（Alt+Tab 里可能出现）")

        # 工作区钳制检查
        print("[4/4] 检查窗口是否完整位于工作区内…")
        left, top, right, bottom = work_area()
        l, t, r, b = window_rect(app_hwnd)
        print(f"      工作区=({left},{top})-({right},{bottom}) 主窗=({l},{t})-({r},{b})")
        if not (left <= l and top <= t and r <= right and b <= bottom):
            failures.append("主窗没有完整落在工作区内")
        else:
            print("      [PASS] 主窗完整显示在工作区内")
        if r - l <= 0 or b - t <= 0:
            failures.append("主窗尺寸异常")
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass
        if app_proc is not None and app_proc.poll() is None:
            kill_tree(app_proc.pid)
            time.sleep(1.0)
        # 只清理本次启动的进程树（taskkill /T），不误杀其它实例

    print()
    if failures:
        for item in failures:
            print(f"[FAIL] {item}")
        return 1
    print("[OK] 桌面层验证通过：主窗位于普通窗口之下、非置顶、完整处于工作区内。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
