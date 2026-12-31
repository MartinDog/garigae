"""관리 서버 시험. 실제로 포트를 열고 요청을 보낸다."""

import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request
import zipfile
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
        self.assertEqual(findings, [("PHONE", "010-****-5678", "masked"), ("EMAIL", "k***@example.com", "masked")])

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
        self.store.add(account, site, "10.0.0.1", [(*f, "masked") for f in findings], now=self.now.timestamp() - days_ago * 86400)

    def test_summary(self):
        self.add("kim", "chatgpt.com", [("EMAIL", "a"), ("PHONE", "b")])
        self.add("kim", "claude.ai", [("EMAIL", "c")], days_ago=1)
        self.add("lee", "chatgpt.com", [("RRN", "d")], days_ago=2)
        self.add("lee", "chatgpt.com", [("RRN", "old")], days_ago=10)

        s = self.store.summary(7, {}, now=self.now)
        self.assertEqual(s["totals"], {"findings": 4, "pii": 4, "events": 3, "accounts": 2})
        self.assertEqual(len(s["daily"]), 7)
        self.assertEqual([d["count"] for d in s["daily"]], [0, 0, 0, 0, 1, 1, 2])
        self.assertEqual(s["daily"][-1]["day"], "2026-12-30")
        self.assertEqual(s["categories"][0], {"name": "EMAIL", "count": 2, "pii": 2})
        self.assertEqual(s["accounts"][0], {"name": "kim", "count": 3, "pii": 3})
        self.assertEqual(s["recent"][0]["time"], "2026-12-30 15:00")
        self.assertEqual(self.store.summary(30, {}, now=self.now)["totals"]["findings"], 5)

    def test_filters(self):
        self.add("kim", "chatgpt.com", [("EMAIL", "a"), ("PHONE", "b")])
        self.add("lee", "claude.ai", [("EMAIL", "c")])
        s = self.store.summary(7, {"account": "kim", "category": "EMAIL"}, now=self.now)
        self.assertEqual(s["totals"], {"findings": 1, "pii": 1, "events": 1, "accounts": 1})
        self.assertEqual([r["value"] for r in s["recent"]], ["a"])
        # 고른 조건의 목록에는 다른 선택지가 남아 있어야 한다.
        self.assertEqual(s["options"]["account"], ["kim", "lee"])
        self.assertEqual(s["options"]["category"], ["EMAIL", "PHONE"])
        self.assertEqual(s["options"]["site"], ["chatgpt.com"])

    def test_filter_value_is_not_sql(self):
        self.add("kim", "chatgpt.com", [("EMAIL", "a")])
        s = self.store.summary(7, {"account": "kim' OR '1'='1"}, now=self.now)
        self.assertEqual(s["totals"]["findings"], 0)

    def test_splits_personal_data_from_keys(self):
        self.add("kim", "chatgpt.com", [("EMAIL", "a"), ("AWS_KEY", "b"), ("JWT", "c")])
        s = self.store.summary(7, {}, now=self.now)
        self.assertEqual((s["totals"]["findings"], s["totals"]["pii"]), (3, 1))
        self.assertEqual(s["daily"][-1], {"day": "2026-12-30", "count": 3, "pii": 1})
        self.assertEqual(s["accounts"][0], {"name": "kim", "count": 3, "pii": 1})
        self.assertEqual(self.store.summary(7, {"account": "nobody"}, now=self.now)["totals"]["pii"], 0)

    def test_purge(self):
        self.add("kim", "chatgpt.com", [("EMAIL", "old")], days_ago=91)
        self.add("kim", "chatgpt.com", [("EMAIL", "new")], days_ago=89)
        self.store.purge(self.now.timestamp())
        self.assertEqual([r[4] for r in self.store.rows(0, {})], ["new"])

    def test_keep_forever(self):
        store = server.Store(Path(self.dir.name) / "forever.db", keep_days=0)
        self.addCleanup(store.close)
        store.add("kim", "chatgpt.com", "10.0.0.1", [("EMAIL", "old", "masked")], now=time.time() - 1000 * 86400)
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
            self.store.add("kim", "chatgpt.com", "10.0.0.1", [("EMAIL", "a", "masked")], now=late.timestamp())
            self.store.add("kim", "chatgpt.com", "10.0.0.1", [("EMAIL", "b", "masked")], now=early.timestamp())
            s = self.store.summary(2, {}, now=datetime(2026, 12, 30, 9, 0))
            self.assertEqual([(d["day"], d["count"]) for d in s["daily"]], [("2026-12-29", 1), ("2026-12-30", 1)])
            self.assertEqual(s["recent"][0]["time"], "2026-12-30 00:30")
        finally:
            if old is None:
                del os.environ["TZ"]
            else:
                os.environ["TZ"] = old
            time.tzset()


    def test_old_database_is_upgraded(self):
        path = Path(self.dir.name) / "old.db"
        db = sqlite3.connect(str(path))
        db.execute("CREATE TABLE finding (id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, event TEXT NOT NULL, "
                   "account TEXT NOT NULL, site TEXT NOT NULL, ip TEXT NOT NULL, category TEXT NOT NULL, value TEXT NOT NULL)")
        db.execute("INSERT INTO finding VALUES (1, ?, 'e', 'kim', 'chatgpt.com', 'ip', 'EMAIL', 'k***')", (int(time.time()),))
        db.commit()
        db.close()
        for _ in range(2):  # 다시 열어도 문제없어야 한다
            store = server.Store(path)
            self.assertEqual(store.rows(0, {})[0][-1], "masked")
            store.close()

    def test_monthly(self):
        december = datetime(2026, 12, 1).timestamp()
        self.store.keep_days = 0
        policy = server.clean_policy({"actions": {"PHONE": "block", "EMAIL": "warn"}, "words": ["가온"]})
        self.store.add("kim", "chatgpt.com", "ip", [("PHONE", "a", "masked")], now=december - 1)  # 11월
        self.store.add("kim", "chatgpt.com", "ip", [("PHONE", "a", "masked"), ("NEW_KIND", "b", "masked")], now=december)
        self.store.log_policy(policy, now=december + 86400 * 9)
        self.store.add("lee", "claude.ai", "ip", [("PHONE", "a", "blocked"), ("EMAIL", "b", "kept")],
                       now=december + 86400 * 10)
        self.store.touch("park", now=december + 86400 * 11)  # 접속만 하고 걸린 것은 없다
        self.store.touch("", now=december + 86400 * 11)
        self.store.log_policy(server.clean_policy({}), now=datetime(2027, 1, 1).timestamp())

        m = self.store.monthly("2026-12")
        self.assertEqual(m["accounts"], 3)
        self.assertEqual(m["totals"], {"masked": 2, "kept": 1, "blocked": 1})
        kinds = {c["name"]: c for c in m["categories"]}
        self.assertEqual(kinds["PHONE"], {"name": "PHONE", "action": "block", "counts": {"masked": 1, "kept": 0, "blocked": 1}})
        self.assertEqual(kinds["NEW_KIND"]["counts"]["masked"], 1)  # 모르는 종류도 합계와 맞아야 한다
        self.assertEqual(sum(sum(c["counts"].values()) for c in m["categories"]), sum(m["totals"].values()))
        self.assertEqual(m["sites"], [{"name": "chatgpt.com", "count": 2}, {"name": "claude.ai", "count": 2}])
        self.assertEqual((m["words"], m["policyChanges"], m["oldest"]), (1, ["2026-12-10"], "2026-11-30"))
        self.assertNotIn("lee", json.dumps(m))  # 계정 이름은 넣지 않는다

        before = self.store.monthly("2026-11")
        self.assertEqual((before["accounts"], before["totals"]["masked"], before["words"]), (1, 1, 0))
        self.assertTrue(all(c["action"] == "mask" for c in before["categories"]))
        for bad in ("", "2026-13", "2026-1", "2026-12-01", "x' OR 1"):
            with self.subTest(bad):
                self.assertRaises(ValueError, self.store.monthly, bad)

    def test_active_accounts_are_purged_and_limited(self):
        self.store.touch("old", now=self.now.timestamp() - 92 * 86400)
        with mock.patch.object(server, "MAX_ACCOUNTS", 3):
            for i in range(5):
                self.store.touch("a%d" % i, now=self.now.timestamp())
        self.store.purge(self.now.timestamp())
        self.assertEqual(self.store._query("SELECT account FROM active ORDER BY 1", []), [("a0",), ("a1",), ("a2",)])


