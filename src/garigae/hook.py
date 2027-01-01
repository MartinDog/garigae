"""Claude Code의 UserPromptSubmit 훅.

훅은 프롬프트를 고쳐 쓸 수 없다. 그래서 민감정보가 있으면 전송을 막고,
가린 버전을 클립보드에 넣어 사용자가 붙여넣어 다시 보내게 한다.

`garigae link`로 회사의 관리 서버에 연결한 PC에서는 회사 정책을 따른다.
"가리기"와 "물어보기"는 위와 같이 하고, "막기"와 건수·조합 정책에 걸린 글은 가린 버전도 주지 않는다.
"""

import json
import os
import re
import sys
import tempfile
import time
from typing import List, Optional

from . import clipboard, company, config
from .core import Finding, Masker, find, why
from .rules import NAMES, PERSONAL

# Claude Code가 붙여넣은 내용에 두르는 표시. 다시 붙여넣을 글에는 필요 없다.
_PASTE_MARK = re.compile(r'^</?pasted_content id="[^"\n]*">\n?', re.MULTILINE)
_PREVIEW = 2000


def _save(text: str) -> str:
    fd, name = tempfile.mkstemp(prefix="garigae-", suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(text)
    return name


def _block(reason: str) -> dict:
    return {
        "decision": "block",
        "reason": reason,
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            # 차단 안내에 원문(민감정보)이 다시 찍히지 않게 한다.
            "suppressOriginalPrompt": True,
        },
    }


def _lines(prompt: str, findings: List[Finding]) -> str:
    """찾은 것이 몇째 줄에 있는지. 값은 적지 않는다."""
    lines = sorted({prompt.count("\n", 0, f.start) + 1 for f in findings})
    return ", ".join(map(str, lines[:10])) + (" …" if len(lines) > 10 else "")


def _stale(state: dict) -> str:
    at = state.get("at")
    days = int((time.time() - at) // 86400) if isinstance(at, (int, float)) else 0
    return f"\n(회사 서버에 {days}일째 연결하지 못했습니다. 마지막으로 받은 정책을 씁니다.)" if days >= 1 else ""


def respond(prompt: str) -> Optional[dict]:
    """막아야 하면 훅 응답을, 그대로 보내도 되면 None을 돌려준다."""
    note = ""
    try:
        expose, words = config.load()
    except config.ConfigError as e:
        expose, words = [], []
        note = f"\n({e} 이번에는 모든 종류를 가렸습니다. 금칙어는 찾지 못합니다.)"

    state = company.load()
    rules = company.rules(company.refresh(state)) if state else None
    masker = Masker(expose, words)
    if state and rules:
        # 회사 정책이 이 PC의 설정보다 먼저다. 금칙어는 회사의 것과 이 PC의 것을 함께 찾는다.
        strict = {"block": 0, "mask": 1, "warn": 2}
        masker = Masker([label for label, action in rules.actions.items() if action == "allow"],
                        list(dict.fromkeys(rules.words + list(words))))
        masker.rank = lambda label: strict.get(rules.actions[label], 1)
        found = find(prompt, masker.skip, masker.words, masker.rank)
        reasons = why(prompt, found, rules.limit, rules.combos)
        banned = [f for f in found if rules.actions[f.label] == "block"]
        if banned or reasons:
            blocked = banned + ([f for f in found if f.label in PERSONAL and f not in banned] if reasons else [])
            if rules.report:
                company.report(state, [(f.label, "blocked") for f in blocked])
            kinds = list(dict.fromkeys(f.label for f in banned))
            parts = ["garigae: 회사 정책에 따라 Claude에게 보낼 수 없는 내용입니다."]
            parts += [f'· {NAMES[label]}: "막기"로 정해져 있습니다. ({_lines(prompt, [f for f in banned if f.label == label])}번째 줄)'
                      for label in kinds]
            parts += [f"· {reason}" for reason in reasons]
            parts.append(("줄인" if reasons else "지운") + " 뒤에 다시 보내세요." + _stale(state) + note)
            return _block("\n".join(parts))
        if found and rules.report:
            company.report(state, [(f.label, "masked") for f in found])
        note += _stale(state)

    masked = masker.mask(prompt)
    if not masker.counts:
        return None
    masked = _PASTE_MARK.sub("", masked)

    short = len(masked) <= _PREVIEW
    preview = masked if short else masked[:_PREVIEW] + "\n… (이하 생략)"
    try:
        clipboard.write(masked)
        how = "가린 버전을 클립보드에 복사했습니다. 붙여넣어 다시 보내세요."
    except clipboard.ClipboardError:
        if short:
            how = "아래 가린 버전을 복사해 다시 보내세요."
        else:
            how = f"가린 버전을 파일로 저장했습니다. @{_save(masked)} 로 첨부해 다시 보내세요."

    reason = (
        f"garigae: 민감정보 {masker.total}개({masker.summary()})가 있어 "
        f"Claude에게 보내지 않았습니다.\n{how}{note}\n\n{preview}"
    )
    return _block(reason)


def main() -> int:
    data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    prompt = data.get("prompt")
    if data.get("hook_event_name") == "UserPromptSubmit" and isinstance(prompt, str):
        response = respond(prompt)
        if response:
            print(json.dumps(response))
    return 0
