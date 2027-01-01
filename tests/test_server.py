"""관리 서버 시험. 실제로 포트를 열고 요청을 보낸다."""

import importlib.util
import io
import json
import os
import re
import shutil
import sqlite3
import ssl
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from garigae import backup, cli, clipboard, company, hook, server, tls  # noqa: E402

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
        account, site, findings, event = server.parse_report(json.dumps(REPORT).encode())
        self.assertEqual((account, site, event), ("kim", "chatgpt.com", None))
        self.assertEqual(findings, [("PHONE", "010-****-5678", "masked"), ("EMAIL", "k***@example.com", "masked")])
        body = dict(REPORT, id="0f8fad5b-d9cb-469f-a165-70867728950e")
        self.assertEqual(server.parse_report(json.dumps(body).encode())[3], body["id"])

    def test_keeps_only_values_shaped_like_the_extension_makes_them(self):
        # 일부를 가린 모양이 아니면 원문일 수 있다. 종류와 처리 결과만 남긴다.
        kept = {
            "PRIVATE_KEY": "(개인키)", "JWT": "eyJh…dXJl", "API_KEY": "(키 9자)", "URL_PASSWORD": "(비밀번호 12자)",
            "PASSWORD": "(비밀번호 8자)", "EMAIL": "k***@example.com", "RRN": "900101-1******", "PASSPORT": "M****5678",
            "CARD": "4111-****-****-1111", "BRN": "123-**-*****", "ACCOUNT": "****6789", "DRIVER": "11-23-******-**",
            "PHONE": "02-****-4567", "NAME": "홍**", "ADDRESS": "서울 ***", "WORD": "프******", "FILE": "파일 3개",
        }
        dropped = {
            "EMAIL": "kim@example.com", "RRN": "900101-1234567", "PHONE": "010-1234-5678", "CARD": "4111 1111 1111 1111",
            "NAME": "홍길동", "ADDRESS": "서울시 강남구 테헤란로 123", "WORD": "프로젝트 가온", "PASSWORD": "hunter2secret",
            "JWT": "eyJhbGciOiJ9.eyJzdWIiOiIx.c2ln", "ACCOUNT": "110-123-456789", "NEW_KIND": "anything", "FILE": "급여.xlsx",
            "PASSPORT": "M12345678", "DRIVER": "11-23-123456-78", "BRN": "123-45-67891", "API_KEY": "sk-abc…wxyz1",
        }
        for values, expected in ((kept, None), (dropped, "")):
            for category, value in values.items():
                with self.subTest(category=category, value=value):
                    result = "kept" if category == "FILE" else "masked"
                    body = {"findings": [{"category": category, "value": value, "result": result}]}
                    found = server.parse_report(json.dumps(body).encode())[2]
                    self.assertEqual(found, [(category, value if expected is None else expected, result)])
        self.assertEqual(set(kept) - {"FILE"} | {"GITHUB_TOKEN", "AWS_KEY", "AWS_SECRET"}, set(server.LABELS))
        self.assertEqual(set(server.VALUES) - {"FILE"}, set(server.LABELS))

    def test_rejects_malformed(self):
        bad = [
            b"not json", b"[]", b"{}", b'{"findings": []}', b'{"findings": ["x"]}',
            b'{"findings": [{"category": "<b>", "value": "x"}]}',
            b'{"findings": [{"category": "EMAIL", "value": "x", "result": "unread"}]}',
            b'{"id": "short", "findings": [{"category": "EMAIL", "value": "x"}]}',
            b'{"id": 1, "findings": [{"category": "EMAIL", "value": "x"}]}',
            b'{"account": 1, "findings": [{"category": "EMAIL", "value": "x"}]}',
            json.dumps({"findings": [{"category": "EMAIL", "value": "x"}] * 201}).encode(),
            b"\xff\xfe",
        ]
        for body in bad:
            with self.subTest(body[:40]):
                with self.assertRaises(ValueError):
                    server.parse_report(body)

    def test_trims_long_and_control_characters(self):
        body = {"account": "kim\n\x00" + "a" * 500, "findings": [{"category": "EMAIL", "value": "v" * 500},
                                                               {"category": "EMAIL", "value": 1}]}
        account, site, findings, _ = server.parse_report(json.dumps(body).encode())
        self.assertEqual(len(account), 100)
        self.assertNotIn("\n", account)
        self.assertEqual(site, "")
        self.assertEqual([f[1] for f in findings], ["", ""])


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
        self.assertEqual(s["totals"], {"findings": 4, "handled": 4, "events": 3, "accounts": 2})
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
        self.assertEqual(s["totals"], {"findings": 1, "handled": 1, "events": 1, "accounts": 1})
        self.assertEqual([r["value"] for r in s["recent"]], ["a"])
        # 고른 조건의 목록에는 다른 선택지가 남아 있어야 한다.
        self.assertEqual(s["options"]["account"], ["kim", "lee"])
        self.assertEqual(s["options"]["category"], ["EMAIL", "PHONE"])
        self.assertEqual(s["options"]["site"], ["chatgpt.com"])

    def test_filter_value_is_not_sql(self):
        self.add("kim", "chatgpt.com", [("EMAIL", "a")])
        s = self.store.summary(7, {"account": "kim' OR '1'='1"}, now=self.now)
        self.assertEqual(s["totals"]["findings"], 0)

    def test_counts_what_was_masked_or_blocked(self):
        self.store.add("kim", "chatgpt.com", "10.0.0.1",
                       [("EMAIL", "a", "masked"), ("RRN", "b", "blocked"), ("PHONE", "c", "kept")], now=self.now.timestamp())
        s = self.store.summary(7, {}, now=self.now)
        self.assertEqual((s["totals"]["findings"], s["totals"]["handled"], s["today"]), (3, 2, 3))
        self.assertEqual(s["daily"][-1], {"day": "2026-12-30", "count": 3, "handled": 2})
        self.assertEqual(self.store.summary(7, {"account": "nobody"}, now=self.now)["totals"]["handled"], 0)

    def test_chosen_period(self):
        for days_ago in (0, 3, 4, 6):
            self.add("kim", "chatgpt.com", [("EMAIL", str(days_ago))], days_ago=days_ago)
        s = self.store.summary(2, {}, now=self.now, end=date(2026, 12, 27))
        self.assertEqual([(d["day"], d["count"]) for d in s["daily"]], [("2026-12-26", 1), ("2026-12-27", 1)])
        self.assertEqual((s["totals"]["findings"], s["today"], s["rows"]), (2, 1, 2))
        self.assertEqual([r["value"] for r in s["recent"]], ["3", "4"])

    def test_compares_only_with_a_complete_period(self):
        self.add("kim", "chatgpt.com", [("EMAIL", "a"), ("EMAIL", "b")])
        self.add("kim", "chatgpt.com", [("EMAIL", "c")], days_ago=8)
        self.assertIsNone(self.store.summary(7, {}, now=self.now)["before"])  # 쓰기 시작한 지 14일이 안 됐다
        self.add("kim", "chatgpt.com", [("EMAIL", "d")], days_ago=40)
        self.assertEqual(self.store.summary(7, {}, now=self.now)["before"], {"findings": 1, "handled": 1})
        self.assertIsNone(self.store.summary(60, {}, now=self.now)["before"])  # 90일이 지난 것은 지웠다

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

    def test_failed_save_keeps_the_old_file(self):
        with tempfile.TemporaryDirectory() as d:
            first = server.load_settings(Path(d))
            server.save_settings(Path(d), first)
            with self.assertRaises(TypeError):
                server.save_settings(Path(d), {"report_key": object()})
            with mock.patch("os.replace", side_effect=OSError("disk")), self.assertRaises(OSError):
                server.save_settings(Path(d), {"report_key": "x" * 32})
            self.assertEqual(server.load_settings(Path(d)), first)
            self.assertEqual(os.listdir(d), ["server.json"])  # 쓰다 만 파일을 남기지 않는다

    def test_command_line_values_win(self):
        with tempfile.TemporaryDirectory() as d:
            store = server.Store(Path(d) / "reports.db")
            try:
                settings = {"report_key": "k", "host": "0.0.0.0", "keep_days": 30}
                app = server.App(Path(d), dict(settings), store)
                self.assertEqual((app.host, app.keep_days, store.keep_days), ("0.0.0.0", 30, 30))
                app = server.App(Path(d), dict(settings), store, host="127.0.0.1", keep_days=7)
                self.assertEqual((app.host, app.keep_days, store.keep_days), ("127.0.0.1", 7, 7))
                self.assertTrue(app.report_url.startswith("http://127.0.0.1:8787/report/"))
            finally:
                store.close()  # 윈도우에서는 열려 있는 파일이 든 폴더를 지울 수 없다.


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
        self.trusted = []
        self.app.trust = self.trusted.append  # 운영체제의 인증서 확인 창을 띄우지 않는다.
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

    def login(self, password=PASSWORD, user="admin"):
        status, headers, _ = self.request("/api/login", json_body={"user": user, "password": password}, cookie=False)
        if status == 200:
            self.cookie = headers["Set-Cookie"].split(";")[0]
        return status

    def report(self, body=REPORT, url=None):
        return self.request(url or self.report_url, json.dumps(body).encode())[0]

    def data(self, query=""):
        status, _, body = self.request("/api/data" + query)
        self.assertEqual(status, 200)
        return json.loads(body)

    def enroll(self, account):
        path = "/join/%s/extension.zip?account=%s" % (self.app.settings["join_key"], account)
        z = zipfile.ZipFile(io.BytesIO(self.request(path)[2]))
        return json.loads(z.read("garigae-extension/deploy.json"))["reportUrl"]

    def devices(self):
        return {d["name"]: d for d in self.data()["devices"]}


class Reports(Http):
    def test_report_is_stored_and_shown(self):
        self.assertEqual(self.report(), 204)
        self.login()
        d = self.data("?days=7")
        self.assertEqual(d["totals"], {"findings": 2, "handled": 2, "events": 1, "accounts": 1})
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
        body = dict(REPORT, account="=cmd()", findings=[{"category": "WORD", "value": "+****"}])
        self.report(body)
        self.report()
        self.login()
        status, headers, raw = self.request("/export.csv?category=WORD")
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        lines = raw.decode("utf-8-sig").splitlines()
        self.assertEqual(lines[0], "시각,계정,사이트,종류,값(일부),IP,처리 결과")
        self.assertEqual(len(lines), 2)
        self.assertTrue(any(",'=cmd()," in line and ",'+****," in line for line in lines))


