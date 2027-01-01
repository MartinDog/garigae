"""회사의 관리 서버에 연결한 PC가 쓰는 것. Claude Code 훅이 회사 정책을 받아 따른다.

`garigae link`가 이 PC만 쓰는 키를 받아 저장하고, 훅은 5분에 한 번 정책을 새로 받는다.
서버가 꺼져 있으면 마지막으로 받은 정책을 계속 쓴다. 서버가 꺼졌다고 Claude Code를 막지는 않는다.
"""

import hashlib
import http.client
import json
import os
import re
import ssl
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple
from urllib.parse import quote, urlsplit

from . import __version__, config
from .rules import COMBOS, LABELS, MAX_LIMIT, MAX_WORD, MAX_WORDS, MIN_LIMIT, MIN_WORD

# 보고에 적는 이름. 현황판의 "사이트" 자리에 나온다.
SITE = "Claude Code"
ACTIONS = ("mask", "warn", "block", "allow")
# 정책은 이만큼에 한 번만 받는다. 받지 못했어도 그동안은 다시 묻지 않아, 서버가 꺼져 있어도 훅이 느려지지 않는다.
POLICY_EVERY = 300
# 훅은 프롬프트를 보낼 때마다 돌기 때문에 오래 기다리지 않는다.
TIMEOUT = 2
# 서버가 꺼져 있던 동안의 보고. 이만큼까지, 이만큼 동안 모아 둔다.
OUTBOX_MAX, OUTBOX_DAYS = 100, 30
# 한 번에 보내는 건수. 서버는 200건이 넘는 보고를 받지 않는다.
CHUNK = 100
MAX_BODY = 1024 * 1024
_FAILED = (OSError, ValueError, http.client.HTTPException)


class LinkError(Exception):
    pass


class Rules(NamedTuple):
    actions: Dict[str, str]
    words: List[str]
    limit: int
    combos: List[str]
    report: bool


def path() -> Path:
    return config.path().with_name("company.json")


def load() -> Optional[dict]:
    """연결해 둔 서버. 연결하지 않았거나 파일을 읽을 수 없으면 None."""
    try:
        state = json.loads(path().read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict) or not all(isinstance(state.get(k), str) and state[k] for k in ("base", "key")):
        return None
    return state


def save(state: dict) -> None:
    # 보고 키와 회사의 금칙어가 들어 있다. 다른 사용자가 읽지 못하게 하고, 쓰다가 끊겨도 깨지지 않게 바꿔 넣는다.
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    temp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    fd = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)
    os.replace(str(temp), str(p))


def remove() -> bool:
    try:
        path().unlink()
        return True
    except FileNotFoundError:
        return False


def fingerprint(der: bytes) -> str:
    return hashlib.sha256(der).hexdigest()


def colons(pin: str) -> str:
    """관리 화면에 나오는 모양의 지문."""
    return ":".join(pin[i:i + 2] for i in range(0, len(pin), 2)).upper()


def _request(base: str, pin: str, method: str, target: str, body: Optional[bytes] = None,
             timeout: float = TIMEOUT) -> Tuple[int, bytes]:
    """서버에 직접 묻는다. 사내 서버이므로 프록시 설정은 따르지 않는다.

    pin이 있으면 서버의 인증서가 연결할 때 확인한 그 인증서인지 본 뒤에만 요청을 보낸다.
    서버가 직접 만든 인증서는 운영체제가 모르기 때문이다. pin이 없으면 운영체제가 믿는 인증서여야 한다.
    """
    url = urlsplit(base)
    if url.scheme == "https":
        if pin:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        else:
            context = ssl.create_default_context()
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(
            url.hostname or "", url.port or 443, timeout=timeout, context=context)
    else:
        conn = http.client.HTTPConnection(url.hostname or "", url.port or 80, timeout=timeout)
    try:
        conn.connect()
        if pin and url.scheme == "https" and fingerprint(conn.sock.getpeercert(True)) != pin:
            raise LinkError("서버의 인증서가 확인해 둔 지문과 다릅니다. 관리 화면의 지문과 비교해 보세요.")
        conn.request(method, target, body=body, headers={"Content-Type": "application/json"} if body else {})
        response = conn.getresponse()
        return response.status, response.read(MAX_BODY)
    finally:
        conn.close()


def _presented(base: str, timeout: float) -> str:
    """서버가 내놓는 인증서의 지문. 믿을지는 사람이 관리 화면의 지문과 비교해 정한다."""
    url = urlsplit(base)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    conn = http.client.HTTPSConnection(url.hostname or "", url.port or 443, timeout=timeout, context=context)
    try:
        conn.connect()
        return fingerprint(conn.sock.getpeercert(True))
    finally:
        conn.close()


