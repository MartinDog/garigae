"""관리 서버. 브라우저 확장이 보낸 가림 내역을 받아 저장하고 현황판으로 보여 준다.

표준 라이브러리만 쓴다. 저장은 SQLite 파일 하나다.
받는 것은 계정, 사이트, 종류, 일부를 가린 값이다. 프롬프트 원문은 받지 않는다.
처음 실행하면 브라우저의 설정 마법사에서 관리자 비밀번호와 보고를 받을 PC를 정한다.
직원 PC에는 /join/<보고 키> 화면에서 보고 주소와 계정이 들어 있는 확장을 내려받아 넣는다.
확장은 /policy/<보고 키>에서 종류별 처리 방법과 금칙어를 받아 간다.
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
from datetime import date, datetime, timedelta
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import socketserver
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from . import __version__, backup, config, tls
from .rules import COMBO_NAMES, COMBOS, LABELS, MAX_LIMIT, MAX_WORDS, MIN_LIMIT, NAMES, PERSONAL, clean_words

MAX_BODY = 64 * 1024
MAX_FINDINGS = 200
RECENT = 200
CATEGORY = re.compile(r"[A-Z][A-Z0-9_]{0,31}\Z")
# 이만큼 접속하지 않은 계정은 확장이 꺼졌거나 지워졌을 수 있다고 알린다.
QUIET_DAYS = 7
# 가리기, 물어보기, 막기, 그대로. 확장의 settings.js와 같다.
ACTIONS = ("mask", "warn", "block", "allow")
# 첨부 파일을 다루는 방법. 물어보기는 읽을 수 있는 파일을 검사한 뒤에 묻는다.
# strict는 물어보되, 내용을 검사하지 못하는 파일은 막는다.
FILE_NAMES = {"warn": "물어보기", "strict": "검사한 파일만", "block": "막기", "allow": "묻지 않음"}
ACTION_NAMES = {"mask": "가리기", "warn": "물어보기", "block": "막기", "allow": "검사 안 함"}
# 확장이 보고하는 처리 결과. kept는 물어봤을 때 직원이 가리지 않기를 고른 것이다.
RESULT_NAMES = {"masked": "가림", "kept": "가리지 않음", "blocked": "막음"}
# 파일을 첨부하거나 막은 보고의 종류. 찾은 민감정보가 아니므로 건수에 섞지 않고 따로 센다.
FILE = "FILE"
# kept는 원본 그대로 첨부한 것. 예전 버전의 확장은 가려서 첨부한 것도 kept로 보냈다.
FILE_RESULTS = {"masked": "가려서 첨부", "kept": "원본 첨부", "unread": "검사 못 한 파일 첨부", "blocked": "첨부 차단"}
# 확장이 만드는 "일부를 가린 값"의 모양. 확장의 rules.js에 있는 hint와 같다.
# 이 모양이 아닌 값은 원문일 수 있으므로 저장하지 않는다.
_SHORT = r"[\x21-\x7e]{4}…[\x21-\x7e]{4}|\(키 [0-9]{1,3}자\)"
_SECRET = r"\(비밀번호 [0-9]{1,3}자\)"
VALUES = {label: re.compile(pattern) for label, pattern in {
    "PRIVATE_KEY": r"\(개인키\)", "JWT": _SHORT, "GITHUB_TOKEN": _SHORT, "AWS_KEY": _SHORT, "AWS_SECRET": _SHORT,
    "API_KEY": _SHORT, "URL_PASSWORD": _SECRET, "PASSWORD": _SECRET,
    "EMAIL": r"[^\s@*]\*\*\*@[^\s@*]{1,80}", "RRN": r"[0-9]{6}-[0-9]\*{6}", "PASSPORT": r"[A-Z]\*{4}[0-9]{4}",
    "CARD": r"[0-9]{4}-\*{4}-\*{4}-[0-9]{4}", "BRN": r"[0-9]{3}-\*\*-\*{5}", "ACCOUNT": r"\*{4}[0-9]{4}",
    "DRIVER": r"[0-9]{2}-[0-9]{2}-\*{6}-\*\*", "PHONE": r"[0-9]{2,3}-\*{4}-[0-9]{4}", "NAME": r"[^\s*]\*\*",
    "ADDRESS": r"[^*]{2} \*\*\*", "WORD": r"[^\s*]\*{1,8}", "FILE": r"파일 [0-9]{1,4}개",
}.items()}
# 확장이 보고마다 붙이는 번호. 같은 보고가 다시 와도 한 번만 저장한다.
EVENT_ID = re.compile(r"[0-9A-Za-z_-]{16,64}\Z")
RECEIVED_DAYS = 45
VERSION = re.compile(r"[0-9]{1,5}(\.[0-9]{1,5}){0,3}\Z")
POLICY_VERSION = re.compile(r"[0-9a-f]{12}\Z")
# 공용 보고 주소로 접속한 계정. 기기별 키가 없어 계정마다 한 줄로 적는다.
SHARED = "shared:"
# Claude Code 플러그인을 연결한 PC. 기기의 kind와 보고의 사이트 자리에 쓴다. company.py의 SITE와 같다.
CODE, CODE_SITE = "code", "Claude Code"
MAX_DEVICES = 5000
# 내려받고 한 번도 쓰지 않은 기기 키는 이만큼 지나면 지운다.
UNUSED_DAYS = 30
# 관리 화면에 로그인하는 사람의 역할. viewer는 현황과 보고서만 본다.
ROLES = {"admin": "관리자", "viewer": "열람자"}
USER_NAME = re.compile(r"[0-9A-Za-z가-힣._-]{1,30}\Z")
# 관리 화면의 접속 기록에 남기는 일
EVENTS = {
    "login": "로그인", "login_fail": "로그인 실패", "login_lock": "로그인 잠금", "logout": "로그아웃",
    "view": "내역 조회", "export": "내역 내려받기", "policy": "정책 변경", "company": "회사 이름 변경",
    "user_add": "사용자 추가", "user_role": "권한 변경", "user_password": "비밀번호 변경",
    "user_delete": "사용자 삭제", "setup": "설정 마법사", "audit_export": "접속 기록 내려받기",
    "settings": "보관 설정 변경", "backup": "백업", "backup_fail": "백업 실패", "restore": "백업으로 되돌림",
    "start": "서버 시작", "stop": "서버 종료",
    "device_add": "확장 설치 키 발급", "device_revoke": "확장 연결 끊기",
    "join_key": "설치 주소 새로 만듦", "report_key": "공용 보고 주소 새로 만듦",
    "collect": "수집 수준 변경", "address": "서버 주소 변경 확인", "checkup": "보안 점검",
}
# 사내 사전. 금칙어를 묶음으로 나누고 묶음마다 받을 PC를 정한다.
MAX_BOOKS = 20
MAX_BOOK_NAME = 30
# 말이 이보다 많은 묶음을 모든 PC에 주면 화면에서 받을 PC를 좁히라고 알린다. 명단을 통째로 넣는 것을 막으려는 것이다.
BIG_BOOK = 30
# 업종별 추천. 적지 않은 종류는 가린다. 법률 자문이 아니라 처음 정할 때의 출발점이다.
PRESETS = [
    {"id": "office", "name": "일반 사무", "files": "warn", "actions": {},
     "note": "모든 종류를 가려서 보냅니다. 업무가 끊기지 않습니다."},
    {"id": "clinic", "name": "병·의원, 약국", "files": "strict",
     "actions": {"RRN": "block", "PASSPORT": "block", "DRIVER": "block"},
     "note": "환자의 주민등록번호, 여권번호, 운전면허번호는 보내지 못하게 막습니다. 이름, 연락처, 주소는 가립니다. "
             "검사하지 못하는 파일(그림, PDF)은 첨부하지 못합니다."},
    {"id": "tax", "name": "세무·회계·법무", "files": "strict",
     "actions": {"RRN": "block", "PASSPORT": "block", "DRIVER": "block", "CARD": "block"},
     "note": "의뢰인의 주민등록번호, 여권번호, 운전면허번호, 카드번호는 막습니다. 계좌번호와 사업자등록번호는 가립니다. "
             "검사하지 못하는 파일은 첨부하지 못합니다."},
    {"id": "shop", "name": "쇼핑몰, 고객 상담", "files": "warn",
     "actions": {"RRN": "block", "CARD": "block"},
     "note": "고객의 이름, 연락처, 주소는 가려서 보내고 주민등록번호와 카드번호는 막습니다. 파일은 첨부하기 전에 묻습니다."},
    {"id": "dev", "name": "소프트웨어 개발", "files": "warn",
     "actions": {"PRIVATE_KEY": "block", "EMAIL": "warn"},
     "note": "개인키는 막고 나머지 키와 비밀번호는 가립니다. 코드와 로그에 흔한 이메일 주소는 가릴지 묻습니다."},
]
# 정책을 바꿀 때 보여 주는 지난 기록의 기간.
IMPACT_DAYS = 30
# 보안 점검을 이만큼 하지 않으면 종으로 알린다.
CHECKUP_DAYS = 30
# 점검할 때 관리자가 직접 확인하는 것. 서버가 알 수 없는 것들이다.
MANUAL = {
    "notice": ("고지와 동의", "직원에게 수집하는 내용을 알리고 동의서를 받았습니다."),
    "lock": ("서버 PC 잠금", "서버 PC에 로그인 비밀번호와 화면 잠금을 걸어 두었습니다."),
    "address": ("주소 고정", "공유기에서 서버 PC의 주소를 고정해 두었습니다."),
    "offsite": ("백업 따로 보관", "백업 파일을 서버 PC가 아닌 곳(USB, 다른 PC)에도 둡니다."),
    "leavers": ("퇴사자 정리", "퇴사한 직원의 PC는 연결을 끊고, 관리 서버의 계정도 지웠습니다."),
}
STATES = {"ok": "정상", "note": "참고", "warn": "확인 필요", "bad": "고쳐야 함"}
# 인증서가 만료되기 며칠 전부터 알릴지.
CERT_WARN_DAYS = 30
# 확장의 보고에서 무엇을 남길지. 뒤로 갈수록 많이 남긴다.
# stat: 날짜별 건수만(계정, 시각, IP, 값 없음). basic: 계정과 종류, 처리 결과. detail: 일부를 가린 값까지.
COLLECT = {"stat": "집계형", "basic": "기본형", "detail": "상세형"}
# 접속 기록은 1년 이상, 권한을 바꾼 기록은 3년 이상 남겨야 한다. (개인정보의 안전성 확보조치 기준 제5조, 제8조)
AUDIT_DAYS = 1095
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

LOCKED = "여러 번 실패했습니다. 5분 뒤에 다시 시도하세요."
NOT_ADMIN = "관리자만 할 수 있습니다."

PAGES = Path(__file__).parent
# 직원 PC에 내려 줄 확장의 파일. 시험 코드와 문서는 넣지 않는다.
EXTENSION_FILES = ("manifest.json", "managed_schema.json", "*.js", "*.html", "icons/*.png")
HOST = re.compile(r"[A-Za-z0-9.\-]{1,253}(:\d{1,5})?\Z")


def _clean(value: object, limit: int) -> str:
    if not isinstance(value, str):
        raise ValueError("문자열이 아닙니다")
    return "".join(ch for ch in value if ch.isprintable()).strip()[:limit]


def clean_value(category: str, value: object) -> str:
    """확장이 보낸 값이 그 종류의 가린 모양일 때만 돌려준다. 아니면 빈 값. 종류와 처리 결과는 그래도 남는다."""
    pattern = VALUES.get(category)
    return value if isinstance(value, str) and pattern and pattern.fullmatch(value) else ""


def device_id(key: str) -> str:
    """기기 키는 저장하지 않는다. 이 해시로 알아본다."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


