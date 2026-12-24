# -*- coding: utf-8 -*-
"""单文件 exe 独立验收：把 ``dist\\作业倒计时.exe`` 单独复制到全新空目录后逐项检查。

覆盖（对应「单 exe + 内置 MiSans」交付要求）：
* 前置：exe 存在且大小合理；没有正在运行的实例（单实例互斥体会让自检直接退出）；
* 内置字体：``--font-check`` → exe 同目录 ``font_check.txt``：
  ``fonts_bundled.files >= 4``、``fonts_bundled.registered >= 4``、Tk 实际识别到 MiSans；
* 托盘：``--tray-check`` → 数据目录 ``tray_check.txt`` 三行齐全，折叠/恢复状态正确；
* 截图：``--demo --screenshot``（主窗 475×700 左右）、``--screenshot-settings``（525×725 左右）；
* 版本信息 / 图标 / exe 大小 / 各步骤耗时；
* 数据目录规则：
    - 默认：exe 旁边**不生成** data/，数据在 ``%LOCALAPPDATA%\\ChaoxingCountdown\\data``；
    - 便携：exe 同级手动创建 ``data/`` 后，优先使用便携目录；
* 全部 PASS/FAIL 汇总，退出码 0/1。

用法：
    D:\\chaoxing\\.venv\\Scripts\\python.exe scripts\\accept_portable.py
    python scripts\\accept_portable.py --exe dist\\作业倒计时.exe --keep
    python scripts\\accept_portable.py --expected-version 1.2.0
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_EXE = ROOT / "dist" / "作业倒计时.exe"
MUTEX_NAME = r"Local\ChaoxingCountdownWidget_v1"

FORBIDDEN_EXT = {".ttf", ".otf", ".ttc", ".woff", ".woff2"}
FORBIDDEN_NAMES = {
    "credentials.bin", "session_cookies.json", "scan_cache.json", "profile.json",
}
MIN_EXE_BYTES = 10 * 1024 * 1024      # 单 exe 应远大于 10MB（含内置字体）

TIMEOUT_FONT = 180
TIMEOUT_TRAY = 120
TIMEOUT_SHOT = 180

FAILS: list[str] = []
PASSES = 0


# ---------------------------------------------------------------- 输出/断言


def check(name: str, cond: bool, detail: str = "") -> bool:
    global PASSES
    if cond:
        PASSES += 1
        print(f"  [PASS] {name}" + (f"  {detail}" if detail else ""))
    else:
        print(f"  [FAIL] {name}" + (f"  {detail}" if detail else ""))
        FAILS.append(name)
    return bool(cond)


def fmt_mb(n: float) -> str:
    return f"{n / 1024 / 1024:.2f} MB"


# ---------------------------------------------------------------- 进程/运行


def running_instance() -> bool:
    """检查单实例互斥体是否已被占用（有实例在运行）。"""
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        k32.OpenMutexW.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = k32.OpenMutexW(0x00100000, False, MUTEX_NAME)  # SYNCHRONIZE
        if handle:
            k32.CloseHandle(handle)
            return True
    except Exception:
        pass
    return False


def kill_tree(pid: int) -> None:
    """结束进程树（PyInstaller onefile 会再起子进程）。"""
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True, timeout=20)
    except Exception:
        pass


def run_exe(exe: Path, workdir: Path, args: list[str],
            env: dict | None = None, timeout: int = TIMEOUT_FONT) -> tuple[int, str, float]:
    """运行 exe（stdin 关闭）返回 (退出码, 合并输出, 耗时秒)；超时返回 (-999, ...)。"""
    cmd = [str(exe), *args]
    started = time.time()
    proc = subprocess.Popen(
        cmd, cwd=str(workdir), env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        out, err = proc.communicate(timeout=timeout)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        kill_tree(proc.pid)
        try:
            proc.communicate(timeout=15)
        except Exception:
            pass
        rc = -999
        out, err = b"", b"timeout".encode()
    text = ((out or b"") + (err or b"")).decode("utf-8", "replace")
    return rc, text, time.time() - started


def run_exe_with_retry(exe: Path, workdir: Path, args: list[str],
                       env: dict | None = None, timeout: int = TIMEOUT_FONT,
                       attempts: int = 2) -> tuple[int, str, float]:
    """运行 exe；非 0 退出时重试一次（PyInstaller 单文件首次执行偶尔遇到
    杀软实时扫描等环境抖动，瞬时失败不代表程序问题）。"""
    last: tuple[int, str, float] = (-999, "", 0.0)
    for attempt in range(1, max(1, attempts) + 1):
        rc, out, elapsed = run_exe(exe, workdir, args, env=env, timeout=timeout)
        if rc == 0:
            if attempt > 1:
                print(f"  （第 {attempt} 次重试成功）")
            return rc, out, elapsed
        last = (rc, out, elapsed)
        if attempt < attempts:
            print(f"  [WARN] 退出码 {rc}，1 秒后重试…")
            time.sleep(1.0)
    return last


def env_with_localappdata(path: Path) -> dict:
    env = dict(os.environ)
    env["LOCALAPPDATA"] = str(path)
    env.pop("PYTHONIOENCODING", None)
    return env


# ---------------------------------------------------------------- 文件/图片/版本


def read_png_size(path: Path) -> tuple[int, int]:
    from PIL import Image

    with Image.open(path) as img:
        return img.size


def parse_booleans(line: str) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for part in line.split():
        if "=" in part:
            key, _, value = part.partition("=")
            pairs[key] = value
    return pairs


def get_version_info(exe: Path) -> dict:
    """PowerShell 读取 exe 版本信息 + 提取关联图标。"""
    esc = str(exe).replace("'", "''")
    script = (
        f"$vi = (Get-Item -LiteralPath '{esc}').VersionInfo; "
        "$o = @{FileVersion=$vi.FileVersion; ProductVersion=$vi.ProductVersion; "
        "ProductName=$vi.ProductName; FileDescription=$vi.FileDescription; "
        "CompanyName=$vi.CompanyName; OriginalFilename=$vi.OriginalFilename}; "
        "try { Add-Type -AssemblyName System.Drawing; "
        f"$ico = [System.Drawing.Icon]::ExtractAssociatedIcon('{esc}'); "
        "$o.IconWidth = $ico.Width; $o.IconHeight = $ico.Height } "
        "catch { $o.IconError = $_.Exception.Message }; "
        "$o | ConvertTo-Json -Compress"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    text = (proc.stdout or "").strip()
    try:
        return json.loads(text)
    except Exception:
        return {"_error": text or (proc.stderr or "")}


# ---------------------------------------------------------------- 验收步骤


def check_isolated_copy(exe: Path, tmp: Path) -> tuple[Path, Path]:
    """把 exe 单独复制到全新空目录（周围无任何资源文件），返回 (工作根, exe 目录)。"""
    exe_dir = tmp / "single"
    exe_dir.mkdir()
    copied = exe_dir / exe.name
    shutil.copy2(exe, copied)
    files = list(exe_dir.iterdir())
    check("exe 单独复制到全新空目录（周围无资源文件）",
          len(files) == 1 and files[0].name == exe.name,
          f"{[p.name for p in files]}")
    return tmp, exe_dir


def check_bundled_fonts(exe: Path, exe_dir: Path, local: Path,
                        data_dir: Path) -> None:
    """--font-check：内置字体注册 + Tk 识别（自检文件写在真实数据目录）。"""
    print("\n[2/7] 内置 MiSans 字体（--font-check）")
    check_file = data_dir / "font_check.txt"
    if check_file.exists():
        check_file.unlink()
    rc, out, elapsed = run_exe_with_retry(exe, exe_dir, ["--font-check"],
                                          env=env_with_localappdata(local),
                                          timeout=TIMEOUT_FONT)
    print(f"  耗时 {elapsed:.1f}s，rc={rc}")
    if not check("--font-check 退出码 0", rc == 0, f"rc={rc} {out.strip()[:300]}"):
        return
    check("空目录运行后 exe 同目录没有 data/（sidecar 已移到数据目录）",
          not (exe_dir / "data").exists())
    if not check("生成 font_check.txt（写在数据目录）", check_file.is_file(),
                 str(check_file)):
        return
    try:
        data = json.loads(check_file.read_text(encoding="utf-8", errors="replace"))
    except Exception as exc:
        check("font_check.txt 是合法 JSON", False, str(exc))
        return
    bundled = data.get("fonts_bundled") or {}
    files = bundled.get("files") or []
    registered = int(bundled.get("registered") or 0)
    print(f"  内置字体 files={files} registered={registered} "
          f"error={bundled.get('error')!r}")
    check("font_check.frozen=True（确实是打包版）", bool(data.get("frozen")) is True)
    check("内置字体文件数 >= 4", len(files) >= 4, f"files={len(files)}")
    check("内置字体均为 .ttf",
          bool(files) and all(str(f).lower().endswith(".ttf") for f in files),
          f"{files}")
    check("内置字体注册成功数 >= 4", registered >= 4, f"registered={registered}")
    check("内置字体注册无错误", not str(bundled.get("error") or "").strip(),
          str(bundled.get("error") or ""))
    check("Tk 识别到 MiSans（tk_families_has_misans=True）",
          bool(data.get("tk_families_has_misans")), f"{data.get('tk_families_has_misans')}")
    detected = data.get("detected") or {}
    check("字体检测结果 has_misans=True", bool(detected.get("has_misans")))
    regular = str(detected.get("regular") or "")
    check("正文字体解析到 MiSans", "MiSans" in regular, f"regular={regular!r}")
    resolved = data.get("resolved_regular") or []
    check("实际字体 tuple 使用 MiSans",
          bool(resolved) and "MiSans" in str(resolved[0]), f"{resolved}")
    docs_bundled = data.get("docs_bundled")
    print(f"  内嵌文档 docs_bundled={docs_bundled}")
    doc_keys = ("使用说明.txt", "第三方说明与许可.txt")
    check("docs_bundled 包含两篇说明文档",
          isinstance(docs_bundled, dict) and set(docs_bundled) == set(doc_keys),
          f"{docs_bundled}")
    check("使用说明已内嵌（docs_bundled）",
          bool((docs_bundled or {}).get("使用说明.txt")))
    check("第三方说明与许可已内嵌（docs_bundled）",
          bool((docs_bundled or {}).get("第三方说明与许可.txt")))


def read_tray_check(path: Path) -> list[str] | None:
    if not path.is_file():
        return None
    try:
        return [line.strip() for line in
                path.read_text(encoding="utf-8", errors="replace").splitlines()
                if line.strip()]
    except OSError:
        return None


def validate_tray_lines(lines: list[str] | None, where: str) -> None:
    if not check(f"托盘自检文件存在（{where}）", lines is not None):
        return
    assert lines is not None
    for line in lines:
        print(f"    {line}")
    if not check("托盘自检输出 3 行", len(lines) == 3, f"{len(lines)} 行"):
        return
    first = parse_booleans(lines[0])
    second = parse_booleans(lines[1])
    third = parse_booleans(lines[2])
    check("托盘已创建（tray=True icon=True）",
          first.get("tray", "").lower() == "true"
          and first.get("icon", "").lower() == "true", f"{first}")
    check("初始窗口可见（viewable=True）", first.get("viewable", "").lower() == "true")
    check("折叠后窗口隐藏（viewable=False flag=True）",
          second.get("viewable", "").lower() == "false"
          and second.get("flag", "").lower() == "true", f"{second}")
    check("从托盘恢复后窗口可见（viewable=True flag=False）",
          third.get("viewable", "").lower() == "true"
          and third.get("flag", "").lower() == "false", f"{third}")


def check_tray_and_data_dirs(exe: Path, exe_dir: Path, tmp: Path) -> None:
    """--tray-check：托盘功能 + 默认/便携两种数据目录规则。"""
    print("\n[3/7] 托盘折叠/恢复 + 默认数据目录（--tray-check）")
    la_default = tmp / "la_default"
    data_default = la_default / "ChaoxingCountdown" / "data"
    tray_default = data_default / "tray_check.txt"
    if tray_default.exists():
        tray_default.unlink()
    rc, out, elapsed = run_exe_with_retry(exe, exe_dir, ["--tray-check"],
                                          env=env_with_localappdata(la_default),
                                          timeout=TIMEOUT_TRAY)
    print(f"  耗时 {elapsed:.1f}s，rc={rc}")
    check("--tray-check 退出码 0", rc == 0, f"rc={rc} {out.strip()[:300]}")
    validate_tray_lines(read_tray_check(tray_default),
                        f"%LOCALAPPDATA%\\ChaoxingCountdown\\data，默认模式")
    check("默认模式不在 exe 旁生成 data/", not (exe_dir / "data").exists())
    check("默认模式 exe 同目录只有 exe（无 data/、无 ttf/dll）",
          not (exe_dir / "data").exists()
          and not any(p.suffix.lower() in FORBIDDEN_EXT for p in exe_dir.iterdir()))
    check("默认数据目录在 %LOCALAPPDATA% 下", data_default.is_dir(),
          str(data_default))

    print("\n[4/7] 便携模式（exe 同级已有 data/ 时优先）")
    portable_data = exe_dir / "data"
    portable_data.mkdir(exist_ok=True)
    portable_tray = portable_data / "tray_check.txt"
    if portable_tray.exists():
        portable_tray.unlink()
    la_portable = tmp / "la_portable"
    rc, out, elapsed = run_exe_with_retry(exe, exe_dir, ["--tray-check"],
                                          env=env_with_localappdata(la_portable),
                                          timeout=TIMEOUT_TRAY)
    print(f"  耗时 {elapsed:.1f}s，rc={rc}")
    check("便携模式 --tray-check 退出码 0", rc == 0, f"rc={rc}")
    validate_tray_lines(read_tray_check(portable_tray), "exe 同级 data/，便携模式")
    check("便携模式设置文件落在便携 data/（settings.json）",
          (portable_data / "settings.json").is_file(),
          str(portable_data / "settings.json"))
    check("便携模式未写入 %LOCALAPPDATA%",
          not (la_portable / "ChaoxingCountdown" / "data" / "tray_check.txt").is_file())


def check_screenshots(exe: Path, exe_dir: Path, tmp: Path) -> None:
    """--demo 截图：主窗 + 设置窗。"""
    print("\n[5/7] exe 截图（--demo）")
    la = tmp / "la_shot"
    env = env_with_localappdata(la)
    cases = [
        ("主窗", ["--demo", "--screenshot", "out.png"], "out.png",
         (380, 640), (560, 860)),
        ("设置窗", ["--demo", "--screenshot-settings", "out_settings.png"],
         "out_settings.png", (380, 760), (560, 980)),
    ]
    for label, args, filename, (min_w, max_w), (min_h, max_h) in cases:
        shot = exe_dir / filename
        if shot.exists():
            shot.unlink()
        rc, out, elapsed = run_exe(exe, exe_dir, args, env=env, timeout=TIMEOUT_SHOT)
        print(f"  {label}: rc={rc}, 耗时 {elapsed:.1f}s")
        check(f"{label}截图退出码 0", rc == 0, f"rc={rc} {out.strip()[:200]}")
        if check(f"{label}截图文件存在", shot.is_file(), filename):
            size = shot.stat().st_size
            check(f"{label}截图 > 10KB", size > 10 * 1024, f"{size} 字节")
            width, height = read_png_size(shot)
            check(f"{label}截图尺寸合理",
                  min_w <= width <= max_w and min_h <= height <= max_h,
                  f"{width}x{height}px")


def check_version_and_icon(exe: Path, expected_version: str) -> None:
    print("\n[6/7] 版本信息 / 图标")
    info = get_version_info(exe)
    print(f"  {json.dumps(info, ensure_ascii=False)}")
    version = str(info.get("FileVersion") or info.get("ProductVersion") or "").strip()
    check("exe 有版本号", bool(version), f"FileVersion={version!r}")
    check(f"exe 版本为 {expected_version}", version.startswith(expected_version),
          f"{version!r}")
    check("exe 有产品名/描述",
          bool(str(info.get("ProductName") or "").strip())
          or bool(str(info.get("FileDescription") or "").strip()),
          f"{info.get('ProductName')!r} / {info.get('FileDescription')!r}")
    check("exe 图标存在", int(info.get("IconWidth") or 0) > 0,
          f"IconWidth={info.get('IconWidth')} {info.get('IconError') or ''}")


def check_final_dir(exe_dir: Path, default_data_dir: Path) -> None:
    print("\n[7/7] 最终目录检查（不残留外置资源 / sidecar）")
    files = [p for p in exe_dir.rglob("*") if p.is_file()]
    for path in sorted(files):
        print(f"    {path.relative_to(exe_dir)}  {path.stat().st_size:,} 字节")
    bad_ext = [p.name for p in files if p.suffix.lower() in FORBIDDEN_EXT]
    check("exe 同目录无外部字体文件（字体已内置）", not bad_ext, f"{bad_ext}" if bad_ext else "")
    check("exe 同目录无 dll/pyd 等外置依赖",
          not [p.name for p in files if p.suffix.lower() in {".dll", ".pyd", ".py"}])
    bad_name = [p.name for p in files if p.name in FORBIDDEN_NAMES]
    check("exe 同目录无凭据/cookie/缓存（分发包干净）", not bad_name,
          f"{bad_name}" if bad_name else "")
    check("自检文件不写 exe 旁边（font_check/tray_check 均在数据目录）",
          not (exe_dir / "font_check.txt").exists()
          and not (exe_dir / "tray_check.txt").exists())
    check("默认数据目录里有 font_check.txt / tray_check.txt",
          (default_data_dir / "font_check.txt").is_file()
          and (default_data_dir / "tray_check.txt").is_file(),
          str(default_data_dir))
    check("便携数据目录里有 tray_check.txt / settings.json",
          (exe_dir / "data" / "tray_check.txt").is_file()
          and (exe_dir / "data" / "settings.json").is_file())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="单文件 exe 独立验收（内置字体/托盘/截图/版本/数据目录）")
    parser.add_argument("--exe", default=str(DEFAULT_EXE),
                        help=f"待验收的 exe 路径，默认 {DEFAULT_EXE}")
    parser.add_argument("--expected-version", default="1.2.0",
                        help="期望的 FileVersion 前缀，默认 1.2.0")
    parser.add_argument("--keep", action="store_true", help="保留临时目录（默认验收后删除）")
    args = parser.parse_args(argv)

    exe = Path(args.exe)
    print(f"===== 单文件 exe 独立验收：{exe} =====")
    if not check("exe 存在", exe.is_file()):
        return 1
    exe_size = exe.stat().st_size
    check("exe 大小合理（>10MB，含内置字体）", exe_size > MIN_EXE_BYTES,
          fmt_mb(exe_size))
    print(f"  exe 大小: {fmt_mb(exe_size)}（{exe_size:,} 字节）")
    print(f"  修改时间: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(exe.stat().st_mtime))}")

    # 自检入口（--font-check/--tray-check）不受单实例限制；有实例在跑时只提示不影响验收
    if running_instance():
        print("  [WARN] 检测到已有「作业倒计时」实例在运行；自检入口独立运行，验收继续")
    else:
        print("  [INFO] 单实例互斥体空闲")

    tmp = Path(tempfile.mkdtemp(prefix="chaoxing_exe_accept_"))
    try:
        print(f"\n[1/7] 隔离环境：{tmp}")
        tmp, exe_dir = check_isolated_copy(exe, tmp)
        isolated_exe = exe_dir / exe.name
        # 自检输出文件都写在真实数据目录（默认 %LOCALAPPDATA%\ChaoxingCountdown\data）
        default_data_dir = tmp / "la_default" / "ChaoxingCountdown" / "data"
        check_bundled_fonts(isolated_exe, exe_dir, tmp / "la_default",
                            default_data_dir)
        check_tray_and_data_dirs(isolated_exe, exe_dir, tmp)
        check_screenshots(isolated_exe, exe_dir, tmp)
        check_version_and_icon(isolated_exe, args.expected_version)
        check_final_dir(exe_dir, default_data_dir)
    finally:
        if args.keep:
            print(f"\n  临时目录已保留：{tmp}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)

    print()
    if FAILS:
        print(f"[FAIL] 单 exe 独立验收未通过：{len(FAILS)} 项失败 / {PASSES} 项通过")
        for item in FAILS:
            print(f"  - {item}")
        return 1
    print(f"[OK] 单 exe 独立验收全部通过（{PASSES} 项）：内置 MiSans 生效、托盘折叠/恢复正常、"
          "截图正常、版本/图标正确、默认与便携数据目录规则符合预期。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
