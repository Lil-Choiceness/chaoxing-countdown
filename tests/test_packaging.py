# -*- coding: utf-8 -*-
"""打包（PyInstaller 单 exe 冻结版）路径与自启分支的离线单测（stdlib unittest，不联网）。

被测逻辑在 core/settings.py（单 exe 版语义）：
* ``_app_dir()``：源码运行=项目根目录；冻结运行=exe 所在目录；
* ``_data_dir()``：
    - 源码运行 → 项目根 ``data/``；
    - 冻结运行默认 → ``%LOCALAPPDATA%\\ChaoxingCountdown\\data``
      （exe 放桌面/任意位置都不会在旁边生成 data）；
    - 便携覆盖：exe 同级已存在 ``data/`` 目录或 ``portable.txt`` 文件 → 用 exe 同级 ``data/``；
* ``autostart_command()``：冻结版直接指向 exe（带引号）。

实现方式：不修改当前进程里已导入的 core.settings（避免污染其它测试），
而是用**子进程**设置 ``sys.frozen=True`` / ``sys.executable`` 后全新 import 断言；
子进程里可以把 LOCALAPPDATA / USERPROFILE 指到临时目录，并预先创建便携标记文件。

运行：
    D:\\chaoxing\\.venv\\Scripts\\python.exe -m unittest tests.test_packaging -v
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_PROBE_TEMPLATE = r"""
import json, os, sys

sys.path.insert(0, {root!r})
{frozen_setup}
os.environ["LOCALAPPDATA"] = {localappdata!r}
if {userprofile!r}:
    os.environ["USERPROFILE"] = {userprofile!r}

# 可选：import 前预置便携 data/ 目录、portable.txt 等
{setup}

import core.settings as settings

data = {{
    "app_dir": settings.APP_DIR,
    "data_dir": settings.DATA_DIR,
    "settings_file": settings.SETTINGS_FILE,
    "frozen": bool(settings.FROZEN),
    "autostart": settings.autostart_command(),
    "cwd": os.getcwd(),
}}
print("__PROBE__" + json.dumps(data))
"""


def run_probe(exe_path: Path, localappdata: str, *,
              frozen: bool = True,
              userprofile: str = "",
              setup: str = "",
              cwd: Path | None = None) -> dict:
    """在子进程里设置冻结环境并 import core.settings，返回其路径/自启结果。"""
    if frozen:
        frozen_setup = (
            "sys.frozen = True\n"
            f"sys.executable = {str(exe_path)!r}"
        )
    else:
        frozen_setup = "sys.frozen = False"
    code = _PROBE_TEMPLATE.format(
        root=str(ROOT),
        frozen_setup=frozen_setup,
        localappdata=localappdata,
        userprofile=userprofile,
        setup=setup,
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(cwd or ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"子进程探测失败（rc={proc.returncode}）\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )
    for line in (proc.stdout or "").splitlines():
        if line.startswith("__PROBE__"):
            return json.loads(line[len("__PROBE__"):])
    raise AssertionError(f"子进程没有输出探测结果：\n{proc.stdout}\n{proc.stderr}")


class _TmpCase(unittest.TestCase):
    """每个用例一个临时目录（模拟 exe 所在目录与 LOCALAPPDATA）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="chaoxing_pkg_")
        self.tmp = Path(self._tmp.name)
        self.exe_dir = self.tmp / "应用 目录"
        self.exe_dir.mkdir()
        self.exe = self.exe_dir / "作业倒计时.exe"
        self.exe.write_bytes(b"MZ-fake-exe")
        self.local = self.tmp / "LocalAppData"
        self.home = self.tmp / "home"

    def tearDown(self):
        self._tmp.cleanup()

    def frozen_default(self) -> dict:
        return run_probe(self.exe, str(self.local))


class TestFrozenDefaultDataDir(_TmpCase):
    """冻结单 exe 默认数据目录 = %LOCALAPPDATA%\\ChaoxingCountdown\\data。"""

    def test_app_dir_is_exe_dir(self):
        data = self.frozen_default()
        self.assertTrue(data["frozen"])
        self.assertEqual(Path(data["app_dir"]), self.exe_dir)

    def test_default_data_dir_is_localappdata(self):
        data = self.frozen_default()
        expected = self.local / "ChaoxingCountdown" / "data"
        self.assertEqual(Path(data["data_dir"]), expected)
        self.assertEqual(Path(data["settings_file"]), expected / "settings.json")

    def test_does_not_create_data_next_to_exe(self):
        """单 exe 默认不往 exe 旁边拉 data 文件夹。"""
        self.frozen_default()
        self.assertFalse((self.exe_dir / "data").exists(),
                         "默认模式不应在 exe 同级创建 data/")

    def test_default_does_not_create_localappdata_dir_on_import(self):
        """仅 import 计算路径，不应主动创建 LOCALAPPDATA 数据目录。"""
        self.frozen_default()
        self.assertFalse((self.local / "ChaoxingCountdown" / "data").exists())

    def test_path_independent_of_cwd(self):
        """换一个 cwd 运行，数据目录仍按 exe 位置/LOCALAPPDATA 计算。"""
        other = self.tmp / "一些 工作目录"
        other.mkdir()
        data = run_probe(self.exe, str(self.local), cwd=other)
        self.assertEqual(Path(data["app_dir"]), self.exe_dir)
        self.assertEqual(Path(data["data_dir"]),
                         self.local / "ChaoxingCountdown" / "data")


