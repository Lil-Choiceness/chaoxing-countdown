# -*- coding: utf-8 -*-
"""核心数据模型与前后端契约（UI 只依赖本文件定义的对象，不直接碰网络）。

时间约定：所有 datetime 均为「北京时间、无时区」的 naive datetime
（本机在 Asia/Shanghai，故与 datetime.now() 可直接比较）。
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

APP_NAME = "作业倒计时"
APP_VERSION = "1.2.0"

CN_TZ = timezone(timedelta(hours=8))

# 紧迫度等级（UI 根据颜色映射）
URGENCY_OVERDUE = "overdue"    # 已过期
URGENCY_CRITICAL = "critical"  # 6 小时内
URGENCY_URGENT = "urgent"      # 24 小时内
URGENCY_SOON = "soon"          # 3 天内
URGENCY_NORMAL = "normal"      # 3 天以上
URGENCY_UNKNOWN = "unknown"    # 没有截止时间

DONE_MARKS = ("已完成", "已提交", "待批阅", "已批阅", "已批改")


def now_cn() -> datetime:
    """当前北京时间（naive）。"""
    return datetime.now(CN_TZ).replace(tzinfo=None)


def make_uid(course: str, title: str, deadline_raw: str = "") -> str:
    """生成稳定的作业唯一 id（用于忽略/历史比对）。"""
    raw = f"{course}|{title}|{deadline_raw}".encode("utf-8")
    return hashlib.md5(raw).hexdigest()[:16]


@dataclass
class Assignment:
    """一条待交作业。"""

    uid: str
    course: str
    title: str
    status: str = ""
    deadline: Optional[datetime] = None      # None = 截止时间未知
    deadline_raw: str = ""                   # 详情页原始文本 "06-21 18:51"
    url: str = ""                             # 学习通作业详情页（可点开）
    index: int = 0                            # 课程内作业序号

    @property
    def pending(self) -> bool:
        """是否还没交（已完成/已提交/待批阅都不再倒计时）。"""
        s = (self.status or "").strip()
        return not any(mark in s for mark in DONE_MARKS)

    def seconds_left(self, now: Optional[datetime] = None) -> Optional[float]:
        """距截止还有多少秒；无截止时间返回 None（可为负=已过期）。"""
        if self.deadline is None:
            return None
        now = now or now_cn()
        return (self.deadline - now).total_seconds()

    def urgency(self, now: Optional[datetime] = None) -> str:
        left = self.seconds_left(now)
        if left is None:
            return URGENCY_UNKNOWN
        if left <= 0:
            return URGENCY_OVERDUE
        if left < 6 * 3600:
            return URGENCY_CRITICAL
        if left < 24 * 3600:
            return URGENCY_URGENT
        if left < 72 * 3600:
            return URGENCY_SOON
        return URGENCY_NORMAL


@dataclass
class ScanProgress:
    """扫描进度（工作线程 → UI 的 after 回调）。"""

    stage: str = ""          # courses / homework / detail / done
    current: int = 0
    total: int = 0
    message: str = ""


@dataclass
class ScanResult:
    """一次完整扫描的结果。"""

    assignments: list[Assignment] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)   # 拉取失败的课程名
    course_count: int = 0
    scanned_at: Optional[datetime] = None
    duration_s: float = 0.0
    user_name: str = ""
    school: str = ""
    need_login: bool = False       # 未登录（UI 显示"去登录"引导）
    message: str = ""              # 额外提示（如"已取消"/"触发风控"）

    def sorted_assignments(self) -> list[Assignment]:
        """未来（近→远）→ 已过期（最久→最近）→ 截止未知。"""
        now = now_cn()

        def key(a: Assignment):
            if a.deadline is None:
                return (2, datetime(9999, 12, 31))
            return (1 if a.deadline <= now else 0, a.deadline)

        return sorted(self.assignments, key=key)


@dataclass
class LoginState:
    """登录态。"""

    logged_in: bool = False
    message: str = ""
    user_name: str = ""
    school: str = ""


@dataclass
class QrCode:
    """扫码登录二维码（学习通 App 扫码 → 手机上确认）。"""

    uuid: str = ""
    enc: str = ""
    image_png: bytes = b""     # 二维码 PNG 图片字节（270×270）
    error: str = ""            # 非空表示获取/刷新二维码失败
    expires_in: int = 150      # 轮询有效期（秒），过期后需刷新


# 扫码登录轮询状态
QR_WAITING = "waiting"        # 等待扫码
QR_SCANNED = "scanned"        # 已扫码，等待手机确认
QR_CONFIRMED = "confirmed"    # 手机已确认，登录成功
QR_EXPIRED = "expired"        # 二维码/会话过期，需刷新
QR_CANCELLED = "cancelled"    # 手机端取消
QR_ERROR = "error"            # 失败


@dataclass
class QrStatus:
    """一次扫码登录轮询结果。"""

    state: str = QR_WAITING
    message: str = ""
    nickname: str = ""                                   # 已扫码时手机端昵称
    login_state: Optional["LoginState"] = None           # confirmed 时携带登录结果


# ---------------------------------------------------------------- 纯展示函数


def format_countdown(seconds: Optional[float]) -> str:
    """倒计时文案：'2天 03:12:45' / '03:12:45' / '12:45' / '已过期'。"""
    if seconds is None:
        return "截止未知"
    if seconds <= 0:
        return "已截止"
    total = int(seconds)
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    if days > 0:
        return f"{days}天 {hours:02d}:{minutes:02d}:{secs:02d}"
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_overdue(dt: Optional[datetime], now: Optional[datetime] = None) -> str:
    """过期作业文案：'已截止 · 超时 3 天'。"""
    if dt is None:
        return "截止未知"
    now = now or now_cn()
    seconds = (now - dt).total_seconds()
    days, rem = divmod(int(max(0, seconds)), 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days > 0:
        return f"已截止 · 超时 {days} 天"
    if hours > 0:
        return f"已截止 · 超时 {hours} 小时"
    return f"已截止 · 超时 {max(1, minutes)} 分钟"


_WEEKDAYS = ("一", "二", "三", "四", "五", "六", "日")


def format_deadline(dt: Optional[datetime]) -> str:
    """截止时间展示：'11-12 23:59 周三'。"""
    if dt is None:
        return "截止时间未知"
    return f"{dt.month:02d}-{dt.day:02d} {dt.hour:02d}:{dt.minute:02d} 周{_WEEKDAYS[dt.weekday()]}"


def format_scanned_at(dt: Optional[datetime]) -> str:
    """更新时间展示：'今天 00:52' / '昨天 23:10' / '11-06 09:00'。"""
    if dt is None:
        return "尚未更新"
    now = now_cn()
    delta_days = (now.date() - dt.date()).days
    hm = f"{dt.hour:02d}:{dt.minute:02d}"
    if delta_days == 0:
        return f"今天 {hm}"
    if delta_days == 1:
        return f"昨天 {hm}"
    return f"{dt.month:02d}-{dt.day:02d} {hm}"


# ---------------------------------------------------------------- 控制器契约


class Controller:
    """UI 依赖的控制器接口。真实实现见 core.service.ChaoxingController，
    演示实现见 core.mock.MockController。所有方法都可能被工作线程调用，
    UI 侧负责把回调切回主线程。
    """

    settings: dict

    def get_cached(self) -> Optional[ScanResult]:
        """读本地缓存的上次扫描结果（无缓存返回 None，不联网、要快）。"""
        raise NotImplementedError

    def scan(self,
             progress: Optional[Callable[[ScanProgress], None]] = None,
             cancelled: Optional[Callable[[], bool]] = None) -> ScanResult:
        """联网扫描全部课程的待交作业。异常应内部消化并写进 ScanResult.errors。"""
        raise NotImplementedError

    def login(self, phone: str, password: str) -> LoginState:
        """账号密码登录（手机号/学号 + 学习通密码）。"""
        raise NotImplementedError

    # ---- 扫码登录（可选实现；不支持时 UI 应隐藏扫码入口）----

    def qr_login_start(self) -> QrCode:
        """开始扫码登录：拉取登录页 → 生成二维码图片，返回 QrCode。"""
        raise NotImplementedError

    def qr_login_poll(self) -> QrStatus:
        """轮询一次扫码状态；confirmed 时内部完成 cookie 落盘与资料获取。"""
        raise NotImplementedError

    def qr_login_refresh(self) -> QrCode:
        """二维码过期后刷新，返回新 QrCode。"""
        raise NotImplementedError

    def qr_login_cancel(self) -> None:
        """取消扫码登录，释放临时会话。"""
        raise NotImplementedError

    def status(self) -> LoginState:
        """当前登录态（不强制联网时可用本地 cookie 判断）。"""
        raise NotImplementedError

    def logout(self) -> None:
        """本地退出登录（清 cookie）。"""
        raise NotImplementedError

    def save_settings(self, changes: dict) -> dict:
        """合并保存设置，返回保存后的完整设置。"""
        raise NotImplementedError

    def close(self) -> None:
        """释放资源。"""
        raise NotImplementedError


DEFAULT_SETTINGS = {
    "refresh_minutes": 30,     # 自动刷新间隔
    "always_on_top": False,     # 旧字段（兼容）：现在由 layer_mode 决定
    "layer_mode": "desktop",    # 窗口层级：desktop=永远在最低层（桌面小组件）/ topmost=置顶
    "window_x": None,           # 窗口位置记忆
    "window_y": None,
    "mini": False,              # 迷你模式
    "autostart": False,         # 开机自启
    "demo_mode": False,         # 演示模式（不连学习通）
    "horizon_days": 90,         # 只关心未来 N 天内截止的作业
    "glass_effect": True,       # 壁纸毛玻璃效果（false=纯色卡片，兼容低配）
    "telemetry_enabled": True,  # 匿名使用统计（首次启动会说明并征求同意，可随时关闭）
}
