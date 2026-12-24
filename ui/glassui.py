# -*- coding: utf-8 -*-
"""画在玻璃上的轻量组件与交互分发（全部为 Canvas item，不遮挡玻璃图片）。

为什么不用 Tk 子控件
-------------------
Tk 的 Label/Canvas 等子控件都是不透明矩形；放在玻璃卡片上会遮住壁纸模糊效果，
而用 MAGIC 色做子控件背景又会被透明色键挖成「洞」。因此除文本输入框（Entry）
外，所有视觉元素都直接画在同一个 Canvas 上，交互通过几何命中测试分发。

组件：
- ``GlassButton``      圆角按钮（ghost / icon / chip / accent / plain / danger）
- ``GlassToggle``      iOS 风格开关
- ``SegmentedControl`` 分段选择控件（pill 选中态）
- ``FieldPill``        圆角输入框（Canvas 画底 + 无边框 Entry 叠加）
- ``CanvasUI``         悬停/点击/拖动/滚轮分发器
"""
from __future__ import annotations

import tkinter as tk

from ui import theme

UI_TAGS = ("ui",)


# ---------------------------------------------------------------- 基础
class Region:
    """可点击/可悬停区域协议。"""

    cursor = "hand2"
    visible = True
    enabled = True

    def hit(self, x: int, y: int) -> bool:  # pragma: no cover - 由子类实现
        raise NotImplementedError

    def set_hover(self, hover: bool) -> None:
        pass

    def invoke(self, x: int | None = None, y: int | None = None) -> None:
        pass


class GlassButton(Region):
    """圆角按钮：``variant`` 决定配色，hover 时提亮。"""

    _VARIANTS = {
        "ghost": dict(fill="", hover_fill=theme.HOVER_CHIP,
                      fg=theme.SUBTEXT, hover_fg=theme.WHITE),
        "icon": dict(fill="", hover_fill=theme.HOVER_CHIP,
                     fg=theme.SUBTEXT, hover_fg=theme.WHITE),
        "chip": dict(fill=theme.HOVER_CHIP, hover_fill=theme.HOVER_CHIP_STRONG,
                     fg=theme.TEXT, hover_fg=theme.WHITE),
        "accent": dict(fill=theme.ACCENT, hover_fill=theme.ACCENT_HOVER,
                       fg=theme.WHITE, hover_fg=theme.WHITE),
        "plain": dict(fill="", hover_fill="", fg=theme.TEXT, hover_fg=theme.TEXT),
        "danger": dict(fill="", hover_fill="#7A3038",
                       fg=theme.SUBTEXT, hover_fg="#FFB4B4"),
    }

    def __init__(self, canvas: tk.Canvas, x: int, y: int, w: int, h: int,
                 text: str = "", command=None, *,
                 font_tuple=None, radius: int | None = None,
                 variant: str = "ghost", fill: str | None = None,
                 hover_fill: str | None = None, fg: str | None = None,
                 hover_fg: str | None = None, enabled: bool = True,
                 visible: bool = True, selected: bool = False,
                 tags=UI_TAGS):
        self.canvas = canvas
        self.x, self.y = int(x), int(y)
        self.w, self.h = int(w), int(h)
        self._command = command
        self._font = font_tuple or theme.font(11, "medium")
        self._radius = theme.px(theme.RADIUS_BUTTON) if radius is None else int(radius)
        preset = dict(self._VARIANTS.get(variant, self._VARIANTS["ghost"]))
        for key, value in (("fill", fill), ("hover_fill", hover_fill),
                           ("fg", fg), ("hover_fg", hover_fg)):
            if value is not None:
                preset[key] = value
        self._fill = preset["fill"]
        self._hover_fill = preset["hover_fill"]
        self._fg = preset["fg"]
        self._hover_fg = preset["hover_fg"]
        self._text = text or ""
        self._selected = bool(selected)
        self._enabled = bool(enabled)
        self.visible = bool(visible)
        self._hover = False
        self._tags = tuple(tags)
        self._shape_ids: list[int] = []
        self._text_id = None
        self.draw()

    # ---------- 绘制 ----------
    def draw(self) -> None:
        self._delete_items()
        if not self.visible:
            return
        fill = theme.ACCENT if self._selected else self._fill
        if fill:
            self._shape_ids = [theme.draw_round_rect(
                self.canvas, self.x, self.y, self.w, self.h, self._radius,
                fill=fill, tags=self._tags)]
        fg = theme.WHITE if self._selected else self._fg
        self._text_id = theme.text(
            self.canvas, self.x + self.w / 2.0, self.y + self.h / 2.0,
            self._text, self._font, fg, anchor="center", tags=self._tags)
        self._apply_state()

    def _apply_state(self) -> None:
        if not self.visible:
            return
        if not self._enabled:
            fill, fg = self._fill, theme.FAINT
        elif self._selected:
            fill, fg = theme.ACCENT, theme.WHITE
        elif self._hover:
            fill, fg = self._hover_fill or self._fill, self._hover_fg
        else:
            fill, fg = self._fill, self._fg
        if self._shape_ids:
            try:
                self.canvas.itemconfigure(self._shape_ids[0], fill=fill)
            except tk.TclError:
                pass
        if self._text_id is not None:
            try:
                self.canvas.itemconfigure(self._text_id, fill=fg)
            except tk.TclError:
                pass

    def _delete_items(self) -> None:
        for item in self._shape_ids:
            try:
                self.canvas.delete(item)
            except tk.TclError:
                pass
        self._shape_ids = []
        if self._text_id is not None:
            try:
                self.canvas.delete(self._text_id)
            except tk.TclError:
                pass
            self._text_id = None

    # ---------- Region ----------
    def hit(self, x: int, y: int) -> bool:
        return (self.visible and self.x <= x <= self.x + self.w
                and self.y <= y <= self.y + self.h)

    def set_hover(self, hover: bool) -> None:
        self._hover = bool(hover) and self._enabled
        self._apply_state()

    def invoke(self, x: int | None = None, y: int | None = None) -> None:
        if self._enabled and self.visible and callable(self._command):
            self._command()

    # ---------- 外部 API ----------
    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self.set_enabled(value)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self._hover = False
        self._apply_state()

    def set_text(self, text: str) -> None:
        self._text = text or ""
        if self._text_id is not None:
            try:
                self.canvas.itemconfigure(self._text_id, text=self._text)
            except tk.TclError:
                pass

    def set_selected(self, selected: bool) -> None:
        self._selected = bool(selected)
        self._apply_state()

    def set_visible(self, visible: bool) -> None:
        visible = bool(visible)
        if visible == self.visible:
            return
        self.visible = visible
        if visible:
            self.draw()
        else:
            self._hover = False
            self._delete_items()


