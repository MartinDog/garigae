"""관리 서버 시험. 실제로 포트를 열고 요청을 보낸다."""

import base64
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from garigae import cli, server  # noqa: E402

REPORT = {
    "account": "kim",
    "site": "chatgpt.com",
    "time": "2026-12-30T09:00:00.000Z",
    "findings": [
        {"category": "PHONE", "value": "010-****-5678"},
        {"category": "EMAIL", "value": "k***@example.com"},
    ],
}
# 시스템에 설정된 프록시를 거치지 않는다.
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Parse(unittest.TestCase):
    def test_accepts_extension_report(self):
        account, site, findings = server.parse_report(json.dumps(REPORT).encode())
        self.assertEqual((account, site), ("kim", "chatgpt.com"))
        self.assertEqual(findings, [("PHONE", "010-****-5678"), ("EMAIL", "k***@example.com")])

    def test_rejects_malformed(self):
        bad = [
            b"not json", b"[]", b"{}", b'{"findings": []}', b'{"findings": ["x"]}',
            b'{"findings": [{"category": "<b>", "value": "x"}]}',
            b'{"findings": [{"category": "EMAIL", "value": 1}]}',
            b'{"account": 1, "findings": [{"category": "EMAIL", "value": "x"}]}',
            json.dumps({"findings": [{"category": "EMAIL", "value": "x"}] * 201}).encode(),
            b"\xff\xfe",
        ]
        for body in bad:
            with self.subTest(body[:40]):
                with self.assertRaises(ValueError):
                    server.parse_report(body)

    def test_trims_long_and_control_characters(self):
        body = {"account": "kim\n\x00" + "a" * 500, "findings": [{"category": "EMAIL", "value": "v" * 500}]}
        account, site, findings = server.parse_report(json.dumps(body).encode())
        self.assertEqual(len(account), 100)
        self.assertNotIn("\n", account)
        self.assertEqual(site, "")
        self.assertEqual(len(findings[0][1]), 100)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = server.Store(Path(self.dir.name) / "reports.db", keep_days=90)
        self.addCleanup(self.store.close)
        self.now = datetime(2026, 12, 30, 15, 0)

    def add(self, account, site, findings, days_ago=0):
        self.store.add(account, site, "10.0.0.1", findings, now=self.now.timestamp() - days_ago * 86400)

    def test_summary(self):
        self.add("kim", "chatgpt.com", [("EMAIL", "a"), ("PHONE", "b")])
        self.add("kim", "claude.ai", [("EMAIL", "c")], days_ago=1)
        self.add("lee", "chatgpt.com", [("RRN", "d")], days_ago=2)
        self.add("lee", "chatgpt.com", [("RRN", "old")], days_ago=10)

        s = self.store.summary(7, {}, now=self.now)
        self.assertEqual(s["totals"], {"findings": 4, "events": 3, "accounts": 2})
        self.assertEqual(len(s["daily"]), 7)
        self.assertEqual([d["count"] for d in s["daily"]], [0, 0, 0, 0, 1, 1, 2])
        self.assertEqual(s["daily"][-1]["day"], "2026-12-30")
        self.assertEqual(s["categories"][0], {"name": "EMAIL", "count": 2})
        self.assertEqual(s["accounts"][0], {"name": "kim", "count": 3})
        self.assertEqual(s["recent"][0]["time"], "2026-12-30 15:00")
        self.assertEqual(self.store.summary(30, {}, now=self.now)["totals"]["findings"], 5)

    def test_filters(self):
        self.add("kim", "chatgpt.com", [("EMAIL", "a"), ("PHONE", "b")])
        self.add("lee", "claude.ai", [("EMAIL", "c")])
        s = self.store.summary(7, {"account": "kim", "category": "EMAIL"}, now=self.now)
        self.assertEqual(s["totals"], {"findings": 1, "events": 1, "accounts": 1})
        self.assertEqual([r["value"] for r in s["recent"]], ["a"])
        # 고른 조건의 목록에는 다른 선택지가 남아 있어야 한다.
        self.assertEqual(s["options"]["account"], ["kim", "lee"])
        self.assertEqual(s["options"]["category"], ["EMAIL", "PHONE"])
        self.assertEqual(s["options"]["site"], ["chatgpt.com"])

    def test_filter_value_is_not_sql(self):
        self.add("kim", "chatgpt.com", [("EMAIL", "a")])
        s = self.store.summary(7, {"account": "kim' OR '1'='1"}, now=self.now)
        self.assertEqual(s["totals"]["findings"], 0)

    def test_purge(self):
        self.add("kim", "chatgpt.com", [("EMAIL", "old")], days_ago=91)
        self.add("kim", "chatgpt.com", [("EMAIL", "new")], days_ago=89)
        self.store.purge(self.now.timestamp())
        self.assertEqual([r[4] for r in self.store.rows(0, {})], ["new"])

    def test_keep_forever(self):
        store = server.Store(Path(self.dir.name) / "forever.db", keep_days=0)
        self.addCleanup(store.close)
        store.add("kim", "chatgpt.com", "10.0.0.1", [("EMAIL", "old")], now=time.time() - 1000 * 86400)
        store.purge()
        self.assertEqual(len(store.rows(0, {})), 1)

    @unittest.skipUnless(hasattr(time, "tzset"), "시간대를 바꿀 수 없는 운영체제")
    def test_days_follow_local_time(self):
        old = os.environ.get("TZ")
        os.environ["TZ"] = "Asia/Seoul"
        time.tzset()
        try:
            late = datetime(2026, 12, 29, 23, 30)  # 한국 시간. UTC로는 같은 날 14:30
            early = datetime(2026, 12, 30, 0, 30)  # 한국 시간. UTC로는 전날 15:30
            self.store.add("kim", "chatgpt.com", "10.0.0.1", [("EMAIL", "a")], now=late.timestamp())
            self.store.add("kim", "chatgpt.com", "10.0.0.1", [("EMAIL", "b")], now=early.timestamp())
            s = self.store.summary(2, {}, now=datetime(2026, 12, 30, 9, 0))
            self.assertEqual(s["daily"], [{"day": "2026-12-29", "count": 1}, {"day": "2026-12-30", "count": 1}])
            self.assertEqual(s["recent"][0]["time"], "2026-12-30 00:30")
        finally:
            if old is None:
                del os.environ["TZ"]
            else:
                os.environ["TZ"] = old
            time.tzset()


