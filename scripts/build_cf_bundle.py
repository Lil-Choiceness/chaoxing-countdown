# -*- coding: utf-8 -*-
"""组装 Cloudflare Pages 直传目录：静态站点(site/) + Pages Functions(functions/) + wrangler.toml。

用法：
  python scripts/build_cf_bundle.py --name chaoxing-countdown --kv-id <KV命名空间ID>

说明：
  - Windows exe 42.7MB 超过 Cloudflare Pages 单文件 25MiB 上限，不放进 public/；
    下载由 /api/dl → /api/exe 流式代理 GitHub raw 中的同名文件（见 functions/api/exe.js）。
  - cf/ 是生成目录（已 .gitignore），真正部署用 wrangler pages deploy。
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
FUNCTIONS = ROOT / "functions"
OUT = ROOT / "cf"
WIN_EXE = "chaoxing-countdown-win64.exe"
KV_PLACEHOLDER = "REPLACE_WITH_KV_NAMESPACE_ID"


def _force_rmtree(path: Path) -> None:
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
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="chaoxing-countdown", help="Cloudflare Pages 项目名 / *.pages.dev 子域")
    ap.add_argument("--kv-id", default="", help="KV 命名空间 ID（wrangler kv namespace create 得到）")
    ap.add_argument("--salt", default="", help="可选：写入 [vars] 的 STATS_SALT（默认留空，用 secret 设置）")
    ap.add_argument("--win-url", default="/api/exe", help="Windows 下载目标（默认走流式代理）")
    ap.add_argument(
        "--win-exe-url",
        default="",
        help="GitHub raw 上游 exe 地址（建议用 commit SHA 固定；缺省读取 .cf_exe_url，再缺省用 main）",
    )
    args = ap.parse_args()

    _force_rmtree(OUT)
    public = OUT / "public"
    shutil.copytree(SITE, public)
    win = public / "downloads" / WIN_EXE
    if win.exists():
        win.unlink()
        print(f"  [skip] public/downloads/{WIN_EXE}（42.7MB > 25MiB，改由 /api/exe 代理 GitHub raw）")
    (public / "downloads" / "README.txt").write_text(
        "Windows 安装包由官网 /api/dl 跳转到 /api/exe，再由 Cloudflare 流式代理 GitHub 仓库中的同名文件。\n"
        "Android APK 直接位于 /downloads/chaoxing-countdown-android.apk。\n",
        encoding="utf-8",
    )
    shutil.copytree(FUNCTIONS, OUT / "functions")

    kv_id = args.kv_id or KV_PLACEHOLDER
    win_exe_url = args.win_exe_url.strip()
    if not win_exe_url:
        ref_file = ROOT / ".cf_exe_url"
        if ref_file.exists():
            win_exe_url = ref_file.read_text(encoding="ascii").strip()
    toml = f"""# 由 scripts/build_cf_bundle.py 生成；cf/ 已 .gitignore。
name = "{args.name}"
compatibility_date = "2026-12-01"
pages_build_output_dir = "public"

[[kv_namespaces]]
binding = "my_kv"
id = "{kv_id}"

[vars]
WIN_DOWNLOAD_URL = "{args.win_url}"
"""
    if win_exe_url:
        toml += f"WIN_EXE_URL = {json.dumps(win_exe_url)}\n"
    if args.salt:
        toml += f'STATS_SALT = {json.dumps(args.salt)}\n'
    (OUT / "wrangler.toml").write_text(toml, encoding="utf-8")

    print(f"cf bundle -> {OUT}")
    print(f"  project: {args.name}  ->  https://{args.name}.pages.dev")
    print(f"  kv id:   {kv_id}")
    if kv_id == KV_PLACEHOLDER:
        print("  [warn] KV 命名空间 ID 还是占位符，部署前请用 --kv-id 重新生成（或后续在控制台绑定）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