class Login(Http):
    def test_pages_need_login(self):
        for path, expected in (("/api/data", 401), ("/export.csv", 401)):
            with self.subTest(path):
                status, _, body = self.request(path)
                self.assertEqual(status, expected)
                self.assertNotIn(self.app.settings["report_key"].encode(), body)
        # 로그인하지 않으면 현황판 대신 로그인 화면이 나온다. urllib은 302를 따라간다.
        status, _, body = self.request("/")
        self.assertIn("<title>로그인 - 가리개 DLP", body.decode("utf-8"))
        self.assertEqual(self.request("/nothing")[0], 404)

    def test_login_and_logout(self):
        self.assertEqual(self.login("wrong-password"), 401)
        self.assertEqual(self.login(self.app.settings["report_key"]), 401)  # 보고 키로는 볼 수 없다
        self.assertEqual(self.login(), 200)
        self.assertIn("HttpOnly", self.request("/api/login", json_body={"user": "admin", "password": PASSWORD})[1]["Set-Cookie"])
        self.assertIn("<title>현황판 - 가리개 DLP", self.request("/")[2].decode("utf-8"))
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
        body = {"token": self.app.setup_token, "user": "admin", "password": PASSWORD, "scope": "local", "keepDays": 30,
                "https": False}
        body.update(changes)
        status, headers, raw = self.request("/api/setup", json_body=body, cookie=False)
        if status == 200:
            self.cookie = headers["Set-Cookie"].split(";")[0]
        return status, json.loads(raw)

    def test_a_new_server_keeps_no_values_unless_asked(self):
        token = self.app.setup_token
        self.assertEqual(json.loads(self.request("/api/setup?token=" + token)[2])["collect"], "basic")
        self.assertEqual(self.setup(collect="all")[0], 400)
        self.assertEqual(self.setup()[0], 200)
        self.assertEqual(self.app.settings["collect"], "basic")
        self.report()
        self.assertEqual(self.store._query("SELECT account, value FROM finding", []), [("kim", ""), ("kim", "")])
        self.assertIn("기록 기본형", self.store.audit({"event": "setup"})[0][4])

    def test_the_wizard_can_start_from_an_industry(self):
        info = json.loads(self.request("/api/setup?token=" + self.app.setup_token)[2])
        self.assertEqual([p["id"] for p in info["presets"]], ["office", "clinic", "tax", "shop", "dev"])
        self.assertEqual(self.setup(preset="hospital")[0], 400)
        self.assertEqual(self.setup(preset="clinic")[0], 200)
        policy = self.app.policy
        self.assertEqual((policy["actions"]["RRN"], policy["actions"]["PHONE"], policy["files"]), ("block", "mask", "strict"))
        self.assertIn("업종 병·의원, 약국", self.store.audit({"event": "setup"})[0][4])

    def test_the_wizard_leaves_the_policy_alone_without_an_industry(self):
        self.app.set_policy(server.clean_policy({"actions": {"EMAIL": "allow"}, "words": ["가온"]}))
        self.assertEqual(self.setup(preset="")[0], 200)
        self.assertEqual((self.app.policy["actions"]["EMAIL"], self.app.policy["words"]), ("allow", ["가온"]))
        self.assertNotIn("업종", self.store.audit({"event": "setup"})[0][4])

    def test_the_wizard_can_pick_another_level(self):
        self.assertEqual(self.setup(collect="detail")[0], 200)
        self.assertEqual(self.app.collect, "detail")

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
        self.assertEqual(self.setup(user="")[0], 400)
        self.assertEqual(self.setup(user="a b")[0], 400)
        self.assertEqual(self.setup(scope="internet")[0], 400)
        self.assertEqual(self.setup(keepDays=-1)[0], 400)
        self.assertEqual(self.setup(keepDays="90")[0], 400)
        self.assertEqual(self.setup(keepDays=True)[0], 400)
        self.assertFalse(self.app.configured)

    def test_saves_and_signs_in(self):
        token = self.app.setup_token
        status, result = self.setup()
        self.assertEqual(status, 200)
        self.assertEqual(result, {"reportUrl": self.report_url, "joinUrl": self.app.join_url, "scope": "local",
                                  "restart": False, "https": False, "httpsError": "", "dashboardUrl": self.base + "/"})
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

    def test_this_pc_only_stays_plain(self):
        # 이 PC에서만 받으면 암호화할 것이 없다.
        status, result = self.setup(https=True)
        self.assertEqual((status, result["https"], result["restart"]), (200, False, False))
        self.assertNotIn("https", self.app.settings)

    @unittest.skipUnless(shutil.which("openssl") or importlib.util.find_spec("cryptography"), "인증서를 만들 도구가 필요하다")
    def test_other_pcs_are_encrypted_unless_turned_off(self):
        body = {"token": self.app.setup_token, "user": "admin", "password": PASSWORD, "scope": "lan", "keepDays": 30}
        status, _, raw = self.request("/api/setup", json_body=body, cookie=False)
        result = json.loads(raw)
        self.assertEqual((status, result["https"], result["restart"], result["httpsError"]), (200, True, True, ""))
        self.thread.join(5)
        self.assertEqual(self.app.scheme, "https")
        self.assertTrue((self.directory / tls.CERT).exists())
        self.assertIn("until", json.loads((self.directory / "server.json").read_text("utf-8"))["https"])
        self.assertTrue(result["dashboardUrl"].startswith("https://127.0.0.1:"))
        self.assertTrue(result["joinUrl"].startswith("http://") and "/start#" in result["joinUrl"])
        for _ in range(50):  # 이 PC가 인증서를 믿게 하는 일은 뒤에서 한다.
            if self.trusted:
                break
            time.sleep(0.05)
        self.assertEqual(self.trusted, [self.directory / tls.CERT])

    def test_without_a_tool_it_says_so_and_stays_plain(self):
        with mock.patch.object(tls, "make", side_effect=ValueError("인증서를 만들 도구가 없습니다.")):
            status, result = self.setup(scope="lan", https=True)
        self.assertEqual((status, result["https"], result["httpsError"]), (200, False, "인증서를 만들 도구가 없습니다."))
        self.assertEqual((self.app.scheme, self.app.host), ("http", "0.0.0.0"))
        self.assertTrue(self.app.configured)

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


class Address(Http):
    """공유기가 서버 PC의 주소를 바꾸면 직원 PC의 확장이 보고하지 못한다. 알아채서 알린다."""

    def setUp(self):
        self.now = "192.168.0.10"
        lan = mock.patch.object(server, "_lan_address", lambda: self.now)
        lan.start()
        self.addCleanup(lan.stop)
        super().setUp()
        self.app.settings["host"] = "0.0.0.0"
        self.app.note_address()
        self.login()

    def alerts(self):
        return [a["text"] for a in json.loads(self.request("/api/alerts")[2])["alerts"]]

    def admin(self):
        return json.loads(self.request("/api/admin")[2])

    def test_the_address_given_to_the_extensions_is_remembered(self):
        self.assertEqual(self.app.settings["address"], "192.168.0.10")
        self.assertEqual(self.admin()["address"], {"saved": "192.168.0.10", "now": "192.168.0.10"})
        self.assertFalse([a for a in self.alerts() if "주소" in a])
        self.assertEqual(server.load_settings(self.directory)["address"], "192.168.0.10")

    def test_a_changed_address_is_reported_until_it_is_dealt_with(self):
        self.now = "192.168.0.23"
        self.app.note_address()  # 다시 켜도 예전 주소를 잊지 않는다.
        self.assertEqual(self.admin()["address"], {"saved": "192.168.0.10", "now": "192.168.0.23"})
        self.assertIn("이 PC의 주소가 바뀌었습니다(192.168.0.10 → 192.168.0.23). 직원 PC의 확장 프로그램이 보고하지 못합니다.",
                      self.alerts())
        # 공유기에서 예전 주소로 되돌리면 알림이 사라진다.
        self.now = "192.168.0.10"
        self.assertFalse([a for a in self.alerts() if "주소" in a])
        # 새 주소를 쓰기로 하면 그것을 기억하고 기록에 남긴다.
        self.now = "192.168.0.23"
        status, _, body = self.request("/api/address", json_body={})
        self.assertEqual((status, json.loads(body)["address"]), (200, {"saved": "192.168.0.23", "now": "192.168.0.23"}))
        self.assertFalse([a for a in self.alerts() if "주소" in a])
        self.assertEqual([row[4] for row in self.store.audit({"event": "address"})], ["192.168.0.10 → 192.168.0.23"])

    def test_no_alarm_while_the_network_is_down_or_for_this_pc_only(self):
        self.now = "이-PC의-주소"
        self.assertEqual(self.admin()["address"], {"saved": "192.168.0.10", "now": None})
        self.assertFalse([a for a in self.alerts() if "주소" in a])
        self.app.settings["host"] = "127.0.0.1"
        self.app.note_address()
        self.assertIsNone(self.admin()["address"])
        self.assertNotIn("address", self.app.settings)

    def test_viewers_cannot_accept_a_new_address(self):
        self.app.change_user("add", "viewer", "admin", role="viewer", password="viewer-pass-1")
        self.login("viewer-pass-1", "viewer")
        self.now = "192.168.0.23"
        self.assertEqual(self.request("/api/address", json_body={})[0], 403)
        self.assertEqual(self.app.settings["address"], "192.168.0.10")
        self.assertFalse([a for a in self.alerts() if "주소" in a])  # 열람자에게는 알리지 않는다.

    def test_an_expiring_certificate_is_announced(self):
        self.app.own_cert = self.directory / "tls.crt"
        day = lambda n: (server.date.today() + server.timedelta(days=n)).strftime("%Y-%m-%d")  # noqa: E731
        self.app.settings["https"] = {"until": day(200), "names": []}
        self.assertFalse([a for a in self.alerts() if "인증서" in a])
        self.app.settings["https"]["until"] = day(12)
        self.assertIn("HTTPS 인증서가 12일 뒤에 만료됩니다. 미리 새로 만드세요.", self.alerts())
        self.app.settings["https"]["until"] = day(-1)
        self.assertIn("HTTPS 인증서가 만료되었습니다. 직원 PC의 보고가 도착하지 않습니다.", self.alerts())
        self.assertEqual(self.app.cert_days, -1)
        self.app.settings["https"] = "broken"
        self.assertIsNone(self.app.cert_days)


