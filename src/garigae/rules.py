"""탐지 규칙. 겹치는 구간은 목록에서 앞에 있는 규칙이 이긴다.

한글은 정규식의 \\w, \\b에서 단어 문자로 취급된다. "번호는010-..."처럼 한글이
바로 붙은 값을 놓치지 않도록 경계는 모두 ASCII 문자 집합으로 직접 적는다.
"""

import re
from dataclasses import dataclass
from datetime import date
from typing import Callable, Iterable, Optional, Pattern


def _digits(value: str) -> str:
    return re.sub(r"[^0-9]", "", value)


def _phone_key(value: str) -> str:
    """+82 10-... 과 010-... 을 같은 번호로 본다."""
    return re.sub(r"^820?", "0", _digits(value))


def _valid_rrn(value: str) -> bool:
    """생년월일만 검사한다. 2020년 10월 이후 발급된 번호에는 검증 숫자가 없다."""
    d = _digits(value)
    century = 1900 if d[6] in "1256" else 2000
    try:
        born = date(century + int(d[:2]), int(d[2:4]), int(d[4:6]))
    except ValueError:
        return False
    return born <= date.today()


def _valid_card(value: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(_digits(value))):
        n = int(ch) * (1 + i % 2)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def _valid_brn(value: str) -> bool:
    """사업자등록번호의 검증 숫자."""
    d = [int(ch) for ch in _digits(value)]
    total = sum(n * w for n, w in zip(d, (1, 3, 7, 1, 3, 7, 1, 3, 5))) + d[8] * 5 // 10
    return (10 - total % 10) % 10 == d[9]


def _valid_account(value: str) -> bool:
    """계좌번호에는 은행 공통의 검증 숫자가 없다. 길이만 보고, 전화번호는 뺀다."""
    if re.fullmatch(r"0[0-9]{1,2}-[0-9]{3,4}-[0-9]{4}", value):
        return False  # "부산 051-123-4567"
    d = _digits(value)
    return 10 <= len(d) <= 14 and not re.fullmatch(r"01[016789][0-9]{7,8}", d)


# 계좌번호는 앞뒤에 은행 이름이나 "계좌" 같은 말이 있을 때만 찾는다.
_BANKS = (
    "국민|신한|우리|하나|농협|기업|수협|제일|씨티|산업|부산|대구|광주|전북|경남|제주|신협|"
    "우체국|새마을금고|카카오뱅크|카카오|토스뱅크|토스|케이뱅크|아이엠뱅크|KB|NH|IBK|SC|KDB|MG"
)
_ACCOUNT_NUMBER = r"[0-9]{2,6}(?:-[0-9]{1,8}){1,4}"


@dataclass(frozen=True)
class Rule:
    label: str
    pattern: Pattern
    # "value" 그룹이 있으면 그 부분만 가린다.
    valid: Callable[[str], bool] = lambda value: True
    # 표기가 달라도 같은 값이면 같은 번호를 붙이기 위한 정규화
    key: Callable[[str], str] = lambda value: value


