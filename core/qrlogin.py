# -*- coding: utf-8 -*-
"""学习通扫码登录（二维码登录）的 HTTP 会话与解析纯函数。

协议（2026-11-08 实测）：
1. GET passport2.chaoxing.com/login → 登录页隐藏域 uuid/enc/doubleFactorLogin/
   forbidotherlogin，二维码图片地址 /createqr?uuid=<uuid>&fid=-1；
2. GET /createqr?uuid=...&fid=-1 → 二维码 PNG 字节；
3. POST /getauthstatus/v2（form: enc/uuid/doubleFactorLogin/forbidotherlogin）
   → JSON：status=true 成功；type 为字符串（4=已扫码待确认 2=失效 6=取消
   7=出错 3=等待中）；
4. POST /refreshQRCode → {enc, uuid}，再取 /createqr 新图；
5. 成功后 GET i.chaoxing.com 完成跳转，cookies 由调用方（core.service）落盘。

本模块只负责协议交互；所有异常都内部消化为 QrCode.error / QrStatus(QR_ERROR)，
不向调用方抛异常。UI 侧按 POLL_INTERVAL 轮询，二维码有效期为 EXPIRE_SECONDS。
"""
from __future__ import annotations

import html as html_mod
import re
import time
from typing import Optional

import requests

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

__all__ = [
    "QRLoginSession",
    "parse_qr_page",
    "parse_qr_status",
    "image_size",
    "POLL_INTERVAL",
    "EXPIRE_SECONDS",
    "URL_LOGIN_PAGE",
    "URL_CREATE_QR",
    "URL_AUTH_STATUS",
    "URL_REFRESH_QR",
    "URL_BASE",
]

# 接口地址
URL_LOGIN_PAGE = "https://passport2.chaoxing.com/login"
URL_CREATE_QR = "https://passport2.chaoxing.com/createqr"
URL_AUTH_STATUS = "https://passport2.chaoxing.com/getauthstatus/v2"
URL_REFRESH_QR = "https://passport2.chaoxing.com/refreshQRCode"
URL_BASE = "https://i.chaoxing.com"

LOGIN_REFER = "https://i.chaoxing.com"
QR_FID = "-1"                 # 登录页二维码固定 fid=-1（个人登录）
POLL_INTERVAL = 2.0           # UI 轮询间隔（秒）
EXPIRE_SECONDS = 150          # 二维码有效期（页面 JS 为 3s×50 次）
LOGIN_MARKERS = ("passport2.chaoxing.com/login", "用户登录")
TIMEOUT = 20.0

_FALLBACK_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/118.0.0.0 Safari/537.36")

# 隐藏域提取：兼容 id/value 先后顺序与单双引号/无引号
_HIDDEN_PATTERNS = (
    r'id\s*=\s*["\']%s["\'][^>]*?value\s*=\s*["\']([^"\']*)["\']',
    r'value\s*=\s*["\']([^"\']*)["\'][^>]*?id\s*=\s*["\']%s["\']',
    r'id\s*=\s*%s(?:\s|>)[^>]*?value\s*=\s*([^\s>]+)',
    r'value\s*=\s*([^\s>]+)[^>]*?id\s*=\s*%s(?:\s|>)',
)


# ---------------------------------------------------------------- 外部依赖（延迟导入，避免循环）

def _repair_text(value) -> str:
    """复用 core.service 的乱码修复（延迟导入，避免 qrlogin↔service 循环依赖）。"""
    try:
        from core.service import _repair_text as repair
        return repair(value)
    except Exception:
        return str(value or "").strip()


def _vendor_ua() -> str:
    """复用 vendor 客户端的 UA（真实浏览器 UA，降低被风控概率）。"""
    try:
        from vendor.xuexitong_client import UA
        return str(UA)
    except ImportError:
        pass
    try:  # vendor/ 被直接加进 sys.path 的场景
        from xuexitong_client import UA
        return str(UA)
    except ImportError:
        return _FALLBACK_UA