class Collect(Http):
    """보고에서 무엇을 남길지. 집계형(stat), 기본형(basic), 상세형(detail)."""

    FILES = dict(REPORT, findings=REPORT["findings"] + [{"category": "FILE", "value": "파일 2개", "result": "masked"}])

    def kept(self):
        return self.store._query("SELECT account, ip, ts, category, value FROM finding ORDER BY id", [])

    def level(self, level):
        status, _, body = self.request("/api/collect", json_body={"level": level})
        return status, json.loads(body)

    def test_a_server_set_up_before_this_choice_keeps_values(self):
        self.assertEqual(self.app.collect, "detail")
        self.report()
        self.assertEqual([row[4] for row in self.kept()], ["010-****-5678", "k***@example.com"])

    def test_basic_keeps_who_and_what_but_no_value(self):
        self.app.settings["collect"] = "basic"
        before = time.time()
        self.assertEqual(self.report(self.FILES), 204)
        rows = self.kept()
        self.assertEqual([(r[0], r[1], r[3], r[4]) for r in rows], [
            ("kim", "127.0.0.1", "PHONE", ""), ("kim", "127.0.0.1", "EMAIL", ""),
            ("kim", "127.0.0.1", "FILE", "파일 2개")])  # 파일의 값 자리에는 개수가 들어 있다.
        self.assertGreaterEqual(rows[0][2], int(before))
        self.login()
        data = self.data()
        self.assertEqual((data["collect"], data["totals"]["findings"]), ("basic", 2))
        self.assertEqual([r["value"] for r in data["recent"] if r["category"] != "FILE"], ["", ""])

    def test_stat_keeps_only_the_day_and_the_counts(self):
        self.app.settings["collect"] = "stat"
        day = server.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        self.assertEqual(self.report(self.FILES), 204)
        self.assertEqual(self.kept(), [("", "", int(day.timestamp()), category, value) for category, value in (
            ("PHONE", ""), ("EMAIL", ""), ("FILE", "파일 2개"))])
        self.login()
        data = self.data()
        self.assertEqual((data["totals"]["findings"], data["today"], data["files"][0]["masked"]), (2, 2, 1))
        self.assertEqual([c["name"] for c in data["categories"]], ["EMAIL", "PHONE"])
        # 누가 보고했는지는 접속 기록으로도 남기지 않는다. 연결 상태는 정책을 받아 갈 때 적힌다.
        self.assertEqual(self.store.devices(), [])
        self.assertEqual(self.store._query("SELECT * FROM active", []), [])
        self.request(self.base + "/policy/" + self.app.settings["report_key"] + "?account=kim&v=0.9.0")
        self.assertEqual([(d["name"], d["version"]) for d in self.store.devices()], [("kim", "0.9.0")])

    def test_stat_still_counts_a_report_once(self):
        self.app.settings["collect"] = "stat"
        body = dict(REPORT, id="abcdefgh12345678")
        self.assertEqual((self.report(body), self.report(body)), (204, 204))
        self.assertEqual(len(self.kept()), 2)

    def test_lowering_the_level_also_clears_what_was_kept(self):
        self.report(self.FILES)
        self.login()
        self.assertEqual(self.level("everything")[0], 400)
        status, admin = self.level("basic")
        self.assertEqual((status, admin["collect"], self.app.settings["collect"]), (200, "basic", "basic"))
        self.assertEqual([(r[0], r[4]) for r in self.kept()], [("kim", ""), ("kim", ""), ("kim", "파일 2개")])
        self.level("stat")
        day = int(server.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        self.assertEqual([r[:3] for r in self.kept()], [("", "", day)] * 3)
        # 다시 올려도 지운 것은 돌아오지 않고, 그 뒤의 보고부터 남는다.
        self.level("detail")
        self.report()
        self.assertEqual([(r[0], r[4]) for r in self.kept()][-2:], [("kim", "010-****-5678"), ("kim", "k***@example.com")])
        self.assertEqual([r[0] for r in self.kept()][:3], ["", "", ""])
        log = [row[4] for row in self.store.audit({"event": "collect"})]
        self.assertEqual(sorted(log), sorted([
            "상세형 → 기본형, 받아 둔 내역에서도 지움", "기본형 → 집계형, 받아 둔 내역에서도 지움", "집계형 → 상세형"]))

    def test_only_an_admin_changes_the_level(self):
        self.assertEqual(self.level("stat")[0], 401)
        self.app.change_user("add", "viewer", "admin", role="viewer", password="viewer-pass-1")
        self.login("viewer-pass-1", "viewer")
        self.assertEqual(self.level("stat")[0], 403)
        self.assertEqual(self.app.collect, "detail")

    def test_the_extension_is_told_the_level(self):
        url = self.base + "/policy/" + self.app.settings["report_key"]
        before = json.loads(self.request(url)[2])
        self.app.set_collect("basic")
        after = json.loads(self.request(url)[2])
        self.assertEqual((before["collect"], after["collect"]), ("detail", "basic"))
        self.assertNotEqual(before["version"], after["version"])  # 확장이 새로 받았는지 알 수 있다.


class Join(Http):
    """직원 PC의 확장 설치 마법사."""

    def setUp(self):
        super().setUp()
        self.join = "/join/" + self.app.settings["join_key"]

    def test_needs_the_join_key(self):
        self.assertEqual(self.request("/join/wrong")[0], 404)
        # 공용 보고 주소를 아는 것으로는 설치 마법사를 열 수 없고, 설치 주소로는 보고하지 못한다.
        self.assertEqual(self.request("/join/" + self.app.settings["report_key"])[0], 404)
        self.assertEqual(self.report(url=self.base + "/report/" + self.app.settings["join_key"]), 404)
        self.assertNotEqual(self.app.settings["report_key"], self.app.settings["join_key"])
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
        # 서버 PC(127.0.0.1)에서 내려받아 나눠 줘도 다른 PC가 쓸 주소가 들어간다. 키는 이 PC만의 것이다.
        prefix = self.app.url("/report/", external=True)
        self.assertTrue(deploy["reportUrl"].startswith(prefix))
        key = deploy["reportUrl"][len(prefix):]
        self.assertEqual(self.store.owner(key), "김철수")
        self.assertNotIn(key, (self.app.settings["report_key"], self.app.settings["join_key"]))
        self.assertEqual(deploy["account"], "김철수")
        # 지금의 회사 정책이 들어 있어, 서버에서 처음 받기 전에도 그대로 가린다.
        self.assertEqual(deploy["policy"], dict(self.app.sent_policy, version=self.app.policy_version))
        self.assertEqual(sorted(deploy["policy"]), ["actions", "codeReport", "collect", "combos", "files", "limit", "version", "words"])
        self.assertEqual(sorted(deploy), ["account", "policy", "reportUrl"])
        # 내려받을 때마다 다른 키를 내준다. 키 자체는 저장하지 않는다.
        other = json.loads(self.unzip(self.join + "/extension.zip?account=kim").read("garigae-extension/deploy.json"))
        self.assertNotEqual(other["reportUrl"], deploy["reportUrl"])
        self.assertNotIn(key.encode(), (self.directory / "reports.db").read_bytes())
        self.assertIn(("(확장 설치)", "device_add", "kim"), [(r[1], r[3], r[4]) for r in self.store.audit({})])

    def test_download_uses_the_address_the_pc_reached(self):
        path = self.join + "/extension.zip?account=kim"
        req = urllib.request.Request(self.base + path, headers={"Host": "192.168.0.10:8787"})
        with OPENER.open(req, timeout=5) as res:
            z = zipfile.ZipFile(io.BytesIO(res.read()))
        deploy = json.loads(z.read("garigae-extension/deploy.json").decode("utf-8"))
        self.assertTrue(deploy["reportUrl"].startswith("http://192.168.0.10:8787/report/"))
        req = urllib.request.Request(self.base + path, headers={"Host": 'evil"}/<x>'})
        with OPENER.open(req, timeout=5) as res:
            z = zipfile.ZipFile(io.BytesIO(res.read()))
        self.assertTrue(json.loads(z.read("garigae-extension/deploy.json"))["reportUrl"]
                        .startswith(self.app.url("/report/", external=True)))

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


class Devices(Http):
    """직원 PC마다 내준 키, 다시 온 보고, 확장이 알려 주는 버전."""

    def manage(self, **body):
        status, _, raw = self.request("/api/devices", json_body=body)
        return status, json.loads(raw) if raw.startswith(b"{") else {}

    def test_the_server_decides_whose_report_it_is(self):
        url = self.enroll("kim")
        self.assertEqual(self.report(dict(REPORT, account="boss"), url), 204)
        self.login()
        self.assertEqual([a["name"] for a in self.data()["accounts"]], ["kim"])
        # 공용 보고 주소에는 기기 키가 없어 확장이 보낸 이름을 쓴다.
        self.assertEqual(self.report(dict(REPORT, account="lee")), 204)
        self.assertEqual(sorted(a["name"] for a in self.data()["accounts"]), ["kim", "lee"])
        self.assertEqual(self.report(url=self.base + "/report/" + "x" * 32), 404)

    def test_a_report_sent_again_is_stored_once(self):
        url = self.enroll("kim")
        body = json.dumps(dict(REPORT, id="0f8fad5b-d9cb-469f-a165-70867728950e")).encode()
        for _ in range(3):
            status, headers, _ = self.request(url, body)
            # 확장이 받았다는 답을 읽을 수 있어야 한다.
            self.assertEqual((status, headers["Access-Control-Allow-Origin"]), (204, "*"))
        self.assertEqual(self.report(dict(REPORT, id="1f8fad5b-d9cb-469f-a165-70867728950e"), url), 204)
        self.login()
        self.assertEqual(self.data()["totals"]["findings"], 4)
        month = json.loads(self.request("/api/monthly?month=" + datetime.now().strftime("%Y-%m"))[2])
        self.assertEqual(month["totals"]["masked"], 4)
        # 번호가 없는 예전 확장의 보고는 올 때마다 저장한다.
        self.report(), self.report()
        self.assertEqual(self.data()["totals"]["findings"], 8)
        for status, path in ((400, url), (404, self.base + "/report/" + "x" * 32)):
            got, headers, _ = self.request(path, b"{}" if status == 400 else body)
            self.assertEqual((got, headers["Access-Control-Allow-Origin"]), (status, "*"))

    def test_old_report_numbers_are_forgotten(self):
        now = time.time()
        add = lambda at: self.store.add("kim", "s", "ip", [("EMAIL", "", "masked")], now=at, event_id="a" * 20)  # noqa: E731
        self.assertTrue(add(now - 50 * 86400))
        self.assertFalse(add(now - 50 * 86400))
        self.store.purge(now)
        self.assertTrue(add(now))

    def test_one_pc_can_be_cut_off(self):
        kim, lee = self.enroll("kim"), self.enroll("lee")
        self.assertEqual((self.report(url=kim), self.report(url=lee)), (204, 204))
        policy = kim.replace("/report/", "/policy/")
        self.assertEqual(self.request(policy)[0], 200)
        self.login()
        short = self.devices()["kim"]["id"]
        self.assertEqual(len(short), 12)
        self.assertEqual(self.manage(op="revoke", id="nope")[0], 400)
        status, result = self.manage(op="revoke", id=short)
        self.assertEqual((status, [d["name"] for d in result["devices"]]), (200, ["lee"]))
        self.assertEqual((self.report(url=kim), self.request(policy)[0], self.report(url=lee)), (404, 404, 204))
        self.assertEqual(self.manage(op="revoke", id=short)[0], 400)  # 이미 끊었다.
        self.assertIn(("device_revoke", "kim"), [(r[3], r[4]) for r in self.store.audit({})])
        self.assertEqual(self.manage(op="other")[0], 400)

    def test_only_an_admin_cuts_off(self):
        self.enroll("kim")
        self.assertEqual(self.manage(op="join_key")[0], 401)
        self.login()
        short = self.devices()["kim"]["id"]
        self.request("/api/users", json_body={"op": "add", "name": "viewer1", "role": "viewer", "password": PASSWORD})
        self.cookie = None
        self.assertEqual(self.login(user="viewer1"), 200)
        self.assertEqual(self.manage(op="revoke", id=short)[0], 403)
        self.assertIsNone(self.data()["joinUrl"])

    def test_the_extension_tells_its_version_and_policy(self):
        url = self.enroll("kim").replace("/report/", "/policy/")
        self.login()
        d = self.data()
        self.assertEqual((d["extensionVersion"], d["policyVersion"]),
                         (json.loads((server.extension_dir() / "manifest.json").read_text("utf-8"))["version"],
                          self.app.policy_version))
        # 내려받기만 하고 아직 넣지 않았다.
        self.assertEqual(self.devices()["kim"], {"id": mock.ANY, "name": "kim", "last": "", "days": None, "version": "",
                                                 "policy": "", "shared": False, "kind": "", "expected": self.app.policy_version})
        current = json.loads(self.request(url + "?v=0.9.0&p=" + "0" * 12)[2])["version"]
        self.assertEqual(current, self.app.policy_version)
        kim = self.devices()["kim"]
        self.assertEqual((kim["version"], kim["policy"], kim["days"]), ("0.9.0", "0" * 12, 0))
        self.request(url + "?v=0.9.0&p=" + current)
        self.assertEqual(self.devices()["kim"]["policy"], self.app.policy_version)
        # 정책을 바꾸면 번호가 달라진다. 확장이 새 번호를 알려 줄 때까지는 예전 정책을 쓰는 것이다.
        self.request("/api/policy", json_body={"files": "block"})
        self.assertNotEqual(self.app.policy_version, current)
        self.assertEqual(self.devices()["kim"]["policy"], current)
        # 이상한 값은 적지 않는다. 알려 주지 않으면 전의 값을 그대로 둔다.
        self.request(url + "?v=%3Cb%3E&p=zzz")
        self.assertEqual((self.devices()["kim"]["version"], self.devices()["kim"]["policy"]), ("0.9.0", current))
        self.assertTrue(server.newer("0.10.0", "0.9.9") and not server.newer("0.9.0", "0.9.0"))

    def test_the_shared_address_has_one_line_per_account(self):
        shared = self.base + "/policy/" + self.app.settings["report_key"]
        self.request(shared + "?account=lee&v=0.8.0")
        self.request(shared + "?account=lee")
        self.request(shared)  # 이름이 없으면 적을 데가 없다.
        self.store.touch("old", time.time() - 3 * 86400)  # 이 표를 두기 전부터 접속하던 계정
        self.login()
        d = self.devices()
        self.assertEqual(sorted(d), ["lee", "old"])
        self.assertEqual((d["lee"]["shared"], d["lee"]["id"], d["lee"]["version"]), (True, "", "0.8.0"))
        self.assertEqual((d["old"]["shared"], d["old"]["days"], d["old"]["version"]), (True, 3, ""))
        self.assertEqual(self.data()["devices"][0]["name"], "old")  # 오래된 것부터

    def test_addresses_can_be_replaced(self):
        kim = self.enroll("kim")
        old_join, old_shared = self.app.settings["join_key"], self.report_url
        self.request(old_shared.replace("/report/", "/policy/") + "?account=lee")
        self.store.touch("old")  # 이 표를 두기 전부터 접속하던 계정
        self.login()
        status, result = self.manage(op="join_key")
        self.assertEqual((status, result["joinUrl"]), (200, self.app.join_url))
        self.assertEqual(self.request("/join/" + old_join)[0], 404)
        self.assertEqual(self.request("/join/" + self.app.settings["join_key"])[0], 200)
        self.assertEqual((self.report(url=kim), self.report(url=old_shared)), (204, 204))  # 이미 넣은 확장은 그대로 쓴다.
        self.assertEqual(self.manage(op="report_key")[0], 200)
        self.assertEqual((self.report(url=kim), self.report(url=old_shared)), (204, 404))
        self.assertEqual(sorted(self.devices()), ["kim"])
        # 새 공용 주소로 다시 접속하면 목록에 다시 나온다.
        self.request(self.app.report_url.replace("/report/", "/policy/") + "?account=lee")
        self.assertEqual(sorted(self.devices()), ["kim", "lee"])
        saved = json.loads((self.directory / "server.json").read_text("utf-8"))
        self.assertEqual((saved["join_key"], saved["report_key"]),
                         (self.app.settings["join_key"], self.app.settings["report_key"]))
        self.assertEqual([r[3] for r in self.store.audit({}) if r[3].endswith("_key")], ["report_key", "join_key"])

    def test_unused_keys_are_removed_and_there_is_a_limit(self):
        now = time.time()
        key = self.store.enroll("kim", now=now - 40 * 86400)
        used = self.store.enroll("lee", now=now - 40 * 86400)
        self.store.contact(server.device_id(used), "lee", now=now - 39 * 86400)
        self.store.purge(now)
        self.assertEqual((self.store.owner(key), self.store.owner(used)), (None, "lee"))
        with mock.patch.object(server, "MAX_DEVICES", 1):
            with self.assertRaises(ValueError):
                self.store.enroll("park")
            path = "/join/%s/extension.zip?account=park" % self.app.settings["join_key"]
            self.assertEqual(self.request(path)[0], 400)


class Books(Http):
    """사내 사전. 금칙어를 묶음으로 나누고 묶음마다 받을 PC를 정한다."""

    def save(self, **policy):
        status, _, raw = self.request("/api/policy", json_body=policy)
        return status, json.loads(raw)

    def fetch(self, report_url, query=""):
        return json.loads(self.request(report_url.replace("/report/", "/policy/") + query)[2])

    def test_a_bundle_goes_only_to_the_chosen_pcs(self):
        kim, lee = self.enroll("kim"), self.enroll("lee")
        self.login()
        status, about = self.save(words=["공통어"], books=[
            {"name": "프로젝트", "words": ["가온", "Gaon"], "to": ["kim", "kim", ""], "some": True},
            {"name": "용어", "words": ["사내망", "공통어"]},
            {"name": "", "words": []},  # 비워 둔 묶음은 버린다.
        ])
        self.assertEqual(status, 200)
        self.assertEqual(about["books"], [{"name": "프로젝트", "words": ["가온", "Gaon"], "to": ["kim"]},
                                          {"name": "용어", "words": ["사내망", "공통어"], "to": []}])
        self.assertEqual(about["accounts"], ["kim", "lee"])
        mine, others = self.fetch(kim), self.fetch(lee)
        self.assertEqual(mine["words"], ["공통어", "가온", "Gaon", "사내망"])
        self.assertEqual(others["words"], ["공통어", "사내망"])
        self.assertNotEqual(mine["version"], others["version"])
        # 확장은 묶음의 이름도, 누가 받는지도 알지 못한다.
        self.assertEqual(sorted(mine), ["actions", "codeReport", "collect", "combos", "files", "limit", "version", "words"])
        # 공용 주소에서는 이름을 확장이 알려 준다. kim이라고 해도 주지 않는다.
        self.assertEqual(self.fetch(self.report_url, "?account=kim"), others)
        # 새로 내려받는 설치 파일에도 그 PC가 받을 말만 넣는다.
        path = "/join/%s/extension.zip?account=%s" % (self.app.settings["join_key"], "lee")
        deploy = json.loads(zipfile.ZipFile(io.BytesIO(self.request(path)[2])).read("garigae-extension/deploy.json"))
        self.assertEqual(deploy["policy"], others)

    def test_each_pc_is_compared_with_its_own_policy(self):
        kim, lee = self.enroll("kim"), self.enroll("lee")
        self.login()
        self.save(books=[{"name": "프로젝트", "words": ["가온"], "to": ["kim"]}])
        for url in (kim, lee):
            self.fetch(url, "?v=0.9.1&p=" + self.fetch(url)["version"])
        d = self.devices()
        self.assertEqual((d["kim"]["policy"], d["lee"]["policy"]), (d["kim"]["expected"], d["lee"]["expected"]))
        self.assertNotEqual(d["kim"]["expected"], d["lee"]["expected"])
        self.assertEqual(d["lee"]["expected"], self.data()["policyVersion"])
        # 묶음을 바꾸면 그 묶음을 받는 PC만 정책이 달라진다.
        self.save(books=[{"name": "프로젝트", "words": ["가온", "한빛"], "to": ["kim"]}])
        d = self.devices()
        self.assertNotEqual(d["kim"]["policy"], d["kim"]["expected"])
        self.assertEqual(d["lee"]["policy"], d["lee"]["expected"])

    def test_the_log_counts_words_but_does_not_name_them(self):
        self.login()
        self.save(books=[{"name": "프로젝트", "words": ["가온", "한빛"], "to": ["kim"]}])
        self.save(books=[{"name": "프로젝트", "words": ["가온"], "to": []}, {"name": "용어", "words": ["사내망"]}])
        self.save(books=[{"name": "용어", "words": ["사내망"]}])
        log = [row[4] for row in self.store.audit({"event": "policy"})]
        self.assertEqual(log, ["사내 사전 '프로젝트' 삭제",
                               "사내 사전 '프로젝트': 말 2개 → 1개, 받는 PC 1대 → 모든 PC, 사내 사전 '용어' 추가 (말 1개, 받는 PC 모든 PC)",
                               "사내 사전 '프로젝트' 추가 (말 2개, 받는 PC 1대)"])
        self.assertNotIn("가온", " ".join(log))
        # 월간 보고서의 금칙어 수에는 묶음의 말도 들어간다.
        self.save(words=["공통어", "사내망"], books=[{"name": "용어", "words": ["사내망", "가온"]}])
        month = json.loads(self.request("/api/monthly?month=" + datetime.now().strftime("%Y-%m"))[2])
        self.assertEqual(month["words"], 3)

    def test_bundles_are_checked(self):
        self.login()
        many = ["말%03d" % i for i in range(150)]
        for books, message in (
            ("x", "형식"),
            ([{"name": "이름", "words": "x"}], "형식"),
            ([{"name": "", "words": ["가온"]}], "이름을 적으세요"),
            ([{"name": "같음", "words": ["가온"]}, {"name": "같음", "words": ["한빛"]}], "이름이 같은"),
            ([{"name": "프로젝트", "words": ["가온"], "to": [], "some": True}], "받을 PC를 고르세요"),
            ([{"name": "프로젝트", "words": ["가"]}], ""),  # 금칙어의 길이 규칙을 그대로 따른다.
            ([{"name": "묶음%d" % i, "words": ["가온"]} for i in range(21)], "20개까지"),
            ([{"name": "큰 묶음", "words": many, "to": ["kim"]}, {"name": "둘째", "words": ["단어%02d" % i for i in range(60)],
              "to": ["kim", "lee"]}], "kim PC에 210개"),
            ([{"name": "큰 묶음", "words": many}, {"name": "둘째", "words": ["단어%02d" % i for i in range(60)]}], "모든 PC에 210개"),
        ):
            with self.subTest(message=message):
                status, body = self.save(books=books)
                self.assertEqual(status, 400)
                self.assertIn(message, body["error"])
        self.assertNotIn("policy", self.app.settings)
        # lee는 60개만 받으므로 괜찮다. kim도 200개까지는 받는다.
        self.assertEqual(self.save(books=[{"name": "큰 묶음", "words": many[:140], "to": ["kim"]},
                                          {"name": "둘째", "words": ["단어%02d" % i for i in range(60)]}])[0], 200)

    def test_viewers_do_not_see_bundles(self):
        self.login()
        self.save(books=[{"name": "프로젝트", "words": ["가온"]}])
        self.request("/api/users", json_body={"op": "add", "name": "view", "role": "viewer", "password": PASSWORD})
        self.assertEqual(self.login(user="view"), 200)
        about = json.loads(self.request("/api/policy")[2])
        self.assertEqual((about["books"], about["words"]), ([], []))
        self.assertNotIn("accounts", about)


class Checkup(Http):
    """보안 점검. 서버가 설정을 살펴보고, 점검한 사실과 고친 것을 접속 기록에 남긴다."""

    def checkup(self, body=None):
        status, _, raw = self.request("/api/checkup", json_body=body)
        self.assertEqual(status, 200)
        return json.loads(raw)

    def states(self):
        return {item["id"]: item["state"] for item in self.checkup()["items"]}

    def current(self):
        """공용 주소로 설치한 PC 한 대가 지금의 확장과 정책을 쓰고 있다."""
        self.request(self.report_url.replace("/report/", "/policy/") + "?account=kim&v=%s&p=%s"
                     % (server.extension_version(), self.app.policy_version))

    def test_only_admins_see_it(self):
        self.assertEqual(self.request("/api/checkup")[0], 401)
        self.assertEqual(self.request("/api/checkup", json_body={})[0], 401)
        self.assertIn("<title>로그인 - 가리개 DLP", self.request("/checkup")[2].decode("utf-8"))
        self.login()
        page = self.request("/checkup")[2].decode("utf-8")
        self.assertIn("<title>보안 점검 - 가리개 DLP", page)
        self.assertNotIn("{{", page)
        self.request("/api/users", json_body={"op": "add", "name": "view", "role": "viewer", "password": PASSWORD})
        self.assertEqual(self.login(user="view"), 200)
        self.assertEqual(self.request("/api/checkup")[0], 403)
        self.assertEqual(self.request("/api/checkup", json_body={})[0], 403)
        self.assertIn("<title>현황판 - 가리개 DLP", self.request("/checkup")[2].decode("utf-8"))
        self.assertEqual(json.loads(self.request("/api/alerts")[2])["alerts"], [])  # 열람자에게는 점검하라고 알리지 않는다.

    def test_a_new_server_only_lacks_pcs(self):
        self.login()
        self.app.settings["collect"] = "basic"  # 새 서버의 기본값
        data = self.checkup()
        self.assertEqual({i["id"]: i["state"] for i in data["items"] if i["state"] != "ok"}, {"backup": "note", "devices": "warn"})
        self.assertEqual((data["last"], data["history"], len(data["manual"])), (None, [], 5))
        for item in data["items"]:
            self.assertEqual(bool(item["fix"]), item["state"] in ("warn", "bad"), item)

    def test_finds_what_needs_fixing(self):
        self.login()
        # 직원 PC: 공용 주소, 예전 버전, 정책을 받지 못함, 오래 접속하지 않음
        self.current()
        self.request(self.enroll("old").replace("/report/", "/policy/") + "?v=0.1.0&p=" + "0" * 12)
        self.request(self.enroll("late").replace("/report/", "/policy/") + "?v=%s&p=%s" % (server.extension_version(), "0" * 12))
        self.store.touch("gone", time.time() - 8 * 86400)
        # 정책과 설정
        self.request("/api/policy", json_body={"actions": {"EMAIL": "allow", "NAME": "allow"}, "files": "allow"})
        self.app.settings.update(keep_days=0, collect="detail", backup_keep=0)
        items = {item["id"]: item for item in self.checkup()["items"]}
        # 정책을 바꿨으니 조금 전까지 맞던 PC도 아직 받지 못한 것이다.
        for key, count in (("shared", 2), ("outdated", 1), ("behind", 2), ("quiet", 1), ("devices", 4)):
            self.assertIn("%d대" % count, items[key]["text"], key)
        self.enroll("waiting")  # 내려받기만 한 PC는 예전 버전으로도, 조용한 PC로도 세지 않는다.
        items["devices"]["text"] = items["devices"]["text"].replace("4대", "5대")
        self.assertEqual(self.checkup()["items"], list(items.values()))
        self.assertEqual({key: item["state"] for key, item in items.items() if item["state"] != "ok"}, {
            "shared": "warn", "outdated": "warn", "behind": "warn", "quiet": "warn", "allow": "warn", "files": "warn",
            "keep": "warn", "collect": "note", "backup": "bad"})
        self.assertIn("이메일, 이름", next(i["text"] for i in self.checkup()["items"] if i["id"] == "allow"))
        # 백업: 같은 디스크에 있으면 알린다.
        self.app.settings["backup_keep"] = 7
        self.app.backup("admin")
        self.assertEqual(self.states()["backup"], "warn")
        with mock.patch.object(server, "_same_disk", return_value=False):
            self.assertEqual(self.states()["backup"], "ok")
        self.app.backup_error = "백업하지 못했습니다."
        self.assertEqual(self.states()["backup"], "bad")
        # 접속 기록을 누가 고쳤다.
        with self.store.lock, self.store.db:
            self.store.db.execute("UPDATE audit SET detail = 'x' WHERE id = (SELECT MIN(id) FROM audit)")
        self.assertEqual(self.states()["audit"], "bad")

    def test_a_server_on_the_office_network(self):
        states = lambda: {item["id"]: item["state"] for item in self.app.checkup()}
        self.app.settings["host"] = "0.0.0.0"
        with mock.patch.object(server, "_lan_address", return_value="192.168.0.10"):
            self.app.note_address()
            self.assertEqual((states()["https"], states()["address"]), ("bad", "ok"))
        with mock.patch.object(server, "_lan_address", return_value="192.168.0.99"):
            self.assertEqual(states()["address"], "bad")
        self.app.scheme = "https"
        self.assertEqual(states()["https"], "ok")
        for left, state in ((-1, "bad"), (20, "warn"), (400, "ok")):
            with mock.patch.object(server.App, "cert_days", left):
                self.assertEqual(states()["cert"], state)

    def test_a_record_says_what_was_fixed(self):
        self.login()
        alerts = lambda: [a["href"] for a in json.loads(self.request("/api/alerts")[2])["alerts"]]
        self.assertEqual(alerts(), ["/checkup"])
        self.app.settings["keep_days"] = 0
        data = self.checkup({"manual": ["notice", "offsite", "없는 것"]})
        self.assertEqual(data["history"][0][1:], [
            "admin", "고칠 것 2건: 내역 보관 기간, 확장을 설치한 PC · 직접 확인 2/5: 고지와 동의, 백업 따로 보관"])
        self.assertTrue(data["last"])
        self.assertEqual(alerts(), [])
        # 고친 뒤에 다시 기록하면 무엇을 고쳤는지 남는다.
        self.app.settings["keep_days"] = 90
        self.current()
        data = self.checkup({})
        self.assertEqual(data["history"][0][2], "고칠 것 1건: 공용 주소를 쓰는 PC · 고침: 내역 보관 기간, 확장을 설치한 PC · 직접 확인 0/5")
        self.assertEqual([row[3] for row in self.store.audit({"event": "checkup"})], ["checkup", "checkup"])
        self.assertTrue(self.store.audit_ok())
        self.assertEqual(self.request("/api/checkup", json_body={"manual": "notice"})[0], 400)
        # 월간 보고서에 마지막 점검일과 남은 것의 수가 나온다.
        month = json.loads(self.request("/api/monthly?month=" + datetime.now().strftime("%Y-%m"))[2])
        self.assertEqual(month["checkup"], {"day": datetime.now().strftime("%Y-%m-%d"), "open": 1})
        # 한 달이 지나면 다시 알린다.
        self.app.settings["checkup"]["at"] -= 31 * 86400
        self.assertEqual(alerts(), ["/checkup"])
        self.assertIn("31일", json.loads(self.request("/api/alerts")[2])["alerts"][0]["text"])


class Policy(Http):
    def setUp(self):
        super().setUp()
        self.policy_url = self.report_url.replace("/report/", "/policy/")

    def test_everything_is_masked_until_an_admin_decides(self):
        status, headers, body = self.request(self.policy_url + "?account=kim")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Access-Control-Allow-Origin"], "*")
        policy = json.loads(body)
        self.assertEqual(policy, {"actions": {label: "mask" for label in server.LABELS}, "files": "warn", "words": [],
                                  "collect": "detail", "limit": 0, "combos": [], "codeReport": False,
                                  "version": self.app.policy_version})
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
        self.assertIn("가리지 않음", self.request("/export.csv")[2].decode("utf-8-sig"))

    def test_rejects_bad_policy(self):
        self.login()
        for bad in ({"actions": {"PHONE": "nope"}}, {"actions": {"NOPE": "mask"}}, {"actions": []},
                    {"words": "가온"}, {"files": "mask"}, {"files": []}, {"words": ["가"]}, {"words": ["가" * 51]}, {"words": [1]},
                    {"words": ["말%d" % i for i in range(201)]}):
            with self.subTest(str(bad)[:40]):
                status, _, body = self.request("/api/policy", json_body=bad)
                self.assertEqual(status, 400)
                self.assertTrue(json.loads(body)["error"])
        self.assertNotIn("policy", self.app.settings)

    def test_count_and_combination_rules(self):
        self.login()
        before = self.app.policy_version
        status, _, body = self.request("/api/policy", json_body={"limit": 10, "combos": ["id", "contact"]})
        self.assertEqual(status, 200)
        about = json.loads(body)
        self.assertEqual((about["limit"], about["combos"]), (10, ["contact", "id"]))
        self.assertEqual(sorted(about["comboNames"]), sorted(server.COMBOS))
        self.assertEqual((about["minLimit"], about["maxLimit"], about["personal"]), (2, 1000, list(server.PERSONAL)))
        # 확장이 받아 가고, 정책의 번호도 바뀐다.
        policy = json.loads(self.request(self.policy_url + "?account=lee")[2])
        self.assertEqual((policy["limit"], policy["combos"]), (10, ["contact", "id"]))
        self.assertNotEqual(policy["version"], before)
        self.request("/api/policy", json_body={"limit": 0, "combos": ["contact", "id"], "actions": {"PHONE": "warn"}})
        details = [row["detail"] for row in json.loads(self.request("/api/audit")[2])["rows"] if row["event"] == "policy"]
        self.assertEqual(details[:2], [
            "전화번호: 가리기 → 물어보기, 한 번에 보내는 개인정보: 10건 이상 막기 → 쓰지 않음",
            "한 번에 보내는 개인정보: 쓰지 않음 → 10건 이상 막기, 이름과 연락처(전화번호, 이메일)가 같은 줄에 있으면 막기: 켬, "
            "이름과 주민등록번호·여권번호·운전면허번호가 같은 줄에 있으면 막기: 켬"])
        for bad in ({"limit": 1}, {"limit": 1001}, {"limit": -5}, {"limit": "10"}, {"limit": 2.5}, {"limit": True},
                    {"combos": "contact"}, {"combos": ["nope"]}, {"combos": [1]}):
            with self.subTest(str(bad)):
                status, _, body = self.request("/api/policy", json_body=bad)
                self.assertEqual(status, 400)
                self.assertTrue(json.loads(body)["error"])
        # 예전에 저장한 정책에는 이 항목이 없다. 그때는 쓰지 않는 것이다.
        self.app.settings["policy"] = {"actions": {"PHONE": "block"}}
        self.assertEqual((self.app.policy["limit"], self.app.policy["combos"]), (0, []))

    def test_past_records_for_a_change(self):
        now = time.time()
        phone = ("PHONE", "010-****-0000", "masked")
        self.app.store.add("kim", "chatgpt.com", "1.1.1.1", [phone, phone, ("EMAIL", "k***@x.com", "masked")], now=now - 86400)
        self.app.store.add("lee", "claude.ai", "1.1.1.2", [phone, ("API_KEY", "sk-…", "blocked")], now=now - 2 * 86400)
        self.app.store.add("kim", "chatgpt.com", "1.1.1.1", [phone], now=now - 40 * 86400)  # 기간 밖
        self.app.store.add("", "chatgpt.com", "1.1.1.3", [("FILE", "2", "blocked")], now=now)
        self.assertEqual(self.request("/api/impact")[0], 401)
        self.login()
        status, _, body = self.request("/api/impact")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["days"], 30)
        self.assertEqual(data["kinds"]["PHONE"], {"sends": 2, "accounts": 2, "findings": 3})
        self.assertEqual(data["kinds"]["EMAIL"], {"sends": 1, "accounts": 1, "findings": 1})
        self.assertEqual(data["kinds"]["API_KEY"]["sends"], 1)
        # 보고 하나에 든 개인정보의 수. 키와 파일은 세지 않는다.
        self.assertEqual(data["sizes"], {"3": 1, "1": 1})
        self.assertNotIn("0000", json.dumps(data["sizes"]) + json.dumps(list(data["kinds"])))
        # 내역을 그보다 짧게 두면 남아 있는 날만큼만 센다.
        self.app.settings["keep_days"] = 7
        self.assertEqual(json.loads(self.request("/api/impact")[2])["days"], 7)

    def test_past_records_without_accounts(self):
        self.app.store.add("kim", "chatgpt.com", "1.1.1.1", [("PHONE", "x", "masked")] * 2, collect="stat")
        self.app.store.add("lee", "chatgpt.com", "1.1.1.2", [("PHONE", "x", "masked")], collect="stat")
        self.login()
        data = json.loads(self.request("/api/impact")[2])
        self.assertEqual(data["kinds"]["PHONE"], {"sends": 2, "accounts": 0, "findings": 3})

    def test_the_policy_page_checks_in_the_browser(self):
        self.assertEqual(self.request("/rules.js")[0], 401)
        self.login()
        status, headers, body = self.request("/rules.js")
        self.assertEqual((status, headers["Content-Type"]), (200, "text/javascript; charset=utf-8"))
        self.assertEqual(body, (server.extension_dir() / "rules.js").read_bytes())
        page = self.request("/policy")[2].decode("utf-8")
        self.assertRegex(page, r'<script nonce="[^"]+" src="/rules\.js"></script>')
        # 시험해 보는 글을 서버로 보내는 길이 없다. 정책을 저장할 때 보내는 것은 화면에서 고른 값뿐이다.
        self.assertNotIn("try-text", page.split("async function call")[1].split("</script>")[0].replace('closest("#try-text")', ""))
        self.app.change_user("add", "viewer", "admin", role="viewer", password="viewer-pass-1")
        self.login("viewer-pass-1", "viewer")
        self.assertEqual(self.request("/rules.js")[0], 403)
        self.assertEqual(self.request("/api/impact")[0], 403)

    def test_presets_fill_the_form(self):
        self.login()
        presets = {p["id"]: p for p in json.loads(self.request("/api/policy")[2])["presets"]}
        self.assertEqual(list(presets), ["office", "clinic", "tax", "shop", "dev"])
        for preset in presets.values():
            self.assertEqual(sorted(preset["actions"]), sorted(server.LABELS[:-1] + ["WORD"]))
            self.assertTrue(set(preset["actions"].values()) <= set(server.ACTIONS))
            self.assertNotIn("allow", preset["actions"].values())  # 추천은 어떤 종류도 검사에서 빼지 않는다.
            self.assertIn(preset["files"], ("warn", "strict"))
            self.assertTrue(preset["name"] and preset["note"])
            # 화면이 채운 값을 그대로 저장할 수 있다.
            self.assertEqual(self.request("/api/policy", json_body={"actions": preset["actions"], "files": preset["files"]})[0], 200)
        self.assertEqual(set(presets["office"]["actions"].values()), {"mask"})
        self.assertEqual([presets["clinic"]["actions"][label] for label in ("RRN", "PASSPORT", "DRIVER", "NAME")],
                         ["block", "block", "block", "mask"])
        self.assertEqual((presets["dev"]["actions"]["PRIVATE_KEY"], presets["dev"]["actions"]["EMAIL"]), ("block", "warn"))

    def test_broken_file_masks_everything(self):
        self.app.settings["policy"] = {"actions": {"PHONE": "allow", "X": "allow"}}
        self.assertEqual(set(self.app.policy["actions"].values()), {"mask"})

    def test_pages(self):
        for path in ("/policy", "/monthly", "/notice"):
            self.assertIn("<title>로그인 - 가리개 DLP", self.request(path)[2].decode("utf-8"))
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


