# -*- coding: utf-8 -*-
"""主窗 CountdownApp：macOS 风格「壁纸毛玻璃」桌面小组件（380×560 / 迷你 380×96）。

视觉：``ui.backdrop.GlassBackdrop`` 铺壁纸磨砂玻璃卡片，内容全部用 Canvas
绘制（Label/Frame 会遮住玻璃），字体 MiSans，倒计时用 FixedText 等宽数字。
功能与线程模型沿用第一阶段：后台线程扫描 + 主线程队列回调、每秒 tick、
自动刷新、位置记忆、迷你模式、右键菜单、点击打开作业、关闭清理。
"""
from __future__ import annotations

import os
import queue
import sys
import threading
import tkinter as tk
import webbrowser
from core.models import (
    APP_NAME,
    APP_VERSION,
    DEFAULT_SETTINGS,
    ScanProgress,
    ScanResult,
    format_countdown,
    format_deadline,
    format_overdue,
    format_scanned_at,
    now_cn,
)
from ui import backdrop, deskwin, glassui, theme
from ui import tray as tray_mod
from ui.fonts import FixedText

# ---------------------------------------------------------------- 布局常量（96dpi 逻辑像素）
WINDOW_W = 380
WINDOW_H = 560
MINI_W = 380
MINI_H = 96

PAD_X = 24
CONTENT_R = WINDOW_W - PAD_X          # 356
HEADER_H = 50
BANNER_Y = 52
BANNER_H = 26
TOP_BTN_SIZE = 28
TOP_BTN_GAP = 6
TOP_BTN_Y = 8
ROW_H = 60
LIST_BOTTOM = 508
PROGRESS_Y = 509
FOOTER_DIVIDER = 516
FOOTER_TEXT_Y = 526

_WEEKDAYS = ("一", "二", "三", "四", "五", "六", "日")

# 列表滚动参数
WHEEL_STEP_PX = 72          # 滚轮一格约 72px（≈1.2 行）
SCROLL_ANIM_MS = 15         # 平滑滚动帧间隔
SCROLL_EASE = 0.45          # 每帧逼近比例
DEMOTE_INTERVAL_MS = 2000   # 桌面层兜底沉底周期
ENSURE_SCREEN_EVERY = 3     # 每 N 次 tick 检查一次窗口完整可见


def _date_text(now=None) -> str:
    now = now or now_cn()
    return f"{now.month}月{now.day}日 · 周{_WEEKDAYS[now.weekday()]}"


def _human_left(seconds: float) -> str:
    """剩余时长的中文短文案：'1 天' / '3 小时' / '12 分钟'。"""
    total = max(0, int(seconds))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days > 0:
        return f"{days} 天"
    if hours > 0:
        return f"{hours} 小时"
    return f"{max(1, minutes)} 分钟"


def _short_deadline(dt) -> str:
    if dt is None:
        return ""
    return f"{dt.month:02d}-{dt.day:02d} {dt.hour:02d}:{dt.minute:02d}"


def _mini_countdown_state(assignment, now):
    """迷你模式：大号倒计时（未来 18pt / 过期与未知 15pt），右侧对齐。"""
    left = assignment.seconds_left(now)
    if left is None:
        return ("截止未知", theme.URGENCY_COLORS["unknown"],
                theme.font(15, "semibold"))
    color = theme.URGENCY_COLORS.get(assignment.urgency(now),
                                     theme.URGENCY_COLORS["unknown"])
    if left <= 0:
        return (format_overdue(assignment.deadline, now), color,
                theme.font(15, "semibold"))
    return (format_countdown(left), color, theme.font(18, "semibold"))


def _countdown_state(assignment, now, big: bool):
    """返回 (文本, 颜色, 字体)；big=True 用 Hero 字号，否则列表行字号。"""
    left = assignment.seconds_left(now)
    if left is None:
        return ("截止未知", theme.URGENCY_COLORS["unknown"],
                theme.font(24 if big else 16, "semibold"))
    urgency = assignment.urgency(now)
    color = theme.URGENCY_COLORS.get(urgency, theme.URGENCY_COLORS["unknown"])
    if left <= 0:
        if big:
            return (format_overdue(assignment.deadline, now), color,
                    theme.font(24, "demibold"))
        return ("已截止", color, theme.font(16, "semibold"))
    if big:
        return (format_countdown(left), color, theme.font(34, "demibold"))
    return (format_countdown(left), color, theme.font(16, "semibold"))


