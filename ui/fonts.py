# -*- coding: utf-8 -*-
"""字体工具：优先 MiSans（小米字体），缺失时回退 Microsoft YaHei UI。

单 exe 版会把 MiSans（Regular/Medium/Demibold/Semibold）作为资源打包进 exe，
启动时通过 ``AddFontResourceExW(FR_PRIVATE)`` 注册到当前进程，**无需安装系统字体**
（遵循 MiSans 许可：仅随本程序显示使用，不单独分发字体文件）。

用法::

    from ui.fonts import font, fixed_text, has_misans, missing_hint
    label.configure(font=font(13, "semibold"))
    fixed_text(canvas, 28, 120, "1天 08:59:40", font(30, "demibold"), "#FFD166")
"""
from __future__ import annotations

import ctypes
import os
import sys
import tkinter
import tkinter.font as tkfont
from pathlib import Path

__all__ = [
    "FONT_FAMILIES", "has_misans", "detect", "font", "mono_font",
    "measure", "FixedText", "fixed_text", "missing_hint", "MISANS_WEIGHTS",
    "register_bundled", "bundled_report",
]

# 需要安装的 MiSans 字重（文件名 → Windows 家族名）
MISANS_WEIGHTS = ("Regular", "Medium", "Demibold", "Semibold")
MISANS_FAMILY = "MiSans"

_FALLBACK = "Microsoft YaHei UI"
_regular = _FALLBACK
_medium = _FALLBACK
_demibold = _FALLBACK
_semibold = _FALLBACK
_has_misans: bool | None = None
_FONT_CACHE: dict = {}
_BUNDLED_REGISTERED = False
_BUNDLED_REPORT: dict = {"files": [], "registered": 0, "error": "",
                         "font_dir": ""}

# 兼容旧代码：theme.FONT_FAMILY 等
FONT_FAMILIES = {"regular": _FALLBACK, "medium": _FALLBACK,
                 "demibold": _FALLBACK, "semibold": _FALLBACK}


