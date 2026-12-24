# -*- coding: utf-8 -*-
"""macOS 风格「壁纸毛玻璃」卡片背景引擎（tkinter + Pillow）。

原理
----
Windows 的桌面小组件（macOS 风格）本质是：把*当前屏幕位置对应的壁纸区域*
放大 + 高斯模糊 + 深色着色，裁成圆角卡片，画在无边框窗口里；卡片四角用
Tk 的透明色键挖空。这样即使窗口在应用之上，卡片内部也呈现壁纸的磨砂玻璃质感，
四角透明、边缘 AA 预混壁纸，视觉上像一块悬浮在桌面上的磨砂玻璃。

为什么不用系统亚克力（SetWindowCompositionAttribute）
----------------------------------------------------
系统亚克力只能给矩形窗口加圆角（系统固定半径 ≈8px），无法实现 macOS 小组件
这种 24px 大圆角 + 自定义描边/高光；而壁纸模糊方案可以完全控制视觉，并且
在桌面小组件场景下（背景就是壁纸）观感一致。Pillow 渲染一张 380×540 卡片
约 20~40ms，只在启动/移动结束/壁纸变化/迷你切换时重绘。

用法
----
    from ui.glass import GlassBackdrop
    glass = GlassBackdrop(window, canvas, radius_px=theme.px(24))
    glass.refresh()              # 首次显示/尺寸变化后
    glass.bind_move()            # 拖动结束后自动重建
    glass.schedule_refresh()     # 位置/壁纸变化后手动节流刷新
    glass.destroy()
"""
from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import wintypes

from PIL import Image, ImageDraw, ImageFilter

__all__ = [
    "MAGIC_BG",
    "WallpaperBackdrop",
    "GlassBackdrop",
    "WallpaperStage",
    "glass_available",
    "prewarm",
    "screen_size",
    "self_test",
]

MAGIC_BG = "#010203"          # Tk -transparentcolor 透明色键
_MAGIC_RGB = (1, 2, 3)
_MASK_CACHE: dict = {}        # 圆角/高光/描边遮罩缓存（避免每次重绘重新超采样）

# Windows 壁纸适配方式（HKCU\Control Panel\Desktop）
_STYLE_FILL = 10
_STYLE_FIT = 6
_STYLE_STRETCH = 2
_STYLE_SPAN = 22

_SPI_GETDESKWALLPAPER = 0x0073
_GW_CHILD = 5
_GW_HWNDNEXT = 2

# 动态壁纸（Wallpaper Engine / Lively / 动态桌面）会绕过系统壁纸文件直接往桌面
# 壳层窗口里渲染画面，此时 SPI/COM 拿到的壁纸文件是旧静态图。为了毛玻璃圆角边缘
# 与真实桌面严丝合缝，这里通过 PrintWindow 从桌面壳层的全屏渲染子窗口抓真实画面
# （该画面不含桌面图标）。


def _progman_hwnd() -> int:
    """桌面 Progman 窗口句柄（0 表示拿不到）。"""
    try:
        hwnd = ctypes.windll.user32.FindWindowW("Progman", None)
        return int(hwnd) if hwnd else 0
    except Exception:
        return 0


def _iter_child_windows(parent: int, depth: int = 0, max_depth: int = 3):
    """递归枚举子窗口句柄。"""
    if depth > max_depth or not parent:
        return
    user32 = ctypes.windll.user32
    child = user32.GetWindow(wintypes.HWND(parent), _GW_CHILD)
    while child:
        yield int(child)
        yield from _iter_child_windows(int(child), depth + 1, max_depth)
        child = user32.GetWindow(wintypes.HWND(child), _GW_HWNDNEXT)


def _desktop_layer_candidates() -> list[int]:
    """桌面壳层下铺满屏幕的渲染子窗口（动态壁纸的绘制窗口，排除图标层）。"""
    progman = _progman_hwnd()
    if not progman:
        return []
    user32 = ctypes.windll.user32
    sw, sh = screen_size()
    skip_classes = {"SHELLDLL_DefView", "SysListView32", "Progman", "WorkerW",
                    "Shell_TrayWnd", "TrayNotifyWnd"}
    result: list[tuple[int, int]] = []
    try:
        for hwnd in _iter_child_windows(progman):
            try:
                if not user32.IsWindowVisible(wintypes.HWND(hwnd)):
                    continue
                cls = ctypes.create_unicode_buffer(256)
                user32.GetClassNameW(wintypes.HWND(hwnd), cls, 256)
                if cls.value in skip_classes:
                    continue
                rect = wintypes.RECT()
                user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
                width = rect.right - rect.left
                height = rect.bottom - rect.top
                if width >= sw - 4 and height >= sh - 4:
                    result.append((width * height, hwnd))
            except Exception:
                continue
    except Exception:
        return []
    result.sort(reverse=True)
    return [hwnd for _area, hwnd in result]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