def policy_version(policy: dict) -> str:
    """정책의 내용으로 만든 번호. 확장이 이 번호를 되돌려 보내면 그 정책을 쓰고 있다는 뜻이다."""
    text = json.dumps(policy, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def newer(a: str, b: str) -> bool:
    """버전 a가 b보다 높은지."""
    number = lambda v: [int(n) for n in v.split(".")]  # noqa: E731
    return number(a) > number(b)


def parse_report(body: bytes) -> Tuple[str, str, List[Tuple[str, str, str]], Optional[str]]:
    """확장이 보낸 본문을 (계정, 사이트, [(종류, 값, 처리 결과)], 보고 번호)로 바꾼다. 형식이 다르면 ValueError."""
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
        if not isinstance(result, str) or result not in FILE_RESULTS:
            raise ValueError("처리 결과가 올바르지 않습니다")
        if category != FILE and result not in RESULT_NAMES:
            raise ValueError("처리 결과가 올바르지 않습니다")
        findings.append((category, clean_value(category, item.get("value", "")), result))
    event = data.get("id")  # 예전 버전의 확장은 보내지 않는다.
    if event is not None and not (isinstance(event, str) and EVENT_ID.match(event)):
        raise ValueError("보고 번호가 올바르지 않습니다")
    return _clean(data.get("account", ""), 100), _clean(data.get("site", ""), 100), findings, event


def clean_books(value: object) -> list:
    """사내 사전의 묶음들. 이름, 말, 받을 PC의 계정. 받을 PC가 없으면 모든 PC가 받는다."""
    if not isinstance(value, list):
        raise ValueError("사내 사전의 형식이 올바르지 않습니다.")
    books, names = [], set()
    for item in value:
        if not isinstance(item, dict) or not isinstance(item.get("words", []), list) \
                or not isinstance(item.get("to", []), list):
            raise ValueError("사내 사전의 형식이 올바르지 않습니다.")
        name = _clean(item.get("name", ""), MAX_BOOK_NAME)
        words = clean_words(item.get("words", []))
        if not name and not words:
            continue  # 비워 둔 묶음
        # 받을 PC가 비면 모든 PC가 받는다. 화면에서 "고른 PC만"을 고르고 아무것도 고르지 않은 것을 그렇게 읽으면 안 된다.
        if item.get("some") and not any(isinstance(a, str) and a.strip() for a in item.get("to", [])):
            raise ValueError(f"사내 사전 '{name or '(이름 없음)'}' 묶음을 받을 PC를 고르세요.")
        if not name:
            raise ValueError("사내 사전의 묶음마다 이름을 적으세요.")
        if name in names:
            raise ValueError(f"사내 사전에 이름이 같은 묶음이 있습니다: {name}")
        names.add(name)
        to = [account for account in dict.fromkeys(_clean(account, 100) for account in item.get("to", [])) if account]
        books.append({"name": name, "words": words, "to": to})
    if len(books) > MAX_BOOKS:
        raise ValueError(f"사내 사전의 묶음은 {MAX_BOOKS}개까지 만들 수 있습니다.")
    return books


def words_for(policy: dict, account: str = "", personal: bool = False) -> list:
    """PC 한 대가 받을 금칙어. 받을 PC를 정한 묶음은 PC별 주소로 설치한 그 계정에만 준다.

    공용 주소에서는 계정 이름을 확장이 알려 주므로 믿지 않는다. 이름만 바꿔 남의 묶음을 받아 갈 수 있기 때문이다.
    """
    words: dict = {}
    for word in policy["words"]:
        words.setdefault(word.lower(), word)
    for book in policy.get("books", []):
        if not book["to"] or (personal and account in book["to"]):
            for word in book["words"]:
                words.setdefault(word.lower(), word)
    return list(words.values())


def preset_policy(preset: dict) -> dict:
    return {"actions": {label: preset["actions"].get(label, "mask") for label in LABELS}, "files": preset["files"]}


def clean_policy(data: dict) -> dict:
    """관리 화면이나 저장된 파일의 정책을 확인한다. 적지 않은 종류는 가린다."""
    actions = data.get("actions", {})
    words = data.get("words", [])
    if not isinstance(actions, dict) or not isinstance(words, list):
        raise ValueError("정책의 형식이 올바르지 않습니다.")
    files = data.get("files", "warn")
    if not isinstance(files, str) or files not in FILE_NAMES:
        raise ValueError("첨부 파일을 다루는 방법이 올바르지 않습니다.")
    if any(label not in LABELS or action not in ACTIONS for label, action in actions.items()):
        raise ValueError("모르는 종류나 처리 방법이 있습니다.")
    # 한 번에 보내는 개인정보가 limit건 이상이면 막는다. 0이면 쓰지 않는다.
    limit = data.get("limit", 0)
    if isinstance(limit, bool) or not isinstance(limit, int) or not (limit == 0 or MIN_LIMIT <= limit <= MAX_LIMIT):
        raise ValueError(f"한 번에 보낼 수 있는 개인정보의 수는 {MIN_LIMIT}에서 {MAX_LIMIT} 사이로 정하세요. 쓰지 않으려면 비워 두세요.")
    # 이름과 같은 줄에 있으면 막을 종류의 묶음.
    combos = data.get("combos", [])
    if not isinstance(combos, list) or any(not isinstance(name, str) or name not in COMBOS for name in combos):
        raise ValueError("모르는 조합이 있습니다.")
    # Claude Code 플러그인이 찾은 것도 보고받을지. 직원의 업무 기록이 늘어나므로 관리자가 켜야 받는다.
    code_report = data.get("codeReport", False)
    if not isinstance(code_report, bool):
        raise ValueError("Claude Code의 보고를 받을지는 켬이나 끔으로 정하세요.")
    policy = {"actions": {label: actions.get(label, "mask") for label in LABELS},
              "files": files, "words": clean_words(words), "books": clean_books(data.get("books", [])),
              "limit": limit, "combos": [name for name in COMBOS if name in combos], "codeReport": code_report}
    # 확장은 금칙어를 MAX_WORDS개까지만 받는다. 넘으면 뒤의 말이 조용히 빠지므로 저장할 때 막는다.
    for account in [""] + sorted({account for book in policy["books"] for account in book["to"]}):
        count = len(words_for(policy, account, personal=True))
        if count > MAX_WORDS:
            raise ValueError(f"PC 한 대가 받는 금칙어는 {MAX_WORDS}개까지입니다. "
                             f"지금은 {account + ' PC' if account else '모든 PC'}에 {count}개가 갑니다.")
    return policy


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


def extension_version() -> str:
    """이 서버가 나눠 주는 확장의 버전. 확장 파일이 없으면 빈 값."""
    try:
        version = json.loads((extension_dir() / "manifest.json").read_text("utf-8")).get("version")
    except (OSError, ValueError):
        return ""
    return version if isinstance(version, str) and VERSION.match(version) else ""


def extension_zip(report_url: str, account: str, policy: Optional[dict] = None) -> bytes:
    """보고 주소와 계정을 deploy.json으로 넣은 확장. 압축을 풀어 크롬에 넣으면 따로 설정할 것이 없다.

    지금의 회사 정책도 함께 넣는다. 서버에서 정책을 처음 받기 전에도 그 정책대로 가린다.
    """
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
            json.dumps(dict({"reportUrl": report_url, "account": account}, **({"policy": policy} if policy else {})),
                       ensure_ascii=False, indent=2) + "\n",
        )
    return out.getvalue()


def span(days: int, end: Optional[date], now: datetime) -> Tuple[datetime, Optional[int]]:
    """처음 날의 0시와, 끝나는 시각(지금까지면 None)."""
    last = datetime(end.year, end.month, end.day) if end else now.replace(hour=0, minute=0, second=0, microsecond=0)
    return last - timedelta(days=days - 1), int((last + timedelta(days=1)).timestamp()) if end else None