def _resource_root() -> Path:
    """打包运行=_MEIPASS 解包目录；源码运行=项目根目录。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base)
    return Path(__file__).resolve().parent.parent


def register_bundled() -> dict:
    """把 exe 内置的 MiSans 注册为当前进程私有字体（无需安装）。

    Windows 用 ``AddFontResourceExW(path, FR_PRIVATE, 0)``：字体只对当前进程
    可见，不写系统字体目录、不需要管理员权限；进程退出自动释放。
    返回报告（文件列表/成功数量/错误），也供 ``--font-check`` 自检使用。
    """
    global _BUNDLED_REGISTERED
    if _BUNDLED_REGISTERED:
        return dict(_BUNDLED_REPORT)
    _BUNDLED_REGISTERED = True
    font_dir = _resource_root() / "assets" / "fonts"
    files = []
    try:
        if font_dir.is_dir():
            files = sorted(p for p in font_dir.glob("MiSans-*.ttf"))
    except OSError:
        files = []
    report = {"files": [p.name for p in files], "registered": 0,
              "error": "", "font_dir": str(font_dir)}
    if files and os.name == "nt":
        try:
            gdi = ctypes.WinDLL("gdi32", use_last_error=True)
            gdi.AddFontResourceExW.argtypes = [
                ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]
            gdi.AddFontResourceExW.restype = ctypes.c_int
            added = 0
            for path in files:
                try:
                    if gdi.AddFontResourceExW(str(path), 0x10, None):  # FR_PRIVATE
                        added += 1
                except Exception:
                    continue
            report["registered"] = added
        except Exception as exc:   # 极端情况下（非 Windows/受限环境）静默回退
            report["error"] = str(exc)
    _BUNDLED_REPORT.update(report)
    return dict(_BUNDLED_REPORT)


def bundled_report() -> dict:
    """返回内置字体注册报告（不触发注册）。"""
    return dict(_BUNDLED_REPORT)


def has_misans() -> bool:
    """当前 Tk 会话能否使用 MiSans（需在 Tk root 创建后调用）。"""
    global _has_misans
    if _has_misans is None:
        try:
            families = set(tkfont.families())
        except Exception:
            families = set()
        _has_misans = MISANS_FAMILY in families
    return _has_misans


def _resolve_root(root=None):
    """拿到 Tk default root；没有则返回 None（此时无法枚举字体）。"""
    if root is not None:
        return root
    try:
        return tkinter._get_default_root("detect fonts")
    except Exception:
        return None


def detect(root=None) -> dict:
    """检测可用字体家族；返回 {regular, medium, demibold, semibold, has_misans}。

    必须在 Tk 窗口创建后调用（无 root 时自动回退雅黑）。
    """
    global _regular, _medium, _demibold, _semibold, FONT_FAMILIES, _has_misans
    root = _resolve_root(root)
    try:
        families = set(tkfont.families(root)) if root is not None else set()
    except Exception:
        families = set()
    if MISANS_FAMILY in families:
        _regular = MISANS_FAMILY
        _medium = "MiSans Medium" if "MiSans Medium" in families else MISANS_FAMILY
        _demibold = "MiSans Demibold" if "MiSans Demibold" in families else MISANS_FAMILY
        _semibold = "MiSans Semibold" if "MiSans Semibold" in families else MISANS_FAMILY
        has = True
    else:
        _regular = _medium = _demibold = _semibold = _FALLBACK
        has = False
    _has_misans = has
    FONT_FAMILIES = {"regular": _regular, "medium": _medium,
                     "demibold": _demibold, "semibold": _semibold}
    return dict(FONT_FAMILIES, has_misans=has)


def _family_for(weight: str) -> tuple[str, str]:
    """weight → (family, tk_weight)。"""
    if weight in ("semibold", "bold_text", "demibold"):
        family = _semibold if weight == "semibold" else _demibold
        return family, "normal"
    if weight == "medium":
        return _medium, "normal"
    if weight == "bold":
        return _regular, "bold"
    return _regular, "normal"


def font(size_pt: float, weight: str = "regular", *,
         underline: bool = False) -> tuple:
    """构造 Tk 字体 tuple（pt 字号，自动匹配 MiSans 字重，缺字体回退雅黑）。"""
    key = (round(float(size_pt), 1), weight, underline)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    family, tk_weight = _family_for(weight)
    result = (family, int(round(size_pt)), tk_weight)
    if not underline:
        result = result[:3]
    if underline:
        result = result + (0, 1)  # type: ignore[operator]
    _FONT_CACHE[key] = result
    return result


def mono_font(size_pt: float, bold: bool = True) -> tuple:
    """等宽字体（仅用于代码/调试；正文统一用 font()）。"""
    return ("Consolas", int(round(size_pt)), "bold" if bold else "normal")


def measure(text: str, size_pt: float, weight: str = "regular") -> int:
    """测量文本像素宽度（内部创建临时 tkfont.Font，调用方注意性能）。"""
    f = tkfont.Font(font=font(size_pt, weight))
    return int(f.measure(text))


def missing_hint() -> str:
    """MiSans 缺失时给用户的一行提示；已安装返回空串。"""
    if has_misans():
        return ""
    return "未安装 MiSans 字体，当前使用微软雅黑；运行 scripts/install_misans.py 可安装"


# ---------------------------------------------------------------- 固定字距文本


class FixedText:
    """Canvas 固定字距文本：数字/冒号按等宽格绘制，避免倒计时每秒抖动。

    非数字字符（中文、空格等）仍按实际宽度排版。文本可反复 set()，
    只更新已有 canvas item，不重建，保证倒计时平滑。
    """

    _WIDE_CHARS = set("0123456789:")
    CHAR_GAP = 0.0     # 数字之间的额外间距（px）

    def __init__(self, canvas, x: int, y: int, text: str = "",
                 font_tuple: tuple = ("MiSans", 16), fill: str = "#FFFFFF",
                 anchor: str = "nw", tags=()):
        self.canvas = canvas
        self.x = int(x)
        self.y = int(y)
        self.fill = fill
        self.anchor = anchor
        self.tags = tags
        self._items: list[int] = []
        self._chars: list[str] = []
        self._font_obj = tkfont.Font(font=font_tuple)
        self._advances: dict[str, int] = {}
        self._set_font(font_tuple)
        self.set(text)

    def _set_font(self, font_tuple) -> None:
        # tkfont.Font 不支持 configure(font=...)，按 family/size/weight 逐项设置
        family, size, weight = font_tuple[0], font_tuple[1], font_tuple[2]
        self._font_obj.configure(family=family, size=size, weight=weight)
        base = self._font_obj.measure("0")
        for ch in "0123456789":
            self._advances[ch] = base + self.CHAR_GAP
        # 冒号比数字窄：按 55% 字宽排，避免 "03: 11: 34" 出现明显空洞
        self._advances[":"] = max(2, int(round(base * 0.55)))
        # 非数字字符宽度测量缓存
        self._other: dict[str, int] = {}

    def set(self, text: str) -> None:
        chars = list(text or "")
        while len(self._items) < len(chars):
            item = self.canvas.create_text(0, 0, text="", fill=self.fill,
                                           font=self._font_obj, anchor=self.anchor,
                                           tags=self.tags)
            self._items.append(item)
        while len(self._items) > len(chars):
            item = self._items.pop()
            self.canvas.delete(item)
        # 布局
        widths = []
        total = 0
        for ch in chars:
            if ch in self._WIDE_CHARS:
                width = self._advances.get(ch, self._font_obj.measure(ch))
            else:
                width = self._other.get(ch)
                if width is None:
                    width = self._font_obj.measure(ch)
                    self._other[ch] = width
            widths.append(width)
            total += width
        if self.anchor not in ("nw", "w"):
            pass  # 目前只支持左对齐锚点
        x = self.x
        for item, ch, width in zip(self._items, chars, widths):
            self.canvas.coords(item, x, self.y)
            self.canvas.itemconfigure(item, text=ch)
            x += width
        self._chars = chars

    def move(self, x: int, y: int) -> None:
        self.x, self.y = int(x), int(y)
        self.set("".join(self._chars))

    def set_fill(self, fill: str) -> None:
        self.fill = fill
        for item in self._items:
            self.canvas.itemconfigure(item, fill=fill)

    def destroy(self) -> None:
        for item in self._items:
            try:
                self.canvas.delete(item)
            except Exception:
                pass
        self._items = []

    @property
    def width(self) -> int:
        total = 0
        for ch in self._chars:
            if ch in self._WIDE_CHARS:
                total += self._advances.get(ch, 0)
            else:
                total += self._other.get(ch, self._font_obj.measure(ch))
        return total


def fixed_text(canvas, x: int, y: int, text: str, font_tuple: tuple,
               fill: str = "#FFFFFF", anchor: str = "nw", tags=()) -> FixedText:
    """快捷构造 FixedText。"""
    return FixedText(canvas, x, y, text, font_tuple, fill, anchor, tags)