class CountdownApp:
    """桌面常驻倒计时玻璃小组件。"""

    def __init__(self, root, controller, *, controller_factory=None,
                 core_ready: bool = True, start_mini: bool = False,
                 allow_auto_settings: bool = True, force_solid: bool = False,
                 screenshot_mode: bool = False):
        self.root = root
        self.controller = controller
        self._controller_factory = controller_factory
        self.core_ready = bool(core_ready)
        self._allow_auto_settings = bool(allow_auto_settings)
        self._mini = bool(start_mini)
        self._screenshot_mode = bool(screenshot_mode)

        self.settings = dict(DEFAULT_SETTINGS)
        try:
            self.settings.update(dict(getattr(controller, "settings", None) or {}))
        except Exception:
            pass
        if force_solid:
            self.settings["glass_effect"] = False
        self._glass_enabled = bool(self.settings.get("glass_effect", True))

        self._result: ScanResult | None = None
        self._progress: ScanProgress | None = None
        self._scanning = False
        self._cancelled = threading.Event()
        self._closing = False
        self._gen = 0
        self._tick_id = None
        self._auto_id = None
        self._initial_id = None
        self._pump_id = None
        self._ui_queue: queue.Queue = queue.Queue()
        self._settings_dialog = None
        self._consent_dialog = None

        self._canvas = None
        self._glass = None
        self._ui = None
        self._fonts = self._make_fonts()
        self._top_buttons: list[glassui.GlassButton] = []
        self._top_visible = False
        self._date_item = None
        self._hero_ref = None
        self._rows_all: list = []
        self._empty_button = None
        self._progress_items: list[int] = []
        self._fixed_texts: list[FixedText] = []
        self._layout: dict = {}
        self._pressed = False
        self._suppress_hover = False
        self._drag_offset = None
        self._drag_origin = None
        self._drag_moved = False
        self._report_broken = "" if self.core_ready else "核心模块未就绪"

        # 窗口层级（桌面层 / 置顶）
        self._layer_mode = self._resolve_layer_mode()
        self._layer_lock = None
        self._demote_id = None
        self._ensure_counter = 0

        # 系统托盘
        self._tray = None
        self._hidden_to_tray = False
        self._show_request_path = None

        # 列表滚动子 Canvas（像素级平滑滚动）
        self._list_canvas = None
        self._list_bg_item = None
        self._list_photo = None
        self._list_row_refs: list[dict] = []
        self._list_view_h = 0
        self._list_content_h = 0
        self._list_scroll = 0.0
        self._list_target = 0.0
        self._list_anim_id = None
        self._list_hover = -1
        self._list_thumb_ids: list[int] = []

        self._setup_window()
        self._apply_geometry()
        self._build_surface()
        self._render()
        self._init_layer_lock()
        self._apply_layer_mode()
        self._load_initial()
        self._start_ui_pump()
        self._init_tray()
        self._demote()
        self._schedule_demote()
        try:
            self.root.update_idletasks()
            theme.fade_in(self.root, 150)
        except tk.TclError:
            pass

    # ============================================================ 基础
    def _make_fonts(self) -> dict:
        return {
            "title": theme.font(15, "semibold"),
            "date": theme.font(9, "regular"),
            "icon": theme.font(13, "regular"),
            "hero_label": theme.font(8, "regular"),
            "hero_course": theme.font(9, "regular"),
            "hero_title": theme.font(14, "demibold"),
            "hero_deadline": theme.font(9, "regular"),
            "row_title": theme.font(11, "medium"),
            "row_sub": theme.font(8, "regular"),
            "footer": theme.font(8, "regular"),
            "banner": theme.font(8.5, "regular"),
            "empty_title": theme.font(15, "semibold"),
            "empty_sub": theme.font(9, "regular"),
            "button": theme.font(11, "medium"),
            "mini_label": theme.font(8, "regular"),
            "mini_title": theme.font(11, "medium"),
            "mini_meta": theme.font(8, "regular"),
        }

    def _setup_window(self) -> None:
        root = self.root
        try:
            root.overrideredirect(True)
        except tk.TclError:
            pass
        try:
            root.attributes("-transparentcolor", theme.MAGIC_BG)
        except tk.TclError:
            pass
        try:
            root.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        root.configure(bg=theme.MAGIC_BG)
        try:
            root.wm_title(f"{APP_NAME} {APP_VERSION}")
        except tk.TclError:
            pass
        try:
            root.attributes("-topmost", False)
        except tk.TclError:
            pass
        root.update_idletasks()

    # ------------------------------------------------------------ 窗口层级
    def _resolve_layer_mode(self) -> str:
        """读取窗口层级：desktop（默认，永远在最低层）/ topmost（浮动置顶）。"""
        mode = str(self.settings.get("layer_mode") or "").strip().lower()
        if mode in ("desktop", "topmost"):
            return mode
        # 兼容旧字段
        return "topmost" if self.settings.get("always_on_top") else "desktop"

    def _init_layer_lock(self) -> None:
        if deskwin is None or self._layer_lock is not None:
            return
        try:
            self.root.update_idletasks()
            self._layer_lock = deskwin.DesktopLayerLock(
                self.root, enable=False, no_activate=False)
        except Exception:
            self._layer_lock = None

    def _apply_layer_mode(self) -> None:
        """应用窗口层级：桌面层锁定 / 置顶浮动。"""
        screenshot = self._screenshot_mode
        topmost = True if screenshot else (self._layer_mode == "topmost")
        try:
            self.root.attributes("-topmost", bool(topmost))
        except tk.TclError:
            pass
        lock = self._layer_lock
        if lock is not None:
            try:
                if topmost:
                    if lock.enabled:
                        lock.disable()
                else:
                    if not lock.enabled:
                        lock.enable()
                    lock.demote()
            except Exception:
                pass
        self.settings["layer_mode"] = (
            "topmost" if topmost and not screenshot else self._layer_mode)
        if not topmost:
            self._demote()

    def _demote(self) -> None:
        """兜底：把主窗放回最底层（不移动/不激活）。"""
        if self._screenshot_mode:
            return
        lock = self._layer_lock
        if lock is not None and lock.enabled and self._layer_mode == "desktop":
            try:
                lock.demote()
            except Exception:
                pass

    def _schedule_demote(self) -> None:
        if self._closing or self._screenshot_mode:
            return
        if self._layer_mode != "desktop":
            return
        if self._demote_id is not None:
            return
        try:
            self._demote_id = self.root.after(DEMOTE_INTERVAL_MS, self._demote_tick)
        except tk.TclError:
            self._demote_id = None

    def _demote_tick(self) -> None:
        self._demote_id = None
        if self._closing:
            return
        self._demote()
        self._schedule_demote()

    def _cancel_demote(self) -> None:
        if self._demote_id is not None:
            try:
                self.root.after_cancel(self._demote_id)
            except tk.TclError:
                pass
            self._demote_id = None

    def prepare_screenshot_layer(self) -> None:
        """截图模式：临时解除桌面层锁定并置顶，保证壁纸舞台不遮住窗口。"""
        self._screenshot_mode = True
        self._cancel_demote()
        lock = self._layer_lock
        if lock is not None:
            try:
                lock.disable()
            except Exception:
                pass
        try:
            self.root.attributes("-topmost", True)
        except tk.TclError:
            pass

    # ------------------------------------------------------------ 位置
    def _window_size(self) -> tuple[int, int]:
        if self._mini:
            return theme.px(MINI_W), theme.px(MINI_H)
        return theme.px(WINDOW_W), theme.px(WINDOW_H)

    def _clamp_xy(self, x, y, w: int, h: int) -> tuple[int, int]:
        """把窗口左上角收进主屏工作区（窗口必须完整可见）。"""
        if deskwin is None:
            return int(x), int(y)
        try:
            return deskwin.clamp_position(x, y, w, h)
        except Exception:
            return int(x), int(y)

    def _apply_geometry(self, keep_position: bool = False) -> None:
        w, h = self._window_size()
        x = y = None
        if keep_position:
            try:
                x, y = self.root.winfo_x(), self.root.winfo_y()
            except tk.TclError:
                x = y = None
        else:
            x = self.settings.get("window_x")
            y = self.settings.get("window_y")
        if x is None or y is None:
            screen_w = self.root.winfo_screenwidth()
            screen_h = self.root.winfo_screenheight()
            x = max(0, screen_w - w - theme.px(56))
            y = max(theme.px(32), screen_h - h - theme.px(120))
        try:
            x, y = int(x), int(y)
        except (TypeError, ValueError):
            x, y = theme.px(40), theme.px(40)
        x, y = self._clamp_xy(x, y, w, h)
        self.root.geometry(f"{w}x{h}+{int(x)}+{int(y)}")
        # 持久化（钳制后的合法位置）
        if self.settings.get("window_x") != x or self.settings.get("window_y") != y:
            self.settings["window_x"] = x
            self.settings["window_y"] = y
            self._try_save_settings({"window_x": x, "window_y": y})
        self._demote()

    def _save_position(self) -> None:
        try:
            x, y = int(self.root.winfo_x()), int(self.root.winfo_y())
            w, h = self._window_size()
            x, y = self._clamp_xy(x, y, w, h)
        except tk.TclError:
            return
        if (x, y) != (self.root.winfo_x(), self.root.winfo_y()):
            try:
                self.root.geometry(f"+{x}+{y}")
            except tk.TclError:
                pass
        self.settings["window_x"] = x
        self.settings["window_y"] = y
        self._try_save_settings({"window_x": x, "window_y": y})

    def _ensure_on_screen(self) -> None:
        """低频检查：窗口真的跑出屏幕时才钳回（显示器/分辨率变化）。

        注意这里用「整屏边界」而不是工作区：Windows 某些瞬时状态（全屏应用、
        任务栏动画等）会让 SPI_GETWORKAREA 短暂返回异常小的区域，如果按工作区
        每 3 秒钳一次，会把小组件莫名挪到屏幕中间/顶部。只有明确出屏才处理。
        """
        if self._closing or self._drag_offset is not None:
            return
        try:
            x, y = int(self.root.winfo_x()), int(self.root.winfo_y())
            w, h = self._window_size()
            screen_w = int(self.root.winfo_screenwidth())
            screen_h = int(self.root.winfo_screenheight())
        except tk.TclError:
            return
        if x >= 0 and y >= 0 and x + w <= screen_w and y + h <= screen_h:
            return
        new_x, new_y = self._clamp_xy(x, y, w, h)
        if (new_x, new_y) == (x, y):
            return
        try:
            self.root.geometry(f"+{int(new_x)}+{int(new_y)}")
        except tk.TclError:
            return
        self.settings["window_x"] = new_x
        self.settings["window_y"] = new_y
        self._try_save_settings({"window_x": new_x, "window_y": new_y})
        if self._glass is not None:
            self._glass.schedule_refresh(60)

    def _try_save_settings(self, changes: dict) -> None:
        try:
            saved = self.controller.save_settings(dict(changes))
            if isinstance(saved, dict):
                self.settings.update(saved)
        except Exception:
            pass

    # ------------------------------------------------------------ 玻璃表面
    def _build_surface(self) -> None:
        w, h = self._window_size()
        canvas = tk.Canvas(self.root, width=w, height=h, bg=theme.MAGIC_BG,
                           bd=0, highlightthickness=0, takefocus=0)
        canvas.place(x=0, y=0, width=w, height=h)
        self._canvas = canvas
        self._glass = backdrop.GlassBackdrop(
            self.root, canvas, radius_px=theme.px(theme.RADIUS_WINDOW),
            solid_mode=not self._glass_enabled)
        try:
            self.root.update_idletasks()
            self._glass.refresh(force=True)
        except tk.TclError:
            pass
        self._glass.bind_move()
        self._glass.on_refresh = self._on_glass_refreshed
        self._ui = glassui.CanvasUI(
            canvas,
            on_empty_press=self._on_press_empty,
            on_drag_move=self._on_drag_move,
            on_drag_end=self._on_drag_end,
            on_right_click=None,
            on_motion=self._on_pointer_motion,
            on_click_empty=self._restore_from_mini if self._mini else None,
        )
        # 滚轮/右键在窗口任意位置生效（事件冒泡到 toplevel，事件只触发一次）
        try:
            self.root.bind("<MouseWheel>", self._on_wheel, add="+")
            self.root.bind("<Button-3>", self._show_menu, add="+")
        except tk.TclError:
            pass

    def _on_glass_refreshed(self, _glass=None) -> None:
        """玻璃重绘后同步列表子 Canvas 的裁剪背景。"""
        try:
            self._update_list_bg()
        except Exception:
            pass

    def _rebuild_surface(self) -> None:
        """重建 Canvas + 玻璃（迷你/常规切换、玻璃开关后调用）。"""
        if self._ui is not None:
            self._ui.clear()
        if self._glass is not None:
            try:
                self._glass.destroy()
            except Exception:
                pass
            self._glass = None
        if self._canvas is not None:
            try:
                self._canvas.destroy()
            except tk.TclError:
                pass
            self._canvas = None
        self._top_buttons = []
        self._top_visible = False
        self._empty_button = None
        self._hero_ref = None
        self._fixed_texts = []
        self._progress_items = []
        self._destroy_list_canvas()
        self._build_surface()
        self._render()
        self._demote()

    # ============================================================ 数据
    def _pending_assignments(self) -> list:
        if self._result is None:
            return []
        try:
            ordered = list(self._result.sorted_assignments())
        except Exception:
            ordered = list(self._result.assignments or [])
        return [item for item in ordered if getattr(item, "pending", True)]

    def _hero_assignment(self):
        assignments = self._pending_assignments()
        if not assignments:
            return None
        now = now_cn()
        for assignment in assignments:
            if assignment.deadline is None:
                continue
            left = assignment.seconds_left(now)
            if left is not None and left > 0:
                return assignment
        for assignment in assignments:
            if assignment.deadline is not None:
                return assignment
        return assignments[0]

    def _rows_assignments(self) -> list:
        assignments = self._pending_assignments()
        if len(assignments) <= 1:
            return []
        return assignments[1:]

    def _banner_text(self) -> str:
        result = self._result
        if result is None:
            return ""
        errors = list(result.errors or [])
        message = (result.message or "").strip()
        parts = []
        if errors:
            extra = f" 等 {len(errors)} 门" if len(errors) > 1 else ""
            parts.append(f"{errors[0]} 拉取失败{extra}")
        if message:
            parts.append(message)
        if not parts:
            return ""
        return "⚠ " + " · ".join(parts)

    def _empty_kind(self) -> str | None:
        if not self.core_ready:
            return "broken"
        if self._result is None:
            return "scanning" if self._scanning else "loading"
        if self._result.need_login:
            return "login"
        if not self._pending_assignments():
            return "empty"
        return None

    # ============================================================ 渲染
    def _render(self) -> None:
        if self._closing or self._canvas is None:
            return
        self._destroy_list_canvas()
        self._ui.clear()
        self._canvas.delete("ui")
        self._fixed_texts = []
        self._hero_ref = None
        self._hero_deadline_id = None
        self._empty_button = None
        self._progress_items = []
        self._top_buttons = []
        self._date_item = None
        self._top_visible = False
        if self._mini:
            self._render_mini()
            return
        self._layout = self._compute_layout()
        self._render_header()
        self._render_body()
        self._render_footer()
        self._render_progress()

    # ------------------------------------------------------------ 布局
    def _compute_layout(self) -> dict:
        L = theme.px
        f = self._fonts
        now = now_cn()
        banner = self._banner_text()
        hero = self._hero_assignment()
        empty = self._empty_kind()
        layout = {"banner": banner, "hero": hero, "empty": empty}
        layout["header_divider"] = L(48)
        layout["footer_divider"] = L(FOOTER_DIVIDER)
        layout["footer_text"] = L(FOOTER_TEXT_Y)
        layout["list_bottom"] = L(LIST_BOTTOM)
        banner_h = L(BANNER_H) if banner else 0
        layout["banner_h"] = banner_h
        layout["hero_top"] = L(56) + (banner_h + L(8) if banner else 0)
        if empty is not None:
            layout["rows_visible"] = 0
            return layout
        hero_top = layout["hero_top"]
        if hero is None:
            layout["rows_visible"] = 0
            return layout
        f14 = f["hero_title"]
        title_lines = theme.split_lines(hero.title or "（无标题）", f14,
                                        L(CONTENT_R - PAD_X), 2) or ["（无标题）"]
        layout["title_lines"] = title_lines
        title_top = hero_top + L(34)
        layout["title_top"] = title_top
        layout["title_lh"] = theme.line_height(f14)
        text, color, count_font = _countdown_state(hero, now, big=True)
        layout["count_top"] = title_top + len(title_lines) * layout["title_lh"] + L(2)
        layout["count_font"] = count_font
        layout["count_lh"] = theme.line_height(count_font)
        layout["count_text"] = text
        layout["count_color"] = color
        layout["deadline_y"] = layout["count_top"] + layout["count_lh"] + L(2)
        layout["hero_divider"] = layout["deadline_y"] + theme.line_height(f["hero_deadline"]) + L(6)
        layout["list_top"] = layout["hero_divider"] + L(5)
        rows = self._rows_assignments()
        self._rows_all = rows
        row_h = L(ROW_H)
        view_h = max(0, layout["list_bottom"] - layout["list_top"])
        content_h = len(rows) * row_h
        max_scroll = max(0, content_h - view_h)
        self._list_scroll = max(0.0, min(float(self._list_scroll), float(max_scroll)))
        self._list_target = self._list_scroll
        layout["row_h"] = row_h
        layout["list_view_h"] = view_h
        layout["list_content_h"] = content_h
        layout["max_scroll"] = max_scroll
        return layout

    # ------------------------------------------------------------ 顶栏
    def _render_header(self) -> None:
        canvas = self._canvas
        L = theme.px
        theme.text(canvas, L(PAD_X), L(11), APP_NAME, self._fonts["title"],
                   theme.TEXT)
        self._date_item = theme.text(canvas, L(CONTENT_R), L(17), _date_text(),
                                     self._fonts["date"], theme.DIM, anchor="ne")
        specs = (
            ("⟳", lambda: self.start_scan(manual=True)),
            ("⚙", self.open_settings),
            ("▾", self.hide_to_tray),
            ("▢", lambda: self.toggle_mini(True)),
            ("✕", self.close),
        )
        total = len(specs) * TOP_BTN_SIZE + (len(specs) - 1) * TOP_BTN_GAP
        x0 = CONTENT_R - total
        for index, (glyph, command) in enumerate(specs):
            button = glassui.GlassButton(
                canvas, L(x0 + index * (TOP_BTN_SIZE + TOP_BTN_GAP)), L(TOP_BTN_Y),
                L(TOP_BTN_SIZE), L(TOP_BTN_SIZE), glyph, command,
                font_tuple=self._fonts["icon"], radius=L(8), variant="icon",
                visible=False)
            self._top_buttons.append(button)
            self._ui.add(button)
        canvas.create_line(L(PAD_X), L(48), L(CONTENT_R), L(48),
                           fill=theme.BORDER, tags=("ui",))
        self._set_top_buttons_visible(False)

    def _set_top_buttons_visible(self, visible: bool) -> None:
        if self._mini or not self._top_buttons:
            return
        if visible == self._top_visible:
            return
        self._top_visible = visible
        for button in self._top_buttons:
            button.set_visible(visible)
        if self._date_item is not None:
            try:
                self._canvas.itemconfigure(self._date_item,
                                           state="hidden" if visible else "normal")
            except tk.TclError:
                pass

    # ------------------------------------------------------------ 主体
    def _render_body(self) -> None:
        layout = self._layout
        canvas = self._canvas
        L = theme.px
        banner = layout.get("banner") or ""
        if banner:
            theme.draw_round_rect(canvas, L(PAD_X), L(BANNER_Y),
                                  L(CONTENT_R - PAD_X), L(BANNER_H), L(8),
                                  fill=theme.WARN_BG, tags=("ui",))
            theme.text(canvas, L(PAD_X + 12), L(BANNER_Y + BANNER_H / 2.0),
                       theme.ellipsize(banner, self._fonts["banner"],
                                       L(CONTENT_R - PAD_X - 24)),
                       self._fonts["banner"], theme.WARN_TEXT, anchor="w")
        empty = layout.get("empty")
        if empty is not None:
            self._render_empty(empty)
            return
        hero = layout.get("hero")
        if hero is None:
            return
        now = now_cn()
        hero_top = layout["hero_top"]
        theme.text(canvas, L(PAD_X), hero_top, "最  近  截  止",
                   self._fonts["hero_label"], theme.DIM)
        theme.text(canvas, L(PAD_X), hero_top + L(16),
                   theme.ellipsize(hero.course or "未知课程",
                                   self._fonts["hero_course"],
                                   L(CONTENT_R - PAD_X)),
                   self._fonts["hero_course"], theme.DIM)
        title_font = self._fonts["hero_title"]
        for index, line in enumerate(layout["title_lines"]):
            theme.text(canvas, L(PAD_X),
                       layout["title_top"] + index * layout["title_lh"],
                       line, title_font, theme.TEXT)
        # Hero 大倒计时
        text = layout["count_text"]
        color = layout["count_color"]
        font_tuple = layout["count_font"]
        count_top = layout["count_top"]
        if text != "截止未知" and not text.startswith("已截止"):
            fixed = FixedText(canvas, L(PAD_X), count_top, text, font_tuple,
                              color, anchor="nw", tags=("ui", "hero"))
            self._fixed_texts.append(fixed)
            self._hero_ref = {"fixed": fixed, "text_id": None,
                              "color": color, "text": text, "font": font_tuple}
        else:
            item = theme.text(canvas, L(PAD_X), count_top, text, font_tuple,
                              color, anchor="nw")
            self._hero_ref = {"fixed": None, "text_id": item,
                              "color": color, "text": text, "font": font_tuple}
        # Hero 截止时间行
        self._hero_deadline_id = theme.text(
            canvas, L(PAD_X), layout["deadline_y"],
            self._hero_deadline_text(hero, now),
            self._fonts["hero_deadline"], theme.DIM)
        canvas.create_line(L(PAD_X), layout["hero_divider"], L(CONTENT_R),
                           layout["hero_divider"], fill=theme.BORDER,
                           tags=("ui",))
        self._render_list()

    def _hero_deadline_text(self, hero, now) -> str:
        left = hero.seconds_left(now)
        if left is None:
            return "截止时间未知"
        if left <= 0:
            return f"{format_deadline(hero.deadline)} · 已截止"
        return f"{format_deadline(hero.deadline)} · 还剩 {_human_left(left)}"

    # ------------------------------------------------------------ 滚动列表（子 Canvas）
    def _destroy_list_canvas(self) -> None:
        self._cancel_list_anim()
        canvas = self._list_canvas
        self._list_canvas = None
        self._list_bg_item = None
        self._list_photo = None
        self._list_row_refs = []
        self._list_thumb_ids = []
        self._list_hover = -1
        self._list_view_h = 0
        self._list_content_h = 0
        if canvas is not None:
            try:
                canvas.destroy()
            except tk.TclError:
                pass

    def _render_list(self) -> None:
        """在 hero 与 footer 之间创建独立可滚动的列表子 Canvas。"""
        self._destroy_list_canvas()
        layout = self._layout
        rows = self._rows_all
        if not layout or not rows:
            return
        top = int(layout.get("list_top") or 0)
        view_h = int(layout.get("list_view_h") or 0)
        if view_h <= theme.px(10):
            return
        width = theme.px(WINDOW_W)
        canvas = tk.Canvas(self._canvas, width=width, height=view_h,
                           bg="#20242E", bd=0, highlightthickness=0, takefocus=0)
        canvas.place(x=0, y=top, width=width, height=view_h)
        self._list_canvas = canvas
        self._list_view_h = view_h
        content_h = max(1, int(layout.get("list_content_h") or 0))
        self._list_content_h = content_h
        try:
            canvas.configure(scrollregion=(0, 0, width, content_h))
        except tk.TclError:
            pass
        self._update_list_bg()
        self._draw_list_rows(now_cn())
        max_scroll = float(layout.get("max_scroll") or 0)
        self._list_scroll = max(0.0, min(float(self._list_scroll), max_scroll))
        self._list_target = self._list_scroll
        self._set_list_view(self._list_scroll, force=True)
        canvas.bind("<Motion>", self._on_list_motion, add="+")
        canvas.bind("<Leave>", self._on_list_leave, add="+")
        canvas.bind("<Button-1>", self._on_list_click, add="+")

    def _update_list_bg(self) -> None:
        """用玻璃卡片的对应区域裁剪图作为列表视口背景（避免颜色键打洞）。"""
        canvas = self._list_canvas
        if canvas is None:
            return
        try:
            width = int(canvas.winfo_width()) or theme.px(WINDOW_W)
        except tk.TclError:
            width = theme.px(WINDOW_W)
        layout = self._layout or {}
        top = int(layout.get("list_top") or 0)
        view_h = self._list_view_h
        image = self._glass.card_image() if self._glass is not None else None
        if image is None or view_h <= 0:
            try:
                canvas.configure(bg="#20242E")
            except tk.TclError:
                pass
            return
        try:
            right = min(int(image.width), max(1, width))
            bottom = min(int(image.height), top + view_h)
            crop = image.crop((0, top, right, bottom))
            photo = backdrop.image_to_photo(crop)
        except Exception:
            photo = None
        if photo is None:
            return
        self._list_photo = photo
        if self._list_bg_item is not None:
            try:
                canvas.delete(self._list_bg_item)
            except tk.TclError:
                pass
        self._list_bg_item = canvas.create_image(0, 0, anchor="nw", image=photo,
                                                 tags=("listbg",))
        try:
            canvas.tag_lower("listbg")
        except tk.TclError:
            pass
        self._position_list_bg()

    def _position_list_bg(self, view_top=None) -> None:
        canvas = self._list_canvas
        if canvas is None or self._list_bg_item is None:
            return
        if view_top is None:
            try:
                view_top = canvas.canvasy(0)
            except tk.TclError:
                view_top = 0
        try:
            canvas.coords(self._list_bg_item, 0, float(view_top))
        except tk.TclError:
            pass

    def _draw_list_rows(self, now) -> None:
        canvas = self._list_canvas
        layout = self._layout
        if canvas is None or not layout:
            return
        L = theme.px
        row_h = int(layout.get("row_h") or L(ROW_H))
        right = L(CONTENT_R)
        count_area = L(150)
        title_x = L(PAD_X)
        title_max = L(CONTENT_R - PAD_X) - count_area - L(16)
        count_right = right
        tags = ("row",)
        refs_list: list[dict] = []
        for index, assignment in enumerate(self._rows_all):
            top = index * row_h
            text, color, font_tuple = _countdown_state(assignment, now, big=False)
            title = theme.ellipsize(
                f"{assignment.course or '未知课程'} · {assignment.title or '（无标题）'}",
                self._fonts["row_title"], title_max)
            title_y = top + L(30)
            title_id = theme.text(canvas, title_x, title_y - L(6), title,
                                  self._fonts["row_title"], theme.TEXT, anchor="w",
                                  tags=tags)
            arrow_id = theme.text(canvas, right - count_area - L(8), title_y - L(6),
                                  "↗", self._fonts["row_sub"], theme.SUBTEXT,
                                  anchor="e", tags=tags)
            canvas.itemconfigure(arrow_id, state="hidden")
            count_top = top + L(8)
            if text.startswith("已截止") or text == "截止未知":
                test_id = theme.text(canvas, count_right, count_top, text,
                                     font_tuple, color, anchor="ne", tags=tags)
                count_ref = {"fixed": None, "text_id": test_id,
                             "color": color, "text": text,
                             "kind": "unknown" if text == "截止未知" else "ended"}
            else:
                fixed = FixedText(canvas, 0, 0, text, font_tuple, color,
                                  anchor="nw", tags=tags)
                fixed.set(text)
                fixed.move(int(count_right - fixed.width - L(2)), int(count_top))
                self._fixed_texts.append(fixed)
                count_ref = {"fixed": fixed, "text_id": None,
                             "color": color, "text": text, "kind": "count"}
            left_seconds = assignment.seconds_left(now)
            if left_seconds is not None and left_seconds <= 0:
                sub = format_overdue(assignment.deadline, now).replace("已截止 · ", "")
            elif assignment.deadline is None:
                sub = "无截止时间"
            else:
                sub = _short_deadline(assignment.deadline)
            theme.text(canvas, count_right, top + L(40), sub,
                       self._fonts["row_sub"], theme.MUTED, anchor="ne", tags=tags)
            if index < len(self._rows_all) - 1:
                line_y = top + row_h
                canvas.create_line(L(PAD_X), line_y, L(CONTENT_R), line_y,
                                   fill=theme.BORDER_SOFT, tags=tags)
            refs_list.append({"assignment": assignment, "title_id": title_id,
                              "arrow_id": arrow_id, "count": count_ref,
                              "index": index})
        self._list_row_refs = refs_list
        self._list_hover = -1

    # ------------------------------------------------------------ 滚动
    def _set_list_view(self, scroll_px: float, force: bool = False) -> None:
        canvas = self._list_canvas
        if canvas is None:
            return
        content_h = max(1, self._list_content_h)
        max_scroll = max(0.0, float(content_h - self._list_view_h))
        scroll_px = max(0.0, min(float(scroll_px), max_scroll))
        self._list_scroll = scroll_px
        try:
            canvas.yview_moveto(scroll_px / content_h)
        except tk.TclError:
            return
        try:
            view_top = canvas.canvasy(0)
        except tk.TclError:
            view_top = scroll_px
        self._position_list_bg(view_top)
        self._update_list_thumb(view_top)

    def _update_list_thumb(self, view_top) -> None:
        canvas = self._list_canvas
        if canvas is None:
            return
        for item in self._list_thumb_ids:
            try:
                canvas.delete(item)
            except tk.TclError:
                pass
        self._list_thumb_ids = []
        content_h = self._list_content_h
        view_h = self._list_view_h
        if content_h <= view_h or view_h <= theme.px(10):
            return
        pad = theme.px(6)
        track = max(1, view_h - 2 * pad)
        thumb_h = max(theme.px(28), int(track * view_h / float(content_h)))
        max_scroll = max(1.0, float(content_h - view_h))
        fraction = max(0.0, min(1.0, (view_top or 0) / max_scroll))
        thumb_top = float(view_top) + pad + fraction * max(0, track - thumb_h)
        thumb_w = theme.px(3)
        x = theme.px(WINDOW_W) - theme.px(9)
        item = theme.draw_round_rect(canvas, x, thumb_top, thumb_w, thumb_h,
                                     thumb_w / 2.0, fill=theme.DIM,
                                     tags=("thumb",))
        self._list_thumb_ids = [item]

    def _start_list_anim(self) -> None:
        if self._list_anim_id is not None:
            return
        if self._closing or self._list_canvas is None:
            return
        try:
            self._list_anim_id = self.root.after(SCROLL_ANIM_MS, self._list_anim_tick)
        except tk.TclError:
            self._list_anim_id = None

    def _list_anim_tick(self) -> None:
        self._list_anim_id = None
        if self._closing or self._list_canvas is None:
            return
        diff = self._list_target - self._list_scroll
        if abs(diff) <= 0.6:
            self._list_scroll = self._list_target
            self._set_list_view(self._list_scroll)
            return
        self._list_scroll += diff * SCROLL_EASE
        self._set_list_view(self._list_scroll)
        try:
            self._list_anim_id = self.root.after(SCROLL_ANIM_MS, self._list_anim_tick)
        except tk.TclError:
            self._list_anim_id = None

    def _cancel_list_anim(self) -> None:
        if self._list_anim_id is not None:
            try:
                self.root.after_cancel(self._list_anim_id)
            except tk.TclError:
                pass
            self._list_anim_id = None

    # ------------------------------------------------------------ 列表交互
    def _list_index_at(self, event_y) -> int:
        canvas = self._list_canvas
        if canvas is None:
            return -1
        try:
            content_y = canvas.canvasy(event_y)
            row_h = int(self._layout.get("row_h") or theme.px(ROW_H))
        except (tk.TclError, AttributeError):
            return -1
        if row_h <= 0:
            return -1
        index = int(content_y // row_h)
        if 0 <= index < len(self._list_row_refs):
            return index
        return -1

    def _set_list_hover(self, index: int, hover: bool) -> None:
        canvas = self._list_canvas
        if canvas is None or not (0 <= index < len(self._list_row_refs)):
            return
        refs = self._list_row_refs[index]
        try:
            canvas.itemconfigure(refs["title_id"],
                                 fill=theme.WHITE if hover else theme.TEXT)
            canvas.itemconfigure(refs["arrow_id"],
                                 state="normal" if hover else "hidden")
        except tk.TclError:
            pass

    def _on_list_motion(self, event) -> None:
        if self._suppress_hover:
            return
        index = self._list_index_at(event.y)
        if index == self._list_hover:
            return
        if self._list_hover >= 0:
            self._set_list_hover(self._list_hover, False)
        self._list_hover = index
        if index >= 0:
            self._set_list_hover(index, True)
        try:
            if self._list_canvas is not None:
                self._list_canvas.configure(cursor="hand2" if index >= 0 else "")
        except tk.TclError:
            pass

    def _on_list_leave(self, _event=None) -> None:
        if self._list_hover >= 0:
            self._set_list_hover(self._list_hover, False)
        self._list_hover = -1

    def _on_list_click(self, event) -> None:
        index = self._list_index_at(event.y)
        if index < 0:
            return
        assignment = self._list_row_refs[index].get("assignment")
        if assignment is not None:
            self.open_assignment(assignment)

    # ------------------------------------------------------------ 空状态
    def _render_empty(self, kind: str) -> None:
        canvas = self._canvas
        L = theme.px
        layout = self._layout
        top = L(48) + L(10)
        bottom = layout.get("list_bottom", L(LIST_BOTTOM))
        center = (top + bottom) / 2.0
        if kind == "login":
            title, sub = "还没有登录学习通", "登录后自动读取未提交作业，并按截止时间实时倒计时"
            button_text, action = "登录学习通", self.open_settings
        elif kind == "empty":
            title, sub = "暂无待交作业", "已是最新状态"
            button_text, action = None, None
        elif kind == "broken":
            title, sub = "核心模块未就绪", (self._report_broken
                                          or "真实扫描功能暂不可用，请稍后重启程序")
            button_text, action = "打开设置", self.open_settings
        elif kind == "scanning":
            title, sub = "正在扫描作业…", "首次扫描需要一点时间，请稍候"
            button_text, action = None, None
        else:
            title, sub = "正在启动…", ""
            button_text, action = None, None
        theme.text(canvas, theme.px(WINDOW_W / 2.0), center - L(46), title,
                   self._fonts["empty_title"], theme.TEXT, anchor="center")
        if sub:
            theme.text(canvas, theme.px(WINDOW_W / 2.0), center - L(12),
                       theme.ellipsize(sub, self._fonts["empty_sub"],
                                       L(CONTENT_R - PAD_X)),
                       self._fonts["empty_sub"], theme.DIM, anchor="center")
        if button_text:
            w, h = L(150), L(38)
            button = glassui.GlassButton(
                canvas, int(theme.px(WINDOW_W / 2.0) - w / 2), int(center + L(24)),
                w, h, button_text, action, font_tuple=self._fonts["button"],
                radius=L(19), variant="accent")
            self._empty_button = button
            self._ui.add(button)
        # 未登录时在标题上方加一个小锁图标
        if kind == "login":
            theme.text(canvas, theme.px(WINDOW_W / 2.0), center - L(84), "🔒",
                       theme.font(22, "regular"), theme.DIM, anchor="center")
        elif kind == "empty":
            theme.text(canvas, theme.px(WINDOW_W / 2.0), center - L(84), "🎉",
                       theme.font(22, "regular"), theme.DIM, anchor="center")
        elif kind == "broken":
            theme.text(canvas, theme.px(WINDOW_W / 2.0), center - L(84), "⚠",
                       theme.font(22, "regular"), theme.WARN_TEXT, anchor="center")

    # ------------------------------------------------------------ 页脚 / 进度
    def _nearest_deadline(self):
        now = now_cn()
        for assignment in self._pending_assignments():
            if assignment.deadline is None:
                continue
            left = assignment.seconds_left(now)
            if left is not None and left > 0:
                return assignment.deadline
        return None

    def _render_footer(self) -> None:
        canvas = self._canvas
        L = theme.px
        layout = self._layout
        canvas.create_line(L(PAD_X), layout["footer_divider"], L(CONTENT_R),
                           layout["footer_divider"], fill=theme.BORDER,
                           tags=("ui",))
        count = len(self._pending_assignments())
        nearest = self._nearest_deadline()
        if self._scanning and self._progress is not None and self._progress.message:
            left_text = self._progress.message
        else:
            left_text = f"待交 {count} 个"
            if nearest is not None:
                left_text += f" · 最近 {nearest.month:02d}-{nearest.day:02d} " \
                             f"{nearest.hour:02d}:{nearest.minute:02d}"
        self._footer_left_id = theme.text(canvas, L(PAD_X), layout["footer_text"],
                                          theme.ellipsize(left_text,
                                                          self._fonts["footer"],
                                                          L(240)),
                                          self._fonts["footer"], theme.DIM)
        updated = (format_scanned_at(self._result.scanned_at)
                   if self._result is not None else "尚未更新")
        self._footer_right_id = theme.text(
            canvas, L(CONTENT_R), layout["footer_text"],
            f"更新于 {updated}", self._fonts["footer"], theme.MUTED, anchor="ne")

    def _render_progress(self) -> None:
        if not self._scanning:
            return
        canvas = self._canvas
        L = theme.px
        y = L(PROGRESS_Y)
        x1, x2 = L(PAD_X), L(CONTENT_R)
        height = L(3)
        track = theme.draw_round_rect(canvas, x1, y, x2 - x1, height, height / 2.0,
                                      fill=theme.BORDER_SOFT, tags=("ui",))
        ratio = max(0.0, min(1.0, self._progressbar_ratio or 0.0))
        if ratio > 0:
            fill_w = max(height, (x2 - x1) * ratio)
            fill = theme.draw_round_rect(canvas, x1, y, fill_w, height,
                                         height / 2.0, fill=theme.ACCENT,
                                         tags=("ui",))
            self._progress_items.append(fill)
        self._progress_items.append(track)

    @property
    def _progressbar_ratio(self):
        progress = self._progress
        if progress is None:
            return None
        total = progress.total or 0
        if total <= 0:
            return 0.0
        return max(0.0, min(1.0, progress.current / float(total)))

    # ------------------------------------------------------------ 迷你模式
    def _render_mini(self) -> None:
        canvas = self._canvas
        L = theme.px
        now = now_cn()
        assignment = self._hero_assignment()
        right = L(CONTENT_R) - L(2)
        if assignment is not None:
            text, color, font_tuple = _mini_countdown_state(assignment, now)
            urgency = assignment.urgency(now)
            dot_color = theme.URGENCY_COLORS.get(urgency, theme.MUTED)
        else:
            text, color, font_tuple = "", theme.MUTED, theme.font(15, "semibold")
            dot_color = theme.OK if (self._result is not None
                                     and not self._result.need_login
                                     and self.core_ready) else theme.MUTED
        canvas.create_oval(L(20), L(22), L(28), L(30), fill=dot_color,
                           outline="", tags=("ui",))
        theme.text(canvas, L(38), L(15), "最近截止", self._fonts["mini_label"],
                   theme.DIM)
        count_w = theme.measure(text, font_tuple) if text else 0
        title_max = max(L(96), L(CONTENT_R - 38) - count_w - L(18))
        if assignment is not None:
            title = theme.ellipsize(
                f"{assignment.course} · {assignment.title}",
                self._fonts["mini_title"], title_max)
            theme.text(canvas, L(38), L(34), title, self._fonts["mini_title"],
                       theme.TEXT)
            sub = (format_overdue(assignment.deadline, now)
                   if _left_le_zero(assignment, now)
                   else (format_deadline(assignment.deadline)
                         if assignment.deadline is not None else "截止未知"))
            theme.text(canvas, right, L(56), sub,
                       self._fonts["mini_meta"], theme.MUTED, anchor="ne")
        else:
            title = ("核心模块未就绪" if not self.core_ready
                     else ("未登录 · 点这里登录" if (self._result is not None
                                                   and self._result.need_login)
                           else ("正在扫描作业…" if self._scanning
                                 else "暂无待交作业 🎉")))
            theme.text(canvas, L(38), L(34), title, self._fonts["mini_title"],
                       theme.DIM)
        if text:
            fixed = FixedText(canvas, 0, 0, text, font_tuple, color,
                              anchor="nw", tags=("ui", "mini_count"))
            fixed.set(text)
            fixed.move(int(right - fixed.width - L(2)), int(L(16)))
            self._fixed_texts.append(fixed)
            self._mini_count_ref = {"fixed": fixed, "text": text, "color": color}
        else:
            self._mini_count_ref = None
        self._mini_assignment = assignment

    # ============================================================ 每秒 tick
    def _schedule_tick(self) -> None:
        if self._tick_id is not None:
            try:
                self.root.after_cancel(self._tick_id)
            except tk.TclError:
                pass
            self._tick_id = None
        if self._closing:
            return
        try:
            self._tick_id = self.root.after(1000, self._tick)
        except tk.TclError:
            self._tick_id = None

    def _tick(self) -> None:
        self._tick_id = None
        if self._closing:
            return
        try:
            now = now_cn()
            if self._mini:
                self._tick_mini(now)
            else:
                self._tick_hero(now)
                self._tick_rows(now)
                self._tick_footer(now)
            self._ensure_counter += 1
            if self._ensure_counter >= ENSURE_SCREEN_EVERY:
                self._ensure_counter = 0
                self._ensure_on_screen()
            self._poll_show_request()
        except tk.TclError:
            return
        except Exception:
            pass
        try:
            self._tick_id = self.root.after(1000, self._tick)
        except tk.TclError:
            self._tick_id = None

    def _tick_hero(self, now) -> None:
        ref = self._hero_ref
        if not ref:
            return
        hero = self._hero_assignment()
        if hero is None:
            return
        text, color, font_tuple = _countdown_state(hero, now, big=True)
        if tuple(font_tuple) != tuple(ref.get("font", font_tuple)):
            # 跨过截止时间：大倒计时字号/文案结构变化，整块重绘一次
            self._render()
            return
        if text != ref["text"]:
            ref["text"] = text
            if ref["fixed"] is not None:
                ref["fixed"].set(text)
            elif ref["text_id"] is not None:
                self._canvas.itemconfigure(ref["text_id"], text=text)
        if color != ref["color"]:
            ref["color"] = color
            if ref["fixed"] is not None:
                ref["fixed"].set_fill(color)
            elif ref["text_id"] is not None:
                self._canvas.itemconfigure(ref["text_id"], fill=color)
        deadline_id = getattr(self, "_hero_deadline_id", None)
        if deadline_id is not None:
            deadline_text = self._hero_deadline_text(hero, now)
            if deadline_text != getattr(self, "_hero_deadline_text_cache", None):
                self._hero_deadline_text_cache = deadline_text
                try:
                    self._canvas.itemconfigure(deadline_id, text=deadline_text)
                except tk.TclError:
                    pass

    def _tick_rows(self, now) -> None:
        for refs in self._list_row_refs:
            assignment = refs.get("assignment")
            if assignment is None:
                continue
            text, color, font_tuple = _countdown_state(assignment, now, big=False)
            count_ref = refs.get("count")
            if not count_ref:
                continue
            kind = "ended" if text.startswith("已截止") else (
                "unknown" if text == "截止未知" else "count")
            if kind != count_ref.get("kind"):
                # 行内状态变化（未来→已截止/未知）需要更新两行文案，整体重绘
                self._render()
                return
            count_ref["kind"] = kind
            if text != count_ref["text"]:
                count_ref["text"] = text
                fixed = count_ref.get("fixed")
                if fixed is not None:
                    fixed.set(text)
                    right = theme.px(CONTENT_R)
                    fixed.move(int(right - fixed.width - theme.px(2)), fixed.y)
                elif count_ref.get("text_id") is not None:
                    list_canvas = self._list_canvas
                    if list_canvas is not None:
                        list_canvas.itemconfigure(count_ref["text_id"], text=text)
            if color != count_ref["color"]:
                count_ref["color"] = color
                fixed = count_ref.get("fixed")
                if fixed is not None:
                    fixed.set_fill(color)
                elif count_ref.get("text_id") is not None and self._list_canvas is not None:
                    self._list_canvas.itemconfigure(count_ref["text_id"], fill=color)

    def _tick_footer(self, now) -> None:
        left_id = getattr(self, "_footer_left_id", None)
        right_id = getattr(self, "_footer_right_id", None)
        if left_id is None or right_id is None:
            return
        if self._result is not None:
            updated = format_scanned_at(self._result.scanned_at)
            try:
                self._canvas.itemconfigure(right_id, text=f"更新于 {updated}")
            except tk.TclError:
                pass
        if self._scanning and self._progress is not None and self._progress.message:
            try:
                self._canvas.itemconfigure(left_id, text=self._progress.message)
            except tk.TclError:
                pass

    def _tick_mini(self, now) -> None:
        ref = getattr(self, "_mini_count_ref", None)
        assignment = getattr(self, "_mini_assignment", None)
        if ref is None or assignment is None:
            return
        text, color, font_tuple = _mini_countdown_state(assignment, now)
        fixed = ref["fixed"]
        right = theme.px(CONTENT_R) - theme.px(2)
        if text != ref["text"]:
            ref["text"] = text
            fixed.set(text)
            fixed.move(int(right - fixed.width - theme.px(2)), theme.px(16))
        if color != ref["color"]:
            ref["color"] = color
            fixed.set_fill(color)

    # ============================================================ 交互
    def _on_press_empty(self, event) -> None:
        self._pressed = True
        try:
            self._drag_offset = (event.x_root - self.root.winfo_x(),
                                 event.y_root - self.root.winfo_y())
            self._drag_origin = (event.x_root, event.y_root)
            self._drag_moved = False
        except tk.TclError:
            self._drag_offset = None

    def _on_drag_move(self, event) -> None:
        if self._drag_offset is None:
            return
        try:
            if self._drag_origin is not None:
                if (abs(event.x_root - self._drag_origin[0])
                        + abs(event.y_root - self._drag_origin[1])) > theme.px(4):
                    self._drag_moved = True
            x = event.x_root - self._drag_offset[0]
            y = event.y_root - self._drag_offset[1]
            w, h = self._window_size()
            x, y = self._clamp_xy(x, y, w, h)
            self.root.geometry(f"+{int(x)}+{int(y)}")
        except tk.TclError:
            return

    def _on_drag_end(self, _event=None) -> None:
        self._pressed = False
        if self._drag_moved:
            self._save_position()
            if self._glass is not None:
                self._glass.schedule_refresh(80)
            self._demote()
        self._drag_offset = None
        self._drag_origin = None
        self._drag_moved = False

    def _on_pointer_motion(self, event) -> None:
        if self._mini or self._suppress_hover:
            return
        try:
            header_zone = event.y <= theme.px(HEADER_H)
        except tk.TclError:
            return
        over_button = any(button.hit(event.x, event.y) for button in self._top_buttons)
        self._set_top_buttons_visible(header_zone or over_button)

    def _on_wheel(self, event) -> None:
        """滚轮/触控板：任意位置生效，像素级平滑滚动（带边界）。"""
        if self._mini or self._list_canvas is None:
            return
        layout = self._layout or {}
        max_scroll = float(layout.get("max_scroll") or 0)
        if max_scroll <= 0:
            return
        delta = int(getattr(event, "delta", 0) or 0)
        if delta == 0:
            return
        step = -delta * (WHEEL_STEP_PX / 120.0)
        self._list_target = max(0.0, min(self._list_target + step, max_scroll))
        self._start_list_anim()

    def _show_menu(self, event) -> None:
        if self._closing:
            return
        menu = None
        try:
            menu = tk.Menu(self.root, tearoff=0, bg="#2B303C", fg=theme.TEXT,
                           activebackground=theme.ACCENT,
                           activeforeground=theme.WHITE, bd=0, relief="flat",
                           font=theme.font(9), activeborderwidth=0)
            menu.add_command(label="立即刷新（F5）",
                             command=lambda: self.start_scan(manual=True))
            menu.add_command(label="设置…", command=self.open_settings)
            menu.add_separator()
            menu.add_command(label="折叠到托盘", command=self.hide_to_tray)
            menu.add_command(label="退出迷你模式" if self._mini else "迷你模式",
                             command=lambda: self.toggle_mini())
            if self._layer_mode == "topmost":
                layer_label = "✓ 置顶浮动（点击切回桌面层）"
            else:
                layer_label = "✓ 桌面层（点击切到置顶）"
            menu.add_command(label=layer_label, command=self._toggle_layer_mode)
            menu.add_separator()
            menu.add_command(label="退出", command=self.close)
            menu.tk_popup(event.x_root, event.y_root)
        except tk.TclError:
            pass
        finally:
            if menu is not None:
                try:
                    menu.grab_release()
                except tk.TclError:
                    pass
            self._demote()

    def _toggle_layer_mode(self) -> None:
        target = "topmost" if self._layer_mode == "desktop" else "desktop"
        self.apply_settings({"layer_mode": target})

    # ------------------------------------------------------------ 系统托盘
    def _init_tray(self) -> None:
        """创建系统托盘图标（截图模式不创建，避免测试污染托盘）。"""
        if self._screenshot_mode:
            return
        try:
            self._tray = tray_mod.TrayController(self)
            if not self._tray.start():
                self._tray = None
        except Exception:
            self._tray = None

    def set_show_request_file(self, path: str | None) -> None:
        """设置「第二个实例请求显示」的信号文件路径（由 app.py 传入）。"""
        self._show_request_path = str(path) if path else None

    def hide_to_tray(self) -> None:
        """折叠到系统托盘（窗口隐藏，倒计时/自动刷新继续后台运行）。"""
        if self._closing:
            return
        try:
            self._save_position()
        except Exception:
            pass
        try:
            self._suppress_hover = True
            if getattr(self, "_ui", None) is not None:
                self._ui.set_hover(None)
            self._set_top_buttons_visible(False)
            self.root.withdraw()
        except tk.TclError:
            return
        self._hidden_to_tray = True
        if self._tray is not None:
            try:
                self._tray.set_title("作业倒计时（已折叠到托盘）")
            except Exception:
                pass

    def show_from_tray(self) -> None:
        """从托盘恢复窗口。"""
        if self._closing:
            return
        try:
            self.root.deiconify()
            self.root.update_idletasks()
        except tk.TclError:
            return
        self._hidden_to_tray = False
        self._suppress_hover = False
        try:
            self._apply_geometry(keep_position=True)
            self._apply_layer_mode()
            self._demote()
            self.root.lift()
        except Exception:
            pass
        if self._glass is not None:
            try:
                self._glass.schedule_refresh(80)
            except Exception:
                pass
        if self._tray is not None:
            try:
                self._tray.set_title("作业倒计时")
            except Exception:
                pass

    def toggle_from_tray(self) -> None:
        """托盘点击：在显示/折叠之间切换。"""
        try:
            viewable = bool(self.root.winfo_viewable()) and not self._hidden_to_tray
        except tk.TclError:
            viewable = False
        if viewable:
            self.hide_to_tray()
        else:
            self.show_from_tray()

    def _poll_show_request(self) -> None:
        """单实例：第二个实例双击启动时写 show.request，让已有窗口从托盘弹出。"""
        path = self._show_request_path
        if not path:
            return
        try:
            if not os.path.exists(path):
                return
            try:
                os.remove(path)
            except OSError:
                pass
        except OSError:
            return
        if self._hidden_to_tray:
            self.show_from_tray()
        else:
            # 窗口在桌面层可能被其他应用挡住：把设置窗（置顶）打开，让用户能看到
            try:
                self.open_settings()
            except Exception:
                pass

    def _restore_from_mini(self, _event=None) -> None:
        self.toggle_mini(False)

    def open_assignment(self, assignment) -> None:
        url = (getattr(assignment, "url", "") or "").strip()
        if not url:
            return
        try:
            webbrowser.open(url)
        except Exception:
            pass

    # ------------------------------------------------------------ 迷你切换
    def toggle_mini(self, mini: bool | None = None) -> None:
        if self._closing:
            return
        target = (not self._mini) if mini is None else bool(mini)
        if target == self._mini:
            return
        self._save_position()
        self._mini = target
        self.settings["mini"] = target
        self._try_save_settings({"mini": target})
        self._apply_geometry(keep_position=True)
        self._rebuild_surface()
        self._demote()

    # ------------------------------------------------------------ 设置 / 扫码
    def open_settings(self) -> None:
        if self._closing:
            return
        if self._settings_dialog is not None:
            try:
                self._settings_dialog.lift()
                self._settings_dialog.focus()
            except tk.TclError:
                self._settings_dialog = None
            else:
                return
        try:
            from ui.settings_dialog import SettingsDialog
            self._settings_dialog = SettingsDialog(self)
        except Exception as exc:
            self._settings_dialog = None
            self._report_broken = f"设置窗口打开失败：{exc}"
            print(f"[ui] 设置窗口打开失败：{exc}", file=sys.stderr)

    def open_qr_login(self) -> None:
        if self._closing:
            return
        self.open_settings()
        dialog = self._settings_dialog
        if dialog is None:
            return
        opener = getattr(dialog, "open_qr_login", None)
        if callable(opener):
            opener()

    def on_settings_closed(self) -> None:
        self._settings_dialog = None
        self._demote()

    def apply_settings(self, changes: dict) -> None:
        changes = dict(changes or {})
        self._try_save_settings(changes)
        self.settings.update(changes)
        if "glass_effect" in changes:
            self.set_glass_enabled(bool(changes["glass_effect"]))
        if "layer_mode" in changes:
            mode = str(changes.get("layer_mode") or "").strip().lower()
            self._layer_mode = mode if mode in ("desktop", "topmost") else "desktop"
            self.settings["layer_mode"] = self._layer_mode
            self._apply_layer_mode()
            self._cancel_demote()
            self._schedule_demote()
        if "always_on_top" in changes and "layer_mode" not in changes:
            self._layer_mode = "topmost" if changes.get("always_on_top") else "desktop"
            self.settings["layer_mode"] = self._layer_mode
            self._apply_layer_mode()
        self._schedule_auto_refresh()
        if "mini" in changes and bool(changes["mini"]) != self._mini:
            self.toggle_mini(bool(changes["mini"]))
        if "telemetry_enabled" in changes:
            enabled = bool(self.settings.get("telemetry_enabled", True))
            self.settings["telemetry_enabled"] = enabled
            try:
                from core import telemetry
                if enabled:
                    # 用户在设置里主动开启：视为同意匿名统计；若从未上报过安装，会补发
                    telemetry.set_consent(True)
                    telemetry.report_async(self.settings)
            except Exception:
                pass

    def set_glass_enabled(self, enabled: bool) -> None:
        """毛玻璃开关（设置窗「毛玻璃效果」/ --no-glass）。"""
        self._glass_enabled = bool(enabled)
        self.settings["glass_effect"] = self._glass_enabled
        if self._glass is not None:
            try:
                self._glass.set_solid_mode(not self._glass_enabled)
            except Exception:
                pass
        self._update_list_bg()
        dialog = self._settings_dialog
        if dialog is not None:
            apply_to_dialog = getattr(dialog, "apply_glass_enabled", None)
            if callable(apply_to_dialog):
                try:
                    apply_to_dialog(self._glass_enabled)
                except Exception:
                    pass

    def set_autostart(self, enabled: bool) -> str | None:
        try:
            from core.settings import apply_autostart  # 延迟导入：core 可能未就绪
        except Exception:
            return "核心设置模块未就绪，开机自启未应用"
        try:
            result = apply_autostart(bool(enabled))
        except Exception as exc:
            return f"开机自启设置失败：{exc}"
        if result is False:
            return "开机自启设置失败（系统拒绝）"
        self.settings["autostart"] = bool(enabled)
        return None

    def on_login_success(self) -> None:
        if self._closing:
            return
        self._render()
        self.start_scan(manual=True)

    def on_logout(self) -> None:
        if self._closing:
            return
        self._result = ScanResult(need_login=True, scanned_at=now_cn())
        self._render()
        self.start_scan(manual=True)

    def rebuild_controller(self, demo: bool) -> str | None:
        if self._closing:
            return "窗口已关闭"
        if self._controller_factory is None:
            return "控制器工厂未提供"
        try:
            built = self._controller_factory(bool(demo))
        except Exception as exc:
            return f"控制器创建失败：{exc}"
        if not built:
            return "控制器创建失败"
        new_controller, core_ready, message = built
        if new_controller is None:
            return message or "控制器不可用"
        self._cancelled.set()
        self._gen += 1
        self._scanning = False
        self._progress = None
        old_controller = self.controller
        self.settings["demo_mode"] = bool(demo)
        try:
            old_controller.save_settings({"demo_mode": bool(demo)})
        except Exception:
            pass
        self.controller = new_controller
        self.core_ready = bool(core_ready)
        self._report_broken = message or ("" if self.core_ready else "核心模块未就绪")
        self._result = None
        try:
            new_controller.save_settings(dict(self.settings))
        except Exception:
            pass
        try:
            self.settings.update(dict(getattr(new_controller, "settings", None) or {}))
        except Exception:
            pass
        self.settings["demo_mode"] = bool(demo)
        try:
            old_controller.close()
        except Exception:
            pass
        self._cancelled = threading.Event()
        if self._auto_id is not None:
            try:
                self.root.after_cancel(self._auto_id)
            except tk.TclError:
                pass
            self._auto_id = None
        self._render()
        if self.core_ready:
            self.start_scan(manual=True)
        else:
            self._schedule_auto_refresh()
        self._report_telemetry()
        return message if (message and not self.core_ready) else None

    # ------------------------------------------------------------ 扫描（线程 + 队列）
    def start_scan(self, manual: bool = False) -> None:
        if self._closing or self._scanning:
            return
        if not self.core_ready:
            self._render()
            return
        self._scanning = True
        self._progress = None
        self._cancelled.clear()
        self._render()
        gen = self._gen

        def worker():
            def progress_cb(progress, g=gen):
                self.post_ui(lambda p=progress, gg=g: self._on_progress(p, gg))

            try:
                result = self.controller.scan(progress=progress_cb,
                                              cancelled=self._cancelled.is_set)
            except Exception as exc:
                result = ScanResult(errors=[f"扫描异常：{exc}"],
                                    message="扫描失败，请稍后重试",
                                    scanned_at=now_cn())
            self.post_ui(lambda: self._on_scan_done(result, gen))

        threading.Thread(target=worker, name="chaoxing-scan", daemon=True).start()

    def _on_progress(self, progress, gen: int | None = None) -> None:
        if self._closing:
            return
        if gen is not None and gen != self._gen:
            return
        if not self._scanning:
            return
        self._progress = progress
        if not self._mini:
            self._render()

    def _on_scan_done(self, result, gen: int | None = None) -> None:
        if self._closing:
            return
        if gen is not None and gen != self._gen:
            return
        self._scanning = False
        self._progress = None
        self._apply_result(result)
        self._schedule_auto_refresh()

    def _apply_result(self, result) -> None:
        if not isinstance(result, ScanResult):
            return
        self._result = result
        self._render()

    def _schedule_auto_refresh(self) -> None:
        if self._auto_id is not None:
            try:
                self.root.after_cancel(self._auto_id)
            except tk.TclError:
                pass
            self._auto_id = None
        if self._closing or not self.core_ready:
            return
        try:
            minutes = int(self.settings.get("refresh_minutes") or 30)
        except (TypeError, ValueError):
            minutes = 30
        minutes = max(1, minutes)
        self._auto_id = self.root.after(minutes * 60 * 1000, self._auto_refresh)

    def _auto_refresh(self) -> None:
        self._auto_id = None
        if self._closing:
            return
        self.start_scan(manual=False)

    # ------------------------------------------------------------ 初始加载
    def _maybe_prompt_consent(self) -> bool:
        """首次启动（或新版本首次启动）弹一次匿名统计说明；配置未就绪时不弹。"""
        if not self._allow_auto_settings or self._screenshot_mode or self._closing:
            return False
        try:
            from core import telemetry
            if not telemetry.needs_consent(self.settings):
                return False
        except Exception:
            return False
        try:
            self._initial_id = self.root.after(450, self._show_consent_dialog)
        except tk.TclError:
            return False
        return True

    def _show_consent_dialog(self) -> None:
        self._initial_id = None
        if self._closing:
            return
        try:
            from ui.consent_dialog import TelemetryConsentDialog
            self._consent_dialog = TelemetryConsentDialog(self, on_done=self._on_consent_done)
        except Exception as exc:
            try:
                from core import settings as settings_mod
                settings_mod.ensure_dirs()
                path = os.path.join(settings_mod.DATA_DIR, "consent_error.log")
                with open(path, "a", encoding="utf-8") as f:
                    f.write(f"{now_cn()} 统计说明窗口打开失败：{exc!r}\n")
            except Exception:
                pass
            try:
                print(f"[ui] 统计说明窗口打开失败：{exc}", file=sys.stderr)
            except Exception:
                pass
            self._on_consent_done(False)

    def _on_consent_done(self, granted: bool) -> None:
        self._consent_dialog = None
        try:
            from core import telemetry
            telemetry.set_consent(bool(granted))
        except Exception:
            pass
        try:
            self.apply_settings({"telemetry_enabled": bool(granted)})
        except Exception:
            pass
        if self._closing:
            return
        self._continue_initial()
        if granted:
            self._report_telemetry()

    def _report_telemetry(self) -> None:
        if self._screenshot_mode or self._closing:
            return
        try:
            from core import telemetry
            telemetry.report_async(self.settings)
        except Exception:
            pass

    def _load_initial(self) -> None:
        if self._maybe_prompt_consent():
            return
        self._continue_initial()
        self._report_telemetry()

    def _continue_initial(self) -> None:
        cached = None
        if self.core_ready:
            try:
                cached = self.controller.get_cached()
            except Exception:
                cached = None
        if cached is not None:
            self._result = cached
            self._render()
            # 有缓存但登录态已失效（cookie 过期/退出登录）：直接弹出设置窗引导登录
            status = None
            if self.core_ready:
                try:
                    status = self.controller.status()
                except Exception:
                    status = None
            logged_in = bool(status is not None
                             and getattr(status, "logged_in", False))
            if not logged_in:
                self._result = ScanResult(
                    need_login=True,
                    message=getattr(status, "message", "") or "",
                    scanned_at=getattr(cached, "scanned_at", None))
                self._render()
                self._schedule_tick()
                if self._allow_auto_settings:
                    self._initial_id = self.root.after(800, self.open_settings)
                return
            self._initial_id = self.root.after(700, self._initial_scan)
            return
        if not self.core_ready:
            self._render()
            return
        status = None
        try:
            status = self.controller.status()
        except Exception:
            status = None
        logged_in = bool(status is not None and getattr(status, "logged_in", False))
        if not logged_in:
            self._result = ScanResult(need_login=True,
                                      message=getattr(status, "message", "") or "",
                                      scanned_at=None)
            self._render()
        self._schedule_tick()
        if not logged_in and self._allow_auto_settings:
            self._initial_id = self.root.after(800, self.open_settings)
        else:
            self._initial_id = self.root.after(300, self._initial_scan)

    def _initial_scan(self) -> None:
        self._initial_id = None
        if self._closing:
            return
        self.start_scan(manual=False)

    def _schedule_tick_if_needed(self) -> None:
        if self._tick_id is None:
            self._schedule_tick()

    # ------------------------------------------------------------ 主线程队列
    def post_ui(self, func) -> None:
        if func is None or self._closing:
            return
        try:
            self._ui_queue.put(func)
        except Exception:
            pass

    def _start_ui_pump(self) -> None:
        if self._closing:
            return
        self._schedule_tick_if_needed()
        try:
            self._pump_id = self.root.after(40, self._drain_ui_queue)
        except tk.TclError:
            self._pump_id = None

    def _drain_ui_queue(self) -> None:
        self._pump_id = None
        if self._closing:
            return
        while True:
            try:
                func = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                func()
            except tk.TclError:
                pass
            except Exception:
                pass
        if not self._closing:
            try:
                self._pump_id = self.root.after(40, self._drain_ui_queue)
            except tk.TclError:
                self._pump_id = None

    # ------------------------------------------------------------ 属性 / 关闭
    @property
    def is_demo(self) -> bool:
        return bool(self.settings.get("demo_mode", False))

    @property
    def settings_window(self):
        dialog = self._settings_dialog
        if dialog is not None:
            return getattr(dialog, "top", None)
        return self.root

    @property
    def qr_window(self):
        dialog = self._settings_dialog
        if dialog is not None:
            qr_dialog = getattr(dialog, "_qr_dialog", None)
            if qr_dialog is not None:
                return getattr(qr_dialog, "top", None)
            return getattr(dialog, "top", None)
        return self.root

    def safe_after(self, delay: int, func):
        if self._closing:
            return None
        try:
            return self.root.after(delay, func)
        except tk.TclError:
            return None

    def close(self, _event=None) -> None:
        if self._closing:
            return
        self._closing = True
        if self._tray is not None:
            try:
                self._tray.stop()
            except Exception:
                pass
            self._tray = None
        try:
            self._cancelled.set()
        except Exception:
            pass
        for attr in ("_tick_id", "_auto_id", "_initial_id", "_pump_id",
                     "_demote_id"):
            after_id = getattr(self, attr, None)
            if after_id is not None:
                try:
                    self.root.after_cancel(after_id)
                except tk.TclError:
                    pass
                setattr(self, attr, None)
        self._cancel_list_anim()
        if self._layer_lock is not None:
            try:
                self._layer_lock.disable()
            except Exception:
                pass
            self._layer_lock = None
        try:
            self._save_position()
        except Exception:
            pass
        dialog = self._consent_dialog
        self._consent_dialog = None
        if dialog is not None:
            try:
                dialog.destroy()
            except Exception:
                pass
        dialog = self._settings_dialog
        self._settings_dialog = None
        if dialog is not None:
            try:
                dialog.destroy()
            except Exception:
                pass
        if self._glass is not None:
            try:
                self._glass.destroy()
            except Exception:
                pass
            self._glass = None
        try:
            self.root.destroy()
        except tk.TclError:
            pass
        try:
            self.controller.close()
        except Exception:
            pass


def _left_le_zero(assignment, now) -> bool:
    left = assignment.seconds_left(now)
    return left is not None and left <= 0
