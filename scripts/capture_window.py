# -*- coding: utf-8 -*-
"""截取「作业倒计时」窗口（真实模式自检用）。

原理：EnumWindows 枚举顶层窗口 → 按标题子串或进程 PID 匹配 →
用 DWM 扩展边框（不含窗口阴影）拿位置 → PIL ImageGrab 截屏保存 PNG。

用法：
    D:\\chaoxing\\.venv\\Scripts\\python.exe scripts\\capture_window.py
    # 默认窗口标题「作业倒计时」，输出 shots/window.png
    python scripts\\capture_window.py --title 作业倒计时 --out shots/window.png
    python scripts\\capture_window.py --pid 12345 --out shots/window_by_pid.png
    python scripts\\capture_window.py --list        # 只列出候选窗口，不截图

说明：进程会先声明 Per-Monitor DPI 感知，避免 125% 缩放下窗口坐标与截图错位。
"""
from __future__ import annotations

import argparse
import ctypes
import sys
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TITLE = "作业倒计时"
DEFAULT_OUT = ROOT / "shots" / "window.png"

DWMWA_EXTENDED_FRAME_BOUNDS = 9  # DwmGetWindowAttribute 扩展边框（不含投影）

user32 = ctypes.WinDLL("user32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


def set_dpi_aware() -> None:
    """声明 DPI 感知：否则 125% 缩放下 GetWindowRect 返回的是虚拟化坐标。"""
    try:
        # PROCESS_PER_MONITOR_DPI_AWARE = 2（Win8.1+）
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def is_visible(hwnd: int) -> bool:
    return bool(user32.IsWindowVisible(hwnd))


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    """优先 DWM 扩展边框（精确、无阴影）；失败退回 GetWindowRect。"""
    rect = RECT()
    try:
        hr = dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            wintypes.DWORD(DWMWA_EXTENDED_FRAME_BOUNDS),
            ctypes.byref(rect),
            ctypes.sizeof(rect),
        )
        if hr == 0 and rect.right > rect.left and rect.bottom > rect.top:
            return rect.left, rect.top, rect.right, rect.bottom
    except Exception:
        pass
    rect = RECT()
    if user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        return rect.left, rect.top, rect.right, rect.bottom
    raise RuntimeError(f"无法获取窗口位置（hwnd={hwnd}）")


def find_windows(title: str | None, pid: int | None) -> list[dict]:
    """枚举可见顶层窗口，返回匹配项 [{hwnd, title, pid, rect}]。"""
    found: list[dict] = []

    def callback(hwnd, _lparam):
        if not is_visible(hwnd):
            return True
        try:
            hwnd_int = int(hwnd)
            t = window_title(hwnd_int)
            if not t:
                return True
            p = window_pid(hwnd_int)
            if title and title.lower() not in t.lower():
                return True
            if pid is not None and p != pid:
                return True
            try:
                rect = window_rect(hwnd_int)
            except Exception:
                return True
            found.append({"hwnd": hwnd_int, "title": t, "pid": p, "rect": rect})
        except Exception:
            pass
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return found


# 主窗口之外的常见弹窗/对话框关键词：多个窗口都匹配标题时优先选主窗口
DIALOG_HINTS = ("设置", "登录", "关于", "错误", "提示", "警告",
                "dialog", "settings", "error", "warning")


def rank_windows(wins: list[dict], requested: str | None) -> list[dict]:
    """给匹配到的窗口排序：精确匹配 > 标题以目标开头且不像弹窗 > 以目标开头 > 包含目标。

    学习通小窗的主窗标题是「作业倒计时 1.0.0」，设置窗是「作业倒计时 - 设置」；
    默认截主窗，需要截设置窗可显式 --index 选择。
    """
    if not requested:
        return list(wins)
    req = requested.lower()

    def key(w: dict) -> tuple[int, str]:
        title = w["title"].strip()
        low = title.lower()
        suffix = low[len(req):] if low.startswith(req) else ""
        looks_dialog = any(h in title or h in low for h in DIALOG_HINTS)
        if low == req:
            rank = 0
        elif low.startswith(req) and not looks_dialog:
            rank = 1
        elif low.startswith(req):
            rank = 2
        else:
            rank = 3
        return rank, title

    return sorted(wins, key=key)


