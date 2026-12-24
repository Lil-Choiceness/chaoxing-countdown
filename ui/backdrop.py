# -*- coding: utf-8 -*-
"""玻璃背景适配层。

优先使用 Lead 提供的 ``ui.glass``（Pillow + 真实壁纸 → 毛玻璃圆角卡片）；
若 Pillow 缺失 / 壁纸读取失败 / 模块导入失败，则退化为 Canvas 绘制的纯色圆角卡片，
保证 UI 不崩溃（task-6 容错要求 G）。

对外统一 API：``MAGIC_BG / GlassBackdrop / glass_available / screen_size /
full_wallpaper_image``，调用方（ui/theme、ui/widget）不需要关心底层实现。
"""
from __future__ import annotations

import tkinter as tk

# 与 ui.glass.MAGIC_BG 保持一致：Tk 透明色键
MAGIC_BG = "#010203"

# 纯色兜底卡片配色（接近玻璃观感的深色渐变近似）
_SOLID_BG = "#23272F"
_SOLID_TOP = "#2C313B"
_SOLID_BORDER = "#3D4350"

_module = None
_load_error = ""


def _load():
    """惰性导入 ui.glass（Pillow 缺失时返回 False，不抛异常）。"""
    global _module, _load_error
    if _module is not None:
        return _module
    try:
        from ui import glass as glass_module
        _module = glass_module
    except Exception as exc:  # pragma: no cover - 仅在无 Pillow 时触发
        _load_error = str(exc)
        _module = False
    return _module


def module_available() -> bool:
    return bool(_load())


def load_error() -> str:
    _load()
    return _load_error


def glass_available() -> bool:
    """真实壁纸毛玻璃是否可用。"""
    mod = _load()
    if not mod:
        return False
    try:
        return bool(mod.glass_available())
    except Exception:
        return False


def screen_size() -> tuple[int, int]:
    """主显示器物理分辨率（进程需 DPI aware）。"""
    mod = _load()
    if mod:
        try:
            return mod.screen_size()
        except Exception:
            pass
    try:
        root = tk._default_root
        if root is not None:
            return int(root.winfo_screenwidth()), int(root.winfo_screenheight())
    except Exception:
        pass
    return 2560, 1440


def full_wallpaper_image():
    """铺满主屏幕的壁纸 PIL Image（截图舞台用）；不可用返回 None。"""
    mod = _load()
    if not mod:
        return None
    try:
        return mod.get_backdrop().full_image()
    except Exception:
        return None


