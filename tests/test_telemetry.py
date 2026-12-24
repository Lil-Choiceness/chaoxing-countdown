# -*- coding: utf-8 -*-
"""匿名统计（core/telemetry.py）离线单测：本地 HTTP 接收器，不联网、不污染真实 data/。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import telemetry  # noqa: E402


class _Handler(BaseHTTPRequestHandler):
    received: list = []
    status: int = 200

    def do_POST(self):  # noqa: N802
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length)
            payload = json.loads(body.decode("utf-8"))
        except Exception:
            payload = None
        _Handler.received.append({"path": self.path, "payload": payload,
                                  "ua": self.headers.get("User-Agent", "")})
        self.send_response(_Handler.status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        try:
            self.wfile.write(b'{"ok":true}')
        except Exception:
            pass

    def log_message(self, *args):  # 静默
        pass


class TelemetryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _Handler.received = []
        _Handler.status = 200
        self.tmp = tempfile.mkdtemp(prefix="telemetry_test_")
        self.url = f"http://127.0.0.1:{self.port}/api/telemetry"
        self.env_patch = mock.patch.dict(os.environ, {
            "CHAOXING_TELEMETRY_URL": self.url,
            "CHAOXING_TELEMETRY_DIR": self.tmp,
        })
        self.env_patch.start()
        os.environ.pop("CHAOXING_LANDING_URL", None)
        self.settings = {"telemetry_enabled": True, "demo_mode": False}

    def tearDown(self):
        self.env_patch.stop()
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---------- 同意与开关 ----------
    def test_consent_required_before_sending(self):
        self.assertTrue(telemetry.needs_consent(self.settings))
        result = telemetry.report(self.settings, today="2026-12-24")
        self.assertEqual(result.get("skipped"), "no_consent")
        self.assertEqual(len(_Handler.received), 0)

    def test_set_consent_persists_and_hides_prompt(self):
        telemetry.set_consent(False)
        self.assertFalse(telemetry.needs_consent(self.settings))
        self.assertEqual(telemetry.report(self.settings)["skipped"], "no_consent")
        self.assertEqual(len(_Handler.received), 0)
        telemetry.set_consent(True)
        self.assertFalse(telemetry.needs_consent(self.settings))
        self.assertEqual(telemetry.state().get("consent"), "granted")

    def test_disabled_and_demo_do_not_send(self):
        telemetry.set_consent(True)
        r = telemetry.report({"telemetry_enabled": False, "demo_mode": False})
        self.assertEqual(r.get("skipped"), "disabled")
        r = telemetry.report({"telemetry_enabled": True, "demo_mode": True})
        self.assertEqual(r.get("skipped"), "demo_mode")
        self.assertEqual(len(_Handler.received), 0)

    # ---------- 发送与去重 ----------
    def test_install_and_active_sent_once(self):
        telemetry.set_consent(True)
        r = telemetry.report(self.settings, today="2026-12-24")
        self.assertEqual(r.get("sent"), ["install", "active"])
        self.assertEqual([x["payload"]["event"] for x in _Handler.received], ["install", "active"])
        first = _Handler.received[0]["payload"]
        self.assertEqual(set(first.keys()), {"event", "id", "platform", "v", "ch"})
        self.assertEqual(first["platform"], "windows")
        self.assertEqual(first["ch"], "direct")
        self.assertEqual(len(first["id"]), 32)
        self.assertIn("ChaoxingCountdown/", _Handler.received[0]["ua"])
        self.assertEqual(first["id"], telemetry.state().get("install_id"))

        # 同一天再次启动：不再发送
        r2 = telemetry.report(self.settings, today="2026-12-24")
        self.assertEqual(r2.get("sent"), [])
        self.assertEqual(len(_Handler.received), 2)

        # 次日：只发 active
        r3 = telemetry.report(self.settings, today="2026-12-25")
        self.assertEqual(r3.get("sent"), ["active"])
        self.assertEqual([x["payload"]["event"] for x in _Handler.received], ["install", "active", "active"])
        self.assertEqual(telemetry.state().get("last_active_date"), "2026-12-25")

    def test_install_failure_retried_and_active_waits(self):
        telemetry.set_consent(True)
        with mock.patch.dict(os.environ, {"CHAOXING_TELEMETRY_URL": "http://127.0.0.1:1/api/telemetry"}):
            r = telemetry.report(self.settings, today="2026-12-24")
        self.assertEqual(r.get("error"), "install_failed")
        st = telemetry.state()
        self.assertFalse(st.get("install_reported"))
        self.assertEqual(st.get("last_active_date", ""), "")
        # 恢复服务后：补发 install + active
        r = telemetry.report(self.settings, today="2026-12-24")
        self.assertEqual(r.get("sent"), ["install", "active"])
        self.assertEqual([x["payload"]["event"] for x in _Handler.received], ["install", "active"])

    def test_http_error_status_is_failure(self):
        telemetry.set_consent(True)
        _Handler.status = 500
        r = telemetry.report(self.settings, today="2026-12-24")
        self.assertEqual(r.get("error"), "install_failed")
        self.assertFalse(telemetry.state().get("install_reported"))

    # ---------- 配置 ----------
    def test_endpoint_from_landing_url(self):
        with mock.patch.dict(os.environ, {"CHAOXING_TELEMETRY_URL": "",
                                          "CHAOXING_LANDING_URL": "https://demo.edgeone.site"}):
            self.assertEqual(telemetry.endpoint(), "https://demo.edgeone.site/api/telemetry")
            self.assertEqual(telemetry.privacy_url(), "https://demo.edgeone.site/privacy.html")

    def test_placeholder_endpoint_disabled(self):
        with mock.patch.dict(os.environ, {
            "CHAOXING_TELEMETRY_URL": "",
            "CHAOXING_LANDING_URL": "",
        }), mock.patch.object(telemetry, "_read_config", return_value={}):
            # 未配置（或占位符/空配置）→ 不开启统计、不弹同意
            self.assertEqual(telemetry.endpoint(), "")
            self.assertFalse(telemetry.needs_consent(self.settings))
            self.assertEqual(telemetry.report(self.settings)["skipped"], "no_endpoint")

    def test_check_report_does_not_send(self):
        telemetry.set_consent(True)
        os.environ.pop("CHAOXING_TELEMETRY_URL", None)
        with mock.patch.object(telemetry, "endpoint", return_value=self.url):
            info = telemetry.check_report(self.settings)
        self.assertTrue(info["configured"])
        self.assertEqual(info["consent"], "granted")
        self.assertTrue(info["install_id_present"])
        self.assertEqual(len(_Handler.received), 0)

    def test_report_async_does_not_raise(self):
        telemetry.set_consent(True)
        telemetry.report_async(self.settings, today="2026-12-24")
        import time
        for _ in range(50):
            if len(_Handler.received) >= 2:
                break
            time.sleep(0.05)
        self.assertGreaterEqual(len(_Handler.received), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
