"""관리 서버. 브라우저 확장이 보낸 가림 내역을 받아 저장하고 현황판으로 보여 준다.

표준 라이브러리만 쓴다. 저장은 SQLite 파일 하나다.
받는 것은 계정, 사이트, 종류, 일부만 보이는 값이다. 프롬프트 원문은 받지 않는다.
처음 실행하면 브라우저의 설정 마법사에서 관리자 비밀번호와 받을 범위를 정한다.
직원 PC에는 /join/<보고 키> 화면에서 보고 주소와 계정이 들어 있는 확장을 내려받아 넣는다.
확장은 /policy/<보고 키>에서 종류별로 할 일과 금칙어를 받아 간다.
"""

import argparse
import csv
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import signal
import socket
import sqlite3
import ssl
import sys
import threading
import time
import urllib.request
import webbrowser
import zipfile
from datetime import datetime, timedelta
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from . import config
from .rules import LABELS, clean_words

MAX_BODY = 64 * 1024
MAX_FINDINGS = 200
RECENT = 200
CATEGORY = re.compile(r"[A-Z][A-Z0-9_]{0,31}\Z")
# 현황판은 종류를 개인·사업자 정보와 나머지의 두 묶음으로 나눠 색을 칠한다.
PII = ("EMAIL", "RRN", "CARD", "BRN", "ACCOUNT", "PHONE")
# 화면에 보여 줄 이름. 확장의 rules.js와 같다.
NAMES = {
    "PRIVATE_KEY": "개인키", "JWT": "JWT", "GITHUB_TOKEN": "GitHub 토큰", "AWS_KEY": "AWS 액세스 키 ID",
    "AWS_SECRET": "AWS 시크릿 액세스 키", "URL_PASSWORD": "접속 URL의 비밀번호", "EMAIL": "이메일",
    "RRN": "주민등록번호·외국인등록번호", "CARD": "카드번호", "BRN": "사업자등록번호",
    "ACCOUNT": "계좌번호", "PHONE": "휴대폰 번호", "WORD": "금칙어",
}
# 가리기, 물어보기, 막기, 그대로. 확장의 settings.js와 같다.
ACTIONS = ("mask", "warn", "block", "allow")
# 확장이 보고하는 처리 결과. kept는 물어봤을 때 직원이 그대로 두기를 고른 것이다.
RESULT_NAMES = {"masked": "가림", "kept": "그대로 둠", "blocked": "막음"}
# 하루에 기억할 계정 수. 보고 주소를 아는 사람이 저장소를 채우지 못하게 한다.
MAX_ACCOUNTS = 2000
# 로그인에 10번 실패한 주소는 5분 동안 받지 않는다.
MAX_FAILURES = 10
LOCK_SECONDS = 300
SESSION_SECONDS = 12 * 3600
COOKIE = "garigae_session"
MIN_PASSWORD = 8
PBKDF2_ROUNDS = 200_000
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
ANY_HOSTS = ("0.0.0.0", "::")

PAGES = Path(__file__).parent
# 직원 PC에 내려 줄 확장의 파일. 시험 코드와 문서는 넣지 않는다.
EXTENSION_FILES = ("manifest.json", "managed_schema.json", "*.js", "*.html", "icons/*.png")
HOST = re.compile(r"[A-Za-z0-9.\-]{1,253}(:\d{1,5})?\Z")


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
        result = item.get("result", "masked")  # 예전 버전의 확장은 보내지 않는다. 그때는 모두 가렸다.
        if not isinstance(result, str) or result not in RESULT_NAMES:
            raise ValueError("처리 결과가 올바르지 않습니다")
        findings.append((category, _clean(item.get("value", ""), 100), result))
    return _clean(data.get("account", ""), 100), _clean(data.get("site", ""), 100), findings


def clean_policy(data: dict) -> dict:
    """관리 화면이나 저장된 파일의 정책을 확인한다. 적지 않은 종류는 가린다."""
    actions = data.get("actions", {})
    words = data.get("words", [])
    if not isinstance(actions, dict) or not isinstance(words, list):
        raise ValueError("정책의 형식이 올바르지 않습니다.")
    if any(label not in LABELS or action not in ACTIONS for label, action in actions.items()):
        raise ValueError("모르는 종류나 처리 방법이 있습니다.")
    return {"actions": {label: actions.get(label, "mask") for label in LABELS}, "words": clean_words(words)}


def month_range(month: str) -> Tuple[datetime, datetime]:
    """'2026-12'를 그 달의 첫날과 다음 달의 첫날로 바꾼다."""
    if not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", month):
        raise ValueError("달의 형식이 올바르지 않습니다.")
    first = datetime(int(month[:4]), int(month[5:]), 1)
    return first, (first + timedelta(days=32)).replace(day=1)


