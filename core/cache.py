# -*- coding: utf-8 -*-
"""本地缓存：上次扫描结果（data/scan_cache.json）与用户资料（data/profile.json）。

- JSON 带 schema_version，datetime 统一 isoformat，原子写入（os.replace）。
- 读取时任何损坏/版本不符都返回 None，让 UI 走"无缓存"流程而不是闪退。
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from typing import Optional

from core.models import Assignment, ScanResult
from core.settings import DATA_DIR

__all__ = [
    "CACHE_FILE", "PROFILE_FILE", "SCHEMA_VERSION",
    "save_result", "load_result", "clear_cache",
    "save_profile", "load_profile", "clear_profile",
]

CACHE_FILE = os.path.join(DATA_DIR, "scan_cache.json")
PROFILE_FILE = os.path.join(DATA_DIR, "profile.json")
SCHEMA_VERSION = 1

_LOCK = threading.RLock()


# ---------------------------------------------------------------- 基础工具

def _ensure_parent(path: str) -> None:
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)


def _atomic_write_json(path: str, data) -> bool:
    """写临时文件再 os.replace，避免进程中途退出留下坏 JSON。"""
    tmp = path + ".tmp"
    try:
        _ensure_parent(path)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        return True
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def _iso(dt) -> Optional[str]:
    if isinstance(dt, datetime):
        return dt.isoformat()
    return None


def _parse_dt(value) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip())
    except ValueError:
        return None


def _assignment_to_dict(a: Assignment) -> dict:
    return {
        "uid": a.uid,
        "course": a.course,
        "title": a.title,
        "status": a.status,
        "deadline": _iso(a.deadline),
        "deadline_raw": a.deadline_raw,
        "url": a.url,
        "index": int(a.index or 0),
    }


def _assignment_from_dict(raw) -> Optional[Assignment]:
    if not isinstance(raw, dict):
        return None
    try:
        return Assignment(
            uid=str(raw.get("uid") or ""),
            course=str(raw.get("course") or ""),
            title=str(raw.get("title") or ""),
            status=str(raw.get("status") or ""),
            deadline=_parse_dt(raw.get("deadline")),
            deadline_raw=str(raw.get("deadline_raw") or ""),
            url=str(raw.get("url") or ""),
            index=int(raw.get("index") or 0),
        )
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- 扫描结果

def save_result(result: ScanResult) -> bool:
    """把 ScanResult 序列化写入缓存，返回是否成功。"""
    if not isinstance(result, ScanResult):
        return False
    try:
        assignments = []
        for item in result.assignments or []:
            try:
                assignments.append(_assignment_to_dict(item))
            except Exception:
                continue   # 单条脏数据不拖垮整个缓存
        payload = {
            "schema_version": SCHEMA_VERSION,
            "result": {
                "assignments": assignments,
                "errors": [str(e) for e in (result.errors or [])],
                "course_count": int(result.course_count or 0),
                "scanned_at": _iso(result.scanned_at),
                "duration_s": float(result.duration_s or 0.0),
                "user_name": str(result.user_name or ""),
                "school": str(result.school or ""),
                "need_login": bool(result.need_login),
                "message": str(result.message or ""),
            },
        }
        with _LOCK:
            return _atomic_write_json(CACHE_FILE, payload)
    except Exception:
        return False


def load_result() -> Optional[ScanResult]:
    """读取缓存；无文件、JSON 损坏或 schema 版本不符时返回 None。"""
    try:
        with _LOCK:
            if not os.path.exists(CACHE_FILE):
                return None
            with open(CACHE_FILE, encoding="utf-8") as f:
                raw = json.load(f)
        if not isinstance(raw, dict):
            return None
        if int(raw.get("schema_version") or 0) != SCHEMA_VERSION:
            return None
        body = raw.get("result")
        if not isinstance(body, dict):
            return None
        assignments = []
        for item in body.get("assignments") or []:
            a = _assignment_from_dict(item)
            if a is not None:
                assignments.append(a)
        errors = [str(e) for e in (body.get("errors") or []) if e]
        try:
            course_count = int(body.get("course_count") or 0)
        except (TypeError, ValueError):
            course_count = 0
        try:
            duration_s = float(body.get("duration_s") or 0.0)
        except (TypeError, ValueError):
            duration_s = 0.0
        return ScanResult(
            assignments=assignments,
            errors=errors,
            course_count=course_count,
            scanned_at=_parse_dt(body.get("scanned_at")),
            duration_s=duration_s,
            user_name=str(body.get("user_name") or ""),
            school=str(body.get("school") or ""),
            need_login=bool(body.get("need_login")),
            message=str(body.get("message") or ""),
        )
    except Exception:
        return None


def clear_cache() -> bool:
    """删除扫描结果缓存（不清 profile），返回是否已清空。"""
    try:
        with _LOCK:
            for path in (CACHE_FILE, CACHE_FILE + ".tmp"):
                try:
                    os.remove(path)
                except FileNotFoundError:
                    continue
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- 用户资料

def save_profile(user_name: str = "", school: str = "") -> bool:
    """缓存用户名/学校，供 status() 不联网展示。"""
    try:
        payload = {
            "user_name": str(user_name or "").strip(),
            "school": str(school or "").strip(),
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }
        with _LOCK:
            return _atomic_write_json(PROFILE_FILE, payload)
    except Exception:
        return False


def load_profile() -> Optional[dict]:
    """读取缓存的用户资料 {user_name, school}；无缓存/损坏返回 None。"""
    try:
        with _LOCK:
            if not os.path.exists(PROFILE_FILE):
                return None
            with open(PROFILE_FILE, encoding="utf-8") as f:
                raw = json.load(f)
        if not isinstance(raw, dict):
            return None
        return {
            "user_name": str(raw.get("user_name") or "").strip(),
            "school": str(raw.get("school") or "").strip(),
        }
    except Exception:
        return None


def clear_profile() -> bool:
    """删除用户资料缓存，返回是否已清空。"""
    try:
        with _LOCK:
            for path in (PROFILE_FILE, PROFILE_FILE + ".tmp"):
                try:
                    os.remove(path)
                except FileNotFoundError:
                    continue
        return True
    except OSError:
        return False