def _address(address: str) -> Tuple[str, str]:
    """관리자가 알려 준 설치 주소에서 (서버 주소, 설치 키)를 꺼낸다.

    HTTPS를 켠 서버의 설치 주소는 http://서버/start#키 이다. 인증서를 등록하기 전에 여는 주소여서 그렇다.
    """
    url = urlsplit(address.strip())
    joined = re.fullmatch(r"/join/([A-Za-z0-9_-]{8,128})/?", url.path)
    if url.scheme in ("http", "https") and url.hostname:
        if url.path == "/start" and re.fullmatch(r"[A-Za-z0-9_-]{8,128}", url.fragment):
            return f"https://{url.netloc}", url.fragment
        if joined:
            return f"{url.scheme}://{url.netloc}", joined.group(1)
    raise LinkError("설치 주소가 올바르지 않습니다. 관리자가 알려 준 확장 설치 주소를 그대로 넣으세요.")


def link(address: str, name: str, pin: str = "", confirm: Optional[Callable[[str], bool]] = None,
         timeout: float = 10, now: Optional[float] = None) -> dict:
    """이 PC를 서버에 등록하고 이 PC만 쓰는 키와 정책을 받아 저장한다.

    pin은 관리 화면에 나온 인증서의 SHA-256 지문. 주지 않았고 운영체제가 모르는 인증서면 confirm에 지문을 보여 주고 묻는다.
    """
    base, join = _address(address)
    name = name.strip()
    if not name:
        raise LinkError("이름을 적으세요. 현황판에 이 PC의 이름으로 나옵니다.")
    pin = re.sub(r"[^0-9a-f]", "", pin.lower())
    if pin and len(pin) != 64:
        raise LinkError("지문은 SHA-256 지문(16진수 64자리)이어야 합니다.")
    target = f"/join/{join}/code?account={quote(name)}&v={__version__}"
    try:
        if base.startswith("https://") and not pin:
            try:
                status, body = _request(base, "", "GET", target, timeout=timeout)
            except ssl.SSLCertVerificationError:
                pin = _presented(base, timeout)
                if not confirm or not confirm(colons(pin)):
                    raise LinkError(
                        "서버의 인증서를 확인하지 못해 연결하지 않았습니다. 관리 화면(시스템 관리 > HTTPS)에 나온 "
                        "SHA-256 지문을 --fingerprint로 알려 주세요.") from None
                status, body = _request(base, pin, "GET", target, timeout=timeout)
        else:
            status, body = _request(base, pin, "GET", target, timeout=timeout)
        if status == 308 and base.startswith("http://"):
            raise LinkError("이 서버는 HTTPS를 씁니다. 관리자가 알려 준 설치 주소(http://…/start#…)를 그대로 넣으세요.")
        data = json.loads(body.decode("utf-8")) if status in (200, 400) else {}
    except LinkError:
        raise
    except _FAILED as e:
        raise LinkError(f"서버에 연결하지 못했습니다. 주소와 네트워크를 확인하세요. ({e})") from e
    if status == 404:
        raise LinkError("서버가 이 설치 주소를 받지 않습니다. 관리자에게 새 주소를 받으세요.")
    if status != 200 or not isinstance(data, dict) or not isinstance(data.get("key"), str):
        error = data.get("error") if isinstance(data, dict) else ""
        raise LinkError(error or f"서버가 등록을 받지 않았습니다. (응답 {status})")
    now = time.time() if now is None else now
    state = {"base": base, "key": data["key"], "account": str(data.get("account") or name), "pin": pin,
             "policy": data.get("policy") if isinstance(data.get("policy"), dict) else None,
             "at": now, "tried": now, "link": "ok", "outbox": []}
    save(state)
    return state


