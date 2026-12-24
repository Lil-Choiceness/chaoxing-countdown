# -*- coding: utf-8 -*-
"""应用设置读写与 Windows 开机自启（HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run）。

设置文件：data/settings.json，原子写入；文件损坏/缺失时回退 DEFAULT_SETTINGS。
所有函数都不向外抛异常（读写失败返回默认值/False），保证 GUI 不会因此闪退。
"""
from __future__ import annotations

import json
import os
import sys

from core.models import DEFAULT_SETTINGS

__all__ = [
    "APP_DIR", "DATA_DIR", "SETTINGS_FILE", "RUN_KEY", "AUTOSTART_NAME",
    "DEFAULT_SETTINGS", "FROZEN", "ensure_dirs", "load_settings", "save_settings",
    "autostart_command", "apply_autostart", "is_autostart_enabled",
]

FROZEN = bool(getattr(sys, "frozen", False))


def _app_dir() -> str:
    """程序目录：源码运行=项目根目录；打包运行=exe 所在目录（便携）。"""
    if FROZEN:
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _data_dir() -> str:
    """运行时数据目录。

    * 源码运行：项目根目录 ``data/``；
    * 打包运行：**单 exe 默认用 `%LOCALAPPDATA%\\ChaoxingCountdown\\data`**，
      这样把 exe 放在桌面/任意位置都不会在旁边拉出 data 文件夹；
    * 便携模式：如果 exe 同级已存在 ``data/`` 目录（或 ``portable.txt``），
      优先使用它（绿色版整体拷贝时保留登录态）。
    """
    portable = os.path.join(APP_DIR, "data")
    if not FROZEN:
        return portable
    try:
        if os.path.isdir(portable) or os.path.isfile(
                os.path.join(APP_DIR, "portable.txt")):
            return portable
    except OSError:
        pass
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "ChaoxingCountdown", "data")


# 程序根目录 / 运行时数据目录；用绝对路径推算，不依赖启动时的工作目录
APP_DIR = _app_dir()
DATA_DIR = _data_dir()
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "ChaoxingCountdown"

# 窗口位置允许负数（多显示器时可能落在左/上方屏幕）
_POS_KEYS = ("window_x", "window_y")
_INT_KEYS = ("refresh_minutes", "horizon_days")


def ensure_dirs() -> bool:
    """确保运行时数据目录存在（data/）。"""
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        return True
    except OSError:
        return False


def _as_bool(value, default: bool) -> bool:
    """宽松转 bool：兼容 JSON 里手写成的 "1"/"true"/"0" 字符串。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "true", "yes", "on"):
            return True
        if text in ("0", "false", "no", "off", ""):
            return False
    return default


def _as_int(value, default: int) -> int:
    """宽松转 int；bool 当 0/1，其余非法值回退默认值。"""
    if isinstance(value, bool):
        return int(value)
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _sanitize(changes: dict) -> dict:
    """只保留 DEFAULT_SETTINGS 里认识的键，并按默认值类型做宽松校正。"""
    out: dict = {}
    if not isinstance(changes, dict):
        return out
    for key, value in changes.items():
        if key not in DEFAULT_SETTINGS:
            continue
        default = DEFAULT_SETTINGS[key]
        try:
            if key in _POS_KEYS:
                out[key] = None if value is None else _as_int(value, 0)
            elif key in _INT_KEYS:
                out[key] = max(1, _as_int(value, int(default)))
            elif isinstance(default, bool):
                out[key] = _as_bool(value, bool(default))
            else:
                out[key] = value
        except Exception:  # 脏值一律丢弃该项，不影响其他设置
            continue
    return out


def load_settings() -> dict:
    """读取设置并与 DEFAULT_SETTINGS 合并（缺失/损坏的项用默认值）。"""
    result = dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            result.update(_sanitize(raw))
    except Exception:
        pass  # 没文件、JSON 损坏、权限不足——都退回默认设置
    return result


def save_settings(changes: dict) -> dict:
    """合并保存设置（只写认识的键），返回保存后的完整设置。"""
    merged = load_settings()
    merged.update(_sanitize(changes))
    ensure_dirs()
    tmp = SETTINGS_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(merged, f, ensure_ascii=False, indent=1)
        os.replace(tmp, SETTINGS_FILE)   # 原子替换，避免写一半留下坏文件
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return merged


# ---------------------------------------------------------------- 开机自启

def autostart_command() -> str:
    """注册表 Run 值：打包版直接指向 exe；源码版指向 venv pythonw + app.py。"""
    if FROZEN:
        return f'"{os.path.abspath(sys.executable)}"'
    pythonw = os.path.join(APP_DIR, ".venv", "Scripts", "pythonw.exe")
    if not os.path.exists(pythonw):   # venv 被挪走时退回同一解释器目录
        pythonw = os.path.join(APP_DIR, ".venv", "Scripts", "python.exe")
    app_py = os.path.join(APP_DIR, "app.py")
    return f'"{pythonw}" "{app_py}"'


def apply_autostart(enabled: bool) -> bool:
    """写入/删除 HKCU Run 自启项，返回是否成功（非 Windows 返回 False）。"""
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, AUTOSTART_NAME, 0, winreg.REG_SZ,
                                  autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, AUTOSTART_NAME)
                except FileNotFoundError:
                    pass   # 本来就没开，视为成功
        return True
    except OSError:
        return False


def is_autostart_enabled() -> bool:
    """注册表里是否有本程序的自启项（不联网、不读设置文件）。"""
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_QUERY_VALUE) as key:
            value, _ = winreg.QueryValueEx(key, AUTOSTART_NAME)
        return bool(str(value or "").strip())
    except OSError:
        return False
