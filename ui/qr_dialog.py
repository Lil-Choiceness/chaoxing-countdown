# -*- coding: utf-8 -*-
"""扫码登录学习通弹窗（玻璃卡片 360×480，模态）。

流程与第一阶段一致：
1. 后台线程 ``qr_login_start()`` 取二维码；
2. 每 2 秒后台线程 ``qr_login_poll()`` 轮询（单飞），结果经 ``app.post_ui`` 回主线程；
3. waiting / scanned / confirmed / expired / cancelled / error 状态展示；
4. 有效期倒计时，过期后可「刷新二维码」；
5. confirmed → 关闭本窗 → 设置窗更新状态行 + 触发主窗扫描；
6. 关闭窗口停止 after 链并调用 ``qr_login_cancel()``（后台线程）。
"""
from __future__ import annotations

import base64
import sys
import threading
import time
import tkinter as tk

from core.models import (
    QR_CANCELLED,
    QR_CONFIRMED,
    QR_ERROR,
    QR_EXPIRED,
    QR_SCANNED,
    QR_WAITING,
    QrCode,
    QrStatus,
)
from ui import backdrop, deskwin, glassui, theme

DIALOG_W = 360
DIALOG_H = 480
PAD = 22
QR_AREA = 216
QR_IMAGE = 200
QR_X = (DIALOG_W - QR_AREA) // 2
QR_Y = 64
POLL_INTERVAL_MS = 2000
TICK_INTERVAL_MS = 1000
STATUS_Y = 296
COUNTDOWN_Y = 338
BUTTON_Y = 398
BUTTON_W = 150
BUTTON_H = 36