class Secrets(unittest.TestCase):
    def test_created_once_and_reset(self):
        with tempfile.TemporaryDirectory() as d:
            first, password = server.load_secrets(Path(d))
            self.assertTrue(password)
            again, none = server.load_secrets(Path(d))
            self.assertIsNone(none)
            self.assertEqual(first, again)
            reset, new = server.load_secrets(Path(d), reset_password=True)
            self.assertNotEqual(new, password)
            self.assertEqual(reset["report_key"], first["report_key"])
            saved = (Path(d) / "server.json").read_text("utf-8")
            self.assertNotIn(password, saved)
            self.assertNotIn(new, saved)
            if os.name == "posix":
                self.assertEqual((Path(d) / "server.json").stat().st_mode & 0o777, 0o600)


class Http(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        directory = Path(self.dir.name)
        self.secrets, self.password = server.load_secrets(directory)
        self.store = server.Store(directory / "reports.db")
        self.server = server.Server(("127.0.0.1", 0), self.store, self.secrets)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.store.close)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.report_url = self.base + "/report/" + self.secrets["report_key"]

    def request(self, url, data=None, password=None, method=None):
        req = urllib.request.Request(url, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "text/plain;charset=UTF-8")
        if password is not None:
            req.add_header("Authorization", "Basic " + base64.b64encode(("admin:" + password).encode()).decode())
        try:
            with OPENER.open(req, timeout=5) as res:
                return res.status, res.headers, res.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def report(self, body=REPORT, url=None):
        return self.request(url or self.report_url, json.dumps(body).encode())[0]

    def data(self, query=""):
        status, _, body = self.request(self.base + "/api/data" + query, password=self.password)
        self.assertEqual(status, 200)
        return json.loads(body)

    def test_report_is_stored_and_shown(self):
        self.assertEqual(self.report(), 204)
        d = self.data("?days=7")
        self.assertEqual(d["totals"], {"findings": 2, "events": 1, "accounts": 1})
        self.assertEqual(d["recent"][0]["ip"], "127.0.0.1")
        self.assertEqual({r["value"] for r in d["recent"]}, {"010-****-5678", "k***@example.com"})
        self.assertEqual(d["reportPath"], "/report/" + self.secrets["report_key"])
        self.assertEqual(self.data("?days=7&category=PHONE")["totals"]["findings"], 1)
        self.assertEqual(self.data("?days=abc")["days"], 30)

    def test_report_needs_key(self):
        self.assertEqual(self.report(url=self.base + "/report/wrong"), 404)
        self.assertEqual(self.report(url=self.base + "/report/"), 404)
        self.assertEqual(self.report(url=self.base + "/api/data"), 404)
        self.assertEqual(self.data()["totals"]["findings"], 0)

    def test_report_is_validated(self):
        self.assertEqual(self.report({"findings": []}), 400)
        self.assertEqual(self.request(self.report_url, b"x" * (server.MAX_BODY + 1))[0], 413)
        self.assertEqual(self.data()["totals"]["findings"], 0)

    def test_admin_pages_need_password(self):
        for path in ("/", "/api/data", "/export.csv"):
            with self.subTest(path):
                status, headers, body = self.request(self.base + path)
                self.assertEqual(status, 401)
                self.assertIn("Basic", headers["WWW-Authenticate"])
                self.assertNotIn(self.secrets["report_key"].encode(), body)
                self.assertEqual(self.request(self.base + path, password="wrong")[0], 401)
        # 보고 키로는 현황판을 볼 수 없다.
        self.assertEqual(self.request(self.base + "/", password=self.secrets["report_key"])[0], 401)
        self.assertEqual(self.request(self.base + "/nothing", password=self.password)[0], 404)

    def test_locks_out_after_repeated_failures(self):
        for _ in range(server.MAX_FAILURES):
            self.assertEqual(self.request(self.base + "/", password="wrong")[0], 401)
        self.assertEqual(self.request(self.base + "/", password=self.password)[0], 429)
        # 잠긴 동안에도 보고는 받는다.
        self.assertEqual(self.report(), 204)

    def test_dashboard(self):
        status, headers, body = self.request(self.base + "/", password=self.password)
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertNotIn("{{nonce}}", html)
        csp = headers["Content-Security-Policy"]
        self.assertIn("default-src 'none'", csp)
        nonce = csp.split("script-src 'nonce-")[1].split("'")[0]
        self.assertIn('<script nonce="%s">' % nonce, html)
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertNotIn(self.secrets["report_key"], html)

    def test_report_text_cannot_become_markup(self):
        body = dict(REPORT, account="<img src=x onerror=alert(1)>")
        self.assertEqual(self.report(body), 204)
        html = self.request(self.base + "/", password=self.password)[2].decode("utf-8")
        self.assertNotIn("onerror", html)  # 내역은 JSON으로만 나가고, 화면에는 textContent로 넣는다.
        self.assertEqual(self.data()["accounts"][0]["name"], "<img src=x onerror=alert(1)>")
        self.assertNotIn("innerHTML", html)

    def test_csv(self):
        body = dict(REPORT, account="=cmd()", findings=[{"category": "PHONE", "value": "+82 10-****-5678"}])
        self.report(body)
        self.report()
        status, headers, raw = self.request(self.base + "/export.csv?category=PHONE", password=self.password)
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        lines = raw.decode("utf-8-sig").splitlines()
        self.assertEqual(lines[0], "시각,계정,사이트,종류,값(일부),IP")
        self.assertEqual(len(lines), 3)
        self.assertTrue(any(",'=cmd()," in line and ",'+82 10-****-5678," in line for line in lines))


class Cli(unittest.TestCase):
    def test_serve_help(self):
        with self.assertRaises(SystemExit) as e, open(os.devnull, "w") as null:
            stdout, sys.stdout = sys.stdout, null
            try:
                cli.main(["serve", "--help"])
            finally:
                sys.stdout = stdout
        self.assertEqual(e.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