class Names(unittest.TestCase):
    def test_same_as_the_extension(self):
        js = (server.extension_dir() / "rules.js").read_text("utf-8")
        block = re.search(r"const NAMES = \{(.*?)\};", js, re.S).group(1)
        self.assertEqual(dict(re.findall(r'(\w+): "(.*?)"', block)), server.NAMES)
        self.assertEqual(list(server.NAMES), server.LABELS)


class Password(unittest.TestCase):
    def test_hash_and_check(self):
        saved = server.hash_password("correct-horse-9")
        self.assertNotIn("correct-horse-9", json.dumps(saved))
        self.assertTrue(server.check_password("correct-horse-9", saved))
        self.assertFalse(server.check_password("correct-horse-8", saved))
        self.assertNotEqual(saved["hash"], server.hash_password("correct-horse-9")["hash"])  # 소금이 다르다

    def test_malformed_saved_value_never_matches(self):
        for saved in (None, "x", {}, {"salt": "zz", "hash": "x"}, {"salt": 1, "hash": 2}):
            with self.subTest(saved):
                self.assertFalse(server.check_password("anything", saved))


class Settings(unittest.TestCase):
    def test_report_key_is_kept(self):
        with tempfile.TemporaryDirectory() as d:
            first = server.load_settings(Path(d))
            self.assertFalse((Path(d) / "server.json").exists())  # 읽기만으로는 저장하지 않는다
            server.save_settings(Path(d), first)
            self.assertEqual(server.load_settings(Path(d)), first)
            if os.name == "posix":
                self.assertEqual((Path(d) / "server.json").stat().st_mode & 0o777, 0o600)

    def test_command_line_values_win(self):
        with tempfile.TemporaryDirectory() as d:
            store = server.Store(Path(d) / "reports.db")
            self.addCleanup(store.close)
            settings = {"report_key": "k", "host": "0.0.0.0", "keep_days": 30}
            app = server.App(Path(d), dict(settings), store)
            self.assertEqual((app.host, app.keep_days, store.keep_days), ("0.0.0.0", 30, 30))
            app = server.App(Path(d), dict(settings), store, host="127.0.0.1", keep_days=7)
            self.assertEqual((app.host, app.keep_days, store.keep_days), ("127.0.0.1", 7, 7))
            self.assertTrue(app.report_url.startswith("http://127.0.0.1:8787/report/"))