class QrLoginDialog:
    """扫码登录弹窗（玻璃版）。"""

    def __init__(self, settings_dialog):
        self.settings = settings_dialog
        self.app = settings_dialog.app
        self.controller = self.app.controller

        self._closed = False
        self._cleaned = False
        self._state = "starting"
        self._qr_code: QrCode | None = None
        self._login_state = None
        self._deadline: float | None = None
        self._poll_after = None
        self._tick_after = None
        self._polling = False
        self._refreshing = False
        self._photo = None
        self._image_id = None
        self._status_id = None
        self._countdown_id = None
        self._drag_offset = None
        self._fonts = {
            "title": theme.font(15, "semibold"),
            "icon": theme.font(13, "regular"),
            "status": theme.font(11, "medium"),
            "sub": theme.font(9, "regular"),
            "button": theme.font(11, "medium"),
            "ph_title": theme.font(11, "medium"),
            "ph_sub": theme.font(9, "regular"),
        }
        self.top = tk.Toplevel(settings_dialog.top)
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
            self.top.wm_title("扫码登录学习通")
        except tk.TclError:
            pass
        self._build()
        self._place_centered()
        self.top.deiconify()
        self.top.lift()
        try:
            self.top.grab_set()
            self.top.focus_force()
        except tk.TclError:
            pass
        self.top.bind("<Escape>", lambda _event: self.destroy())
        self.top.bind("<Destroy>", self._on_top_destroy, add="+")
        theme.fade_in(self.top, 150)
        self.top.after(100, self._start)

    # ============================================================ 构建
    def _build(self) -> None:
        w, h = theme.px(DIALOG_W), theme.px(DIALOG_H)
        canvas = tk.Canvas(self.top, width=w, height=h, bg=theme.MAGIC_BG,
                           bd=0, highlightthickness=0, takefocus=0)
        canvas.place(x=0, y=0, width=w, height=h)
        self._canvas = canvas
        self._glass = backdrop.GlassBackdrop(
            self.top, canvas, radius_px=theme.px(24),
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

        theme.text(canvas, L(PAD), L(11), "扫码登录学习通",
                   self._fonts["title"], theme.TEXT)
        self.close_btn = glassui.GlassButton(
            canvas, L(DIALOG_W - PAD - 28), L(8), L(28), L(28), "✕",
            self.destroy, font_tuple=self._fonts["icon"], radius=L(8),
            variant="danger")
        self._ui.add(self.close_btn)
        canvas.create_line(L(PAD), L(48), L(DIALOG_W - PAD), L(48),
                           fill=theme.BORDER, tags=tag)

        # 白色圆角二维码容器
        theme.draw_round_rect(canvas, L(QR_X), L(QR_Y), L(QR_AREA), L(QR_AREA),
                              L(16), fill=theme.WHITE, tags=tag)
        self._qr_x1 = L(QR_X)
        self._qr_y1 = L(QR_Y)
        self._qr_area = L(QR_AREA)
        self._show_placeholder("正在获取二维码…")

        # 状态 / 倒计时
        self._status_id = canvas.create_text(
            L(DIALOG_W / 2.0), L(STATUS_Y), text="", width=L(316),
            justify="center", anchor="n", font=self._fonts["status"],
            fill=theme.DIM, tags=tag)
        self._countdown_id = canvas.create_text(
            L(DIALOG_W / 2.0), L(COUNTDOWN_Y), text="", anchor="n",
            font=self._fonts["sub"], fill=theme.MUTED, tags=tag)

        # 底部按钮
        self.refresh_btn = glassui.GlassButton(
            canvas, L(PAD), L(BUTTON_Y), L(BUTTON_W), L(BUTTON_H), "刷新二维码",
            self._on_refresh, font_tuple=self._fonts["button"],
            radius=L(10), variant="chip", enabled=False)
        self.cancel_btn = glassui.GlassButton(
            canvas, L(DIALOG_W - PAD - BUTTON_W), L(BUTTON_Y), L(BUTTON_W),
            L(BUTTON_H), "取消", self.destroy,
            font_tuple=self._fonts["button"], radius=L(10), variant="ghost",
            fg=theme.SUBTEXT)
        self._ui.add(self.refresh_btn)
        self._ui.add(self.cancel_btn)

    def _place_centered(self) -> None:
        w, h = theme.px(DIALOG_W), theme.px(DIALOG_H)
        try:
            parent = self.settings.top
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

    # ============================================================ 二维码显示
    def _load_photo(self, image_png: bytes):
        if not image_png:
            return None
        target = theme.px(QR_IMAGE)
        try:
            import io
            from PIL import Image, ImageTk
            with Image.open(io.BytesIO(image_png)) as image:
                image = image.convert("RGB").resize((target, target), Image.LANCZOS)
                return ImageTk.PhotoImage(image)
        except Exception:
            pass
        try:
            photo = tk.PhotoImage(data=base64.b64encode(image_png).decode("ascii"))
            if photo.width() > target:
                photo = photo.subsample(2)
            return photo
        except Exception as exc:
            print(f"[qr] 二维码图片解析失败：{exc}", file=sys.stderr)
            return None

    def _clear_qr_content(self) -> None:
        canvas = self._canvas
        try:
            canvas.delete("qr_content")
        except tk.TclError:
            pass
        self._image_id = None

    def _show_qr(self, code: QrCode) -> None:
        self._qr_code = code
        photo = self._load_photo(code.image_png)
        if photo is None:
            self._show_placeholder("演示模式二维码\n（不可扫描）")
            return
        self._clear_qr_content()
        self._photo = photo
        self._image_id = self._canvas.create_image(
            self._qr_x1 + self._qr_area / 2.0,
            self._qr_y1 + self._qr_area / 2.0,
            anchor="center", image=photo, tags=("ui", "qr_content"))

    def _show_placeholder(self, text: str) -> None:
        self._clear_qr_content()
        canvas = self._canvas
        L = theme.px
        inset = L(24)
        x1 = self._qr_x1 + inset
        y1 = self._qr_y1 + inset
        x2 = self._qr_x1 + self._qr_area - inset
        y2 = self._qr_y1 + self._qr_area - inset
        canvas.create_rectangle(x1, y1, x2, y2, outline="#C7CCD6", width=1,
                                dash=(4, 4), tags=("ui", "qr_content"))
        lines = [line for line in text.split("\n") if line.strip()]
        cx = self._qr_x1 + self._qr_area / 2.0
        cy = self._qr_y1 + self._qr_area / 2.0
        if len(lines) <= 1:
            canvas.create_text(cx, cy, text=lines[0] if lines else "",
                               font=self._fonts["ph_title"], fill="#6E7683",
                               tags=("ui", "qr_content"))
        else:
            canvas.create_text(cx, cy - L(12), text=lines[0],
                               font=self._fonts["ph_title"], fill="#6E7683",
                               tags=("ui", "qr_content"))
            canvas.create_text(cx, cy + L(12), text=lines[1],
                               font=self._fonts["ph_sub"], fill="#9AA1AE",
                               tags=("ui", "qr_content"))

    # ============================================================ 状态
    def _set_status(self, text: str, color: str = theme.DIM) -> None:
        try:
            self._canvas.itemconfigure(self._status_id, text=text, fill=color)
        except tk.TclError:
            pass

    def _set_countdown_text(self, text: str) -> None:
        try:
            self._canvas.itemconfigure(self._countdown_id, text=text)
        except tk.TclError:
            pass

    # ============================================================ 开始 / 刷新
    def _start(self) -> None:
        if self._closed:
            return
        self._set_status("正在获取二维码…", theme.DIM)
        self.refresh_btn.set_enabled(False)

        def worker():
            try:
                code = self.controller.qr_login_start()
            except NotImplementedError:
                code = QrCode(error="当前模式暂不支持扫码登录")
            except AttributeError:
                code = QrCode(error="当前模式暂不支持扫码登录")
            except Exception as exc:
                code = QrCode(error=f"获取二维码失败：{exc}")
            self.app.post_ui(lambda: self._on_started(code))

        threading.Thread(target=worker, name="qr-start", daemon=True).start()

    def _on_started(self, code) -> None:
        if self._closed:
            return
        if not isinstance(code, QrCode):
            code = QrCode(error="获取二维码失败")
        if code.error:
            self._state = QR_ERROR
            self._show_placeholder("二维码获取失败\n请点击「刷新二维码」重试")
            self._set_status(code.error, theme.ERR_TEXT)
            self._set_countdown_text("")
            self.refresh_btn.set_enabled(True)
            return
        self._apply_code(code)

    def _apply_code(self, code: QrCode) -> None:
        self._state = QR_WAITING
        expires = max(1, int(getattr(code, "expires_in", 150) or 150))
        self._deadline = time.monotonic() + expires
        self._show_qr(code)
        self._set_status("请用学习通 App 扫描二维码", theme.DIM)
        self.refresh_btn.set_enabled(True)
        self._update_countdown()
        self._schedule_tick()
        self._schedule_poll()

    def _on_refresh(self) -> None:
        if self._closed or self._refreshing:
            return
        self._refreshing = True
        self._cancel_poll()
        self._state = "refreshing"
        self._deadline = None
        self._set_status("正在刷新二维码…", theme.DIM)
        self._set_countdown_text("")
        self.refresh_btn.set_enabled(False)
        self._show_placeholder("正在获取二维码…")

        def worker():
            try:
                code = self.controller.qr_login_refresh()
            except NotImplementedError:
                code = QrCode(error="当前模式暂不支持扫码登录")
            except AttributeError:
                code = QrCode(error="当前模式暂不支持扫码登录")
            except Exception as exc:
                code = QrCode(error=f"刷新二维码失败：{exc}")
            self.app.post_ui(lambda: self._on_refreshed(code))

        threading.Thread(target=worker, name="qr-refresh", daemon=True).start()

    def _on_refreshed(self, code) -> None:
        self._refreshing = False
        if self._closed:
            return
        if not isinstance(code, QrCode):
            code = QrCode(error="刷新二维码失败")
        if code.error:
            self._state = QR_ERROR
            self._set_status(code.error, theme.ERR_TEXT)
            self.refresh_btn.set_enabled(True)
            return
        self._apply_code(code)

    # ============================================================ 轮询 / 倒计时
    def _schedule_poll(self, delay: int = POLL_INTERVAL_MS) -> None:
        self._cancel_poll()
        if self._closed:
            return
        try:
            self._poll_after = self.top.after(int(delay), self._poll_once)
        except tk.TclError:
            self._poll_after = None

    def _cancel_poll(self) -> None:
        if self._poll_after is not None:
            try:
                self.top.after_cancel(self._poll_after)
            except tk.TclError:
                pass
            self._poll_after = None

    def _poll_once(self) -> None:
        self._poll_after = None
        if self._closed or self._polling:
            return
        if self._state not in (QR_WAITING, QR_SCANNED):
            return
        self._polling = True

        def worker():
            try:
                status = self.controller.qr_login_poll()
            except NotImplementedError:
                status = QrStatus(QR_ERROR, "当前模式暂不支持扫码登录")
            except AttributeError:
                status = QrStatus(QR_ERROR, "当前模式暂不支持扫码登录")
            except Exception as exc:
                status = QrStatus(QR_ERROR, f"扫码登录失败：{exc}")
            self.app.post_ui(lambda: self._on_poll(status))

        threading.Thread(target=worker, name="qr-poll", daemon=True).start()

    def _on_poll(self, status) -> None:
        self._polling = False
        if self._closed:
            return
        if self._state not in (QR_WAITING, QR_SCANNED):
            return
        if not isinstance(status, QrStatus):
            status = QrStatus(QR_ERROR, "扫码状态异常")
        state = getattr(status, "state", QR_WAITING) or QR_WAITING
        message = (getattr(status, "message", "") or "").strip()
        nickname = (getattr(status, "nickname", "") or "").strip()

        if state == QR_CONFIRMED:
            self._state = QR_CONFIRMED
            self._login_state = getattr(status, "login_state", None)
            self._cancel_poll()
            self._cancel_tick()
            self._set_status("登录成功" + (f"（{nickname}）" if nickname else ""),
                             theme.OK)
            self._set_countdown_text("")
            self.refresh_btn.set_enabled(False)
            self.cancel_btn.set_enabled(False)
            try:
                self.top.after(900, self._finish_confirmed)
            except tk.TclError:
                self._finish_confirmed()
            return

        if state == QR_SCANNED:
            self._state = QR_SCANNED
            text = "已扫描，请在手机上确认登录"
            if nickname:
                text += f"\n{nickname}"
            self._set_status(text, theme.ACCENT)
        elif state == QR_WAITING:
            self._state = QR_WAITING
            self._set_status("请用学习通 App 扫描二维码", theme.DIM)
        elif state == QR_EXPIRED:
            self._mark_expired()
            return
        elif state == QR_CANCELLED:
            self._state = QR_CANCELLED
            self._cancel_poll()
            self._set_status(message or "已在手机上取消登录", theme.MUTED)
            self._set_countdown_text("")
            self.refresh_btn.set_enabled(True)
            return
        else:  # QR_ERROR / 未知
            self._state = QR_ERROR
            self._cancel_poll()
            self._set_status(message or "扫码登录失败，请点击「刷新二维码」重试",
                             theme.ERR_TEXT)
            self._set_countdown_text("")
            self.refresh_btn.set_enabled(True)
            return
        self._schedule_poll()

    def _schedule_tick(self) -> None:
        if self._tick_after is not None or self._closed:
            return
        try:
            self._tick_after = self.top.after(TICK_INTERVAL_MS, self._tick)
        except tk.TclError:
            self._tick_after = None

    def _cancel_tick(self) -> None:
        if self._tick_after is not None:
            try:
                self.top.after_cancel(self._tick_after)
            except tk.TclError:
                pass
            self._tick_after = None

    def _tick(self) -> None:
        self._tick_after = None
        if self._closed:
            return
        self._update_countdown()
        if self._closed:
            return
        try:
            self._tick_after = self.top.after(TICK_INTERVAL_MS, self._tick)
        except tk.TclError:
            self._tick_after = None

    def _update_countdown(self) -> None:
        if self._deadline is None or self._state not in (QR_WAITING, QR_SCANNED):
            return
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            self._mark_expired()
            return
        minutes, seconds = divmod(int(remaining), 60)
        self._set_countdown_text(f"二维码有效期剩余 {minutes:02d}:{seconds:02d}")

    def _mark_expired(self) -> None:
        self._state = QR_EXPIRED
        self._cancel_poll()
        self._deadline = None
        self._set_status("二维码已过期，请点击「刷新二维码」",
                         theme.URGENCY_COLORS["soon"])
        self._set_countdown_text("")
        self.refresh_btn.set_enabled(True)

    # ============================================================ 玻璃 / 生命周期
    def apply_glass_enabled(self, enabled: bool) -> None:
        try:
            self._glass.set_solid_mode(not bool(enabled))
        except Exception:
            pass

    def _finish_confirmed(self) -> None:
        login_state = self._login_state
        self.destroy(notify=False)
        try:
            self.settings.on_qr_confirmed(login_state)
        except Exception as exc:
            print(f"[qr] 登录成功回调异常：{exc}", file=sys.stderr)

    def _on_top_destroy(self, event) -> None:
        if getattr(event, "widget", None) is not self.top:
            return
        self._closed = True
        self._cleanup()

    def _cleanup(self) -> None:
        if self._cleaned:
            return
        self._cleaned = True
        self._cancel_poll()
        self._cancel_tick()
        if self._state == QR_CONFIRMED:
            return
        controller = self.controller
        if not hasattr(controller, "qr_login_cancel"):
            return

        def worker():
            try:
                controller.qr_login_cancel()
            except Exception:
                pass

        threading.Thread(target=worker, name="qr-cancel", daemon=True).start()

    def lift(self) -> None:
        try:
            self.top.lift()
            self.top.attributes("-topmost", True)
        except tk.TclError:
            pass

    def focus(self) -> None:
        try:
            self.top.focus_force()
        except tk.TclError:
            pass

    def destroy(self, notify: bool = True) -> None:
        if self._closed:
            return
        self._closed = True
        self._cleanup()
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
        if notify:
            try:
                self.settings.on_qr_dialog_closed()
            except Exception:
                pass
