"""관리 서버. 브라우저 확장이 보낸 가림 내역을 받아 저장하고 현황판으로 보여 준다.

표준 라이브러리만 쓴다. 저장은 SQLite 파일 하나다.
받는 것은 계정, 사이트, 종류, 일부만 보이는 값이다. 프롬프트 원문은 받지 않는다.
"""

import argparse
import base64
import csv
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import socket
import sqlite3
import ssl
import sys
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from . import config

USER = "admin"
MAX_BODY = 64 * 1024
MAX_FINDINGS = 200
RECENT = 200
CATEGORY = re.compile(r"[A-Z][A-Z0-9_]{0,31}\Z")
# 로그인에 10번 실패한 주소는 5분 동안 받지 않는다.
MAX_FAILURES = 10
LOCK_SECONDS = 300

DASHBOARD = Path(__file__).with_name("dashboard.html")


def _clean(value: object, limit: int) -> str:
    if not isinstance(value, str):
        raise ValueError("문자열이 아닙니다")
    return "".join(ch for ch in value if ch.isprintable()).strip()[:limit]


def parse_report(body: bytes) -> Tuple[str, str, List[Tuple[str, str]]]:
    """확장이 보낸 본문을 (계정, 사이트, [(종류, 값)])으로 바꾼다. 형식이 다르면 ValueError."""
    data = json.loads(body.decode("utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("findings"), list):
        raise ValueError("findings가 없습니다")
    if not 0 < len(data["findings"]) <= MAX_FINDINGS:
        raise ValueError("findings의 개수가 올바르지 않습니다")
    findings = []
    for item in data["findings"]:
        if not isinstance(item, dict):
            raise ValueError("findings의 항목이 올바르지 않습니다")
        category = item.get("category")
        if not isinstance(category, str) or not CATEGORY.match(category):
            raise ValueError("category가 올바르지 않습니다")
        findings.append((category, _clean(item.get("value", ""), 100)))
    return _clean(data.get("account", ""), 100), _clean(data.get("site", ""), 100), findings


class Store:
    def __init__(self, path: Path, keep_days: int = 90):
        self.keep_days = keep_days
        self.lock = threading.Lock()
        self.purged = 0.0
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        with self.lock, self.db:
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS finding ("
                "id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, event TEXT NOT NULL, "
                "account TEXT NOT NULL, site TEXT NOT NULL, ip TEXT NOT NULL, "
                "category TEXT NOT NULL, value TEXT NOT NULL)"
            )
            self.db.execute("CREATE INDEX IF NOT EXISTS finding_ts ON finding (ts)")
        self.purge()

    def close(self) -> None:
        self.db.close()

    def purge(self, now: Optional[float] = None) -> None:
        """보관 기간이 지난 내역을 지운다."""
        now = time.time() if now is None else now
        self.purged = now
        if self.keep_days > 0:
            with self.lock, self.db:
                self.db.execute(
                    "DELETE FROM finding WHERE ts < ?", (int(now) - self.keep_days * 86400,)
                )

    def add(self, account: str, site: str, ip: str, findings: List[Tuple[str, str]],
            now: Optional[float] = None) -> None:
        now = time.time() if now is None else now
        if now - self.purged > 86400:
            self.purge(now)
        event = secrets.token_hex(8)
        with self.lock, self.db:
            self.db.executemany(
                "INSERT INTO finding (ts, event, account, site, ip, category, value) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(int(now), event, account, site, ip, c, v) for c, v in findings],
            )

    def _where(self, since: int, filters: Dict[str, str], skip: str = "") -> Tuple[str, list]:
        clauses, args = ["ts >= ?"], [since]
        for column in ("account", "category", "site"):
            if column in filters and column != skip:
                clauses.append(f"{column} = ?")
                args.append(filters[column])
        return " WHERE " + " AND ".join(clauses), args

    def _query(self, sql: str, args: list) -> list:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def rows(self, since: int, filters: Dict[str, str], limit: int = -1) -> list:
        where, args = self._where(since, filters)
        return self._query(
            "SELECT strftime('%Y-%m-%d %H:%M', ts, 'unixepoch', 'localtime'), "
            "account, site, category, value, ip FROM finding"
            + where + " ORDER BY ts DESC, id DESC LIMIT ?",
            args + [limit],
        )

    def summary(self, days: int, filters: Dict[str, str], now: Optional[datetime] = None) -> dict:
        """날짜는 서버 PC의 시간대로 나눈다."""
        now = now or datetime.now()
        first = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
        since = int(first.timestamp())
        where, args = self._where(since, filters)

        findings, events, accounts = self._query(
            "SELECT COUNT(*), COUNT(DISTINCT event), COUNT(DISTINCT account) FROM finding" + where,
            args,
        )[0]
        counts = dict(self._query(
            "SELECT date(ts, 'unixepoch', 'localtime'), COUNT(*) FROM finding" + where + " GROUP BY 1",
            args,
        ))
        daily = []
        for i in range(days):
            day = (first + timedelta(days=i)).strftime("%Y-%m-%d")
            daily.append({"day": day, "count": counts.get(day, 0)})

        def ranked(column: str) -> list:
            rows = self._query(
                f"SELECT {column}, COUNT(*) FROM finding" + where
                + " GROUP BY 1 ORDER BY 2 DESC, 1",
                args,
            )
            return [{"name": name, "count": count} for name, count in rows]

        def options(column: str) -> list:
            # 고른 값이 목록에서 사라지지 않도록, 자기 자신의 조건은 빼고 센다.
            w, a = self._where(since, filters, skip=column)
            return [r[0] for r in self._query(f"SELECT DISTINCT {column} FROM finding" + w + " ORDER BY 1", a)]

        return {
            "days": days,
            "keepDays": self.keep_days,
            "totals": {"findings": findings, "events": events, "accounts": accounts},
            "daily": daily,
            "categories": ranked("category"),
            "accounts": ranked("account"),
            "sites": ranked("site"),
            "options": {
                "account": options("account"),
                "category": options("category"),
                "site": options("site"),
            },
            "recent": [
                dict(zip(("time", "account", "site", "category", "value", "ip"), row))
                for row in self.rows(since, filters, RECENT)
            ],
        }


def _digest(password: str) -> str:
    # 비밀번호는 서버가 만든 긴 무작위 값이라 느린 해시가 필요하지 않다.
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def load_secrets(directory: Path, reset_password: bool = False,
                 save: bool = True) -> Tuple[dict, Optional[str]]:
    """보고 키와 관리자 비밀번호의 해시를 읽는다. 없으면 만든다. 새 비밀번호는 한 번만 돌려준다."""
    path = directory / "server.json"
    try:
        data = json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError) as e:
        raise config.ConfigError(f"서버 설정 파일을 읽지 못했습니다: {path} ({e})") from e
    password = None
    if not isinstance(data.get("report_key"), str):
        data["report_key"] = secrets.token_urlsafe(18)
    if reset_password or not isinstance(data.get("password_sha256"), str):
        password = secrets.token_urlsafe(12)
        data["password_sha256"] = _digest(password)
    if save:
        save_secrets(directory, data)
    return data, password


def save_secrets(directory: Path, data: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "server.json"
    # 처음부터 소유자만 읽을 수 있게 만든다.
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=2) + "\n")