PASSWORD = "correct-horse-9"


class Http(unittest.TestCase):
    configured = True

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.directory = Path(self.dir.name)
        settings = server.load_settings(self.directory)
        if self.configured:
            settings["password"] = server.hash_password(PASSWORD)
        self.store = server.Store(self.directory / "reports.db")
        self.addCleanup(self.store.close)
        self.app = server.App(self.directory, settings, self.store, port=0)
        quiet = mock.patch.object(server, "print", create=True)  # 서버의 안내 출력을 숨긴다.
        quiet.start()
        self.addCleanup(quiet.stop)
        self.cookie = None
        self.listen()
        self.report_url = self.base + "/report/" + settings["report_key"]

    def listen(self):
        self.server = server.Server(self.app)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]

    def request(self, path, data=None, json_body=None, cookie=True):
        url = path if path.startswith("http") else self.base + path
        if json_body is not None:
            data = json.dumps(json_body).encode()
        req = urllib.request.Request(url, data=data)
        if data is not None:
            req.add_header("Content-Type", "application/json" if json_body is not None else "text/plain;charset=UTF-8")
        if cookie and self.cookie:
            req.add_header("Cookie", self.cookie)
        try:
            with OPENER.open(req, timeout=5) as res:
                return res.status, res.headers, res.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def login(self, password=PASSWORD):
        status, headers, _ = self.request("/api/login", json_body={"password": password}, cookie=False)
        if status == 200:
            self.cookie = headers["Set-Cookie"].split(";")[0]
        return status

    def report(self, body=REPORT, url=None):
        return self.request(url or self.report_url, json.dumps(body).encode())[0]

    def data(self, query=""):
        status, _, body = self.request("/api/data" + query)
        self.assertEqual(status, 200)
        return json.loads(body)