RULES = [
    # END가 없으면(잘린 로그) 안전하게 끝까지 가린다.
    Rule(
        "PRIVATE_KEY",
        re.compile(
            r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----.*?"
            r"(?:-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----|\Z)",
            re.DOTALL,
        ),
    ),
    Rule(
        "JWT",
        re.compile(
            r"(?<![A-Za-z0-9])eyJ[A-Za-z0-9_-]{5,}\.eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"
        ),
    ),
    Rule(
        "GITHUB_TOKEN",
        re.compile(r"gh[pousr]_[A-Za-z0-9_]{36,}|github_pat_[A-Za-z0-9_]{50,}"),
    ),
    Rule(
        "AWS_KEY",
        re.compile(r"(?<![A-Za-z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9])"),
    ),
    Rule(
        "AWS_SECRET",
        re.compile(
            r"secret_?access_?key[\"']?\s*[:=]\s*[\"']?"
            r"(?P<value>[A-Za-z0-9/+]{40})(?![A-Za-z0-9/+=])",
            re.IGNORECASE,
        ),
    ),
    Rule(
        "URL_PASSWORD",
        re.compile(
            r"[a-z][a-z0-9+.-]{1,20}://[^\s:/@]{0,256}:(?P<value>[^\s/]{1,512})@",
            re.IGNORECASE,
        ),
    ),
    Rule(
        "EMAIL",
        re.compile(
            r"[A-Za-z0-9._%+-]{1,64}@(?:[A-Za-z0-9-]{1,63}\.){1,8}[A-Za-z]{2,24}"
        ),
        # git@github.com:owner/repo 는 이메일이 아니라 SSH 주소다.
        valid=lambda value: not value.startswith("git@"),
        key=str.lower,
    ),
    Rule(
        "RRN",
        re.compile(r"(?<![0-9])[0-9]{6}[- ]?[1-8][0-9]{6}(?![0-9])"),
        valid=_valid_rrn,
        key=_digits,
    ),
    Rule(
        "CARD",
        re.compile(
            r"(?<![0-9A-Za-z])(?<![0-9]\.)(?:"
            r"[2-69][0-9]{3}([ -]?)[0-9]{4}\1[0-9]{4}\1[0-9]{4}"
            r"|3[47][0-9]{2}([ -]?)[0-9]{6}\2[0-9]{5}"
            r")(?![0-9A-Za-z])"
        ),
        valid=_valid_card,
        key=_digits,
    ),
    Rule(
        "BRN",
        # 하이픈이 없으면 흔한 10자리 숫자와 구별되지 않아, 앞에 "사업자"가 있을 때만 찾는다.
        re.compile(
            r"(?:(?<![0-9A-Za-z-])(?=[0-9]{3}-[0-9]{2}-[0-9]{5}(?![0-9A-Za-z]|-[0-9]))"
            r"|사업자[^0-9\n]{0,12}(?=[0-9]{10}(?![0-9A-Za-z]|-[0-9])))"
            r"(?P<value>[0-9]{3}-?[0-9]{2}-?[0-9]{5})"
        ),
        valid=_valid_brn,
        key=_digits,
    ),
    Rule(
        "ACCOUNT",
        re.compile(
            r"(?:(?:계좌|입금|송금|이체|은행|뱅크|(?<![A-Za-z])(?i:account))[^0-9\n]{0,12}"
            r"(?P<value>" + _ACCOUNT_NUMBER + r"|[0-9]{10,14})"
            r"(?![0-9A-Za-z]|-[0-9]))"
        ),
        valid=_valid_account,
        key=_digits,
    ),
    # "국민 123456-04-123456"처럼 은행 이름만 바로 붙은 경우. "우리", "하나"는 흔한 말이라 하이픈이 있어야 한다.
    Rule(
        "ACCOUNT",
        re.compile(
            r"(?<![A-Za-z])(?:" + _BANKS + r")[ :)]{0,3}(?P<value>" + _ACCOUNT_NUMBER + r")"
            r"(?![0-9A-Za-z]|-[0-9])"
        ),
        valid=_valid_account,
        key=_digits,
    ),
    # "123456-04-123456 국민은행"처럼 뒤에 붙은 경우.
    Rule(
        "ACCOUNT",
        re.compile(
            r"(?<![0-9A-Za-z-])" + _ACCOUNT_NUMBER + r"(?=[ (]{0,3}(?:" + _BANKS + r"))"
        ),
        valid=_valid_account,
        key=_digits,
    ),
    Rule(
        "PHONE",
        re.compile(
            r"(?<![0-9A-Za-z])(?<![0-9]\.)(?:\+?82[- .]?(?:\(0\)|0)?|0)"
            r"1[016789][- .]?[0-9]{3,4}[- .]?[0-9]{4}(?![0-9A-Za-z])"
        ),
        key=_phone_key,
    ),
]

# 회사나 사용자가 정한 금칙어. 규칙이 아니라 설정에서 온다.
WORD = "WORD"
LABELS = list(dict.fromkeys(rule.label for rule in RULES)) + [WORD]

MIN_WORD, MAX_WORD, MAX_WORDS = 2, 50, 200


def clean_words(words: Iterable[str]) -> list:
    """앞뒤 공백, 빈 말, 중복을 없앤다. 너무 짧거나 길거나 많으면 ValueError."""
    result = {}
    for word in words:
        if not isinstance(word, str):
            raise ValueError("금칙어는 글자여야 합니다.")
        word = word.strip()
        if not word:
            continue
        if not MIN_WORD <= len(word) <= MAX_WORD or not word.isprintable():
            raise ValueError(f"금칙어는 {MIN_WORD}자에서 {MAX_WORD}자 사이의 한 줄이어야 합니다.")
        result.setdefault(word.lower(), word)
    if len(result) > MAX_WORDS:
        raise ValueError(f"금칙어는 {MAX_WORDS}개까지 넣을 수 있습니다.")
    return list(result.values())


def word_pattern(words: Iterable[str]) -> Optional[Pattern]:
    """대소문자는 구별하지 않는다. 영문·숫자로 시작하거나 끝나는 말은 다른 낱말의 일부이면 찾지 않는다."""
    parts = []
    for word in sorted(words, key=len, reverse=True):
        before = r"(?<![0-9A-Za-z])" if re.match(r"[0-9A-Za-z]", word) else ""
        after = r"(?![0-9A-Za-z])" if re.search(r"[0-9A-Za-z]\Z", word) else ""
        parts.append(before + re.escape(word) + after)
    return re.compile("|".join(parts), re.IGNORECASE) if parts else None
