# -*- coding: utf-8 -*-
"""系统托盘（折叠到托盘 / 从托盘恢复 / 退出）。

Windows 使用 pystray（纯 ctypes 后端，不需要 pywin32），图标用 assets/app.ico；
打包后 assets 会一起放进 exe（sys._MEIPASS/assets）。pystray 缺失时自动禁用托盘，
主窗的「折叠」按钮退化为普通最小化，不影响主功能。
"""
from __future__ import annotations

import os
import sys
import threading
import webbrowser
from pathlib import Path

__all__ = ["TrayController", "tray_available", "resource_path"]


def resource_path(relative: str) -> str:
    """打包/源码两种模式的资源绝对路径。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return str(Path(base) / relative)
    return str(Path(__file__).resolve().parent.parent / relative)


def _load_icon_image():
    """优先用应用图标；失败时用 Pillow 画一个兜底图标。"""
    from PIL import Image, ImageDraw

    path = resource_path(os.path.join("assets", "app.ico"))
    try:
        if os.path.exists(path):
            with Image.open(path) as raw:
                image = raw.convert("RGBA")
                if image.size[0] < 32:
                    image = image.resize((64, 64), Image.LANCZOS)
                return image
    except Exception:
        pass
    # 兜底：深色圆角底 + 蓝色时钟
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([2, 2, 61, 61], radius=16, fill=(30, 34, 42, 255))
    draw.ellipse([14, 14, 50, 50], outline=(76, 141, 255, 255), width=4)
    draw.line([32, 32, 32, 21], fill=(255, 255, 255, 255), width=3)
    draw.line([32, 32, 42, 37], fill=(255, 255, 255, 255), width=3)
    return image


def tray_available() -> bool:
    try:
        import pystray  # noqa: F401

        return True
    except Exception:
        return False


def _docs_path(filename: str) -> str | None:
    """内嵌文档路径：打包版在 _MEIPASS/assets/docs，源码版在 packaging/。"""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    for path in (base / "assets" / "docs" / filename, base / "packaging" / filename):
        try:
            if path.is_file():
                return str(path)
        except OSError:
            pass
    return None


def open_doc(filename: str) -> bool:
    """用系统默认程序打开内嵌文档（如 使用说明.txt）。"""
    path = _docs_path(filename)
    if not path:
        return False
    try:
        os.startfile(path)   # noqa: S606 - Windows 桌面应用打开 txt
        return True
    except Exception:
        return False


def _landing_url() -> str:
    try:
        from core import telemetry
        return telemetry.landing_url()
    except Exception:
        return ""


class TrayController:
    """托盘图标与菜单。所有窗口操作都切回 Tk 主线程（root.after）。"""

    def __init__(self, app):
        self.app = app
        self._icon = None
        self._thread = None
        self._stopped = False

    # ---------- 生命周期 ----------

    def start(self) -> bool:
        if self._icon is not None:
            return True
        try:
            import pystray
        except Exception:
            return False
        try:
            image = _load_icon_image()
            menu = pystray.Menu(
                pystray.MenuItem("显示 / 隐藏窗口", self._toggle, default=True),
                pystray.MenuItem("立即刷新", self._refresh),
                pystray.MenuItem("打开设置", self._settings),
                pystray.Menu.SEPARATOR,
                *([pystray.MenuItem("打开官网 / 下载页", self._homepage)]
                  if _landing_url() else []),
                pystray.MenuItem("使用说明", self._docs_usage),
                pystray.MenuItem("关于与许可", self._docs_license),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("退出作业倒计时", self._quit),
            )
            self._icon = pystray.Icon("chaoxing_countdown", image,
                                      "作业倒计时", menu)
            self._thread = threading.Thread(target=self._run, name="tray-icon",
                                            daemon=True)
            self._thread.start()
            return True
        except Exception:
            self._icon = None
            return False

    def _run(self) -> None:
        try:
            if self._icon is not None:
                self._icon.run()
        except Exception:
            pass

    def stop(self) -> None:
        self._stopped = True
        icon = self._icon
        self._icon = None
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive() \
                and threading.current_thread() is not self._thread:
            try:
                self._thread.join(timeout=1.5)
            except Exception:
                pass
        self._thread = None

    def set_title(self, title: str) -> None:
        icon = self._icon
        if icon is None:
            return
        try:
            icon.title = title
            icon.update_menu()
        except Exception:
            pass

    def notify_hint(self, title: str, message: str) -> None:
        """可选托盘气泡（失败静默）。"""
        icon = self._icon
        if icon is None:
            return
        try:
            icon.notify(message, title)
        except Exception:
            pass

    # ---------- 菜单动作（pystray 线程 → Tk 主线程）----------

    def _on_ui(self, func) -> None:
        try:
            self.app.root.after(0, func)
        except Exception:
            pass

    def _toggle(self, _icon=None, _item=None) -> None:
        self._on_ui(self.app.toggle_from_tray)

    def _refresh(self, _icon=None, _item=None) -> None:
        self._on_ui(lambda: self.app.start_scan(manual=True))

    def _settings(self, _icon=None, _item=None) -> None:
        self._on_ui(self.app.open_settings)

    def _quit(self, _icon=None, _item=None) -> None:
        self._on_ui(self.app.close)

    def _docs_usage(self, _icon=None, _item=None) -> None:
        open_doc("使用说明.txt")

    def _docs_license(self, _icon=None, _item=None) -> None:
        open_doc("第三方说明与许可.txt")

    def _homepage(self, _icon=None, _item=None) -> None:
        url = _landing_url()
        if url:
            try:
                webbrowser.open(url)
            except Exception:
                pass
