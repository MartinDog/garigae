"""설정 파일. 가리지 않고 노출할 종류와 금칙어를 저장한다. CLI와 Claude Code 훅이 함께 쓴다."""

import json
import os
import sys
from pathlib import Path
from typing import Collection, List, NamedTuple

from .rules import LABELS, clean_words


class ConfigError(Exception):
    pass


class Settings(NamedTuple):
    expose: List[str]
    words: List[str]


def path() -> Path:
    if os.environ.get("GARIGAE_CONFIG"):
        return Path(os.environ["GARIGAE_CONFIG"])
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "garigae" / "config.json"


def load() -> Settings:
    """노출하기로 한 종류와 금칙어. 파일이 없으면 모두 가리고 금칙어는 없다."""
    try:
        data = json.loads(path().read_text("utf-8"))
    except FileNotFoundError:
        return Settings([], [])
    except (OSError, ValueError) as e:
        raise ConfigError(f"설정 파일을 읽지 못했습니다: {path()} ({e})") from e
    expose = data.get("expose", []) if isinstance(data, dict) else None
    if not isinstance(expose, list) or any(v not in LABELS for v in expose):
        raise ConfigError(
            f"설정 파일이 올바르지 않습니다: {path()} "
            f'(예: {{"expose": ["EMAIL"]}}, 가능: {", ".join(LABELS)})'
        )
    words = data.get("words", [])
    try:
        words = clean_words(words if isinstance(words, list) else [words])
    except ValueError as e:
        raise ConfigError(f"설정 파일이 올바르지 않습니다: {path()} ({e})") from e
    return Settings([label for label in LABELS if label in expose], words)


def save(expose: Collection[str], words: Collection[str] = ()) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    data = {"expose": [label for label in LABELS if label in expose], "words": list(words)}
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", "utf-8")
