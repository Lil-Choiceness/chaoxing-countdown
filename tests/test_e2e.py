# -*- coding: utf-8 -*-
"""端到端冒烟测试：用 .venv 的 python 跑 app.py 的 demo 模式，检查截图产物。

第二阶段（macOS 风格 + 毛玻璃）覆盖 5 个用例：
    1. --demo --screenshot           主窗（玻璃卡片 + 壁纸背景）
    2. --demo --mini --screenshot    迷你条
    3. --demo --screenshot-settings  设置窗
    4. --demo --screenshot-qr        扫码登录窗
    5. --demo --no-glass --screenshot 纯色兜底（关闭毛玻璃）

依赖 UI 同学交付的 D:\\chaoxing\\app.py；若 app.py 或某个参数尚未交付，
对应用例自动 skip 并提示，交付后（--help 出现该参数）自动启用。
不联网（demo 模式只用 MockController）。

运行：
    D:\\chaoxing\\.venv\\Scripts\\python.exe -m unittest tests.test_e2e -v
    D:\\chaoxing\\.venv\\Scripts\\python.exe -m unittest discover -s tests -v
"""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app.py"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
if not PYTHON.exists():  # 兜底：用当前解释器（例如用系统 python 跑测试时）
    PYTHON = Path(sys.executable)
SHOTS = ROOT / "shots"

TIMEOUT = 90  # 秒，单次启动+截图（毛玻璃渲染 + 壁纸层，比旧版慢）
MIN_PNG_BYTES = 10 * 1024

_HELP_CACHE: dict = {}


def _help_text() -> str:
    """app.py --help 输出（缓存，用于参数可用性探测）。"""
    if "text" in _HELP_CACHE:
        return _HELP_CACHE["text"]
    try:
        proc = subprocess.run(
            [str(PYTHON), "app.py", "--help"],
            cwd=str(ROOT),
            timeout=30,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        text = (proc.stdout or "") + (proc.stderr or "")
    except Exception:
        text = ""
    _HELP_CACHE["text"] = text
    return text


def _supports(flag: str) -> bool:
    """检测 app.py 是否支持某个命令行参数（未交付的 UI 特性自动跳过）。"""
    return flag in _help_text()


def _run_app(*args: str, timeout: int = TIMEOUT) -> subprocess.CompletedProcess:
    """在项目根目录下运行 app.py，捕获输出。"""
    cmd = [str(PYTHON), "app.py", *args]
    return subprocess.run(
        cmd,
        cwd=str(ROOT),
        timeout=timeout,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _read_png_size(path: Path) -> tuple[int, int]:
    """用 Pillow 读 PNG 尺寸（PIL 缺失时直接 fail）。"""
    try:
        from PIL import Image  # noqa: WPS433
    except ImportError as exc:  # pragma: no cover
        raise AssertionError("缺少 Pillow，无法校验截图尺寸（.venv 应已安装 pillow）") from exc
    with Image.open(path) as img:
        return img.size


class TestAppDemoScreenshot(unittest.TestCase):
    """demo 模式应正常退出，并输出尺寸合理的截图。"""

    @classmethod
    def setUpClass(cls) -> None:
        if not APP.exists():
            raise unittest.SkipTest(
                f"app.py 尚未就绪（{APP} 不存在，UI 同学仍在开发），跳过 e2e；"
                "待 app.py 出现后重跑：python -m unittest tests.test_e2e -v"
            )
        if not PYTHON.exists():
            raise unittest.SkipTest(f"解释器不存在：{PYTHON}")
        SHOTS.mkdir(parents=True, exist_ok=True)

    # ---------- 公共断言 ----------

    def _run_and_check(self, shot_name: str, app_args: list[str],
                       min_w: int, max_w: int, min_h: int, max_h: int,
                       min_bytes: int = MIN_PNG_BYTES) -> tuple[int, int]:
        """跑一次 app.py 截图，断言退出码 0 / PNG 存在 / 大小 / 尺寸范围。"""
        shot = SHOTS / shot_name
        if shot.exists():
            shot.unlink()  # 避免旧图误判
        args_s = " ".join(app_args)
        try:
            proc = _run_app(*app_args)
        except subprocess.TimeoutExpired:
            self.fail(f"app.py {args_s} 超过 {TIMEOUT}s 未退出")
        out = (proc.stdout or "") + (proc.stderr or "")
        self.assertEqual(
            proc.returncode, 0,
            f"app.py {args_s} 退出码 {proc.returncode}\n--- 输出 ---\n{out[-3000:]}",
        )
        self.assertTrue(shot.exists(), f"截图未生成：{shot}\n--- 输出 ---\n{out[-2000:]}")
        size = shot.stat().st_size
        self.assertGreater(size, min_bytes,
                           f"截图太小（{size} 字节 ≤ {min_bytes}）：{shot}")
        w, h = _read_png_size(shot)
        self.assertGreaterEqual(w, min_w, f"截图宽度 {w} < {min_w}（{shot.name}）")
        self.assertLessEqual(w, max_w, f"截图宽度 {w} > {max_w}（{shot.name}）")
        self.assertGreaterEqual(h, min_h, f"截图高度 {h} < {min_h}（{shot.name}）")
        self.assertLessEqual(h, max_h, f"截图高度 {h} > {max_h}（{shot.name}）")
        print(f"\n[e2e] {shot_name}: {w}x{h}px, {size} 字节, rc=0")
        return w, h

    # ---------- 用例 ----------

    def test_demo_screenshot(self):
        """主窗（玻璃卡片）：退出码 0，PNG >10KB，尺寸在合理范围（不写死旧尺寸）。"""
        self._run_and_check(
            "qa_demo.png", ["--demo", "--screenshot", "shots/qa_demo.png"],
            min_w=380, max_w=720, min_h=560, max_h=980,
        )

    def test_mini_screenshot(self):
        """迷你条：退出码 0，PNG >10KB，高度明显小于主窗（< 200）。"""
        self._run_and_check(
            "qa_mini.png", ["--demo", "--mini", "--screenshot", "shots/qa_mini.png"],
            min_w=360, max_w=720, min_h=80, max_h=199,
        )

    def test_settings_screenshot(self):
        """设置窗：退出码 0，PNG >10KB，尺寸在合理范围。"""
        if not _supports("--screenshot-settings"):
            self.skipTest("app.py 尚未支持 --screenshot-settings（设置窗截图交付后自动启用）")
        self._run_and_check(
            "qa_settings.png",
            ["--demo", "--screenshot-settings", "shots/qa_settings.png"],
            min_w=380, max_w=760, min_h=560, max_h=980,
        )

    def test_qr_screenshot(self):
        """扫码登录窗：退出码 0，PNG >10KB，尺寸在合理范围。"""
        if not _supports("--screenshot-qr"):
            self.skipTest("app.py 尚未支持 --screenshot-qr（扫码登录 UI 交付后自动启用）")
        self._run_and_check(
            "qa_qr.png", ["--demo", "--screenshot-qr", "shots/qa_qr.png"],
            min_w=340, max_w=680, min_h=460, max_h=860,
        )

    def test_no_glass_screenshot(self):
        """--no-glass 纯色兜底：退出码 0，PNG >10KB，尺寸与主窗同范围。"""
        if not _supports("--no-glass"):
            self.skipTest("app.py 尚未支持 --no-glass（第二阶段 UI 交付后自动启用）")
        self._run_and_check(
            "qa_demo_solid.png",
            ["--demo", "--no-glass", "--screenshot", "shots/qa_demo_solid.png"],
            min_w=380, max_w=720, min_h=560, max_h=980,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