def refresh(state: dict, now: Optional[float] = None, force: bool = False) -> dict:
    """정책을 새로 받을 때가 됐으면 받는다. 받지 못하면 갖고 있던 것을 그대로 둔다."""
    now = time.time() if now is None else now
    tried = state.get("tried")
    if not force and isinstance(tried, (int, float)) and 0 <= now - tried < POLICY_EVERY:
        return state
    state["tried"] = now
    policy = state.get("policy") if isinstance(state.get("policy"), dict) else {}
    applied = policy.get("version") if isinstance(policy.get("version"), str) else ""
    # 확장처럼 계정, 버전, 지금 쓰는 정책의 번호를 알린다. 현황판이 이 PC의 상태를 보여 주는 데 쓴다.
    ask = lambda version: _request(  # noqa: E731
        state["base"], state.get("pin") or "", "GET",
        f"/policy/{state['key']}?account={quote(str(state.get('account') or ''))}&v={__version__}&p={quote(version)}")
    try:
        status, body = ask(applied)
        if status == 200:
            fresh = json.loads(body.decode("utf-8"))
            if not isinstance(fresh, dict):
                raise ValueError("정책의 형식이 올바르지 않습니다")
            state.update(policy=fresh, at=now, link="ok")
            # 정책이 바뀌었으면 새 정책을 쓰기 시작했다고 알린다.
            if isinstance(fresh.get("version"), str) and fresh["version"] != applied:
                ask(fresh["version"])
            if state.get("outbox"):  # 서버가 다시 켜졌다. 모아 둔 보고를 보낸다.
                return flush(state, now) or state
        else:
            state["link"] = "refused" if status == 404 else "error"
    except (LinkError, *_FAILED):
        state["link"] = "network"
    _write(state)
    return state


def rules(state: dict) -> Optional[Rules]:
    """받아 둔 정책. 한 번도 받지 못했으면 None. 서버가 준 값도 그대로 믿지 않고 범위를 확인한다."""
    policy = state.get("policy")
    if not isinstance(policy, dict):
        return None
    actions = policy.get("actions") if isinstance(policy.get("actions"), dict) else {}
    words = [w for w in policy.get("words") or [] if isinstance(w, str) and MIN_WORD <= len(w) <= MAX_WORD]
    limit = policy.get("limit")
    combos = policy.get("combos") if isinstance(policy.get("combos"), list) else []
    return Rules(
        {label: actions.get(label) if actions.get(label) in ACTIONS else "mask" for label in LABELS},
        words[:MAX_WORDS],
        limit if isinstance(limit, int) and not isinstance(limit, bool) and MIN_LIMIT <= limit <= MAX_LIMIT else 0,
        [name for name in COMBOS if name in combos],
        policy.get("codeReport") is True,
    )


def report(state: dict, findings: List[Tuple[str, str]], now: Optional[float] = None) -> None:
    """찾은 것의 종류와 처리 결과를 보고한다. 값, 프롬프트, 프로젝트 이름, 파일 경로는 보내지 않는다.

    관리자가 보고를 켰을 때만 부른다. 서버가 받지 못하면 모아 두었다가 다음에 보낸다.
    """
    now = time.time() if now is None else now
    stamp = datetime.fromtimestamp(now, timezone.utc).isoformat()
    items = [{"id": str(uuid.uuid4()), "account": state.get("account") or "", "site": SITE, "time": stamp,
              "findings": [{"category": label, "value": "", "result": result} for label, result in findings[i:i + CHUNK]]}
             for i in range(0, len(findings), CHUNK)]
    state["outbox"] = (_queued(state, now) + items)[-OUTBOX_MAX:]
    # 서버에 닿지 않는 동안에는 모아 두기만 한다. 프롬프트마다 기다리지 않게 하려는 것이다.
    if state.get("link") == "ok":
        flush(state, now)
    else:
        _write(state)


def _queued(state: dict, now: float) -> list:
    def fresh(item: object) -> bool:
        try:
            return now - datetime.fromisoformat(item["time"]).timestamp() < OUTBOX_DAYS * 86400  # type: ignore[index]
        except (TypeError, KeyError, ValueError):
            return False

    outbox = state.get("outbox")
    return [item for item in outbox if fresh(item)] if isinstance(outbox, list) else []


def flush(state: dict, now: Optional[float] = None) -> None:
    """모아 둔 보고를 보낸다. 번호가 같으면 서버는 한 번만 센다."""
    now = time.time() if now is None else now
    outbox = _queued(state, now)
    try:
        while outbox:
            status, _ = _request(state["base"], state.get("pin") or "", "POST", f"/report/{state['key']}",
                                 json.dumps(outbox[0]).encode("utf-8"))
            # 형식이 틀렸다는 답을 받은 보고는 버린다. 다시 보내도 받지 않기 때문이다.
            if not (200 <= status < 300 or status in (400, 413)):
                state["link"] = "refused" if status == 404 else "error"
                break
            outbox = outbox[1:]
    except (LinkError, *_FAILED):
        state["link"] = "network"
    state["outbox"] = outbox
    _write(state)


def _write(state: dict) -> None:
    try:
        save(state)
    except OSError:
        pass  # 적지 못해도 이번 프롬프트는 검사한다.