class Reports(Http):
    def test_report_is_stored_and_shown(self):
        self.assertEqual(self.report(), 204)
        self.login()
        d = self.data("?days=7")
        self.assertEqual(d["totals"], {"findings": 2, "pii": 2, "events": 1, "accounts": 1})
        self.assertEqual(d["recent"][0]["ip"], "127.0.0.1")
        self.assertEqual({r["value"] for r in d["recent"]}, {"010-****-5678", "k***@example.com"})
        self.assertEqual(d["reportUrl"], self.report_url)
        self.assertEqual(self.data("?days=7&category=PHONE")["totals"]["findings"], 1)
        self.assertEqual(self.data("?days=abc")["days"], 30)

    def test_report_needs_key(self):
        self.assertEqual(self.report(url=self.base + "/report/wrong"), 404)
        self.assertEqual(self.report(url=self.base + "/report/"), 404)
        self.assertEqual(self.report(url=self.base + "/api/data"), 404)
        self.login()
        self.assertEqual(self.data()["totals"]["findings"], 0)

    def test_report_is_validated(self):
        self.assertEqual(self.report({"findings": []}), 400)
        self.assertEqual(self.request(self.report_url, b"x" * (server.MAX_BODY + 1))[0], 413)
        self.login()
        self.assertEqual(self.data()["totals"]["findings"], 0)

    def test_csv(self):
        body = dict(REPORT, account="=cmd()", findings=[{"category": "PHONE", "value": "+82 10-****-5678"}])
        self.report(body)
        self.report()
        self.login()
        status, headers, raw = self.request("/export.csv?category=PHONE")
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        lines = raw.decode("utf-8-sig").splitlines()
        self.assertEqual(lines[0], "시각,계정,사이트,종류,값(일부),IP,처리 결과")
        self.assertEqual(len(lines), 3)
        self.assertTrue(any(",'=cmd()," in line and ",'+82 10-****-5678," in line for line in lines))


