# -*- coding: utf-8 -*-
"""首次启动的「匿名使用统计说明」同意弹窗（只弹一次）。

调用：``TelemetryConsentDialog(app, on_done=callback)``；回调参数 bool：
True=同意并开启，False=暂不开启。两种选择都会记住，之后不再弹窗；
在设置里可随时重新开启/关闭（“设置 → 其他 → 匿名使用统计”）。
"""
from __future__ import annotations

import sys
import tkinter as tk
import webbrowser

from ui import backdrop, deskwin, glassui, theme

DIALOG_W = 480
DIALOG_H = 480
PAD = 26


class TelemetryConsentDialog:
    def __init__(self, app, on_done=None):
        self.app = app
        self.on_done = on_done
        self._closed = False
        self._cleaned = False
        self._drag_offset = None
        self._finished = False
        self._height = DIALOG_H
        try:
            from core import telemetry as telemetry_mod
            self._privacy_url = telemetry_mod.privacy_url()
        except Exception:
            self._privacy_url = ""
        self._fonts = {
            "title": theme.font(15, "semibold"),
            "body": theme.font(10, "regular"),
            "small": theme.font(8.5, "regular"),
            "button": theme.font(11, "medium"),
            "icon": theme.font(13, "regular"),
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
            self.top.wm_title("匿名使用统计说明")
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
        self.top.bind("<Escape>", lambda _event: self._finish(False))
        self.top.bind("<Destroy>", self._on_top_destroy, add="+")
        theme.fade_in(self.top, 150)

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
        theme.text(canvas, L(PAD), L(11), "匿名使用统计说明",
                   self._fonts["title"], theme.TEXT)
        self.close_btn = glassui.GlassButton(
            canvas, L(DIALOG_W - PAD - 28), L(8), L(28), L(28), "✕",
            lambda: self._finish(False), font_tuple=self._fonts["icon"],
            radius=L(8), variant="danger")
        self._ui.add(self.close_btn)
        canvas.create_line(L(PAD), L(48), L(DIALOG_W - PAD), L(48),
                           fill=theme.BORDER, tags=tag)

        y = L(64)
        width = L(DIALOG_W - PAD * 2)
        y = self._para(
            "为了了解有多少同学真正在用、持续改进产品，「作业倒计时」会发送少量匿名使用统计：",
            y, width, self._fonts["body"], theme.SUBTEXT)
        y += L(4)
        bullets = [
            "·只发送：随机安装 ID、软件版本、平台、首次安装 / 每日活跃事件、渠道（如从哪个落地页进入）。",
            "·绝不发送：学习通账号密码、cookie、课程、作业、成绩、姓名、学号、手机号；不读取剪贴板与文件。",
            "·服务端只保存加盐哈希与聚合数字，不保存原始安装 ID 与原始 IP。",
        ]
        for bullet in bullets:
            y = self._para(bullet, y, width, self._fonts["body"], theme.SUBTEXT)
            y += L(2)
        y += L(4)
        y = self._para(
            "统计仅用于项目改进与竞赛数据展示；你可以随时在「设置 → 其他 → 匿名使用统计」中关闭，关闭后立即停止上报。"
            "「暂不开启」不影响软件任何功能。",
            y, width, self._fonts["body"], theme.SUBTEXT)

        hint = "关闭统计后不再上报；仅匿名安装/活跃数据，不含任何学习数据。"
        hint_item = theme.text(canvas, L(PAD), y + L(10), hint,
                               self._fonts["small"], theme.MUTED)
        try:
            bbox = canvas.bbox(hint_item)
            y = (bbox[3] if bbox else y) + L(26)
        except tk.TclError:
            y += L(32)

        # 底部按钮：隐私说明 / 暂不开启 / 同意并开启
        btn_y = max(y, L(DIALOG_H - 78))
        self._height = int(max(DIALOG_H, btn_y / 1.25 + 78))
        self._resize_for_buttons(btn_y)
        privacy = getattr(self, "_privacy_url", "")
        self.privacy_btn = None
        self.decline_btn = None
        self.agree_btn = None
        buttons = []
        if privacy:
            buttons.append(("查看隐私说明", 112, "ghost", self._open_privacy))
        buttons.append(("暂不开启", 128, "ghost", lambda: self._finish(False)))
        buttons.append(("同意并开启", 148, "accent", lambda: self._finish(True)))
        total = sum(item[1] for item in buttons) + 10 * (len(buttons) - 1)
        x = L(DIALOG_W - PAD) - L(total)
        for label, bw, variant, command in buttons:
            btn = glassui.GlassButton(
                canvas, x, btn_y, L(bw), L(36), label, command,
                font_tuple=self._fonts["button"], radius=L(10), variant=variant,
                fg=theme.SUBTEXT if variant == "ghost" else None)
            self._ui.add(btn)
            if label == "查看隐私说明":
                self.privacy_btn = btn
            elif label == "暂不开启":
                self.decline_btn = btn
            elif label == "同意并开启":
                self.agree_btn = btn
            x += L(bw + 10)

    def _resize_for_buttons(self, btn_y: int) -> None:
        try:
            w = theme.px(DIALOG_W)
            h = int(btn_y + theme.px(36 + 24))
            self._height = h / 1.25
            self.top.geometry(f"{w}x{h}")
            self._canvas.configure(width=w, height=h)
            self._canvas.place(x=0, y=0, width=w, height=h)
            self._glass.refresh(force=True)
        except Exception:
            pass

    def _para(self, text: str, y: int, width: int, font, fill) -> int:
        canvas = self._canvas
        item = canvas.create_text(
            theme.px(PAD), y, text=text, width=width, anchor="nw",
            justify="left", font=font, fill=fill, tags=("ui",))
        try:
            bbox = canvas.bbox(item)
            return (bbox[3] if bbox else y) + theme.px(8)
        except tk.TclError:
            return y + theme.px(40)

    # ============================================================ 定位/拖动
    def _place_centered(self) -> None:
        w, h = theme.px(DIALOG_W), theme.px(self._height)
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

    def _open_privacy(self) -> None:
        url = getattr(self, "_privacy_url", "")
        if not url:
            return
        try:
            webbrowser.open(url)
        except Exception:
            pass

    # ============================================================ 生命周期
    def _finish(self, granted: bool) -> None:
        if self._finished or self._closed:
            return
        self._finished = True
        self._closed = True
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        if self._glass is not None:
            try:
                self._glass.destroy()
            except Exception:
                pass
            self._glass = None
        try:
            self.top.destroy()
        except tk.TclError:
            pass
        callback = self.on_done
        self.on_done = None
        if callback is not None:
            try:
                callback(bool(granted))
            except Exception as exc:
                print(f"[consent] 回调异常：{exc}", file=sys.stderr)

    def destroy(self, notify: bool = True) -> None:
        if self._closed:
            return
        self._closed = True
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

    def _on_top_destroy(self, event) -> None:
        if getattr(event, "widget", None) is not self.top:
            return
        self._closed = True
        if not self._finished:
            # 窗口被外部销毁（例如主窗口退出）：不当作同意
            pass