def _print_window_image(hwnd: int, width: int, height: int) -> Image.Image | None:
    """PrintWindow(PW_RENDERFULLCONTENT) 抓窗口画面 → PIL Image（失败返回 None）。"""
    try:
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
        user32.PrintWindow.restype = wintypes.BOOL
        hdc_screen = user32.GetDC(0)
        if not hdc_screen:
            return None
        hdc = gdi32.CreateCompatibleDC(hdc_screen)
        bmp = gdi32.CreateCompatibleBitmap(hdc_screen, int(width), int(height))
        if not hdc or not bmp:
            return None
        gdi32.SelectObject(hdc, bmp)
        user32.PrintWindow(wintypes.HWND(hwnd), hdc, 2)  # PW_RENDERFULLCONTENT
        bi = _BITMAPINFOHEADER()
        bi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bi.biWidth = int(width)
        bi.biHeight = -int(height)
        bi.biPlanes = 1
        bi.biBitCount = 32
        bi.biCompression = 0
        buf = ctypes.create_string_buffer(int(width) * int(height) * 4)
        got = gdi32.GetDIBits(hdc, bmp, 0, int(height), buf,
                              ctypes.byref(bi), 0)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(hdc)
        user32.ReleaseDC(0, hdc_screen)
        if not got:
            return None
        return Image.frombuffer("RGBA", (int(width), int(height)), buf.raw,
                                "raw", "BGRA", 0, 1).convert("RGB")
    except Exception:
        return None


def _nonblack_ratio(img: Image.Image, step: int = 8) -> float:
    """粗略判断画面是否为空（全黑）——避免把不渲染的 D3D/CEF 窗口当壁纸。"""
    try:
        small = img.resize((32, 18))
        px = list(small.get_flattened_data() if hasattr(small, "get_flattened_data")
                  else small.getdata())
        total = len(px)
        if not total:
            return 0.0
        bright = sum(1 for p in px if (p[0] + p[1] + p[2]) > 36)
        return bright / total
    except Exception:
        return 0.0


def _image_hash(img: Image.Image) -> bytes:
    """缩略图哈希，用于判断动态壁纸画面是否变化。"""
    try:
        return img.resize((48, 27)).tobytes()
    except Exception:
        return b""

# 渲染参数（可用设置覆盖）
DEFAULT_TINT = (16, 18, 24)
DEFAULT_TINT_STRENGTH = 0.66
DEFAULT_BLUR = 22
DEFAULT_RADIUS = 24
DEFAULT_HIGHLIGHT = 0.16
DEFAULT_BORDER = 0.22
DEFAULT_SATURATION = 1.18    # 玻璃内壁纸饱和度增强（macOS 毛玻璃的通透感）
DEFAULT_BRIGHTNESS = 1.05


# ---------------------------------------------------------------- Win32 工具


def _dpi_aware() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def screen_size() -> tuple[int, int]:
    """主显示器物理分辨率（进程需 DPI aware）。"""
    user32 = ctypes.windll.user32
    return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def _wallpaper_path() -> str:
    """当前壁纸文件路径（Spotlight/幻灯片时为当前图片；纯色则为空）。"""
    try:
        user32 = ctypes.windll.user32
        buf = ctypes.create_unicode_buffer(1024)
        ok = user32.SystemParametersInfoW(_SPI_GETDESKWALLPAPER, 1024, buf, 0)
        if ok and buf.value and os.path.isfile(buf.value):
            return buf.value
    except Exception:
        pass
    return ""


