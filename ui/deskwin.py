# -*- coding: utf-8 -*-
"""桌面小组件窗口工具：强制「最低图层」+ 屏幕工作区内完整显示。

需求（第三阶段）
----------------
1. 小组件永远在所有普通窗口之下（不置顶、不被点击抬升），像 macOS 桌面小组件；
2. 任何时候窗口都必须完整显示在屏幕工作区内，不允许拖出屏幕只露一部分。

实现方式
--------
- 最低图层：给顶层窗口加 ``WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW``，
  并用 *窗口过程子类化* 拦截 ``WM_WINDOWPOSCHANGING``，把 z-order 强制改成
  ``HWND_BOTTOM``；拦截 ``WM_MOUSEACTIVATE`` 返回 ``MA_NOACTIVATE``，
  使点击不会把窗口激活/抬升。另提供 ``demote()`` 作为兜底。
- 屏幕工作区：``SystemParametersInfoW(SPI_GETWORKAREA)`` 取主屏工作区（排除任务栏），
  ``clamp_position()`` 把窗口矩形完整收进工作区（窗口比屏大时贴左上角）。

用法::

    from ui import deskwin
    lock = deskwin.DesktopLayerLock(root)      # 主窗创建后调用
    lock.demote()                               # 任何可能抬升窗口的操作后兜底
    lock.disable()                              # 截图/特殊场景临时解除
    x, y = deskwin.clamp_position(x, y, w, h)
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

__all__ = [
    "get_root_hwnd",
    "work_area",
    "screen_size",
    "clamp_position",
    "DesktopLayerLock",
]

user32 = ctypes.WinDLL("user32", use_last_error=True)

GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_APPWINDOW = 0x00040000

HWND_BOTTOM = wintypes.HWND(1)
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010

WM_WINDOWPOSCHANGING = 0x0046
WM_MOUSEACTIVATE = 0x0021
MA_NOACTIVATE = 3

SPI_GETWORKAREA = 0x0030

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)


class WINDOWPOS(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("hwndInsertAfter", wintypes.HWND),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("cx", ctypes.c_int),
        ("cy", ctypes.c_int),
        ("flags", wintypes.UINT),
    ]


if hasattr(user32, "SetWindowLongPtrW"):
    _set_window_long = user32.SetWindowLongPtrW
    _get_window_long = user32.GetWindowLongPtrW
else:  # pragma: no cover - 32 位 Python
    _set_window_long = user32.SetWindowLongW
    _get_window_long = user32.GetWindowLongW

_set_window_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
_set_window_long.restype = ctypes.c_void_p
_get_window_long.argtypes = [wintypes.HWND, ctypes.c_int]
_get_window_long.restype = ctypes.c_void_p

user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT,
                                   wintypes.WPARAM, wintypes.LPARAM]
user32.CallWindowProcW.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                wintypes.UINT]
user32.SetWindowPos.restype = wintypes.BOOL


class DesktopLayerLock:
    """把 Tk 顶层窗口锁定在桌面最底层（点击不激活、不抬升）。"""

    def __init__(self, widget, enable: bool = True, no_activate: bool = False):
        self.widget = widget
        self.hwnd = get_root_hwnd(widget)
        self.no_activate = bool(no_activate)
        self._old_style = 0
        self._old_proc = None
        self._proc = None
        self._enabled = False
        if enable:
            self.enable()

    # ---------- 状态 ----------

    @property
    def enabled(self) -> bool:
        return self._enabled

    # ---------- 公共操作 ----------

    def enable(self) -> bool:
        """加 NOACTIVATE/TOOLWINDOW 样式、安装窗口过程、沉到最底层。"""
        if not self.hwnd:
            return False
        try:
            style = _get_window_long(wintypes.HWND(self.hwnd), GWL_EXSTYLE) or 0
            self._old_style = int(style)
            new_style = (int(style) | WS_EX_TOOLWINDOW) & ~WS_EX_TOPMOST & ~WS_EX_APPWINDOW
            if self.no_activate:
                new_style |= WS_EX_NOACTIVATE
            else:
                new_style &= ~WS_EX_NOACTIVATE
            _set_window_long(wintypes.HWND(self.hwnd), GWL_EXSTYLE,
                             ctypes.c_void_p(new_style))
            self._install_proc()
            self._enabled = True
            self.demote()
            return True
        except Exception:
            return False

    def demote(self) -> None:
        """把窗口放回最底层（不移动、不改尺寸、不激活）。"""
        if not self.hwnd:
            return
        try:
            user32.SetWindowPos(wintypes.HWND(self.hwnd), HWND_BOTTOM, 0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        except Exception:
            pass

    def disable(self) -> None:
        """解除锁定（截图模式等需要临时把窗口放上层时用）。"""
        if not self.hwnd or not self._enabled:
            return
        try:
            self._restore_proc()
            _set_window_long(wintypes.HWND(self.hwnd), GWL_EXSTYLE,
                             ctypes.c_void_p(self._old_style))
        except Exception:
            pass
        self._enabled = False

    def ensure_bottom_after(self, delay_ms: int = 30) -> None:
        """延迟一拍再沉底（Tk 某些操作会稍后改变 z-order）。"""
        try:
            self.widget.after(delay_ms, self.demote)
        except Exception:
            pass

    # ---------- 窗口过程 ----------

    def _install_proc(self) -> None:
        if self._proc is not None:
            return
        self._proc = WNDPROC(self._wndproc)
        self._old_proc = _set_window_long(
            wintypes.HWND(self.hwnd), GWLP_WNDPROC,
            ctypes.cast(self._proc, ctypes.c_void_p))

    def _restore_proc(self) -> None:
        if self._proc is None:
            return
        try:
            _set_window_long(wintypes.HWND(self.hwnd), GWLP_WNDPROC,
                             ctypes.c_void_p(self._old_proc))
        except Exception:
            pass
        self._proc = None

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_WINDOWPOSCHANGING and self._enabled:
                info = ctypes.cast(lparam, ctypes.POINTER(WINDOWPOS)).contents
                # 强制插入到最底层；清掉 SWP_NOZORDER 让本次设置生效
                info.hwndInsertAfter = HWND_BOTTOM
                info.flags &= ~SWP_NOZORDER
        except Exception:
            pass
        if msg == WM_MOUSEACTIVATE and self._enabled and self.no_activate:
            # 只有 no_activate 模式才拒绝激活（普通模式允许点一下聚焦，滚轮更可靠）
            return MA_NOACTIVATE
        return user32.CallWindowProcW(self._old_proc, hwnd, msg, wparam, lparam)


# ---------------------------------------------------------------- 窗口句柄/工作区

GWLP_WNDPROC = -4
GA_ROOT = 2


def get_root_hwnd(widget) -> int:
    """Tk 控件 → 顶层窗口 HWND（兼容 Tk 的 wrapper 窗口）。"""
    try:
        hwnd = int(widget.winfo_id())
    except Exception:
        return 0
    try:
        parent = user32.GetParent(wintypes.HWND(hwnd))
        if parent:
            hwnd = int(parent)
        root = user32.GetAncestor(wintypes.HWND(hwnd), GA_ROOT)
        return int(root) if root else int(hwnd)
    except Exception:
        return hwnd


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def work_area() -> tuple[int, int, int, int]:
    """主屏工作区 (left, top, right, bottom)（物理像素，已排除任务栏）。

    增加合理性校验：个别场景（全屏应用/系统瞬时状态）SPI 会返回异常小的
    工作区，此时退回整屏范围，避免小组件被错误地"钳"到屏幕中间/顶部。
    """
    sw, sh = screen_size()
    rect = _RECT()
    try:
        ok = user32.SystemParametersInfoW(SPI_GETWORKAREA, 0,
                                          ctypes.byref(rect), 0)
        if ok:
            width = int(rect.right - rect.left)
            height = int(rect.bottom - rect.top)
            if (width >= sw * 0.6 and height >= sh * 0.6
                    and rect.left <= 0 + max(2, sw // 4)
                    and rect.top <= 0 + max(2, sh // 4)):
                return (int(rect.left), int(rect.top),
                        int(rect.right), int(rect.bottom))
    except Exception:
        pass
    return 0, 0, sw, sh


def screen_size() -> tuple[int, int]:
    """主屏物理分辨率（进程需 DPI aware）。"""
    return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def clamp_position(x, y, w: int, h: int,
                   area: tuple[int, int, int, int] | None = None,
                   margin: int = 0) -> tuple[int, int]:
    """把窗口左上角收进工作区，保证整个窗口完整可见。

    窗口比可用区域还大时贴左上角（此时无法完整显示，属于极端情况）。
    """
    left, top, right, bottom = area or work_area()
    w = max(1, int(w))
    h = max(1, int(h))
    avail_w = max(1, right - left - 2 * margin)
    avail_h = max(1, bottom - top - 2 * margin)
    try:
        x = int(x)
    except (TypeError, ValueError):
        x = left
    try:
        y = int(y)
    except (TypeError, ValueError):
        y = top
    if w >= avail_w:
        x = left + margin
    else:
        x = max(left + margin, min(x, right - margin - w))
    if h >= avail_h:
        y = top + margin
    else:
        y = max(top + margin, min(y, bottom - margin - h))
    return int(x), int(y)
