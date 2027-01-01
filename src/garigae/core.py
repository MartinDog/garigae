import re
from bisect import bisect_right
from dataclasses import dataclass
from typing import Callable, Collection, Dict, List, Optional, Set, Tuple

from .rules import COMBO_NAMES, COMBOS, LABELS, PERSONAL, RULES, WORD, _address_key, table_values, word_pattern

# 다른 곳에서도 찾아볼 이름의 수. 수만 줄의 명단에서 느려지지 않게 한다.
MAX_NAMES = 500
_PLACEHOLDER = re.compile(r"<(?:%s)_[0-9]+>" % "|".join(LABELS))


@dataclass(frozen=True)
class Finding:
    label: str
    start: int
    end: int
    key: str


def find(text: str, skip: Collection[str] = (), words: Collection[str] = (),
         rank: Optional[Callable[[str], int]] = None) -> List[Finding]:
    """민감정보의 위치를 앞에서부터 순서대로, 겹치지 않게 돌려준다.

    rank는 종류마다 얼마나 엄하게 다루는지(작을수록 엄함)를 돌려준다. 겹치면 엄한 쪽을 남긴다.
    금칙어를 막기로 정했는데 그 말이 든 이메일만 남으면, 금칙어를 막지 못하기 때문이다.
    """
    found: List[Finding] = []
    for rule in RULES:
        if rule.label in skip:
            continue
        group = "value" if "value" in rule.pattern.groupindex else 0
        for match in rule.pattern.finditer(text):
            value = match.group(group)
            if _PLACEHOLDER.fullmatch(value) or not rule.valid(value):
                continue
            start, end = match.span(group)
            found.append(Finding(rule.label, start, end, rule.key(value)))

    for label, start, end in table_values(text):
        if label not in skip:
            value = text[start:end]
            key = _address_key(value) if label == "ADDRESS" else value.upper() if label == "PASSPORT" else value
            found.append(Finding(label, start, end, key))
    if "NAME" not in skip:
        # 한 번 이름으로 찾은 말은 단서가 없는 곳에서도 찾는다.
        names = list(dict.fromkeys(f.key for f in found if f.label == "NAME" and len(f.key) > 2))[:MAX_NAMES]
        if names:
            for match in re.finditer("|".join(map(re.escape, names)), text):
                found.append(Finding("NAME", *match.span(), match.group()))

    pattern = word_pattern(words) if words and WORD not in skip else None
    if pattern:
        # 이미 가린 <EMAIL_1> 안의 글자는 금칙어로 보지 않는다.
        marks = [m.span() for m in _PLACEHOLDER.finditer(text)]
        for match in pattern.finditer(text):
            start, end = match.span()
            if not any(a < end and start < b for a, b in marks):
                found.append(Finding(WORD, start, end, match.group().lower()))

    priority = {label: i for i, label in enumerate(LABELS)}
    order = lambda f: (rank(f.label) if rank else 0, priority[f.label])  # noqa: E731
    found.sort(key=lambda f: (f.start, order(f)))
    result: List[Finding] = []
    for f in found:
        if not result or f.start >= result[-1].end:
            result.append(f)
        elif order(f) < order(result[-1]):
            result[-1] = f
    return result


def judge(text: str, findings: List[Finding]) -> Tuple[int, Dict[str, int]]:
    """건수 정책과 조합 정책이 보는 것. (서로 다른 개인정보의 수, 조합마다 걸린 줄의 수)를 돌려준다.

    한 건은 서로 다른 값 하나다. 같은 전화번호가 100번 나와도 1건이다.
    이미 가린 표시(<PHONE_1>)도 값 하나로 센다. 여러 번에 나눠 붙여넣어도 보낼 때는 함께 세려는 것이다.
    조합은 이름과 상대 종류가 같은 줄에 있을 때만 본다. 걸리지 않은 조합은 돌려주지 않는다.
    """
    items = [(f.label, f.key, f.start) for f in findings if f.label in PERSONAL]
    for match in _PLACEHOLDER.finditer(text):
        label = match.group()[1:].rsplit("_", 1)[0]
        if label in PERSONAL:
            items.append((label, match.group(), match.start()))
    breaks = [i for i, ch in enumerate(text) if ch == "\n"]
    lines: Dict[int, Set[str]] = {}
    for label, _, start in items:
        lines.setdefault(bisect_right(breaks, start - 1), set()).add(label)
    combos = {
        name: sum(1 for labels in lines.values() if "NAME" in labels and labels.intersection(partners))
        for name, partners in COMBOS.items()
    }
    return len({(label, key) for label, key, _ in items}), {name: n for name, n in combos.items() if n}


def why(text: str, findings: List[Finding], limit: int = 0, combos: Collection[str] = ()) -> List[str]:
    """건수 정책(limit)과 조합 정책(combos)에 걸린 이유를 문장으로 돌려준다. 확장의 why와 같다."""
    if not limit and not combos:
        return []
    count, hit = judge(text, findings)
    reasons = []
    if limit and count >= limit:
        reasons.append(f"개인정보가 {count}건 들어 있습니다. 한 번에 {limit}건 이상은 보낼 수 없습니다.")
    reasons += [f"{COMBO_NAMES[name]}가 같은 줄에 있습니다. ({hit[name]}줄)" for name in COMBOS if name in combos and name in hit]
    return reasons


class Masker:
    """같은 값에 같은 번호를 붙인다. 원본 값은 이 객체의 메모리에만 있다."""

    def __init__(self, skip: Collection[str] = (), words: Collection[str] = ()):
        self.skip = skip
        self.words = words
        self.rank: Optional[Callable[[str], int]] = None  # 겹칠 때 남길 쪽을 정하는 함수. find의 rank.
        self.counts: Dict[str, int] = {}
        self._names: Dict[Tuple[str, str], str] = {}
        self._reserved: Set[str] = set()
        self._next: Dict[str, int] = {}  # 종류별로 다음에 쓸 번호. 값이 많아도 1번부터 다시 세지 않는다.

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    def summary(self) -> str:
        return ", ".join(f"{label} {n}" for label, n in self.counts.items())

    def reserve(self, text: str) -> None:
        """입력에 이미 있는 <EMAIL_1> 같은 표시와 번호가 겹치지 않게 한다."""
        self._reserved.update(_PLACEHOLDER.findall(text))

    def mask(self, text: str) -> str:
        self.reserve(text)
        parts = []
        pos = 0
        for f in find(text, self.skip, self.words, self.rank):
            parts += [text[pos : f.start], self._name(f)]
            pos = f.end
            self.counts[f.label] = self.counts.get(f.label, 0) + 1
        parts.append(text[pos:])
        return "".join(parts)

    def _name(self, f: Finding) -> str:
        key = (f.label, f.key)
        if key not in self._names:
            n = self._next.get(f.label, 1)
            while f"<{f.label}_{n}>" in self._reserved:
                n += 1
            self._next[f.label] = n + 1
            self._names[key] = f"<{f.label}_{n}>"
            self._reserved.add(self._names[key])
        return self._names[key]
