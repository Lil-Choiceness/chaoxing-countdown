# -*- coding: utf-8 -*-
"""演示控制器：不联网，用贴近真实的假数据驱动 UI（截图/演示/首次体验用）。

用法：
    from core.mock import MockController
    c = MockController()
    c.scan()  # 约 1.2 秒模拟扫描进度
"""
from __future__ import annotations

import time
from datetime import timedelta
from typing import Callable, Optional

from core.models import (
    DEFAULT_SETTINGS,
    Assignment,
    LoginState,
    ScanProgress,
    ScanResult,
    make_uid,
    now_cn,
)


def sample_assignments() -> list[Assignment]:
    """返回一组覆盖各种状态的假作业（截止时间相对当前时刻生成，数量足够演示滚动）。"""
    now = now_cn()

    def at(delta: timedelta) -> "object":
        return now + delta

    raw = [
        # (课程, 标题, 状态, 距截止, 详情)
        ("高等数学（下）", "第七章 二重积分 课后作业", "待提交",
         timedelta(hours=3, minutes=12), "11-28 18:00"),
        ("大学英语（三）", "Unit 5 作文：My Campus Life", "待提交",
         timedelta(hours=21, minutes=40), "11-29 12:00"),
        ("数据结构与算法", "实验四：二叉树的遍历与线索化", "待提交",
         timedelta(days=2, hours=5, minutes=8), "11-30 23:59"),
        ("计算机网络", "第 6 章 网络层 单元测验", "待提交",
         timedelta(days=5, hours=2, minutes=30), "12-03 20:00"),
        ("马克思主义基本原理", "实践报告：参观红色教育基地", "待批阅",
         timedelta(days=12, hours=1), "12-10 18:00"),
        ("线性代数", "期中测试（补交）", "已截止",
         timedelta(days=-1, hours=-2), "11-27 20:00"),
        ("大学物理实验", "实验报告：示波器的使用", "待提交", None, ""),
        ("概率论与数理统计", "第五章 大数定律习题", "待提交",
         timedelta(days=8, hours=4), "12-06 22:00"),
        ("中国近现代史纲要", "读书笔记：辛亥革命", "待提交",
         timedelta(days=14, hours=6), "12-12 23:59"),
        ("Python 程序设计", "课程设计：数据可视化小工具", "待提交",
         timedelta(days=21, hours=3), "12-19 18:00"),
        ("大学体育（三）", "体测成绩确认", "待提交",
         timedelta(days=3, hours=9), "12-01 12:00"),
    ]
    out: list[Assignment] = []
    for i, (course, title, status, delta, deadline_raw) in enumerate(raw):
        deadline = at(delta) if delta is not None else None
        out.append(Assignment(
            uid=make_uid(course, title, deadline_raw),
            course=course,
            title=title,
            status=status,
            deadline=deadline.replace(second=0, microsecond=0) if deadline else None,
            deadline_raw=deadline_raw,
            url="https://mooc1.chaoxing.com/",
            index=i + 1,
        ))
    return out


class MockController:
    """实现 core.models.Controller 的演示版本。"""

    def __init__(self) -> None:
        self.settings = dict(DEFAULT_SETTINGS)
        self.settings["demo_mode"] = True
        self._cached: Optional[ScanResult] = None
        self._logged_in = True

    def get_cached(self) -> Optional[ScanResult]:
        if self._cached is None:
            self._cached = ScanResult(
                assignments=sample_assignments(),
                course_count=6,
                scanned_at=now_cn() - timedelta(minutes=12),
                duration_s=2.4,
                user_name="演示同学",
                school="示例大学",
                errors=[],
            )
        return self._cached

    def scan(self,
             progress: Optional[Callable[[ScanProgress], None]] = None,
             cancelled: Optional[Callable[[], bool]] = None) -> ScanResult:
        total = 6
        started = time.time()
        if progress:
            progress(ScanProgress(stage="courses", current=1, total=total,
                                  message="正在获取课程列表…"))
        for i in range(1, total + 1):
            if cancelled and cancelled():
                break
            time.sleep(0.18)
            if progress:
                progress(ScanProgress(stage="homework", current=i, total=total,
                                      message=f"正在扫描第 {i}/{total} 门课程…"))
        result = ScanResult(
            assignments=sample_assignments(),
            course_count=total,
            scanned_at=now_cn(),
            duration_s=round(time.time() - started, 2),
            user_name="演示同学",
            school="示例大学",
        )
        self._cached = result
        if progress:
            progress(ScanProgress(stage="done", current=total, total=total,
                                  message="扫描完成"))
        return result

    def login(self, phone: str, password: str) -> LoginState:
        if not phone or not password:
            return LoginState(False, "请填写手机号/学号和密码")
        self._logged_in = True
        return LoginState(True, "登录成功（演示模式）", "演示同学", "示例大学")

    def status(self) -> LoginState:
        return LoginState(self._logged_in, "演示模式" if self._logged_in else "未登录",
                          "演示同学" if self._logged_in else "", "示例大学")

    # ---- 扫码登录（演示版：不会真的生成二维码，UI 显示占位图）----

    def qr_login_start(self) -> "QrCode":
        from core.models import QrCode
        self._qr_polls = 0
        self._qr_ready = True
        return QrCode(uuid="demo-qr", enc="demo-enc", image_png=b"",
                      expires_in=150)

    def qr_login_poll(self) -> "QrStatus":
        from core.models import (
            QR_CONFIRMED,
            QR_SCANNED,
            QR_WAITING,
            LoginState,
            QrStatus,
        )
        if not getattr(self, "_qr_ready", False):
            return QrStatus(QR_WAITING, "请先获取二维码")
        self._qr_polls = getattr(self, "_qr_polls", 0) + 1
        if self._qr_polls <= 1:
            return QrStatus(QR_WAITING, "请用学习通 App 扫描二维码（演示）")
        if self._qr_polls <= 2:
            return QrStatus(QR_SCANNED, "已扫描，请在手机上确认登录（演示）",
                            nickname="演示同学")
        self._logged_in = True
        return QrStatus(QR_CONFIRMED, "登录成功（演示）",
                        login_state=LoginState(True, "登录成功（演示）",
                                               "演示同学", "示例大学"))

    def qr_login_refresh(self) -> "QrCode":
        return self.qr_login_start()

    def qr_login_cancel(self) -> None:
        self._qr_ready = False

    def logout(self) -> None:
        self._logged_in = False

    def save_settings(self, changes: dict) -> dict:
        self.settings.update(changes or {})
        return dict(self.settings)

    def close(self) -> None:
        pass
