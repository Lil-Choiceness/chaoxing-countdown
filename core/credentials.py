# -*- coding: utf-8 -*-
"""学习通账号密码的本地加密存储（Windows DPAPI，data/credentials.bin）。

明文只在进程内存里出现：落盘前用 CryptProtectData 加密（仅当前 Windows
用户可解密），读取时 CryptUnprotectData 解开。任何异常都吞掉并返回
None/False——凭据损坏不应该让整个程序起不来。
"""
from __future__ import annotations

import ctypes
import json
import os
import threading
from ctypes import wintypes

from core.settings import DATA_DIR

__all__ = [
    "CREDENTIALS_FILE",
    "save_credentials", "load_credentials", "clear_credentials", "has_credentials",
]

CREDENTIALS_FILE = os.path.join(DATA_DIR, "credentials.bin")

CRYPTPROTECT_UI_FORBIDDEN = 0x01

_LOCK = threading.RLock()
_APIS = None   # 延迟初始化 (crypt32, kernel32)，首次使用时加载


class _DataBlob(ctypes.Structure):
    """Win32 DATA_BLOB（cbData + 指针）。"""

    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.c_void_p),
    ]


def _load_apis():
    """加载 crypt32/kernel32 并声明函数签名（避免 64 位下指针被截断）。"""
    global _APIS
    if _APIS is not None:
        return _APIS
    if os.name != "nt":
        raise OSError("DPAPI 仅 Windows 可用")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob),      # pDataIn
        wintypes.LPCWSTR,               # szDataDescr
        ctypes.POINTER(_DataBlob),      # pOptionalEntropy
        ctypes.c_void_p,                # pvReserved
        ctypes.c_void_p,                # pPromptStruct
        wintypes.DWORD,                 # dwFlags
        ctypes.POINTER(_DataBlob),      # pDataOut
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),      # pDataIn
        ctypes.POINTER(wintypes.LPWSTR),  # ppszDataDescr（可为 None）
        ctypes.POINTER(_DataBlob),      # pOptionalEntropy
        ctypes.c_void_p,                # pvReserved
        ctypes.c_void_p,                # pPromptStruct
        wintypes.DWORD,                 # dwFlags
        ctypes.POINTER(_DataBlob),      # pDataOut
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    _APIS = (crypt32, kernel32)
    return _APIS


def _protect(data: bytes):
    """DPAPI 加密；成功返回密文字节，失败返回 None。"""
    crypt32, kernel32 = _load_apis()
    buf = ctypes.create_string_buffer(data, len(data)) if data else ctypes.create_string_buffer(1)
    in_blob = _DataBlob(len(data), ctypes.cast(buf, ctypes.c_void_p))
    out_blob = _DataBlob()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob), None, None, None, None,
        CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob))
    if not ok:
        return None
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)   # DPAPI 分配的内存必须 LocalFree


def _unprotect(blob: bytes):
    """DPAPI 解密；成功返回明文字节，失败返回 None。"""
    crypt32, kernel32 = _load_apis()
    if not blob:
        return None
    buf = ctypes.create_string_buffer(blob, len(blob))
    in_blob = _DataBlob(len(blob), ctypes.cast(buf, ctypes.c_void_p))
    out_blob = _DataBlob()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, None, None, None,
        CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob))
    if not ok:
        return None
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _ensure_parent() -> None:
    parent = os.path.dirname(CREDENTIALS_FILE)
    if parent:
        os.makedirs(parent, exist_ok=True)


def save_credentials(phone: str, password: str) -> bool:
    """加密保存账号密码（JSON: {"phone","password"}），返回是否成功。"""
    try:
        phone = str(phone or "").strip()
        password = str(password or "")
        if not phone or not password:
            return False
        payload = json.dumps(
            {"phone": phone, "password": password}, ensure_ascii=False
        ).encode("utf-8")
        blob = _protect(payload)
        if not blob:
            return False
        with _LOCK:
            _ensure_parent()
            tmp = CREDENTIALS_FILE + ".tmp"
            try:
                with open(tmp, "wb") as f:
                    f.write(blob)
                os.replace(tmp, CREDENTIALS_FILE)   # 原子替换，杜绝半个文件
            except OSError:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                return False
        return True
    except Exception:
        return False


def load_credentials():
    """读取并解密账号密码；无凭据/文件损坏/解密失败一律返回 None。

    返回 (phone, password) 元组。
    """
    if os.name != "nt":
        return None
    try:
        with _LOCK:
            if not os.path.exists(CREDENTIALS_FILE):
                return None
            with open(CREDENTIALS_FILE, "rb") as f:
                blob = f.read()
        if not blob:
            return None
        raw = _unprotect(blob)
        if not raw:
            return None
        data = json.loads(raw.decode("utf-8"))
        phone = str(data.get("phone") or "").strip()
        password = str(data.get("password") or "")
        if not phone or not password:
            return None
        return phone, password
    except Exception:
        return None


def clear_credentials() -> bool:
    """删除本地凭据文件，返回是否已清空（文件本来就不存在也算成功）。"""
    try:
        with _LOCK:
            for path in (CREDENTIALS_FILE, CREDENTIALS_FILE + ".tmp"):
                try:
                    os.remove(path)
                except FileNotFoundError:
                    continue
        return True
    except OSError:
        return False


def has_credentials() -> bool:
    """本地是否存有可用凭据（会真解密验证，避免坏文件骗过登录引导）。"""
    return load_credentials() is not None
