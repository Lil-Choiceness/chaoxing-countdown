# -*- coding: utf-8 -*-
"""作业倒计时 —— 桌面小窗入口。

用法::

    python app.py                              # 真实模式（需要 core.service 已就绪）
    python app.py --demo                       # 演示模式（MockController 假数据）
    python app.py --mini                       # 以迷你模式启动
    python app.py --demo --screenshot shots/ui_demo.png          # 2.5s 后截图并退出
    python app.py --demo --mini --screenshot shots/ui_mini.png
    python app.py --demo --screenshot-settings shots/ui_settings.png

真实控制器由 ``core.service.ChaoxingController`` 延迟导入；如果该模块
尚未就绪 / 初始化失败，界面会显示「核心模块未就绪」而不是崩溃。
"""
from __future__ import annotations

import argparse
import ctypes
import os
import sys
import time
import tkinter as tk
from ctypes import wintypes
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# 打包成 exe 后：__file__ 在 PyInstaller 临时解包目录里，数据/截图等可写目录
# 应该用 exe 所在目录（便携模式），而不是临时目录。
FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    BASE_DIR = Path(sys.executable).resolve().parent

from core.models import (  # noqa: E402  （先确保 sys.path 里能找到 core）
    DEFAULT_SETTINGS,
    LoginState,
    ScanProgress,
    ScanResult,
    now_cn,
)
from core import settings as settings_mod  # noqa: E402
from ui import backdrop, fonts, theme  # noqa: E402
from ui.widget import CountdownApp  # noqa: E402

DATA_DIR = settings_mod.DATA_DIR

# 单实例：Windows 命名互斥量（Local 作用域，多用户互不干扰）
MUTEX_NAME = r"Local\ChaoxingCountdownWidget_v1"
_SHOW_REQUEST_NAME = "show.request"


def _acquire_single_instance():
    """返回 (mutex_handle, is_first)。句柄需要保持引用直到进程退出。"""
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL,
                                          wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        handle = kernel32.CreateMutexW(None, True, MUTEX_NAME)
        first = ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS
        return handle, bool(first)
    except Exception:
        return None, True


def _show_request_path() -> str:
    try:
        from core import settings as settings_mod

        settings_mod.ensure_dirs()
        return os.path.join(settings_mod.DATA_DIR, _SHOW_REQUEST_NAME)
    except Exception:
        return os.path.join(DATA_DIR, _SHOW_REQUEST_NAME)


def _request_existing_show() -> None:
    """第二个实例启动时：给已在运行的实例发「显示窗口」信号后退出。"""
    try:
        path = _show_request_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(str(int(time.time())))
    except Exception:
        pass


# ---------------------------------------------------------------- 控制器
class NullController:
    """核心模块不可用时的占位控制器：界面照常显示，不崩溃。"""

    is_placeholder = True

    def __init__(self, message: str = "核心模块未就绪", settings: dict | None = None):
        self.message = str(message or "核心模块未就绪")
        self.settings = dict(DEFAULT_SETTINGS)
        if settings:
            self.settings.update(dict(settings))
        self.settings["demo_mode"] = False

    def get_cached(self):
        return None

    def scan(self, progress=None, cancelled=None) -> ScanResult:
        if progress is not None:
            try:
                progress(ScanProgress(stage="done", current=0, total=0,
                                      message=self.message))
            except Exception:
                pass
        return ScanResult(errors=[self.message], message=self.message,
                          scanned_at=now_cn())

    def login(self, phone: str, password: str) -> LoginState:
        return LoginState(False, self.message)

    def status(self) -> LoginState:
        return LoginState(False, self.message)

    def logout(self) -> None:
        pass

    def save_settings(self, changes: dict) -> dict:
        self.settings.update(dict(changes or {}))
        return dict(self.settings)

    def close(self) -> None:
        pass