class Files(Http):
    def test_policy(self):
        self.login()
        self.assertEqual(self.request("/api/policy", json_body={"files": "strict"})[0], 200)
        self.assertEqual(self.app.policy["files"], "strict")
        self.assertEqual(self.request("/api/policy", json_body={"files": "block"})[0], 200)
        self.assertEqual(self.app.policy["files"], "block")
        self.assertEqual(json.loads(self.request("/policy/" + self.app.settings["report_key"])[2])["files"], "block")
        self.assertIn("첨부 파일: 검사한 파일만 → 막기", [row[4] for row in self.store.audit({})])
        month = datetime.now().strftime("%Y-%m")
        self.assertEqual(json.loads(self.request("/api/monthly?month=" + month)[2])["files"], "block")

    def attach(self, account, result="kept", value="파일 2개"):
        return self.report(dict(REPORT, account=account, findings=[{"category": "FILE", "value": value, "result": result}]))

    def test_attachments_are_counted_apart(self):
        self.report()
        for account, result in (("kim", "kept"), ("kim", "blocked"), ("lee", "kept"), ("kim", "kept"),
                                ("lee", "masked"), ("lee", "unread"), ("lee", "unread")):
            self.assertEqual(self.attach(account, result), 204)
        self.login()
        d = self.data()
        self.assertEqual((d["totals"]["findings"], d["totals"]["events"], d["totals"]["accounts"], d["rows"]), (2, 1, 1, 9))
        self.assertEqual(d["files"], [{"masked": 1, "kept": 1, "unread": 2, "blocked": 0, "name": "lee"},
                                      {"masked": 0, "kept": 2, "unread": 0, "blocked": 1, "name": "kim"}])
        self.assertEqual(sum(day["count"] for day in d["daily"]), 2)
        self.assertNotIn("FILE", d["options"]["category"] + [c["name"] for c in d["categories"]])
        self.assertIn("lee", d["options"]["account"])
        self.assertEqual(d["recent"][0]["category"], "FILE")
        d = self.data("?days=7&account=lee&category=PHONE")
        self.assertEqual(([f["name"] for f in d["files"]], d["recent"], d["rows"]), (["lee"], [], 0))
        text = self.request("/export.csv?days=7")[2].decode("utf-8-sig")
        results = [line.split(",")[-1] for line in text.splitlines() if "파일 2개" in line]
        self.assertEqual({r: results.count(r) for r in set(results)},
                         {"원본 첨부": 3, "가려서 첨부": 1, "검사 못 한 파일 첨부": 2, "첨부 차단": 1})
        m = json.loads(self.request("/api/monthly?month=" + datetime.now().strftime("%Y-%m"))[2])
        self.assertEqual(m["fileCounts"], {"masked": 1, "kept": 3, "unread": 2, "blocked": 1})
        self.assertEqual((sum(m["totals"].values()), sum(s["count"] for s in m["sites"])), (2, 2))
        self.assertNotIn("FILE", [c["name"] for c in m["categories"]])

    def test_pages_carry_the_mark(self):
        body = self.request("/login")[2]
        body = body if isinstance(body, bytes) else body.encode()
        self.assertIn(b'mask: url("data:image/png;base64,', body)
        self.assertNotIn(b"{{", body)

    def test_inner_pages_share_the_menu(self):
        self.login()
        self.request("/api/company", json_body={"company": "</script><b>가리개"})
        for path in ("/", "/policy", "/monthly", "/notice", "/admin"):
            text = self.request(path)[2]
            text = text.decode() if isinstance(text, bytes) else text
            self.assertIn('id="side"', text)
            self.assertNotIn("{{", text)
            self.assertNotIn("</script><b>", text)

    def test_chosen_period(self):
        self.login()
        today = date.today()
        start, stop = today - timedelta(days=9), today - timedelta(days=5)
        d = self.data(f"?from={start}&to={stop}")
        self.assertEqual((d["days"], d["daily"][0]["day"], d["daily"][-1]["day"]), (5, str(start), str(stop)))
        self.assertEqual(self.data(f"?from={start}&to={today + timedelta(days=9)}")["days"], 10)  # 앞날은 뺀다
        for wrong in ("from=x&to=y", f"from={stop}&to={start}", "from=9999-12-31&to=9999-12-31"):
            self.assertEqual(self.data("?" + wrong)["days"], 30)

    def test_alerts(self):
        self.assertEqual(self.request("/api/alerts")[0], 401)
        self.login()
        alerts = lambda: json.loads(self.request("/api/alerts")[2])["alerts"]
        self.assertEqual([a["href"] for a in alerts()], ["/checkup"])  # 보안 점검을 한 적이 없다.
        self.app.record_checkup([])
        self.assertEqual(alerts(), [])
        self.store.touch("lee", time.time() - 8 * 86400)
        self.app.backup_error = "백업하지 못했습니다."
        self.assertEqual([a["href"] for a in alerts()], ["/#extension", "/admin#system"])

    def test_quiet_devices(self):
        now = time.time()
        for account, days in (("kim", 0), ("lee", 7), ("lee", 9), ("park", 6)):
            self.store.touch(account, now - days * 86400)
        self.login()
        d = self.data()
        self.assertEqual([(x["name"], x["days"]) for x in d["devices"]], [("lee", 7), ("park", 6), ("kim", 0)])
        self.assertEqual(d["quietDays"], 7)

    def test_only_files_can_be_unread(self):
        self.assertEqual(self.attach("kim", "unread"), 204)
        self.assertEqual(self.attach("kim", "opened"), 400)
        body = dict(REPORT, findings=[{"category": "PHONE", "value": "010-****-5678", "result": "unread"}])
        self.assertEqual(self.report(body), 400)

    def test_old_policy_asks(self):
        self.app.settings["policy"] = {"actions": {"PHONE": "block"}, "words": []}
        self.assertEqual((self.app.policy["files"], self.app.policy["actions"]["PHONE"]), ("warn", "block"))

    def test_same_choices_as_the_extension(self):
        text = (server.extension_dir() / "settings.js").read_text("utf-8")
        found = re.search(r"FILE_ACTIONS = (\[.*?\])", text).group(1)
        self.assertEqual(json.loads(found), list(server.FILE_NAMES))


