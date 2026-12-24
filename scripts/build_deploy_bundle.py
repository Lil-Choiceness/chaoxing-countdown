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


def main() -> int:
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(SITE, OUT)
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
