"""자동 실행 등록 시험. 레지스트리와 launchctl은 가짜로 바꾸고, 서버는 실제로 띄운다."""

import contextlib
import io
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SRC = str(Path(__file__).resolve().parents[1] / "src")
sys.path.insert(0, SRC)

from garigae import autostart, cli, server  # noqa: E402


class Command(unittest.TestCase):
    def test_default_port_is_left_out(self):
        cmd = autostart.command(Path("/data"), executable="/venv/bin/python", windows=False)
        self.assertEqual(cmd, ["/venv/bin/python", "-m", "garigae", "serve", "--no-browser",
                               "--data", str(Path("/data"))])
        self.assertEqual(autostart.command(Path("/data"), 9000, "/p", windows=False)[-2:], ["--port", "9000"])

    def test_windows_uses_the_windowless_python(self):
        with tempfile.TemporaryDirectory() as d:
            python = Path(d) / "python.exe"
            python.write_text("")
            self.assertEqual(autostart.command(Path(d), executable=str(python), windows=True)[0], str(python))
            (Path(d) / "pythonw.exe").write_text("")
            self.assertEqual(autostart.command(Path(d), executable=str(python), windows=True)[0],
                             str(Path(d) / "pythonw.exe"))
            self.assertEqual(autostart.command(Path(d), executable=str(python), windows=False)[0], str(python))


class FakeRegistry:
    """winreg에서 쓰는 만큼만 흉내 낸다."""
    HKEY_CURRENT_USER, KEY_SET_VALUE, KEY_QUERY_VALUE, REG_SZ = "HKCU", 2, 1, 1

    def __init__(self):
        self.values = {}
        self.exists = False

    @contextlib.contextmanager
    def CreateKey(self, root, path):  # noqa: N802
        self.exists = True
        yield (root, path)

    @contextlib.contextmanager
    def OpenKey(self, root, path, reserved, access):  # noqa: N802
        if not self.exists:
            raise FileNotFoundError(path)
        yield (root, path)

    def SetValueEx(self, key, name, reserved, kind, value):  # noqa: N802
        self.values[key + (name,)] = (kind, value)

    def QueryValueEx(self, key, name):  # noqa: N802
        kind, value = self.values[key + (name,)]  # 없으면 KeyError 대신
        return value, kind

    def DeleteValue(self, key, name):  # noqa: N802
        if key + (name,) not in self.values:
            raise FileNotFoundError(name)
        del self.values[key + (name,)]


class WindowsTest(unittest.TestCase):
    def test_register_and_unregister(self):
        registry, spawned = FakeRegistry(), []
        system = autostart.Windows(registry, spawn=lambda cmd, **kw: spawned.append((cmd, kw)))
        system.unregister()  # 등록한 적이 없어도 오류가 아니다.
        cmd = [r"C:\Users\kim lee\garigae\venv\Scripts\pythonw.exe", "-m", "garigae", "serve",
               "--no-browser", "--data", r"C:\Users\kim lee\AppData\Roaming\garigae"]
        system.register(cmd)
        key = ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run", "garigae")
        self.assertEqual(registry.values[key], (
            1, r'"C:\Users\kim lee\garigae\venv\Scripts\pythonw.exe" -m garigae serve --no-browser '
               r'--data "C:\Users\kim lee\AppData\Roaming\garigae"'))
        self.assertEqual(system.registered(), registry.values[key][1])
        system.start(cmd)
        self.assertEqual(spawned[0][0], cmd)
        self.assertEqual(spawned[0][1]["creationflags"], 0x208)  # 창 없이, 이 명령과 떨어져서
        system.unregister()
        self.assertEqual(registry.values, {})


class MacTest(unittest.TestCase):
    def test_register_start_and_unregister(self):
        with tempfile.TemporaryDirectory() as home:
            calls = []
            system = autostart.Mac(Path(home), run=lambda cmd, **kw: calls.append((cmd, kw)), uid=501)
            self.assertIsNone(system.registered())
            cmd = ["/Users/kim/.garigae/venv/bin/python", "-m", "garigae", "serve", "--no-browser",
                   "--data", "/Users/kim/.config/garigae"]
            system.register(cmd)
            plist = Path(home) / "Library" / "LaunchAgents" / "io.github.martindog.garigae.plist"
            with open(plist, "rb") as f:
                saved = plistlib.load(f)
            self.assertEqual(saved["Label"], "io.github.martindog.garigae")
            self.assertEqual(saved["ProgramArguments"], cmd)
            self.assertIs(saved["RunAtLoad"], True)
            self.assertIn("garigae serve", system.registered())

            system.start(cmd)
            self.assertEqual([c[0] for c in calls], [
                ["launchctl", "bootout", "gui/501/io.github.martindog.garigae"],
                ["launchctl", "bootstrap", "gui/501", str(plist)],
            ])
            self.assertTrue(calls[1][1]["check"])
            system.unregister()
            self.assertEqual(calls[2][0], ["launchctl", "bootout", "gui/501/io.github.martindog.garigae"])
            self.assertFalse(plist.exists())
            system.unregister()


