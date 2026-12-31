"""PC를 켜면 관리 서버가 보이지 않게 실행되도록 등록한다. Windows와 macOS에서 쓴다.

Windows는 로그인할 때 실행하는 레지스트리 항목(현재 사용자)에, macOS는 LaunchAgent에 등록한다.
둘 다 관리자 권한이 필요 없다.
"""

import argparse
import os
import plistlib
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Callable, List, Optional

from . import config, server

LABEL = "io.github.martindog.garigae"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "garigae"
WAIT_SECONDS = 15


def command(directory: Path, port: int = 8787, executable: Optional[str] = None,
            windows: Optional[bool] = None) -> List[str]:
    """자동 실행에 등록할 명령. 저장 폴더는 등록할 때의 것을 그대로 적는다."""
    executable = executable or sys.executable
    if sys.platform == "win32" if windows is None else windows:
        # pythonw는 검은 창을 띄우지 않는다.
        hidden = Path(executable).with_name("pythonw.exe")
        if hidden.exists():
            executable = str(hidden)
    cmd = [executable, "-m", "garigae", "serve", "--no-browser", "--data", str(directory)]
    if port != 8787:
        cmd += ["--port", str(port)]
    return cmd


class Windows:
    def __init__(self, registry=None, spawn: Callable = subprocess.Popen):
        if registry is None:
            import winreg as registry  # Windows에만 있다.
        self.registry = registry
        self.spawn = spawn

    def _key(self, write: bool):
        r = self.registry
        return r.OpenKey(r.HKEY_CURRENT_USER, RUN_KEY, 0, r.KEY_SET_VALUE if write else r.KEY_QUERY_VALUE)

    def registered(self) -> Optional[str]:
        try:
            with self._key(False) as key:
                return self.registry.QueryValueEx(key, NAME)[0]
        except OSError:
            return None

    def register(self, cmd: List[str]) -> None:
        r = self.registry
        with r.CreateKey(r.HKEY_CURRENT_USER, RUN_KEY) as key:
            r.SetValueEx(key, NAME, 0, r.REG_SZ, subprocess.list2cmdline(cmd))

    def start(self, cmd: List[str]) -> None:
        # 이 명령이 끝나도 서버는 남도록 떼어 내어 실행한다. (DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP)
        self.spawn(cmd, creationflags=0x00000008 | 0x00000200, close_fds=True,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def unregister(self) -> None:
        try:
            with self._key(True) as key:
                self.registry.DeleteValue(key, NAME)
        except OSError:
            pass


class Mac:
    def __init__(self, home: Optional[Path] = None, run: Callable = subprocess.run,
                 uid: Optional[int] = None):
        self.plist = (home or Path.home()) / "Library" / "LaunchAgents" / (LABEL + ".plist")
        self.run = run
        self.domain = "gui/%d" % (os.getuid() if uid is None else uid)

    def registered(self) -> Optional[str]:
        try:
            with open(self.plist, "rb") as f:
                return subprocess.list2cmdline(plistlib.load(f)["ProgramArguments"])
        except (OSError, KeyError, ValueError):
            return None

    def register(self, cmd: List[str]) -> None:
        self.plist.parent.mkdir(parents=True, exist_ok=True)
        with open(self.plist, "wb") as f:
            plistlib.dump({"Label": LABEL, "ProgramArguments": cmd, "RunAtLoad": True,
                           "ProcessType": "Background"}, f)

    def _stop(self) -> None:
        self.run(["launchctl", "bootout", self.domain + "/" + LABEL],
                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def start(self, cmd: List[str]) -> None:
        self._stop()  # 예전에 등록한 것이 떠 있으면 내린다.
        self.run(["launchctl", "bootstrap", self.domain, str(self.plist)], check=True)

    def unregister(self) -> None:
        self._stop()
        try:
            self.plist.unlink()
        except OSError:
            pass


def backend():
    if sys.platform == "win32":
        return Windows()
    if sys.platform == "darwin":
        return Mac()
    return None


def _wait(directory: Path, seconds: float) -> Optional[dict]:
    until = time.time() + seconds
    while time.time() < until:
        status = server.control(directory)
        if status:
            return status
        time.sleep(0.3)
    return None


def _show(status: dict, browser: bool) -> None:
    if status.get("setupUrl"):
        print(f"  설정 마법사  {status['setupUrl']}")
        print("               브라우저에서 이 주소를 열어 설정을 마치세요.")
        if browser:
            webbrowser.open(status["setupUrl"])
    else:
        print(f"  현황판       {status.get('dashboardUrl')}")
        print(f"  확장 설치    {status.get('joinUrl')}")


def main(argv: List[str], system=None) -> int:
    p = argparse.ArgumentParser(
        prog="garigae autostart",
        description="PC를 켜면 관리 서버가 자동으로 실행되게 합니다. 창 없이 뒤에서 실행됩니다.",
    )
    p.add_argument("action", choices=["on", "off", "status"],
                   help="on: 등록하고 지금 실행, off: 등록을 지우고 끔, status: 상태 보기")
    p.add_argument("--port", type=int, default=8787, help="포트 (기본: 8787)")
    p.add_argument("--data", type=Path, default=None, metavar="DIR",
                   help="내역과 설정을 저장할 폴더 (기본: 설정 파일이 있는 폴더)")
    p.add_argument("--no-browser", action="store_true", help="설정 마법사를 브라우저로 자동으로 열지 않음")
    args = p.parse_args(argv)

    system = system or backend()
    if system is None:
        print("자동 실행 등록은 Windows와 macOS에서만 됩니다. 이 PC에서는 garigae serve를 직접 실행하세요.",
              file=sys.stderr)
        return 2
    directory = (args.data or config.path().parent).resolve()

    if args.action == "status":
        registered = system.registered()
        print("자동 실행: " + (f"등록됨 ({registered})" if registered else "등록 안 됨"))
        status = server.control(directory)
        print("관리 서버: " + ("실행 중" if status else "꺼져 있음"))
        if status:
            _show(status, browser=False)
        return 0

    if args.action == "off":
        system.unregister()
        stopped = server.control(directory, "stop") is not None
        print("자동 실행 등록을 지웠습니다." + (" 실행 중이던 관리 서버도 껐습니다." if stopped else ""))
        return 0

    directory.mkdir(parents=True, exist_ok=True)
    cmd = command(directory, args.port)
    system.register(cmd)
    print("PC를 켜면 관리 서버가 자동으로 실행되게 등록했습니다.")
    status = server.control(directory)
    if status is None:
        system.start(cmd)
        status = _wait(directory, WAIT_SECONDS)
        if status is None:
            print("관리 서버가 시작되지 않았습니다. garigae serve를 직접 실행해 오류를 확인하세요.",
                  file=sys.stderr)
            return 1
        print("관리 서버를 뒤에서 실행했습니다. 이 창은 닫아도 됩니다.")
    else:
        print("관리 서버는 이미 실행 중입니다.")
    _show(status, browser=not args.no_browser)
    print("  끄기         garigae autostart off")
    return 0