class Store:
    def __init__(self, path: Path, keep_days: int = 90, audit_days: int = AUDIT_DAYS):
        self.keep_days = keep_days
        self.audit_days = audit_days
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
            # 날짜별 건수와 달마다 확장을 쓴 계정의 수. 누구의 것인지는 남기지 않으므로,
            # 내역을 지운 뒤에도 지난 달의 보고서를 낼 수 있다.
            fresh = not self.db.execute("SELECT 1 FROM sqlite_master WHERE name = 'stat'").fetchone()
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS stat ("
                "day TEXT NOT NULL, category TEXT NOT NULL, site TEXT NOT NULL, result TEXT NOT NULL, "
                "n INTEGER NOT NULL, PRIMARY KEY (day, category, site, result))"
            )
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS month_account ("
                "month TEXT PRIMARY KEY, n INTEGER NOT NULL, first TEXT NOT NULL)"
            )
            if fresh:  # 예전 버전에서 받아 둔 내역으로 채운다.
                self.db.execute(
                    "INSERT OR IGNORE INTO active SELECT DISTINCT date(ts, 'unixepoch', 'localtime'), account "
                    "FROM finding WHERE account != ''")
                self.db.execute(
                    "INSERT INTO stat SELECT date(ts, 'unixepoch', 'localtime'), category, site, result, COUNT(*) "
                    "FROM finding GROUP BY 1, 2, 3, 4")
                self.db.execute(
                    "INSERT INTO month_account SELECT substr(day, 1, 7), COUNT(DISTINCT account), MIN(day) "
                    "FROM active GROUP BY 1")
            # 직원 PC마다 내준 키와, 확장이 알려 준 버전. id는 키의 해시다.
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS device ("
                "id TEXT PRIMARY KEY, account TEXT NOT NULL, made INTEGER NOT NULL, "
                "seen INTEGER NOT NULL DEFAULT 0, version TEXT NOT NULL DEFAULT '', "
                "policy TEXT NOT NULL DEFAULT '', revoked INTEGER NOT NULL DEFAULT 0)"
            )
            if "kind" not in [row[1] for row in self.db.execute("PRAGMA table_info(device)")]:
                # 브라우저 확장은 비어 있고, Claude Code 플러그인은 code다.
                self.db.execute("ALTER TABLE device ADD COLUMN kind TEXT NOT NULL DEFAULT ''")
            # 이미 받은 보고의 번호. 확장은 응답을 받지 못하면 같은 보고를 다시 보낸다.
            self.db.execute("CREATE TABLE IF NOT EXISTS received (id TEXT PRIMARY KEY, ts INTEGER NOT NULL)")
            # 관리 화면의 접속 기록. 줄마다 앞 줄의 해시를 이어, 중간을 고치거나 지우면 드러나게 한다.
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS audit ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, user TEXT NOT NULL, "
                "ip TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL, "
                "prev TEXT NOT NULL, hash TEXT NOT NULL)"
            )

    def close(self) -> None:
        self.db.close()

    def copy_to(self, path: Path) -> None:
        """쓰는 중에도 온전한 사본을 만든다."""
        with self.lock:
            copy = sqlite3.connect(str(path))
            try:
                self.db.backup(copy)
            finally:
                copy.close()

    def purge(self, now: Optional[float] = None) -> None:
        """보관 기간이 지난 내역을 지운다."""
        now = time.time() if now is None else now
        self.purged = now
        with self.lock, self.db:
            self.db.execute("DELETE FROM received WHERE ts < ?", (int(now) - RECEIVED_DAYS * 86400,))
            self.db.execute("DELETE FROM device WHERE seen = 0 AND revoked = 0 AND made < ?",
                            (int(now) - UNUSED_DAYS * 86400,))
        if self.audit_days > 0:
            with self.lock, self.db:
                limit = now - self.audit_days * 86400
                self.db.execute("DELETE FROM audit WHERE ts < ?", (int(limit),))
                self.db.execute("DELETE FROM stat WHERE day < ?", (self._day(limit),))
                self.db.execute("DELETE FROM month_account WHERE month < ?", (self._day(limit)[:7],))
        if self.keep_days > 0:
            with self.lock, self.db:
                self.db.execute(
                    "DELETE FROM finding WHERE ts < ?", (int(now) - self.keep_days * 86400,)
                )
                # 달마다 한 번만 세려면 이번 달에 접속한 계정은 말일까지 알아야 한다.
                self.db.execute(
                    "DELETE FROM active WHERE day < ?",
                    (min(self._day(now - self.keep_days * 86400), self._day(now)[:7]),)
                )

    @staticmethod
    def _day(ts: float) -> str:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")

    def touch(self, account: str, now: Optional[float] = None) -> None:
        """오늘 확장을 쓴 계정으로 적어 둔다."""
        if not account:
            return
        day = self._day(time.time() if now is None else now)
        month = day[:7]
        with self.lock, self.db:
            known = self.db.execute(
                "SELECT 1 FROM active WHERE day >= ? AND day < ? AND account = ? LIMIT 1",
                (month, month + "~", account)).fetchone()
            added = self.db.execute(
                "INSERT OR IGNORE INTO active SELECT ?, ? "
                "WHERE (SELECT COUNT(*) FROM active WHERE day = ?) < ?",
                (day, account, day, MAX_ACCOUNTS),
            ).rowcount
            if added > 0 and not known:
                self.db.execute(
                    "INSERT INTO month_account VALUES (?, 1, ?) "
                    "ON CONFLICT (month) DO UPDATE SET n = n + 1, first = MIN(first, excluded.first)",
                    (month, day))

    def enroll(self, account: str, now: Optional[float] = None, kind: str = "") -> str:
        """직원 PC 한 대가 쓸 키를 만든다. 키는 여기서 한 번 돌려줄 뿐 저장하지 않는다."""
        now = time.time() if now is None else now
        key = secrets.token_urlsafe(24)
        with self.lock, self.db:
            if self.db.execute("SELECT COUNT(*) FROM device").fetchone()[0] >= MAX_DEVICES:
                raise ValueError("등록한 PC가 너무 많습니다. 쓰지 않는 PC의 연결을 끊으세요.")
            self.db.execute("INSERT INTO device (id, account, made, kind) VALUES (?, ?, ?, ?)",
                            (device_id(key), account, int(now), kind))
        return key

    def kind(self, device: str) -> str:
        """기기가 브라우저 확장("")인지 Claude Code 플러그인(code)인지."""
        rows = self._query("SELECT kind FROM device WHERE id = ?", [device])
        return rows[0][0] if rows else ""

    def owner(self, key: str) -> Optional[str]:
        """기기 키의 계정. 모르는 키이거나 연결을 끊은 키면 None."""
        rows = self._query("SELECT account FROM device WHERE id = ? AND revoked = 0", [device_id(key)])
        return rows[0][0] if rows else None

    def contact(self, device: str, account: str, version: str = "", policy: str = "",
                now: Optional[float] = None) -> None:
        """확장이 접속한 시각과 알려 준 버전을 적는다. 알려 주지 않은 것은 그대로 둔다."""
        now = int(time.time() if now is None else now)
        with self.lock, self.db:
            done = self.db.execute(
                "UPDATE device SET seen = ?, version = CASE WHEN ? != '' THEN ? ELSE version END, "
                "policy = CASE WHEN ? != '' THEN ? ELSE policy END, "
                # 공용 주소를 바꾼 뒤에 새 주소로 다시 접속한 계정은 다시 보여 준다.
                "revoked = CASE WHEN id LIKE ? THEN 0 ELSE revoked END WHERE id = ?",
                (now, version, version, policy, policy, SHARED + "%", device)).rowcount
            if not done and device.startswith(SHARED):
                self.db.execute(
                    "INSERT INTO device (id, account, made, seen, version, policy) SELECT ?, ?, ?, ?, ?, ? "
                    "WHERE (SELECT COUNT(*) FROM device) < ?", (device, account, now, now, version, policy, MAX_DEVICES))

    def revoke(self, short: str) -> Optional[str]:
        """기기 키 하나를 못 쓰게 한다. 그 계정의 이름을 돌려준다. 없으면 None."""
        with self.lock, self.db:
            rows = self.db.execute(
                "SELECT id, account FROM device WHERE substr(id, 1, 12) = ? AND revoked = 0 AND id NOT LIKE ?",
                (short, SHARED + "%")).fetchall()
            if len(rows) != 1:
                return None
            self.db.execute("UPDATE device SET revoked = 1 WHERE id = ?", (rows[0][0],))
        return rows[0][1]

    def forget_shared(self) -> None:
        """공용 보고 주소를 바꿨다. 예전 주소로 접속하던 계정은 목록에서 뺀다. 새 주소로 접속하면 다시 나온다."""
        with self.lock, self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO device (id, account, made) SELECT DISTINCT ? || account, account, 0 FROM active "
                "WHERE account NOT IN (SELECT account FROM device)", (SHARED,))
            self.db.execute("UPDATE device SET revoked = 1 WHERE id LIKE ?", (SHARED + "%",))

    def devices(self, now: Optional[float] = None) -> List[dict]:
        """확장을 넣은 PC마다 마지막으로 접속한 날, 지난 날수, 확장 버전, 쓰고 있는 정책의 번호. 오래된 것부터.

        공용 주소로 접속한 계정은 PC를 구별하지 못해 계정마다 한 줄이다. 아직 접속한 적이 없으면 last가 비어 있다.
        """
        today = date.fromtimestamp(time.time() if now is None else now)
        since = lambda day: (today - date.fromisoformat(day)).days  # noqa: E731
        rows, known = [], set()
        for key, account, seen, version, policy, revoked, kind in self._query(
                "SELECT id, account, seen, version, policy, revoked, kind FROM device", []):
            known.add(account)
            if revoked:
                continue
            last = self._day(seen) if seen else ""
            shared = key.startswith(SHARED)
            rows.append({"id": "" if shared else key[:12], "name": account, "last": last,
                         "days": since(last) if last else None, "version": version, "policy": policy, "shared": shared,
                         "kind": kind})
        # 이 표를 두기 전부터 접속하던 계정
        for name, day in self._query("SELECT account, MAX(day) FROM active GROUP BY 1", []):
            if name not in known:
                rows.append({"id": "", "name": name, "last": day, "days": since(day),
                             "version": "", "policy": "", "shared": True, "kind": ""})
        return sorted(rows, key=lambda row: (row["last"] or "9999", row["name"]))

    def log_policy(self, policy: dict, now: Optional[float] = None) -> None:
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO policy_log VALUES (?, ?, ?)",
                (int(time.time() if now is None else now), json.dumps(dict(policy["actions"], **{FILE: policy["files"]})),
                 len({word.lower() for book in [policy] + policy.get("books", []) for word in book["words"]})),
            )

    def add(self, account: str, site: str, ip: str, findings: List[Tuple[str, str, str]],
            now: Optional[float] = None, event_id: Optional[str] = None, collect: str = "detail") -> bool:
        """보고를 저장한다. 이미 받은 번호의 보고면 저장하지 않고 False를 돌려준다.

        collect가 detail이 아니면 값을 남기지 않고, stat이면 계정과 IP, 시각도 남기지 않는다(날짜만).
        stat에서는 보고한 계정이 접속했다고 적지도 않는다. 접속은 정책을 받아 갈 때 따로 적힌다.
        """
        now = time.time() if now is None else now
        if now - self.purged > 86400:
            self.purge(now)
        if collect != "stat":
            self.touch(account, now)
        event = secrets.token_hex(8)
        if collect != "detail":  # 파일은 값 자리에 개수가 들어 있다.
            findings = [(category, value if category == FILE else "", result) for category, value, result in findings]
        at = int(now)
        if collect == "stat":
            account = ip = ""
            at = int(datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        with self.lock, self.db:
            if event_id and not self.db.execute(
                    "INSERT OR IGNORE INTO received VALUES (?, ?)", (event_id, int(now))).rowcount:
                return False
            self.db.executemany(
                "INSERT INTO finding (ts, event, account, site, ip, category, value, result) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(at, event, account, site, ip, *finding) for finding in findings],
            )
            self.db.executemany(
                "INSERT INTO stat VALUES (?, ?, ?, ?, 1) "
                "ON CONFLICT (day, category, site, result) DO UPDATE SET n = n + 1",
                [(self._day(now), category, site, result) for category, _, result in findings],
            )
        return True

    def reduce(self, collect: str) -> None:
        """수집 수준을 낮췄을 때, 이미 받아 둔 내역도 그 수준에 맞춘다. 되돌릴 수 없다."""
        with self.lock, self.db:
            if collect != "detail":
                self.db.execute("UPDATE finding SET value = '' WHERE category != ?", (FILE,))
            if collect == "stat":
                self.db.execute(
                    "UPDATE finding SET account = '', ip = '', "
                    "ts = CAST(strftime('%s', date(ts, 'unixepoch', 'localtime'), 'utc') AS INTEGER)")

    def seen(self, account: str, since: int) -> bool:
        """그 계정의 보고가 since 뒤에 들어왔는지. 직원 PC의 설치 마법사가 연결을 확인할 때 쓴다."""
        return bool(self._query(
            "SELECT 1 FROM finding WHERE account = ? AND ts >= ? LIMIT 1", [account, since]
        ))

    def _where(self, since: int, filters: Dict[str, str], skip: str = "",
               until: Optional[int] = None) -> Tuple[str, list]:
        clauses, args = ["ts >= ?"], [since]
        if until is not None:
            clauses.append("ts < ?")
            args.append(until)
        for column in ("account", "category", "site"):
            if column in filters and column != skip:
                clauses.append(f"{column} = ?")
                args.append(filters[column])
        return " WHERE " + " AND ".join(clauses), args

    def _query(self, sql: str, args: list) -> list:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def impact(self, days: int, now: Optional[float] = None) -> dict:
        """지난 days일의 기록에서 종류마다 그 종류가 들어 있던 보고의 수와 계정의 수, 보고 하나에 든 개인정보의 수.

        정책을 바꾸기 전에 얼마나 자주 나오던 것인지 보여 주려는 것이다. 보고 하나는 대체로 전송 한 번이다.
        sizes는 {개인정보의 수: 그런 보고의 수}. 같은 값이 여러 번 나온 것도 따로 센 것이다.
        """
        since = int((time.time() if now is None else now) - days * 86400)
        kinds = {
            category: {"sends": sends, "accounts": accounts, "findings": findings}
            for category, sends, accounts, findings in self._query(
                "SELECT category, COUNT(DISTINCT event), COUNT(DISTINCT NULLIF(account, '')), COUNT(*) "
                "FROM finding WHERE ts >= ? GROUP BY category", [since])
        }
        marks = ", ".join("?" * len(PERSONAL))
        sizes = self._query(
            f"SELECT n, COUNT(*) FROM (SELECT COUNT(*) AS n FROM finding WHERE ts >= ? AND category IN ({marks}) "
            "GROUP BY event) GROUP BY n", [since, *PERSONAL])
        return {"days": days, "kinds": kinds, "sizes": {str(n): events for n, events in sizes}}

    def rows(self, since: int, filters: Dict[str, str], limit: int = -1, until: Optional[int] = None) -> list:
        where, args = self._where(since, filters, until=until)
        return self._query(
            "SELECT strftime('%Y-%m-%d %H:%M', ts, 'unixepoch', 'localtime'), "
            "account, site, category, value, ip, result FROM finding"
            + where + " ORDER BY ts DESC, id DESC LIMIT ?",
            args + [limit],
        )

    def summary(self, days: int, filters: Dict[str, str], now: Optional[datetime] = None,
                end: Optional[date] = None) -> dict:
        """end까지(없으면 오늘까지) days일의 집계. 날짜는 서버 PC의 시간대로 나눈다.

        handled는 가리거나 막은 건수다.
        """
        now = now or datetime.now()
        first, until = span(days, end, now)
        since = int(first.timestamp())
        where, args = self._where(since, filters, until=until)
        every, where = where, where + f" AND category != '{FILE}'"
        handled = "COALESCE(SUM(result IN ('masked', 'blocked')), 0)"

        findings, done, events, accounts = self._query(
            f"SELECT COUNT(*), {handled}, COUNT(DISTINCT event), COUNT(DISTINCT account) FROM finding"
            + where,
            args,
        )[0]
        counts = {
            day: (count, h) for day, count, h in self._query(
                f"SELECT date(ts, 'unixepoch', 'localtime'), COUNT(*), {handled} FROM finding"
                + where + " GROUP BY 1",
                args,
            )
        }
        daily = []
        for i in range(days):
            day = (first + timedelta(days=i)).strftime("%Y-%m-%d")
            count, h = counts.get(day, (0, 0))
            daily.append({"day": day, "count": count, "handled": h})

        def total(start: datetime, stop: datetime) -> tuple:
            w, a = self._where(int(start.timestamp()), filters, until=int(stop.timestamp()))
            return self._query(f"SELECT COUNT(*), {handled} FROM finding{w} AND category != '{FILE}'", a)[0]

        # 바로 앞의 같은 기간과 견준다. 그 기간의 자료가 처음부터 다 남아 있을 때만 의미가 있다.
        ago = timedelta(days=days)
        before = None
        oldest = self._query("SELECT MIN(day) FROM (SELECT day FROM stat UNION SELECT day FROM active)", [])[0][0]
        kept = self.keep_days == 0 or first - ago >= now - timedelta(days=self.keep_days)
        if kept and oldest and oldest <= (first - ago).strftime("%Y-%m-%d"):
            count, h = total(first - ago, first if end else now - ago)
            before = {"findings": count, "handled": h}

        def ranked(column: str) -> list:
            rows = self._query(
                f"SELECT {column}, COUNT(*) FROM finding" + where + " GROUP BY 1 ORDER BY 2 DESC, 1", args)
            return [{"name": name, "count": count} for name, count in rows]

        def options(column: str) -> list:
            # 고른 값이 목록에서 사라지지 않도록, 자기 자신의 조건은 빼고 센다.
            w, a = self._where(since, filters, skip=column, until=until)
            if column == "category":
                w += f" AND category != '{FILE}'"
            return [r[0] for r in self._query(f"SELECT DISTINCT {column} FROM finding" + w + " ORDER BY 1", a)]

        # 첨부 파일은 종류를 골라도 그대로 보여 준다.
        w, a = self._where(since, filters, skip="category", until=until)
        attached: Dict[str, dict] = {}
        for name, result, count in self._query(
                f"SELECT account, result, COUNT(*) FROM finding{w} AND category = '{FILE}' "
                "GROUP BY 1, 2 ORDER BY 1", a):
            attached.setdefault(name, dict.fromkeys(FILE_RESULTS, 0))[result] = count

        return {
            "days": days,
            "keepDays": self.keep_days,
            "files": sorted((dict(counts, name=name) for name, counts in attached.items()),
                            key=lambda row: -sum(row[r] for r in FILE_RESULTS)),
            "rows": self._query("SELECT COUNT(*) FROM finding" + every, args)[0][0],
            "totals": {"findings": findings, "handled": done, "events": events, "accounts": accounts},
            "today": total(now.replace(hour=0, minute=0, second=0, microsecond=0), now + timedelta(days=1))[0],
            "before": before,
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
                for row in self.rows(since, filters, RECENT, until)
            ],
        }


    @staticmethod
    def _seal(prev: str, row: tuple) -> str:
        return hashlib.sha256(json.dumps([prev, *row], ensure_ascii=False).encode("utf-8")).hexdigest()

    def log(self, user: str, ip: str, event: str, detail: str = "", now: Optional[float] = None) -> None:
        """관리 화면에서 한 일을 적는다."""
        row = (int(time.time() if now is None else now), user, ip, event, detail[:500])
        with self.lock, self.db:
            last = self.db.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
            prev = last[0] if last else ""
            self.db.execute(
                "INSERT INTO audit (ts, user, ip, event, detail, prev, hash) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (*row, prev, self._seal(prev, row)),
            )

    def audit(self, filters: Dict[str, str], since: int = 0, limit: int = -1) -> List[tuple]:
        """접속 기록을 최근 것부터 돌려준다. (시각, 사용자, IP, 한 일, 내용)"""
        where, args = " WHERE ts >= ?", [since]
        for key in ("user", "event"):
            if key in filters:
                where += f" AND {key} = ?"
                args.append(filters[key])
        return self._query(
            "SELECT strftime('%Y-%m-%d %H:%M:%S', ts, 'unixepoch', 'localtime'), user, ip, event, detail "
            "FROM audit" + where + " ORDER BY id DESC LIMIT ?", args + [limit])

    def audit_ok(self) -> bool:
        """중간이 고쳐지거나 빠진 줄이 없는지 본다. 보관 기간이 지나 앞에서부터 지운 것은 괜찮다."""
        before = None
        for *row, prev, seal in self._query(
                "SELECT ts, user, ip, event, detail, prev, hash FROM audit ORDER BY id", []):
            if (before is not None and prev != before) or seal != self._seal(prev, tuple(row)):
                return False
            before = seal
        return True

    def monthly(self, month: str) -> dict:
        """한 달의 집계. 거래처에 낼 수 있게 계정 이름과 값은 넣지 않는다."""
        first, last = month_range(month)
        span = [int(first.timestamp()), int(last.timestamp())]
        days = [first.strftime("%Y-%m-%d"), last.strftime("%Y-%m-%d")]
        where = " FROM stat WHERE day >= ? AND day < ?"
        counts = {
            (category, result): count for category, result, count in self._query(
                "SELECT category, result, SUM(n)" + where + " GROUP BY 1, 2", days)
        }
        files = {r: counts.pop((FILE, r), 0) for r in FILE_RESULTS}
        accounts = self._query("SELECT n FROM month_account WHERE month = ?", [month])
        before = self._query(
            "SELECT ts, actions, words FROM policy_log WHERE ts < ? ORDER BY ts DESC, rowid DESC LIMIT 1",
            [span[1]])
        changes = self._query(
            "SELECT DISTINCT date(ts, 'unixepoch', 'localtime') FROM policy_log "
            "WHERE ts >= ? AND ts < ? ORDER BY 1", span)
        oldest = self._query(
            "SELECT MIN(d) FROM (SELECT MIN(first) AS d FROM month_account "
            "UNION ALL SELECT MIN(day) FROM stat)", [])[0][0]
        # 기록하기 전에는 모두 가렸다.
        actions = json.loads(before[0][1]) if before else {}
        extra = sorted({category for category, _ in counts} - set(LABELS))
        return {
            "month": month,
            "accounts": accounts[0][0] if accounts else 0,
            "totals": {r: sum(n for (_, b), n in counts.items() if r == b) for r in RESULT_NAMES},
            "categories": [
                {"name": label, "action": actions.get(label, "mask"),
                 "counts": {r: counts.get((label, r), 0) for r in RESULT_NAMES}}
                for label in LABELS + extra
            ],
            "sites": [{"name": name, "count": count} for name, count in self._query(
                "SELECT site, SUM(n)" + where + f" AND category != '{FILE}' GROUP BY 1 ORDER BY 2 DESC, 1", days)],
            "words": before[0][2] if before else 0,
            "fileCounts": files,
            "files": actions.get(FILE),  # 이 기능이 없던 때의 기록에는 없다.
            "policyChanges": [row[0] for row in changes],
            # 이 날보다 앞의 기록은 없다. 서버를 늦게 설치했거나 보관 기간이 지나 지워졌다.
            "oldest": oldest,
        }