class Login(Http):
    def test_pages_need_login(self):
        for path, expected in (("/api/data", 401), ("/export.csv", 401)):
            with self.subTest(path):
                status, _, body = self.request(path)
                self.assertEqual(status, expected)
                self.assertNotIn(self.app.settings["report_key"].encode(), body)
        # 로그인하지 않으면 현황판 대신 로그인 화면이 나온다. urllib은 302를 따라간다.
        status, _, body = self.request("/")
        self.assertIn("garigae 로그인", body.decode("utf-8"))
        self.assertEqual(self.request("/nothing")[0], 404)

    def test_login_and_logout(self):
        self.assertEqual(self.login("wrong-password"), 401)
        self.assertEqual(self.login(self.app.settings["report_key"]), 401)  # 보고 키로는 볼 수 없다
        self.assertEqual(self.login(), 200)
        self.assertIn("HttpOnly", self.request("/api/login", json_body={"password": PASSWORD})[1]["Set-Cookie"])
        self.assertIn("garigae 현황판", self.request("/")[2].decode("utf-8"))
        self.assertEqual(self.request("/api/logout", json_body={})[0], 200)
        self.assertEqual(self.request("/api/data")[0], 401)

    def test_forged_cookie(self):
        self.cookie = server.COOKIE + "=made-up"
        self.assertEqual(self.request("/api/data")[0], 401)
        self.cookie = "not a cookie;;;="
        self.assertEqual(self.request("/api/data")[0], 401)

    def test_login_must_be_json(self):
        # 다른 사이트의 폼은 application/json으로 보낼 수 없다.
        status, _, _ = self.request("/api/login", data=json.dumps({"password": PASSWORD}).encode())
        self.assertEqual(status, 415)

    def test_locks_out_after_repeated_failures(self):
        for _ in range(server.MAX_FAILURES):
            self.assertEqual(self.login("wrong-password"), 401)
        self.assertEqual(self.login(), 429)
        self.assertEqual(self.report(), 204)  # 잠긴 동안에도 보고는 받는다.

    def test_dashboard_page(self):
        self.login()
        status, headers, body = self.request("/")
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertNotIn("{{", html)
        csp = headers["Content-Security-Policy"]
        self.assertIn("default-src 'none'", csp)
        nonce = csp.split("script-src 'nonce-")[1].split("'")[0]
        self.assertIn('<script nonce="%s">' % nonce, html)
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertNotIn(self.app.settings["report_key"], html)

    def test_report_text_cannot_become_markup(self):
        self.assertEqual(self.report(dict(REPORT, account="<img src=x onerror=alert(1)>")), 204)
        self.login()
        html = self.request("/")[2].decode("utf-8")
        self.assertNotIn("onerror", html)  # 내역은 JSON으로만 나가고, 화면에는 textContent로 넣는다.
        self.assertEqual(self.data()["accounts"][0]["name"], "<img src=x onerror=alert(1)>")
        for page in ("dashboard.html", "setup.html", "login.html"):
            self.assertNotIn("innerHTML", (server.PAGES / page).read_text("utf-8"))


class Setup(Http):
    configured = False

    def setup(self, **changes):
        body = {"token": self.app.setup_token, "password": PASSWORD, "scope": "local", "keepDays": 30}
        body.update(changes)
        status, headers, raw = self.request("/api/setup", json_body=body, cookie=False)
        if status == 200:
            self.cookie = headers["Set-Cookie"].split(";")[0]
        return status, json.loads(raw)

    def test_everything_leads_to_the_wizard_first(self):
        for path in ("/", "/login"):
            self.assertIn("garigae 설정 마법사", self.request(path)[2].decode("utf-8"))
        self.assertEqual(self.request("/api/data")[0], 401)
        self.assertEqual(self.request("/api/login", json_body={"password": ""})[0], 401)
        self.assertEqual(self.report(), 204)  # 설정 전에도 보고는 버리지 않는다.

    def test_needs_the_token_from_the_terminal(self):
        self.assertEqual(self.request("/api/setup?token=wrong")[0], 403)
        self.assertEqual(self.request("/api/setup")[0], 403)
        self.assertEqual(self.setup(token="wrong")[0], 403)
        self.assertEqual(self.setup(token=None)[0], 403)
        self.assertFalse(self.app.configured)
        status, _, body = self.request("/api/setup?token=" + self.app.setup_token)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["scope"], "local")

    def test_rejects_bad_choices(self):
        self.assertEqual(self.setup(password="short")[0], 400)
        self.assertEqual(self.setup(password=12345678)[0], 400)
        self.assertEqual(self.setup(scope="internet")[0], 400)
        self.assertEqual(self.setup(keepDays=-1)[0], 400)
        self.assertEqual(self.setup(keepDays="90")[0], 400)
        self.assertEqual(self.setup(keepDays=True)[0], 400)
        self.assertFalse(self.app.configured)

    def test_saves_and_signs_in(self):
        token = self.app.setup_token
        status, result = self.setup()
        self.assertEqual(status, 200)
        self.assertEqual(result, {"reportUrl": self.report_url, "joinUrl": self.app.join_url,
                                  "scope": "local", "restart": False})
        self.assertEqual(self.data()["keepDays"], 30)  # 바로 로그인된 상태다
        saved = (self.directory / "server.json").read_text("utf-8")
        self.assertNotIn(PASSWORD, saved)
        self.assertEqual(json.loads(saved)["keep_days"], 30)
        # 설정 주소는 한 번만 쓸 수 있다.
        self.assertEqual(self.setup(token=token, password="another-password")[0], 403)
        self.assertEqual(self.request("/api/setup?token=" + token)[0], 403)
        self.cookie = None
        self.assertEqual(self.login(), 200)

    def test_changing_scope_reopens_the_server(self):
        status, result = self.setup(scope="lan")
        self.assertEqual((status, result["restart"]), (200, True))
        self.thread.join(5)  # 응답을 보낸 뒤 스스로 닫힌다.
        self.assertFalse(self.thread.is_alive())
        self.assertTrue(self.app.restart)
        self.assertEqual(self.app.host, "0.0.0.0")
        self.server.server_close()
        self.listen()
        self.assertEqual(self.data()["scope"], "lan")  # 다시 열어도 로그인이 이어진다.

    def test_rerun_replaces_password_and_signs_out_others(self):
        self.setup()
        old = self.cookie
        app = self.app
        app.setup_token = "again"  # garigae serve --setup
        self.assertEqual(self.setup(password="a-new-password")[0], 200)
        self.assertNotEqual(self.cookie, old)
        self.cookie = old
        self.assertEqual(self.request("/api/data")[0], 401)
        self.assertEqual(self.login(), 401)
        self.assertEqual(self.login("a-new-password"), 200)

    def test_fixed_values_cannot_be_changed_in_the_wizard(self):
        self.app.fixed_host = "127.0.0.1"
        self.app.fixed_keep_days = 7
        status, result = self.setup(scope="lan", keepDays=365)
        self.assertEqual((status, result["scope"], result["restart"]), (200, "local", False))
        self.assertEqual((self.app.host, self.app.keep_days), ("127.0.0.1", 7))


