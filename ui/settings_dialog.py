# -*- coding: utf-8 -*-
"""设置窗（玻璃卡片 420×580，macOS 版式）。

分组：账号 / 外观 / 刷新 / 其他；输入框为「Canvas 圆角底 + 无边框 Entry」，
按钮/开关/分段控件全部为 Canvas item（不遮挡玻璃）。功能沿用第一阶段：
密码登录、扫码登录、退出登录、刷新间隔、置顶、开机自启、演示模式、
毛玻璃效果、保存并关闭、立即刷新。
"""
from __future__ import annotations

import sys
import threading
import tkinter as tk

from core.models import LoginState
from ui import backdrop, deskwin, fonts, glassui, theme

DIALOG_W = 420
DIALOG_H = 580
PAD = 24
CONTENT_R = DIALOG_W - PAD

REFRESH_CHOICES = (5, 10, 15, 30, 60)


class SettingsDialog:
    """设置窗（独立 Toplevel，玻璃背景）。"""

    def __init__(self, app):
        self.app = app
        self._closed = False
        self._login_thread = None
        self._qr_dialog = None
        self._drag_offset = None
        self.refresh_value = int(app.settings.get("refresh_minutes") or 30)
        self._fonts = {
            "title": theme.font(15, "semibold"),
            "icon": theme.font(13, "regular"),
            "section": theme.font(9, "regular"),
            "input": theme.font(11, "regular"),
            "button": theme.font(11, "medium"),
            "small": theme.font(9, "regular"),
            "row": theme.font(11, "medium"),
            "row_sub": theme.font(8, "regular"),
            "status": theme.font(9, "regular"),
            "hint": theme.font(8, "regular"),
        }
        self.top = tk.Toplevel(app.root)
        self.top.withdraw()
        try:
            self.top.overrideredirect(True)
        except tk.TclError:
            pass
        try:
            self.top.attributes("-transparentcolor", theme.MAGIC_BG)
        except tk.TclError:
            pass
        try:
            self.top.attributes("-topmost", True)
        except tk.TclError:
            pass
        try:
            self.top.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        self.top.configure(bg=theme.MAGIC_BG)
        try:
            self.top.wm_title("作业倒计时 - 设置")
        except tk.TclError:
            pass
        self._build()
        self._place_centered()
        self.top.deiconify()
        self.top.lift()
        try:
            self.top.grab_set()
        except tk.TclError:
            pass
        self.top.bind("<Escape>", lambda _event: self.destroy())
        self.top.bind("<ButtonPress-1>", self._on_press_empty, add="+")
        self.top.bind("<B1-Motion>", self._on_drag_move, add="+")
        self.top.bind("<ButtonRelease-1>", lambda _event: self._on_drag_end(), add="+")
        theme.fade_in(self.top, 150)
        self.top.after(120, self._focus_default)

    # ============================================================ 构建
    def _build(self) -> None:
        w, h = theme.px(DIALOG_W), theme.px(DIALOG_H)
        canvas = tk.Canvas(self.top, width=w, height=h, bg=theme.MAGIC_BG,
                           bd=0, highlightthickness=0, takefocus=0)
        canvas.place(x=0, y=0, width=w, height=h)
        self._canvas = canvas
        self._glass = backdrop.GlassBackdrop(
            self.top, canvas, radius_px=theme.px(theme.RADIUS_WINDOW),
            solid_mode=not self.app._glass_enabled)
        try:
            self.top.update_idletasks()
            self._glass.refresh(force=True)
        except tk.TclError:
            pass
        self._glass.bind_move()
        self._ui = glassui.CanvasUI(
            canvas,
            on_empty_press=self._on_press_empty,
            on_drag_move=self._on_drag_move,
            on_drag_end=lambda _e: self._on_drag_end(),
        )
        L = theme.px
        tag = ("ui",)

        # ---------------- 顶栏
        theme.text(canvas, L(PAD), L(11), "设置", self._fonts["title"], theme.TEXT)
        self.close_btn = glassui.GlassButton(
            canvas, L(CONTENT_R - 28), L(8), L(28), L(28), "✕", self.destroy,
            font_tuple=self._fonts["icon"], radius=L(8), variant="danger")
        self._ui.add(self.close_btn)
        canvas.create_line(L(PAD), L(48), L(CONTENT_R), L(48), fill=theme.BORDER,
                           tags=tag)

        # ---------------- 账号
        theme.text(canvas, L(PAD), L(60), "账号", self._fonts["section"], theme.DIM)
        self.logout_btn = glassui.GlassButton(
            canvas, L(CONTENT_R - 74), L(54), L(74), L(22), "退出登录",
            self._on_logout, font_tuple=self._fonts["small"], radius=L(6),
            variant="ghost", fg=theme.DIM)
        self._ui.add(self.logout_btn)

        self.phone = glassui.FieldPill(
            self.top, canvas, L(PAD), L(78), L(CONTENT_R - PAD), L(34),
            placeholder="手机号 / 学号", font_tuple=self._fonts["input"])
        self.phone.bind("<Return>", lambda _event: self._on_login())
        self.password = glassui.FieldPill(
            self.top, canvas, L(PAD), L(118), L(CONTENT_R - PAD), L(34),
            placeholder="学习通密码", show="●", font_tuple=self._fonts["input"])
        self.password.bind("<Return>", lambda _event: self._on_login())

        self._supports_qr = hasattr(self.app.controller, "qr_login_start")
        if self._supports_qr:
            btn_w = (CONTENT_R - PAD - 12) / 2.0
            self.login_btn = glassui.GlassButton(
                canvas, L(PAD), L(158), L(btn_w), L(34), "登录并验证",
                self._on_login, font_tuple=self._fonts["button"],
                radius=L(10), variant="accent")
            self.qr_btn = glassui.GlassButton(
                canvas, L(PAD + btn_w + 12), L(158), L(btn_w), L(34), "扫码登录",
                self.open_qr_login, font_tuple=self._fonts["button"],
                radius=L(10), variant="chip")
        else:
            self.login_btn = glassui.GlassButton(
                canvas, L(PAD), L(158), L(CONTENT_R - PAD), L(34), "登录并验证",
                self._on_login, font_tuple=self._fonts["button"],
                radius=L(10), variant="accent")
            self.qr_btn = None
        self._ui.add(self.login_btn)
        if self.qr_btn is not None:
            self._ui.add(self.qr_btn)   # 之前漏注册：按钮画出来了但点不到
        hint_text = ("没有密码？用学习通 App 扫码" if self._supports_qr
                     else "使用学习通账号密码登录")
        theme.text(canvas, L(PAD), L(200), hint_text, self._fonts["hint"],
                   theme.MUTED)
        self._status_id = theme.text(canvas, L(PAD), L(216), "",
                                     self._fonts["status"], theme.DIM)
        canvas.create_line(L(PAD), L(240), L(CONTENT_R), L(240),
                           fill=theme.BORDER, tags=tag)

        # ---------------- 外观
        theme.text(canvas, L(PAD), L(252), "外观", self._fonts["section"], theme.DIM)
        self.glass_toggle = self._row_toggle(
            "毛玻璃效果", 268, bool(self.app.settings.get("glass_effect", True)),
            self._on_glass_toggle)
        theme.text(canvas, L(PAD), L(304), "窗口层级", self._fonts["row"],
                   theme.TEXT)
        self.layer_seg = glassui.SegmentedControl(
            canvas, L(CONTENT_R - 168), L(302), L(168), L(26),
            [("桌面层", "desktop"), ("置顶", "topmost")],
            getattr(self.app, "_layer_mode", "desktop"), self._on_layer_mode,
            font_tuple=self._fonts["small"], radius=L(8))
        self._ui.add(self.layer_seg)
        canvas.create_line(L(PAD), L(330), L(CONTENT_R), L(330),
                           fill=theme.BORDER, tags=tag)

        # ---------------- 刷新
        theme.text(canvas, L(PAD), L(340), "刷新间隔（分钟）",
                   self._fonts["section"], theme.DIM)
        self.interval = glassui.SegmentedControl(
            canvas, L(PAD), L(356), L(CONTENT_R - PAD), L(28),
            [(str(value), value) for value in REFRESH_CHOICES],
            self.refresh_value, self._on_interval,
            font_tuple=self._fonts["small"], radius=L(8))
        self._ui.add(self.interval)
        canvas.create_line(L(PAD), L(396), L(CONTENT_R), L(396),
                           fill=theme.BORDER, tags=tag)

        # ---------------- 其他
        theme.text(canvas, L(PAD), L(398), "其他", self._fonts["section"], theme.DIM)
        self.autostart_toggle = self._row_toggle(
            "开机自启", 414, bool(self.app.settings.get("autostart", False)),
            self._on_autostart)
        self.telemetry_toggle = self._row_toggle(
            "匿名使用统计", 444, bool(self.app.settings.get("telemetry_enabled", True)),
            self._on_telemetry)
        theme.text(canvas, L(PAD), L(470),
                   "仅匿名安装/活跃统计，不含账号与作业内容，可随时关闭",
                   self._fonts["row_sub"], theme.MUTED)
        self.demo_toggle = self._row_toggle(
            "演示模式", 492, bool(self.app.settings.get("demo_mode", False)),
            self._on_demo)
        theme.text(canvas, L(PAD), L(516), "不连学习通，用示例数据预览界面",
                   self._fonts["row_sub"], theme.MUTED)

        # ---------------- 底部按钮
        btn_w = (CONTENT_R - PAD - 12) / 2.0
        self.save_btn = glassui.GlassButton(
            canvas, L(PAD), L(532), L(btn_w), L(36), "保存并关闭", self._on_save,
            font_tuple=self._fonts["button"], radius=L(10), variant="accent")
        self.refresh_btn = glassui.GlassButton(
            canvas, L(PAD + btn_w + 12), L(532), L(btn_w), L(36), "立即刷新",
            self._on_refresh_now, font_tuple=self._fonts["button"],
            radius=L(10), variant="chip")
        self._ui.add(self.save_btn)
        self._ui.add(self.refresh_btn)

        self._sync_from_app()
        self._refresh_status()

    def _row_toggle(self, label: str, y: int, value: bool, command) -> glassui.GlassToggle:
        theme.text(self._canvas, theme.px(PAD), theme.px(y + 2), label,
                   self._fonts["row"], theme.TEXT)
        toggle = glassui.GlassToggle(
            self._canvas, theme.px(CONTENT_R - 44), theme.px(y),
            theme.px(44), theme.px(24), value, command)
        self._ui.add(toggle)
        return toggle

    def _place_centered(self) -> None:
        w, h = theme.px(DIALOG_W), theme.px(DIALOG_H)
        try:
            parent = self.app.root
            x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
            y = parent.winfo_rooty() + (parent.winfo_height() - h) // 2
            screen_w = parent.winfo_screenwidth()
            screen_h = parent.winfo_screenheight()
            x = max(theme.px(8), min(x, screen_w - w - theme.px(8)))
            y = max(theme.px(8), min(y, screen_h - h - theme.px(8)))
            if deskwin is not None:
                x, y = deskwin.clamp_position(x, y, w, h)
        except tk.TclError:
            x = y = theme.px(80)
        self.top.geometry(f"{w}x{h}+{int(x)}+{int(y)}")

    def _focus_default(self) -> None:
        if self._closed:
            return
        try:
            self.top.focus_force()
        except tk.TclError:
            pass

    # ============================================================ 拖动
    def _on_press_empty(self, event) -> None:
        if event.y > theme.px(48):
            return
        try:
            self._drag_offset = (event.x_root - self.top.winfo_x(),
                                 event.y_root - self.top.winfo_y())
        except tk.TclError:
            self._drag_offset = None

    def _on_drag_move(self, event) -> None:
        if self._drag_offset is None:
            return
        try:
            self.top.geometry(f"+{int(event.x_root - self._drag_offset[0])}"
                              f"+{int(event.y_root - self._drag_offset[1])}")
        except tk.TclError:
            return

    def _on_drag_end(self) -> None:
        if self._drag_offset is not None:
            try:
                self._glass.schedule_refresh(80)
            except Exception:
                pass
        self._drag_offset = None

    # ============================================================ 同步 / 状态
    def _sync_from_app(self) -> None:
        settings = self.app.settings
        try:
            self.refresh_value = int(settings.get("refresh_minutes") or 30)
        except (TypeError, ValueError):
            self.refresh_value = 30
        self.interval.set_value(self.refresh_value)
        self.layer_seg.set_value(getattr(self.app, "_layer_mode", "desktop"))
        self.autostart_toggle.set_value(bool(settings.get("autostart", False)))
        self.telemetry_toggle.set_value(bool(settings.get("telemetry_enabled", True)))
        self.demo_toggle.set_value(bool(settings.get("demo_mode", False)))
        self.glass_toggle.set_value(bool(settings.get("glass_effect", True)))

    def _set_status(self, text: str, color: str = theme.DIM) -> None:
        try:
            self._canvas.itemconfigure(
                self._status_id,
                text=theme.ellipsize(text, self._fonts["status"],
                                     theme.px(CONTENT_R - PAD)),
                fill=color)
        except tk.TclError:
            pass

    def _refresh_status(self) -> None:
        try:
            state = self.app.controller.status()
        except Exception as exc:
            self._set_status(f"登录状态未知：{exc}", theme.WARN_TEXT)
            return
        if not isinstance(state, LoginState):
            state = LoginState(False, str(state or "未登录"))
        if state.logged_in:
            parts = [part for part in (state.user_name, state.school) if part]
            text = "已登录 · " + " · ".join(parts) if parts else "已登录"
            self._set_status(text, theme.OK)
        else:
            self._set_status(state.message or "未登录", theme.DIM)

    # ============================================================ 回调
    def _on_interval(self, minutes) -> None:
        self.refresh_value = int(minutes)

    def _on_layer_mode(self, value) -> None:
        self.app.apply_settings({"layer_mode": str(value)})
        current = getattr(self.app, "_layer_mode", "desktop")
        self.layer_seg.set_value(current)
        self._set_status(
            "窗口层级：" + ("置顶浮动" if current == "topmost"
                           else "桌面层（永远在最低层）"), theme.DIM)

    def _on_glass_toggle(self, value: bool) -> None:
        self.app.apply_settings({"glass_effect": bool(value)})
        self.glass_toggle.set_value(bool(value))
        self._set_status("已开启毛玻璃效果" if value else "已切换为纯色卡片",
                         theme.DIM)

    def _on_autostart(self, value: bool) -> None:
        message = self.app.set_autostart(bool(value))
        if message:
            self.autostart_toggle.set_value(not bool(value))
            self._set_status(message, theme.WARN_TEXT)
        else:
            self._set_status("已开启开机自启" if value else "已关闭开机自启",
                             theme.DIM)

    def _on_telemetry(self, value: bool) -> None:
        self.app.apply_settings({"telemetry_enabled": bool(value)})
        self.telemetry_toggle.set_value(bool(value))
        if value:
            self._set_status("已开启匿名使用统计（仅安装/活跃，不含学习数据）", theme.DIM)
        else:
            self._set_status("已关闭匿名使用统计，不再上报", theme.DIM)

    def _on_demo(self, value: bool) -> None:
        self._set_status("正在切换控制器…", theme.DIM)
        try:
            self.top.update_idletasks()
        except tk.TclError:
            pass
        message = self.app.rebuild_controller(bool(value))
        self._sync_from_app()
        if message:
            self._set_status(message, theme.WARN_TEXT)
        else:
            self._refresh_status()

    def _on_login(self) -> None:
        phone = self.phone.get_value()
        password = self.password.get_value()
        if not phone:
            self._set_status("请填写手机号 / 学号", theme.URGENCY_COLORS["urgent"])
            return
        if not password:
            self._set_status("请填写密码", theme.URGENCY_COLORS["urgent"])
            return
        if self._login_thread is not None and self._login_thread.is_alive():
            return
        self.login_btn.set_enabled(False)
        self.login_btn.set_text("正在登录…")
        self._set_status("正在登录学习通…", theme.DIM)

        def worker():
            try:
                state = self.app.controller.login(phone, password)
            except Exception as exc:
                state = LoginState(False, f"登录异常：{exc}")
            self.app.post_ui(lambda: self._on_login_done(state))

        self._login_thread = threading.Thread(target=worker, name="chaoxing-login",
                                              daemon=True)
        self._login_thread.start()

    def _on_login_done(self, state) -> None:
        if self._closed:
            return
        try:
            self.login_btn.set_enabled(True)
            self.login_btn.set_text("登录并验证")
        except tk.TclError:
            return
        if not isinstance(state, LoginState):
            state = LoginState(False, str(state or "登录失败"))
        if state.logged_in:
            name = state.user_name or ""
            self._set_status(f"登录成功{('：' + name) if name else ''}", theme.OK)
            self.app.on_login_success()
        else:
            self._set_status(state.message or "登录失败，请检查账号密码",
                             theme.URGENCY_COLORS["critical"])

    def _on_logout(self) -> None:
        try:
            self.app.controller.logout()
        except Exception as exc:
            self._set_status(f"退出登录失败：{exc}", theme.WARN_TEXT)
            return
        self._set_status("已退出登录（本地 cookie 已清除）", theme.DIM)
        self.app.on_logout()

    def _collect_changes(self) -> dict:
        return {
            "refresh_minutes": int(self.refresh_value),
            "layer_mode": ("topmost" if str(self.layer_seg.value) == "topmost"
                            else "desktop"),
            "autostart": bool(self.autostart_toggle.value),
            "telemetry_enabled": bool(self.telemetry_toggle.value),
            "demo_mode": bool(self.demo_toggle.value),
            "glass_effect": bool(self.glass_toggle.value),
        }

    def _on_save(self) -> None:
        self.app.apply_settings(self._collect_changes())
        self.destroy()

    def _on_refresh_now(self) -> None:
        self.app.apply_settings(self._collect_changes())
        self.app.start_scan(manual=True)
        self._set_status("已开始刷新作业列表…", theme.DIM)
        self._refresh_status()

    # ============================================================ 玻璃
    def apply_glass_enabled(self, enabled: bool) -> None:
        self.glass_toggle.set_value(bool(enabled))
        try:
            self._glass.set_solid_mode(not bool(enabled))
        except Exception:
            pass
        if self._qr_dialog is not None:
            apply_to_qr = getattr(self._qr_dialog, "apply_glass_enabled", None)
            if callable(apply_to_qr):
                try:
                    apply_to_qr(enabled)
                except Exception:
                    pass

    # ============================================================ 扫码登录
    def open_qr_login(self) -> None:
        if self._closed:
            return
        if self._qr_dialog is not None:
            try:
                self._qr_dialog.lift()
                self._qr_dialog.focus()
            except tk.TclError:
                self._qr_dialog = None
            else:
                return
        try:
            from ui.qr_dialog import QrLoginDialog
            self._qr_dialog = QrLoginDialog(self)
        except Exception as exc:
            self._qr_dialog = None
            self._set_status(f"扫码登录窗口打开失败：{exc}", theme.ERR_TEXT)
            print(f"[ui] 扫码登录窗口打开失败：{exc}", file=sys.stderr)

    def on_qr_dialog_closed(self) -> None:
        self._qr_dialog = None

    def on_qr_confirmed(self, login_state=None) -> None:
        self._qr_dialog = None
        if self._closed:
            return
        logged_in = bool(getattr(login_state, "logged_in", False))
        parts = [part for part in (getattr(login_state, "user_name", ""),
                                   getattr(login_state, "school", "")) if part]
        if logged_in:
            text = "已登录 · " + " · ".join(parts) if parts else "已登录"
            self._set_status(text, theme.OK)
        else:
            self._refresh_status()
        try:
            self.app.on_login_success()
        except Exception:
            pass

    # ============================================================ 生命周期
    def lift(self) -> None:
        try:
            self.top.lift()
            self.top.attributes("-topmost", True)
        except tk.TclError:
            pass

    def focus(self) -> None:
        self._focus_default()

    def destroy(self) -> None:
        if self._closed:
            return
        self._closed = True
        qr_dialog = self._qr_dialog
        self._qr_dialog = None
        if qr_dialog is not None:
            try:
                qr_dialog.destroy(notify=False)
            except Exception:
                pass
        try:
            self.phone.destroy()
            self.password.destroy()
        except Exception:
            pass
        if self._glass is not None:
            try:
                self._glass.destroy()
            except Exception:
                pass
            self._glass = None
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        try:
            self.top.destroy()
        except tk.TclError:
            pass
        try:
            self.app.on_settings_closed()
        except Exception:
            pass