def hash_password(password: str, salt: Optional[str] = None) -> dict:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ROUNDS)
    return {"salt": salt, "hash": digest.hex(), "rounds": PBKDF2_ROUNDS}


def clean_password(password: object) -> str:
    if not isinstance(password, str) or not MIN_PASSWORD <= len(password) <= 200:
        raise ValueError(f"비밀번호는 {MIN_PASSWORD}자 이상이어야 합니다.")
    return password


def policy_changes(before: dict, after: dict) -> str:
    """정책에서 바뀐 것을 한 줄로 적는다. 금칙어는 그 자체가 비밀일 수 있어 개수만 적는다."""
    names = dict(ACTION_NAMES)
    parts = [
        f"{NAMES[label]}: {names[before['actions'][label]]} → {names[after['actions'][label]]}"
        for label in LABELS if before["actions"][label] != after["actions"][label]
    ]
    if before["files"] != after["files"]:
        parts.append(f"첨부 파일: {FILE_NAMES[before['files']]} → {FILE_NAMES[after['files']]}")
    limit = lambda n: f"{n}건 이상 막기" if n else "쓰지 않음"  # noqa: E731
    if before.get("limit", 0) != after.get("limit", 0):
        parts.append(f"한 번에 보내는 개인정보: {limit(before.get('limit', 0))} → {limit(after.get('limit', 0))}")
    for name in COMBOS:
        was_on, now_on = name in before.get("combos", []), name in after.get("combos", [])
        if was_on != now_on:
            parts.append(f"{COMBO_NAMES[name]}가 같은 줄에 있으면 막기: {'켬' if now_on else '끔'}")
    if before.get("codeReport", False) != after.get("codeReport", False):
        parts.append(f"Claude Code의 탐지 보고: {'받음' if after.get('codeReport') else '받지 않음'}")
    old, new = set(before["words"]), set(after["words"])
    if old != new:
        parts.append(f"금칙어 {len(old)}개 → {len(new)}개 (추가 {len(new - old)}, 삭제 {len(old - new)})")
    scope = lambda book: f"{len(book['to'])}대" if book["to"] else "모든 PC"  # noqa: E731
    was = {book["name"]: book for book in before.get("books", [])}
    now = {book["name"]: book for book in after.get("books", [])}
    for name in list(was) + [name for name in now if name not in was]:
        a, b = was.get(name), now.get(name)
        if a and not b:
            parts.append(f"사내 사전 '{name}' 삭제")
        elif b and not a:
            parts.append(f"사내 사전 '{name}' 추가 (말 {len(b['words'])}개, 받는 PC {scope(b)})")
        elif a != b:
            changed = []
            if set(a["words"]) != set(b["words"]):
                changed.append(f"말 {len(a['words'])}개 → {len(b['words'])}개")
            if a["to"] != b["to"]:
                changed.append(f"받는 PC {scope(a)} → {scope(b)}")
            parts.append(f"사내 사전 '{name}': " + (", ".join(changed) or "순서"))
    return ", ".join(parts) or "바뀐 것 없음"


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
    """server.json을 읽는다. 보고 키와 설치 키가 없으면 만든다(저장은 하지 않는다)."""
    path = directory / "server.json"
    try:
        data = json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError) as e:
        raise config.ConfigError(f"서버 설정 파일을 읽지 못했습니다: {path} ({e})") from e
    if not isinstance(data, dict):
        raise config.ConfigError(f"서버 설정 파일이 올바르지 않습니다: {path}")
    # report_key는 공용 보고 주소, join_key는 확장 설치 마법사의 주소에 쓴다.
    # 설치 마법사를 본 사람이 공용 보고 주소까지 알게 되지 않도록 따로 둔다.
    for name in ("report_key", "join_key"):
        if not isinstance(data.get(name), str):
            data[name] = secrets.token_urlsafe(18)
    return data


