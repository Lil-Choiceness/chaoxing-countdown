# -*- coding: utf-8 -*-
"""UI 主题（macOS 玻璃小组件版）：色板、DPI、MiSans 字体、圆角与文字工具。

- 视觉基准：docs/ARCHITECTURE.md + shots/glass_preview.png（壁纸毛玻璃 + MiSans）；
- 窗口背景由 ``ui.backdrop.GlassBackdrop`` 铺玻璃图片，本模块只负责
  调色板、字体、圆角/文字等绘制工具；
- 字体全部走 ``ui.fonts.font(size, weight)``，不再硬编码字体家族；
- 所有布局尺寸以 96dpi 逻辑像素描述，``px()`` 按当前屏幕 DPI 缩放。
"""
from __future__ import annotations

import ctypes
import tkinter as tk
from tkinter import font as tkfont

from ui import backdrop, fonts

# ---------------------------------------------------------------- 色板（玻璃上的颜色）
MAGIC_BG = backdrop.MAGIC_BG      # Tk 透明色键（= ui.glass.MAGIC_BG）

TEXT = "#F5F6F8"          # 主文字（白）
SUBTEXT = "#C6CCD6"       # 次要文字 / 图标
DIM = "#A9B1BE"           # 弱化文字（日期、截止时间行）
MUTED = "#8A93A0"         # 更弱（页脚）
FAINT = "#6E7683"
BORDER = "#3D4350"        # 分隔线
BORDER_SOFT = "#333947"
ACCENT = "#4C8DFF"
ACCENT_HOVER = "#6BA6FF"
ACCENT_PRESS = "#3A76E0"
WHITE = "#FFFFFF"
OK = "#3DDC84"

# 玻璃上的 hover / 控件底色（不透明，避免透明色键冲突）
HOVER_CHIP = "#3A4150"
HOVER_CHIP_STRONG = "#4A5264"
SEGMENT_TRACK = "#2B303C"
INPUT_BG = "#1D212B"
INPUT_BORDER = "#3D4350"
WARN_BG = "#3E3520"
WARN_BORDER = "#6B5730"
WARN_TEXT = "#FFD166"
ERR_BG = "#40252A"
ERR_TEXT = "#FF8A8A"

# 紧迫度颜色（key 与 core.models 的 URGENCY_* 一致）
URGENCY_COLORS = {
    "overdue": "#8A8F98",
    "critical": "#FF5D5D",
    "urgent": "#FFA64D",
    "soon": "#FFD166",
    "normal": "#5CC8FF",
    "unknown": "#8A93A0",
}

# 窗口圆角半径（逻辑像素）
RADIUS_WINDOW = 26
RADIUS_PANEL = 12
RADIUS_BUTTON = 10

_scale = 1.0
_font_objs: dict[tuple, tkfont.Font] = {}