def grab(rect: tuple[int, int, int, int], out: Path) -> tuple[int, int, int]:
    """截取屏幕区域并保存 PNG，返回 (宽, 高, 字节数)。"""
    try:
        from PIL import ImageGrab
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("缺少 Pillow：请用 D:\\chaoxing\\.venv\\Scripts\\python.exe 运行") from exc
    left, top, right, bottom = rect
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        raise RuntimeError(f"窗口区域无效：{rect}")
    img = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return width, height, out.stat().st_size


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="按窗口标题/进程 PID 截取窗口（含 DWM 扩展边框修正）",
    )
    parser.add_argument("--title", default=DEFAULT_TITLE,
                        help=f"窗口标题子串（大小写不敏感），默认：{DEFAULT_TITLE}")
    parser.add_argument("--pid", type=int, default=None,
                        help="目标进程 PID（与 --title 同时给出时需同时满足）")
    parser.add_argument("--out", default=str(DEFAULT_OUT),
                        help=f"输出 PNG 路径，默认：{DEFAULT_OUT}")
    parser.add_argument("--list", action="store_true",
                        help="只列出匹配的可见窗口，不截图")
    parser.add_argument("--titles", action="store_true",
                        help="列出所有可见顶层窗口及标题（排查用）")
    parser.add_argument("--index", type=int, default=0,
                        help="多个窗口匹配时截第几个（0=最佳匹配，默认 0）")
    args = parser.parse_args(argv)

    set_dpi_aware()

    if args.titles:
        wins = find_windows(None, None)
        for w in wins:
            l, t, r, b = w["rect"]
            print(f"hwnd={w['hwnd']:>10} pid={w['pid']:<8} {r - l}x{b - t:<4} "
                  f"@({l},{t})  {w['title']}")
        print(f"共 {len(wins)} 个可见顶层窗口")
        return 0

    # 只给 --pid 时按 PID 匹配（默认标题不参与过滤）；显式给了 --title 才双重过滤
    argv = argv if argv is not None else sys.argv[1:]
    explicit_title = any(a == "--title" or a.startswith("--title=") for a in argv)
    title = args.title if (args.pid is None or explicit_title) else None
    wins = find_windows(title, args.pid)

    if not wins:
        hint = f"标题包含 {title!r}" if title else "任意标题"
        print(f"[FAIL] 没找到可见窗口（{hint}, pid={args.pid}）", file=sys.stderr)
        print("提示：先用 --titles 查看当前窗口标题；真实模式请先启动 app.py。", file=sys.stderr)
        return 1

    wins = rank_windows(wins, title)

    if args.list:
        print(f"匹配到 {len(wins)} 个窗口（按优先级排序）:")
        for i, w in enumerate(wins):
            l, t, r, b = w["rect"]
            mark = "*" if i == args.index else " "
            print(f"{mark}[{i}] hwnd={w['hwnd']:>10} pid={w['pid']:<8} "
                  f"{r - l}x{b - t:<4} @({l},{t})  {w['title']}")
        return 0

    if args.index < 0 or args.index >= len(wins):
        print(f"[FAIL] --index {args.index} 超出范围（共 {len(wins)} 个匹配窗口）",
              file=sys.stderr)
        return 1
    target = wins[args.index]
    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    try:
        width, height, nbytes = grab(target["rect"], out)
    except Exception as exc:
        print(f"[FAIL] 截图失败：{exc}", file=sys.stderr)
        return 1
    print(f"[OK] 已截图：{out}")
    print(f"     窗口   : {target['title']!r} (hwnd={target['hwnd']}, pid={target['pid']})")
    print(f"     尺寸   : {width}x{height}px")
    print(f"     文件   : {nbytes} 字节")
    if len(wins) > 1:
        print(f"     （共 {len(wins)} 个匹配窗口，用 --list 查看、--index 切换）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
