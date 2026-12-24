# -*- coding: utf-8 -*-
"""生成应用图标 assets/app.ico（macOS 风格圆角 squircle）。

设计（第二阶段视觉）：
* 深蓝「玻璃」圆角 squircle 底：竖向深蓝渐变 + 左上蓝色柔光高光 + 内侧亮边；
* 白色日历卡（蓝色表头、装订环、日期点）；
* 右下白色时钟（深蓝表盘、白色指针），叠在日历右下角；
* 多尺寸：256/128/64/48/32/16，用 4 倍超采样绘制后缩小，保证小尺寸边缘平滑。

用法：
    D:\\chaoxing\\.venv\\Scripts\\python.exe scripts\\make_icon.py
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
OUT_ICO = ASSETS / "app.ico"

SIZE = 256          # 最终最大边长
SS = 4              # 超采样倍数
N = SIZE * SS       # 绘制画布边长
ICO_SIZES = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]

# macOS 图标网格：圆角半径约为边长的 22.35%
CORNER_RATIO = 0.2235

# 色板
DEEP_TOP = (44, 76, 128)       # 顶部偏亮深蓝
DEEP_MID = (24, 42, 78)        # 中部
DEEP_BOTTOM = (9, 16, 30)      # 底部近黑
GLOW = (76, 141, 255)          # 左上蓝色柔光
BORDER_LIGHT = (168, 198, 255) # 内侧亮边
WHITE = (248, 250, 253)        # 日历/时钟白
WHITE_DIM = (226, 234, 246)    # 白色暗部
ACCENT = (76, 141, 255)        # 蓝色表头
NAVY = (14, 25, 46)            # 时钟表盘深蓝
DOT_BLUE = (47, 101, 178)      # 日期点


def _gradient(size: int) -> Image.Image:
    """竖向三段深蓝渐变。"""
    img = Image.new("RGB", (size, size))
    draw = ImageDraw.Draw(img)
    stops = [(0.0, DEEP_TOP), (0.52, DEEP_MID), (1.0, DEEP_BOTTOM)]

    def color_at(t: float) -> tuple[int, int, int]:
        for i in range(len(stops) - 1):
            t0, c0 = stops[i]
            t1, c1 = stops[i + 1]
            if t0 <= t <= t1:
                k = (t - t0) / max(1e-6, t1 - t0)
                return tuple(round(c0[j] + (c1[j] - c0[j]) * k) for j in range(3))
        return stops[-1][1]

    for y in range(size):
        draw.line([(0, y), (size, y)], fill=color_at(y / max(1, size - 1)))
    return img


def _squircle_mask(size: int, radius_ratio: float = CORNER_RATIO) -> Image.Image:
    """squircle 近似遮罩：大圆角矩形（macOS 图标连续圆角观感）。"""
    mask = Image.new("L", (size, size), 0)
    radius = int(round(size * radius_ratio))
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, size - 1, size - 1], radius=radius, fill=255)
    return mask


def _blue_glow(size: int) -> Image.Image:
    """左上角蓝色柔光（模拟玻璃受光面）。"""
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    cx, cy = int(size * 0.26), int(size * 0.18)
    rx, ry = int(size * 0.46), int(size * 0.38)
    draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry],
                 fill=(GLOW[0], GLOW[1], GLOW[2], 90))
    return layer.filter(ImageFilter.GaussianBlur(int(size * 0.10)))


def _rounded_layer(draw_fn, size: int):
    """在独立 RGBA 图层上绘制（便于裁剪/alpha 合成）。"""
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(layer), size)
    return layer


def draw_icon() -> Image.Image:
    """绘制 4 倍超采样大图，最后缩到 256。"""
    canvas = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    mask = _squircle_mask(N)

    # ---- 深蓝玻璃底
    base = _gradient(N).convert("RGBA")
    base.alpha_composite(_blue_glow(N))
    canvas.paste(base, (0, 0), mask)

    draw = ImageDraw.Draw(canvas)

    # 内侧亮边（玻璃边缘）
    inset = int(N * 0.011)
    draw.rounded_rectangle(
        [inset, inset, N - 1 - inset, N - 1 - inset],
        radius=int(N * CORNER_RATIO) - inset,
        outline=(BORDER_LIGHT[0], BORDER_LIGHT[1], BORDER_LIGHT[2], 110),
        width=max(2, int(N * 0.012)),
    )

    # ---- 白色日历卡
    cal = (int(N * 0.170), int(N * 0.225), int(N * 0.705), int(N * 0.770))
    cal_r = int(N * 0.078)
    draw.rounded_rectangle(cal, radius=cal_r, fill=(WHITE[0], WHITE[1], WHITE[2], 255))

    # 蓝色表头（顶部圆角、底部平直：画大块后裁剪粘贴）
    band_h = int((cal[3] - cal[1]) * 0.225)
    head = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    ImageDraw.Draw(head).rounded_rectangle(
        [cal[0], cal[1], cal[2], cal[1] + band_h + cal_r],
        radius=cal_r,
        fill=(ACCENT[0], ACCENT[1], ACCENT[2], 255),
    )
    canvas.alpha_composite(head.crop((0, cal[1], N, cal[1] + band_h)), (0, cal[1]))

    # 装订环（表头上方的白色小竖条）
    ring_w = max(2, int(N * 0.030))
    ring_h = int(N * 0.085)
    for fx in (0.320, 0.555):
        cx = int(N * fx)
        top = cal[1] - int(ring_h * 0.52)
        draw.rounded_rectangle(
            [cx - ring_w // 2, top, cx + ring_w // 2, top + ring_h],
            radius=ring_w // 2,
            fill=(WHITE[0], WHITE[1], WHITE[2], 255),
        )

    # 日期点：3 列 × 2 行
    dot_r = int(N * 0.019)
    body_top = cal[1] + band_h
    body_h = cal[3] - body_top
    for row in range(2):
        for col in range(3):
            cx = int(cal[0] + (cal[2] - cal[0]) * (0.25 + col * 0.25))
            cy = int(body_top + body_h * (0.34 + row * 0.30))
            draw.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r],
                         fill=(DOT_BLUE[0], DOT_BLUE[1], DOT_BLUE[2], 255))

    # ---- 白色时钟（右下，压在日历角上）
    clock_c = (int(N * 0.752), int(N * 0.752))
    clock_r = int(N * 0.238)
    ring = max(2, int(N * 0.030))

    # 先画深蓝底圈（遮住下面的日历），再描白边
    draw.ellipse(
        [clock_c[0] - clock_r - ring, clock_c[1] - clock_r - ring,
         clock_c[0] + clock_r + ring, clock_c[1] + clock_r + ring],
        fill=(NAVY[0], NAVY[1], NAVY[2], 255),
    )
    draw.ellipse(
        [clock_c[0] - clock_r, clock_c[1] - clock_r,
         clock_c[0] + clock_r, clock_c[1] + clock_r],
        fill=(NAVY[0], NAVY[1], NAVY[2], 255),
        outline=(WHITE[0], WHITE[1], WHITE[2], 255),
        width=ring,
    )

    # 指针：时针 10 点、分针 2 点
    hand_w = max(2, int(N * 0.026))
    cx, cy = clock_c
    draw.line([(cx, cy), (cx + int(clock_r * 0.56), cy - int(clock_r * 0.56))],
              fill=(WHITE[0], WHITE[1], WHITE[2], 255), width=hand_w)
    draw.line([(cx, cy), (cx - int(clock_r * 0.40), cy - int(clock_r * 0.28))],
              fill=(WHITE[0], WHITE[1], WHITE[2], 255), width=hand_w)
    pin = max(2, int(N * 0.030))
    draw.ellipse([cx - pin, cy - pin, cx + pin, cy + pin],
                 fill=(ACCENT[0], ACCENT[1], ACCENT[2], 255))

    # ---- 高光扫过顶部（玻璃质感）
    gloss = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    ImageDraw.Draw(gloss).rounded_rectangle(
        [int(N * 0.06), int(N * 0.045), int(N * 0.94), int(N * 0.14)],
        radius=int(N * 0.05),
        fill=(255, 255, 255, 34),
    )
    canvas.alpha_composite(gloss.filter(ImageFilter.GaussianBlur(int(N * 0.02))))

    return canvas.resize((SIZE, SIZE), Image.LANCZOS)


def main() -> int:
    ASSETS.mkdir(parents=True, exist_ok=True)
    icon = draw_icon()
    icon.save(OUT_ICO, format="ICO", sizes=ICO_SIZES)
    if not OUT_ICO.exists():
        print(f"[FAIL] 未生成 {OUT_ICO}")
        return 1
    size = OUT_ICO.stat().st_size
    with Image.open(OUT_ICO) as ico:
        sizes = sorted(ico.ico.sizes())
    print(f"[OK] {OUT_ICO}")
    print(f"     文件大小: {size} 字节 ({size / 1024:.1f} KB)")
    print(f"     内嵌尺寸: {sizes}")
    if size <= 1024:
        print("[FAIL] ico 小于 1KB，可能损坏")
        return 1
    if len(sizes) < 6:
        print(f"[FAIL] 尺寸不足 6 种（实际 {len(sizes)}）")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