def _rounded_points(x1: float, y1: float, x2: float, y2: float,
                    radius: float) -> list:
    r = max(0.0, min(float(radius), (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    return [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]


class _SolidBackdrop:
    """纯色圆角卡片兜底（无 Pillow 时使用）。"""

    def __init__(self, canvas: tk.Canvas, radius_px: int, solid_mode: bool = False):
        self.canvas = canvas
        self.radius_px = max(0, int(radius_px))
        self.solid_mode = bool(solid_mode)

    def draw(self) -> None:
        try:
            self.canvas.update_idletasks()
        except Exception:
            pass
        try:
            width = int(self.canvas.winfo_width())
            height = int(self.canvas.winfo_height())
        except tk.TclError:
            return
        if width <= 8 or height <= 8:
            try:
                width = int(self.canvas.winfo_reqwidth())
                height = int(self.canvas.winfo_reqheight())
            except tk.TclError:
                return
        if width <= 8 or height <= 8:
            return
        canvas = self.canvas
        canvas.delete("glass_bg")
        r = self.radius_px
        # 外圈边框色 → 内圈填充，得到 1px 圆角描边
        canvas.create_polygon(_rounded_points(0, 0, width, height, r),
                              smooth=True, fill=_SOLID_BORDER, outline="",
                              tags=("glass_bg",))
        canvas.create_polygon(_rounded_points(1, 1, width - 1, height - 1, max(0, r - 1)),
                              smooth=True, fill=_SOLID_BG, outline="",
                              tags=("glass_bg",))
        # 顶部柔和高光（近似玻璃）
        canvas.create_polygon(_rounded_points(1, 1, width - 1, max(2, int(height * 0.18)),
                                              max(0, r - 1)),
                              smooth=True, fill=_SOLID_TOP, outline="",
                              tags=("glass_bg",))
        canvas.tag_lower("glass_bg")


class GlassBackdrop:
    """统一的窗口玻璃背景（自带 PIL 图像缓存，供子 Canvas 裁剪复用）。

    与 Lead 的 ``ui.glass.GlassBackdrop`` 行为一致，但额外保留渲染出的 PIL 卡片图，
    供「列表滚动子 Canvas」裁剪出对应区域的玻璃背景，避免透明色键打洞。
    """

    def __init__(self, window, canvas, radius_px: int = 32,
                 solid_mode: bool = False,
                 tint_strength: float | None = None,
                 blur_px: float | None = None):
        self.window = window
        self.canvas = canvas
        self.radius_px = max(0, int(radius_px))
        self.solid_mode = bool(solid_mode)
        self.tint_strength = (None if tint_strength is None
                              else float(tint_strength))
        self.blur_px = (None if blur_px is None else max(1.0, float(blur_px)))
        self.available = False
        self.on_refresh = None          # 刷新完成回调（子 Canvas 更新背景用）
        self._mod = _load()
        self._solid = None
        if not self._mod:
            self._solid = _SolidBackdrop(canvas, self.radius_px, self.solid_mode)
        self._image = None              # PIL Image（整张卡片）
        self._photo = None
        self._image_id = None
        self._after_id = None
        self._last_key = None

    # ---------- 几何 ----------
    def _geometry(self) -> tuple[int, int, int, int]:
        win = self.window
        try:
            win.update_idletasks()
            x, y = win.winfo_rootx(), win.winfo_rooty()
            w, h = win.winfo_width(), win.winfo_height()
            if w <= 1:
                w = win.winfo_reqwidth()
            if h <= 1:
                h = win.winfo_reqheight()
            return int(x), int(y), int(w), int(h)
        except Exception:
            return 0, 0, 0, 0

    # ---------- 渲染 ----------
    def refresh(self, force: bool = False) -> bool:
        if self._mod:
            try:
                return self._refresh_glass(force)
            except Exception:
                self.available = False
                self._notify()
                return False
        if self._solid is not None:
            self._solid.draw()
        self.available = False
        self._notify()
        return True

    def _refresh_glass(self, force: bool) -> bool:
        x, y, w, h = self._geometry()
        if w <= 8 or h <= 8:
            return False
        key = (x, y, w, h, self.radius_px, self.solid_mode,
               self.tint_strength, self.blur_px)
        if not force and key == self._last_key and self._image_id is not None:
            return True
        backdrop_obj = self._mod.get_backdrop()
        if self.solid_mode:
            image = backdrop_obj.render_solid_card(w, h, self.radius_px)
        else:
            kwargs = {}
            if self.tint_strength is not None:
                kwargs["tint_strength"] = self.tint_strength
            if self.blur_px is not None:
                kwargs["blur_px"] = self.blur_px
            image = backdrop_obj.render_card(x, y, w, h, self.radius_px, **kwargs)
        if image is None:
            self.available = False
            self._notify()
            return False
        photo = image_to_photo(image)
        if photo is None:
            self.available = False
            self._notify()
            return False
        if self._image_id is not None:
            try:
                self.canvas.delete(self._image_id)
            except Exception:
                pass
        self._image_id = self.canvas.create_image(0, 0, image=photo,
                                                  anchor="nw",
                                                  tags=("glass_bg",))
        try:
            self.canvas.tag_lower("glass_bg")
        except Exception:
            pass
        self._photo = photo
        self._image = image
        self._last_key = key
        self.available = True
        self._notify()
        return True

    def _notify(self) -> None:
        callback = self.on_refresh
        if callable(callback):
            try:
                callback(self)
            except Exception:
                pass

    # ---------- 自动刷新 ----------
    def schedule_refresh(self, delay_ms: int = 150) -> None:
        if self._after_id is not None:
            try:
                self.window.after_cancel(self._after_id)
            except Exception:
                pass
        try:
            self._after_id = self.window.after(int(delay_ms), self._refresh_tick)
        except Exception:
            self._after_id = None

    def _refresh_tick(self) -> None:
        self._after_id = None
        self.refresh()

    def bind_move(self, widget=None) -> None:
        target = widget or self.window
        try:
            target.bind("<Configure>", lambda _e: self.schedule_refresh(), add="+")
        except Exception:
            pass

    # ---------- 图像缓存 ----------
    def card_image(self):
        """整张卡片的 PIL Image（供裁剪子 Canvas 背景）；不可用时 None。"""
        return self._image

    # ---------- 状态 ----------
    def set_solid_mode(self, solid_mode: bool) -> None:
        """切换背景模式：True=纯色卡片，False=壁纸毛玻璃。"""
        solid_mode = bool(solid_mode)
        if solid_mode == self.solid_mode:
            return
        self.solid_mode = solid_mode
        if self._solid is not None:
            self._solid.solid_mode = solid_mode
            self._solid.draw()
        self.invalidate()

    def invalidate(self) -> None:
        self._last_key = None
        self.refresh(force=True)

    def destroy(self) -> None:
        if self._after_id is not None:
            try:
                self.window.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        if self._image_id is not None:
            try:
                self.canvas.delete(self._image_id)
            except Exception:
                pass
            self._image_id = None
        self._photo = None
        self._image = None
        self._solid = None
        self.on_refresh = None
        self._last_key = None


def image_to_photo(image):
    """PIL Image → tk.PhotoImage（通过 PNG 字节，避免 ImageTk 依赖）。"""
    if image is None:
        return None
    try:
        import base64
        import io
        import tkinter as tk
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        return tk.PhotoImage(data=base64.b64encode(buf.getvalue()))
    except Exception:
        return None