def _make_real_controller(settings: dict | None = None):
    """延迟导入真实控制器；兼容几种构造签名。返回 (controller, core_ready, message)。"""
    try:
        from core.service import ChaoxingController  # 延迟导入：可能还没写好
    except Exception as exc:
        message = f"核心模块未就绪：{exc}"
        return NullController(message, settings), False, message

    errors: list[str] = []
    attempts = (
        lambda: ChaoxingController(),
        lambda: ChaoxingController(DATA_DIR),
        lambda: ChaoxingController(config_dir=DATA_DIR),
    )
    for attempt in attempts:
        try:
            controller = attempt()
        except TypeError as exc:  # 构造签名不匹配，换下一种
            errors.append(str(exc))
            continue
        except Exception as exc:
            message = f"核心模块初始化失败：{exc}"
            return NullController(message, settings), False, message
        return controller, True, ""
    message = "核心模块初始化失败" + (f"：{errors[-1]}" if errors else "")
    return NullController(message, settings), False, message


def make_controller(demo: bool, settings: dict | None = None,
                    honor_saved: bool = True):
    """控制器工厂：返回 (controller, core_ready, message)。

    honor_saved=True 时，启动阶段会尊重磁盘上保存的 demo_mode（上次退出前
    停留在演示模式，则本次也用演示数据）；设置窗里显式切换时必须传 False，
    严格按用户选择创建控制器，避免来回切换死循环。
    """
    if demo:
        from core.mock import MockController
        controller = MockController()
        if settings:
            try:
                controller.save_settings(dict(settings))
            except Exception:
                pass
        return controller, True, ""
    controller, ready, message = _make_real_controller(settings)
    # 上次在设置里勾选了「演示模式」→ 本次启动也用演示控制器（真实模块可能没登录态）
    if ready and honor_saved:
        try:
            saved = dict(getattr(controller, "settings", None) or {})
            if saved.get("demo_mode"):
                from core.mock import MockController
                mock = MockController()
                mock.save_settings(saved)
                try:
                    controller.close()
                except Exception:
                    pass
                return mock, True, ""
        except Exception:
            pass
    return controller, ready, message


# ---------------------------------------------------------------- 截图自检
def _resolve_path(path: str) -> str:
    target = Path(path)
    if not target.is_absolute():
        target = BASE_DIR / target
    return str(target)


def _grab_window(widget, path: str) -> bool:
    """截取窗口矩形区域（PIL 仅在此处懒加载，失败不影响正常启动）。"""
    try:
        from PIL import ImageGrab
    except Exception as exc:
        print(f"[screenshot] Pillow 不可用，跳过截图：{exc}", file=sys.stderr)
        return False
    try:
        widget.update_idletasks()
        widget.update()
        x, y = widget.winfo_rootx(), widget.winfo_rooty()
        width, height = widget.winfo_width(), widget.winfo_height()
        img = ImageGrab.grab(bbox=(x, y, x + width, y + height), all_screens=True)
        path = _resolve_path(path)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        img.save(path)
        print(f"[screenshot] 已保存 {path}（{img.size[0]}x{img.size[1]}）")
        return True
    except Exception as exc:
        print(f"[screenshot] 截图失败：{exc}", file=sys.stderr)
        return False


def _finish_screenshot(root, app: CountdownApp, path: str,
                       kind: str = "main", stage=None) -> None:
    # 截图：临时解除桌面层锁定（否则壁纸舞台会盖住窗口），并冻结悬停态
    try:
        app.prepare_screenshot_layer()
    except Exception:
        pass
    try:
        app._suppress_hover = True
        if getattr(app, "_ui", None) is not None:
            app._ui.suppress_hover = True
            app._ui.set_hover(None)
        app._set_top_buttons_visible(False)
    except Exception:
        pass
    widget = root
    if kind == "settings":
        candidate = app.settings_window
        if candidate is root:
            print("[screenshot] 设置窗未打开，改为截取主窗", file=sys.stderr)
        else:
            widget = candidate
            _hide_window(root)          # 主窗透明，设置窗圆角外露出壁纸
            _raise_window(widget)
    elif kind == "qr":
        candidate = app.qr_window
        if candidate is root:
            print("[screenshot] 扫码登录窗未打开，改为截取主窗", file=sys.stderr)
        else:
            widget = candidate
            _hide_window(root)
            settings_win = app.settings_window
            if settings_win is not root:
                _hide_window(settings_win)
            _raise_window(widget)
    else:
        _raise_window(root)

    def _capture() -> None:
        _grab_window(widget, path)
        _destroy_stage(stage)
        try:
            app.close()
        except Exception:
            pass

    try:
        widget.update_idletasks()
        widget.update()
    except tk.TclError:
        pass
    try:
        root.after(180, _capture)
    except tk.TclError:
        _capture()