class Users(Http):
    def setUp(self):
        super().setUp()
        self.login()

    def op(self, op, name, **more):
        return self.request("/api/users", json_body=dict(more, op=op, name=name))[0]

    def log(self):
        return [(row[1], row[3], row[4]) for row in self.store.audit({})]

    def test_old_password_becomes_admin(self):
        self.assertEqual(self.app.users["admin"]["role"], "admin")
        self.assertNotIn("password", self.app.settings)

    def test_viewer_sees_but_cannot_change(self):
        self.app.set_policy(server.clean_policy({"words": ["가온"]}))
        self.assertEqual(self.op("add", "김열람", role="viewer", password=PASSWORD), 200)
        self.report()
        self.assertEqual(self.login(user="김열람"), 200)
        d = self.data()
        self.assertEqual((d["admin"], d["user"], d["joinUrl"], d["reportUrl"]), (False, "김열람", None, None))
        for path in ("/", "/monthly", "/notice", "/admin"):
            self.assertEqual(self.request(path)[0], 200)
        self.assertIn("<title>현황판 - 가리개 DLP", self.request("/policy")[2].decode("utf-8"))
        about = json.loads(self.request("/api/policy")[2])
        self.assertEqual((about["words"], about["wordCount"]), ([], 1))
        for path in ("/api/audit", "/audit.csv"):
            self.assertEqual(self.request(path)[0], 403)
        for path in ("/api/policy", "/api/company", "/api/retention", "/api/backup", "/api/users"):
            self.assertEqual(self.request(path, json_body={"op": "add", "name": "x", "role": "admin", "password": PASSWORD})[0], 403, path)
        self.assertNotIn("users", json.loads(self.request("/api/admin")[2]))
        self.assertNotIn(self.app.settings["report_key"], json.dumps(d))

    def test_changes_take_effect_at_once(self):
        self.op("add", "lee", role="admin", password=PASSWORD)
        admin = self.cookie
        self.login(user="lee")
        lee, self.cookie = self.cookie, admin
        self.assertEqual(self.op("role", "lee", role="viewer"), 200)
        self.cookie = lee
        self.assertEqual(self.request("/api/data")[0], 401)  # 다시 로그인해야 한다
        self.login(user="lee")
        lee = self.cookie
        self.assertEqual(self.request("/api/audit")[0], 403)
        self.cookie = admin
        self.assertEqual(self.op("delete", "lee"), 200)
        self.cookie = lee
        self.assertEqual(self.request("/api/data")[0], 401)
        self.assertEqual(self.login(user="lee"), 401)

    def test_rejects(self):
        self.assertEqual(self.op("add", "admin", role="viewer", password=PASSWORD), 400)
        for name in ("", "a b", "x" * 31, "<b>", None, 1):
            self.assertEqual(self.op("add", name, role="viewer", password=PASSWORD), 400, name)
        self.assertEqual(self.op("add", "kim", role="root", password=PASSWORD), 400)
        self.assertEqual(self.op("add", "kim", role="viewer", password="short"), 400)
        self.assertEqual(self.op("role", "nobody", role="viewer"), 400)
        self.assertEqual(self.op("nope", "admin"), 400)
        # 마지막 관리자가 사라지지 않게, 자기 계정은 바꾸거나 지울 수 없다.
        self.assertEqual(self.op("delete", "admin"), 400)
        self.assertEqual(self.op("role", "admin", role="viewer"), 400)
        self.assertEqual(list(self.app.users), ["admin"])

    def test_change_own_password(self):
        other = self.cookie
        self.login()
        body = {"current": "wrong-password", "password": "new-password-1"}
        self.assertEqual(self.request("/api/password", json_body=body)[0], 400)
        status, headers, _ = self.request("/api/password", json_body=dict(body, current=PASSWORD))
        self.assertEqual(status, 200)
        self.cookie = other
        self.assertEqual(self.request("/api/data")[0], 401)
        self.cookie = headers["Set-Cookie"].split(";")[0]
        self.assertEqual(self.request("/api/data")[0], 200)
        self.assertEqual((self.login(), self.login("new-password-1")), (401, 200))

    def test_audit(self):
        self.login("wrong-password")
        self.login("비밀번호를-여기에", user="my-secret-password")
        self.login()
        self.data()
        self.data()  # 화면이 스스로 다시 읽는 것은 적지 않는다
        self.data("?days=7&account=kim&category=PHONE")
        self.request("/export.csv?days=7")
        self.request("/api/policy", json_body={"actions": {"PHONE": "block"}, "words": ["프로젝트 가온"]})
        self.request("/api/company", json_body={"company": "가리개상사"})
        self.op("add", "lee", role="viewer", password=PASSWORD)
        self.op("role", "lee", role="admin")
        self.op("delete", "lee")
        self.request("/api/logout", json_body={})
        self.assertEqual(self.log()[::-1], [
            ("admin", "login", ""), ("admin", "login_fail", ""), ("(없는 아이디)", "login_fail", ""), ("admin", "login", ""),
            ("admin", "view", "최근 30일"), ("admin", "view", "최근 7일, 계정 kim, 종류 전화번호"),
            ("admin", "export", "최근 7일, 0건"),
            ("admin", "policy", "전화번호: 가리기 → 막기, 금칙어 0개 → 1개 (추가 1, 삭제 0)"),
            ("admin", "company", "(없음) → 가리개상사"), ("admin", "user_add", "lee (열람자)"),
            ("admin", "user_role", "lee: 열람자 → 관리자"), ("admin", "user_delete", "lee"), ("admin", "logout", ""),
        ])
        self.login()
        rows = json.loads(self.request("/api/audit?event=policy")[2])["rows"]
        self.assertEqual([r["event"] for r in rows], ["policy"])
        text = self.request("/audit.csv?days=1")[2].decode("utf-8-sig")
        self.assertEqual(text.splitlines()[0], "시각,아이디,IP,작업,내용")
        for secret in ("가온", "my-secret-password", PASSWORD):
            self.assertNotIn(secret, text)

    def test_audit_shows_tampering(self):
        for i in range(5):
            self.store.log("admin", "ip", "view", str(i))
        self.assertTrue(self.store.audit_ok())
        self.store.db.execute("DELETE FROM audit WHERE id <= 2")  # 보관 기간이 지나 앞에서부터 지운 것
        self.assertTrue(self.store.audit_ok())
        self.store.db.execute("DELETE FROM audit WHERE id = 4")
        self.assertFalse(self.store.audit_ok())

    def test_audit_shows_edits(self):
        self.store.log("admin", "ip", "export", "a")
        self.store.log("admin", "ip", "logout")
        self.store.db.execute("UPDATE audit SET detail = 'b' WHERE event = 'export'")
        self.assertFalse(self.store.audit_ok())
        self.assertFalse(json.loads(self.request("/api/admin")[2])["auditOk"])

    def test_retention(self):
        body = {"keepDays": 30, "auditDays": 730, "backupKeep": 14}
        self.assertEqual(self.request("/api/retention", json_body=body)[0], 200)
        self.assertEqual((self.store.keep_days, self.store.audit_days, self.app.backup_keep), (30, 730, 14))
        self.assertIn(("admin", "settings", "내역: 90일 → 30일, 접속 기록과 집계: 1095일 → 730일, 백업: 7개 → 14개"), self.log())
        for bad in ({"auditDays": 364}, {"auditDays": "730"}, {"keepDays": -1}, {"backupKeep": 91}, {"keepDays": True}):
            self.assertEqual(self.request("/api/retention", json_body=dict(body, **bad))[0], 400, bad)