def _friendly_error(exc) -> str:
    """异常 → 一行中文提示（用于 QrCode.error / QrStatus.message）。"""
    text = " ".join(_repair_text(exc).split())
    low = text.lower()
    hints = ("timeout", "timed out", "connection", "network", "proxy",
             "ssl", "max retries", "httpsconnectionpool", "connect")
    if any(k in low for k in hints):
        return "网络连接失败，请检查网络后重试"
    return text[:100] if text else "未知错误"


# ---------------------------------------------------------------- 纯函数（可单测）

def _hidden_value(page_html: str, input_id: str) -> str:
    """提取隐藏域 value（兼容 id/value 顺序与引号差异）。"""
    for pattern in _HIDDEN_PATTERNS:
        try:
            match = re.search(pattern % re.escape(input_id), page_html,
                              re.IGNORECASE | re.DOTALL)
        except re.error:  # pragma: no cover - 模式固定，不会发生
            continue
        if match:
            return html_mod.unescape(match.group(1)).strip()
    return ""


def parse_qr_page(page_html: str) -> dict:
    """解析学习通登录页：返回 uuid/enc/双因子/限制登录/二维码地址。

    页面结构变化时尽量降级：uuid 还能从 <img src="/createqr?uuid=..."> 兜底，
    字段缺失返回空串，由调用方决定是否报错。
    """
    text = str(page_html or "")
    data = {
        "uuid": _hidden_value(text, "uuid"),
        "enc": _hidden_value(text, "enc"),
        "double_factor_login": _hidden_value(text, "doubleFactorLogin") or "0",
        "forbid_other_login": _hidden_value(text, "forbidotherlogin") or "0",
        "qr_src": "",
    }
    match = re.search(
        r'(?:https?://passport2\.chaoxing\.com)?/createqr\?uuid=([^&"\'\s]+)'
        r'(?:&amp;|&)fid=(-?\d+)', text, re.IGNORECASE)
    if match:
        data["qr_src"] = f"/createqr?uuid={match.group(1)}&fid={match.group(2)}"
        if not data["uuid"]:
            data["uuid"] = html_mod.unescape(match.group(1)).strip()
    return data