class GlassToggle(Region):
    """iOS 风格开关（Canvas 绘制，ACCENT 开 / 灰关）。"""

    def __init__(self, canvas: tk.Canvas, x: int, y: int,
                 w: int | None = None, h: int | None = None,
                 value: bool = False, command=None, *,
                 enabled: bool = True, visible: bool = True, tags=UI_TAGS):
        self.canvas = canvas
        self.x, self.y = int(x), int(y)
        self.w = int(w or theme.px(44))
        self.h = int(h or theme.px(24))
        self._value = bool(value)
        self._command = command
        self._enabled = bool(enabled)
        self.visible = bool(visible)
        self._hover = False
        self._tags = tuple(tags)
        self._ids: list[int] = []
        self.draw()

    def draw(self) -> None:
        self.delete()
        if not self.visible:
            return
        pad = theme.px(2)
        track_color = theme.ACCENT if self._value else theme.HOVER_CHIP
        if self._hover:
            track_color = theme.ACCENT_HOVER if self._value else theme.HOVER_CHIP_STRONG
        if not self._enabled:
            track_color = theme.BORDER_SOFT
        self._ids.append(theme.draw_round_rect(
            self.canvas, self.x, self.y, self.w, self.h, self.h / 2.0,
            fill=track_color, tags=self._tags))
        knob = self.h - 2 * pad
        if self._value:
            cx = self.x + self.w - self.h / 2.0
        else:
            cx = self.x + self.h / 2.0
        cy = self.y + self.h / 2.0
        knob_color = theme.WHITE if (self._value and self._enabled) else theme.SUBTEXT
        if not self._enabled:
            knob_color = theme.FAINT
        self._ids.append(self.canvas.create_oval(
            cx - knob / 2.0, cy - knob / 2.0, cx + knob / 2.0, cy + knob / 2.0,
            fill=knob_color, outline="", tags=self._tags))

    def delete(self) -> None:
        for item in self._ids:
            try:
                self.canvas.delete(item)
            except tk.TclError:
                pass
        self._ids = []

    # ---------- Region ----------
    def hit(self, x: int, y: int) -> bool:
        return (self.visible and self.x - theme.px(8) <= x <= self.x + self.w + theme.px(8)
                and self.y - theme.px(6) <= y <= self.y + self.h + theme.px(6))

    def set_hover(self, hover: bool) -> None:
        if not self.visible:
            return
        self._hover = bool(hover) and self._enabled
        self.draw()

    def invoke(self, x: int | None = None, y: int | None = None) -> None:
        if self._enabled and self.visible:
            self.set_value(not self._value, notify=True)

    # ---------- 外部 API ----------
    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._enabled = bool(value)
        self.draw()

    @property
    def value(self) -> bool:
        return self._value

    def set_value(self, value: bool, notify: bool = False) -> None:
        value = bool(value)
        changed = value != self._value
        self._value = value
        self.draw()
        if notify and changed and callable(self._command):
            self._command(value)

    def set_visible(self, visible: bool) -> None:
        self.visible = bool(visible)
        self.draw()


