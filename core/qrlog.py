# -*- coding: utf-8 -*-
"""扫码登录诊断日志：写到 data/qr_debug.log（不记录密码/cookie 内容）。

用户反馈「扫码登录无法使用」时，可把该日志发给开发者定位；
正常使用不产生敏感信息（只记状态/错误摘要）。
"""
from __future__ import annotations

import os
import threading
import time

__all__ = ["log", "LOG_FILE"]

_LOCK = threading.Lock()
_MAX_BYTES = 128 * 1024


def _log_path() -> str:
    try:
        from core.settings import DATA_DIR

        return os.path.join(DATA_DIR, "qr_debug.log")
    except Exception:
        return ""


def log(message: str) -> None:
    """追加一行扫码登录日志（异常/IO 失败静默，绝不影响功能）。"""
    path = _log_path()
    if not path:
        return
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n"
    try:
        with _LOCK:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if os.path.exists(path) and os.path.getsize(path) > _MAX_BYTES:
                try:
                    os.replace(path, path + ".old")
                except OSError:
                    pass
            with open(path, "a", encoding="utf-8") as f:
                f.write(line)
    except Exception:
        pass


def _get_log_file() -> str:
    return _log_path()


LOG_FILE = property(_get_log_file)
