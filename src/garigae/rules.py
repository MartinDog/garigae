"""탐지 규칙. 겹치는 구간은 목록에서 앞에 있는 규칙이 이긴다.

한글은 정규식의 \\w, \\b에서 단어 문자로 취급된다. "번호는010-..."처럼 한글이
바로 붙은 값을 놓치지 않도록 경계는 모두 ASCII 문자 집합으로 직접 적는다.
"""

import re
from dataclasses import dataclass
from datetime import date
from typing import Callable, Pattern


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
        "PHONE",
        re.compile(
            r"(?<![0-9A-Za-z])(?<![0-9]\.)(?:\+?82[- .]?(?:\(0\)|0)?|0)"
            r"1[016789][- .]?[0-9]{3,4}[- .]?[0-9]{4}(?![0-9A-Za-z])"
        ),
        key=_phone_key,
    ),
]

LABELS = [rule.label for rule in RULES]