class SegmentedControl(Region):
    """分段选择控件（pill 选中态）。options: [(label, value), ...]"""

    def __init__(self, canvas: tk.Canvas, x: int, y: int, w: int, h: int,
                 options, value=None, command=None, *,
                 font_tuple=None, radius: int | None = None,
                 gap: int | None = None, enabled: bool = True,
                 visible: bool = True, tags=UI_TAGS):
        self.canvas = canvas
        self.x, self.y = int(x), int(y)
        self.w, self.h = int(w), int(h)
        self._options = [(str(label), val) for label, val in options]
        values = [val for _label, val in self._options]
        self._value = value if value in values else (values[0] if values else None)
        self._command = command
        self._font = font_tuple or theme.font(10.5, "medium")
        self._radius = theme.px(theme.RADIUS_BUTTON) if radius is None else int(radius)
        self._gap = theme.px(4) if gap is None else int(gap)
        self._enabled = bool(enabled)
        self.visible = bool(visible)
        self._hover = False
        self._tags = tuple(tags)
        self.draw()

    # ---------- 绘制 ----------
    def _pill_bounds(self, index: int) -> tuple[float, float, float, float]:
        pad = theme.px(3)
        count = max(1, len(self._options))
        total_gap = self._gap * (count - 1)
        pill_w = (self.w - 2 * pad - total_gap) / float(count)
        x = self.x + pad + index * (pill_w + self._gap)
        return x, self.y + pad, pill_w, self.h - 2 * pad

    def draw(self) -> None:
        self.delete()
        if not self.visible or not self._options:
            return
        self._ids: list[int] = []
        self._ids.append(theme.draw_round_rect(
            self.canvas, self.x, self.y, self.w, self.h,
            self._radius + theme.px(2), fill=theme.SEGMENT_TRACK, tags=self._tags))
        for index, (label, value) in enumerate(self._options):
            px, py, pw, ph = self._pill_bounds(index)
            selected = value == self._value
            if selected:
                self._ids.append(theme.draw_round_rect(
                    self.canvas, px, py, pw, ph, self._radius,
                    fill=theme.ACCENT if self._enabled else theme.BORDER_SOFT,
                    tags=self._tags))
            fg = theme.WHITE if selected else theme.SUBTEXT
            if not self._enabled:
                fg = theme.FAINT
            self._ids.append(theme.text(
                self.canvas, px + pw / 2.0, py + ph / 2.0, label,
                self._font, fg, anchor="center", tags=self._tags))

    def delete(self) -> None:
        for item in getattr(self, "_ids", []):
            try:
                self.canvas.delete(item)
            except tk.TclError:
                pass
        self._ids = []

    # ---------- Region ----------
    def hit(self, x: int, y: int) -> bool:
        return (self.visible and self.x <= x <= self.x + self.w
                and self.y <= y <= self.y + self.h)

    def set_hover(self, hover: bool) -> None:
        self._hover = bool(hover)

    def invoke(self, x: int | None = None, y: int | None = None) -> None:
        if not (self._enabled and self.visible):
            return
        if x is None or y is None:
            return
        pad = theme.px(3)
        for index, (_label, value) in enumerate(self._options):
            px, py, pw, ph = self._pill_bounds(index)
            if px - self._gap / 2.0 <= x <= px + pw + self._gap / 2.0 and \
                    self.y <= y <= self.y + self.h:
                if value != self._value:
                    self._value = value
                    self.draw()
                    if callable(self._command):
                        self._command(value)
                return
        del pad

    # ---------- 外部 API ----------
    @property
    def value(self):
        return self._value

    def set_value(self, value, notify: bool = False) -> None:
        values = [val for _label, val in self._options]
        if value not in values:
            return
        changed = value != self._value
        self._value = value
        self.draw()
        if notify and changed and callable(self._command):
            self._command(value)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self.draw()