def _desktop_values() -> tuple[int, int, tuple[int, int, int]]:
    """读取壁纸适配方式与桌面底色。"""
    style, tile = _STYLE_FILL, 0
    color = (24, 26, 32)
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop") as key:
            try:
                style = int(winreg.QueryValueEx(key, "WallpaperStyle")[0])
            except (FileNotFoundError, ValueError, OSError):
                pass
            try:
                tile = int(winreg.QueryValueEx(key, "TileWallpaper")[0])
            except (FileNotFoundError, ValueError, OSError):
                pass
    except OSError:
        pass
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Control Panel\Colors") as key:
            raw = str(winreg.QueryValueEx(key, "Background")[0]).split()
            if len(raw) == 3:
                color = tuple(int(float(v)) for v in raw)
    except (OSError, ValueError):
        pass
    return style, tile, color  # type: ignore[return-value]


def _build_wallpaper_screen(image: Image.Image, style: int, tile: int,
                            screen: tuple[int, int],
                            desktop_color: tuple[int, int, int]) -> Image.Image:
    """把壁纸文件按 Windows 的适配方式铺到主屏幕尺寸（RGB）。"""
    sw, sh = screen
    iw, ih = image.size
    if iw <= 0 or ih <= 0:
        return Image.new("RGB", screen, desktop_color)

    if tile:  # 平铺（忽略样式）
        canvas = Image.new("RGB", screen, desktop_color)
        for y in range(0, sh, ih):
            for x in range(0, sw, iw):
                canvas.paste(image, (x, y))
        return canvas

    if style == _STYLE_STRETCH:
        return image.resize(screen, Image.LANCZOS)

    if style in (_STYLE_FIT, 4):  # Fit / 适应
        scale = min(sw / iw, sh / ih)
        size = (max(1, int(iw * scale)), max(1, int(ih * scale)))
        canvas = Image.new("RGB", screen, desktop_color)
        canvas.paste(image.resize(size, Image.LANCZOS),
                     ((sw - size[0]) // 2, (sh - size[1]) // 2))
        return canvas

    if style in (0,):  # 居中 / 居中平铺
        canvas = Image.new("RGB", screen, desktop_color)
        canvas.paste(image, ((sw - iw) // 2, (sh - ih) // 2))
        return canvas

    # Fill（默认 10）与 Span：等比放大到覆盖屏幕后居中裁切
    scale = max(sw / iw, sh / ih)
    size = (max(1, int(iw * scale + 0.5)), max(1, int(ih * scale + 0.5)))
    canvas = image.resize(size, Image.LANCZOS)
    left = max(0, (size[0] - sw) // 2)
    top = max(0, (size[1] - sh) // 2)
    return canvas.crop((left, top, left + sw, top + sh))


def _rounded_mask(width: int, height: int, radius: int, supersample: int = 4) -> Image.Image:
    """超采样绘制圆角遮罩（L），边缘自带抗锯齿（带缓存）。"""
    radius = max(0, min(int(radius), min(width, height) // 2))
    key = ("round", int(width), int(height), radius, int(supersample))
    cached = _MASK_CACHE.get(key)
    if cached is not None:
        return cached
    if radius <= 0:
        mask = Image.new("L", (width, height), 255)
    else:
        ss = max(1, int(supersample))
        mask = Image.new("L", (width * ss, height * ss), 0)
        draw = ImageDraw.Draw(mask)
        draw.rounded_rectangle(
            [0, 0, width * ss - 1, height * ss - 1],
            radius=radius * ss, fill=255)
        mask = mask.resize((width, height), Image.LANCZOS)
    if len(_MASK_CACHE) > 24:
        _MASK_CACHE.clear()
    _MASK_CACHE[key] = mask
    return mask


def _highlight_mask(width: int, height: int, strength: float) -> Image.Image:
    """左上角柔和白色高光遮罩（预混用，带缓存）。"""
    if strength <= 0:
        return Image.new("L", (width, height), 0)
    key = ("hl", int(width), int(height), round(float(strength), 3))
    cached = _MASK_CACHE.get(key)
    if cached is not None:
        return cached
    # 2×2 四角灰度 → 双线性放大，得到左上亮、右下暗的柔和对角渐变
    base = Image.new("L", (2, 2))
    base.putpixel((0, 0), int(255 * strength))
    base.putpixel((1, 0), int(255 * strength * 0.45))
    base.putpixel((0, 1), int(255 * strength * 0.35))
    base.putpixel((1, 1), 0)
    mask = base.resize((width, height), Image.BILINEAR)
    if len(_MASK_CACHE) > 24:
        _MASK_CACHE.clear()
    _MASK_CACHE[key] = mask
    return mask


def _border_mask(width: int, height: int, radius: int, strength: float,
                 supersample: int = 4) -> Image.Image:
    """1px 亮边遮罩（沿圆角矩形描边，4× 超采样后缩小，避免圆角处出现锯齿）。"""
    if strength <= 0 or width < 4 or height < 4:
        return Image.new("L", (width, height), 0)
    key = ("bd", int(width), int(height), int(radius), round(float(strength), 3))
    cached = _MASK_CACHE.get(key)
    if cached is not None:
        return cached
    ss = max(1, int(supersample))
    mask = Image.new("L", (width * ss, height * ss), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle([0, 0, width * ss - 1, height * ss - 1],
                           radius=max(0, min(radius, min(width, height) // 2)) * ss,
                           outline=int(255 * strength), width=2 * ss)
    mask = mask.resize((width, height), Image.LANCZOS)
    # 轻微模糊，进一步融合到玻璃上，避免 1px 硬边
    mask = mask.filter(ImageFilter.GaussianBlur(0.35))
    if len(_MASK_CACHE) > 24:
        _MASK_CACHE.clear()
    _MASK_CACHE[key] = mask
    return mask


# ---------------------------------------------------------------- 壁纸缓存


class WallpaperBackdrop:
    """壁纸读取/缓存 + 玻璃卡片渲染。线程安全（可在工作线程预渲染）。

    壁纸来源优先级：
    1. 动态壁纸（Wallpaper Engine / Lively 等）→ 直接从桌面壳层全屏渲染窗口
       PrintWindow 抓真实画面（不含桌面图标）——否则系统壁纸文件会和真实桌面
       对不上，圆角边缘会出现亮色镶边/锯齿；
    2. 普通静态壁纸 → 系统壁纸文件（按 Windows 适配方式铺满屏幕）。
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._image: Image.Image | None = None   # 已铺满主屏幕的壁纸（RGB）
        self._key: tuple | None = None
        self._fail_at = 0.0
        self._check_at = 0.0
        self._dynamic = False        # 当前壁纸是否来自桌面壳层截图
        self._dyn_hwnd = 0           # 动态壁纸绘制窗口
        self._dyn_hash = b""
        self._probing = threading.Lock()
        self.last_render_ms = 0.0
        self._version = 0            # 壁纸画面版本号（GlassBackdrop 用来判断是否重绘）

    @property
    def version(self) -> int:
        return self._version

    # ---------- 壁纸 ----------

    def _current_key(self) -> tuple:
        path = _wallpaper_path()
        try:
            mtime = os.path.getmtime(path) if path else 0.0
        except OSError:
            mtime = 0.0
        return (path, mtime, screen_size())

    def _capture_dynamic(self) -> Image.Image | None:
        """抓桌面壳层的真实壁纸画面（动态壁纸）；无动态壁纸返回 None。"""
        sw, sh = screen_size()
        if self._dyn_hwnd:
            img = _print_window_image(self._dyn_hwnd, sw, sh)
            if img is not None and _nonblack_ratio(img) > 0.3:
                return img
            self._dyn_hwnd = 0
        for hwnd in _desktop_layer_candidates():
            img = _print_window_image(hwnd, sw, sh)
            if img is None:
                continue
            if _nonblack_ratio(img) > 0.3:
                self._dyn_hwnd = hwnd
                return img
        return None

    def _load_static(self, force: bool = False) -> Image.Image | None:
        """从系统壁纸文件生成屏幕尺寸壁纸（普通静态壁纸）。"""
        key = self._current_key()
        if not force and self._image is not None and key == self._key:
            return self._image
        path = key[0]
        try:
            if not path:
                raise FileNotFoundError("no wallpaper file")
            style, tile, color = _desktop_values()
            with Image.open(path) as raw:
                raw = raw.convert("RGB")
            image = _build_wallpaper_screen(raw, style, tile, key[2], color)
        except Exception:
            self._fail_at = time.time() + 30
            return self._image
        self._image = image
        self._key = key
        self._dynamic = False
        self._version += 1
        return self._image

    def full_image(self, force: bool = False) -> Image.Image | None:
        """返回铺满主屏幕的壁纸图像；不可用时返回 None。"""
        now = time.time()
        with self._lock:
            # 动态壁纸缓存：抓取较重（~100-200ms），只在首次/强制/后台探测时更新
            if self._dynamic and self._image is not None and not force:
                return self._image
            if (not force and self._image is not None and not self._dynamic
                    and now - self._check_at < 15):
                return self._image
            self._check_at = now
            # 1) 优先动态壁纸真实画面
            try:
                dyn = self._capture_dynamic()
            except Exception:
                dyn = None
            if dyn is not None:
                self._image = dyn
                self._dynamic = True
                self._dyn_hash = _image_hash(dyn)
                self._key = ("dynamic",)
                self._version += 1
                return self._image
            # 2) 普通静态壁纸文件
            return self._load_static(force=force)

    def probe_and_refresh(self) -> bool:
        """后台低频探测壁纸是否变化；变化则更新缓存并返回 True。

        动态壁纸抓一帧缩略图哈希比较；静态壁纸只比较文件路径/mtime（很便宜）。
        """
        if not self._probing.acquire(blocking=False):
            return False
        try:
            candidates = _desktop_layer_candidates()
            if candidates or self._dynamic:
                dyn = self._capture_dynamic() if candidates else None
                if dyn is None:
                    # 动态壁纸源消失（Wallpaper Engine 关闭等）→ 回退静态壁纸
                    if self._dynamic:
                        with self._lock:
                            self._dynamic = False
                            self._dyn_hwnd = 0
                            self._key = None
                            self._image = None
                        self._load_static(force=True)
                        return True
                    return False
                digest = _image_hash(dyn)
                if digest != self._dyn_hash:
                    with self._lock:
                        self._image = dyn
                        self._dynamic = True
                        self._dyn_hash = digest
                        self._key = ("dynamic",)
                        self._version += 1
                    return True
                return False
            key = self._current_key()
            if self._image is None or self._dynamic or key != self._key:
                with self._lock:
                    self._key = None
                    self._dynamic = False
                self._load_static(force=True)
                return True
            return False
        except Exception:
            return False
        finally:
            self._probing.release()


    # ---------- 渲染 ----------

    def render_card(self, x: int, y: int, width: int, height: int,
                    radius: int = DEFAULT_RADIUS,
                    blur: int = DEFAULT_BLUR,
                    tint: tuple[int, int, int] = DEFAULT_TINT,
                    tint_strength: float = DEFAULT_TINT_STRENGTH,
                    highlight: float = DEFAULT_HIGHLIGHT,
                    border: float = DEFAULT_BORDER,
                    saturation: float = DEFAULT_SATURATION,
                    brightness: float = DEFAULT_BRIGHTNESS) -> Image.Image | None:
        """渲染一张玻璃卡片（RGB）。卡片外区域为 MAGIC 色（Tk 透明色键）。

        x/y 为窗口左上角在屏幕上的物理坐标；width/height/radius 为物理像素。
        """
        width = max(8, int(width))
        height = max(8, int(height))
        radius = max(0, int(radius))
        full = self.full_image()
        if full is None:
            return self.render_solid_card(width, height, radius)

        sw, sh = full.size
        left = min(max(0, int(x)), max(0, sw - 1))
        top = min(max(0, int(y)), max(0, sh - 1))
        right = min(sw, left + width)
        bottom = min(sh, top + height)
        crop = full.crop((left, top, right, bottom))
        if crop.size != (width, height):    # 窗口跨出屏幕时补边
            canvas = Image.new("RGB", (width, height), _MAGIC_RGB)
            canvas.paste(crop, (0, 0))
            crop = canvas

        t0 = time.perf_counter()
        blurred = crop.filter(ImageFilter.GaussianBlur(max(0.0, float(blur))))
        # 毛玻璃通透感：壁纸颜色略增强（macOS vibrancy 质感）
        if saturation and abs(saturation - 1.0) > 0.01:
            from PIL import ImageEnhance

            blurred = ImageEnhance.Color(blurred).enhance(float(saturation))
        if brightness and abs(brightness - 1.0) > 0.01:
            from PIL import ImageEnhance

            blurred = ImageEnhance.Brightness(blurred).enhance(float(brightness))
        tint_img = Image.new("RGB", (width, height), tint)
        glass = Image.blend(blurred, tint_img, max(0.0, min(1.0, tint_strength)))

        # 左上高光（预混成不透明）
        hl = _highlight_mask(width, height, highlight)
        if highlight > 0:
            white = Image.new("RGB", (width, height), (255, 255, 255))
            glass = Image.composite(white, glass, hl.point(lambda v: v // 2))

        # 1px 亮边（预混）
        bd = _border_mask(width, height, radius, border)
        if border > 0:
            glass = Image.composite(Image.new("RGB", (width, height), (245, 247, 250)),
                                    glass, bd)

        # 圆角遮罩：边缘 AA 与壁纸原图预混（在桌面上边缘无锯齿）
        mask = _rounded_mask(width, height, radius)
        mask_bin = mask.point(lambda v: 255 if v > 0 else 0)
        blended = Image.composite(glass, crop, mask)   # 边缘像素 = 玻璃×α + 壁纸×(1-α)
        out = Image.composite(blended, Image.new("RGB", (width, height), _MAGIC_RGB),
                              mask_bin)
        self.last_render_ms = (time.perf_counter() - t0) * 1000.0
        return out

    def render_solid_card(self, width: int, height: int, radius: int,
                          tint: tuple[int, int, int] = (26, 29, 36)) -> Image.Image:
        """壁纸不可用时的兜底：深色渐变卡片（仍有圆角/描边）。"""
        width, height = max(8, int(width)), max(8, int(height))
        top = (min(255, tint[0] + 14), min(255, tint[1] + 16), min(255, tint[2] + 20))
        img = Image.new("RGB", (width, height))
        draw = ImageDraw.Draw(img)
        for yy in range(height):
            t = yy / max(1, height - 1)
            draw.line([(0, yy), (width, yy)],
                      fill=(int(top[0] + (tint[0] - top[0]) * t),
                            int(top[1] + (tint[1] - top[1]) * t),
                            int(top[2] + (tint[2] - top[2]) * t)))
        bd = _border_mask(width, height, radius, DEFAULT_BORDER)
        img = Image.composite(Image.new("RGB", (width, height), (245, 247, 250)), img, bd)
        mask = _rounded_mask(width, height, radius)
        out = Image.composite(img, Image.new("RGB", (width, height), _MAGIC_RGB), mask)
        return out


_BACKDROP: WallpaperBackdrop | None = None
_BACKDROP_LOCK = threading.Lock()


def get_backdrop() -> WallpaperBackdrop:
    """全局共享壁纸缓存（多个窗口/对话框共用）。"""
    global _BACKDROP
    with _BACKDROP_LOCK:
        if _BACKDROP is None:
            _BACKDROP = WallpaperBackdrop()
        return _BACKDROP


def glass_available() -> bool:
    """壁纸玻璃是否可用（Pillow 已装且能读到壁纸）。"""
    try:
        return get_backdrop().full_image() is not None
    except Exception:
        return False


def prewarm() -> None:
    """后台预热壁纸缓存（首次解码/缩放 ~150ms，避免主线程第一帧卡顿）。"""
    def worker() -> None:
        try:
            get_backdrop().full_image()
            # 顺便预热常用窗口尺寸的遮罩
            _rounded_mask(475, 700, 33)
            _highlight_mask(475, 700, DEFAULT_HIGHLIGHT)
        except Exception:
            pass

    threading.Thread(target=worker, name="glass-prewarm", daemon=True).start()


# ---------------------------------------------------------------- Tk 集成


class GlassBackdrop:
    """把一个 Tk 窗口的 Canvas 变成壁纸玻璃卡片背景。

    约定：调用方把 window 设为 overrideredirect + transparentcolor=MAGIC_BG，
    canvas 背景为 MAGIC_BG；本类在 canvas 上放一张 tag="glass_bg" 的图片，
    内容控件应画在图片之上（新建的 canvas item 默认就在上层）。
    """

    def __init__(self, window, canvas, radius_px: int = DEFAULT_RADIUS,
                 tint_strength: float = DEFAULT_TINT_STRENGTH,
                 blur_px: int = DEFAULT_BLUR,
                 update_interval_ms: int = 400,
                 solid_mode: bool = False):
        self.window = window
        self.canvas = canvas
        self.radius_px = int(radius_px)
        self.tint_strength = float(tint_strength)
        self.blur_px = max(1.0, float(blur_px))
        self.update_interval_ms = update_interval_ms
        self.solid_mode = bool(solid_mode)
        self._photo = None
        self._image_id = None
        self._after_id = None
        self._last_key: tuple | None = None
        self._backdrop_version = 0
        self._watch_id = None
        self.available = False

    # ---------- 渲染 ----------

    def _geometry(self) -> tuple[int, int, int, int]:
        win = self.window
        win.update_idletasks()
        x, y = win.winfo_rootx(), win.winfo_rooty()
        w, h = win.winfo_width(), win.winfo_height()
        if w <= 1:   # 还没映射时用请求尺寸兜底
            w = win.winfo_reqwidth()
        if h <= 1:
            h = win.winfo_reqheight()
        return int(x), int(y), int(w), int(h)

    def refresh(self, force: bool = False) -> bool:
        """按当前窗口位置/尺寸重绘玻璃背景。"""
        try:
            x, y, w, h = self._geometry()
            if w <= 8 or h <= 8:
                return False
            backdrop = get_backdrop()
            key = (x, y, w, h, self.radius_px, round(self.tint_strength, 3),
                   round(self.blur_px, 1), self.solid_mode)
            if not force and key == self._last_key and self._image_id is not None:
                return True
            if self.solid_mode:
                image = backdrop.render_solid_card(w, h, self.radius_px)
            else:
                image = backdrop.render_card(
                    x, y, w, h, self.radius_px,
                    blur=self.blur_px, tint_strength=self.tint_strength)
            if image is None:
                self.available = False
                return False
            # PIL.Image → Tk PhotoImage（优先 ImageTk，无 Pillow 扩展时用 PNG 字节兜底）
            photo = None
            try:
                from PIL import ImageTk

                photo = ImageTk.PhotoImage(image)
            except Exception:
                import base64
                import io
                import tkinter as tk

                buf = io.BytesIO()
                image.save(buf, format="PNG")
                photo = tk.PhotoImage(data=base64.b64encode(buf.getvalue()))
            if self._image_id is not None:
                self.canvas.delete(self._image_id)
            self._image_id = self.canvas.create_image(0, 0, image=photo,
                                                      anchor="nw",
                                                      tags=("glass_bg",))
            self.canvas.tag_lower("glass_bg")
            self._photo = photo          # 保持引用防 GC
            self._last_key = key
            self._backdrop_version = backdrop.version
            self.available = True
            self._schedule_watch()
            return True
        except Exception:
            self.available = False
            return False

    # ---------- 自动刷新 ----------

    def schedule_refresh(self, delay_ms: int = 150) -> None:
        """节流刷新（拖动结束/位置变化后调用），避免连续拖动时忙等。"""
        if self._after_id is not None:
            try:
                self.window.after_cancel(self._after_id)
            except Exception:
                pass
        try:
            self._after_id = self.window.after(delay_ms, self._refresh_tick)
        except Exception:
            self._after_id = None

    def _refresh_tick(self) -> None:
        self._after_id = None
        self.refresh()

    def bind_move(self, widget=None) -> None:
        """窗口移动/缩放后自动重绘（节流）。"""
        target = widget or self.window
        try:
            target.bind("<Configure>", lambda _e: self.schedule_refresh(), add="+")
        except Exception:
            pass

    def invalidate(self) -> None:
        """壁纸变化/强制重绘。"""
        self._last_key = None
        self.refresh(force=True)

    # ---------- 壁纸变化监听 ----------

    def _schedule_watch(self) -> None:
        """每 60 秒检查一次壁纸是否变化（Spotlight/幻灯片壁纸会自动更新）。"""
        if self._watch_id is not None:
            return
        try:
            self._watch_id = self.window.after(60000, self._watch_backdrop)
        except Exception:
            self._watch_id = None

    def _watch_backdrop(self) -> None:
        """每 60 秒后台探测壁纸变化（动态壁纸抓帧哈希/静态壁纸 mtime）。"""
        self._watch_id = None

        def worker() -> None:
            try:
                changed = get_backdrop().probe_and_refresh()
            except Exception:
                changed = False
            try:
                self.window.after(0, lambda: self._after_watch(changed))
            except Exception:
                pass

        try:
            threading.Thread(target=worker, name="glass-watch",
                             daemon=True).start()
        except Exception:
            self._schedule_watch()

    def _after_watch(self, changed: bool) -> None:
        try:
            if changed:
                self._last_key = None
                self.refresh(force=True)
        except Exception:
            pass
        self._schedule_watch()

    def destroy(self) -> None:
        if self._after_id is not None:
            try:
                self.window.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        if self._watch_id is not None:
            try:
                self.window.after_cancel(self._watch_id)
            except Exception:
                pass
            self._watch_id = None
        if self._image_id is not None:
            try:
                self.canvas.delete(self._image_id)
            except Exception:
                pass
            self._image_id = None
        self._photo = None


class WallpaperStage:
    """铺满主屏的「桌面壁纸舞台」窗口（仅用于截图/演示）。

    截图模式下先显示它，再把 App 窗口放在上面，这样玻璃卡片的透明圆角外
    会露出真实壁纸，截出来就像 macOS 桌面小组件截图。
    """

    def __init__(self, master, image: Image.Image | None = None):
        import tkinter as tk

        self.top = tk.Toplevel(master)
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", False)
        self.top.configure(bg="#101216")
        self._photo = None
        self._canvas = None
        self._shown = False
        try:
            sw, sh = screen_size()
            self.top.geometry(f"{sw}x{sh}+0+0")
            self._canvas = tk.Canvas(self.top, width=sw, height=sh,
                                     bg="#101216", highlightthickness=0)
            self._canvas.pack(fill="both", expand=True)
            img = image or get_backdrop().full_image()
            if img is not None:
                try:
                    from PIL import ImageTk

                    self._photo = ImageTk.PhotoImage(img)
                except Exception:
                    import base64
                    import io

                    buf = io.BytesIO()
                    img.save(buf, format="PNG")
                    self._photo = tk.PhotoImage(
                        data=base64.b64encode(buf.getvalue()))
                self._canvas.create_image(0, 0, image=self._photo, anchor="nw")
            self.top.update_idletasks()
        except Exception:
            pass

    def show(self) -> None:
        try:
            self.top.deiconify()
            self.top.lift()
            self.top.update_idletasks()
            self._shown = True
        except Exception:
            pass

    def destroy(self) -> None:
        try:
            self.top.destroy()
        except Exception:
            pass
        self._photo = None


# ---------------------------------------------------------------- 自检预览


def self_test(out_path: str = "shots/glass_preview.png") -> bool:
    """渲染一张示例玻璃卡片窗口并截图（开发自检用，不参与应用运行）。"""
    import tkinter as tk

    _dpi_aware()
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    sw, sh = screen_size()
    w, h = 380, 540          # 物理像素示例
    x, y = sw - w - 160, max(40, (sh - h) // 2)
    root.geometry(f"{w}x{h}+{x}+{y}")
    root.configure(bg=MAGIC_BG)
    root.attributes("-transparentcolor", MAGIC_BG)
    root.update_idletasks()
    canvas = tk.Canvas(root, width=w, height=h, bg=MAGIC_BG, highlightthickness=0)
    canvas.place(x=0, y=0)
    glass = GlassBackdrop(root, canvas, radius_px=30)
    ok = glass.refresh()
    print("glass available:", ok, "render ms:", round(get_backdrop().last_render_ms, 1))

    try:
        from ui.fonts import detect, font

        detect(root)
        family = font(15, "semibold")[0]
    except Exception:
        family = "MiSans"
    canvas.create_text(28, 26, text="作业倒计时", fill="#F5F6F8",
                       font=(family, 15), anchor="nw")
    canvas.create_text(w - 28, 30, text="11月8日 · 周六", fill="#B9C0CC",
                       font=(family, 9), anchor="ne")
    canvas.create_text(28, 120, text="第十周作业", fill="#FFFFFF",
                       font=(family, 14), anchor="nw")
    canvas.create_text(28, 160, text="1天 08:59:40", fill="#FFD166",
                       font=(family, 30), anchor="nw")
    root.update_idletasks()
    root.update()
    try:
        from PIL import ImageGrab

        time.sleep(0.3)
        img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        img.save(out_path)
        print("saved", out_path, img.size)
    except Exception as exc:
        print("screenshot failed:", exc)
    root.destroy()
    return ok


if __name__ == "__main__":
    self_test()