def save_settings(directory: Path, data: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "server.json"
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    # 다른 이름으로 다 쓴 뒤에 바꿔치기한다. 쓰는 중에 PC가 꺼져도 예전 설정이 남는다.
    draft = directory / f"server.json.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    # 처음부터 소유자만 읽을 수 있게 만든다.
    fd = os.open(str(draft), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(draft, path)
    except BaseException:
        try:
            draft.unlink()
        except OSError:
            pass
        raise


def _lock_path(directory: Path) -> Path:
    return directory / "server.lock"


def control(directory: Path, action: str = "status", timeout: float = 2.0, **extra) -> Optional[dict]:
    """같은 PC에서 실행 중인 서버에 묻거나 시킨다. 실행 중이 아니면 None.

    action: status(상태), setup(설정 마법사를 다시 엶), backup(지금 백업), stop(끔).
    """
    try:
        lock = json.loads(_lock_path(directory).read_text("utf-8"))
        url = "%s://127.0.0.1:%d/api/control" % (lock["scheme"], lock["port"])
        body = json.dumps({"token": lock["control"], "action": action, **extra}).encode("utf-8")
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


def _same_disk(a: Path, b: Path) -> bool:
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return False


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
                 scheme: str = "http", setup: bool = False, own_cert: Optional[Path] = None):
        self.directory = directory
        self.settings = settings
        self.store = store
        self.port = port
        self.scheme = scheme
        self.own_cert = own_cert  # 우리가 만든 인증서. 직원 PC가 먼저 믿게 해야 한다.
        # 명령어로 정한 값은 마법사에서 바꿀 수 없다.
        self.fixed_host = host
        self.fixed_keep_days = keep_days
        self.setup_token = secrets.token_urlsafe(18) if setup or not self.configured else None
        # 같은 PC의 garigae 명령만 아는 값. server.lock에 적어 둔다.
        self.control = secrets.token_urlsafe(18)
        self.sessions: Dict[str, dict] = {}
        self.failures: Dict[str, Tuple[int, float]] = {}
        self.lock = threading.Lock()
        self.restart = False
        self.backup_error = ""
        self.backup_tried = 0.0
        self.trust = tls.trust  # 이 PC가 인증서를 믿게 하는 일. 테스트에서 바꿔 끼운다.
        store.keep_days = self.keep_days
        store.audit_days = self.audit_days
        store.purge()  # 정한 보관 기간을 넣은 뒤에 지워야 한다.
        # 없는 아이디로 로그인해도 같은 시간이 걸리게 할 때 쓴다.
        self.nobody = {"salt": secrets.token_hex(16), "hash": "", "rounds": PBKDF2_ROUNDS}

    @property
    def users(self) -> Dict[str, dict]:
        users = self.settings.get("users")
        if not isinstance(users, dict):
            # 예전 버전은 비밀번호 하나만 있었다. admin이라는 관리자로 본다.
            old = self.settings.pop("password", None)
            users = self.settings["users"] = {"admin": dict(old, role="admin")} if isinstance(old, dict) else {}
        return users

    @property
    def configured(self) -> bool:
        return any(user.get("role") == "admin" for user in self.users.values())

    def change_user(self, op: str, name: object, me: str, role: object = None, password: object = None) -> str:
        """사용자를 추가하거나 고친다. 접속 기록에 적을 내용을 돌려준다."""
        if not isinstance(name, str) or not USER_NAME.match(name):
            raise ValueError("아이디는 한글, 영문, 숫자, . _ - 로 30자까지 쓸 수 있습니다.")
        with self.lock:
            users = self.users
            if op != "add" and name not in users:
                raise ValueError("없는 아이디입니다.")
            if op in ("add", "role") and role not in ROLES:
                raise ValueError("권한이 올바르지 않습니다.")
            if op in ("add", "password"):
                saved = hash_password(clean_password(password))
            if op in ("role", "delete") and name == me:
                raise ValueError("자기 계정의 권한은 바꾸거나 지울 수 없습니다. 다른 관리자에게 부탁하세요.")
            detail = name
            if op == "add":
                if name in users:
                    raise ValueError("이미 있는 아이디입니다.")
                users[name] = dict(saved, role=role)
                detail = f"{name} ({ROLES[role]})"
            elif op == "role":
                detail = f"{name}: {ROLES.get(users[name].get('role'), '없음')} → {ROLES[role]}"
                users[name]["role"] = role
            elif op == "password":
                users[name].update(saved)
            elif op == "delete":
                del users[name]
            else:
                raise ValueError("모르는 요청입니다.")
            save_settings(self.directory, self.settings)
            # 바뀐 사람은 다시 로그인하게 한다. 자기 비밀번호를 바꾼 사람은 부른 쪽에서 새로 로그인시킨다.
            if op != "add":
                for token in [t for t, s in self.sessions.items() if s["user"] == name]:
                    del self.sessions[token]
        return detail

    @property
    def host(self) -> str:
        return self.fixed_host or self.settings.get("host") or "127.0.0.1"

    @property
    def keep_days(self) -> int:
        if self.fixed_keep_days is not None:
            return self.fixed_keep_days
        value = self.settings.get("keep_days", 90)
        return value if isinstance(value, int) and value >= 0 else 90

    @property
    def collect(self) -> str:
        """보고에서 무엇을 남길지. 이 설정이 생기기 전에 설치한 서버는 하던 대로 값까지 남긴다."""
        value = self.settings.get("collect")
        return value if value in COLLECT else ("detail" if self.configured else "basic")

    def set_collect(self, level: str) -> bool:
        """수집 수준을 바꾼다. 낮췄으면 받아 둔 내역도 맞추고 True를 돌려준다."""
        order = list(COLLECT)
        lowered = order.index(level) < order.index(self.collect)
        self.settings["collect"] = level
        save_settings(self.directory, self.settings)
        if lowered:
            self.store.reduce(level)
        return lowered

    @property
    def audit_days(self) -> int:
        value = self.settings.get("audit_days", AUDIT_DAYS)
        return value if isinstance(value, int) and (value == 0 or value >= 365) else AUDIT_DAYS

    @property
    def backup_folder(self) -> Path:
        value = self.settings.get("backup_folder")
        return Path(value) if isinstance(value, str) and value else self.directory / "backups"

    @property
    def backup_keep(self) -> int:
        """남겨 둘 백업의 수. 0이면 스스로 백업하지 않는다."""
        value = self.settings.get("backup_keep", backup.KEEP)
        return value if isinstance(value, int) and 0 <= value <= 90 else backup.KEEP

    def backup(self, user: str, folder: Optional[str] = None, ip: str = "") -> dict:
        """지금 백업한다. folder를 주면 앞으로도 그 폴더에 백업한다."""
        try:
            if folder and Path(folder) != self.backup_folder:
                Path(folder).mkdir(parents=True, exist_ok=True)
                self.settings["backup_folder"] = folder
                save_settings(self.directory, self.settings)
                self.store.log(user, ip, "settings", f"백업 폴더: {folder}")
            file = backup.create(self.directory, self.store, self.backup_folder, self.backup_keep or backup.KEEP)
        except (OSError, sqlite3.Error) as e:
            self.backup_error = f"백업하지 못했습니다. ({e})"
            self.store.log(user, ip, "backup_fail", str(e))
            return {"error": self.backup_error}
        self.backup_error = ""
        self.store.log(user, ip, "backup", file.name)
        return {"file": str(file)}

    def housekeep(self, now: Optional[float] = None) -> None:
        """가끔 불러 보관 기간이 지난 것을 지우고, 하루가 지났으면 백업한다."""
        now = time.time() if now is None else now
        self.store.purge(now)
        if not self.backup_keep or not self.configured:
            return
        made = [backup.made_at(f) for f in backup.files(self.backup_folder)]
        # 실패했으면 한 시간 뒤에 다시 해 본다.
        if (not made or now - made[-1] >= backup.EVERY) and now - self.backup_tried >= 3600:
            self.backup_tried = now
            self.backup("(서버)")

    def url(self, path: str = "/", external: bool = False) -> str:
        """external이면 다른 PC가 쓸 주소, 아니면 이 PC에서 열 주소."""
        host = self.host
        if host in LOCAL_HOSTS or (host in ANY_HOSTS and not external):
            host = "127.0.0.1"
        elif host in ANY_HOSTS:
            host = _lan_address()
        return f"{self.scheme}://{host}:{self.port}{path}"

    @property
    def address(self) -> Optional[dict]:
        """직원 PC의 확장에 들어 있는 이 PC의 주소(saved)와 지금의 주소(now). 다른 PC의 보고를 받지 않으면 None.

        확장은 설치할 때의 주소로 보고한다. 공유기가 이 PC의 주소를 바꾸면 모든 PC의 연결이 끊긴다.
        """
        if self.host not in ANY_HOSTS:
            return None
        now, saved = _lan_address(), self.settings.get("address")
        if "." not in now and ":" not in now:  # 네트워크가 끊겨 주소를 알 수 없다.
            now = None
        return {"saved": saved if isinstance(saved, str) else now, "now": now}

    def note_address(self, replace: bool = False) -> None:
        """지금의 주소를 직원 PC에 알려 준 주소로 적어 둔다. 이미 적어 둔 것은 replace일 때만 바꾼다."""
        address = self.address
        if not address:
            if self.settings.pop("address", None) is not None:
                save_settings(self.directory, self.settings)
        elif address["now"] and (replace or not isinstance(self.settings.get("address"), str)):
            self.settings["address"] = address["now"]
            save_settings(self.directory, self.settings)

    @property
    def cert_days(self) -> Optional[int]:
        """직접 만든 인증서가 만료되기까지 남은 날. 그런 인증서를 쓰지 않으면 None."""
        saved = self.settings.get("https")
        try:
            until = datetime.strptime(saved["until"], "%Y-%m-%d").date() if self.own_cert else None
        except (TypeError, KeyError, ValueError):
            return None
        return (until - date.today()).days if until else None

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

    def policy_for(self, account: str = "", personal: bool = False) -> dict:
        """확장 하나에 주는 정책. 금칙어는 그 PC가 받을 묶음까지 합친 것이고, 묶음의 이름과 받는 PC는 알려 주지 않는다.

        수집 수준을 함께 알려, 남기지 않을 값은 확장이 보내지도 않게 한다.
        """
        policy = self.policy
        return {"actions": policy["actions"], "files": policy["files"],
                "words": words_for(policy, account, personal), "collect": self.collect,
                "limit": policy["limit"], "combos": policy["combos"], "codeReport": policy["codeReport"]}

    @property
    def sent_policy(self) -> dict:
        """받을 PC를 정하지 않은 것만 담은 정책. 공용 주소로 설치한 확장이 받는다."""
        return self.policy_for()

    @property
    def policy_version(self) -> str:
        return policy_version(self.sent_policy)

    def devices(self) -> List[dict]:
        """확장 연결 상태. PC마다 받을 금칙어가 다를 수 있어, 그 PC가 쓰고 있어야 할 정책의 번호(expected)를 붙인다."""
        policy, versions = self.policy, {}
        rows = self.store.devices()
        for row in rows:
            personal = not row["shared"]
            mine = tuple(i for i, book in enumerate(policy["books"]) if personal and row["name"] in book["to"])
            if mine not in versions:
                versions[mine] = policy_version(self.policy_for(row["name"], personal))
            row["expected"] = versions[mine]
        return rows

    def checkup(self) -> List[dict]:
        """보안 점검. 항목마다 상태(STATES), 지금의 모습, 고치는 방법을 돌려준다. warn과 bad가 고칠 것이다."""
        items: List[dict] = []

        def add(key: str, title: str, state: str, text: str, fix: str = "", href: str = "") -> None:
            items.append({"id": key, "title": title, "state": state, "text": text, "fix": fix, "href": href})

        # 서버
        if self.host in LOCAL_HOSTS:
            add("https", "통신 암호화", "ok", "이 PC 안에서만 보고를 받습니다.")
        elif self.scheme == "https":
            add("https", "통신 암호화", "ok", "직원 PC와 주고받는 내용을 HTTPS로 암호화합니다.")
        else:
            add("https", "통신 암호화", "bad", "암호화하지 않습니다. 같은 네트워크에서 비밀번호와 내역을 엿볼 수 있습니다.",
                "서버 PC에서 garigae https on을 실행하고, 직원 PC마다 인증서를 등록합니다.", "/admin#system")
        left = self.cert_days
        if left is not None:
            fix = "서버 PC에서 garigae https on을 다시 실행하고, 직원 PC마다 인증서를 다시 등록합니다."
            if left < 0:
                add("cert", "HTTPS 인증서", "bad", "만료되었습니다. 직원 PC의 보고가 도착하지 않습니다.", fix, "/admin#system")
            elif left <= CERT_WARN_DAYS:
                add("cert", "HTTPS 인증서", "warn", f"{left}일 뒤에 만료됩니다.", fix, "/admin#system")
            else:
                add("cert", "HTTPS 인증서", "ok", f"만료까지 {left}일 남았습니다.")
        address = self.address
        if address and address["now"] and address["now"] != address["saved"]:
            add("address", "서버 PC의 주소", "bad",
                f"주소가 바뀌었습니다({address['saved']} → {address['now']}). 직원 PC의 확장이 보고하지 못합니다.",
                "공유기에서 예전 주소로 고정하거나, 시스템 관리에서 새 주소를 쓰기로 하고 확장을 다시 설치합니다.", "/admin#system")
        elif address:
            add("address", "서버 PC의 주소", "ok", f"확장에 알려 준 주소({address['saved']})와 같습니다.")
        made = backup.files(self.backup_folder)
        if not self.backup_keep:
            add("backup", "백업", "bad", "백업하지 않습니다. 디스크가 고장 나면 내역과 설정을 모두 잃습니다.",
                "시스템 관리에서 백업을 켭니다.", "/admin#system")
        elif self.backup_error:
            add("backup", "백업", "bad", self.backup_error, "백업 폴더에 쓸 수 있는지 확인합니다.", "/admin#system")
        elif not made:
            add("backup", "백업", "note", "아직 만든 백업이 없습니다. 하루 안에 자동으로 만듭니다.")
        elif _same_disk(self.backup_folder, self.directory):
            add("backup", "백업", "warn", "백업이 내역과 같은 디스크에 있습니다. 디스크가 고장 나면 함께 잃습니다.",
                "서버 PC에서 garigae backup --to 폴더 로 다른 디스크나 USB의 폴더를 정합니다.", "/admin#system")
        else:
            day = datetime.fromtimestamp(backup.made_at(made[-1])).strftime("%Y-%m-%d")
            add("backup", "백업", "ok", f"다른 디스크에 날마다 백업합니다. 마지막 백업은 {day}입니다.")
        if self.store.audit_ok():
            add("audit", "접속 기록", "ok", "고쳐지거나 빠진 줄이 없습니다.")
        else:
            add("audit", "접속 기록", "bad", "중간에 고쳐지거나 빠진 줄이 있습니다. 누군가 기록을 건드렸을 수 있습니다.",
                "서버 PC에 접근할 수 있는 사람과 최근 백업을 확인합니다.", "/admin#system")
        if self.keep_days:
            add("keep", "내역 보관 기간", "ok", f"{self.keep_days}일이 지난 내역은 지웁니다.")
        else:
            add("keep", "내역 보관 기간", "warn", "내역을 기한 없이 보관합니다. 필요한 기간만 두는 것이 원칙입니다.",
                "시스템 관리에서 보관 기간을 정합니다.", "/admin#system")
        if self.collect == "detail":
            add("collect", "기록할 내용", "note", "일부를 가린 값까지 기록합니다(상세형). 값이 필요하지 않으면 기본형으로 줄이세요.",
                href="/admin#system")
        else:
            add("collect", "기록할 내용", "ok", f"{COLLECT[self.collect]}입니다. 값은 기록하지 않습니다.")

        # 직원 PC
        devices = self.devices()
        current = extension_version()
        # 현황판의 확장 프로그램 표와 같은 기준이다. 오래 접속하지 않은 PC는 버전과 정책을 따지지 않는다.
        quiet = lambda d: d["days"] is not None and d["days"] >= QUIET_DAYS  # noqa: E731
        active = lambda d: d["days"] is not None and not quiet(d)  # noqa: E731
        latest = lambda d: __version__ if d["kind"] == CODE else current  # noqa: E731
        outdated = lambda d: active(d) and (not d["version"] or newer(latest(d), d["version"]))  # noqa: E731
        count = lambda test: sum(1 for d in devices if test(d))  # noqa: E731
        if not devices:
            add("devices", "확장을 설치한 PC", "warn", "아직 없습니다.", "현황판의 확장 프로그램에 있는 설치 주소를 직원에게 알립니다.",
                "/#extension")
        else:
            add("devices", "확장을 설치한 PC", "ok", f"{len(devices)}대입니다.")
            for key, title, n, text, fix in (
                ("shared", "공용 주소를 쓰는 PC", count(lambda d: d["shared"]),
                 "{n}대가 공용 주소(모든 PC가 함께 쓰는 주소)로 보고합니다. 한 대씩 연결을 끊을 수 없고, 받을 PC를 정한 사내 사전도 받지 못합니다.",
                 "그 PC에서 설치 주소를 열어 확장을 다시 설치합니다."),
                ("outdated", "예전 버전의 확장", count(outdated),
                 "{n}대의 확장이 서버가 나눠 주는 것보다 예전 버전입니다.",
                 "그 PC에서 설치 주소를 열어 확장을 다시 설치합니다. Claude Code를 연결한 PC는 플러그인을 업데이트합니다."),
                ("behind", "정책을 받지 못한 PC", count(lambda d: active(d) and not outdated(d) and d["policy"] != d["expected"]),
                 "{n}대가 지금의 정책을 아직 받지 못했습니다. AI 서비스를 열면 5분 안에 받습니다.",
                 "하루가 지나도 그대로면 그 PC의 확장 옵션에서 연결 확인을 누릅니다."),
                ("quiet", "오래 접속하지 않은 PC", count(quiet),
                 "{n}대가 " + str(QUIET_DAYS) + "일 넘게 접속하지 않았습니다. 확장이 꺼졌거나 지워졌을 수 있습니다.",
                 "그 PC의 크롬에서 확장이 켜져 있는지 봅니다. 쓰지 않는 PC는 연결을 끊습니다."),
            ):
                if n:
                    add(key, title, "warn", text.format(n=n), fix, "/#extension")
                else:
                    add(key, title, "ok", "없습니다.")

        # 정책
        policy = self.policy
        skipped = [NAMES[label] for label in LABELS if policy["actions"][label] == "allow"]
        if skipped:
            add("allow", "검사하지 않는 종류", "warn", "찾지 않고 그대로 보내는 종류가 있습니다: " + ", ".join(skipped),
                "일부러 정한 것이 아니면 정책 관리에서 가리기나 물어보기로 바꿉니다.", "/policy")
        else:
            add("allow", "검사하지 않는 종류", "ok", "없습니다. 모든 종류를 찾습니다.")
        if policy["files"] == "allow":
            add("files", "첨부 파일", "warn", "묻지 않고 그대로 첨부합니다. 파일 안의 민감정보는 걸러지지 않습니다.",
                "정책 관리에서 물어보기나 검사한 파일만으로 바꿉니다.", "/policy")
        else:
            add("files", "첨부 파일", "ok", f"{FILE_NAMES[policy['files']]}로 정해져 있습니다.")
        return items

    @property
    def last_checkup(self) -> Optional[dict]:
        """마지막으로 남긴 점검 기록. {at, open: {항목: 이름}, manual: [직접 확인한 것]}"""
        saved = self.settings.get("checkup")
        if not isinstance(saved, dict) or not isinstance(saved.get("at"), int) or not isinstance(saved.get("open"), dict):
            return None
        return saved

    def record_checkup(self, manual: List[str], now: Optional[float] = None) -> str:
        """지금의 점검 결과를 기록으로 남긴다. 지난 기록에서 문제였다가 이번에 정상이 된 것은 고친 것으로 적는다."""
        opened = {item["id"]: item["title"] for item in self.checkup() if item["state"] in ("warn", "bad")}
        last = self.last_checkup
        fixed = [title for key, title in (last["open"].items() if last else []) if key not in opened]
        manual = [key for key in MANUAL if key in manual]
        self.settings["checkup"] = {"at": int(time.time() if now is None else now), "open": opened, "manual": manual}
        save_settings(self.directory, self.settings)
        return ((f"고칠 것 {len(opened)}건: " + ", ".join(opened.values())) if opened else "고칠 것 없음") \
            + (" · 고침: " + ", ".join(fixed) if fixed else "") \
            + f" · 직접 확인 {len(manual)}/{len(MANUAL)}" + (": " + ", ".join(MANUAL[key][0] for key in manual) if manual else "")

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
        if self.own_cert:
            # 인증서를 등록하기 전이라 http로 연다. # 뒤는 서버로 보내지 않으므로 보고 키가 새지 않는다.
            url = self.url("/start#" + self.settings["join_key"], external=True)
            return url.replace("https://", "http://", 1)
        return self.url("/join/" + self.settings["join_key"], external=True)

    def new_key(self, name: str) -> None:
        """설치 주소나 공용 보고 주소를 새로 만든다. 예전 주소는 그때부터 쓸 수 없다."""
        self.settings[name] = secrets.token_urlsafe(18)
        save_settings(self.directory, self.settings)
        if name == "report_key":
            self.store.forget_shared()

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

    def login(self, user: str) -> str:
        token = secrets.token_urlsafe(24)
        now = time.time()
        with self.lock:
            for old in [t for t, s in self.sessions.items() if s["until"] < now]:
                del self.sessions[old]
            self.sessions[token] = {"user": user, "until": now + SESSION_SECONDS, "view": None}
        return token

    def logout(self, token: str) -> None:
        with self.lock:
            self.sessions.pop(token, None)

    def session(self, token: str) -> Optional[dict]:
        """로그인한 세션. 그 사이에 지워진 사용자의 세션은 쓸 수 없다."""
        with self.lock:
            session = self.sessions.get(token)
            if not session or session["until"] <= time.time() or session["user"] not in self.users:
                return None
            return session

    def apply_setup(self, user: str, password: str, scope: str, keep_days: int, https: bool = False,
                    collect: Optional[str] = None, preset: Optional[dict] = None) -> bool:
        """마법사의 선택을 저장한다. 받을 주소가 바뀌어 서버를 다시 열어야 하면 True.

        https면 인증서를 만들어 HTTPS를 켠다. 만들 도구가 없으면 ValueError를 내고 아무것도 바꾸지 않는다.
        """
        before = self.host, self.scheme
        if https and scope == "lan" and self.scheme == "http":
            self.settings["https"] = tls.make(self.directory)
            self.scheme, self.own_cert = "https", self.directory / tls.CERT
            # 운영체제가 확인 창을 띄운다. 응답을 기다리게 하지 않는다.
            threading.Thread(target=self.trust, args=(self.own_cert,), daemon=True).start()
        self.settings["host"] = "0.0.0.0" if scope == "lan" else "127.0.0.1"
        self.settings["keep_days"] = keep_days
        level = collect or self.collect  # 사용자를 넣기 전의 값. 새 서버는 기본형이다.
        self.users[user] = dict(hash_password(password), role="admin")
        self.set_collect(level)
        if preset:
            # 업종에 맞춘 처리 방법으로 시작한다. 금칙어와 사내 사전은 그대로 둔다.
            self.set_policy(dict(self.policy, **preset_policy(preset)))
        self.note_address()
        self.store.keep_days = self.keep_days
        self.store.purge()
        with self.lock:
            self.sessions.clear()
        self.setup_token = None
        return (self.host, self.scheme) != before


class Handler(BaseHTTPRequestHandler):
    server_version = "garigae"
    sys_version = ""
    timeout = 10  # 느리게 보내 연결을 붙잡는 요청을 끊는다.

    def setup(self) -> None:
        # 한 포트로 HTTPS와 HTTP를 함께 받는다. TLS의 첫 바이트는 늘 0x16이다.
        self.secure = False
        context = self.server.context
        if context:
            self.request.settimeout(self.timeout)
            if self.request.recv(1, socket.MSG_PEEK) == b"\x16":
                self.request = context.wrap_socket(self.request, server_side=True)
                self.secure = True
        super().setup()

    def finish(self) -> None:
        super().finish()
        if self.secure:  # wrap_socket은 원래 소켓을 떼어 내므로 여기서 닫아야 한다.
            try:
                self.request.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.request.close()

    def log_message(self, format, *args):  # noqa: A002
        pass

    def _plain(self) -> None:
        """HTTPS를 켠 서버에 암호화하지 않고 온 요청. 인증서를 등록하는 화면만 보여 주고 나머지는 HTTPS로 보낸다."""
        app = self.app
        host = self.headers.get("Host", "")
        if not HOST.match(host):
            return self._send(400, b"bad request")
        path = urlsplit(self.path).path
        if self.command == "POST":
            if self._body() is None:
                return None
        elif app.own_cert and path == "/start":
            return self._page("cert.html", f"https://{host}", {"cert": tls.prints(app.own_cert)})
        elif app.own_cert and path == "/garigae.crt":
            return self._send(200, app.own_cert.read_bytes(), "application/x-x509-ca-cert",
                              {"Content-Disposition": 'attachment; filename="garigae.crt"'})
        # 예전에 넣은 확장도 인증서만 등록하면 계속 쓸 수 있다. 308은 보낸 방식과 본문을 그대로 다시 보내게 한다.
        return self._send(308, headers={"Location": f"https://{host}{self.path}",
                                        "Access-Control-Allow-Origin": "*"})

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

    def _page(self, name: str, connect: str = "", values: Optional[dict] = None) -> None:
        nonce = secrets.token_urlsafe(16)
        html = (PAGES / name).read_text("utf-8")
        # 현황판과 로그인은 theme, 마법사는 wizard, 인쇄할 문서는 paper를 쓴다.
        for sheet in ("theme", "wizard", "paper", "shell"):
            if "{{%s}}" % sheet in html:
                html = html.replace("{{%s}}" % sheet, (PAGES / (sheet + ".css")).read_text("utf-8"))
        html = html.replace("{{side}}", (PAGES / "shell.html").read_text("utf-8"))
        if "{{mark}}" in html:
            mark = base64.b64encode((PAGES / "mark.png").read_bytes()).decode()
            html = html.replace("{{mark}}", "data:image/png;base64," + mark)
        html = html.replace("{{names}}", json.dumps(dict(NAMES, **{FILE: "첨부 파일"}), ensure_ascii=False))
        html = html.replace("{{nonce}}", nonce)
        for key, value in (values or {}).items():
            # 스크립트 안에 넣으므로 </script>로 빠져나가지 못하게 한다.
            html = html.replace("{{%s}}" % key, json.dumps(value).replace("<", "\\u003c"))
        self._send(200, html.encode("utf-8"), "text/html; charset=utf-8", {
            "Content-Security-Policy":
                f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; img-src data:; "
                f"connect-src 'self' {connect}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        })

    def _inside(self, name: str) -> None:
        """로그인한 뒤의 화면. 왼쪽 메뉴에 쓸 값을 함께 넣는다."""
        self._page(name, values={"me": {
            "user": self._session()["user"], "admin": self._is_admin(),
            "company": self.app.company, "version": __version__,
        }})

    def _alerts(self) -> List[dict]:
        """위쪽의 종에 띄울 알림."""
        app = self.app
        alerts = []
        quiet = sum(d["days"] is not None and d["days"] >= QUIET_DAYS for d in app.store.devices())
        if quiet:
            alerts.append({"text": f"{QUIET_DAYS}일 넘게 접속하지 않은 계정이 {quiet}개 있습니다. 확장이 꺼졌을 수 있습니다.",
                           "href": "/#extension"})
        if self._is_admin():
            if app.backup_error:
                alerts.append({"text": app.backup_error, "href": "/admin#system"})
            if app.scheme != "https" and app.host not in LOCAL_HOSTS:
                alerts.append({"text": "통신이 암호화되지 않습니다. HTTPS를 켜세요.", "href": "/admin#system"})
            address = app.address
            if address and address["now"] and address["now"] != address["saved"]:
                alerts.append({"text": f"이 PC의 주소가 바뀌었습니다({address['saved']} → {address['now']}). "
                                       "직원 PC의 확장 프로그램이 보고하지 못합니다.", "href": "/admin#system"})
            last = app.last_checkup
            days = int((time.time() - last["at"]) // 86400) if last else None
            if days is None or days >= CHECKUP_DAYS:
                alerts.append({"text": "보안 점검을 아직 하지 않았습니다. 빠진 설정이 없는지 확인하세요." if days is None
                               else f"보안 점검을 한 지 {days}일이 지났습니다.", "href": "/checkup"})
            left = app.cert_days
            if left is not None and left <= CERT_WARN_DAYS:
                alerts.append({"text": "HTTPS 인증서가 만료되었습니다. 직원 PC의 보고가 도착하지 않습니다." if left < 0
                               else f"HTTPS 인증서가 {left}일 뒤에 만료됩니다. 미리 새로 만드세요.", "href": "/admin#system"})
        return alerts

    def _token(self) -> str:
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        return cookie[COOKIE].value if COOKIE in cookie else ""

    def _session(self) -> Optional[dict]:
        return self.app.session(self._token())

    def _signed_in(self) -> bool:
        return self._session() is not None

    def _is_admin(self) -> bool:
        session = self._session()
        return session is not None and self.app.users.get(session["user"], {}).get("role") == "admin"

    def _log(self, event: str, detail: str = "", user: Optional[str] = None) -> None:
        if user is None:
            session = self._session()
            user = session["user"] if session else ""
        self.app.store.log(user, self.client_address[0], event, detail)

    def _cookie(self, token: str, age: int) -> Dict[str, str]:
        secure = "; Secure" if self.app.scheme == "https" else ""
        return {"Set-Cookie": f"{COOKIE}={token}; Path=/; Max-Age={age}; HttpOnly; SameSite=Strict{secure}"}

    def _setup_allowed(self, token: object) -> bool:
        expected = self.app.setup_token
        return bool(expected) and isinstance(token, str) and hmac.compare_digest(
            token.encode("utf-8"), expected.encode("utf-8")
        )

    def _key_ok(self, key: str, name: str = "report_key") -> bool:
        return hmac.compare_digest(key.encode("utf-8"), self.app.settings[name].encode("utf-8"))

    def _sender(self, key: str, claimed: object) -> Optional[Tuple[str, str]]:
        """보고 주소나 정책 주소의 키가 누구의 것인지. (기기, 계정). 모르는 키면 None.

        기기 키면 설치할 때 정한 계정을 쓰고 확장이 보낸 이름은 믿지 않는다.
        공용 보고 주소에는 기기 키가 없으므로 확장이 보낸 이름을 쓴다.
        """
        if self._key_ok(key):
            try:
                account = _clean(claimed, 100)
            except ValueError:
                account = ""
            return (SHARED + account if account else "", account)
        account = self.app.store.owner(key) if 16 <= len(key) <= 64 else None
        return None if account is None else (device_id(key), account)

    def _devices(self) -> dict:
        """확장 연결 상태. 관리자에게만 설치 주소를 준다."""
        app = self.app
        return {"devices": app.devices(), "quietDays": QUIET_DAYS, "extensionVersion": extension_version(),
                "codeVersion": __version__,
                # Claude Code를 연결하는 명령에 넣는다. 서버가 직접 만든 인증서는 PC가 모르기 때문이다.
                "fingerprint": tls.prints(app.own_cert)["sha256"] if app.own_cert and self._is_admin() else "",
                "policyVersion": app.policy_version, "joinUrl": app.join_url if self._is_admin() else None}

    def _manage_devices(self) -> None:
        """관리자가 PC 한 대의 연결을 끊거나 주소를 새로 만든다."""
        app = self.app
        data = self._form()
        if data is None:
            return None
        if not self._signed_in():
            return self._json(401, {"error": "로그인이 필요합니다."})
        if not self._is_admin():
            return self._json(403, {"error": NOT_ADMIN})
        op = data.get("op")
        if op == "revoke":
            short = data.get("id")
            account = app.store.revoke(short) if isinstance(short, str) and short else None
            if account is None:
                return self._json(400, {"error": "그 PC를 찾지 못했습니다. 화면을 새로고침하세요."})
            self._log("device_revoke", account)
        elif op in ("join_key", "report_key"):
            app.new_key(op)
            self._log(op)
        else:
            return self._json(400, {"error": "할 수 없는 일입니다."})
        return self._json(200, self._devices())

    def _join(self, rest: str, query: Dict[str, List[str]]) -> None:
        """직원 PC의 확장 설치 마법사. 설치 주소를 아는 사람만 연다."""
        app = self.app
        key, _, what = rest.partition("/")
        if not self._key_ok(key, "join_key"):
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
        if what == "code":
            # garigae link가 부른다. Claude Code 플러그인이 쓸 이 PC만의 키와 지금의 정책을 준다.
            try:
                device = app.store.enroll(account, kind=CODE)
            except ValueError as e:
                return self._json(400, {"error": str(e)})
            sent = app.policy_for(account, personal=True)
            app.store.log("(Claude Code 연결)", self.client_address[0], "device_add", account)
            return self._json(200, {"key": device, "account": account, "policy": dict(sent, version=policy_version(sent))})
        if what == "extension.zip":
            # 이 화면을 연 주소가 곧 그 PC에서 서버에 닿는 주소다. 서버 PC에서 열었으면 사내 주소를 넣는다.
            host = self.headers.get("Host", "")
            base = app.url("", external=True)
            if HOST.match(host) and host.rsplit(":", 1)[0] not in LOCAL_HOSTS:
                base = f"{app.scheme}://{host}"
            if not extension_version():
                return self._json(404, {"error": "이 서버에는 확장 파일이 들어 있지 않습니다."})
            # 이 PC만 쓰는 키를 내준다. 나중에 이 PC의 연결만 끊을 수 있다.
            try:
                device = app.store.enroll(account)
                sent = app.policy_for(account, personal=True)
                body = extension_zip(f"{base}/report/{device}", account, dict(sent, version=policy_version(sent)))
            except ValueError as e:
                return self._json(400, {"error": str(e)})
            except OSError:
                return self._json(404, {"error": "이 서버에는 확장 파일이 들어 있지 않습니다."})
            app.store.log("(확장 설치)", self.client_address[0], "device_add", account)
            return self._send(200, body, "application/zip",
                              {"Content-Disposition": 'attachment; filename="garigae-extension.zip"'})
        return self._send(404, b"not found")

    def _filters(self, query: Dict[str, List[str]]) -> Tuple[int, Dict[str, str], Optional[date]]:
        """기간(날수), 조건, 끝나는 날(오늘까지면 None). 기간은 days나 from·to로 정한다."""
        filters = {k: query[k][0] for k in ("account", "category", "site") if k in query}
        try:
            days = int(query.get("days", ["30"])[0])
        except ValueError:
            days = 30
        end = None
        if "from" in query and "to" in query:
            try:
                start, stop = (date.fromisoformat(query[k][0]) for k in ("from", "to"))
                stop = min(stop, date.today())
                if start <= stop:
                    days, end = (stop - start).days + 1, stop if stop < date.today() else None
            except ValueError:
                pass
        return min(max(days, 1), 366), filters, end

    def do_GET(self):  # noqa: N802
        app = self.app
        if app.scheme == "https" and not self.secure:
            return self._plain()
        url = urlsplit(self.path)
        query = parse_qs(url.query, keep_blank_values=True)

        if url.path == "/check":  # 인증서 화면이 이 주소를 읽을 수 있으면 인증서를 믿는 것이다.
            return self._send(204)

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
                "collect": app.collect,
                "presets": [{"id": p["id"], "name": p["name"], "note": p["note"]} for p in PRESETS],
                "minPassword": MIN_PASSWORD,
                "https": app.scheme == "https",
                "user": next((n for n, u in app.users.items() if u.get("role") == "admin"), "admin"),
            })
        if url.path.startswith("/policy/"):
            sender = self._sender(url.path[len("/policy/"):], query.get("account", [""])[0])
            if not sender:
                return self._send(404, b"not found")
            device, account = sender
            app.store.touch(account)
            if device:
                # 확장이 자기 버전과 지금 쓰는 정책의 번호를 알려 준다.
                version, applied = query.get("v", [""])[0], query.get("p", [""])[0]
                app.store.contact(device, account, version if VERSION.match(version) else "",
                                  applied if POLICY_VERSION.match(applied) else "")
            # 받을 PC를 정한 사전은 PC별 주소로 설치한 확장에만 준다.
            sent = app.policy_for(account, bool(device) and not device.startswith(SHARED))
            # 확장의 백그라운드가 읽을 수 있게 한다. 주소를 아는 사람만 읽는다.
            return self._json(200, dict(sent, version=policy_version(sent)), {"Access-Control-Allow-Origin": "*"})
        if url.path.startswith("/join/"):
            return self._join(url.path[len("/join/"):], query)
        if url.path == "/login":
            if not app.configured:
                return self._redirect("/setup")
            return self._redirect("/") if self._signed_in() else self._page("login.html")
        if url.path == "/":
            if not app.configured:
                return self._redirect("/setup")
            return self._inside("dashboard.html") if self._signed_in() else self._redirect("/login")
        if url.path in ("/policy", "/monthly", "/notice", "/admin", "/checkup"):
            if not self._signed_in():
                return self._redirect("/login")
            if url.path in ("/policy", "/checkup") and not self._is_admin():
                return self._redirect("/")
            return self._inside(url.path[1:] + ".html")
        if url.path not in ("/api/data", "/api/policy", "/api/monthly", "/export.csv", "/api/admin", "/api/audit",
                            "/audit.csv", "/api/alerts", "/api/checkup", "/api/impact", "/rules.js"):
            return self._send(404, b"not found")
        session = self._session()
        if not session:
            return self._json(401, {"error": "로그인이 필요합니다."})
        if url.path in ("/api/audit", "/audit.csv", "/api/checkup", "/api/impact", "/rules.js") and not self._is_admin():
            return self._json(403, {"error": NOT_ADMIN})
        if url.path == "/rules.js":
            # 정책 화면의 "시험해 보기"가 확장과 똑같은 규칙으로 관리자의 브라우저 안에서 검사한다.
            return self._send(200, (extension_dir() / "rules.js").read_bytes(), "text/javascript; charset=utf-8")
        if url.path == "/api/impact":
            # 내역을 그보다 짧게 두는 회사에서는 남아 있는 날만큼만 센다.
            days = min(IMPACT_DAYS, app.keep_days) if app.keep_days > 0 else IMPACT_DAYS
            return self._json(200, app.store.impact(days))
        if url.path == "/api/checkup":
            return self._json(200, self._checkup())

        if url.path == "/api/policy":
            return self._json(200, self._about())
        if url.path == "/api/alerts":
            return self._json(200, {"alerts": self._alerts()})
        if url.path == "/api/admin":
            return self._json(200, self._admin())
        if url.path in ("/api/audit", "/audit.csv"):
            return self._audit(url.path, query)
        if url.path == "/api/monthly":
            try:
                data = app.store.monthly(query.get("month", [""])[0])
            except ValueError as e:
                return self._json(400, {"error": str(e)})
            last = app.last_checkup
            return self._json(200, dict(data, keepDays=app.keep_days, company=app.company, admin=self._is_admin(),
                                             collect=app.collect,
                                             checkup=last and {"day": Store._day(last["at"]), "open": len(last["open"])}))
        days, filters, end = self._filters(query)
        if url.path == "/api/data":
            data = app.store.summary(days, filters, end=end)
            data.update(self._devices())
            data["reportUrl"] = app.report_url
            data["scope"] = "local" if app.host in LOCAL_HOSTS else "lan"
            data["collect"] = app.collect
            data["user"] = session["user"]
            data["admin"] = self._is_admin()
            if not data["admin"]:
                # 보고 주소를 알면 금칙어 목록까지 볼 수 있다.
                data["reportUrl"] = None
            # 화면은 스스로 다시 읽는다. 보는 범위를 바꿨을 때만 적는다.
            if session["view"] != (days, filters, end):
                session["view"] = (days, filters, end)
                self._log("view", self._range(days, filters, end))
            return self._json(200, data)
        first, until = span(days, end, datetime.now())
        rows = app.store.rows(int(first.timestamp()), filters, until=until)
        self._log("export", f"{self._range(days, filters, end)}, {len(rows)}건")
        return self._csv("garigae.csv", ["시각", "계정", "사이트", "종류", "값(일부)", "IP", "처리 결과"],
                         [row[:-1] + ((FILE_RESULTS if row[3] == FILE else RESULT_NAMES).get(row[-1], row[-1]),)
                          for row in rows])

    def _csv(self, name: str, head: List[str], rows: List[tuple]) -> None:
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(head)
        for row in rows:
            # 엑셀이 값을 수식으로 실행하지 않게 한다.
            writer.writerow(["'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v for v in row])
        self._send(200, out.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8",
                   {"Content-Disposition": f'attachment; filename="{name}"'})

    @staticmethod
    def _range(days: int, filters: Dict[str, str], end: Optional[date] = None) -> str:
        names = {"account": "계정", "category": "종류", "site": "사이트"}
        period = f"{end - timedelta(days=days - 1)} ~ {end}" if end else f"최근 {days}일"
        return ", ".join([period] + [
            f"{names[k]} {NAMES.get(v, v) if k == 'category' else v}" for k, v in filters.items()])

    def _admin(self) -> dict:
        """관리 화면. 열람자에게는 자기 계정만 보여 준다."""
        app = self.app
        me = self._session()["user"]
        data = {"user": me, "admin": self._is_admin(), "minPassword": MIN_PASSWORD}
        if data["admin"]:
            data.update(
                users=[{"name": name, "role": user.get("role")} for name, user in sorted(app.users.items())],
                roles=ROLES, events=EVENTS, auditDays=app.audit_days, auditOk=app.store.audit_ok(),
                keepDays=app.keep_days, keepDaysFixed=app.fixed_keep_days is not None,
                backup=self._backups(), https=dict(self._https(), days=app.cert_days), collect=app.collect,
                address=app.address,
            )
        return data

    def _checkup(self) -> dict:
        """보안 점검 화면. 지금의 결과와 지난 기록."""
        app = self.app
        last = app.last_checkup
        return {
            "items": app.checkup(), "states": STATES, "days": CHECKUP_DAYS,
            "manual": [{"id": key, "text": text} for key, (_, text) in MANUAL.items()],
            "last": last and datetime.fromtimestamp(last["at"]).strftime("%Y-%m-%d %H:%M"),
            "history": [[when, user, detail] for when, user, _, _, detail in app.store.audit({"event": "checkup"}, limit=12)],
        }

    def _https(self) -> dict:
        app = self.app
        if not app.own_cert:
            return {"on": app.scheme == "https"}
        saved = app.settings.get("https")
        saved = saved if isinstance(saved, dict) else {}
        return dict(tls.prints(app.own_cert), on=True, until=saved.get("until"), names=saved.get("names"))

    def _backups(self) -> dict:
        app = self.app
        made = backup.files(app.backup_folder)
        return {
            "folder": str(app.backup_folder), "keep": app.backup_keep, "count": len(made), "error": app.backup_error,
            "last": datetime.fromtimestamp(backup.made_at(made[-1])).strftime("%Y-%m-%d %H:%M") if made else None,
        }

    def _retention(self, data: dict) -> None:
        """보관 기간과 백업 수를 바꾼다."""
        app = self.app
        limits = {"keepDays": (0, 0, 3650), "auditDays": (0, 365, 3650), "backupKeep": (0, 1, 90)}
        values = {}
        for name, (off, low, high) in limits.items():
            value = data.get(name)
            if isinstance(value, bool) or not isinstance(value, int) or not (value == off or low <= value <= high):
                raise ValueError("보관 기간이 올바르지 않습니다.")
            values[name] = value
        if app.fixed_keep_days is not None:
            values["keepDays"] = app.keep_days
        days = lambda n: f"{n}일" if n else "지우지 않음"  # noqa: E731
        parts = [
            f"{title}: {show(old)} → {show(new)}" for title, show, old, new in (
                ("내역", days, app.keep_days, values["keepDays"]),
                ("접속 기록과 집계", days, app.audit_days, values["auditDays"]),
                ("백업", lambda n: f"{n}개" if n else "안 함", app.backup_keep, values["backupKeep"]),
            ) if old != new
        ]
        if app.fixed_keep_days is None:
            app.settings["keep_days"] = values["keepDays"]
        app.settings["audit_days"] = values["auditDays"]
        app.settings["backup_keep"] = values["backupKeep"]
        save_settings(app.directory, app.settings)
        app.store.keep_days, app.store.audit_days = app.keep_days, app.audit_days
        if parts:
            self._log("settings", ", ".join(parts))
        app.store.purge()

    def _audit(self, path: str, query: Dict[str, List[str]]) -> None:
        store = self.app.store
        filters = {k: query[k][0] for k in ("user", "event") if query.get(k, [""])[0]}
        try:
            days = min(max(int(query.get("days", ["30"])[0]), 1), 3660)
        except ValueError:
            days = 30
        since = int(time.time()) - days * 86400
        if path == "/audit.csv":
            rows = store.audit(filters, since)
            self._log("audit_export", f"최근 {days}일, {len(rows)}건")
            return self._csv("garigae-audit.csv", ["시각", "아이디", "IP", "작업", "내용"],
                             [(t, user, ip, EVENTS.get(event, event), detail) for t, user, ip, event, detail in rows])
        return self._json(200, {"rows": [
            dict(zip(("time", "user", "ip", "event", "detail"), row)) for row in store.audit(filters, since, 300)]})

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
        if app.scheme == "https" and not self.secure:
            return self._plain()
        path = urlsplit(self.path).path
        if path == "/api/login":
            return self._login()
        if path == "/api/logout":
            if self._signed_in():
                self._log("logout")
            app.logout(self._token())
            return self._json(200, {}, self._cookie("", 0))
        if path == "/api/setup":
            return self._setup()
        if path == "/api/control":
            return self._control()
        if path in ("/api/policy", "/api/company", "/api/retention", "/api/backup", "/api/collect", "/api/address",
                    "/api/checkup"):
            return self._save(path)
        if path in ("/api/users", "/api/password"):
            return self._users(path)
        if path == "/api/devices":
            return self._manage_devices()

        prefix, _, key = path.rpartition("/")
        if prefix != "/report":
            return self._send(404, b"not found")
        # 확장이 응답을 읽고, 받았다는 답이 없으면 다시 보낸다.
        readable = {"Access-Control-Allow-Origin": "*"}
        body = self._body()
        if body is None:
            return None
        try:
            claimed, site, findings, event = parse_report(body)
        except (ValueError, UnicodeDecodeError):
            return self._send(400, b"bad report", headers=readable)
        sender = self._sender(key, claimed)
        if not sender:
            return self._send(404, b"not found", headers=readable)
        device, account = sender
        if device and app.store.kind(device) == CODE:
            # Claude Code의 보고는 관리자가 켰을 때만 남긴다. 꺼져 있으면 받았다고만 답해 플러그인이 다시 보내지 않게 한다.
            if not app.policy["codeReport"]:
                return self._send(204, headers=readable)
            site = CODE_SITE
            findings = [(category, "", result) for category, _, result in findings if category != FILE]  # 값은 받지 않는다.
            if not findings:
                return self._send(204, headers=readable)
        # 같은 번호의 보고가 다시 와도 받았다고 답한다.
        if app.store.add(account, site, self.client_address[0], findings, event_id=event,
                         collect=app.collect) and device and app.collect != "stat":
            app.store.contact(device, account)
        return self._send(204, headers=readable)

    def _about(self) -> dict:
        app = self.app
        policy = app.policy
        about = dict(policy, labels=LABELS, company=app.company, keepDays=app.keep_days, collect=app.collect,
                     wordCount=len(policy["words"]), admin=self._is_admin(), backupKeep=app.backup_keep,
                     # 고지·동의서가 Claude Code를 연결한 PC가 있을 때만 그 이야기를 적는다.
                     codeDevices=sum(1 for d in app.store.devices() if d["kind"] == CODE))
        if not about["admin"]:
            about["words"], about["books"] = [], []  # 금칙어는 그 자체가 비밀일 수 있다.
            return about
        # 받을 PC로 고를 수 있는 것은 PC별 주소로 설치한 계정뿐이다.
        accounts = sorted({d["name"] for d in app.store.devices() if not d["shared"]})
        presets = [dict(preset_policy(p), id=p["id"], name=p["name"], note=p["note"]) for p in PRESETS]
        return dict(about, accounts=accounts, presets=presets, maxWords=MAX_WORDS, maxBooks=MAX_BOOKS, bigBook=BIG_BOOK,
                    comboNames=COMBO_NAMES, personal=list(PERSONAL), minLimit=MIN_LIMIT, maxLimit=MAX_LIMIT)

    def _users(self, path: str) -> None:
        """사용자를 관리하거나 자기 비밀번호를 바꾼다."""
        app = self.app
        data = self._form()
        if data is None:
            return None
        session = self._session()
        if not session:
            return self._json(401, {"error": "로그인이 필요합니다."})
        me = session["user"]
        headers = None
        try:
            if path == "/api/password":
                if app.locked(self.client_address[0]):
                    return self._json(429, {"error": LOCKED})
                current = data.get("current")
                if not isinstance(current, str) or not check_password(current, app.users[me]):
                    app.fail(self.client_address[0])
                    return self._json(400, {"error": "지금 비밀번호가 맞지 않습니다."})
                op, name = "password", me
            else:
                if not self._is_admin():
                    return self._json(403, {"error": NOT_ADMIN})
                op, name = data.get("op"), data.get("name")
                if not isinstance(op, str) or "user_" + op not in EVENTS:
                    raise ValueError("모르는 요청입니다.")
            detail = app.change_user(op, name, me, data.get("role"), data.get("password"))
        except ValueError as e:
            return self._json(400, {"error": str(e)})
        self._log("user_" + op, detail, user=me)
        if name == me:
            headers = self._cookie(app.login(me), SESSION_SECONDS)
        return self._json(200, {}, headers)

    def _save(self, path: str) -> None:
        """로그인한 관리자가 정책이나 회사 이름을 바꾼다."""
        app = self.app
        data = self._form()
        if data is None:
            return None
        if not self._signed_in():
            return self._json(401, {"error": "로그인이 필요합니다."})
        if not self._is_admin():
            return self._json(403, {"error": NOT_ADMIN})
        try:
            if path == "/api/policy":
                before = app.policy
                app.set_policy(clean_policy(data))
                self._log("policy", policy_changes(before, app.policy))
            elif path == "/api/retention":
                self._retention(data)
                return self._json(200, self._admin())
            elif path == "/api/address":
                # 예전 주소로 되돌리지 않고 새 주소를 쓰기로 했다. 직원 PC는 확장을 다시 설치해야 한다.
                address = app.address
                if address and address["now"] and address["now"] != address["saved"]:
                    app.note_address(replace=True)
                    self._log("address", f"{address['saved']} → {address['now']}")
                return self._json(200, self._admin())
            elif path == "/api/collect":
                level, before = data.get("level"), app.collect
                if level not in COLLECT:
                    raise ValueError("기록할 내용을 다시 고르세요.")
                if level != before:
                    lowered = app.set_collect(level)
                    self._log("collect", f"{COLLECT[before]} → {COLLECT[level]}"
                              + (", 받아 둔 내역에서도 지움" if lowered else ""))
                return self._json(200, self._admin())
            elif path == "/api/checkup":
                manual = data.get("manual", [])
                if not isinstance(manual, list):
                    raise ValueError("직접 확인한 것을 다시 고르세요.")
                self._log("checkup", app.record_checkup(manual))
                return self._json(200, self._checkup())
            elif path == "/api/backup":
                result = app.backup(self._session()["user"], ip=self.client_address[0])
                return self._json(500 if "error" in result else 200, dict(result, backup=self._backups()))
            else:
                before = app.company
                app.settings["company"] = _clean(data.get("company"), 100)
                save_settings(app.directory, app.settings)
                if app.company != before:
                    self._log("company", f"{before or '(없음)'} → {app.company or '(없음)'}")
        except ValueError as e:
            return self._json(400, {"error": str(e)})
        return self._json(200, self._about())

    def _login(self) -> None:
        app = self.app
        ip = self.client_address[0]
        if app.locked(ip):
            return self._json(429, {"error": LOCKED})
        data = self._form()
        if data is None:
            return None
        name, password = data.get("user"), data.get("password")
        name = name if isinstance(name, str) else ""
        saved = app.users.get(name)
        if not isinstance(password, str) or not check_password(password, saved or app.nobody):
            # 아이디 칸에 비밀번호를 잘못 넣기도 한다. 없는 아이디는 적힌 글을 남기지 않는다.
            self._log("login_fail", user=name if saved else "(없는 아이디)")
            app.fail(ip)
            if app.locked(ip):
                self._log("login_lock", f"{MAX_FAILURES}번 실패해 {LOCK_SECONDS // 60}분 동안 막음", user="")
            return self._json(401, {"error": "아이디나 비밀번호가 맞지 않습니다."})
        token = app.login(name)
        self._log("login", user=name)
        return self._json(200, {}, self._cookie(token, SESSION_SECONDS))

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
        if action == "backup":
            folder = data.get("folder")
            if folder is not None and not (isinstance(folder, str) and Path(folder).is_absolute()):
                return self._json(400, {"error": "백업 폴더가 올바르지 않습니다."})
            return self._json(200, app.backup("(명령)", folder))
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
        user = data.get("user")
        if not isinstance(user, str) or not USER_NAME.match(user):
            return self._json(400, {"error": "아이디는 한글, 영문, 숫자, . _ - 로 30자까지 쓸 수 있습니다."})
        try:
            clean_password(password)
        except ValueError as e:
            return self._json(400, {"error": str(e)})
        if scope not in ("local", "lan"):
            return self._json(400, {"error": "보고를 받을 PC를 다시 고르세요."})
        if isinstance(keep_days, bool) or not isinstance(keep_days, int) or not 0 <= keep_days <= 3650:
            return self._json(400, {"error": "보관 기간이 올바르지 않습니다."})
        collect = data.get("collect", app.collect)
        if collect not in COLLECT:
            return self._json(400, {"error": "기록할 내용을 다시 고르세요."})
        # 업종을 고르지 않으면 정책을 건드리지 않는다. 마법사를 다시 돌려도 정해 둔 정책이 남는다.
        preset = next((p for p in PRESETS if p["id"] == data.get("preset")), None)
        if data.get("preset") and not preset:
            return self._json(400, {"error": "업종을 다시 고르세요."})

        # 다른 PC의 보고를 받으면 따로 끄지 않는 한 암호화한다.
        https_error = ""
        try:
            restart = app.apply_setup(user, password, scope, keep_days, https=data.get("https") is not False,
                                      collect=collect, preset=preset)
        except ValueError as e:
            https_error = str(e)
            restart = app.apply_setup(user, password, scope, keep_days, collect=collect, preset=preset)
        self._log("setup", f"관리자 {user}, " + ("사내의 다른 PC에서도 받기" if scope == "lan" else "이 PC에서만 받기")
                  + ", " + (f"내역 {app.keep_days}일 보관" if app.keep_days else "내역을 지우지 않음")
                  + (", HTTPS" if app.scheme == "https" else "") + ", 기록 " + COLLECT[app.collect]
                  + (f", 업종 {preset['name']}" if preset else ""), user=user)
        self._json(200, {"reportUrl": app.report_url, "joinUrl": app.join_url, "scope": scope,
                         "restart": restart, "https": app.scheme == "https", "httpsError": https_error,
                         "dashboardUrl": app.url("/")},
                   self._cookie(app.login(user), SESSION_SECONDS))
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

    def server_bind(self) -> None:
        # 기본 구현은 PC 이름을 DNS에 물어본다. macOS에서는 이 질문이 수십 초 걸리기도 해 서버가 늦게 뜬다.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def __init__(self, app: App, host: Optional[str] = None, port: Optional[int] = None,
                 context: Optional[ssl.SSLContext] = None):
        self.context = context
        super().__init__((host or app.host, app.port if port is None else port), Handler)
        self.app = app
        app.port = self.server_address[1]

    def handle_error(self, request, client_address) -> None:
        # 접속을 끊거나 인증서를 믿지 않는 PC가 있을 때마다 화면에 오류를 늘어놓지 않는다.
        if not isinstance(sys.exc_info()[1], OSError):
            super().handle_error(request, client_address)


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
    context = None
    if cert:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
    try:
        return Server(app, context=context)
    except OSError as e:
        raise OSError(
            f"{app.host}:{app.port}에서 서버를 열지 못했습니다. "
            f"다른 프로그램이 이 포트를 쓰고 있으면 --port로 바꾸세요. ({e})"
        ) from e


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
    p.add_argument("--cert", metavar="FILE", help="직접 준비한 HTTPS 인증서 (PEM). 없으면 garigae https on으로 만듦")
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

    def certificate() -> Tuple[Optional[str], Optional[str], Optional[Path]]:
        """인증서, 개인키, 우리가 만든 인증서인지. 마법사에서 HTTPS를 켜면 다시 열 때 달라진다."""
        if args.cert:
            return args.cert, args.key, None
        if isinstance(settings.get("https"), dict):  # garigae https on이나 설정 마법사로 켰다.
            return str(directory / tls.CERT), str(directory / tls.KEY), directory / tls.CERT
        return None, None, None

    cert, key, own_cert = certificate()
    app = App(directory, settings, store, port=args.port, host=args.host, keep_days=args.keep_days,
              scheme="https" if cert else "http", setup=args.setup, own_cert=own_cert)
    app.note_address()  # 예전 버전에서 올렸으면 지금의 주소를 적어 둔다.
    try:
        server = _listen(app, cert, key)
    except OSError:
        store.close()
        raise
    save_settings(directory, settings)  # 보고 키와 설치 키를 남긴다.
    app.write_lock()
    store.log("(서버)", "", "start", f"garigae {__version__}")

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

    done = threading.Event()

    def housekeep() -> None:
        while not done.wait(60):
            try:
                app.housekeep()
            except (OSError, sqlite3.Error):
                pass  # 다음에 다시 한다.

    threading.Thread(target=housekeep, daemon=True).start()
    try:
        while True:
            try:
                server.serve_forever()
            finally:
                server.server_close()
            if not app.restart:
                break
            # 마법사에서 보고를 받을 PC를 바꿨다. 새 주소로 다시 연다.
            app.restart = False
            cert, key, app.own_cert = certificate()
            app.scheme = "https" if cert else "http"
            server = _listen(app, cert, key)
            app.write_lock()  # garigae serve --stop이 바뀐 주소로 찾아오게 한다.
            _announce(app)
    except KeyboardInterrupt:
        pass
    finally:
        done.set()
        app.remove_lock()
        store.log("(서버)", "", "stop")
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