# ---------------------------------------------------------------- 截图舞台
def _create_wallpaper_stage(root):
    """截图用「壁纸舞台」：铺满屏幕、显示真实壁纸的底层 Toplevel。

    让 app 窗口悬浮在壁纸上，玻璃圆角外就是壁纸，截图才有 macOS 桌面感。
    先置顶以保证盖住桌面上的其他窗口，随后调用方会把 app 窗口抬到舞台之上。
    """
    try:
        screen_w, screen_h = backdrop.screen_size()
    except Exception:
        screen_w, screen_h = root.winfo_screenwidth(), root.winfo_screenheight()
    stage = tk.Toplevel(root)
    try:
        stage.overrideredirect(True)
    except tk.TclError:
        pass
    stage.geometry(f"{int(screen_w)}x{int(screen_h)}+0+0")
    stage.configure(bg="#101318")
    canvas = tk.Canvas(stage, width=int(screen_w), height=int(screen_h),
                       bg="#101318", bd=0, highlightthickness=0, takefocus=0)
    canvas.pack(fill="both", expand=True)
    photo = None
    try:
        image = backdrop.full_wallpaper_image()
    except Exception:
        image = None
    if image is not None:
        try:
            import base64
            import io
            buf = io.BytesIO()
            image.save(buf, format="PNG")
            photo = tk.PhotoImage(data=base64.b64encode(buf.getvalue()))
            canvas.create_image(0, 0, anchor="nw", image=photo)
        except Exception as exc:
            print(f"[screenshot] 壁纸舞台渲染失败：{exc}", file=sys.stderr)
            photo = None
    stage._wallpaper_photo = photo      # 防止 PhotoImage 被 GC
    try:
        stage.attributes("-topmost", True)
        stage.update_idletasks()
    except tk.TclError:
        pass
    return stage


def _raise_window(widget) -> None:
    try:
        widget.lift()
        widget.attributes("-topmost", True)
    except tk.TclError:
        pass


def _hide_window(widget) -> None:
    try:
        widget.attributes("-alpha", 0.0)
    except tk.TclError:
        pass


def _destroy_stage(stage) -> None:
    if stage is None:
        return
    try:
        stage.destroy()
    except tk.TclError:
        pass


# ---------------------------------------------------------------- 入口
def parse_args(argv=None):
    parser = argparse.ArgumentParser(prog="app.py", description="学习通作业截止倒计时桌面小窗")
    parser.add_argument("--demo", action="store_true",
                        help="演示模式：使用 core.mock.MockController 假数据")
    parser.add_argument("--mini", action="store_true", help="以迷你模式启动")
    parser.add_argument("--screenshot", metavar="PATH", default=None,
                        help="启动 2.5 秒后截取主窗到 PATH 并退出")
    parser.add_argument("--screenshot-settings", metavar="PATH", default=None,
                        help="打开设置窗并截图到 PATH 后退出")
    parser.add_argument("--screenshot-qr", metavar="PATH", default=None,
                        help="打开设置窗并自动弹出扫码登录窗，截图到 PATH 后退出")
    parser.add_argument("--no-glass", action="store_true",
                        help="强制纯色卡片（关闭壁纸毛玻璃，用于兼容回归）")
    parser.add_argument("--tray-check", action="store_true",
                        help=argparse.SUPPRESS)   # 打包自检：托盘折叠/恢复并写结果
    parser.add_argument("--font-check", action="store_true",
                        help=argparse.SUPPRESS)   # 打包自检：内置字体注册结果
    parser.add_argument("--telemetry-check", action="store_true",
                        help=argparse.SUPPRESS)   # 打包自检：匿名统计配置（不发送）
    return parser.parse_args(argv)