class TestPortableOverride(_TmpCase):
    """exe 同级已有 data/ 或 portable.txt 时优先便携目录。"""

    def test_existing_data_dir_wins(self):
        portable = self.exe_dir / "data"
        portable.mkdir()
        keep = portable / "settings.json"
        keep.write_text('{"refresh_minutes": 15}', encoding="utf-8")
        data = run_probe(self.exe, str(self.local))
        self.assertEqual(Path(data["data_dir"]), portable)
        self.assertTrue(keep.is_file(), "已有便携设置不应被破坏")
        self.assertEqual(keep.read_text(encoding="utf-8"),
                         '{"refresh_minutes": 15}')

    def test_portable_txt_wins(self):
        (self.exe_dir / "portable.txt").write_text("portable\n", encoding="utf-8")
        data = run_probe(self.exe, str(self.local))
        self.assertEqual(Path(data["data_dir"]), self.exe_dir / "data")

    def test_both_markers_wins(self):
        (self.exe_dir / "data").mkdir()
        (self.exe_dir / "portable.txt").write_text("", encoding="utf-8")
        data = run_probe(self.exe, str(self.local))
        self.assertEqual(Path(data["data_dir"]), self.exe_dir / "data")

    def test_portable_ignores_localappdata(self):
        (self.exe_dir / "data").mkdir()
        data = run_probe(self.exe, str(self.local))
        self.assertEqual(Path(data["data_dir"]), self.exe_dir / "data")
        self.assertNotIn("ChaoxingCountdown",
                         str(data["data_dir"]).replace(str(self.tmp), ""))


class TestLocalAppDataFallback(_TmpCase):
    """LOCALAPPDATA 为空/不可用时退回用户主目录（Windows 用 USERPROFILE）。"""

    def test_empty_localappdata_falls_back_to_home(self):
        data = run_probe(self.exe, "", userprofile=str(self.home))
        expected = self.home / "ChaoxingCountdown" / "data"
        self.assertEqual(Path(data["data_dir"]), expected,
                         f"LOCALAPPDATA 为空时应退回用户目录：{data['data_dir']}")


class TestFrozenAutostart(_TmpCase):
    """冻结版开机自启直接指向 exe 自身（带引号，不带 pythonw/app.py）。"""

    def test_autostart_points_to_exe(self):
        data = self.frozen_default()
        self.assertEqual(data["autostart"], f'"{self.exe}"')
        self.assertNotIn("pythonw", data["autostart"].lower())
        self.assertNotIn("app.py", data["autostart"].lower())


class TestSourceMode(unittest.TestCase):
    """源码运行（未冻结）：项目根目录 / 项目 data 目录 / venv 自启命令不变。"""

    def test_source_paths_and_autostart(self):
        with tempfile.TemporaryDirectory(prefix="chaoxing_src_") as tmp:
            tmp_path = Path(tmp)
            # 故意用别的 cwd 运行，验证路径推算不依赖启动目录
            data = run_probe(Path(tmp) / "unused.exe", str(tmp_path / "localappdata"),
                             frozen=False, cwd=tmp_path)
            self.assertFalse(data["frozen"])
            self.assertEqual(Path(data["app_dir"]), ROOT)
            self.assertEqual(Path(data["data_dir"]), ROOT / "data")
            self.assertEqual(Path(data["settings_file"]), ROOT / "data" / "settings.json")
            autostart = data["autostart"].lower()
            self.assertIn("pythonw.exe", autostart)
            self.assertIn("app.py", autostart)
            self.assertIn(str(ROOT).lower(), autostart)

    def test_source_ignores_portable_txt(self):
        """源码模式不受 portable.txt 影响（便携覆盖只对冻结版生效）。"""
        with tempfile.TemporaryDirectory(prefix="chaoxing_src_") as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "portable.txt").write_text("", encoding="utf-8")
            data = run_probe(Path(tmp_path) / "unused.exe",
                             str(tmp_path / "localappdata"),
                             frozen=False, cwd=tmp_path)
            self.assertEqual(Path(data["data_dir"]), ROOT / "data")


class TestCurrentProcessNotPolluted(unittest.TestCase):
    """探针用子进程实现：当前进程的 core.settings 必须保持源码模式。"""

    def test_current_settings_module_untouched(self):
        import core.settings as settings

        self.assertFalse(settings.FROZEN)
        self.assertEqual(Path(settings.APP_DIR), ROOT)
        self.assertEqual(Path(settings.DATA_DIR), ROOT / "data")


if __name__ == "__main__":
    unittest.main(verbosity=2)
