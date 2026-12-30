"""운영체제 기본 명령으로 클립보드를 읽고 쓴다."""

import os
import shutil
import subprocess
import sys


class ClipboardError(Exception):
    pass


_PS = ["powershell", "-NoProfile", "-NonInteractive", "-Command"]
_PS_INIT = "$ErrorActionPreference='Stop';$u=New-Object Text.UTF8Encoding $false;"


def _commands():
    """(읽기 명령, 쓰기 명령)"""
    if sys.platform == "darwin":
        return ["pbpaste"], ["pbcopy"]
    if sys.platform == "win32":
        return (
            _PS + [_PS_INIT + "[Console]::OutputEncoding=$u;"
                   "[Console]::Out.Write((Get-Clipboard -Raw))"],
            _PS + [_PS_INIT + "[Console]::InputEncoding=$u;"
                   "Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
        )
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
        return ["wl-paste", "--no-newline"], ["wl-copy"]
    if shutil.which("xclip"):
        base = ["xclip", "-selection", "clipboard"]
        return base + ["-o"], base + ["-i"]
    if shutil.which("xsel"):
        return ["xsel", "--clipboard", "--output"], ["xsel", "--clipboard", "--input"]
    raise ClipboardError("wl-clipboard, xclip, xsel 중 하나를 설치해 주세요.")


def _run(command, **kwargs):
    env = dict(os.environ)
    if sys.platform == "darwin":
        env["LC_ALL"] = "en_US.UTF-8"  # 없으면 한글이 깨질 수 있다.
    try:
        return subprocess.run(
            command, check=True, timeout=15, env=env,
            stderr=subprocess.DEVNULL, **kwargs
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise ClipboardError(f"{command[0]} 실행에 실패했습니다.") from e


def read() -> str:
    out = _run(_commands()[0], stdout=subprocess.PIPE).stdout
    return out.decode("utf-8", "surrogateescape")


def write(text: str) -> None:
    # xclip은 백그라운드에 남아 stdout을 잡고 있으므로 파이프로 받으면 멈춘다.
    _run(
        _commands()[1],
        input=text.encode("utf-8", "surrogateescape"),
        stdout=subprocess.DEVNULL,
    )