# ---------------------------------------------------------------- DPI / 尺寸
def setup_dpi_awareness() -> None:
    """声明 DPI 感知，避免 Windows 拉伸导致界面模糊。必须在 Tk() 之前调用。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)   # PROCESS_SYSTEM_DPI_AWARE
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def init_scale(root=None) -> float:
    """根据实际 DPI 计算缩放系数（96dpi = 1.0，125% = 1.25）。"""
    global _scale
    _font_objs.clear()
    try:
        root = root or tk._default_root
        dpi = float(root.winfo_fpixels("1i"))
        _scale = max(1.0, dpi / 96.0)
    except Exception:
        _scale = 1.0
    return _scale


def scale() -> float:
    return _scale


def px(value: float) -> int:
    """逻辑像素 → 物理像素（Tk 坐标）。"""
    if not value:
        return 0
    return max(1, int(round(float(value) * _scale)))


# ---------------------------------------------------------------- MiSans 字体
def font(size_pt: float, weight: str = "regular", *, underline: bool = False) -> tuple:
    """MiSans 字体 tuple（缺失时自动回退雅黑）；weight: regular/medium/demibold/semibold。"""
    return fonts.font(size_pt, weight, underline=underline)


def font_obj(font_tuple) -> tkfont.Font:
    """字体 tuple → 缓存的 tkfont.Font（用于测量/Canvas 绘制）。"""
    key = tuple(font_tuple)
    obj = _font_objs.get(key)
    if obj is None:
        obj = tkfont.Font(font=font_tuple)
        _font_objs[key] = obj
    return obj


def measure(text: str, font_tuple) -> int:
    """文本像素宽度（物理像素）。"""
    try:
        return int(font_obj(font_tuple).measure(text or ""))
    except Exception:
        return 0


def line_height(font_tuple) -> int:
    """单行文本行高（物理像素）。"""
    try:
        return int(font_obj(font_tuple).metrics("linespace"))
    except Exception:
        return int(fonts.font(10)[1] * _scale * 1.4)


def ellipsize(text: str, font_tuple, max_px: float, suffix: str = "…") -> str:
    """按物理像素宽度截断并加省略号。"""
    text = text or ""
    if max_px <= 0:
        return ""
    if measure(text, font_tuple) <= max_px:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if measure(text[:mid] + suffix, font_tuple) <= max_px:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo] + suffix) if lo > 0 else suffix


def split_lines(text: str, font_tuple, max_px: float, max_lines: int = 2) -> list[str]:
    """把文字拆成最多 max_lines 行（按像素宽度，最后一行超出加省略号）。"""
    text = (text or "").strip().replace("\r", " ").replace("\n", " ")
    if not text:
        return []
    lines: list[str] = []
    rest = text
    while rest and len(lines) < max_lines:
        if measure(rest, font_tuple) <= max_px:
            lines.append(rest)
            break
        if len(lines) == max_lines - 1:
            lines.append(ellipsize(rest, font_tuple, max_px))
            break
        lo, hi = 1, max(1, len(rest))
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if measure(rest[:mid], font_tuple) <= max_px:
                lo = mid
            else:
                hi = mid - 1
        cut = max(1, lo)
        space = rest.rfind(" ", max(1, cut - 10), cut + 1)
        if space > cut // 2:
            cut = space + 1
        lines.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    return [line for line in lines if line]


# ---------------------------------------------------------------- 圆角绘制
def rounded_points(x1: float, y1: float, x2: float, y2: float, radius: float) -> list:
    """圆角矩形（平滑多边形）顶点，坐标为物理像素。"""
    r = max(0.0, min(float(radius), (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    return [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]


def draw_rounded(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float,
                 radius: float, **kwargs) -> int:
    """在 Canvas 上画圆角矩形，返回 item id（坐标为物理像素）。"""
    return canvas.create_polygon(rounded_points(x1, y1, x2, y2, radius),
                                 smooth=True, **kwargs)


def draw_round_rect(canvas: tk.Canvas, x: float, y: float, w: float, h: float,
                    radius: float, fill: str = "", outline: str = "",
                    tags=()) -> int:
    """同上，但用 x/y/w/h 表达（逻辑更直观）。"""
    return canvas.create_polygon(
        rounded_points(x, y, x + w, y + h, radius), smooth=True,
        fill=fill, outline=outline, tags=tags)


def draw_ring(canvas: tk.Canvas, x: float, y: float, w: float, h: float,
              radius: float, fill: str, border: str, tags=()) -> tuple[int, int]:
    """填充 + 1px 描边的圆角矩形（用两层填充实现，避免 Tk 描边竖直边缺陷）。"""
    outer = canvas.create_polygon(rounded_points(x, y, x + w, y + h, radius),
                                  smooth=True, fill=border, outline="", tags=tags)
    inner = canvas.create_polygon(
        rounded_points(x + 1, y + 1, x + w - 1, y + h - 1, max(0, radius - 1)),
        smooth=True, fill=fill, outline="", tags=tags)
    return outer, inner


# ---------------------------------------------------------------- 文本 / 动效
def text(canvas: tk.Canvas, x: float, y: float, content: str,
         font_tuple, fill: str, anchor: str = "nw", tags=("ui",)) -> int:
    """Canvas 文本（坐标物理像素）。"""
    return canvas.create_text(x, y, text=content, font=font_tuple, fill=fill,
                              anchor=anchor, tags=tags)


def fade_in(window, duration_ms: int = 150, steps: int = 8) -> None:
    """窗口 alpha 0 → 1 淡入（150ms）。"""
    step_ms = max(10, int(duration_ms / max(1, steps)))

    def apply(value: float) -> None:
        try:
            window.attributes("-alpha", value)
        except tk.TclError:
            return

    def run(index: int) -> None:
        if index > steps:
            apply(1.0)
            return
        apply(index / float(steps))
        try:
            window.after(step_ms, lambda: run(index + 1))
        except tk.TclError:
            pass

    apply(0.0)
    try:
        window.after(step_ms, lambda: run(1))
    except tk.TclError:
        apply(1.0)
