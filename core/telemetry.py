# -*- coding: utf-8 -*-
"""匿名使用统计（安装 / 每日活跃）：隐私优先、可关闭、失败静默。

设计要点
--------
* 只发送：随机安装 ID、事件（install / active）、版本、平台、渠道（默认 direct）；
  绝不发送学习通账号、密码、cookie、课程、作业内容、姓名/学号等任何学习数据。
* 首次安装/启动时由 UI 弹一次说明并征求同意（consent = granted / declined）；
  同意后才发送；设置里关闭 telemetry_enabled 后立即停止；删除 data/telemetry.json
  会生成新的随机安装 ID（相当于新安装）。
* 安装事件每个安装只成功发送一次；活跃事件每天最多成功发送一次（本地记录日期，
  失败会在下次启动时重试）。全部在后台线程执行，超时 5 秒，不影响界面。
* 服务端地址来自内嵌的 assets/analytics.json（部署后填入）；也支持环境变量
  ``CHAOXING_TELEMETRY_URL``（测试/临时覆盖）与 ``CHAOXING_TELEMETRY_DIR``（测试数据目录）。
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

__all__ = [
    "endpoint", "landing_url", "privacy_url", "needs_consent", "set_consent",
    "install_id", "report", "report_async", "state", "today_cn", "check_report",
]

_CN_TZ = timezone(timedelta(hours=8))
_STATE_NAME = "telemetry.json"
_REPORT_LOCK = threading.Lock()
_STATE_LOCK = threading.RLock()
_LAST_THREAD = {"thread": None}


# ---------------------------------------------------------------- 配置
def _resource_root() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base)
    return Path(__file__).resolve().parent.parent


def _read_config() -> dict:
    path = _resource_root() / "assets" / "analytics.json"
    try:
        with open(path, encoding="utf-8-sig") as f:
            raw = json.load(f)
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _clean_url(url: str) -> str:
    url = str(url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return ""
    low = url.lower()
    if "your_" in low or "replace" in low or "example.com" in low:
        return ""
    return url


def landing_url() -> str:
    env = os.environ.get("CHAOXING_LANDING_URL", "").strip()
    if env:
        return _clean_url(env)
    return _clean_url(_read_config().get("landing_url", ""))


def endpoint() -> str:
    env = os.environ.get("CHAOXING_TELEMETRY_URL", "").strip()
    if env:
        return _clean_url(env)
    cfg = _read_config()
    direct = _clean_url(cfg.get("telemetry_url", ""))
    if direct:
        return direct
    landing = landing_url()
    if landing:
        return landing.rstrip("/") + "/api/telemetry"
    return ""


def privacy_url() -> str:
    cfg = _read_url_from_config("privacy_url")
    if cfg:
        return cfg
    landing = landing_url()
    return landing.rstrip("/") + "/privacy.html" if landing else ""


def _read_url_from_config(key: str) -> str:
    return _clean_url(_read_config().get(key, ""))


# ---------------------------------------------------------------- 本地状态
def _state_dir() -> str:
    env = os.environ.get("CHAOXING_TELEMETRY_DIR", "").strip()
    if env:
        return env
    try:
        from core import settings as settings_mod
        return settings_mod.DATA_DIR
    except Exception:
        return str(_resource_root() / "data")


def _state_path() -> str:
    return os.path.join(_state_dir(), _STATE_NAME)


def _load_state() -> dict:
    try:
        with open(_state_path(), encoding="utf-8") as f:
            raw = json.load(f)
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _save_state(state: dict) -> bool:
    try:
        with _STATE_LOCK:
            directory = _state_dir()
            os.makedirs(directory, exist_ok=True)
            path = _state_path()
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(state, f, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
        return True
    except Exception:
        return False


def state() -> dict:
    with _STATE_LOCK:
        return _load_state()


def _ensure_install_id(st: dict | None = None) -> tuple[dict, str]:
    st = st if st is not None else _load_state()
    iid = str(st.get("install_id") or "")
    if len(iid) != 32 or any(c not in "0123456789abcdef" for c in iid.lower()):
        iid = uuid.uuid4().hex
        st["install_id"] = iid
        _save_state(st)
    return st, iid


def install_id() -> str:
    return _ensure_install_id()[1]


def today_cn() -> str:
    return datetime.now(_CN_TZ).strftime("%Y-%m-%d")


def needs_consent(settings: dict | None = None) -> bool:
    """是否需要弹首次同意说明（仅在配置了统计地址且从未选择过时）。"""
    if settings and settings.get("demo_mode"):
        return False
    if not endpoint():
        return False
    st = _load_state()
    return st.get("consent") not in ("granted", "declined")


def set_consent(granted: bool) -> dict:
    with _STATE_LOCK:
        st = _load_state()
        st["consent"] = "granted" if granted else "declined"
        st["consent_at"] = int(time.time())
        if granted:
            _ensure_install_id(st)
        _save_state(st)
        return st


# ---------------------------------------------------------------- 发送
def _post(event: str, install_id_value: str, *, version: str,
          platform: str = "windows", channel: str = "direct") -> bool:
    url = endpoint()
    if not url:
        return False
    payload = {
        "event": event,
        "id": install_id_value,
        "platform": platform,
        "v": version,
        "ch": channel,
    }
    try:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            method="POST",
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "User-Agent": f"ChaoxingCountdown/{version} ({platform})",
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            try:
                resp.read(512)
            except Exception:
                pass
            return 200 <= int(getattr(resp, "status", 200)) < 300
    except Exception:
        return False


def _current_version() -> str:
    try:
        from core.models import APP_VERSION
        return str(APP_VERSION)
    except Exception:
        return "unknown"


def report(settings: dict | None = None, *, version: str | None = None,
           platform: str = "windows", channel: str = "direct",
           today: str | None = None) -> dict:
    """同步发送一次统计（供后台线程/测试调用）。返回 {sent: [...], skipped/error}。"""
    settings = settings or {}
    if not endpoint():
        return {"sent": [], "skipped": "no_endpoint"}
    if settings.get("demo_mode"):
        return {"sent": [], "skipped": "demo_mode"}
    if not bool(settings.get("telemetry_enabled", True)):
        return {"sent": [], "skipped": "disabled"}
    if not _REPORT_LOCK.acquire(blocking=False):
        return {"sent": [], "skipped": "busy"}
    try:
        with _STATE_LOCK:
            st = _load_state()
            if st.get("consent") != "granted":
                return {"sent": [], "skipped": "no_consent"}
            st, iid = _ensure_install_id(st)
        ver = version or _current_version()
        day = today or today_cn()
        sent: list[str] = []

        if not st.get("install_reported"):
            if not _post("install", iid, version=ver, platform=platform, channel=channel):
                return {"sent": sent, "error": "install_failed"}
            st["install_reported"] = True
            st["install_reported_at"] = int(time.time())
            _save_state(st)
            sent.append("install")

        if st.get("last_active_date") != day:
            if not _post("active", iid, version=ver, platform=platform, channel=channel):
                return {"sent": sent, "error": "active_failed"}
            st["last_active_date"] = day
            st["last_active_at"] = int(time.time())
            _save_state(st)
            sent.append("active")

        return {"sent": sent}
    except Exception:
        return {"sent": [], "error": "exception"}
    finally:
        try:
            _REPORT_LOCK.release()
        except Exception:
            pass


def report_async(settings: dict | None = None, **kwargs) -> None:
    """后台发送（不阻塞 UI；同一时间只跑一个线程）。"""
    thread = _LAST_THREAD.get("thread")
    if thread is not None and thread.is_alive():
        return
    snapshot = dict(settings or {})

    def worker() -> None:
        try:
            report(snapshot, **kwargs)
        except Exception:
            pass

    try:
        thread = threading.Thread(target=worker, name="telemetry-report", daemon=True)
        _LAST_THREAD["thread"] = thread
        thread.start()
    except Exception:
        pass


# ---------------------------------------------------------------- 自检（不发送）
def check_report(settings: dict | None = None) -> dict:
    """--telemetry-check 用：只报告配置与本地状态，不发起任何网络请求。"""
    if settings is None:
        try:
            from core import settings as settings_mod
            settings = settings_mod.load_settings()
        except Exception:
            settings = {}
    st = state()
    url = endpoint()
    return {
        "endpoint": url,
        "configured": bool(url),
        "enabled": bool(settings.get("telemetry_enabled", True)),
        "demo_mode": bool(settings.get("demo_mode", False)),
        "consent": st.get("consent") or "",
        "install_id_present": bool(st.get("install_id")),
        "install_reported": bool(st.get("install_reported")),
        "last_active_date": st.get("last_active_date") or "",
        "privacy_url": privacy_url(),
        "landing_url": landing_url(),
        "state_file": _state_path(),
    }
