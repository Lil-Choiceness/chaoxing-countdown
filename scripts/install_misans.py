# -*- coding: utf-8 -*-
"""从官方渠道下载并安装 MiSans 字体到「当前用户」（无需管理员权限）。

MiSans 是小米开源（但版权归小米）的中文字体，官方下载页：
    https://hyperos.mi.com/font-download/MiSans.zip   （约 227 MB，含全部语言）

本脚本特点
----------
* 不随项目仓库分发任何字体文件：安装时从官方地址下载，遵循 MiSans 许可协议。
* 默认只安装界面需要的 5 个中文 TTF（Regular / Medium / Demibold / Semibold / Bold）。
* 优先用 **HTTP Range + zip 中央目录** 只下载这 5 个 TTF（约 27 MB），
  避免下载 227 MB 整包；失败时自动回退整包下载（带进度条），并缓存到临时目录。
* 安装到 ``%LOCALAPPDATA%\\Microsoft\\Windows\\Fonts\\``（当前用户字体目录），
  在 ``HKCU\\Software\\Microsoft\\Windows NT\\CurrentVersion\\Fonts`` 写注册表，
  调用 ``SendMessageTimeout(HWND_BROADCAST, WM_FONTCHANGE)`` 广播字体变更。
* 幂等：已安装的跳过；``--force`` 强制重装；可 ``--check`` 只检查、``--uninstall`` 卸载。

用法
----
    python scripts\\install_misans.py              # 下载并安装（已装则跳过）
    python scripts\\install_misans.py --check      # 只检查是否已安装（不联网）
    python scripts\\install_misans.py --force      # 强制重新下载安装
    python scripts\\install_misans.py --uninstall  # 卸载本脚本安装的字体
    python scripts\\install_misans.py --zip D:\\MiSans.zip   # 用本地已下载的官方 zip 安装

注意：MiSans 字体版权归小米所有，许可协议禁止再分发字体文件；
本仓库只提供安装脚本，不包含任何字体文件。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import struct
import sys
import tempfile
import time
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

# ---------------------------------------------------------------- 常量

OFFICIAL_PAGE = "https://hyperos.mi.com/font-download/"
# 允许用环境变量覆盖下载地址（镜像/内网测试用；默认官方地址）
URL = os.environ.get("MISANS_URL", "https://hyperos.mi.com/font-download/MiSans.zip")

WEIGHTS = ("Regular", "Medium", "Demibold", "Semibold", "Bold")
# zip 内路径（小写）→ 本地安装文件名
WANTED = {f"misans/ttf/misans-{w.lower()}.ttf": f"MiSans-{w}.ttf" for w in WEIGHTS}
WANTED_BASENAMES = {Path(p).name: local for p, local in WANTED.items()}

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/118.0.0.0 Safari/537.36")

MIN_TTF_SIZE = 100 * 1024          # 合法 TTF 至少 100KB
TTF_MAGIC = (b"\x00\x01\x00\x00", b"true", b"OTTO", b"ttcf")

FONT_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") \
    / "Microsoft" / "Windows" / "Fonts"
REG_KEY = r"Software\Microsoft\Windows NT\CurrentVersion\Fonts"
CACHE_DIR = Path(tempfile.gettempdir()) / "chaoxing_misans_cache"

C_RED = "\033[31m"
C_GREEN = "\033[32m"
C_YELLOW = "\033[33m"
C_RESET = "\033[0m"


class DownloadError(Exception):
    """下载/解析失败（消息为给用户看的中文提示）。"""


class RangeUnsupported(DownloadError):
    """服务器不支持 Range 或 zip 结构无法按需读取，需要回退整包下载。"""


# ---------------------------------------------------------------- 小工具

def _supports_color() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    try:
        if not sys.stdout.isatty():
            return False
    except Exception:
        return False
    if os.name == "nt":
        # 传统 cmd 控制台默认不解析 ANSI，仅在 Windows Terminal 等启用
        return bool(os.environ.get("WT_SESSION") or os.environ.get("TERM_PROGRAM"))
    return True


def _color(text: str, code: str) -> str:
    if not _supports_color():
        return text
    return f"{code}{text}{C_RESET}"


def _ok(text: str) -> str:
    return _color("[OK] ", C_GREEN) + text


def _warn(text: str) -> str:
    return _color("[提示] ", C_YELLOW) + text


def _err(text: str) -> str:
    return _color("[错误] ", C_RED) + text


def _mb(n: int | float) -> str:
    return f"{n / 1024 / 1024:.1f} MB"


def _fmt_size(n: int | None) -> str:
    return _mb(n) if n else "未知大小"


# ---------------------------------------------------------------- HTTP 下载

def _make_session():
    import requests

    session = requests.Session()
    session.headers.update({"User-Agent": UA})
    return session


def _http_get(session, url: str, *, headers: dict | None = None,
              stream: bool = False, timeout: float = 30.0):
    import requests

    try:
        response = session.get(url, headers=headers, stream=stream, timeout=timeout)
    except requests.exceptions.Timeout as exc:
        raise DownloadError(
            "下载超时：连接 hyperos.mi.com 超时。请检查网络/代理后重试。"
        ) from exc
    except requests.exceptions.SSLError as exc:
        raise DownloadError("SSL 证书校验失败：请检查系统时间/网络代理设置。") from exc
    except requests.exceptions.ConnectionError as exc:
        raise DownloadError(
            "无法连接官方字体地址（hyperos.mi.com）。请检查网络后重试，"
            "或在浏览器手动下载 MiSans.zip 后用 --zip 参数安装。"
        ) from exc
    except requests.exceptions.RequestException as exc:
        raise DownloadError(f"网络请求失败：{exc}") from exc
    return response


def _remote_size(session, url: str) -> int | None:
    """获取远端文件大小；拿不到返回 None（调用方回退整包下载）。

    先用 Range 0-0 探测（官方 CDN 的 HEAD 可能返回误导性 Content-Length），
    再退回 HEAD。探测都只读响应头，不下载正文。
    """
    import requests

    try:
        response = session.get(url, headers={"Range": "bytes=0-0"},
                               stream=True, timeout=20)
        try:
            if response.status_code == 206:
                content_range = response.headers.get("Content-Range", "")
                if "/" in content_range:
                    total = content_range.rsplit("/", 1)[1].strip()
                    if total.isdigit() and int(total) > 0:
                        return int(total)
            elif response.status_code == 200:
                length = response.headers.get("Content-Length")
                if length and length.isdigit() and int(length) > 0:
                    return int(length)
        finally:
            response.close()
    except requests.exceptions.RequestException:
        pass
    try:
        response = session.head(url, timeout=20, allow_redirects=True)
    except Exception:
        return None
    length = response.headers.get("Content-Length")
    if length and length.isdigit() and int(length) > 1024 * 1024:
        return int(length)
    return None


def _fetch_range(session, url: str, start: int, end: int) -> bytes:
    """HTTP Range 读取 [start, end]（含端点）。服务器不支持时抛 RangeUnsupported。"""
    response = _http_get(session, url,
                         headers={"Range": f"bytes={start}-{end}"}, timeout=60)
    if response.status_code == 206:
        return response.content
    if response.status_code == 200:
        # 服务器忽略 Range 直接返回整包：只在请求从头开始且文件不大时才可用
        raise RangeUnsupported("服务器未启用 HTTP Range（返回 200 整包）")
    raise DownloadError(f"Range 请求失败：HTTP {response.status_code}")


# ---------------------------------------------------------------- zip 中央目录解析

@dataclass
class ZipEntry:
    name: str
    method: int
    csize: int
    usize: int
    local_offset: int


_EOCD_SIG = b"PK\x05\x06"
_CD_SIG = b"PK\x01\x02"


def _decode_zip_name(raw: bytes, flags: int) -> str:
    if flags & 0x800:  # UTF-8 文件名
        return raw.decode("utf-8", "replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp437", "replace")


def parse_central_directory(tail: bytes, tail_start: int, total: int) -> list[ZipEntry]:
    """从文件尾部数据中解析 zip 中央目录（不下载整包）。"""
    index = tail.rfind(_EOCD_SIG)
    if index < 0:
        raise RangeUnsupported("zip 中未找到 EOCD（可能是分卷/流式 zip）")
    if index + 22 > len(tail):
        raise RangeUnsupported("EOCD 数据不完整（尾部读取过短）")
    (_sig, _disk, _cd_disk, _n_disk, n_total,
     cd_size, cd_offset, _comment_len) = struct.unpack_from("<IHHHHIIH", tail, index)
    if n_total == 0xFFFF or cd_size == 0xFFFFFFFF or cd_offset == 0xFFFFFFFF:
        raise RangeUnsupported("zip64 格式，回退整包下载")
    if cd_offset < tail_start or cd_offset + cd_size > tail_start + len(tail):
        raise RangeUnsupported("中央目录不在尾部读取范围内")
    base = cd_offset - tail_start
    entries: list[ZipEntry] = []
    offset = base
    for _ in range(n_total):
        if offset + 46 > len(tail) or tail[offset:offset + 4] != _CD_SIG:
            raise RangeUnsupported("中央目录结构异常")
        (_sig, _vmade, _vneed, flags, method, _t, _d, _crc,
         csize, usize, fnlen, extralen, commentlen,
         _disk_start, _int_attr, _ext_attr, lho) = struct.unpack_from(
            "<IHHHHHHIIIHHHHHII", tail, offset)
        name_start = offset + 46
        raw_name = tail[name_start:name_start + fnlen]
        entries.append(ZipEntry(
            name=_decode_zip_name(raw_name, flags),
            method=int(method), csize=int(csize), usize=int(usize),
            local_offset=int(lho),
        ))
        offset = name_start + fnlen + extralen + commentlen
    return entries


def match_wanted_entries(entries: list[ZipEntry]) -> dict[str, ZipEntry]:
    """在 zip 条目中找到需要的 5 个中文 TTF：{本地文件名: ZipEntry}。"""
    exact: dict[str, ZipEntry] = {}
    by_base: dict[str, ZipEntry] = {}
    for entry in entries:
        name = entry.name
        if name.startswith("__MACOSX/"):
            continue
        normalized = name.replace("\\", "/").lower()
        if normalized in WANTED:
            exact[WANTED[normalized]] = entry
        base = Path(normalized).name
        if base in WANTED_BASENAMES and WANTED_BASENAMES[base] not in by_base:
            by_base[WANTED_BASENAMES[base]] = entry
    matched = dict(by_base)
    matched.update(exact)
    return matched


def _fetch_entry_data(session, url: str, entry: ZipEntry) -> bytes:
    """按 Range 精确读取一个 zip 条目的（解压后）内容。"""
    header = _fetch_range(session, url, entry.local_offset, entry.local_offset + 29)
    if len(header) < 30 or header[:4] != b"PK\x03\x04":
        raise RangeUnsupported("zip 本地文件头异常")
    fnlen = struct.unpack_from("<H", header, 26)[0]
    extralen = struct.unpack_from("<H", header, 28)[0]
    data_start = entry.local_offset + 30 + fnlen + extralen
    data_end = data_start + entry.csize - 1
    compressed = _fetch_range(session, url, data_start, data_end)
    if entry.method == 0:      # stored
        raw = compressed
    elif entry.method == 8:    # deflate
        try:
            raw = zlib.decompress(compressed, -15)
        except zlib.error as exc:
            raise RangeUnsupported(f"解压 {entry.name} 失败：{exc}") from exc
    else:
        raise RangeUnsupported(f"不支持的压缩方式 {entry.method}（{entry.name}）")
    if len(raw) != entry.usize:
        raise RangeUnsupported("解压后大小与中央目录不一致")
    return raw


def download_needed_via_ranges(session, url: str,
                               needed: list[str]) -> dict[str, bytes]:
    """只下载需要的 TTF（HTTP Range + zip 中央目录）。失败抛 DownloadError。"""
    total = _remote_size(session, url)
    if total is None:
        raise RangeUnsupported("无法获取远端文件大小")
    tail_len = 256 * 1024
    tail_start = max(0, total - tail_len)
    print(f"  远端文件 {_mb(total)}，读取 zip 目录…")
    tail = _fetch_range(session, url, tail_start, total - 1)
    entries = parse_central_directory(tail, tail_start, total)
    matched = match_wanted_entries(entries)
    missing = [name for name in needed if name not in matched]
    if missing:
        raise RangeUnsupported(f"zip 中找不到字体：{', '.join(missing)}")
    result: dict[str, bytes] = {}
    for name in needed:
        entry = matched[name]
        print(f"  下载 {name}（{_mb(entry.csize)}）…", end=" ", flush=True)
        data = _fetch_entry_data(session, url, entry)
        result[name] = data
        print("完成")
    return result


def download_full_zip(session, url: str, zip_path: Path,
                      total_hint: int | None = None) -> Path:
    """回退方案：整包下载（带百分比进度），保存到缓存目录。"""
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = zip_path.with_suffix(".part")
    print(f"  回退整包下载（约 {_fmt_size(total_hint)}）→ {zip_path}")
    response = _http_get(session, url, stream=True, timeout=60)
    total = total_hint
    if not total:
        length = response.headers.get("Content-Length")
        total = int(length) if length and length.isdigit() else None
    written = 0
    started = time.time()
    last_print = 0.0
    try:
        with open(tmp_path, "wb") as fp:
            for chunk in response.iter_content(chunk_size=1024 * 256):
                if not chunk:
                    continue
                fp.write(chunk)
                written += len(chunk)
                now = time.time()
                if now - last_print >= 0.2:
                    last_print = now
                    speed = written / max(0.001, now - started) / 1024 / 1024
                    if total:
                        pct = written * 100 / total
                        print(f"\r  下载中 {pct:5.1f}%  {_mb(written)} / {_mb(total)}"
                              f"  ({speed:.1f} MB/s)", end="", flush=True)
                    else:
                        print(f"\r  下载中 {_mb(written)}  ({speed:.1f} MB/s)",
                              end="", flush=True)
        print()
        if total:
            print(f"  下载完成 {_mb(written)} / {_mb(total)}" + " " * 8)
        else:
            print(f"  下载完成 {_mb(written)}" + " " * 8)
    except KeyboardInterrupt:
        tmp_path.unlink(missing_ok=True)
        raise DownloadError("已取消下载") from None
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        raise DownloadError(f"下载中断：{exc}") from exc
    finally:
        response.close()
    if total and written < total * 0.99:
        tmp_path.unlink(missing_ok=True)
        raise DownloadError(f"下载不完整（{_mb(written)} / {_mb(total)}），请重试。")
    if tmp_path.exists():
        tmp_path.replace(zip_path)
    return zip_path


def extract_needed_from_zip(zip_path: Path, needed: list[str]) -> dict[str, bytes]:
    """从本地 zip 中解出需要的 TTF（校验条数与大小）。"""
    try:
        with zipfile.ZipFile(zip_path) as zf:
            infos = zf.infolist()
            entries = [ZipEntry(name=i.filename, method=i.compress_type,
                                csize=i.compress_size, usize=i.file_size,
                                local_offset=i.header_offset) for i in infos]
            matched = match_wanted_entries(entries)
            missing = [name for name in needed if name not in matched]
            if missing:
                raise DownloadError(f"zip 中找不到字体：{', '.join(missing)}")
            result: dict[str, bytes] = {}
            for name in needed:
                data = zf.read(matched[name].name)
                if len(data) != matched[name].usize:
                    raise DownloadError(f"{name} 解压大小异常")
                result[name] = data
            return result
    except zipfile.BadZipFile as exc:
        raise DownloadError(
            "字体压缩包损坏（不是有效的 zip）。请删除缓存后重试，"
            f"或用 --zip 指定重新下载的官方 MiSans.zip。"
        ) from exc


# ---------------------------------------------------------------- 字体文件工具

def is_valid_ttf(data: bytes) -> bool:
    return len(data) >= MIN_TTF_SIZE and data[:4] in TTF_MAGIC


def ttf_full_name(data: bytes, fallback: str) -> str:
    """从 TTF 的 name 表读完整字体名（nameID=4，退而取 family nameID=1）。"""
    try:
        num_tables = struct.unpack_from(">H", data, 4)[0]
        name_offset = None
        for i in range(num_tables):
            base = 12 + 16 * i
            if data[base:base + 4] == b"name":
                name_offset, name_length = struct.unpack_from(">II", data, base + 8)
                break
        if name_offset is None:
            return fallback
        format_, count, string_offset = struct.unpack_from(">HHH", data, name_offset)
        wanted = {4: None, 1: None}
        for i in range(count):
            base = name_offset + 6 + 12 * i
            platform_id, encoding_id, _lang, name_id, length, offset = \
                struct.unpack_from(">HHHHHH", data, base)
            if name_id not in wanted or wanted[name_id] is not None:
                continue
            if platform_id != 3 or encoding_id != 1:   # 只取 Windows UTF-16BE
                continue
            raw = data[name_offset + string_offset + offset:
                       name_offset + string_offset + offset + length]
            try:
                wanted[name_id] = raw.decode("utf-16-be").strip("\x00").strip()
            except UnicodeDecodeError:
                continue
        return wanted[4] or wanted[1] or fallback
    except (struct.error, IndexError):
        return fallback


def _registry_value_name(full_name: str) -> str:
    name = (full_name or "").strip()
    if name.lower().endswith("(truetype)"):
        return name
    return f"{name} (TrueType)"


def _open_fonts_key(access):
    import winreg

    try:
        return winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY, 0, access)
    except FileNotFoundError:
        return winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, REG_KEY, 0, access)


def registry_entries() -> dict[str, str]:
    """读取当前用户字体注册表 {值名: 文件路径}。"""
    import winreg

    result: dict[str, str] = {}
    try:
        with _open_fonts_key(winreg.KEY_READ) as key:
            index = 0
            while True:
                try:
                    name, value, _kind = winreg.EnumValue(key, index)
                except OSError:
                    break
                if isinstance(value, str):
                    result[name] = value
                index += 1
    except OSError:
        pass
    return result


def _write_registry(full_name: str, target: Path) -> None:
    import winreg

    with _open_fonts_key(winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, _registry_value_name(full_name), 0,
                          winreg.REG_SZ, str(target))


def _delete_registry_by_paths(paths: set[str]) -> list[str]:
    """删除指向这些文件路径的 HKCU 字体注册表值，返回被删的值名。"""
    import winreg

    lowered = {p.lower() for p in paths}
    removed: list[str] = []
    try:
        with _open_fonts_key(winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
            values: list[tuple[str, str]] = []
            index = 0
            while True:
                try:
                    name, value, _kind = winreg.EnumValue(key, index)
                except OSError:
                    break
                if isinstance(value, str):
                    values.append((name, value))
                index += 1
            for name, value in values:
                if value.lower() in lowered:
                    try:
                        winreg.DeleteValue(key, name)
                        removed.append(name)
                    except OSError:
                        pass
    except OSError:
        pass
    return removed


def _add_font_resource(path: Path) -> bool:
    """把字体加载进当前会话（可选增强；失败不影响注册表安装）。"""
    try:
        gdi32 = __import__("ctypes").windll.gdi32
        return bool(gdi32.AddFontResourceW(str(path)))
    except Exception:
        return False


def _remove_font_resource(path: Path) -> None:
    try:
        gdi32 = __import__("ctypes").windll.gdi32
        gdi32.RemoveFontResourceW(str(path))
    except Exception:
        pass


def broadcast_font_change() -> bool:
    """广播 WM_FONTCHANGE，让已运行的程序重新枚举字体。"""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        HWND_BROADCAST = wintypes.HWND(0xFFFF)
        WM_FONTCHANGE = wintypes.UINT(0x001D)
        SMTO_ABORTIFHUNG = wintypes.UINT(0x0002)
        result = ctypes.c_ulong(0)
        ok = user32.SendMessageTimeoutW(
            HWND_BROADCAST, WM_FONTCHANGE,
            wintypes.WPARAM(0), wintypes.LPARAM(0),
            SMTO_ABORTIFHUNG, wintypes.UINT(1000),
            ctypes.byref(result))
        return bool(ok)
    except Exception:
        return False


# ---------------------------------------------------------------- 安装状态

def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _backup_target(target: Path) -> Path:
    return target.with_name(f"{target.stem}.bak-{int(time.time())}{target.suffix}")


def _write_font_file(target: Path, data: bytes) -> str:
    """写入字体文件，返回 'written' / 'unchanged'。

    已安装的字体文件会被 Windows 字体服务加载占用，无法直接覆盖：
    此时先把它重命名为 .bak-时间戳 备份（重命名不受占用影响），再写新文件；
    备份文件不会被注册表引用，下次清理时删除。
    """
    if target.is_file():
        try:
            if target.stat().st_size == len(data) and \
                    _sha256_file(target) == hashlib.sha256(data).hexdigest():
                return "unchanged"
        except OSError:
            pass
    try:
        target.write_bytes(data)
        return "written"
    except PermissionError:
        pass
    backup = _backup_target(target)
    try:
        target.rename(backup)
    except OSError as exc:
        raise OSError(f"字体文件被占用且无法重命名（{target}）：{exc}") from exc
    try:
        target.write_bytes(data)
    except OSError:
        try:
            backup.rename(target)
        except OSError:
            pass
        raise
    print(_warn(f"旧字体文件正被系统使用，已备份为 {backup.name}（重启后可删除）。"))
    return "written"


def _remove_font_file(target: Path) -> bool:
    """删除字体文件；被系统占用时退化为重命名备份，避免卸载失败。"""
    if not target.is_file():
        return False
    _remove_font_resource(target)
    try:
        target.unlink()
        return True
    except PermissionError:
        pass
    except OSError as exc:
        raise OSError(f"删除字体文件失败（{target}）：{exc}") from exc
    backup = _backup_target(target)
    try:
        target.rename(backup)
    except OSError as exc:
        raise OSError(f"字体文件被占用且无法重命名（{target}）：{exc}") from exc
    print(_warn(f"字体文件正被系统使用，已改名为 {backup.name}（重启后可删除）。"))
    return True


def _cleanup_backups() -> int:
    """清理历史遗留的 .bak-* 字体备份（被占用的跳过，下次再清）。"""
    removed = 0
    if not FONT_DIR.is_dir():
        return 0
    for path in FONT_DIR.glob("MiSans-*.bak-*"):
        try:
            path.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def install_target(weight: str) -> Path:
    return FONT_DIR / f"MiSans-{weight}.ttf"


def check_one(weight: str, entries: dict[str, str] | None = None) -> dict:
    """检查一个字重的安装状态。"""
    target = install_target(weight)
    entries = registry_entries() if entries is None else entries
    file_ok = target.is_file() and target.stat().st_size >= MIN_TTF_SIZE
    reg_names = [name for name, path in entries.items()
                 if path.lower() == str(target).lower()]
    return {
        "weight": weight,
        "file": target,
        "file_ok": file_ok,
        "registered": bool(reg_names),
        "reg_names": reg_names,
        "ok": file_ok and bool(reg_names),
    }


def collect_status() -> list[dict]:
    entries = registry_entries()
    return [check_one(weight, entries) for weight in WEIGHTS]


def do_check() -> int:
    print("MiSans 字体安装状态（当前用户）：")
    print(f"  字体目录：{FONT_DIR}")
    print(f"  注册表  ：HKCU\\{REG_KEY}")
    print()
    status = collect_status()
    for item in status:
        mark = _color("已安装", C_GREEN) if item["ok"] else _color("未安装", C_RED)
        detail = []
        detail.append("文件存在" if item["file_ok"] else "文件缺失")
        detail.append("已注册" if item["registered"] else "未注册")
        print(f"  MiSans-{item['weight']:<8} {mark}  （{'、'.join(detail)}）")
    ok_count = sum(1 for item in status if item["ok"])
    print()
    if ok_count == len(WEIGHTS):
        print(_ok(f"全部 {len(WEIGHTS)} 个字重已安装，应用会自动使用 MiSans。"))
        return 0
    print(_warn(f"{ok_count}/{len(WEIGHTS)} 个字重已安装；"
                "运行 python scripts\\install_misans.py 安装。"))
    return 1


# ---------------------------------------------------------------- 安装 / 卸载

def _load_cached(weight: str) -> bytes | None:
    path = CACHE_DIR / f"MiSans-{weight}.ttf"
    try:
        if path.is_file():
            data = path.read_bytes()
            if is_valid_ttf(data):
                return data
    except OSError:
        pass
    return None


def _save_cache(weight: str, data: bytes) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        (CACHE_DIR / f"MiSans-{weight}.ttf").write_bytes(data)
    except OSError:
        pass


def _local_name(weight: str) -> str:
    """字重 → 本地/zip 内文件名（接受 'Regular' 或 'MiSans-Regular.ttf'）。"""
    if weight.lower().endswith(".ttf"):
        return f"MiSans-{_weight_from_local(weight)}.ttf"
    return f"MiSans-{weight}.ttf"


def _weight_from_local(local_name: str) -> str:
    """本地文件名 'MiSans-Regular.ttf' → 字重 'Regular'。"""
    stem = Path(str(local_name)).stem
    if stem.lower().startswith("misans-"):
        stem = stem.split("-", 1)[1]
    return stem


def _local_map_to_weights(fetched: dict[str, bytes]) -> dict[str, bytes]:
    """{MiSans-Regular.ttf: bytes} → {Regular: bytes}。"""
    converted: dict[str, bytes] = {}
    for local_name, data in fetched.items():
        weight = _weight_from_local(local_name)
        for known in WEIGHTS:
            if weight.lower() == known.lower():
                converted[known] = data
                break
    return converted


def acquire_fonts(needed: list[str], force: bool, local_zip: Path | None) -> dict[str, bytes]:
    """按需获取字体字节（键为字重）：缓存 → 本地 zip → Range 按需下载 → 整包下载回退。"""
    result: dict[str, bytes] = {}
    pending: list[str] = []
    for weight in needed:
        cached = None if force else _load_cached(weight)
        if cached:
            print(f"  使用缓存：MiSans-{weight}.ttf（{_mb(len(cached))}）")
            result[weight] = cached
        else:
            pending.append(weight)
    if not pending:
        return result
    pending_local = [_local_name(weight) for weight in pending]

    if local_zip is not None:
        print(f"使用本地字体包：{local_zip}")
        fetched = extract_needed_from_zip(local_zip, pending_local)
        result.update(_local_map_to_weights(fetched))
        for weight, data in result.items():
            _save_cache(weight, data)
        return result

    session = _make_session()
    try:
        try:
            fetched = download_needed_via_ranges(session, URL, pending_local)
        except RangeUnsupported as exc:
            print(_warn(f"按需下载不可用（{exc}），改用整包下载。"))
            zip_path = CACHE_DIR / "MiSans.zip"
            if zip_path.is_file() and not force:
                print(f"  使用缓存的字体包：{zip_path}")
                fetched = extract_needed_from_zip(zip_path, pending_local)
            else:
                size = _remote_size(session, URL)
                downloaded = download_full_zip(session, URL, zip_path, size)
                fetched = extract_needed_from_zip(downloaded, pending_local)
        result.update(_local_map_to_weights(fetched))
        for weight, data in result.items():
            _save_cache(weight, data)
        return result
    finally:
        session.close()


def install_fonts(images: dict[str, bytes], *, repaired_only: set[str] | None = None) -> int:
    """安装字体文件并写注册表，返回失败数量。"""
    FONT_DIR.mkdir(parents=True, exist_ok=True)
    failed = 0
    added = 0
    for weight in WEIGHTS:
        if weight not in images:
            continue
        data = images[weight]
        target = install_target(weight)
        full_name = ttf_full_name(data, f"MiSans {weight}")
        try:
            write_state = _write_font_file(target, data)
        except OSError as exc:
            print(_err(f"MiSans-{weight}.ttf 写入失败（{target}）：{exc}"))
            failed += 1
            continue
        try:
            # 先清掉指向同一文件路径的旧注册表值（避免重复项/旧命名残留）
            _delete_registry_by_paths({str(target)})
            _write_registry(full_name, target)
        except OSError as exc:
            print(_err(f"MiSans-{weight}.ttf 注册表写入失败：{exc}"))
            failed += 1
            continue
        loaded = _add_font_resource(target)
        added += 1
        flag = "（仅补注册表）" if repaired_only and weight in repaired_only else ""
        if write_state == "unchanged":
            flag += "（文件内容一致，未重写）"
        extra = "，当前会话已加载" if loaded else "，重启应用后生效"
        print(_ok(f"已安装 MiSans-{weight}.ttf → {target}{flag}{extra}"))
    if added:
        cleaned = _cleanup_backups()
        if cleaned:
            print(f"  已清理 {cleaned} 个旧字体备份文件")
        broadcast = broadcast_font_change()
        print(f"  WM_FONTCHANGE 广播：{'成功' if broadcast else '失败（不影响已写入的注册表）'}")
        print(_warn("如果应用仍显示旧字体，重启「作业倒计时」即可；"
                    "系统全局生效可能需要注销或重启。"))
    return failed


def do_install(force: bool, local_zip: Path | None) -> int:
    if sys.platform != "win32":
        print(_err("本脚本仅支持 Windows。"))
        return 1
    print("MiSans 安装程序（当前用户安装，无需管理员）")
    print(f"  官方地址：{URL}")
    print(f"  字体目录：{FONT_DIR}")
    print()

    status = collect_status()
    if all(item["ok"] for item in status) and not force:
        print(_ok("MiSans 5 个字重均已安装，无需操作（--force 可强制重装）。"))
        _print_hint()
        return 0

    # 已安装的跳过；文件在但没注册的只需补注册表
    need_download: list[str] = []
    repair: dict[str, bytes] = {}
    for item in status:
        weight = item["weight"]
        if item["ok"] and not force:
            print(f"  [跳过] MiSans-{weight}.ttf 已安装")
            continue
        target = item["file"]
        if not force and item["file_ok"] and target.is_file():
            try:
                repair[weight] = target.read_bytes()
            except OSError:
                need_download.append(weight)
            continue
        need_download.append(weight)

    try:
        downloaded = acquire_fonts(need_download, force, local_zip) if need_download else {}
    except DownloadError as exc:
        print(_err(str(exc)))
        print(_warn("可尝试：1) 检查网络/代理；2) 用浏览器访问官方页面手动下载 "
                    "MiSans.zip，再运行：python scripts\\install_misans.py --zip <路径>"))
        return 1
    except KeyboardInterrupt:
        print("\n" + _warn("已取消安装。"))
        return 130

    images = dict(repair)
    images.update(downloaded)
    repaired = {weight for weight in images if weight not in downloaded}
    failed = install_fonts(images, repaired_only=repaired or None)
    if failed:
        print(_err(f"安装完成但有 {failed} 个字重失败，请查看上面的错误信息。"))
        return 1
    _print_hint()
    return 0


def _print_hint() -> None:
    print()
    print("提示：")
    print("  * 应用会自动检测 MiSans；未安装时回退微软雅黑，不影响使用。")
    print("  * MiSans 版权归小米所有，本仓库不包含字体文件，安装即同意官方许可协议。")


def do_uninstall() -> int:
    if sys.platform != "win32":
        print(_err("本脚本仅支持 Windows。"))
        return 1
    print("卸载本脚本安装的 MiSans 字体（当前用户）")
    targets = [install_target(weight) for weight in WEIGHTS]
    target_paths = {str(path) for path in targets}
    removed_reg = _delete_registry_by_paths(target_paths)
    if removed_reg:
        for name in removed_reg:
            print(f"  已删除注册表值：{name}")
    else:
        print("  注册表中没有本脚本安装的字体项")
    removed_files = 0
    for path in targets:
        try:
            if _remove_font_file(path):
                removed_files += 1
                print(f"  已移除字体文件：{path}")
        except OSError as exc:
            print(_err(f"删除失败 {path}：{exc}"))
    cleaned = _cleanup_backups()
    if cleaned:
        print(f"  已清理 {cleaned} 个旧字体备份文件")
    if not removed_files and not removed_reg:
        print(_warn("没有找到本脚本安装的 MiSans 字体（可能已卸载）。"))
        return 0
    broadcast = broadcast_font_change()
    print(f"  WM_FONTCHANGE 广播：{'成功' if broadcast else '失败'}")
    print(_ok(f"卸载完成：移除 {removed_files} 个字体文件、{len(removed_reg)} 个注册表值。"))
    print("  提示：字体文件被系统占用时会改名为 .bak-*（重启后自动不再加载）；"
          "已打开的应用重启后恢复回退字体。")
    print(f"  缓存目录可手动删除：{CACHE_DIR}")
    return 0


# ---------------------------------------------------------------- 入口

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="从官方渠道下载并安装 MiSans 中文字体到当前用户（无需管理员）。",
        epilog="说明：MiSans 版权归小米所有，许可协议禁止再分发字体文件；"
               "本脚本只从官方地址下载安装，本仓库不包含任何字体文件。",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true",
                       help="只检查是否已安装（不联网、不修改）")
    group.add_argument("--uninstall", action="store_true",
                       help="卸载本脚本安装的字体文件与注册表项")
    parser.add_argument("--force", action="store_true",
                        help="强制重新下载并安装（忽略已安装状态与缓存）")
    parser.add_argument("--zip", metavar="PATH", type=Path, default=None,
                        help="使用本地已下载的官方 MiSans.zip 安装（离线/网络受限时）")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    args = build_parser().parse_args(argv)
    if args.check:
        return do_check()
    if args.uninstall:
        return do_uninstall()
    if args.zip is not None:
        local_zip = Path(args.zip).expanduser()
        if not local_zip.is_file():
            print(_err(f"本地字体包不存在：{local_zip}"))
            return 1
        return do_install(args.force, local_zip)
    return do_install(args.force, None)


if __name__ == "__main__":
    sys.exit(main())
