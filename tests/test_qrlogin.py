# -*- coding: utf-8 -*-
"""扫码登录单测（stdlib unittest，不联网）：解析纯函数 + QRLoginSession + service 扩展。

运行：
    D:\\chaoxing\\.venv\\Scripts\\python.exe -m unittest tests.test_qrlogin -v
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from requests.cookies import RequestsCookieJar

from core import cache as cache_mod
from core import credentials as cred_mod
from core import qrlogin as qr_mod
from core import service as service_mod
from core import settings as settings_mod
from core.models import (
    QR_CANCELLED,
    QR_CONFIRMED,
    QR_ERROR,
    QR_EXPIRED,
    QR_SCANNED,
    QR_WAITING,
    LoginState,
    QrCode,
    QrStatus,
)


# ---------------------------------------------------------------- 假 HTTP 层

class _FakeResponse:
    def __init__(self, text: str = "", content: bytes = b"",
                 status_code: int = 200, url: str = "", payload=None):
        self.text = text
        self.content = content
        self.status_code = status_code
        self.url = url
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("响应不是 JSON")
        return self._payload


class _FakeSession:
    """按 URL 路由返回预设响应，并记录请求；handler 可以是响应或异常。"""

    def __init__(self, routes: dict):
        self.routes = routes
        self.calls: list = []
        self.closed = False
        self.cookies = RequestsCookieJar()

    def _respond(self, method: str, url: str, params=None, data=None):
        self.calls.append((method, url, dict(params or {}), dict(data or {})))
        handler = self.routes.get(url)
        if handler is None:
            raise AssertionError("测试未预期的请求：" + url)
        if isinstance(handler, Exception):
            raise handler
        return handler

    def get(self, url, timeout=None, params=None, **_kw):
        return self._respond("GET", url, params=params)

    def post(self, url, timeout=None, data=None, **_kw):
        return self._respond("POST", url, data=data)

    def close(self):
        self.closed = True


class _FakeAuth:
    def __init__(self, ok: bool, msg: str = ""):
        self.ok = ok
        self.msg = msg


# 合法 PNG 图片头（270×270），够 image_size/_looks_like_image 识别
PNG_270 = (b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR"
           + (270).to_bytes(4, "big") + (270).to_bytes(4, "big")
           + b"\x08\x06\x00\x00\x00" + b"\x00" * 32)


def _login_html(uuid: str = "uuid-abc123", enc: str = "enc-XYZ") -> str:
    return (
        "<html><head></head><body>"
        f'<input type="hidden" id="uuid" value="{uuid}"/>'
        f'<input type="hidden" id="enc" value="{enc}"/>'
        '<input type="hidden" id="doubleFactorLogin" value="0"/>'
        '<input type="hidden" id="forbidotherlogin" value="0"/>'
        f'<img class="qr-img" src="/createqr?uuid={uuid}&amp;fid=-1">'
        "</body></html>"
    )


# ---------------------------------------------------------------- 解析纯函数

class ParseQrPageTests(unittest.TestCase):
    def test_normal_page(self):
        data = qr_mod.parse_qr_page(_login_html())
        self.assertEqual(data["uuid"], "uuid-abc123")
        self.assertEqual(data["enc"], "enc-XYZ")
        self.assertEqual(data["double_factor_login"], "0")
        self.assertEqual(data["forbid_other_login"], "0")
        self.assertIn("uuid-abc123", data["qr_src"])

    def test_single_quotes_and_reversed_attribute_order(self):
        html = ("<div>"
                "<input value='U1' id='uuid' type='hidden'>"
                "<input id='enc' value='E1'>"
                "<input id='doubleFactorLogin' value='1'>"
                "<input id='forbidotherlogin' value='1'>"
                "</div>")
        data = qr_mod.parse_qr_page(html)
        self.assertEqual(data["uuid"], "U1")
        self.assertEqual(data["enc"], "E1")
        self.assertEqual(data["double_factor_login"], "1")
        self.assertEqual(data["forbid_other_login"], "1")

    def test_missing_fields_are_tolerated(self):
        data = qr_mod.parse_qr_page("<html><body>页面结构变了</body></html>")
        self.assertEqual(data["uuid"], "")
        self.assertEqual(data["enc"], "")
        self.assertEqual(data["double_factor_login"], "0")
        self.assertEqual(data["forbid_other_login"], "0")
        self.assertEqual(data["qr_src"], "")
        self.assertEqual(qr_mod.parse_qr_page("")["uuid"], "")

    def test_uuid_falls_back_to_qr_image_src(self):
        html = ('<img src="https://passport2.chaoxing.com/createqr'
                '?uuid=from-img&fid=-1">')
        data = qr_mod.parse_qr_page(html)
        self.assertEqual(data["uuid"], "from-img")
        self.assertEqual(data["enc"], "")


class ParseQrStatusTests(unittest.TestCase):
    def test_status_true_is_confirmed(self):
        for payload in ({"status": True, "type": "3"},
                        {"status": "true", "type": 3},
                        {"status": 1}):
            status = qr_mod.parse_qr_status(payload)
            self.assertEqual(status.state, QR_CONFIRMED, payload)

    def test_two_factor_login_is_error(self):
        status = qr_mod.parse_qr_status(
            {"status": True, "containTwoFactorLogin": True})
        self.assertEqual(status.state, QR_ERROR)
        self.assertIn("二次验证", status.message)

    def test_scanned_type_4(self):
        status = qr_mod.parse_qr_status(
            {"status": False, "type": "4", "nickname": "小明"})
        self.assertEqual(status.state, QR_SCANNED)
        self.assertEqual(status.nickname, "小明")
        self.assertIn("小明", status.message)
        self.assertIn("确认", status.message)

    def test_type_may_be_int(self):
        status = qr_mod.parse_qr_status({"status": False, "type": 4})
        self.assertEqual(status.state, QR_SCANNED)

    def test_expired_type_2(self):
        status = qr_mod.parse_qr_status({"type": "2", "mes": "二维码已失效"})
        self.assertEqual(status.state, QR_EXPIRED)

    def test_cancelled_type_6(self):
        self.assertEqual(qr_mod.parse_qr_status({"type": "6"}).state,
                         QR_CANCELLED)

    def test_error_type_7_uses_mes(self):
        status = qr_mod.parse_qr_status({"type": "7", "mes": "系统繁忙"})
        self.assertEqual(status.state, QR_ERROR)
        self.assertIn("系统繁忙", status.message)

    def test_error_mojibake_is_repaired(self):
        garbled = "系统繁忙".encode("gbk").decode("latin-1")
        status = qr_mod.parse_qr_status({"type": "7", "mes": garbled})
        self.assertIn("系统繁忙", status.message)

    def test_waiting_types(self):
        for payload in ({"type": "3", "mes": "未登录"},
                        {"type": "3", "status": False},
                        {"type": "9"}):
            self.assertEqual(qr_mod.parse_qr_status(payload).state, QR_WAITING)

    def test_invalid_payloads(self):
        for payload in (None, [], "oops", 123):
            self.assertEqual(qr_mod.parse_qr_status(payload).state, QR_ERROR)
        self.assertEqual(qr_mod.parse_qr_status({}).state, QR_ERROR)


class ImageSizeTests(unittest.TestCase):
    def test_png_size(self):
        self.assertEqual(qr_mod.image_size(PNG_270), (270, 270))

    def test_non_png(self):
        self.assertIsNone(qr_mod.image_size(b""))
        self.assertIsNone(qr_mod.image_size(b"\xff\xd8\xff\xe0jpeg-data"))
        self.assertIsNone(qr_mod.image_size("<html>error</html>"))


# ---------------------------------------------------------------- 扫码会话

class _SessionTestBase(unittest.TestCase):
    def make_session(self, routes: dict) -> qr_mod.QRLoginSession:
        session = qr_mod.QRLoginSession()
        session.session = _FakeSession(routes)
        return session

    @staticmethod
    def ok_routes(**extra) -> dict:
        routes = {
            qr_mod.URL_LOGIN_PAGE: _FakeResponse(text=_login_html()),
            qr_mod.URL_CREATE_QR: _FakeResponse(content=PNG_270),
        }
        routes.update(extra)
        return routes


class SessionStartTests(_SessionTestBase):
    def test_start_success(self):
        session = self.make_session(self.ok_routes())
        code = session.start()

        self.assertEqual(code.error, "")
        self.assertEqual(code.uuid, "uuid-abc123")
        self.assertEqual(code.enc, "enc-XYZ")
        self.assertEqual(code.image_png, PNG_270)
        self.assertEqual(code.expires_in, qr_mod.EXPIRE_SECONDS)
        self.assertEqual(qr_mod.image_size(code.image_png), (270, 270))
        self.assertEqual(session.uuid, "uuid-abc123")
        self.assertGreater(session._created_at, 0.0)

        calls = session.session.calls
        self.assertEqual(calls[0][1], qr_mod.URL_LOGIN_PAGE)
        self.assertEqual(calls[0][2].get("newversion"), "true")
        self.assertEqual(calls[0][2].get("refer"), qr_mod.LOGIN_REFER)
        self.assertEqual(calls[1][1], qr_mod.URL_CREATE_QR)
        self.assertEqual(calls[1][2].get("uuid"), "uuid-abc123")
        self.assertEqual(calls[1][2].get("fid"), "-1")

    def test_start_missing_hidden_fields(self):
        session = self.make_session({
            qr_mod.URL_LOGIN_PAGE: _FakeResponse(text="<html>没有二维码</html>"),
        })
        code = session.start()
        self.assertIsInstance(code, QrCode)
        self.assertIn("登录页解析失败", code.error)
        self.assertEqual(code.image_png, b"")

    def test_start_network_error_is_humanized(self):
        session = self.make_session({
            qr_mod.URL_LOGIN_PAGE: RuntimeError("Connection reset by peer"),
        })
        code = session.start()
        self.assertIn("网络连接失败", code.error)

    def test_start_image_not_an_image(self):
        session = self.make_session({
            qr_mod.URL_LOGIN_PAGE: _FakeResponse(text=_login_html()),
            qr_mod.URL_CREATE_QR: _FakeResponse(content=b"<html>502</html>"),
        })
        code = session.start()
        self.assertTrue(code.error)
        self.assertIn("二维码图片", code.error)
        self.assertEqual(code.image_png, b"")

    def test_start_image_http_error(self):
        session = self.make_session({
            qr_mod.URL_LOGIN_PAGE: _FakeResponse(text=_login_html()),
            qr_mod.URL_CREATE_QR: _FakeResponse(content=PNG_270, status_code=500),
        })
        self.assertIn("二维码图片", session.start().error)


class SessionPollTests(_SessionTestBase):
    def _started(self, payload) -> qr_mod.QRLoginSession:
        session = self.make_session(self.ok_routes(
            **{qr_mod.URL_AUTH_STATUS: _FakeResponse(payload=payload)}))
        self.assertEqual(session.start().error, "")
        return session

    def test_poll_waiting_scanned_confirmed(self):
        cases = [
            ({"status": False, "type": "3", "mes": "未登录"}, QR_WAITING),
            ({"status": False, "type": "4", "nickname": "小明"}, QR_SCANNED),
            ({"status": True, "type": "3"}, QR_CONFIRMED),
        ]
        for payload, expected in cases:
            session = self._started(payload)
            status = session.poll()
            self.assertIsInstance(status, QrStatus)
            self.assertEqual(status.state, expected, payload)

    def test_poll_posts_form_fields(self):
        session = self._started({"status": False, "type": "3"})
        session.poll()
        method, url, _params, data = session.session.calls[-1]
        self.assertEqual(method, "POST")
        self.assertEqual(url, qr_mod.URL_AUTH_STATUS)
        self.assertEqual(data["uuid"], "uuid-abc123")
        self.assertEqual(data["enc"], "enc-XYZ")
        self.assertEqual(data["doubleFactorLogin"], "0")
        self.assertEqual(data["forbidotherlogin"], "0")

    def test_poll_before_start_is_error(self):
        session = self.make_session({})
        status = session.poll()
        self.assertEqual(status.state, QR_ERROR)
        self.assertIn("二维码", status.message)

    def test_poll_local_expiry_skips_network(self):
        session = self._started({"status": False, "type": "3"})
        calls_before = len(session.session.calls)
        session._created_at = time.monotonic() - qr_mod.EXPIRE_SECONDS - 1
        status = session.poll()
        self.assertEqual(status.state, QR_EXPIRED)
        self.assertEqual(len(session.session.calls), calls_before)   # 没发请求

    def test_poll_invalid_json(self):
        session = self._started({"status": False, "type": "3"})
        session.session.routes[qr_mod.URL_AUTH_STATUS] = _FakeResponse(
            text="<html>not json</html>")
        status = session.poll()
        self.assertEqual(status.state, QR_ERROR)
        self.assertIn("查询失败", status.message)

    def test_poll_network_error(self):
        session = self._started({"status": False, "type": "3"})
        session.session.routes[qr_mod.URL_AUTH_STATUS] = RuntimeError("timed out")
        status = session.poll()
        self.assertEqual(status.state, QR_ERROR)
        self.assertIn("网络连接失败", status.message)


class SessionRefreshCancelTests(_SessionTestBase):
    def test_refresh_gets_new_uuid_and_image(self):
        session = self.make_session(self.ok_routes(
            **{qr_mod.URL_REFRESH_QR: _FakeResponse(payload={
                "uuid": "uuid-new", "enc": "enc-new"})}))
        self.assertEqual(session.start().error, "")
        old_uuid = session.uuid
        code = session.refresh()
        self.assertEqual(code.error, "")
        self.assertEqual(code.uuid, "uuid-new")
        self.assertEqual(code.enc, "enc-new")
        self.assertNotEqual(code.uuid, old_uuid)
        self.assertEqual(qr_mod.image_size(code.image_png), (270, 270))
        self.assertEqual(session.session.calls[-2][1], qr_mod.URL_REFRESH_QR)

    def test_refresh_falls_back_to_start(self):
        session = self.make_session(self.ok_routes(
            **{qr_mod.URL_REFRESH_QR: _FakeResponse(payload={})}))
        self.assertEqual(session.start().error, "")
        code = session.refresh()   # 刷新接口没给 uuid/enc → 退回完整重新拉取
        self.assertEqual(code.error, "")
        self.assertEqual(code.uuid, "uuid-abc123")
        self.assertEqual(qr_mod.image_size(code.image_png), (270, 270))

    def test_refresh_without_start_does_full_start(self):
        session = self.make_session(self.ok_routes())
        code = session.refresh()
        self.assertEqual(code.uuid, "uuid-abc123")

    def test_cancel_clears_state_and_closes_session(self):
        session = self.make_session(self.ok_routes())
        session.start()
        fake_session = session.session
        session.cancel()
        self.assertTrue(fake_session.closed)
        self.assertEqual(session.uuid, "")
        self.assertEqual(session.enc, "")
        self.assertEqual(session.poll().state, QR_ERROR)

    def test_cookies_dict(self):
        session = self.make_session(self.ok_routes())
        session.session.cookies.set("UID", "42")
        session.session.cookies.set("_uid", "42")
        self.assertEqual(session.cookies_dict(), {"UID": "42", "_uid": "42"})


class SessionFinalizeTests(_SessionTestBase):
    def test_finalize_success(self):
        session = self.make_session(self.ok_routes(
            **{qr_mod.URL_BASE: _FakeResponse(
                text="<html>学习通首页</html>", url=qr_mod.URL_BASE)}))
        self.assertEqual(session.finalize(), (True, ""))

    def test_finalize_redirected_to_login(self):
        session = self.make_session(self.ok_routes(
            **{qr_mod.URL_BASE: _FakeResponse(
                text="<html>用户登录</html>",
                url="https://passport2.chaoxing.com/login?fid=")}))
        ok, message = session.finalize()
        self.assertFalse(ok)
        self.assertIn("未完成", message)

    def test_finalize_network_error(self):
        session = self.make_session(self.ok_routes(
            **{qr_mod.URL_BASE: RuntimeError("proxy error")}))
        ok, message = session.finalize()
        self.assertFalse(ok)
        self.assertIn("网络连接失败", message)


# ---------------------------------------------------------------- controller 扩展

class _FakeQrSession:
    """可编排的假扫码会话。"""

    def __init__(self, start_code=None, poll_status=None, refresh_code=None,
                 finalize_result=(True, ""), cookies=None):
        self.start_code = start_code or QrCode(
            uuid="u1", enc="e1", image_png=PNG_270, expires_in=150)
        self.poll_status = poll_status or QrStatus(QR_WAITING, "等待扫码")
        self.refresh_code = refresh_code or QrCode(
            uuid="u2", enc="e2", image_png=PNG_270, expires_in=150)
        self.finalize_result = finalize_result
        self.cookies = cookies or {}
        self.cancelled = False

    def start(self):
        return self.start_code

    def poll(self):
        return self.poll_status

    def refresh(self):
        return self.refresh_code

    def finalize(self):
        return self.finalize_result

    def cookies_dict(self):
        return dict(self.cookies)

    def cancel(self):
        self.cancelled = True


class _FakeVendorClient:
    """假 vendor 客户端：只覆盖扫码登录后探测用到的接口。"""

    ensure_ok = True
    profile = {"name": "扫码同学", "school": "示例大学"}
    instances: list = []

    def __init__(self, config_dir=None, phone=None, password=None, **_kw):
        self.config_dir = config_dir
        self.phone = phone
        self.password = password
        self.calls: list = []
        _FakeVendorClient.instances.append(self)

    def ensure_login(self, force=False):
        self.calls.append("ensure_login")
        return _FakeAuth(self.ensure_ok, "cookie 有效")

    def fetch_profile(self):
        self.calls.append("fetch_profile")
        return dict(self.profile)


class ServiceQrTests(unittest.TestCase):
    """ChaoxingController 的扫码登录扩展（全程假会话/假客户端，不联网）。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="chaoxing_qr_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for patcher in (
            mock.patch.object(settings_mod, "DATA_DIR", self.tmp),
            mock.patch.object(settings_mod, "SETTINGS_FILE",
                              os.path.join(self.tmp, "settings.json")),
            mock.patch.object(cache_mod, "CACHE_FILE",
                              os.path.join(self.tmp, "scan_cache.json")),
            mock.patch.object(cache_mod, "PROFILE_FILE",
                              os.path.join(self.tmp, "profile.json")),
            mock.patch.object(cred_mod, "CREDENTIALS_FILE",
                              os.path.join(self.tmp, "credentials.bin")),
            mock.patch.object(settings_mod, "apply_autostart", return_value=True),
            mock.patch.object(settings_mod, "is_autostart_enabled", return_value=False),
            mock.patch.object(service_mod, "ChaoxingClient",
                              new=lambda **kw: _FakeVendorClient(**kw)),
            mock.patch.object(cred_mod, "load_credentials", return_value=None),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        _FakeVendorClient.ensure_ok = True
        _FakeVendorClient.instances = []

    def _controller(self) -> service_mod.ChaoxingController:
        return service_mod.ChaoxingController()

    def _cookie_path(self) -> str:
        return os.path.join(self.tmp, "session_cookies.json")

    # ---------- start / refresh / cancel ----------

    def test_qr_start_returns_code(self):
        fake = _FakeQrSession()
        with mock.patch.object(qr_mod, "QRLoginSession", new=lambda **kw: fake):
            controller = self._controller()
            code = controller.qr_login_start()
        self.assertEqual(code.uuid, "u1")
        self.assertEqual(code.enc, "e1")
        self.assertEqual(qr_mod.image_size(code.image_png), (270, 270))
        self.assertIs(controller._qr_session, fake)

    def test_qr_start_failure_returns_human_error(self):
        def boom(**_kw):
            raise RuntimeError("Connection reset by peer")
        with mock.patch.object(qr_mod, "QRLoginSession", new=boom):
            controller = self._controller()
            code = controller.qr_login_start()
        self.assertTrue(code.error)
        self.assertIn("网络连接失败", code.error)
        self.assertIsNone(controller._qr_session)

    def test_qr_refresh_without_session_starts(self):
        fake = _FakeQrSession()
        with mock.patch.object(qr_mod, "QRLoginSession", new=lambda **kw: fake):
            controller = self._controller()
            code = controller.qr_login_refresh()
        self.assertEqual(code.uuid, "u1")

    def test_qr_cancel_releases_session(self):
        controller = self._controller()
        fake = _FakeQrSession()
        controller._qr_session = fake
        controller.qr_login_cancel()
        self.assertTrue(fake.cancelled)
        self.assertIsNone(controller._qr_session)

    def test_logout_cancels_pending_qr_session(self):
        controller = self._controller()
        fake = _FakeQrSession()
        controller._qr_session = fake
        controller.logout()
        self.assertTrue(fake.cancelled)

    # ---------- poll ----------

    def test_qr_poll_without_session_is_error(self):
        controller = self._controller()
        status = controller.qr_login_poll()
        self.assertEqual(status.state, QR_ERROR)
        self.assertIn("二维码", status.message)

    def test_qr_poll_waiting_passthrough(self):
        controller = self._controller()
        controller._qr_session = _FakeQrSession(
            poll_status=QrStatus(QR_WAITING, "请用学习通 App 扫码"))
        status = controller.qr_login_poll()
        self.assertEqual(status.state, QR_WAITING)
        self.assertFalse(os.path.exists(self._cookie_path()))

    def test_qr_poll_confirmed_saves_cookie_and_profiles(self):
        controller = self._controller()
        fake = _FakeQrSession(
            poll_status=QrStatus(QR_CONFIRMED, "登录成功", nickname="扫码同学"),
            cookies={"UID": "42", "_uid": "42"})
        controller._qr_session = fake
        clear_creds = mock.Mock(return_value=True)
        with mock.patch.object(cred_mod, "clear_credentials", clear_creds):
            status = controller.qr_login_poll()

        self.assertEqual(status.state, QR_CONFIRMED)
        self.assertIsNotNone(status.login_state)
        self.assertTrue(status.login_state.logged_in)
        self.assertEqual(status.login_state.user_name, "扫码同学")
        self.assertEqual(status.login_state.school, "示例大学")
        # cookie 落盘为 {name: value}
        with open(self._cookie_path(), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"UID": "42", "_uid": "42"})
        clear_creds.assert_called_once()      # 切到 cookie 登录模式
        self.assertTrue(fake.cancelled)       # 临时会话已释放
        self.assertIsNone(controller._qr_session)
        # 本地 status 立即显示已登录
        self.assertTrue(controller.status().logged_in)
        self.assertEqual(cache_mod.load_profile()["user_name"], "扫码同学")

    def test_qr_poll_probe_failure_keeps_cookie_and_returns_error(self):
        controller = self._controller()
        fake = _FakeQrSession(
            poll_status=QrStatus(QR_CONFIRMED, "登录成功", nickname="扫码同学"),
            cookies={"UID": "42"})
        controller._qr_session = fake
        _FakeVendorClient.ensure_ok = False
        with mock.patch.object(cred_mod, "clear_credentials", mock.Mock(return_value=True)):
            status = controller.qr_login_poll()
        self.assertEqual(status.state, QR_ERROR)
        self.assertIn("校验失败", status.message)
        # 校验失败时保留已保存的登录信息，方便用户稍后刷新重试（不再直接删除）
        self.assertTrue(os.path.exists(self._cookie_path()))

    def test_qr_poll_finalize_failure_returns_error(self):
        controller = self._controller()
        controller._qr_session = _FakeQrSession(
            poll_status=QrStatus(QR_CONFIRMED, "登录成功", nickname="扫码同学"),
            finalize_result=(False, "扫码登录未完成（仍跳转登录页），请重试"),
            cookies={"UID": "42"})
        status = controller.qr_login_poll()
        self.assertEqual(status.state, QR_ERROR)
        self.assertIn("未完成", status.message)
        self.assertFalse(os.path.exists(self._cookie_path()))

    def test_qr_poll_no_cookies_returns_error(self):
        controller = self._controller()
        controller._qr_session = _FakeQrSession(
            poll_status=QrStatus(QR_CONFIRMED, "登录成功"),
            cookies={})
        status = controller.qr_login_poll()
        self.assertEqual(status.state, QR_ERROR)
        self.assertIn("登录信息", status.message)


if __name__ == "__main__":
    unittest.main(verbosity=2)
