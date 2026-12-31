"""Claude Code의 UserPromptSubmit 훅.

훅은 프롬프트를 고쳐 쓸 수 없다. 그래서 민감정보가 있으면 전송을 막고,
가린 버전을 클립보드에 넣어 사용자가 붙여넣어 다시 보내게 한다.
"""

import json
import os
import re
import sys
import tempfile
from typing import Optional

from . import clipboard, config
from .core import Masker

# Claude Code가 붙여넣은 내용에 두르는 표시. 다시 붙여넣을 글에는 필요 없다.
_PASTE_MARK = re.compile(r'^</?pasted_content id="[^"\n]*">\n?', re.MULTILINE)
_PREVIEW = 2000


def _save(text: str) -> str:
    fd, name = tempfile.mkstemp(prefix="garigae-", suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(text)
    return name


def respond(prompt: str) -> Optional[dict]:
    """막아야 하면 훅 응답을, 그대로 보내도 되면 None을 돌려준다."""
    note = ""
    try:
        expose, words = config.load()
    except config.ConfigError as e:
        expose, words = [], []
        note = f"\n({e} 이번에는 모든 종류를 가렸습니다. 금칙어는 찾지 못합니다.)"

    masker = Masker(expose, words)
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
    return {
        "decision": "block",
        "reason": reason,
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            # 차단 안내에 원문(민감정보)이 다시 찍히지 않게 한다.
            "suppressOriginalPrompt": True,
        },
    }


def main() -> int:
    data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    prompt = data.get("prompt")
    if data.get("hook_event_name") == "UserPromptSubmit" and isinstance(prompt, str):
        response = respond(prompt)
        if response:
            print(json.dumps(response))
    return 0
