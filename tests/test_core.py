# -*- coding: utf-8 -*-
"""core 基础设施与真实控制器单测（stdlib unittest，不联网、不用真实账号）。

运行：
    D:\\chaoxing\\.venv\\Scripts\\python.exe -m unittest tests.test_core -v

所有落盘路径都指向临时目录，不会污染项目 data/；autostart 用例会写真实
HKCU 注册表，但结束时一定恢复原状。
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

from core import cache as cache_mod
from core import credentials as cred_mod
from core import service as service_mod
from core import settings as settings_mod
from core.models import (
    DEFAULT_SETTINGS,
    Assignment,
    ScanResult,
    format_countdown,
    format_deadline,
    format_overdue,
    format_scanned_at,
    make_uid,
    now_cn,
)


# ---------------------------------------------------------------- 公共工具

def _detail_html(title: str = "第七章 二重积分 课后作业",
                 deadline: str = "07-01 18:51") -> str:
    """构造和真实作业详情页同样的文本结构（供 parse_homework_detail 解析）。"""
    return (
        "<html><head><title>作业详情</title></head><body>"
        f"<div>作业详情 {title} 题量: 1 满分: 100 "
        f"作答时间: 06-21 18:51 至 {deadline} 智能分析 88 分</div>"
        "</body></html>"
    )


def _read_run_value():
    """读 HKCU Run 里本程序的自启值；不存在返回 None。"""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, settings_mod.RUN_KEY) as key:
            return winreg.QueryValueEx(key, settings_mod.AUTOSTART_NAME)[0]
    except OSError:
        return None


def _restore_run_value(value) -> None:
    """恢复测试前的注册表状态。"""
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, settings_mod.RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as key:
        if value is None:
            try:
                winreg.DeleteValue(key, settings_mod.AUTOSTART_NAME)
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(key, settings_mod.AUTOSTART_NAME, 0,
                              winreg.REG_SZ, str(value))


def _patch_data_paths(case: unittest.TestCase, tmp: str) -> None:
    """把 settings/cache/credentials 的落盘路径与自启副作用全部指向临时目录。"""
    patches = [
        mock.patch.object(settings_mod, "DATA_DIR", tmp),
        mock.patch.object(settings_mod, "SETTINGS_FILE",
                          os.path.join(tmp, "settings.json")),
        mock.patch.object(cache_mod, "CACHE_FILE",
                          os.path.join(tmp, "scan_cache.json")),
        mock.patch.object(cache_mod, "PROFILE_FILE",
                          os.path.join(tmp, "profile.json")),
        mock.patch.object(cred_mod, "CREDENTIALS_FILE",
                          os.path.join(tmp, "credentials.bin")),
        # 单测不碰真实注册表
        mock.patch.object(settings_mod, "apply_autostart", return_value=True),
        mock.patch.object(settings_mod, "is_autostart_enabled", return_value=False),
    ]
    for patcher in patches:
        patcher.start()
        case.addCleanup(patcher.stop)


class _FakeResponse:
    def __init__(self, text: str = ""):
        self.text = text


class _FakeAuth:
    def __init__(self, ok: bool, msg: str = ""):
        self.ok = ok
        self.msg = msg


class _FakeClient:
    """假的学习通客户端：记录调用，返回可编排的假数据。"""

    courses = [
        {"name": "高等数学（下）", "courseid": "100", "clazzid": "1", "cpi": "0"},
        {"name": "大学英语（三）", "courseid": "200", "clazzid": "2", "cpi": "0"},
    ]
    detail_html = _detail_html()
    profile = {"name": "张三", "school": "示例大学"}
    login_ok = True
    login_msg = "登录成功"
    ensure_ok = True
    ensure_msg = "cookie 有效"
    fail_courses: tuple = ()
    get_error = None

    def __init__(self, config_dir=None, phone=None, password=None, **_kw):
        self.config_dir = config_dir
        self.phone = phone
        self.password = password
        self.calls: list = []

    def login(self, phone, password):
        self.calls.append(("login", phone, password))
        return _FakeAuth(self.login_ok, self.login_msg)

    def ensure_login(self, force=False):
        self.calls.append("ensure_login")
        return _FakeAuth(self.ensure_ok, self.ensure_msg)

    def fetch_courses(self, refresh=False):
        self.calls.append("fetch_courses")
        return [dict(c) for c in self.courses]

    def fetch_homework(self, course, refresh=False):
        self.calls.append(("fetch_homework", course["name"]))
        if course["name"] in self.fail_courses:
            raise RuntimeError("模拟单课拉取失败")
        return {"items": [
            {"index": 1, "title": f"{course['name']} 一单元作业",
             "status": "待提交",
             "url": f"https://mooc1.chaoxing.com/work/task?c={course['courseid']}"},
            {"index": 2, "title": f"{course['name']} 已完成的作业",
             "status": "已完成",
             "url": f"https://mooc1.chaoxing.com/work/task?done={course['courseid']}"},
        ]}

    def get(self, url, **_kw):
        self.calls.append(("get", url))
        if self.get_error:
            raise RuntimeError(self.get_error)
        return _FakeResponse(self.detail_html)

    def fetch_profile(self):
        self.calls.append("fetch_profile")
        return dict(self.profile)


# ---------------------------------------------------------------- 设置

class SettingsTests(unittest.TestCase):
    """settings 合并、持久化与容错。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="chaoxing_settings_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data_dir = os.path.join(self.tmp, "data")
        self.settings_file = os.path.join(self.data_dir, "settings.json")
        for attr, value in (("DATA_DIR", self.data_dir),
                            ("SETTINGS_FILE", self.settings_file)):
            patcher = mock.patch.object(settings_mod, attr, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_defaults_when_file_missing(self):
        self.assertEqual(settings_mod.load_settings(), dict(DEFAULT_SETTINGS))

    def test_save_merges_and_persists(self):
        merged = settings_mod.save_settings(
            {"refresh_minutes": 10, "unknown_key": 1})
        self.assertEqual(merged["refresh_minutes"], 10)
        self.assertFalse(merged["mini"])            # 未传的保持默认
        self.assertNotIn("unknown_key", merged)     # 不认识的键不落盘
        with open(self.settings_file, encoding="utf-8") as f:
            on_disk = json.load(f)
        self.assertEqual(on_disk["refresh_minutes"], 10)
        self.assertNotIn("unknown_key", on_disk)
        # 再读一次仍是合并后的完整设置
        self.assertEqual(settings_mod.load_settings(), merged)
        # 原子写不留临时文件
        self.assertFalse(os.path.exists(self.settings_file + ".tmp"))

    def test_corrupted_file_falls_back_to_defaults(self):
        os.makedirs(self.data_dir, exist_ok=True)
        with open(self.settings_file, "w", encoding="utf-8") as f:
            f.write("{ 这不是 JSON")
        self.assertEqual(settings_mod.load_settings(), dict(DEFAULT_SETTINGS))

    def test_bad_types_are_sanitized(self):
        merged = settings_mod.save_settings({
            "refresh_minutes": "15",
            "always_on_top": "false",
            "window_x": "12",
            "window_y": None,
            "horizon_days": 0,
            "mini": 1,
        })
        self.assertEqual(merged["refresh_minutes"], 15)
        self.assertIs(merged["always_on_top"], False)
        self.assertEqual(merged["window_x"], 12)
        self.assertIsNone(merged["window_y"])
        self.assertEqual(merged["horizon_days"], 1)   # 非法值收敛到 ≥1
        self.assertIs(merged["mini"], True)

    def test_ensure_dirs_creates_data_dir(self):
        self.assertFalse(os.path.isdir(self.data_dir))
        self.assertTrue(settings_mod.ensure_dirs())
        self.assertTrue(os.path.isdir(self.data_dir))


# ---------------------------------------------------------------- 开机自启

@unittest.skipUnless(os.name == "nt", "开机自启是 Windows 专属功能")
class AutostartTests(unittest.TestCase):
    """写 HKCU Run → 读回 → 删除 → 恢复原状。"""

    def test_apply_read_remove_and_restore(self):
        original = _read_run_value()
        try:
            self.assertTrue(settings_mod.apply_autostart(True))
            self.assertTrue(settings_mod.is_autostart_enabled())
            command = _read_run_value()
            self.assertEqual(command, settings_mod.autostart_command())
            # 命令 = 带引号的 pythonw.exe 绝对路径 + 带引号的 app.py 绝对路径
            self.assertEqual(command.count('"'), 4)
            pythonw = os.path.join(settings_mod.APP_DIR, ".venv", "Scripts",
                                   "pythonw.exe")
            if not os.path.exists(pythonw):   # venv 缺失时实现会退回 python.exe
                pythonw = os.path.join(settings_mod.APP_DIR, ".venv", "Scripts",
                                       "python.exe")
            self.assertEqual(
                command,
                f'"{pythonw}" "{os.path.join(settings_mod.APP_DIR, "app.py")}"')

            self.assertTrue(settings_mod.apply_autostart(False))
            self.assertFalse(settings_mod.is_autostart_enabled())

            # 重复删除也算成功（幂等）
            self.assertTrue(settings_mod.apply_autostart(False))
        finally:
            _restore_run_value(original)


# ---------------------------------------------------------------- 凭据

@unittest.skipUnless(os.name == "nt", "DPAPI 仅 Windows 可用")
class CredentialsTests(unittest.TestCase):
    """DPAPI 加密凭据往返（密文落盘，绝无明文）。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="chaoxing_cred_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cred_file = os.path.join(self.tmp, "credentials.bin")
        patcher = mock.patch.object(cred_mod, "CREDENTIALS_FILE", self.cred_file)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_roundtrip(self):
        self.assertIsNone(cred_mod.load_credentials())
        self.assertFalse(cred_mod.has_credentials())
        self.assertTrue(cred_mod.save_credentials("13800138000", "MySecret!123"))
        self.assertEqual(cred_mod.load_credentials(), ("13800138000", "MySecret!123"))
        self.assertTrue(cred_mod.has_credentials())

    def test_plaintext_never_on_disk(self):
        self.assertTrue(cred_mod.save_credentials("13912345678", "P@ssw0rd-秘密"))
        with open(self.cred_file, "rb") as f:
            raw = f.read()
        self.assertTrue(raw)
        self.assertNotIn("13912345678".encode(), raw)
        self.assertNotIn("P@ssw0rd-秘密".encode("utf-8"), raw)

    def test_clear(self):
        self.assertTrue(cred_mod.save_credentials("13800138000", "pw"))
        self.assertTrue(cred_mod.clear_credentials())
        self.assertFalse(os.path.exists(self.cred_file))
        self.assertIsNone(cred_mod.load_credentials())
        self.assertFalse(cred_mod.has_credentials())
        # 文件本来就不存在时也是幂等成功
        self.assertTrue(cred_mod.clear_credentials())

    def test_empty_or_corrupt(self):
        self.assertFalse(cred_mod.save_credentials("", "pw"))
        self.assertFalse(cred_mod.save_credentials("138", ""))
        with open(self.cred_file, "wb") as f:
            f.write(b"this is not a dpapi blob")
        self.assertIsNone(cred_mod.load_credentials())
        self.assertFalse(cred_mod.has_credentials())
        with open(self.cred_file, "wb") as f:
            f.write(b"")
        self.assertIsNone(cred_mod.load_credentials())


# ---------------------------------------------------------------- 缓存

class CacheTests(unittest.TestCase):
    """ScanResult / profile 的序列化往返与损坏容错。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="chaoxing_cache_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cache_file = os.path.join(self.tmp, "scan_cache.json")
        self.profile_file = os.path.join(self.tmp, "profile.json")
        for attr, value in (("CACHE_FILE", self.cache_file),
                            ("PROFILE_FILE", self.profile_file)):
            patcher = mock.patch.object(cache_mod, attr, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def _sample_result() -> ScanResult:
        return ScanResult(
            assignments=[
                Assignment(
                    uid=make_uid("高等数学（下）", "第一章作业", "11-12 23:59"),
                    course="高等数学（下）", title="第一章作业", status="待提交",
                    deadline=datetime(2026, 11, 12, 23, 59),
                    deadline_raw="11-12 23:59",
                    url="https://mooc1.chaoxing.com/work/task?a=1", index=3),
                Assignment(
                    uid=make_uid("大学英语（三）", "作文", ""),
                    course="大学英语（三）", title="作文", status="待提交",
                    deadline=None, deadline_raw="", index=1),
            ],
            errors=["某门课"],
            course_count=2,
            scanned_at=datetime(2026, 11, 8, 0, 52, 10),
            duration_s=1.25,
            user_name="张三",
            school="示例大学",
            message="1 门课程拉取失败",
        )

    def test_result_roundtrip(self):
        self.assertIsNone(cache_mod.load_result())
        sample = self._sample_result()
        self.assertTrue(cache_mod.save_result(sample))
        loaded = cache_mod.load_result()
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.assignments, sample.assignments)   # 含 None deadline
        self.assertEqual(loaded.errors, sample.errors)
        self.assertEqual(loaded.course_count, 2)
        self.assertEqual(loaded.scanned_at, sample.scanned_at)
        self.assertAlmostEqual(loaded.duration_s, 1.25)
        self.assertEqual(loaded.user_name, "张三")
        self.assertEqual(loaded.school, "示例大学")
        self.assertFalse(loaded.need_login)
        self.assertEqual(loaded.message, "1 门课程拉取失败")
        self.assertIsNone(loaded.assignments[1].deadline)

    def test_need_login_roundtrip(self):
        sample = ScanResult(need_login=True, message="尚未登录")
        self.assertTrue(cache_mod.save_result(sample))
        loaded = cache_mod.load_result()
        self.assertTrue(loaded.need_login)
        self.assertEqual(loaded.message, "尚未登录")
        self.assertEqual(loaded.assignments, [])

    def test_corrupted_or_wrong_schema_returns_none(self):
        with open(self.cache_file, "w", encoding="utf-8") as f:
            f.write("{ 坏掉的 JSON")
        self.assertIsNone(cache_mod.load_result())
        with open(self.cache_file, "w", encoding="utf-8") as f:
            json.dump({"schema_version": 99, "result": {}}, f)
        self.assertIsNone(cache_mod.load_result())
        self.assertFalse(cache_mod.save_result("不是 ScanResult"))

    def test_clear_cache(self):
        self.assertTrue(cache_mod.save_result(self._sample_result()))
        self.assertTrue(cache_mod.clear_cache())
        self.assertIsNone(cache_mod.load_result())
        self.assertTrue(cache_mod.clear_cache())   # 幂等

    def test_profile_roundtrip(self):
        self.assertIsNone(cache_mod.load_profile())
        self.assertTrue(cache_mod.save_profile("张三", "示例大学"))
        self.assertEqual(cache_mod.load_profile(),
                         {"user_name": "张三", "school": "示例大学"})
        self.assertTrue(cache_mod.clear_profile())
        self.assertIsNone(cache_mod.load_profile())
        with open(self.profile_file, "w", encoding="utf-8") as f:
            f.write("not json")
        self.assertIsNone(cache_mod.load_profile())


# ---------------------------------------------------------------- 模型边界

class ModelBoundaryTests(unittest.TestCase):
    """make_uid 与纯展示函数的边界行为（UI 直接依赖）。"""

    def test_make_uid_stable_and_sensitive(self):
        a = make_uid("高等数学", "第一章作业", "11-12 23:59")
        self.assertEqual(a, make_uid("高等数学", "第一章作业", "11-12 23:59"))
        self.assertEqual(len(a), 16)
        self.assertNotEqual(a, make_uid("高等数学", "第二章作业", "11-12 23:59"))
        self.assertNotEqual(a, make_uid("大学英语", "第一章作业", "11-12 23:59"))
        self.assertNotEqual(a, make_uid("高等数学", "第一章作业", ""))
        self.assertTrue(make_uid("", "", ""))

    def test_format_countdown_boundaries(self):
        self.assertEqual(format_countdown(None), "截止未知")
        self.assertEqual(format_countdown(0), "已截止")
        self.assertEqual(format_countdown(-1), "已截止")
        self.assertEqual(format_countdown(59), "00:59")
        self.assertEqual(format_countdown(60), "01:00")
        self.assertEqual(format_countdown(3599), "59:59")
        self.assertEqual(format_countdown(3600), "01:00:00")
        self.assertEqual(format_countdown(3661), "01:01:01")
        self.assertEqual(format_countdown(86400 + 3723), "1天 01:02:03")

    def test_format_overdue(self):
        now = datetime(2026, 11, 8, 12, 0, 0)
        self.assertEqual(format_overdue(None, now), "截止未知")
        self.assertEqual(format_overdue(now - timedelta(days=3, hours=1), now),
                         "已截止 · 超时 3 天")
        self.assertEqual(format_overdue(now - timedelta(hours=2), now),
                         "已截止 · 超时 2 小时")
        self.assertEqual(format_overdue(now - timedelta(seconds=30), now),
                         "已截止 · 超时 1 分钟")

    def test_format_deadline(self):
        self.assertEqual(format_deadline(None), "截止时间未知")
        text = format_deadline(datetime(2026, 11, 12, 23, 59))
        self.assertTrue(text.startswith("11-12 23:59 周"), text)
        self.assertEqual(format_deadline(datetime(2026, 1, 5, 8, 0)),
                         "01-05 08:00 周一")

    def test_format_scanned_at(self):
        self.assertEqual(format_scanned_at(None), "尚未更新")
        today = now_cn().replace(hour=9, minute=5, second=0, microsecond=0)
        self.assertEqual(format_scanned_at(today), "今天 09:05")
        yesterday = today - timedelta(days=1)
        self.assertEqual(format_scanned_at(yesterday), "昨天 09:05")
        old = today - timedelta(days=5)
        self.assertEqual(format_scanned_at(old),
                         f"{old.month:02d}-{old.day:02d} 09:05")


# ---------------------------------------------------------------- 控制器文案工具

class ServiceHelperTests(unittest.TestCase):
    """错误文案与乱码修复（真实登录失败时用户看到的就是这些）。"""

    def test_repair_gbk_mojibake(self):
        garbled = "用户名或密码错误".encode("gbk").decode("latin-1")
        self.assertEqual(service_mod._repair_text(garbled), "用户名或密码错误")
        self.assertEqual(service_mod._repair_text("正常中文"), "正常中文")
        self.assertEqual(service_mod._repair_text(""), "")

    def test_friendly_login_error_fallback(self):
        for msg in ("", "??", "未知的奇怪响应"):
            text = service_mod._friendly_login_error(msg)
            self.assertIn("账号或密码错误", text)
            self.assertIn("验证码", text)
        self.assertIn("验证码", service_mod._friendly_login_error("需要输入验证码"))
        self.assertIn("账号或密码错误",
                      service_mod._friendly_login_error("用户名或密码错误"))
        self.assertIn("网络连接失败",
                      service_mod._friendly_login_error("HTTPSConnectionPool timeout"))

    def test_friendly_scan_error(self):
        self.assertIn("反爬", service_mod._friendly_scan_error("触发 9010 验证码"))
        self.assertIn("网络连接失败",
                      service_mod._friendly_scan_error("Connection reset by peer"))
        self.assertIn("尚未登录", service_mod._friendly_scan_error("未提供凭据"))
        self.assertIn("重新登录", service_mod._friendly_scan_error("登录态失效"))

    def test_short_error(self):
        self.assertIn("9010", service_mod._short_error(RuntimeError("antispider 9010")))
        self.assertIn("网络连接失败",
                      service_mod._short_error(RuntimeError("read timeout")))


# ---------------------------------------------------------------- 真实控制器

class ServiceTests(unittest.TestCase):
    """ChaoxingController 的离线路径 + 假客户端全链路。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="chaoxing_service_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        _patch_data_paths(self, self.tmp)
        self.fake = _FakeClient()
        client_patcher = mock.patch.object(
            service_mod, "ChaoxingClient", new=lambda **kw: self.fake)
        client_patcher.start()
        self.addCleanup(client_patcher.stop)
        # 节流置 0，单测不必真的等 0.8s/0.3s
        for name in ("COURSE_SLEEP", "DETAIL_SLEEP"):
            patcher = mock.patch.object(service_mod, name, 0.0)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _make_controller(self, creds=("13800000000", "secret")):
        patcher = mock.patch.object(cred_mod, "load_credentials", return_value=creds)
        patcher.start()
        self.addCleanup(patcher.stop)
        return service_mod.ChaoxingController()

    # ---------- 扫描 ----------

    def test_scan_success(self):
        controller = self._make_controller()
        progress = []
        result = controller.scan(progress=progress.append)

        self.assertIsInstance(result, ScanResult)
        self.assertFalse(result.need_login)
        self.assertEqual(result.course_count, 2)
        self.assertEqual(len(result.assignments), 2)     # 已完成的不计入
        expected_deadline = service_mod.nearest_datetime_for("07-01 18:51",
                                                             date.today())
        for assignment in result.assignments:
            self.assertEqual(assignment.deadline, expected_deadline)
            self.assertEqual(assignment.deadline_raw, "07-01 18:51")
            self.assertEqual(assignment.status, "待提交")
            self.assertTrue(assignment.url.startswith("https://"))
            self.assertTrue(assignment.uid)
        self.assertEqual(result.errors, [])
        self.assertEqual(result.user_name, "张三")
        self.assertEqual(result.school, "示例大学")
        self.assertIsNotNone(result.scanned_at)
        self.assertGreaterEqual(result.duration_s, 0.0)

        stages = [p.stage for p in progress]
        self.assertIn("courses", stages)
        self.assertIn("homework", stages)
        self.assertIn("done", stages)

        # 结果与资料都已落盘
        cached = cache_mod.load_result()
        self.assertIsNotNone(cached)
        self.assertEqual(len(cached.assignments), 2)
        self.assertIsNotNone(cached.scanned_at)      # 缓存里也要有扫描时间
        self.assertEqual(cache_mod.load_profile()["user_name"], "张三")
        # 扫描后 get_cached 立刻拿到新结果
        self.assertIs(controller.get_cached(), result)

        # 每门课只对「待提交」的一份作业取详情
        detail_calls = [c for c in self.fake.calls
                        if isinstance(c, tuple) and c[0] == "get"]
        self.assertEqual(len(detail_calls), 2)
        self.assertTrue(any(c == "ensure_login" for c in self.fake.calls))
        self.assertIn("fetch_courses", self.fake.calls)

    def test_scan_single_course_error_does_not_abort(self):
        self.fake.fail_courses = ("大学英语（三）",)
        controller = self._make_controller()
        result = controller.scan()
        self.assertEqual(result.errors, ["大学英语（三）"])
        self.assertEqual(len(result.assignments), 1)     # 另一门课照常返回
        self.assertIn("拉取失败", result.message)

    def test_scan_without_credentials_returns_need_login_without_network(self):
        controller = self._make_controller(creds=None)
        result = controller.scan()
        self.assertTrue(result.need_login)
        self.assertIn("登录", result.message)
        self.assertEqual(result.assignments, [])
        self.assertEqual(self.fake.calls, [])            # 完全没碰客户端

    def test_scan_with_cookie_only_login(self):
        """扫码登录后只有 cookie、没有账号密码，scan 也必须继续扫描。"""
        with open(os.path.join(self.tmp, "session_cookies.json"),
                  "w", encoding="utf-8") as f:
            json.dump({"_uid": "1", "_d": "x", "uf": "y"}, f)
        controller = self._make_controller(creds=None)
        result = controller.scan()
        self.assertFalse(result.need_login)
        self.assertEqual(len(result.assignments), 2)
        self.assertIn("ensure_login", self.fake.calls)
        self.assertIn("fetch_courses", self.fake.calls)

    def test_scan_cancelled_before_network(self):
        controller = self._make_controller()
        result = controller.scan(cancelled=lambda: True)
        self.assertIn("取消", result.message)
        self.assertEqual(result.assignments, [])
        self.assertEqual(self.fake.calls, [])

    def test_scan_login_failure_antispider(self):
        self.fake.ensure_ok = False
        self.fake.ensure_msg = "触发反爬 9010 验证码"
        controller = self._make_controller()
        result = controller.scan()
        self.assertTrue(result.need_login)
        self.assertIn("反爬", result.message)

    def test_scan_unexpected_exception_returns_result(self):
        self.fake.fetch_courses = mock.Mock(side_effect=RuntimeError("connection reset"))
        controller = self._make_controller()
        result = controller.scan()
        self.assertIsInstance(result, ScanResult)
        self.assertFalse(result.need_login)
        self.assertIn("扫描失败", result.message)
        self.assertIn("网络连接失败", result.message)

    def test_scan_course_limit(self):
        with mock.patch.object(service_mod, "COURSE_LIMIT", 1):
            controller = self._make_controller()
            result = controller.scan()
        self.assertEqual(result.course_count, 1)
        self.assertEqual(len(result.assignments), 1)
        self.assertIn("仅扫描前", result.message)

    def test_scan_detail_limit_keeps_assignment_with_unknown_deadline(self):
        with mock.patch.object(service_mod, "DETAIL_LIMIT", 1):
            controller = self._make_controller()
            result = controller.scan()
        self.assertEqual(len(result.assignments), 2)     # 超上限的作业仍保留
        self.assertIsNotNone(result.assignments[0].deadline)
        self.assertIsNone(result.assignments[1].deadline)
        self.assertIn("超出详情上限", result.message)

    # ---------- 登录 / 状态 / 退出 ----------

    def test_login_success_saves_credentials_and_profile(self):
        saved = mock.Mock(return_value=True)
        with mock.patch.object(cred_mod, "save_credentials", saved):
            controller = self._make_controller()
            state = controller.login("13800000000", "secret")
        self.assertTrue(state.logged_in)
        self.assertEqual(state.user_name, "张三")
        self.assertEqual(state.school, "示例大学")
        saved.assert_called_once_with("13800000000", "secret")
        self.assertEqual(cache_mod.load_profile()["user_name"], "张三")

    def test_login_empty_input(self):
        controller = self._make_controller()
        state = controller.login("", "")
        self.assertFalse(state.logged_in)
        self.assertIn("请填写", state.message)

    def test_login_failure_mojibake_message(self):
        self.fake.login_ok = False
        self.fake.login_msg = "用户名或密码错误".encode("gbk").decode("latin-1")
        controller = self._make_controller()
        state = controller.login("13800000000", "wrong")
        self.assertFalse(state.logged_in)
        self.assertIn("账号或密码错误", state.message)

    def test_login_failure_unknown_message_has_fallback(self):
        self.fake.login_ok = False
        self.fake.login_msg = "???"
        controller = self._make_controller()
        state = controller.login("13800000000", "wrong")
        self.assertFalse(state.logged_in)
        self.assertIn("账号或密码错误", state.message)
        self.assertIn("验证码", state.message)

    def test_status_is_offline_and_uses_local_files(self):
        controller = self._make_controller(creds=None)
        state = controller.status()
        self.assertFalse(state.logged_in)
        self.assertEqual(state.message, "未登录")
        self.assertEqual(self.fake.calls, [])   # 不联网

        # 有 cookie + 资料缓存 → 已登录（不联网）
        cache_mod.save_profile("李四", "某大学")
        with open(os.path.join(self.tmp, "session_cookies.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"UID": "12345"}, f)
        state = controller.status()
        self.assertTrue(state.logged_in)
        self.assertEqual(state.user_name, "李四")
        self.assertEqual(state.school, "某大学")
        self.assertEqual(self.fake.calls, [])

    def test_logout_clears_local_state(self):
        cookie = os.path.join(self.tmp, "session_cookies.json")
        with open(cookie, "w", encoding="utf-8") as f:
            json.dump({"UID": "12345"}, f)
        clear_cred = mock.Mock(return_value=True)
        clear_profile = mock.Mock(return_value=True)
        with mock.patch.object(cred_mod, "clear_credentials", clear_cred), \
                mock.patch.object(cache_mod, "clear_profile", clear_profile):
            controller = self._make_controller()
            controller.logout()
        clear_cred.assert_called_once()
        clear_profile.assert_called_once()
        self.assertFalse(os.path.exists(cookie))

    # ---------- 缓存 / 设置 ----------

    def test_get_cached_reads_disk(self):
        self.assertIsNone(self._make_controller().get_cached())
        saved = ScanResult(
            assignments=[Assignment(uid="u1", course="高等数学", title="第一章作业")],
            course_count=1, scanned_at=now_cn())
        self.assertTrue(cache_mod.save_result(saved))
        cached = self._make_controller().get_cached()
        self.assertIsNotNone(cached)
        self.assertEqual(cached.assignments[0].title, "第一章作业")

    def test_save_settings_merges_and_syncs_autostart(self):
        autostart_mock = mock.Mock(return_value=True)
        with mock.patch.object(settings_mod, "apply_autostart", autostart_mock):
            controller = self._make_controller()
            merged = controller.save_settings(
                {"refresh_minutes": 15, "autostart": True, "bogus": 1})
        self.assertEqual(merged["refresh_minutes"], 15)
        self.assertTrue(merged["autostart"])
        self.assertNotIn("bogus", merged)
        autostart_mock.assert_called_with(True)
        with open(os.path.join(self.tmp, "settings.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["refresh_minutes"], 15)


if __name__ == "__main__":
    unittest.main(verbosity=2)
