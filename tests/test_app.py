"""Unit and integration tests for home-dashboard-demo."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import push_service
import sample_data
import server


class TestSampleData(unittest.TestCase):
    def test_baby_dataset_is_deterministic_and_relative(self):
        ref = datetime(2026, 6, 15, 14, 30, tzinfo=sample_data.ET)
        a = sample_data.generate_baby_dataset(now=ref, seed=42)
        b = sample_data.generate_baby_dataset(now=ref, seed=42)
        self.assertEqual(a["data"], b["data"])
        self.assertEqual(a["baby_name"], "Luna")
        self.assertEqual(a["today"], "2026-06-15")
        self.assertIn("w", a["age_label"])
        # Ensure at least one sleep, bottle, nursing, diaper, and growth row exist
        kinds = {row[1] for row in a["data"]}
        self.assertTrue({"S", "B", "N", "D", "G"}.issubset(kinds))
        # Ensure most recent sleep ended 48 minutes prior to ref
        sleeps = [r for r in a["data"] if r[1] == "S"]
        self.assertEqual(sleeps[-1][2], "2026-06-15T13:42")

    def test_who_curves_monotonic(self):
        curves = sample_data.who_curves()
        for metric in ("weight", "length", "head"):
            rows = curves[metric]
            self.assertGreater(len(rows), 5)
            for row in rows:
                # 3rd < 15th < 50th < 85th < 97th
                self.assertTrue(row[1] < row[2] < row[3] < row[4] < row[5])

    def test_media_generation(self):
        tmp = tempfile.mkdtemp()
        try:
            eps = sample_data.ensure_sample_media(tmp)
            self.assertEqual(len(eps), 3)
            self.assertEqual(eps[0]["title"], "Morning Tech Brief")
            for ep in eps:
                wav_name = os.path.basename(ep["audio"])
                self.assertTrue(os.path.isfile(os.path.join(tmp, wav_name)))
                self.assertTrue(os.path.isfile(os.path.join(tmp, ep["artwork"])))
                self.assertGreater(ep["bytes"], 1000)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestPushService(unittest.TestCase):
    def test_degrades_gracefully_without_env(self):
        svc = push_service.PushService(environ={})
        cfg = svc.config_payload()
        self.assertTrue(cfg["ok"])
        self.assertIn(cfg["mode"], ("ephemeral", "stub"))
        res = svc.set_prefs({"baby_nap_window": False})
        self.assertFalse(res["prefs"]["baby_nap_window"])
        test_res = svc.send_test()
        self.assertTrue(test_res["ok"])


class TestServerRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.state = server.DemoState(media_dir=os.path.join(cls.tmp, "media"), seed=42)
        cls.srv = server.create_server(host="127.0.0.1", port=0, state=cls.state)
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _req(self, path: str, method: str = "GET", body: dict | None = None, headers: dict | None = None):
        hdrs = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
            hdrs["Content-Length"] = str(len(data))
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def test_core_pages_and_health(self):
        code, _, raw = self._req("/")
        self.assertEqual(code, 200)
        self.assertIn(b"Podcasts", raw)

        code, _, raw = self._req("/baby?embed=1")
        self.assertEqual(code, 200)
        self.assertIn(b"Luna", raw)

        code, _, raw = self._req("/healthz")
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(raw)["ok"])

    def test_podcasts_and_byte_range(self):
        code, _, raw = self._req("/api/podcasts")
        self.assertEqual(code, 200)
        eps = json.loads(raw)["episodes"]
        self.assertEqual(len(eps), 3)

        audio_path = eps[0]["audio"]
        code, hdrs, chunk = self._req(audio_path, headers={"Range": "bytes=0-99"})
        self.assertEqual(code, 206)
        self.assertEqual(len(chunk), 100)
        self.assertIn("bytes 0-99/", hdrs.get("Content-Range", ""))

        code, _, rss = self._req("/podcasts/feed.xml")
        self.assertEqual(code, 200)
        self.assertIn(b"<rss", rss)
        self.assertIn(b"Morning Tech Brief", rss)

    def test_share_link_lifecycle(self):
        code, _, raw = self._req("/api/shares", method="POST", body={"slug": "morning-tech-brief", "days": 7})
        self.assertEqual(code, 200)
        share = json.loads(raw)["share"]
        token = share["token"]

        code, _, page = self._req(f"/s/{token}")
        self.assertEqual(code, 200)
        self.assertIn(b"Morning Tech Brief", page)

        code, _, audio = self._req(f"/s/{token}/audio", headers={"Range": "bytes=0-63"})
        self.assertEqual(code, 206)
        self.assertEqual(len(audio), 64)

        code, _, art = self._req(f"/s/{token}/art")
        self.assertEqual(code, 200)
        self.assertTrue(art.startswith(b"\x89PNG"))

        code, _, _ = self._req("/api/shares/revoke", method="POST", body={"token": token})
        self.assertEqual(code, 200)

        code, _, _ = self._req(f"/s/{token}")
        self.assertEqual(code, 404)

    def test_push_prefs_and_links(self):
        code, _, raw = self._req("/api/push/config")
        self.assertEqual(code, 200)
        self.assertEqual(len(json.loads(raw)["types"]), 3)

        code, _, raw = self._req("/api/push/prefs", method="POST", body={"prefs": {"new_podcast": False}})
        self.assertEqual(code, 200)
        self.assertFalse(json.loads(raw)["prefs"]["new_podcast"])

        code, _, raw = self._req("/api/push/test", method="POST", body={})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(raw)["ok"])

        code, _, raw = self._req("/api/links")
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(raw)["ok"])

        # Finance routes should not exist in this demo
        code, _, _ = self._req("/api/portfolio")
        self.assertEqual(code, 404)
        code, _, _ = self._req("/api/rsi")
        self.assertEqual(code, 404)


if __name__ == "__main__":
    unittest.main()