class Handler(BaseHTTPRequestHandler):
    server_version = "garigae"
    sys_version = ""
    timeout = 10  # 느리게 보내 연결을 붙잡는 요청을 끊는다.

    def log_message(self, format, *args):  # noqa: A002
        pass

    def _send(self, status: int, body: bytes = b"", content_type: str = "text/plain; charset=utf-8",
              headers: Optional[Dict[str, str]] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _authorized(self) -> bool:
        """관리자가 아니면 응답을 보내고 False를 돌려준다."""
        app = self.server
        ip = self.client_address[0]
        now = time.time()
        with app.failures_lock:
            count, since = app.failures.get(ip, (0, now))
            if now - since > LOCK_SECONDS:
                app.failures.pop(ip, None)
                count = 0
        if count >= MAX_FAILURES:
            self._send(429, "로그인에 여러 번 실패했습니다. 5분 뒤에 다시 시도하세요.".encode("utf-8"))
            return False

        header = self.headers.get("Authorization", "")
        if header.startswith("Basic "):
            try:
                user, _, password = base64.b64decode(header[6:]).decode("utf-8").partition(":")
            except ValueError:
                user = password = ""
            ok = hmac.compare_digest(user.encode("utf-8"), USER.encode("utf-8"))
            ok &= hmac.compare_digest(_digest(password), app.secrets["password_sha256"])
            if ok:
                return True
            with app.failures_lock:
                count, since = app.failures.get(ip, (0, now))
                app.failures[ip] = (count + 1, since)
        self._send(
            401, "관리자 비밀번호가 필요합니다.".encode("utf-8"),
            headers={"WWW-Authenticate": 'Basic realm="garigae", charset="UTF-8"'},
        )
        return False

    def _filters(self, query: Dict[str, List[str]]) -> Tuple[int, Dict[str, str]]:
        try:
            days = int(query.get("days", ["30"])[0])
        except ValueError:
            days = 30
        filters = {k: query[k][0] for k in ("account", "category", "site") if k in query}
        return min(max(days, 1), 366), filters

    def do_GET(self):  # noqa: N802
        url = urlsplit(self.path)
        if url.path not in ("/", "/api/data", "/export.csv"):
            return self._send(404, b"not found")
        if not self._authorized():
            return None
        app = self.server
        days, filters = self._filters(parse_qs(url.query, keep_blank_values=True))
        if url.path == "/":
            nonce = secrets.token_urlsafe(16)
            html = DASHBOARD.read_text("utf-8").replace("{{nonce}}", nonce)
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8", {
                "Content-Security-Policy":
                    f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
            })
        if url.path == "/api/data":
            data = app.store.summary(days, filters)
            data["reportPath"] = "/report/" + app.secrets["report_key"]
            return self._send(200, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                              "application/json; charset=utf-8")
        since = int((datetime.now() - timedelta(days=days - 1))
                    .replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["시각", "계정", "사이트", "종류", "값(일부)", "IP"])
        for row in app.store.rows(since, filters):
            # 엑셀이 값을 수식으로 실행하지 않게 한다.
            writer.writerow(["'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v for v in row])
        return self._send(200, out.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8",
                          {"Content-Disposition": 'attachment; filename="garigae.csv"'})

    do_HEAD = do_GET  # noqa: N815

    def do_POST(self):  # noqa: N802
        app = self.server
        prefix, _, key = urlsplit(self.path).path.rpartition("/")
        if prefix != "/report" or not hmac.compare_digest(
            key.encode("utf-8"), app.secrets["report_key"].encode("utf-8")
        ):
            return self._send(404, b"not found")
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._send(411, b"length required")
        if not 0 < length <= MAX_BODY:
            return self._send(413, b"too large")
        try:
            account, site, findings = parse_report(self.rfile.read(length))
        except (ValueError, UnicodeDecodeError):
            return self._send(400, b"bad report")
        app.store.add(account, site, self.client_address[0], findings)
        return self._send(204)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: Tuple[str, int], store: Store, secrets_: dict):
        super().__init__(address, Handler)
        self.store = store
        self.secrets = secrets_
        self.failures: Dict[str, Tuple[int, float]] = {}
        self.failures_lock = threading.Lock()


def _lan_address() -> str:
    """다른 PC가 이 PC를 부를 때 쓸 주소. 실제로 아무것도 보내지 않는다."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]
    except OSError:
        return "이-PC의-주소"
    finally:
        s.close()


def main(argv: List[str]) -> int:
    p = argparse.ArgumentParser(
        prog="garigae serve",
        description="브라우저 확장이 보낸 가림 내역을 받아 현황판으로 보여 줍니다.",
    )
    p.add_argument("--host", default="127.0.0.1",
                   help="받을 주소. 다른 PC의 보고를 받으려면 0.0.0.0 (기본: 127.0.0.1)")
    p.add_argument("--port", type=int, default=8787, help="포트 (기본: 8787)")
    p.add_argument("--data", type=Path, default=None, metavar="DIR",
                   help="내역과 비밀번호를 저장할 폴더 (기본: 설정 파일이 있는 폴더)")
    p.add_argument("--keep-days", type=int, default=90, metavar="N",
                   help="내역을 보관할 일수. 0이면 지우지 않음 (기본: 90)")
    p.add_argument("--reset-password", action="store_true", help="관리자 비밀번호를 새로 만듦")
    p.add_argument("--cert", metavar="FILE", help="HTTPS 인증서 (PEM)")
    p.add_argument("--key", metavar="FILE", help="HTTPS 개인키 (PEM)")
    args = p.parse_args(argv)
    if bool(args.cert) != bool(args.key):
        p.error("--cert와 --key는 함께 써야 합니다.")

    directory = args.data or config.path().parent
    directory.mkdir(parents=True, exist_ok=True)
    # 새 비밀번호는 화면에 보여 줄 수 있게 된 뒤에 저장한다. 포트를 열지 못하면 저장하지 않는다.
    secrets_, password = load_secrets(directory, args.reset_password, save=False)
    store = Store(directory / "reports.db", args.keep_days)
    try:
        server = Server((args.host, args.port), store, secrets_)
    except OSError as e:
        store.close()
        raise OSError(
            f"{args.host}:{args.port}에서 서버를 열지 못했습니다. "
            f"다른 프로그램이 이 포트를 쓰고 있으면 --port로 바꾸세요. ({e})"
        ) from e
    scheme = "http"
    if args.cert:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(args.cert, args.key)
        # 악수는 요청마다 따로 하게 해서, 느린 접속 하나가 다른 접속을 막지 않게 한다.
        server.socket = context.wrap_socket(
            server.socket, server_side=True, do_handshake_on_connect=False
        )
        scheme = "https"
    save_secrets(directory, secrets_)

    port = server.server_address[1]
    local = args.host in ("127.0.0.1", "localhost", "::1")
    shown = "127.0.0.1" if local or args.host in ("0.0.0.0", "::") else args.host
    reach = args.host if not local and args.host not in ("0.0.0.0", "::") else _lan_address()
    print("garigae 관리 서버를 시작했습니다. 끝내려면 Ctrl+C를 누르세요.")
    print(f"  현황판     {scheme}://{shown}:{port}/")
    print(f"  사용자     {USER}")
    if password:
        print(f"  비밀번호   {password}")
        print("             지금 한 번만 보여 줍니다. 잊었으면 --reset-password로 새로 만드세요.")
    else:
        print("  비밀번호   처음 실행할 때 보여 준 값 (잊었으면 --reset-password)")
    print(f"  보고 주소  {scheme}://{reach}:{port}/report/{secrets_['report_key']}")
    print("             브라우저 확장의 '보고 주소'에 넣습니다.")
    if local:
        print("  이 PC에서 온 보고만 받습니다. 다른 PC의 보고를 받으려면 --host 0.0.0.0으로 실행하세요.")
    print(f"  저장 위치  {directory}", flush=True)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