class Join(Http):
    """직원 PC의 확장 설치 마법사."""

    def setUp(self):
        super().setUp()
        self.join = "/join/" + self.app.settings["report_key"]

    def test_needs_the_report_key(self):
        self.assertEqual(self.request("/join/wrong")[0], 404)
        self.assertEqual(self.request("/join/wrong/extension.zip?account=kim")[0], 404)
        self.assertEqual(self.request("/join/wrong/status?account=kim")[0], 404)
        self.assertEqual(self.request(self.join + "/other")[0], 400)
        self.assertEqual(self.request(self.join + "/other?account=kim")[0], 404)

    def test_page_needs_no_login(self):
        status, headers, body = self.request(self.join)
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("garigae 확장 설치 마법사", html)
        self.assertNotIn("{{", html)
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertNotIn("innerHTML", (server.PAGES / "join.html").read_text("utf-8"))

    def unzip(self, path):
        status, headers, body = self.request(path)
        self.assertEqual(status, 200)
        self.assertIn("garigae-extension.zip", headers["Content-Disposition"])
        return zipfile.ZipFile(io.BytesIO(body))

    def test_download_has_name_and_address_inside(self):
        z = self.unzip(self.join + "/extension.zip?account=%EA%B9%80%EC%B2%A0%EC%88%98")
        names = set(z.namelist())
        for name in ("manifest.json", "background.js", "content.js", "rules.js", "settings.js",
                     "options.html", "icons/128.png", "deploy.json"):
            self.assertIn("garigae-extension/" + name, names)
        self.assertFalse([n for n in names if "/test/" in n or n.endswith(".md")])
        deploy = json.loads(z.read("garigae-extension/deploy.json").decode("utf-8"))
        # 서버 PC(127.0.0.1)에서 내려받아 나눠 줘도 다른 PC가 쓸 주소가 들어간다.
        self.assertEqual(deploy, {"reportUrl": self.app.report_url, "account": "김철수"})

    def test_download_uses_the_address_the_pc_reached(self):
        path = self.join + "/extension.zip?account=kim"
        req = urllib.request.Request(self.base + path, headers={"Host": "192.168.0.10:8787"})
        with OPENER.open(req, timeout=5) as res:
            z = zipfile.ZipFile(io.BytesIO(res.read()))
        deploy = json.loads(z.read("garigae-extension/deploy.json").decode("utf-8"))
        self.assertEqual(deploy["reportUrl"],
                         "http://192.168.0.10:8787/report/" + self.app.settings["report_key"])
        req = urllib.request.Request(self.base + path, headers={"Host": 'evil"}/<x>'})
        with OPENER.open(req, timeout=5) as res:
            z = zipfile.ZipFile(io.BytesIO(res.read()))
        self.assertEqual(json.loads(z.read("garigae-extension/deploy.json"))["reportUrl"], self.app.report_url)

    def test_download_needs_a_name(self):
        self.assertEqual(self.request(self.join + "/extension.zip")[0], 400)
        self.assertEqual(self.request(self.join + "/extension.zip?account=%20")[0], 400)

    def test_status_turns_connected_after_that_account_reports(self):
        def status(query):
            return json.loads(self.request(self.join + "/status?" + query)[2])

        first = status("account=kim")
        self.assertFalse(first["connected"])
        since = first["now"]
        self.report(dict(REPORT, account="lee"))
        self.assertFalse(status("account=kim&since=%d" % since)["connected"])
        self.report()
        self.assertTrue(status("account=kim&since=%d" % since)["connected"])
        self.assertFalse(status("account=kim&since=%d" % (since + 3600))["connected"])
        self.assertFalse(status("account=kim&since=abc")["connected"])

    def test_dashboard_gets_the_join_address(self):
        self.login()
        self.assertEqual(self.data()["joinUrl"], self.base + self.join)


