"""모든 값은 가짜다. 토큰은 GitHub 푸시 보호에 걸리지 않도록 조립해서 만든다."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

# 사용자의 실제 설정 파일이 테스트에 영향을 주지 않게 한다.
os.environ["GARIGAE_CONFIG"] = os.path.join(tempfile.mkdtemp(), "config.json")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from garigae import Masker, cli, clipboard, config, find, hook  # noqa: E402

AWS = "AKIA" + "ABCDEFGH" * 2
SECRET = "abcdEFGH12" * 4
GITHUB = "ghp_" + "a1B2" * 9
JWT = "eyJ" + "hbGciOiJ9" + ".eyJ" + "zdWIiOiIx" + "." + "c2lnbmF0dXJl"
PEM = "-----BEGIN RSA PRIVATE" + " KEY-----\nMIIabc\n-----END RSA PRIVATE" + " KEY-----"
CARD = "4111 1111 1111 1111"
RRN = "900101-1234567"


def mask(text, **kw):
    return Masker(**kw).mask(text)


class Detect(unittest.TestCase):
    def test_masks(self):
        for text, expected in [
            (f"key={AWS}", "key=<AWS_KEY_1>"),
            (f"aws_secret_access_key = {SECRET}", "aws_secret_access_key = <AWS_SECRET_1>"),
            (f'"SecretAccessKey": "{SECRET}"', '"SecretAccessKey": "<AWS_SECRET_1>"'),
            (f"token {GITHUB}", "token <GITHUB_TOKEN_1>"),
            ("github_pat_" + "a1" * 41, "<GITHUB_TOKEN_1>"),
            (f"Bearer {JWT}", "Bearer <JWT_1>"),
            (f"a\n{PEM}\nb", "a\n<PRIVATE_KEY_1>\nb"),
            (PEM.replace("\n", "\\n"), "<PRIVATE_KEY_1>"),
            (PEM[:40], "<PRIVATE_KEY_1>"),
            ("postgres://app:p@ss@db.example.com/x", "postgres://app:<URL_PASSWORD_1>@db.example.com/x"),
            ("redis://:pw@localhost:6379", "redis://:<URL_PASSWORD_1>@localhost:6379"),
            ("메일은kim@example.com입니다", "메일은<EMAIL_1>입니다"),
            (RRN, "<RRN_1>"),
            ("주민번호9001011234567끝", "주민번호<RRN_1>끝"),
            ("050101-3234567", "<RRN_1>"),
            (CARD, "<CARD_1>"),
            ("4111111111111111", "<CARD_1>"),
            ("3782-822463-10005", "<CARD_1>"),
            ("번호는010-1234-5678이고", "번호는<PHONE_1>이고"),
            ("+82 10-1234-5678", "<PHONE_1>"),
        ]:
            with self.subTest(text):
                self.assertEqual(mask(text), expected)

    def test_leaves_alone(self):
        for text in [
            "git@github.com:owner/repo.git",
            "http://localhost:8080/a@b",
            "901301-1234567",  # 13월
            "990101-3234567",  # 2099년생
            "4111 1111 1111 1112",  # Luhn 불일치
            "ts=1735530000000",
            "ts=1735530000000000",
            "0.01012345678",
            "a3f01012345678bc",
            "2026-12-30 01:02:03",
        ]:
            with self.subTest(text):
                self.assertEqual(mask(text), text)


class Mask(unittest.TestCase):
    def test_same_value_same_number(self):
        self.assertEqual(
            mask("a@x.com b@x.com A@x.com"), "<EMAIL_1> <EMAIL_2> <EMAIL_1>"
        )
        self.assertEqual(
            mask("010-1234-5678 01012345678 +82-10-1234-5678"), " ".join(["<PHONE_1>"] * 3)
        )

    def test_idempotent(self):
        once = mask(f"db://u:pw@h.com {AWS} {RRN} a@x.com")
        self.assertEqual(mask(once), once)
        self.assertEqual(find(once), [])

    def test_does_not_reuse_existing_placeholder(self):
        self.assertEqual(mask("<EMAIL_1> a@x.com"), "<EMAIL_1> <EMAIL_2>")

    def test_skip(self):
        self.assertEqual(mask("a@x.com " + AWS, skip=["EMAIL"]), "a@x.com <AWS_KEY_1>")

    def test_large_input_is_fast(self):
        import time

        start = time.monotonic()
        for chunk in ["a", "1", "eyJ", "a.", "a@", "a://", "0 1", "-----BEGIN "]:
            mask(chunk * (300_000 // len(chunk)))
        self.assertLess(time.monotonic() - start, 20)


class Cli(unittest.TestCase):
    def run_cli(self, *args, data=b""):
        env = dict(os.environ, PYTHONPATH=str(Path(cli.__file__).parents[1]),
                   PYTHONIOENCODING="utf-8")
        return subprocess.run(
            [sys.executable, "-m", "garigae", *args], input=data, capture_output=True, env=env
        )

    def test_stdin(self):
        r = self.run_cli(data=b"a@x.com\r\n")
        self.assertEqual((r.returncode, r.stdout), (0, b"<EMAIL_1>\r\n"))
        self.assertIn("EMAIL 1", r.stderr.decode())

    def test_other_encodings_survive(self):
        cp949 = "이름 a@x.com".encode("cp949")
        self.assertEqual(self.run_cli(data=cp949).stdout, "이름 <EMAIL_1>".encode("cp949"))
        out = self.run_cli(data="이름 a@x.com".encode("utf-16")).stdout
        self.assertEqual(out.decode("utf-16"), "이름 <EMAIL_1>")

    def test_check_reports_place_not_value(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.log")
            Path(path).write_bytes(b"ok\n\na@x.com\n")
            r = self.run_cli("--check", path)
            self.assertEqual(r.returncode, 1)
            self.assertIn(":3: EMAIL", r.stdout.decode())
            self.assertNotIn("a@x.com", r.stdout.decode())
            self.assertEqual(self.run_cli("--check", "--skip", "email", path).returncode, 0)

    def test_errors(self):
        self.assertEqual(self.run_cli("no-such-file").returncode, 2)
        self.assertEqual(self.run_cli("--skip", "NOPE").returncode, 2)


class Clip(unittest.TestCase):
    def run_clip(self, **patches):
        out = io.StringIO()
        with mock.patch.multiple(clipboard, **patches), redirect_stderr(out), redirect_stdout(out):
            return cli.main(["--clip"]), out.getvalue()

    def test_masks_clipboard(self):
        write = mock.Mock()
        code, _ = self.run_clip(read=lambda: "a@x.com", write=write)
        self.assertEqual(code, 0)
        write.assert_called_once_with("<EMAIL_1>")

    def test_failure_is_not_success(self):
        failing = mock.Mock(side_effect=clipboard.ClipboardError("x"))
        code, out = self.run_clip(read=lambda: "a@x.com", write=failing)
        self.assertEqual(code, 2)
        self.assertIn("가리지 못했습니다", out)


class Config(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lambda: config.path().unlink() if config.path().exists() else None)

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_expose_mask_reset(self):
        self.assertEqual(config.load(), [])
        _, out, _ = self.run_main("config", "--expose", "phone,email")
        self.assertEqual(config.load(), ["EMAIL", "PHONE"])
        self.assertRegex(out, r"EMAIL +노출")
        self.assertRegex(out, r"RRN +가림")
        self.run_main("config", "--mask", "EMAIL")
        self.assertEqual(config.load(), ["PHONE"])
        self.run_main("config", "--reset")
        self.assertEqual(config.load(), [])

    def test_cli_uses_config_and_says_so(self):
        config.save(["EMAIL"])
        r = Cli.run_cli(self, data=b"a@x.com 010-1234-5678")
        self.assertEqual(r.stdout, b"a@x.com <PHONE_1>")
        self.assertIn("가리지 않은 종류: EMAIL", r.stderr.decode())

    def test_broken_config_is_an_error(self):
        config.path().parent.mkdir(parents=True, exist_ok=True)
        for bad in ["{", '{"expose": ["NOPE"]}', '["EMAIL"]']:
            config.path().write_text(bad)
            with self.subTest(bad):
                code, _, err = self.run_main("--check", os.devnull)
                self.assertEqual(code, 2)
                self.assertIn("설정 파일", err)


class Hook(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lambda: config.path().unlink() if config.path().exists() else None)
        self.write = mock.Mock()
        patcher = mock.patch.object(clipboard, "write", self.write)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_clean_prompt_passes(self):
        self.assertIsNone(hook.respond("테스트가 왜 실패하는지 봐줘"))
        self.write.assert_not_called()

    def test_blocks_and_copies_masked_prompt(self):
        r = hook.respond(f"key={AWS} 이거 왜 안 돼?")
        self.assertEqual(r["decision"], "block")
        self.assertTrue(r["hookSpecificOutput"]["suppressOriginalPrompt"])
        self.assertNotIn(AWS, r["reason"])
        self.assertIn("key=<AWS_KEY_1> 이거 왜 안 돼?", r["reason"])
        self.write.assert_called_once_with("key=<AWS_KEY_1> 이거 왜 안 돼?")

    def test_drops_paste_markers(self):
        hook.respond('로그야\n<pasted_content id="ab12">\na@x.com\n</pasted_content id="ab12">\n')
        self.write.assert_called_once_with("로그야\n<EMAIL_1>\n")

    def test_config_applies(self):
        config.save(["EMAIL"])
        self.assertIsNone(hook.respond("a@x.com"))

    def test_broken_config_masks_everything(self):
        config.path().parent.mkdir(parents=True, exist_ok=True)
        config.path().write_text("{")
        self.assertIn("모든 종류를 가렸습니다", hook.respond("a@x.com")["reason"])

    def test_without_clipboard(self):
        self.write.side_effect = clipboard.ClipboardError("x")
        self.assertIn("복사해 다시 보내세요", hook.respond("a@x.com")["reason"])
        long = "a@x.com " + "로그 " * 2000
        reason = hook.respond(long)["reason"]
        saved = reason.split("@", 1)[1].split(" ", 1)[0]
        self.addCleanup(os.unlink, saved)
        self.assertEqual(Path(saved).read_text("utf-8"), long.replace("a@x.com", "<EMAIL_1>"))

    def test_as_claude_code_runs_it(self):
        root = Path(__file__).resolve().parents[1]
        run = lambda payload: subprocess.run(  # noqa: E731
            [sys.executable, str(root / "scripts" / "run.py"), "hook"],
            input=json.dumps(payload).encode(), capture_output=True,
            env={k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")},
        )
        r = run({"hook_event_name": "UserPromptSubmit", "prompt": "메일 a@x.com"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["decision"], "block")
        r = run({"hook_event_name": "UserPromptSubmit", "prompt": "안녕"})
        self.assertEqual((r.returncode, r.stdout), (0, b""))
        self.assertNotEqual(run("깨진 입력").returncode, 0)


if __name__ == "__main__":
    unittest.main()