def tool():
    try:
        import cryptography  # noqa: F401
    except ImportError:
        return shutil.which("openssl")
    return True


class Code(Http):
    """Claude Code 플러그인을 서버에 연결한 PC."""

    def setUp(self):
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = mock.patch.dict(os.environ, {"GARIGAE_CONFIG": os.path.join(home.name, "config.json")})
        env.start()
        self.addCleanup(env.stop)
        self.copied = mock.Mock()
        patcher = mock.patch.object(clipboard, "write", self.copied)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.join = self.base + "/join/" + self.app.settings["join_key"]
        self.now = time.time()

    def link(self, name="kim-dev", **more):
        return company.link(self.join, name, now=self.now, **more)

    def policy(self, **change):
        self.login()
        self.assertEqual(self.request("/api/policy", json_body=change)[0], 200)
        # 정책은 5분에 한 번 받는다. 시험에서는 바로 받게 한다.
        return company.refresh(company.load(), force=True)

    def ask(self, prompt):
        response = hook.respond(prompt)
        return response and response["reason"]

    def test_links_with_the_install_address(self):
        state = self.link()
        self.assertEqual((state["base"], state["account"], state["link"]), (self.base, "kim-dev", "ok"))
        self.assertNotIn(state["key"], (self.app.settings["report_key"], self.app.settings["join_key"]))
        if os.name != "nt":
            self.assertEqual(company.path().stat().st_mode & 0o777, 0o600)
        self.login()
        row = self.devices()["kim-dev"]
        self.assertEqual((row["name"], row["kind"], row["shared"], row["last"]), ("kim-dev", "code", False, ""))
        audit = json.loads(self.request("/api/audit")[2])["rows"]
        self.assertEqual([(r["user"], r["detail"]) for r in audit if r["event"] == "device_add"], [("(Claude Code 연결)", "kim-dev")])
        # 정책을 받으러 오면 버전과 쓰고 있는 정책의 번호가 보인다.
        company.refresh(company.load(), force=True)
        row = self.devices()["kim-dev"]
        self.assertEqual((row["version"], row["policy"]), (server.__version__, row["expected"]))
        data = self.data()
        self.assertEqual(data["codeVersion"], server.__version__)
        self.assertEqual(self.request("/?")[0], 200)

    def test_rejects_wrong_addresses(self):
        for address, name in ((self.base + "/join/wrongwrongwrong", "kim"), ("ftp://x/join/abcdefgh", "kim"),
                              (self.base + "/report/" + self.app.settings["report_key"], "kim"), ("", "kim"), (self.join, " ")):
            with self.subTest(address):
                with self.assertRaises(company.LinkError):
                    company.link(address, name)
        self.assertIsNone(company.load())
        with mock.patch.object(company, "_request", side_effect=OSError("꺼짐")):
            with self.assertRaisesRegex(company.LinkError, "연결하지 못했습니다"):
                self.link()

    def test_hook_follows_the_company_policy(self):
        self.link()
        self.assertIn("<PHONE_1>", self.ask("번호 010-1234-5678"))  # 받은 정책은 모두 가리기
        self.policy(actions={"PHONE": "block", "EMAIL": "warn", "BRN": "allow"}, words=["프로젝트 가온"], limit=3, combos=["account"])
        self.copied.reset_mock()
        # 막기: 가린 글도 주지 않는다. 값은 안내에 나오지 않는다.
        reason = self.ask("첫 줄\n번호 010-1234-5678 로 연락")
        self.assertIn('· 전화번호: "막기"로 정해져 있습니다. (2번째 줄)\n지운 뒤에 다시 보내세요.', reason)
        self.assertNotIn("5678", reason)
        self.assertNotIn("PHONE_1", reason)
        self.copied.assert_not_called()
        # 물어보기와 금칙어는 가려서 다시 보내게 한다. 검사하지 않는 종류는 그대로 둔다.
        self.assertIn("메일 <EMAIL_1> <WORD_1> 123-45-67891", self.ask("메일 kim@example.com 프로젝트 가온 123-45-67891"))
        self.copied.assert_called_once()
        self.assertIn("· 개인정보가 3건 들어 있습니다. 한 번에 3건 이상은 보낼 수 없습니다.\n줄인 뒤에", self.ask("a@x.com b@x.com c@x.com"))
        self.assertIn("· 이름과 계좌번호가 같은 줄에 있습니다. (1줄)", self.ask("예금주 이름: 김철수 국민은행 123456-04-123456"))
        self.assertIsNone(self.ask("테스트가 왜 실패하는지 봐 줘"))
        # 가린 글을 다시 보내면 지나간다.
        self.assertIsNone(self.ask("메일 <EMAIL_1> <WORD_1>"))

    def test_company_policy_comes_before_local_settings(self):
        from garigae import config
        config.save(["EMAIL"], ["내 금칙어"])
        self.assertIsNone(self.ask("a@x.com"))
        self.link()
        reason = self.ask("a@x.com 내 금칙어")  # 이 PC에서 노출하기로 한 종류도 회사 정책대로 가린다. 내 금칙어는 함께 찾는다.
        self.assertIn("<EMAIL_1> <WORD_1>", reason)
        # 겹치면 엄하게 다루는 쪽을 남긴다.
        self.policy(actions={"WORD": "block", "EMAIL": "warn"}, words=["gaon"])
        self.assertIn('· 금칙어: "막기"로 정해져 있습니다.', self.ask("문의 gaon@corp-mail.co.kr"))
        company.remove()
        self.assertIsNone(self.ask("a@x.com"))

    def test_keeps_the_last_policy_when_the_server_is_down(self):
        self.link()
        self.policy(actions={"PHONE": "block"})
        state = company.load()
        with mock.patch.object(company, "_request", side_effect=OSError("꺼짐")) as request:
            self.assertIn("보낼 수 없는 내용", self.ask("010-1234-5678"))  # 5분이 지나지 않아 묻지 않는다.
            request.assert_not_called()
            state["tried"] = self.now - 400
            company.save(state)
            self.assertIn("보낼 수 없는 내용", self.ask("010-1234-5678"))
            self.assertEqual(request.call_count, 1)
            self.assertEqual(company.load()["link"], "network")
            self.assertIn("보낼 수 없는 내용", self.ask("010-1234-5678"))  # 받지 못했어도 5분 동안은 다시 묻지 않는다.
            self.assertEqual(request.call_count, 1)
            # 오래 받지 못했으면 알려 준다.
            state = company.load()
            state["at"] = time.time() - 3 * 86400
            company.save(state)
            self.assertIn("(회사 서버에 3일째 연결하지 못했습니다. 마지막으로 받은 정책을 씁니다.)", self.ask("010-1234-5678"))
        # 관리자가 연결을 끊어도 마지막 정책으로 막는다.
        self.login()
        self.assertEqual(self.request("/api/devices", json_body={"op": "revoke", "id": self.devices()["kim-dev"]["id"]})[0], 200)
        self.assertEqual(company.refresh(company.load(), force=True)["link"], "refused")
        self.assertIn("보낼 수 없는 내용", self.ask("010-1234-5678"))
        # 파일이 깨졌으면 연결하지 않은 것으로 보고 이 PC의 설정으로 가린다.
        company.path().write_text("{")
        self.assertIn("<PHONE_1>", self.ask("010-1234-5678"))

    def test_reports_only_when_the_admin_turns_it_on(self):
        self.link()
        self.ask("번호 010-1234-5678")
        self.login()
        self.assertEqual(self.data()["recent"], [])
        self.assertEqual(company.load()["outbox"], [])
        # 꺼져 있으면 플러그인이 보내도 남기지 않는다.
        key = company.load()["key"]
        body = {"account": "x", "site": "Claude Code", "findings": [{"category": "PHONE", "value": "010-****-5678", "result": "masked"}]}
        self.assertEqual(self.report(body, self.base + "/report/" + key), 204)
        self.assertEqual(self.data()["recent"], [])

        self.policy(codeReport=True, actions={"RRN": "block"})
        self.ask("번호 010-1234-5678, 메일 a@x.com")
        self.ask("900101-1234567 그리고 b@x.com")
        rows = [(r["account"], r["site"], r["category"], r["value"], r["result"]) for r in self.data()["recent"]]
        self.assertEqual(sorted(rows), [("kim-dev", "Claude Code", "EMAIL", "", "masked"), ("kim-dev", "Claude Code", "PHONE", "", "masked"),
                                        ("kim-dev", "Claude Code", "RRN", "", "blocked")])
        # 값을 보내도 받지 않고, 사이트 이름도 서버가 정한다.
        self.assertEqual(self.report(dict(body, site="chatgpt.com"), self.base + "/report/" + key), 204)
        last = self.data()["recent"][0]
        self.assertEqual((last["site"], last["value"], last["account"]), ("Claude Code", "", "kim-dev"))
        sent = company.load()
        self.assertEqual(sent["outbox"], [])
        for secret in ("1234-5678", "a@x.com", "900101"):
            self.assertNotIn(secret, json.dumps(sent))
        audit = [r["detail"] for r in json.loads(self.request("/api/audit")[2])["rows"] if r["event"] == "policy"]
        self.assertIn("Claude Code의 탐지 보고: 받음", audit[0])

    def test_queues_reports_while_the_server_is_down(self):
        self.link()
        self.policy(codeReport=True)
        real = company._request
        with mock.patch.object(company, "_request", side_effect=OSError("꺼짐")) as request:
            self.ask("a@x.com")  # 연결된 줄 알고 보내 본다.
            self.assertEqual(request.call_count, 1)
            self.ask("b@x.com c@x.com")  # 닿지 않는 동안에는 모아 두기만 한다.
            self.assertEqual(request.call_count, 1)
        queued = company.load()["outbox"]
        self.assertEqual([len(item["findings"]) for item in queued], [1, 2])
        self.assertNotIn("x.com", json.dumps(queued))
        self.assertEqual(sorted(queued[0]), ["account", "findings", "id", "site", "time"])
        # 서버가 받았는데 답을 놓쳤다면 같은 번호로 다시 보낸다. 서버는 한 번만 센다.
        self.assertEqual(real(self.base, "", "POST", "/report/" + company.load()["key"], json.dumps(queued[0]).encode())[0], 204)
        company.refresh(company.load(), force=True)
        self.assertEqual(company.load()["outbox"], [])
        self.login()
        self.assertEqual(self.data()["totals"]["findings"], 3)
        # 오래된 것은 버린다.
        state = company.load()
        state["outbox"] = [dict(queued[0], time="2020-01-01T00:00:00+00:00"), "깨진 것"]
        company.flush(state)
        self.assertEqual(company.load()["outbox"], [])
        self.assertEqual(self.data()["totals"]["findings"], 3)

    def test_notice_and_command(self):
        self.login()
        about = json.loads(self.request("/api/policy")[2])
        self.assertEqual((about["codeReport"], about["codeDevices"]), (False, 0))
        self.link()
        self.assertEqual(json.loads(self.request("/api/policy")[2])["codeDevices"], 1)
        self.assertEqual(self.request("/api/policy", json_body={"codeReport": "yes"})[0], 400)
        devices = json.loads(self.request("/api/data?days=1")[2])
        self.assertEqual(devices["fingerprint"], "")  # HTTPS를 쓰지 않으면 지문이 없다.
        for page, text in (("/", "code-command"), ("/policy", "code-report"), ("/notice", 'id="code"')):
            self.assertIn(text, self.request(page)[2].decode("utf-8"))

    def test_command_line(self):
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            self.assertEqual(cli.main(["link"]), 0)
            self.assertEqual(cli.main(["link", self.join, "--name", "lee-dev"]), 0)
            self.assertEqual(cli.main(["link"]), 0)
            self.assertEqual(cli.main(["link", "--off"]), 0)
            self.assertEqual(cli.main(["link", "--off"]), 0)
        text = out.getvalue()
        self.assertIn("회사 서버에 연결되어 있지 않습니다", text)
        self.assertIn("연결했습니다. 다음 프롬프트부터 회사 정책을 따릅니다.", text)
        self.assertIn("이름: lee-dev", text)
        self.assertIn("서버에 보고하지 않습니다.", text)
        self.assertNotIn(self.app.settings["join_key"], text)
        self.assertTrue(text.rstrip().endswith("연결을 끊었습니다. 이 PC의 설정을 다시 씁니다.\n연결되어 있지 않습니다."))
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            self.assertEqual(cli.main(["link", self.base + "/join/wrongwrongwrong", "--name", "x"]), 2)
        self.assertIn("받지 않습니다", err.getvalue())