def extension_dir() -> Path:
    """설치한 패키지에는 확장이 함께 들어 있다. 저장소에서 바로 실행하면 저장소의 폴더를 쓴다."""
    bundled = PAGES / "extension"
    return bundled if (bundled / "manifest.json").exists() else PAGES.parents[1] / "extension"


def extension_zip(report_url: str, account: str) -> bytes:
    """보고 주소와 계정을 deploy.json으로 넣은 확장. 압축을 풀어 크롬에 넣으면 따로 설정할 것이 없다."""
    root = extension_dir()
    if not (root / "manifest.json").exists():
        raise FileNotFoundError(root)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for pattern in EXTENSION_FILES:
            for file in sorted(root.glob(pattern)):
                z.write(file, "garigae-extension/" + file.relative_to(root).as_posix())
        z.writestr(
            "garigae-extension/deploy.json",
            json.dumps({"reportUrl": report_url, "account": account}, ensure_ascii=False, indent=2) + "\n",
        )
    return out.getvalue()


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
            if "result" not in [row[1] for row in self.db.execute("PRAGMA table_info(finding)")]:
                # 예전 버전의 확장은 모두 가렸다.
                self.db.execute("ALTER TABLE finding ADD COLUMN result TEXT NOT NULL DEFAULT 'masked'")
            self.db.execute("CREATE INDEX IF NOT EXISTS finding_ts ON finding (ts)")
            # 그날 확장이 정책을 받아 가거나 보고한 계정
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS active ("
                "day TEXT NOT NULL, account TEXT NOT NULL, PRIMARY KEY (day, account))"
            )
            # 정책을 바꾼 기록. 금칙어는 개수만 남긴다.
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS policy_log ("
                "ts INTEGER NOT NULL, actions TEXT NOT NULL, words INTEGER NOT NULL)"
            )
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
                self.db.execute(
                    "DELETE FROM active WHERE day < ?", (self._day(now - self.keep_days * 86400),)
                )

    @staticmethod
    def _day(ts: float) -> str:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")

    def touch(self, account: str, now: Optional[float] = None) -> None:
        """오늘 확장을 쓴 계정으로 적어 둔다."""
        if not account:
            return
        day = self._day(time.time() if now is None else now)
        with self.lock, self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO active SELECT ?, ? "
                "WHERE (SELECT COUNT(*) FROM active WHERE day = ?) < ?",
                (day, account, day, MAX_ACCOUNTS),
            )

    def log_policy(self, policy: dict, now: Optional[float] = None) -> None:
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO policy_log VALUES (?, ?, ?)",
                (int(time.time() if now is None else now), json.dumps(policy["actions"]),
                 len(policy["words"])),
            )

    def add(self, account: str, site: str, ip: str, findings: List[Tuple[str, str, str]],
            now: Optional[float] = None) -> None:
        now = time.time() if now is None else now
        if now - self.purged > 86400:
            self.purge(now)
        self.touch(account, now)
        event = secrets.token_hex(8)
        with self.lock, self.db:
            self.db.executemany(
                "INSERT INTO finding (ts, event, account, site, ip, category, value, result) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(int(now), event, account, site, ip, *finding) for finding in findings],
            )

    def seen(self, account: str, since: int) -> bool:
        """그 계정의 보고가 since 뒤에 들어왔는지. 직원 PC의 설치 마법사가 연결을 확인할 때 쓴다."""
        return bool(self._query(
            "SELECT 1 FROM finding WHERE account = ? AND ts >= ? LIMIT 1", [account, since]
        ))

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
            "account, site, category, value, ip, result FROM finding"
            + where + " ORDER BY ts DESC, id DESC LIMIT ?",
            args + [limit],
        )

    def summary(self, days: int, filters: Dict[str, str], now: Optional[datetime] = None) -> dict:
        """날짜는 서버 PC의 시간대로 나눈다. pii는 그중 개인정보의 건수다."""
        now = now or datetime.now()
        first = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
        since = int(first.timestamp())
        where, args = self._where(since, filters)
        pii = "COALESCE(SUM(category IN (%s)), 0)" % ", ".join("'%s'" % label for label in PII)

        findings, personal, events, accounts = self._query(
            f"SELECT COUNT(*), {pii}, COUNT(DISTINCT event), COUNT(DISTINCT account) FROM finding"
            + where,
            args,
        )[0]
        counts = {
            day: (count, p) for day, count, p in self._query(
                f"SELECT date(ts, 'unixepoch', 'localtime'), COUNT(*), {pii} FROM finding"
                + where + " GROUP BY 1",
                args,
            )
        }
        daily = []
        for i in range(days):
            day = (first + timedelta(days=i)).strftime("%Y-%m-%d")
            count, p = counts.get(day, (0, 0))
            daily.append({"day": day, "count": count, "pii": p})

        def ranked(column: str) -> list:
            rows = self._query(
                f"SELECT {column}, COUNT(*), {pii} FROM finding" + where
                + " GROUP BY 1 ORDER BY 2 DESC, 1",
                args,
            )
            return [{"name": name, "count": count, "pii": p} for name, count, p in rows]

        def options(column: str) -> list:
            # 고른 값이 목록에서 사라지지 않도록, 자기 자신의 조건은 빼고 센다.
            w, a = self._where(since, filters, skip=column)
            return [r[0] for r in self._query(f"SELECT DISTINCT {column} FROM finding" + w + " ORDER BY 1", a)]

        return {
            "days": days,
            "keepDays": self.keep_days,
            "totals": {"findings": findings, "pii": personal, "events": events, "accounts": accounts},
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
                dict(zip(("time", "account", "site", "category", "value", "ip", "result"), row))
                for row in self.rows(since, filters, RECENT)
            ],
        }


    def monthly(self, month: str) -> dict:
        """한 달의 집계. 거래처에 낼 수 있게 계정 이름과 값은 넣지 않는다."""
        first, last = month_range(month)
        span = [int(first.timestamp()), int(last.timestamp())]
        where = " FROM finding WHERE ts >= ? AND ts < ?"
        counts = {
            (category, result): count for category, result, count in self._query(
                "SELECT category, result, COUNT(*)" + where + " GROUP BY 1, 2", span)
        }
        days = [first.strftime("%Y-%m-%d"), last.strftime("%Y-%m-%d")]
        accounts = self._query(
            "SELECT COUNT(DISTINCT account) FROM active WHERE day >= ? AND day < ?", days)[0][0]
        before = self._query(
            "SELECT ts, actions, words FROM policy_log WHERE ts < ? ORDER BY ts DESC, rowid DESC LIMIT 1",
            [span[1]])
        changes = self._query(
            "SELECT DISTINCT date(ts, 'unixepoch', 'localtime') FROM policy_log "
            "WHERE ts >= ? AND ts < ? ORDER BY 1", span)
        oldest = self._query(
            "SELECT MIN(d) FROM (SELECT MIN(day) AS d FROM active "
            "UNION ALL SELECT date(MIN(ts), 'unixepoch', 'localtime') FROM finding)", [])[0][0]
        # 기록하기 전에는 모두 가렸다.
        actions = json.loads(before[0][1]) if before else {}
        extra = sorted({category for category, _ in counts} - set(LABELS))
        return {
            "month": month,
            "accounts": accounts,
            "totals": {r: sum(n for (_, b), n in counts.items() if r == b) for r in RESULT_NAMES},
            "categories": [
                {"name": label, "action": actions.get(label, "mask"),
                 "counts": {r: counts.get((label, r), 0) for r in RESULT_NAMES}}
                for label in LABELS + extra
            ],
            "sites": [{"name": name, "count": count} for name, count in self._query(
                "SELECT site, COUNT(*)" + where + " GROUP BY 1 ORDER BY 2 DESC, 1", span)],
            "words": before[0][2] if before else 0,
            "policyChanges": [row[0] for row in changes],
            # 이 날보다 앞의 기록은 없다. 서버를 늦게 설치했거나 보관 기간이 지나 지워졌다.
            "oldest": oldest,
        }