class FieldPill:
    """圆角输入框：Canvas 画圆角底 + 无边框 Entry 叠加（支持 placeholder/密码）。"""

    def __init__(self, parent, canvas: tk.Canvas, x: int, y: int, w: int, h: int,
                 *, placeholder: str = "", show: str = "", font_tuple=None,
                 radius: int | None = None, tags=UI_TAGS):
        self.parent = parent
        self.canvas = canvas
        self.x, self.y = int(x), int(y)
        self.w, self.h = int(w), int(h)
        self._radius = theme.px(theme.RADIUS_PANEL) if radius is None else int(radius)
        self._placeholder = placeholder
        self._real_show = show or ""
        self._showing_placeholder = False
        self._tags = tuple(tags)
        self._border_id = None
        self._fill_id = None
        self._draw(theme.INPUT_BORDER)
        font_tuple = font_tuple or theme.font(11, "regular")
        self.entry = tk.Entry(
            parent, font=font_tuple, bg=theme.INPUT_BG, fg=theme.TEXT,
            insertbackground=theme.TEXT, insertwidth=max(1, theme.px(1)),
            relief="flat", bd=0, highlightthickness=0, show="",
            disabledbackground=theme.INPUT_BG, disabledforeground=theme.FAINT)
        pad_x = theme.px(10)
        self.entry.place(x=int(x + pad_x), y=int(y + theme.px(2)),
                         width=int(w - 2 * pad_x), height=int(h - theme.px(4)))
        self.entry.bind("<FocusIn>", self._on_focus_in)
        self.entry.bind("<FocusOut>", self._on_focus_out)
        self._apply_placeholder()

    def _draw(self, border_color: str) -> None:
        if self._border_id is not None:
            try:
                self.canvas.delete(self._border_id)
            except tk.TclError:
                pass
        if self._fill_id is not None:
            try:
                self.canvas.delete(self._fill_id)
            except tk.TclError:
                pass
        outer, inner = theme.draw_ring(
            self.canvas, self.x, self.y, self.w, self.h, self._radius,
            fill=theme.INPUT_BG, border=border_color, tags=self._tags)
        self._border_id = outer
        self._fill_id = inner

    # ---------- placeholder ----------
    def _apply_placeholder(self) -> None:
        if not self.entry.get() and self._placeholder:
            self._showing_placeholder = True
            self.entry.configure(fg=theme.FAINT, show="")
            self.entry.insert(0, self._placeholder)

    def _on_focus_in(self, _event=None) -> None:
        self._draw(theme.ACCENT)
        if self._showing_placeholder:
            self.entry.delete(0, "end")
            self._showing_placeholder = False
            self.entry.configure(fg=theme.TEXT, show=self._real_show)

    def _on_focus_out(self, _event=None) -> None:
        self._draw(theme.INPUT_BORDER)
        if not self.entry.get():
            self._apply_placeholder()

    # ---------- 外部 API ----------
    def get_value(self) -> str:
        if self._showing_placeholder:
            return ""
        return self.entry.get().strip()

    def set_value(self, value: str) -> None:
        self.entry.delete(0, "end")
        self._showing_placeholder = False
        self.entry.configure(fg=theme.TEXT, show=self._real_show)
        if value:
            self.entry.insert(0, value)
        else:
            self._apply_placeholder()

    def bind(self, sequence: str, func) -> None:
        self.entry.bind(sequence, func)

    def focus_set(self) -> None:
        self.entry.focus_set()

    def destroy(self) -> None:
        try:
            self.entry.destroy()
        except tk.TclError:
            pass