class Policy(Http):
    def setUp(self):
        super().setUp()
        self.policy_url = self.report_url.replace("/report/", "/policy/")

    def test_everything_is_masked_until_an_admin_decides(self):
        status, headers, body = self.request(self.policy_url + "?account=kim")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Access-Control-Allow-Origin"], "*")
        policy = json.loads(body)
        self.assertEqual(policy, {"actions": {label: "mask" for label in server.LABELS}, "words": []})
        self.assertEqual(self.request(self.base + "/policy/wrong")[0], 404)

    def test_admin_changes_it(self):
        change = {"actions": {"PHONE": "block"}, "words": [" 프로젝트 가온 ", "", "프로젝트 가온"]}
        self.assertEqual(self.request("/api/policy", json_body=change)[0], 401)
        self.login()
        status, _, body = self.request("/api/policy", json_body=change)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["words"], ["프로젝트 가온"])
        policy = json.loads(self.request(self.policy_url + "?account=lee")[2])
        self.assertEqual((policy["actions"]["PHONE"], policy["actions"]["EMAIL"]), ("block", "mask"))
        self.assertEqual(server.load_settings(self.directory)["policy"]["words"], ["프로젝트 가온"])


    def test_reports_carry_the_result(self):
        self.login()
        self.request(self.policy_url + "?account=lee")
        findings = [{"category": "PHONE", "value": "a", "result": r} for r in ("masked", "kept", "blocked")]
        findings.append({"category": "EMAIL", "value": "b"})  # 예전 버전의 확장
        body = {"account": "kim", "site": "chatgpt.com", "findings": findings}
        self.assertEqual(self.request(self.report_url, json.dumps(body).encode())[0], 204)
        for bad in ("nope", "", None, 1, ["masked"]):
            with self.subTest(bad):
                wrong = dict(body, findings=[{"category": "PHONE", "value": "a", "result": bad}])
                self.assertEqual(self.request(self.report_url, json.dumps(wrong).encode())[0], 400)
        self.assertEqual(sorted(r["result"] for r in self.data()["recent"]), ["blocked", "kept", "masked", "masked"])
        month = datetime.now().strftime("%Y-%m")
        m = json.loads(self.request("/api/monthly?month=" + month)[2])
        self.assertEqual((m["accounts"], m["totals"]), (2, {"masked": 2, "kept": 1, "blocked": 1}))
        self.assertIn("그대로 둠", self.request("/export.csv")[2].decode("utf-8-sig"))

    def test_rejects_bad_policy(self):
        self.login()
        for bad in ({"actions": {"PHONE": "nope"}}, {"actions": {"NOPE": "mask"}}, {"actions": []},
                    {"words": "가온"}, {"words": ["가"]}, {"words": ["가" * 51]}, {"words": [1]},
                    {"words": ["말%d" % i for i in range(201)]}):
            with self.subTest(str(bad)[:40]):
                status, _, body = self.request("/api/policy", json_body=bad)
                self.assertEqual(status, 400)
                self.assertTrue(json.loads(body)["error"])
        self.assertNotIn("policy", self.app.settings)

    def test_broken_file_masks_everything(self):
        self.app.settings["policy"] = {"actions": {"PHONE": "allow", "X": "allow"}}
        self.assertEqual(set(self.app.policy["actions"].values()), {"mask"})

    def test_pages(self):
        for path in ("/policy", "/monthly", "/notice"):
            self.assertIn("garigae 로그인", self.request(path)[2].decode("utf-8"))
        for path in ("/api/policy", "/api/monthly?month=2026-12"):
            self.assertEqual(self.request(path)[0], 401)
        self.assertEqual(self.request("/api/company", json_body={"company": "x"})[0], 401)
        self.login()
        for path in ("/policy", "/monthly", "/notice"):
            status, _, body = self.request(path)
            self.assertEqual(status, 200)
            self.assertNotIn("{{", body.decode("utf-8"))
        self.assertEqual(self.request("/api/monthly?month=bad")[0], 400)
        self.assertEqual(self.request("/api/company", json_body={"company": " 가리개상사 "})[0], 200)
        self.assertEqual(json.loads(self.request("/api/monthly?month=2026-12")[2])["company"], "가리개상사")
        self.assertEqual(self.request("/api/company", json_body={"company": 1})[0], 400)