def hash_password(password: str, salt: Optional[str] = None) -> dict:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ROUNDS)
    return {"salt": salt, "hash": digest.hex(), "rounds": PBKDF2_ROUNDS}


def check_password(password: str, saved: object) -> bool:
    if not isinstance(saved, dict) or not all(isinstance(saved.get(k), str) for k in ("salt", "hash")):
        return False
    try:
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(saved["salt"]),
            int(saved.get("rounds", PBKDF2_ROUNDS)),
        )
    except ValueError:
        return False
    return hmac.compare_digest(digest.hex(), saved["hash"])


def load_settings(directory: Path) -> dict:
    """server.json을 읽는다. 보고 키가 없으면 만든다(저장은 하지 않는다)."""
    path = directory / "server.json"
    try:
        data = json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError) as e:
        raise config.ConfigError(f"서버 설정 파일을 읽지 못했습니다: {path} ({e})") from e
    if not isinstance(data, dict):
        raise config.ConfigError(f"서버 설정 파일이 올바르지 않습니다: {path}")
    if not isinstance(data.get("report_key"), str):
        data["report_key"] = secrets.token_urlsafe(18)
    return data


def save_settings(directory: Path, data: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "server.json"
    # 처음부터 소유자만 읽을 수 있게 만든다.
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _lock_path(directory: Path) -> Path:
    return directory / "server.lock"


def control(directory: Path, action: str = "status", timeout: float = 2.0) -> Optional[dict]:
    """같은 PC에서 실행 중인 서버에 묻거나 시킨다. 실행 중이 아니면 None.

    action: status(상태), setup(설정 마법사를 다시 엶), stop(끔).
    """
    try:
        lock = json.loads(_lock_path(directory).read_text("utf-8"))
        url = "%s://127.0.0.1:%d/api/control" % (lock["scheme"], lock["port"])
        body = json.dumps({"token": lock["control"], "action": action}).encode("utf-8")
    except (OSError, ValueError, KeyError, TypeError):
        return None
    handlers: list = [urllib.request.ProxyHandler({})]  # 이 PC 안의 요청은 프록시를 거치지 않는다.
    if url.startswith("https"):
        # 직접 만든 인증서일 수 있다. 이 PC 안에서만 오가는 요청이라 확인하지 않는다.
        handlers.append(urllib.request.HTTPSHandler(context=ssl._create_unverified_context()))
    request = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    try:
        with urllib.request.build_opener(*handlers).open(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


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


class App:
    """서버를 다시 열어도 이어지는 상태. 설정, 저장소, 로그인한 세션."""

    def __init__(self, directory: Path, settings: dict, store: Store, port: int = 8787,
                 host: Optional[str] = None, keep_days: Optional[int] = None,
                 scheme: str = "http", setup: bool = False):
        self.directory = directory
        self.settings = settings
        self.store = store
        self.port = port
        self.scheme = scheme
        # 명령어로 정한 값은 마법사에서 바꿀 수 없다.
        self.fixed_host = host
        self.fixed_keep_days = keep_days
        self.setup_token = secrets.token_urlsafe(18) if setup or not self.configured else None
        # 같은 PC의 garigae 명령만 아는 값. server.lock에 적어 둔다.
        self.control = secrets.token_urlsafe(18)
        self.sessions: Dict[str, float] = {}
        self.failures: Dict[str, Tuple[int, float]] = {}
        self.lock = threading.Lock()
        self.restart = False
        store.keep_days = self.keep_days

    @property
    def configured(self) -> bool:
        return isinstance(self.settings.get("password"), dict)

    @property
    def host(self) -> str:
        return self.fixed_host or self.settings.get("host") or "127.0.0.1"

    @property
    def keep_days(self) -> int:
        if self.fixed_keep_days is not None:
            return self.fixed_keep_days
        value = self.settings.get("keep_days", 90)
        return value if isinstance(value, int) and value >= 0 else 90

    def url(self, path: str = "/", external: bool = False) -> str:
        """external이면 다른 PC가 쓸 주소, 아니면 이 PC에서 열 주소."""
        host = self.host
        if host in LOCAL_HOSTS or (host in ANY_HOSTS and not external):
            host = "127.0.0.1"
        elif host in ANY_HOSTS:
            host = _lan_address()
        return f"{self.scheme}://{host}:{self.port}{path}"

    @property
    def report_url(self) -> str:
        return self.url("/report/" + self.settings["report_key"], external=True)

    @property
    def policy(self) -> dict:
        saved = self.settings.get("policy")
        try:
            return clean_policy(saved if isinstance(saved, dict) else {})
        except ValueError:
            return clean_policy({})  # 손으로 고치다 틀렸으면 안전하게 모두 가린다.

    def set_policy(self, policy: dict) -> None:
        self.settings["policy"] = policy
        save_settings(self.directory, self.settings)
        self.store.log_policy(policy)

    @property
    def company(self) -> str:
        value = self.settings.get("company")
        return value if isinstance(value, str) else ""

    @property
    def join_url(self) -> str:
        """직원 PC에서 열 확장 설치 마법사의 주소."""
        return self.url("/join/" + self.settings["report_key"], external=True)

    @property
    def setup_url(self) -> Optional[str]:
        return self.url("/setup?token=" + self.setup_token) if self.setup_token else None

    def status(self) -> dict:
        return {
            "configured": self.configured,
            "setupUrl": self.setup_url,
            "dashboardUrl": self.url("/"),
            "joinUrl": self.join_url,
            "scope": "local" if self.host in LOCAL_HOSTS else "lan",
        }

    def write_lock(self) -> None:
        fd = os.open(str(_lock_path(self.directory)), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "port": self.port, "scheme": self.scheme,
                       "control": self.control}, f)

    def remove_lock(self) -> None:
        try:
            _lock_path(self.directory).unlink()
        except OSError:
            pass

    def locked(self, ip: str) -> bool:
        now = time.time()
        with self.lock:
            count, since = self.failures.get(ip, (0, now))
            if now - since > LOCK_SECONDS:
                self.failures.pop(ip, None)
                return False
            return count >= MAX_FAILURES

    def fail(self, ip: str) -> None:
        with self.lock:
            count, since = self.failures.get(ip, (0, time.time()))
            self.failures[ip] = (count + 1, since)

    def login(self) -> str:
        token = secrets.token_urlsafe(24)
        now = time.time()
        with self.lock:
            for old in [t for t, until in self.sessions.items() if until < now]:
                del self.sessions[old]
            self.sessions[token] = now + SESSION_SECONDS
        return token

    def logout(self, token: str) -> None:
        with self.lock:
            self.sessions.pop(token, None)

    def session(self, token: str) -> bool:
        with self.lock:
            return self.sessions.get(token, 0) > time.time()

    def apply_setup(self, password: str, scope: str, keep_days: int) -> bool:
        """마법사의 선택을 저장한다. 받을 주소가 바뀌어 서버를 다시 열어야 하면 True."""
        before = self.host
        self.settings["password"] = hash_password(password)
        self.settings["host"] = "0.0.0.0" if scope == "lan" else "127.0.0.1"
        self.settings["keep_days"] = keep_days
        save_settings(self.directory, self.settings)
        self.store.keep_days = self.keep_days
        self.store.purge()
        with self.lock:
            self.sessions.clear()
        self.setup_token = None
        return self.host != before


class Handler(BaseHTTPRequestHandler):
    server_version = "garigae"
    sys_version = ""
    timeout = 10  # 느리게 보내 연결을 붙잡는 요청을 끊는다.

    def log_message(self, format, *args):  # noqa: A002
        pass

    @property
    def app(self) -> App:
        return self.server.app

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

    def _json(self, status: int, data: dict, headers: Optional[Dict[str, str]] = None) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8", headers)

    def _redirect(self, path: str) -> None:
        self._send(302, headers={"Location": path})

    def _page(self, name: str) -> None:
        nonce = secrets.token_urlsafe(16)
        html = (PAGES / name).read_text("utf-8")
        # 현황판과 로그인은 theme, 마법사는 wizard, 인쇄할 문서는 paper를 쓴다.
        for sheet in ("theme", "wizard", "paper"):
            if "{{%s}}" % sheet in html:
                html = html.replace("{{%s}}" % sheet, (PAGES / (sheet + ".css")).read_text("utf-8"))
        html = html.replace("{{names}}", json.dumps(NAMES, ensure_ascii=False))
        html = html.replace("{{nonce}}", nonce)
        self._send(200, html.encode("utf-8"), "text/html; charset=utf-8", {
            "Content-Security-Policy":
                f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        })

    def _token(self) -> str:
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        return cookie[COOKIE].value if COOKIE in cookie else ""

    def _signed_in(self) -> bool:
        return self.app.session(self._token())

    def _cookie(self, token: str, age: int) -> Dict[str, str]:
        secure = "; Secure" if self.app.scheme == "https" else ""
        return {"Set-Cookie": f"{COOKIE}={token}; Path=/; Max-Age={age}; HttpOnly; SameSite=Strict{secure}"}

    def _setup_allowed(self, token: object) -> bool:
        expected = self.app.setup_token
        return bool(expected) and isinstance(token, str) and hmac.compare_digest(
            token.encode("utf-8"), expected.encode("utf-8")
        )

    def _key_ok(self, key: str) -> bool:
        return hmac.compare_digest(key.encode("utf-8"), self.app.settings["report_key"].encode("utf-8"))

    def _join(self, rest: str, query: Dict[str, List[str]]) -> None:
        """직원 PC의 확장 설치 마법사. 보고 키를 아는 사람만 연다."""
        app = self.app
        key, _, what = rest.partition("/")
        if not self._key_ok(key):
            return self._send(404, b"not found")
        if what == "":
            return self._page("join.html")
        try:
            account = _clean(query.get("account", [""])[0], 100)
        except ValueError:
            account = ""
        if not account:
            return self._json(400, {"error": "이름을 입력하세요."})
        if what == "status":
            try:
                since = int(query.get("since", ["0"])[0])
            except ValueError:
                since = 0
            now = int(time.time())
            return self._json(200, {"now": now, "connected": bool(since) and app.store.seen(account, since)})
        if what == "extension.zip":
            # 이 화면을 연 주소가 곧 그 PC에서 서버에 닿는 주소다. 서버 PC에서 열었으면 사내 주소를 넣는다.
            host = self.headers.get("Host", "")
            report_url = app.report_url
            if HOST.match(host) and host.rsplit(":", 1)[0] not in LOCAL_HOSTS:
                report_url = f"{app.scheme}://{host}/report/{key}"
            try:
                body = extension_zip(report_url, account)
            except OSError:
                return self._json(404, {"error": "이 서버에는 확장 파일이 들어 있지 않습니다."})
            return self._send(200, body, "application/zip",
                              {"Content-Disposition": 'attachment; filename="garigae-extension.zip"'})
        return self._send(404, b"not found")

    def _filters(self, query: Dict[str, List[str]]) -> Tuple[int, Dict[str, str]]:
        try:
            days = int(query.get("days", ["30"])[0])
        except ValueError:
            days = 30
        filters = {k: query[k][0] for k in ("account", "category", "site") if k in query}
        return min(max(days, 1), 366), filters

    def do_GET(self):  # noqa: N802
        app = self.app
        url = urlsplit(self.path)
        query = parse_qs(url.query, keep_blank_values=True)

        if url.path == "/setup":
            return self._page("setup.html") if app.setup_token else self._redirect("/")
        if url.path == "/api/setup":
            if not self._setup_allowed(query.get("token", [""])[0]):
                return self._json(403, {"error": "설정 주소가 올바르지 않습니다."})
            return self._json(200, {
                "configured": app.configured,
                "scope": "local" if app.host in LOCAL_HOSTS else "lan",
                "scopeFixed": app.fixed_host is not None,
                "keepDays": app.keep_days,
                "keepDaysFixed": app.fixed_keep_days is not None,
                "minPassword": MIN_PASSWORD,
            })
        if url.path.startswith("/policy/"):
            if not self._key_ok(url.path[len("/policy/"):]):
                return self._send(404, b"not found")
            try:
                app.store.touch(_clean(query.get("account", [""])[0], 100))
            except ValueError:
                pass
            # 확장의 백그라운드가 읽을 수 있게 한다. 주소를 아는 사람만 읽는다.
            return self._json(200, app.policy, {"Access-Control-Allow-Origin": "*"})
        if url.path.startswith("/join/"):
            return self._join(url.path[len("/join/"):], query)
        if url.path == "/login":
            if not app.configured:
                return self._redirect("/setup")
            return self._redirect("/") if self._signed_in() else self._page("login.html")
        if url.path == "/":
            if not app.configured:
                return self._redirect("/setup")
            return self._page("dashboard.html") if self._signed_in() else self._redirect("/login")
        if url.path in ("/policy", "/monthly", "/notice"):
            return self._page(url.path[1:] + ".html") if self._signed_in() else self._redirect("/login")
        if url.path not in ("/api/data", "/api/policy", "/api/monthly", "/export.csv"):
            return self._send(404, b"not found")
        if not self._signed_in():
            return self._json(401, {"error": "로그인이 필요합니다."})

        if url.path == "/api/policy":
            return self._json(200, self._about())
        if url.path == "/api/monthly":
            try:
                data = app.store.monthly(query.get("month", [""])[0])
            except ValueError as e:
                return self._json(400, {"error": str(e)})
            return self._json(200, dict(data, keepDays=app.keep_days, company=app.company))
        days, filters = self._filters(query)
        if url.path == "/api/data":
            data = app.store.summary(days, filters)
            data["reportUrl"] = app.report_url
            data["joinUrl"] = app.join_url
            data["scope"] = "local" if app.host in LOCAL_HOSTS else "lan"
            return self._json(200, data)
        since = int((datetime.now() - timedelta(days=days - 1))
                    .replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["시각", "계정", "사이트", "종류", "값(일부)", "IP", "처리 결과"])
        for row in app.store.rows(since, filters):
            row = row[:-1] + (RESULT_NAMES.get(row[-1], row[-1]),)
            # 엑셀이 값을 수식으로 실행하지 않게 한다.
            writer.writerow(["'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v for v in row])
        return self._send(200, out.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8",
                          {"Content-Disposition": 'attachment; filename="garigae.csv"'})

    do_HEAD = do_GET  # noqa: N815

    def _body(self) -> Optional[bytes]:
        """본문을 읽는다. 길이가 없거나 너무 크면 응답을 보내고 None을 돌려준다."""
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self._send(411, b"length required")
            return None
        if not 0 < length <= MAX_BODY:
            self._send(413, b"too large")
            return None
        return self.rfile.read(length)

    def _form(self) -> Optional[dict]:
        """관리 화면이 보낸 JSON. 다른 사이트의 폼이 흉내 낼 수 없게 Content-Type을 확인한다."""
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            self._send(415, b"json only")
            return None
        body = self._body()
        if body is None:
            return None
        try:
            data = json.loads(body.decode("utf-8"))
        except ValueError:
            data = None
        if not isinstance(data, dict):
            self._send(400, b"bad request")
            return None
        return data

    def do_POST(self):  # noqa: N802
        app = self.app
        path = urlsplit(self.path).path
        if path == "/api/login":
            return self._login()
        if path == "/api/logout":
            app.logout(self._token())
            return self._json(200, {}, self._cookie("", 0))
        if path == "/api/setup":
            return self._setup()
        if path == "/api/control":
            return self._control()
        if path in ("/api/policy", "/api/company"):
            return self._save(path)

        prefix, _, key = path.rpartition("/")
        if prefix != "/report" or not self._key_ok(key):
            return self._send(404, b"not found")
        body = self._body()
        if body is None:
            return None
        try:
            account, site, findings = parse_report(body)
        except (ValueError, UnicodeDecodeError):
            return self._send(400, b"bad report")
        app.store.add(account, site, self.client_address[0], findings)
        return self._send(204)

    def _about(self) -> dict:
        app = self.app
        return dict(app.policy, labels=LABELS, company=app.company, keepDays=app.keep_days)

    def _save(self, path: str) -> None:
        """로그인한 관리자가 정책이나 회사 이름을 바꾼다."""
        app = self.app
        data = self._form()
        if data is None:
            return None
        if not self._signed_in():
            return self._json(401, {"error": "로그인이 필요합니다."})
        try:
            if path == "/api/policy":
                app.set_policy(clean_policy(data))
            else:
                app.settings["company"] = _clean(data.get("company"), 100)
                save_settings(app.directory, app.settings)
        except ValueError as e:
            return self._json(400, {"error": str(e)})
        return self._json(200, self._about())

    def _login(self) -> None:
        app = self.app
        ip = self.client_address[0]
        if app.locked(ip):
            return self._json(429, {"error": "로그인에 여러 번 실패했습니다. 5분 뒤에 다시 시도하세요."})
        data = self._form()
        if data is None:
            return None
        password = data.get("password")
        if not isinstance(password, str) or not check_password(password, app.settings.get("password")):
            app.fail(ip)
            return self._json(401, {"error": "비밀번호가 맞지 않습니다."})
        return self._json(200, {}, self._cookie(app.login(), SESSION_SECONDS))

    def _control(self) -> None:
        """같은 PC의 garigae 명령이 보내는 요청. server.lock의 값을 알아야 한다."""
        app = self.app
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            return self._send(404, b"not found")
        data = self._form()
        if data is None:
            return None
        token = data.get("token")
        if not isinstance(token, str) or not hmac.compare_digest(
            token.encode("utf-8"), app.control.encode("utf-8")
        ):
            return self._send(404, b"not found")
        action = data.get("action")
        if action == "setup":
            app.setup_token = secrets.token_urlsafe(18)
        self._json(200, app.status())
        if action == "stop":
            app.restart = False
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        return None

    def _setup(self) -> None:
        app = self.app
        data = self._form()
        if data is None:
            return None
        if not self._setup_allowed(data.get("token")):
            return self._json(403, {"error": "설정 주소가 올바르지 않습니다. 터미널에 나온 주소로 다시 여세요."})
        password = data.get("password")
        scope = "local" if app.host in LOCAL_HOSTS else "lan"
        if app.fixed_host is None:
            scope = data.get("scope")
        keep_days = app.keep_days if app.fixed_keep_days is not None else data.get("keepDays")
        if not isinstance(password, str) or not MIN_PASSWORD <= len(password) <= 200:
            return self._json(400, {"error": f"비밀번호는 {MIN_PASSWORD}자 이상이어야 합니다."})
        if scope not in ("local", "lan"):
            return self._json(400, {"error": "받을 범위가 올바르지 않습니다."})
        if isinstance(keep_days, bool) or not isinstance(keep_days, int) or not 0 <= keep_days <= 3650:
            return self._json(400, {"error": "보관 기간이 올바르지 않습니다."})

        restart = app.apply_setup(password, scope, keep_days)
        self._json(200, {"reportUrl": app.report_url, "joinUrl": app.join_url, "scope": scope,
                         "restart": restart},
                   self._cookie(app.login(), SESSION_SECONDS))
        print("\n설정을 마쳤습니다.", flush=True)
        if restart:
            app.restart = True
            # 응답을 보낸 뒤에 서버를 닫는다. 요청을 처리하는 중에는 닫을 수 없다.
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        else:
            _announce(app)
        return None


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, app: App, host: Optional[str] = None, port: Optional[int] = None):
        super().__init__((host or app.host, app.port if port is None else port), Handler)
        self.app = app
        app.port = self.server_address[1]


def _announce(app: App) -> None:
    if app.setup_token:
        print(f"  설정 마법사  {app.setup_url}")
        print("               브라우저에서 이 주소를 열어 설정을 마치세요.")
    if app.configured:
        print(f"  현황판       {app.url('/')}")
        print(f"  확장 설치    {app.join_url}")
        print("               직원 PC의 크롬에서 이 주소를 열면 확장 설치 마법사가 나옵니다.")
        if app.host in LOCAL_HOSTS:
            print("               지금은 이 PC에서 온 보고만 받습니다.")
    print(f"  저장 위치    {app.directory}", flush=True)


def _listen(app: App, cert: Optional[str], key: Optional[str]) -> Server:
    try:
        server = Server(app)
    except OSError as e:
        raise OSError(
            f"{app.host}:{app.port}에서 서버를 열지 못했습니다. "
            f"다른 프로그램이 이 포트를 쓰고 있으면 --port로 바꾸세요. ({e})"
        ) from e
    if cert:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        # 악수는 요청마다 따로 하게 해서, 느린 접속 하나가 다른 접속을 막지 않게 한다.
        server.socket = context.wrap_socket(
            server.socket, server_side=True, do_handshake_on_connect=False
        )
    return server


def main(argv: List[str]) -> int:
    p = argparse.ArgumentParser(
        prog="garigae serve",
        description="브라우저 확장이 보낸 가림 내역을 받아 현황판으로 보여 줍니다. "
        "처음 실행하면 브라우저에서 설정 마법사가 열립니다.",
    )
    p.add_argument("--port", type=int, default=8787, help="포트 (기본: 8787)")
    p.add_argument("--data", type=Path, default=None, metavar="DIR",
                   help="내역과 설정을 저장할 폴더 (기본: 설정 파일이 있는 폴더)")
    p.add_argument("--setup", action="store_true",
                   help="설정 마법사를 다시 엶. 비밀번호를 잊었을 때도 씀")
    p.add_argument("--no-browser", action="store_true", help="설정 마법사를 브라우저로 자동으로 열지 않음")
    p.add_argument("--stop", action="store_true", help="이 PC에서 실행 중인 관리 서버를 끔")
    p.add_argument("--host", default=None,
                   help="받을 주소를 직접 정함. 정하면 마법사에서 바꿀 수 없음 (예: 0.0.0.0)")
    p.add_argument("--keep-days", type=int, default=None, metavar="N",
                   help="내역을 보관할 일수를 직접 정함. 0이면 지우지 않음")
    p.add_argument("--cert", metavar="FILE", help="HTTPS 인증서 (PEM)")
    p.add_argument("--key", metavar="FILE", help="HTTPS 개인키 (PEM)")
    args = p.parse_args(argv)
    if bool(args.cert) != bool(args.key):
        p.error("--cert와 --key는 함께 써야 합니다.")
    if args.keep_days is not None and args.keep_days < 0:
        p.error("--keep-days는 0 이상이어야 합니다.")

    directory = args.data or config.path().parent
    directory.mkdir(parents=True, exist_ok=True)
    if args.stop:
        if control(directory, "stop") is None:
            print("실행 중인 관리 서버가 없습니다.")
            return 1
        print("관리 서버를 껐습니다.")
        return 0
    running = control(directory, "setup" if args.setup else "status")
    if running:
        # 자동 실행으로 이미 떠 있는 서버가 있다. 하나 더 띄우지 않는다.
        print("관리 서버가 이미 실행 중입니다. 끄려면 garigae serve --stop을 실행하세요.")
        if running.get("setupUrl"):
            print(f"  설정 마법사  {running['setupUrl']}")
            if not args.no_browser:
                webbrowser.open(running["setupUrl"])
        else:
            print(f"  현황판       {running.get('dashboardUrl')}")
        return 0 if args.setup else 1
    settings = load_settings(directory)
    store = Store(directory / "reports.db")
    app = App(directory, settings, store, port=args.port, host=args.host, keep_days=args.keep_days,
              scheme="https" if args.cert else "http", setup=args.setup)
    try:
        server = _listen(app, args.cert, args.key)
    except OSError:
        store.close()
        raise
    save_settings(directory, settings)  # 보고 키를 남긴다.
    app.write_lock()

    try:
        # 로그아웃하거나 운영체제가 끝내라고 할 때도 Ctrl+C처럼 정리하고 끝낸다.
        signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    except ValueError:
        pass  # 주 스레드가 아니면 등록할 수 없다.
    print("garigae 관리 서버를 시작했습니다. 끝내려면 Ctrl+C를 누르세요.")
    _announce(app)
    if app.setup_token and not args.no_browser:
        url = app.setup_url
        threading.Thread(target=lambda: webbrowser.open(url), daemon=True).start()

    try:
        while True:
            try:
                server.serve_forever()
            finally:
                server.server_close()
            if not app.restart:
                break
            # 마법사에서 받을 범위를 바꿨다. 새 주소로 다시 연다.
            app.restart = False
            server = _listen(app, args.cert, args.key)
            _announce(app)
    except KeyboardInterrupt:
        pass
    finally:
        app.remove_lock()
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