def _write_telemetry_check() -> None:
    """隐藏自检：匿名统计的配置/本地状态（不发起任何网络请求）。"""
    import json

    from core import telemetry as telemetry_mod

    try:
        info = telemetry_mod.check_report()
    except Exception as exc:
        info = {"configured": False, "error": str(exc)}
    out = os.path.join(settings_mod.DATA_DIR, "telemetry_check.json")
    try:
        settings_mod.ensure_dirs()
        with open(out, "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, indent=2)
        print("[telemetry-check]", out, json.dumps(info, ensure_ascii=False)[:400])
    except OSError:
        print("[telemetry-check] 写入失败", out, file=sys.stderr)


def _schedule_tray_check(app) -> None:
    """隐藏自检：托盘是否创建、折叠/恢复是否生效，结果写 data/tray_check.txt。"""
    out = os.path.join(DATA_DIR, "tray_check.txt")

    def write(line: str) -> None:
        try:
            settings_mod.ensure_dirs()
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with open(out, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    def phase1() -> None:
        tray = getattr(app, "_tray", None)
        write("tray=%s icon=%s viewable=%s" % (
            bool(tray), bool(getattr(tray, "_icon", None)),
            bool(app.root.winfo_viewable())))
        app.hide_to_tray()
        app.root.after(1200, phase2)

    def phase2() -> None:
        write("hidden viewable=%s flag=%s" % (
            bool(app.root.winfo_viewable()), bool(app._hidden_to_tray)))
        app.toggle_from_tray()
        app.root.after(900, phase3)

    def phase3() -> None:
        write("restored viewable=%s flag=%s" % (
            bool(app.root.winfo_viewable()), bool(app._hidden_to_tray)))
        app.close()

    app.root.after(2200, phase1)


def _ensure_stdio() -> None:
    """windowed 打包版没有控制台：把 stdout/stderr 指到 data/app.log，避免 print 崩溃并保留排障日志。"""
    for name in ("stdout", "stderr"):
        if getattr(sys, name, None) is not None:
            continue
        stream = None
        try:
            settings_mod.ensure_dirs()
            stream = open(os.path.join(settings_mod.DATA_DIR, "app.log"), "a",
                          encoding="utf-8", buffering=1)
        except Exception:
            try:
                stream = open(os.devnull, "w", encoding="utf-8")
            except Exception:
                stream = None
        if stream is not None:
            try:
                setattr(sys, name, stream)
            except Exception:
                pass


def _write_font_check(root, bundled: dict) -> None:
    """隐藏自检：内置字体是否注册成功 + Tk 实际解析到的字体家族（写 font_check.txt）。"""
    import json

    from ui import fonts as fonts_mod

    docs_bundled = {}
    try:
        base = Path(getattr(sys, "_MEIPASS", str(BASE_DIR)))
        for name in ("使用说明.txt", "第三方说明与许可.txt"):
            docs_bundled[name] = (base / "assets" / "docs" / name).is_file()
    except Exception:
        pass
    data = {
        "frozen": FROZEN,
        "executable": sys.executable,
        "fonts_bundled": bundled,
        "docs_bundled": docs_bundled,
        "tk_families_has_misans": fonts_mod.has_misans(),
        "detected": fonts_mod.detect(root),
        "resolved_regular": fonts_mod.font(15),
        "resolved_semibold": fonts_mod.font(15, "semibold"),
        "platform": sys.platform,
    }
    out = os.path.join(settings_mod.DATA_DIR, "font_check.txt")
    try:
        settings_mod.ensure_dirs()
        with open(out, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print("[font-check]", out, json.dumps(data, ensure_ascii=False)[:300])
    except OSError:
        print("[font-check] 写入失败", out, file=sys.stderr)


def main(argv=None) -> int:
    args = parse_args(argv)
    screenshot_mode = bool(args.screenshot or args.screenshot_settings
                           or args.screenshot_qr)
    self_check_mode = bool(getattr(args, "tray_check", False)
                           or getattr(args, "font_check", False))
    _ensure_stdio()

    # 单实例：已在运行时，只给旧实例发「显示窗口」信号（托盘里会弹出），本次退出。
    # 自检（--font-check/--tray-check）是诊断入口，不受运行中的实例影响。
    mutex_handle = None
    if not screenshot_mode and not self_check_mode:
        mutex_handle, is_first = _acquire_single_instance()
        if not is_first:
            _request_existing_show()
            return 0

    # DPI 感知必须在创建 Tk() 之前设置；字体检测必须在 Tk 创建之后
    theme.setup_dpi_awareness()
    # 单 exe 版：把内置 MiSans 注册为进程私有字体（无需安装系统字体）
    bundled_fonts = fonts.register_bundled()
    root = tk.Tk()
    theme.init_scale(root)
    fonts.detect(root)

    if getattr(args, "font_check", False):
        _write_font_check(root, bundled_fonts)
        try:
            root.destroy()
        except tk.TclError:
            pass
        return 0

    if getattr(args, "telemetry_check", False):
        _write_telemetry_check()
        try:
            root.destroy()
        except tk.TclError:
            pass
        return 0

    # 显式切换控制器（设置窗勾选演示模式）严格按用户选择；
    # 启动时尊重磁盘里保存的 demo_mode（截图模式除外：截图严格按 --demo 参数）。
    controller_factory = lambda demo: make_controller(bool(demo), honor_saved=False)  # noqa: E731
    controller, core_ready, message = make_controller(bool(args.demo),
                                                      honor_saved=not screenshot_mode)
    if message and not core_ready:
        print(f"[core] {message}（界面将显示「核心模块未就绪」）", file=sys.stderr)

    start_mini = bool(args.mini)
    if not screenshot_mode:
        try:
            start_mini = start_mini or bool(controller.settings.get("mini"))
        except Exception:
            pass

    app = CountdownApp(root, controller, controller_factory=controller_factory,
                       core_ready=core_ready, start_mini=start_mini,
                       allow_auto_settings=not screenshot_mode and not self_check_mode,
                       force_solid=bool(args.no_glass),
                       screenshot_mode=screenshot_mode)

    if screenshot_mode:
        # 截图模式是临时实例：不要把它临时的窗口位置/尺寸/设置写回用户配置，
        # 否则会污染正在运行的小组件位置（之前出现过截图把窗口位置写歪的问题）。
        try:
            app._try_save_settings = lambda _changes: None  # type: ignore[assignment]
        except Exception:
            pass
    else:
        # 单实例联动：清掉遗留信号，并让第二个实例能唤起已折叠的窗口
        try:
            show_file = _show_request_path()
            if os.path.exists(show_file):
                os.remove(show_file)
            app.set_show_request_file(show_file)
        except Exception:
            pass

    if getattr(args, "tray_check", False):
        _schedule_tray_check(app)

    stage_box = [None]

    def setup_stage() -> None:
        stage_box[0] = _create_wallpaper_stage(root)
        _raise_window(root)

    if args.screenshot_qr:
        root.after(250, setup_stage)

        def capture_qr_login() -> None:
            app.open_settings()
            # 等设置窗映射完成，再自动弹出扫码登录窗（demo 模式即可看到占位二维码）
            root.after(150, app.open_qr_login)
            root.after(1700, lambda: _finish_screenshot(
                root, app, args.screenshot_qr, kind="qr", stage=stage_box[0]))
        root.after(1200, capture_qr_login)
    elif args.screenshot_settings:
        root.after(250, setup_stage)

        def capture_settings() -> None:
            app.open_settings()
            root.after(1700, lambda: _finish_screenshot(
                root, app, args.screenshot_settings, kind="settings",
                stage=stage_box[0]))
        root.after(800, capture_settings)
    elif args.screenshot:
        root.after(800, setup_stage)
        root.after(2500, lambda: _finish_screenshot(
            root, app, args.screenshot, kind="main", stage=stage_box[0]))

    try:
        root.mainloop()
    finally:
        app.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