class Control(Http):
    """같은 PC의 garigae 명령이 실행 중인 서버에 묻거나 시키는 길."""

    def setUp(self):
        super().setUp()
        self.app.write_lock()
        self.addCleanup(self.app.remove_lock)

    def test_lock_file_is_private(self):
        lock = self.directory / "server.lock"
        self.assertEqual(json.loads(lock.read_text("utf-8"))["port"], self.app.port)
        if os.name == "posix":
            self.assertEqual(lock.stat().st_mode & 0o777, 0o600)

    def test_status(self):
        status = server.control(self.directory)
        self.assertEqual((status["configured"], status["setupUrl"]), (True, None))
        self.assertEqual(status["dashboardUrl"], self.base + "/")
        self.assertTrue(status["joinUrl"].endswith("/join/" + self.app.settings["report_key"]))

    def test_setup_reopens_the_wizard(self):
        self.assertIsNone(self.app.setup_token)
        status = server.control(self.directory, "setup")
        self.assertEqual(status["setupUrl"], self.base + "/setup?token=" + self.app.setup_token)

    def test_stop(self):
        self.assertIsNotNone(server.control(self.directory, "stop"))
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive())
        self.assertFalse(self.app.restart)
        self.assertIsNone(server.control(self.directory))  # 꺼진 뒤에는 답이 없다.

    def test_needs_the_value_in_the_lock_file(self):
        body = {"token": "guess", "action": "stop"}
        self.assertEqual(self.request("/api/control", json_body=body)[0], 404)
        self.assertEqual(self.request("/api/control", json_body={"action": "stop"})[0], 404)
        self.assertEqual(self.request("/api/control", data=json.dumps(
            {"token": self.app.control, "action": "stop"}).encode())[0], 415)
        self.assertTrue(self.thread.is_alive())

    def test_no_server_no_answer(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(server.control(Path(d)))
            (Path(d) / "server.lock").write_text("not json", "utf-8")
            self.assertIsNone(server.control(Path(d)))
            (Path(d) / "server.lock").write_text(json.dumps(
                {"pid": 1, "port": 9, "scheme": "http", "control": "x"}), "utf-8")
            self.assertIsNone(server.control(Path(d), timeout=1))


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