class FakeSystem:
    """등록은 기억만 하고, 실행은 진짜 서버를 띄운다.

    Windows의 pythonw처럼 표준 출력이 없는 상태로 띄워, 그때도 서버가 죽지 않는지 본다.
    """

    def __init__(self):
        self.cmd = None
        self.process = None

    def registered(self):
        return subprocess.list2cmdline(self.cmd) if self.cmd else None

    def register(self, cmd):
        self.cmd = cmd

    def start(self, cmd):
        code = ("import sys; sys.stdout = sys.stderr = None; "
                "from garigae import cli; raise SystemExit(cli.main(%r))" % (cmd[3:],))
        self.process = subprocess.Popen([cmd[0], "-c", code], env=dict(os.environ, PYTHONPATH=SRC),
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL)

    def unregister(self):
        self.cmd = None


class Flow(unittest.TestCase):
    def run_main(self, *argv, system=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = autostart.main(list(argv), system=system)
        return code, out.getvalue()

    def test_on_status_off(self):
        with tempfile.TemporaryDirectory() as d:
            system = FakeSystem()
            self.addCleanup(lambda: system.process and system.process.kill())
            args = ("--data", d, "--port", "0")

            code, out = self.run_main("status", *args, system=system)
            self.assertEqual(code, 0)
            self.assertIn("등록 안 됨", out)
            self.assertIn("꺼져 있음", out)

            with mock.patch.object(autostart.webbrowser, "open") as opened:
                code, out = self.run_main("on", *args, system=system)
            self.assertEqual(code, 0, out)
            self.assertEqual(system.cmd[1:5], ["-m", "garigae", "serve", "--no-browser"])
            self.assertIn(str(Path(d).resolve()), system.cmd)
            self.assertIn("이 창은 닫아도 됩니다", out)
            status = server.control(Path(d))
            # 설정 전이므로 설정 마법사를 브라우저로 연다.
            opened.assert_called_once_with(status["setupUrl"])
            self.assertIn(status["setupUrl"], out)

            # 한 번 더 해도 서버를 또 띄우지 않는다.
            first = system.process
            with mock.patch.object(autostart.webbrowser, "open"):
                code, out = self.run_main("on", *args, "--no-browser", system=system)
            self.assertEqual(code, 0)
            self.assertIn("이미 실행 중", out)
            self.assertIs(system.process, first)

            code, out = self.run_main("status", *args, system=system)
            self.assertIn("등록됨", out)
            self.assertIn("실행 중", out)

            code, out = self.run_main("off", *args, system=system)
            self.assertEqual(code, 0)
            self.assertIn("껐습니다", out)
            self.assertIsNone(system.cmd)
            self.assertEqual(system.process.wait(10), 0)
            self.assertFalse((Path(d) / "server.lock").exists())  # 끝낼 때 지운다.
            self.assertIsNone(server.control(Path(d)))

    def test_reports_when_the_server_does_not_come_up(self):
        class Broken(FakeSystem):
            def start(self, cmd):
                pass

        with tempfile.TemporaryDirectory() as d, mock.patch.object(autostart, "WAIT_SECONDS", 0.5):
            code, out = self.run_main("on", "--data", d, system=Broken())
        self.assertEqual(code, 1)
        self.assertIn("시작되지 않았습니다", out)

    def test_other_systems_are_told_to_run_it_themselves(self):
        with mock.patch.object(autostart, "backend", return_value=None):
            code, out = self.run_main("on")
        self.assertEqual(code, 2)
        self.assertIn("Windows와 macOS", out)

    def test_cli_knows_the_command(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            cli.main(["autostart", "--help"])
        self.assertEqual(stop.exception.code, 0)
        self.assertIn("garigae autostart", out.getvalue())


if __name__ == "__main__":
    unittest.main()