# ---------------------------------------------------------------- 交互分发
class CanvasUI:
    """单个 Canvas 上的悬停/点击/拖动分发器。

    - 单击：命中注册的 Region → 调用 ``invoke()``；点空白处交给 ``on_empty_press``
      （主窗/对话框用来拖动窗口）；
    - 拖动超过阈值后不再触发点击，改为调用 ``on_drag_move`` / ``on_drag_end``；
    - ``on_motion`` 用于主窗「悬停顶栏浮现按钮」等自定义逻辑。
    """

    def __init__(self, canvas: tk.Canvas, *,
                 on_empty_press=None, on_drag_move=None, on_drag_end=None,
                 on_wheel=None, on_right_click=None, on_motion=None,
                 on_release=None, on_click_empty=None):
        self.canvas = canvas
        self._regions: list[Region] = []
        self._hovered: Region | None = None
        self._pressed: Region | None = None
        self._press_root: tuple[int, int] | None = None
        self._moved = False
        self._dragging = False
        self._on_empty_press = on_empty_press
        self.suppress_hover = False     # 截图时置 True，冻结静态视觉
        self._on_drag_move = on_drag_move
        self._on_drag_end = on_drag_end
        self._on_wheel = on_wheel
        self._on_right_click = on_right_click
        self._on_motion = on_motion
        self._on_release = on_release
        self._on_click_empty = on_click_empty
        canvas.bind("<Motion>", self._handle_motion, add="+")
        canvas.bind("<Leave>", self._handle_leave, add="+")
        canvas.bind("<ButtonPress-1>", self._handle_press, add="+")
        canvas.bind("<B1-Motion>", self._handle_motion_b1, add="+")
        canvas.bind("<ButtonRelease-1>", self._handle_release, add="+")
        if on_wheel is not None:
            canvas.bind("<MouseWheel>", on_wheel, add="+")
        if on_right_click is not None:
            canvas.bind("<Button-3>", on_right_click, add="+")

    # ---------- 注册 ----------
    def add(self, region: Region) -> None:
        self._regions.append(region)

    def remove(self, region: Region) -> None:
        try:
            self._regions.remove(region)
        except ValueError:
            pass
        if self._hovered is region:
            self._hovered = None

    def clear(self) -> None:
        self._regions = []
        self._hovered = None
        self._pressed = None
        self._press_root = None
        self._moved = False
        self._dragging = False
        try:
            self.canvas.configure(cursor="")
        except tk.TclError:
            pass

    # ---------- 命中 ----------
    def region_at(self, x: int, y: int) -> Region | None:
        for region in reversed(self._regions):
            try:
                if region.visible and region.hit(x, y):
                    return region
            except Exception:
                continue
        return None

    def set_hover(self, region: Region | None) -> None:
        if region is self._hovered:
            return
        if self._hovered is not None:
            try:
                self._hovered.set_hover(False)
            except Exception:
                pass
        self._hovered = region
        if region is not None:
            try:
                region.set_hover(True)
            except Exception:
                pass
        try:
            self.canvas.configure(cursor=region.cursor if region is not None else "")
        except tk.TclError:
            pass

    # ---------- 事件 ----------
    def _handle_motion(self, event) -> None:
        if self.suppress_hover:
            return
        if self._pressed is not None and self._moved:
            return
        if self._on_motion is not None:
            try:
                self._on_motion(event)
            except Exception:
                pass
        self.set_hover(self.region_at(event.x, event.y))

    def _handle_leave(self, _event) -> None:
        if self.suppress_hover:
            return
        self.set_hover(None)

    def _handle_press(self, event) -> None:
        region = self.region_at(event.x, event.y)
        self._pressed = region
        self._press_root = (event.x_root, event.y_root)
        self._moved = False
        self._dragging = False
        if region is None and self._on_empty_press is not None:
            try:
                self._on_empty_press(event)
            except Exception:
                pass

    def _handle_motion_b1(self, event) -> None:
        if self._press_root is None:
            return
        dx = abs(event.x_root - self._press_root[0])
        dy = abs(event.y_root - self._press_root[1])
        if not self._moved and (dx + dy) > theme.px(4):
            self._moved = True
            self._dragging = self._on_drag_move is not None
        if self._dragging and self._on_drag_move is not None:
            try:
                self._on_drag_move(event)
            except Exception:
                pass

    def _handle_release(self, event) -> None:
        moved = self._moved
        region = self._pressed
        self._pressed = None
        self._press_root = None
        self._moved = False
        was_dragging = self._dragging
        self._dragging = False
        if moved and was_dragging and self._on_drag_end is not None:
            try:
                self._on_drag_end(event)
            except Exception:
                pass
        elif not moved and region is not None:
            try:
                region.invoke(event.x, event.y)
            except Exception:
                pass
        elif not moved and region is None and self._on_click_empty is not None:
            try:
                self._on_click_empty(event)
            except Exception:
                pass
        if self._on_release is not None:
            try:
                self._on_release(event)
            except Exception:
                pass
        if moved:
            self.set_hover(self.region_at(event.x, event.y))