@unittest.skipUnless(tool(), "cryptography나 openssl이 필요하다")
class Https(Http):
    def setUp(self):
        self.certs = tempfile.TemporaryDirectory()
        self.addCleanup(self.certs.cleanup)
        self.made = tls.make(Path(self.certs.name), "garigae.example")
        self.cert = Path(self.certs.name) / tls.CERT
        super().setUp()

    def listen(self):
        self.app.scheme, self.app.own_cert = "https", self.cert
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.cert, self.cert.with_name(tls.KEY))
        with mock.patch.object(server, "Server", lambda app, f=server.Server: f(app, context=context)):
            super().listen()
        self.plain, self.base = self.base, self.base.replace("http://", "https://")

    def request(self, path, data=None, json_body=None, cookie=True, follow=False):
        class Stay(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args):
                return None
        trusting = ssl.create_default_context(cafile=str(self.cert))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                             urllib.request.HTTPSHandler(context=trusting), Stay())
        with mock.patch.object(sys.modules[__name__], "OPENER", opener):
            return super().request(path, data, json_body, cookie)

    def test_claude_code_links_with_the_fingerprint(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = mock.patch.dict(os.environ, {"GARIGAE_CONFIG": os.path.join(home.name, "config.json")})
        env.start()
        self.addCleanup(env.stop)
        address = self.app.join_url.replace(":8787", ":%d" % self.server.server_address[1])
        if "127.0.0.1" not in address:
            address = "http://127.0.0.1:%d/start#%s" % (self.server.server_address[1], self.app.settings["join_key"])
        shown = tls.prints(self.cert)["sha256"]
        # 서버가 직접 만든 인증서는 PC가 모른다. 지문을 확인해 주지 않으면 연결하지 않는다.
        asked = []
        with self.assertRaisesRegex(company.LinkError, "--fingerprint"):
            company.link(address, "kim-dev", confirm=lambda seen: asked.append(seen) or False)
        self.assertEqual(asked, [shown])
        with self.assertRaisesRegex(company.LinkError, "지문과 다릅니다"):
            company.link(address, "kim-dev", pin="00" + shown[2:])
        with self.assertRaisesRegex(company.LinkError, "64자리"):
            company.link(address, "kim-dev", pin="AB:CD")
        self.assertIsNone(company.load())
        # HTTPS를 켠 서버에 http의 /join 주소를 넣으면 알려 준다.
        with self.assertRaisesRegex(company.LinkError, "HTTPS를 씁니다"):
            company.link("%s/join/%s" % (self.plain, self.app.settings["join_key"]), "kim-dev")
        state = company.link(address, "kim-dev", pin=shown)
        self.assertEqual((state["base"].split(":")[0], len(state["pin"])), ("https", 64))
        self.assertEqual(company.refresh(state, force=True)["link"], "ok")
        # 물어봤을 때 같다고 답해도 된다.
        self.assertEqual(company.link(address, "lee-dev", confirm=lambda seen: seen == shown)["pin"], state["pin"])
        # 인증서가 바뀌면 정책을 받지 않고 마지막 정책을 쓴다.
        state["pin"] = "0" * 64
        self.assertEqual(company.refresh(state, force=True)["link"], "network")
        self.login()
        self.assertEqual(json.loads(self.request("/api/data?days=1")[2])["fingerprint"], shown)

    def test_works_when_the_certificate_is_trusted(self):
        self.assertEqual(self.report(), 204)
        self.login()
        self.assertEqual(self.data()["totals"]["findings"], 2)
        headers = self.request("/api/login", json_body={"user": "admin", "password": PASSWORD})[1]
        self.assertIn("Secure", headers["Set-Cookie"])
        about = json.loads(self.request("/api/admin")[2])["https"]
        self.assertTrue(about["on"])
        self.assertEqual(about["sha256"], tls.prints(self.cert)["sha256"])
        self.assertIn("127.0.0.1", self.made["names"])
        self.assertIn("garigae.example", self.made["names"])

    def test_plain_requests_only_get_the_certificate(self):
        status, _, body = self.request(self.plain + "/start")
        self.assertEqual(status, 200)
        self.assertIn(tls.prints(self.cert)["sha1"], body.decode("utf-8"))
        self.assertNotIn("{{", body.decode("utf-8"))
        self.assertNotIn(self.app.settings["report_key"], body.decode("utf-8"))
        self.assertEqual(self.request(self.plain + "/garigae.crt")[2], self.cert.read_bytes())
        for path in ("/", "/login", "/api/data", "/tls.key", self.app.report_url[len(self.base):]):
            status, headers, body = self.request(self.plain + path)
            self.assertEqual((status, body), (308, b""), path)
            self.assertEqual(headers["Location"], self.base + path)
        # 예전에 넣은 확장의 보고는 저장하지 않고 HTTPS로 다시 보내게 한다.
        key = "/report/" + self.app.settings["report_key"]
        self.assertEqual(self.request(self.plain + key, json.dumps(REPORT).encode())[0], 308)
        self.assertEqual(self.request(self.plain + "/api/login", json_body={"user": "admin", "password": PASSWORD})[0], 308)
        self.assertEqual(self.store.rows(0, {}), [])

    def test_join_address_keeps_the_key_out_of_plain_requests(self):
        url = urllib.parse.urlsplit(self.app.join_url)
        self.assertEqual((url.scheme, url.path, url.fragment), ("http", "/start", self.app.settings["join_key"]))
        self.assertTrue(self.app.report_url.startswith("https://"))
        # 내려받은 확장의 PC별 보고 주소도 암호화한 주소다.
        body = self.request("/join/%s/extension.zip?account=kim" % self.app.settings["join_key"])[2]
        deploy = json.loads(zipfile.ZipFile(io.BytesIO(body)).read("garigae-extension/deploy.json"))
        self.assertTrue(deploy["reportUrl"].startswith("https://"))
        self.assertEqual(self.report(url=deploy["reportUrl"].replace(urllib.parse.urlsplit(deploy["reportUrl"]).netloc,
                                                                    urllib.parse.urlsplit(self.base).netloc)), 204)

    def test_slow_or_broken_clients_do_not_block_others(self):
        import socket
        port = int(self.base.rsplit(":", 1)[1])
        quiet = socket.create_connection(("127.0.0.1", port))
        self.addCleanup(quiet.close)
        with socket.create_connection(("127.0.0.1", port)) as broken:
            broken.sendall(b"\x16\x03\x01garbage")
        self.assertEqual(self.request("/check")[0], 204)

    def test_openssl_makes_the_same_kind(self):
        program = shutil.which("openssl")
        if not program:
            self.skipTest("openssl이 없다")
        cert, key = tls._with_openssl(program, ["localhost"], ["127.0.0.1"])
        for name, data in ((tls.CERT, cert), (tls.KEY, key)):
            (self.directory / name).write_bytes(data)
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(self.directory / tls.CERT, self.directory / tls.KEY)

    def test_key_is_private(self):
        if os.name == "posix":
            self.assertEqual(self.cert.with_name(tls.KEY).stat().st_mode & 0o777, 0o600)

    def test_bad_host(self):
        for host in ("a b", "x,IP:1.2.3.4", "한글", "a\nb"):
            self.assertRaises(ValueError, tls.names, host)

    def test_trust_commands(self):
        calls = []
        run = lambda cmd, **kw: calls.append(cmd) or mock.Mock(returncode=0)  # noqa: E731
        self.assertTrue(tls.trust(self.cert, "win32", run))
        self.assertTrue(tls.trust(self.cert, "darwin", run))
        self.assertFalse(tls.trust(self.cert, "linux", run))
        self.assertEqual(calls[0], ["certutil", "-user", "-addstore", "Root", str(self.cert)])
        self.assertEqual(calls[1][:2], ["security", "add-trusted-cert"])


class Keeping(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name)

    def open(self, **settings):
        store = server.Store(self.path / "reports.db")
        self.addCleanup(store.close)
        return store, server.App(self.path, dict({"report_key": "k", "password": server.hash_password(PASSWORD)}, **settings), store)

    def test_opening_respects_the_chosen_period(self):
        now = time.time()
        store, _ = self.open(keep_days=0)
        store.add("kim", "chatgpt.com", "ip", [("EMAIL", "a", "masked")], now=now - 200 * 86400)
        store.close()
        store, _ = self.open(keep_days=365)
        self.assertEqual(len(store.rows(0, {})), 1)
        store.close()
        store, _ = self.open()
        self.assertEqual(len(store.rows(0, {})), 0)

    def test_totals_outlive_the_details(self):
        store, app = self.open(keep_days=30)
        now = datetime(2026, 12, 20, 12).timestamp()
        october = datetime(2026, 10, 5, 12).timestamp()
        for account in ("kim", "lee", "kim"):
            store.add(account, "chatgpt.com", "ip", [("PHONE", "a", "kept")], now=october)
        store.purge(now)
        self.assertEqual((store.rows(0, {}), store._query("SELECT * FROM active", [])), ([], []))
        m = store.monthly("2026-10")
        self.assertEqual((m["accounts"], m["totals"]["kept"], m["oldest"]), (2, 3, "2026-10-05"))
        self.assertNotIn("kim", str(store._query("SELECT * FROM stat", []) + store._query("SELECT * FROM month_account", [])))
        store.purge(now + 1200 * 86400)
        self.assertEqual(store.monthly("2026-10")["totals"]["kept"], 0)

    def test_account_is_counted_once_a_month(self):
        store, app = self.open(keep_days=7)
        for day in (1, 2, 20, 31):
            now = datetime(2026, 12, day, 12).timestamp()
            store.purge(now)
            store.touch("kim", now)
        self.assertEqual(store.monthly("2026-12")["accounts"], 1)

    def test_old_records_fill_the_totals(self):
        store, _ = self.open(keep_days=0)
        store.add("kim", "chatgpt.com", "ip", [("PHONE", "a", "masked")], now=datetime(2026, 11, 3).timestamp())
        for table in ("stat", "month_account", "active"):
            store.db.execute("DROP TABLE " + table)
        store.db.commit()
        store.close()
        store, _ = self.open(keep_days=0)
        m = store.monthly("2026-11")
        self.assertEqual((m["accounts"], m["totals"]["masked"]), (1, 1))

    def test_backup_and_restore(self):
        store, app = self.open()
        server.save_settings(self.path, app.settings)
        store.add("kim", "chatgpt.com", "ip", [("PHONE", "a", "masked")])
        result = app.backup("admin")
        file = Path(result["file"])
        self.assertEqual(file.parent, self.path / "backups")
        if os.name == "posix":
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        store.add("kim", "chatgpt.com", "ip", [("PHONE", "b", "masked")])
        store.close()
        with mock.patch("builtins.print"):
            self.assertEqual(backup.main(["--data", str(self.path), "--restore", str(file)]), 0)
        store, _ = self.open()
        self.assertEqual([r[4] for r in store.rows(0, {})], ["a"])
        self.assertEqual(store.audit({})[0][3], "restore")
        self.assertTrue(store.audit_ok())
        aside = next(self.path.glob("before-restore-*"))  # 되돌리기 전의 것도 남아 있다
        self.assertTrue((aside / "reports.db").exists())

    def test_moving_the_server_to_another_pc(self):
        """백업 파일 하나로 다른 PC에 옮긴다. 주소만 같게 해 주면 직원 PC는 손대지 않아도 된다."""
        with mock.patch.object(server, "_lan_address", lambda: "192.168.0.10"):
            store, app = self.open(host="0.0.0.0", join_key="j", collect="basic")
            app.note_address()
            key = store.enroll("kim")
            store.add("kim", "chatgpt.com", "ip", [("PHONE", "", "masked")], collect="basic")
            file = Path(app.backup("admin")["file"])
            store.close()
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        with mock.patch("builtins.print") as said:
            self.assertEqual(backup.main(["--data", other.name, "--restore", str(file)]), 0)
        self.assertIn("192.168.0.10", " ".join(str(call) for call in said.call_args_list))
        moved = server.Store(Path(other.name) / "reports.db")
        self.addCleanup(moved.close)
        settings = server.load_settings(Path(other.name))
        self.assertEqual((settings["report_key"], settings["join_key"], settings["collect"]), ("k", "j", "basic"))
        self.assertEqual(moved.owner(key), "kim")  # PC마다 받은 보고 주소가 그대로 통한다.
        self.assertEqual(len(moved.rows(0, {})), 1)
        self.assertTrue(server.check_password(PASSWORD, settings["users"]["admin"]))
        # 새 PC의 주소가 다르면 알려 준다.
        with mock.patch.object(server, "_lan_address", lambda: "192.168.0.77"):
            self.assertEqual(server.App(Path(other.name), settings, moved).address,
                             {"saved": "192.168.0.10", "now": "192.168.0.77"})

    def test_restore_checks_first(self):
        store, app = self.open()
        server.save_settings(self.path, app.settings)
        good = Path(app.backup("admin")["file"])
        store.close()
        bad = self.path / "bad.zip"
        for names in ({"reports.db": b"x"}, {"reports.db": b"broken" * 500, "server.json": b"{}"},
                      {"reports.db": b"", "server.json": b"[]"}, {"reports.db": b"", "server.json": b"{}", "../evil": b""}):
            with zipfile.ZipFile(bad, "w") as z:
                for name, data in names.items():
                    z.writestr(name, data)
            self.assertRaises(ValueError, backup.restore, self.path, bad)
        bad.write_bytes(good.read_bytes()[:100])
        self.assertRaises(ValueError, backup.restore, self.path, bad)
        self.assertEqual(list(self.path.glob("before-restore-*")), [])

    def test_daily_backup(self):
        store, app = self.open(backup_keep=2)
        now = time.time()
        for hours in (0, 1, 23, 25, 50, 75):
            app.housekeep(now + hours * 3600)
            if hours in (0, 25, 50, 75):  # 파일 이름의 시각은 실제 시각이므로 맞춰 준다
                newest = backup.files(app.backup_folder)[-1]
                stamp = datetime.fromtimestamp(now + hours * 3600).strftime("%Y%m%d-%H%M%S")
                newest.rename(newest.with_name(f"garigae-backup-{stamp}.zip"))
        self.assertEqual(sum(row[3] == "backup" for row in store.audit({})), 4)
        app.settings["backup_keep"] = 0
        app.housekeep(now + 200 * 3600)
        self.assertEqual(sum(row[3] == "backup" for row in store.audit({})), 4)

    def test_backup_failure_is_reported(self):
        store, app = self.open(backup_folder=str(self.path / "file" / "x"))
        (self.path / "file").write_text("폴더가 아니다")
        app.housekeep()
        self.assertIn("백업하지 못했습니다", app.backup_error)
        self.assertEqual(store.audit({})[0][3], "backup_fail")
        app.housekeep()  # 한 시간 안에는 다시 하지 않는다
        self.assertEqual(len(store.audit({})), 1)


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
        self.assertTrue(status["joinUrl"].endswith("/join/" + self.app.settings["join_key"]))

    def test_setup_reopens_the_wizard(self):
        self.assertIsNone(self.app.setup_token)
        status = server.control(self.directory, "setup")
        self.assertEqual(status["setupUrl"], self.base + "/setup?token=" + self.app.setup_token)

    def test_backup(self):
        folder = self.directory / "다른 디스크"
        result = server.control(self.directory, "backup", folder=str(folder))
        self.assertEqual(Path(result["file"]).parent, folder)
        self.assertEqual(self.app.backup_folder, folder)
        self.assertIn("error", server.control(self.directory, "backup", folder="relative") or {"error": 1})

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
