# -*- coding: utf-8 -*-
"""生成渠道二维码与链接清单（部署后运行；当前线上 https://chaoxing-countdown.pages.dev）。

用法：
    .\\.venv\\Scripts\\python.exe growth\\tools\\make_qr.py --base https://chaoxing-countdown.pages.dev --out growth\\qr

依赖：pip install "qrcode[pil]"（仅本工具需要；运行时/构建不需要）
"""
from __future__ import annotations

import argparse
import os
import sys

CHANNELS = [
    ("wechat_group", "微信群"),
    ("qq_group", "QQ 群"),
    ("class_group", "班级群"),
    ("campus", "校园推广"),
    ("poster", "海报 / 二维码"),
    ("moments", "朋友圈"),
    ("xiaohongshu", "小红书"),
    ("bilibili", "B 站"),
    ("douyin", "抖音"),
    ("friend", "好友私发"),
    ("github", "GitHub"),
    ("direct", "直接访问"),
]


def main() -> int:
    parser = argparse.ArgumentParser(description="生成作业倒计时渠道二维码")
    parser.add_argument("--base", required=True, help="落地页地址，如 https://chaoxing-countdown.pages.dev")
    parser.add_argument("--out", default="growth/qr", help="输出目录（默认 growth/qr）")
    parser.add_argument("--channels", default="", help="逗号分隔的渠道名；留空=全部默认渠道")
    args = parser.parse_args()
    try:
        import qrcode
    except ImportError:
        print("缺少 qrcode 库：请先执行  pip install \"qrcode[pil]\"", file=sys.stderr)
        return 2
    base = args.base.strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        print("--base 需要以 http:// 或 https:// 开头", file=sys.stderr)
        return 2
    names = [c.strip() for c in args.channels.split(",") if c.strip()] or [c[0] for c in CHANNELS]
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    links = []
    for ch in names:
        url = f"{base}/?ch={ch}"
        qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M,
                           box_size=10, border=3)
        qr.add_data(url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#111827", back_color="white")
        path = os.path.join(out, f"{ch}.png")
        img.save(path)
        links.append((ch, url, path))
    md = ["# 渠道链接与二维码", "", f"落地页：{base}/", "",
          "| 渠道 | 中文名 | 链接 | 二维码文件 |", "|---|---|---|---|"]
    label_map = dict(CHANNELS)
    for ch, url, path in links:
        md.append(f"| `{ch}` | {label_map.get(ch, ch)} | {url} | `{os.path.basename(path)}` |")
    with open(os.path.join(out, "links.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print(f"已生成 {len(links)} 个二维码 → {out}")
    for ch, url, _ in links:
        print(f"  {ch:14s} {url}")
    print(f"链接清单：{os.path.join(out, 'links.md')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