def _truthy(value) -> bool:
    """宽松真值判断（服务端字段可能是 bool/1/"true"/"1"）。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return False


def parse_qr_status(payload) -> QrStatus:
    """getauthstatus/v2 的 JSON → QrStatus（type 可能是字符串也可能是数字）。"""
    if not isinstance(payload, dict):
        return QrStatus(QR_ERROR, "扫码状态响应格式异常，请刷新二维码后重试")

    nickname = _repair_text(payload.get("nickname") or "")
    message = _repair_text(payload.get("mes") or "")
    if _truthy(payload.get("status")):
        if _truthy(payload.get("containTwoFactorLogin")):
            return QrStatus(QR_ERROR, "该账号需要二次验证，请改用账号密码登录")
        return QrStatus(QR_CONFIRMED, "登录成功", nickname=nickname)

    raw_type = payload.get("type")
    qr_type = "" if raw_type is None else str(raw_type).strip()
    if qr_type == "4":   # 已扫码，等手机确认
        text = f"{nickname} 已扫码，请在手机上确认登录" if nickname \
            else "已扫码，请在手机上确认登录"
        return QrStatus(QR_SCANNED, text, nickname=nickname)
    if qr_type == "2":   # 二维码/会话失效
        return QrStatus(QR_EXPIRED, "二维码已失效，请刷新后重试")
    if qr_type == "6":   # 手机端取消
        return QrStatus(QR_CANCELLED, "手机端已取消登录")
    if qr_type == "7":   # 服务端报错
        return QrStatus(QR_ERROR, ("扫码登录失败：" + message) if message
                        else "扫码登录失败，请重试")
    if qr_type:          # 3 及其他未列举的 type 都按"等待中"处理
        return QrStatus(QR_WAITING, "请用学习通 App 扫描二维码并在手机上确认登录")
    return QrStatus(QR_ERROR, "扫码状态无法识别，请刷新二维码后重试")


def image_size(data: bytes) -> Optional[tuple[int, int]]:
    """读取 PNG 图片宽高（自检/单测用；非 PNG 返回 None）。"""
    if not isinstance(data, (bytes, bytearray)) or len(data) < 24:
        return None
    if bytes(data[:8]) != b"\x89PNG\r\n\x1a\n":
        return None
    try:
        width = int.from_bytes(bytes(data[16:20]), "big")
        height = int.from_bytes(bytes(data[20:24]), "big")
    except (TypeError, ValueError):  # pragma: no cover - bytes 切片不会失败
        return None
    return (width, height) if width > 0 and height > 0 else None


def _looks_like_image(data: bytes) -> bool:
    """按文件头判断是否图片（服务端 content-type 不可信，只认字节）。"""
    if not isinstance(data, (bytes, bytearray)) or len(data) < 8:
        return False
    head = bytes(data[:12])
    return (
        head.startswith(b"\x89PNG\r\n\x1a\n")
        or head.startswith(b"\xff\xd8\xff")          # JPEG
        or head.startswith(b"GIF87a") or head.startswith(b"GIF89a")
        or (head.startswith(b"RIFF") and head[8:12] == b"WEBP")
    )


# ---------------------------------------------------------------- 扫码会话

class QRLoginSession:
    """一次扫码登录流程的会话（网页登录页 + 二维码图片 + 状态轮询）。

    UI 用法：start() 拿二维码 → 每 POLL_INTERVAL 秒 poll() 一次 → 状态
    QR_EXPIRED 时 refresh()，QR_CANCELLED/QR_ERROR 时提示/重试，confirmed 后
    由 core.service 落盘 cookie；结束时 cancel()。
    """

    def __init__(self, timeout: float = TIMEOUT,
                 poll_interval: float = POLL_INTERVAL,
                 expire_seconds: int = EXPIRE_SECONDS) -> None:
        self.timeout = float(timeout)
        self.poll_interval = float(poll_interval)
        self.expire_seconds = int(expire_seconds)
        self.session = self._build_session()
        self.uuid = ""
        self.enc = ""
        self.double_factor_login = "0"
        self.forbid_other_login = "0"
        self._created_at = 0.0      # 本张二维码生成时刻（monotonic）
        self._closed = False

    # ---------------- 内部 ----------------

    @staticmethod
    def _build_session() -> requests.Session:
        """带 UA/Referer 的独立会话（不复用密码登录的 requests.Session）。"""
        session = requests.Session()
        session.headers.update({
            "User-Agent": _vendor_ua(),
            "Referer": URL_LOGIN_PAGE,
            "Accept-Language": "zh-CN,zh;q=0.9",
        })
        return session

    def _ensure_session(self) -> None:
        """cancel 过的会话在重新 start 时重建。"""
        if self._closed or self.session is None:
            self.session = self._build_session()
            self._closed = False

    def _expired(self) -> bool:
        """本地判断二维码是否超过有效期（服务端 type=2 也会兜底）。"""
        return bool(self._created_at) and \
            (time.monotonic() - self._created_at) > self.expire_seconds

    def _fetch_qr_image(self) -> bytes:
        """取二维码图片字节；失败返回 b""。"""
        try:
            resp = self.session.get(URL_CREATE_QR, timeout=self.timeout,
                                    params={"uuid": self.uuid, "fid": QR_FID})
            if int(getattr(resp, "status_code", 0) or 0) != 200:
                return b""
            return bytes(getattr(resp, "content", b"") or b"")
        except Exception:
            return b""

    def _new_qr_code(self) -> QrCode:
        """用当前 uuid/enc 拉图片并组装 QrCode（start/refresh 共用）。"""
        image = self._fetch_qr_image()
        if not image:
            return QrCode(uuid=self.uuid, enc=self.enc,
                          error="二维码图片获取失败，请重试或改用账号密码登录")
        if not _looks_like_image(image):
            return QrCode(uuid=self.uuid, enc=self.enc,
                          error="二维码图片格式异常，请刷新后重试")
        self._created_at = time.monotonic()
        return QrCode(uuid=self.uuid, enc=self.enc, image_png=image,
                      expires_in=self.expire_seconds)

    def _post_auth_status(self):
        """请求一次扫码状态；返回 JSON dict，失败返回 None。"""
        resp = self.session.post(URL_AUTH_STATUS, timeout=self.timeout, data={
            "enc": self.enc,
            "uuid": self.uuid,
            "doubleFactorLogin": self.double_factor_login,
            "forbidotherlogin": self.forbid_other_login,
        })
        try:
            payload = resp.json()
        except Exception:
            return None
        return payload if isinstance(payload, dict) else None

    # ---------------- 对外接口 ----------------

    def start(self) -> QrCode:
        """拉登录页 + 生成二维码图片；失败返回带 error 的 QrCode。"""
        try:
            self._ensure_session()
            resp = self.session.get(URL_LOGIN_PAGE, timeout=self.timeout, params={
                "fid": "",
                "newversion": "true",
                "refer": LOGIN_REFER,
            })
            page = parse_qr_page(getattr(resp, "text", "") or "")
            if not page["uuid"] or not page["enc"]:
                return QrCode(error="登录页解析失败（未找到二维码参数），请改用账号密码登录")
            self.uuid = page["uuid"]
            self.enc = page["enc"]
            self.double_factor_login = page["double_factor_login"] or "0"
            self.forbid_other_login = page["forbid_other_login"] or "0"
            return self._new_qr_code()
        except Exception as exc:
            return QrCode(error="获取二维码失败：" + _friendly_error(exc))

    def poll(self) -> QrStatus:
        """轮询一次扫码状态（UI 每 POLL_INTERVAL 秒调一次）。"""
        try:
            if not self.uuid or not self.enc:
                return QrStatus(QR_ERROR, "尚未获取二维码，请先重新获取")
            if self._closed:
                return QrStatus(QR_ERROR, "扫码会话已关闭，请重新获取二维码")
            if self._expired():
                return QrStatus(QR_EXPIRED, "二维码已过期，请点击刷新")
            payload = self._post_auth_status()
            if payload is None:
                return QrStatus(QR_ERROR, "扫码状态查询失败，请重试")
            return parse_qr_status(payload)
        except Exception as exc:
            return QrStatus(QR_ERROR, "扫码状态查询失败：" + _friendly_error(exc))

    def refresh(self) -> QrCode:
        """二维码过期后刷新（POST /refreshQRCode 拿新 uuid/enc 再取新图）。"""
        try:
            if self._closed or not self.uuid or not self.enc:
                return self.start()   # 会话没建立起来时直接重新开始
            payload = None
            try:
                resp = self.session.post(URL_REFRESH_QR, timeout=self.timeout, data={})
                payload = resp.json()
            except Exception:
                payload = None
            uuid = str(payload.get("uuid") or "").strip() \
                if isinstance(payload, dict) else ""
            enc = str(payload.get("enc") or "").strip() \
                if isinstance(payload, dict) else ""
            if not uuid or not enc:
                return self.start()   # 刷新接口不可用：退回完整重新拉二维码
            self.uuid, self.enc = uuid, enc
            return self._new_qr_code()
        except Exception as exc:
            return QrCode(error="刷新二维码失败：" + _friendly_error(exc))

    def finalize(self) -> tuple[bool, str]:
        """成功后 GET i.chaoxing.com 完成跳转，确认不再停在登录页。"""
        try:
            resp = self.session.get(URL_BASE, timeout=self.timeout)
            text = str(getattr(resp, "text", "") or "")
            url = str(getattr(resp, "url", "") or "")
            if any(marker in url or marker in text for marker in LOGIN_MARKERS):
                return False, "扫码登录未完成（仍跳转登录页），请重试"
            return True, ""
        except Exception as exc:
            return False, "登录跳转失败：" + _friendly_error(exc)

    def cookies_dict(self) -> dict:
        """当前会话 cookies → {name: value}（与 vendor 落盘格式一致）。"""
        try:
            return {cookie.name: cookie.value for cookie in self.session.cookies}
        except Exception:
            return {}

    def cancel(self) -> None:
        """取消扫码登录，释放临时 HTTP 会话（可再次 start）。"""
        self.uuid = ""
        self.enc = ""
        self._created_at = 0.0
        self._closed = True
        try:
            self.session.close()
        except Exception:
            pass
