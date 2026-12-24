# -*- coding: utf-8 -*-
"""组装 EdgeOne Makers CLI 直传目录：static(site/) + functions/ + package.json。

用法：python scripts/build_deploy_bundle.py
输出：deploy/（可直接用 `edgeone makers deploy deploy -n <项目名> -t <API Token> -a chinese-mainland` 上传）
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
FUNCTIONS = ROOT / "functions"
OUT = ROOT / "deploy"


def _force_rmtree(path: Path) -> None:
    """Windows 上旧目录里的文件可能只读/被杀软占用：去掉只读位再删，仍失败则逐个忽略。"""
    import os
    import stat

    def onerror(func, p, exc_info):  # noqa: ANN001
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except Exception:
            pass

    if path.exists():
        shutil.rmtree(path, onerror=onerror)


def main() -> int:
    _force_rmtree(OUT)
    shutil.copytree(SITE, OUT)
    # EdgeOne Makers 免费版单文件上限 25MB：Windows exe 42.7MB（内嵌 MiSans）不能直传，
    # 改放腾讯云 COS，由 /api/dl 302 跳转；APK 8MB 继续随站点部署。
    win_exe = OUT / "downloads" / "chaoxing-countdown-win64.exe"
    if win_exe.exists():
        win_exe.unlink()
        print("  [skip] downloads/chaoxing-countdown-win64.exe（>25MB，需放 COS 并用 WIN_DOWNLOAD_URL 指向）")
    (OUT / "downloads" / "README.txt").write_text(
        "Windows 安装包由腾讯云 COS 提供，点击官网下载按钮会自动 302 跳转到 COS。\n"
        "Android APK 直接在 /downloads/chaoxing-countdown-android.apk。\n",
        encoding="utf-8",
    )
    shutil.copytree(FUNCTIONS, OUT / "functions")
    # 直传模式：把静态产物放根目录；edgeone.json 不再指定 outputDirectory
    (OUT / "edgeone.json").write_text(
        json.dumps({"nodeVersion": "20.18.0"}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (OUT / "package.json").write_text(
        json.dumps(
            {
                "name": "chaoxing-countdown-site",
                "private": True,
                "version": "1.2.0",
                "description": "作业倒计时 · 官网与匿名统计（EdgeOne Makers direct deploy bundle）",
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"deploy bundle -> {OUT}")
    for item in sorted(OUT.iterdir()):
        if item.is_dir():
            count = sum(1 for _ in item.rglob("*") if _.is_file())
            print(f"  {item.name}/  ({count} files)")
        else:
            print(f"  {item.name}  ({item.stat().st_size} B)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
