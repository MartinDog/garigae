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

from garigae import Masker, cli, clipboard, config, find, hook, judge  # noqa: E402
from garigae.core import why  # noqa: E402

PEM = "-----BEGIN RSA PRIVATE" + " KEY-----\nMIIabc\n-----END RSA PRIVATE" + " KEY-----"
TOKENS = {
    "AWS": "AKIA" + "ABCDEFGH" * 2,
    "SECRET": "abcdEFGH12" * 4,
    "GITHUB": "ghp_" + "a1B2" * 9,
    "GITHUB_PAT": "github_pat_" + "a1" * 41,
    "JWT": "eyJ" + "hbGciOiJ9" + ".eyJ" + "zdWIiOiIx" + "." + "c2lnbmF0dXJl",
    "PEM": PEM,
    "PEM_ESCAPED": PEM.replace("\n", "\\n"),
    "PEM_CUT": PEM[:40],
    "PEM_NAMES": 'START = b"{}"\nEND = b"{}"'.format(*PEM.split("\n")[::2]),
    "OPENAI": "sk-" + "proj-" + "a1B2c3D4" * 6,
    "ANTHROPIC": "sk-" + "ant-api03-" + "a1B2c3D4" * 6,
    "GOOGLE": "AI" + "za" + "SyA1b2C3d" + "4E5f6G7h8" * 2 + "I9j0K1l2",
    "SLACK": "xo" + "xb-" + "123456789012-" + "abcdefghijkl",
    "HF": "hf" + "_" + "a1B2c3D4" * 4,
    "PLAIN": "a1B2c3D4" * 4,
    "HEX": "0a1b2c3d" * 4,
    "GROQ": "gs" + "k_" + "a1B2c3D4" * 6,
    "NPM": "np" + "m_" + "a1B2c3D4" * 4 + "e5F6",
    "SENDGRID": "S" + "G." + "a1B2c3D4" * 2 + "e5F6g7" + "." + "a1B2c3D4" * 5 + "e5F",
    "TELEGRAM": "123456789" + ":A" + "A" + "a1B2c3D4" * 4 + "e",
    "STRIPE_TEST": "sk" + "_te" + "st_" + "a1B2c3D4" * 3,
}
AWS = TOKENS["AWS"]


def fill(text):
    for name, value in TOKENS.items():
        text = text.replace("{%s}" % name, value)
    return text


def mask(text, **kw):
    return Masker(**kw).mask(text)


class Detect(unittest.TestCase):
    """자바스크립트 구현(extension/rules.js)과 같은 케이스를 쓴다."""

    cases = json.loads((Path(__file__).parent / "cases.json").read_text("utf-8"))

    def test_masks(self):
        for text, expected in self.cases["mask"]:
            with self.subTest(text):
                self.assertEqual(mask(fill(text)), expected)

    def test_leaves_alone(self):
        for text in self.cases["keep"]:
            with self.subTest(text):
                self.assertEqual(mask(fill(text)), fill(text))

    def test_counts_and_combinations(self):
        for text, count, combos in self.cases["judge"]:
            with self.subTest(text):
                text = fill(text)
                self.assertEqual(judge(text, find(text)), (count, combos))

    def test_overlaps_keep_the_stricter_kind(self):
        text = "문의 gaon@corp-mail.co.kr"
        self.assertEqual([f.label for f in find(text, words=["gaon"])], ["EMAIL"])
        # 금칙어는 막고 이메일은 물어보기로 정했으면, 이메일에 가려 금칙어가 사라지면 안 된다.
        strict = {"WORD": 0, "EMAIL": 2}
        found = find(text, words=["gaon"], rank=lambda label: strict.get(label, 1))
        self.assertEqual([(f.label, text[f.start:f.end]) for f in found], [("WORD", "gaon")])
        self.assertEqual([f.label for f in find(text, words=["gaon"], rank=lambda label: 1)], ["EMAIL"])

    def test_reasons_match_the_extension(self):
        text = "이름: 김철수 010-1234-5678\n이름: 이영희 010-2345-6789"
        found = find(text)
        self.assertEqual(why(text, found), [])
        self.assertEqual(why(text, found, 5, ["account"]), [])
        self.assertEqual(why(text, found, 4, ["contact"]), [
            "개인정보가 4건 들어 있습니다. 한 번에 4건 이상은 보낼 수 없습니다.",
            "이름과 연락처(전화번호, 이메일)가 같은 줄에 있습니다. (2줄)",
        ])

    def test_words(self):
        for words, text, expected in self.cases["words"]:
            with self.subTest(text):
                once = mask(text, words=words)
                self.assertEqual(once, expected)
                self.assertEqual(mask(once, words=words), once)
        self.assertEqual(mask("가온", words=["가온"], skip=["WORD"]), "가온")

    def test_idempotent(self):
        for text, _ in self.cases["mask"]:
            once = mask(fill(text))
            with self.subTest(text):
                self.assertEqual(mask(once), once)
                self.assertEqual(find(once), [])


class Mask(unittest.TestCase):
    def test_skip(self):
        self.assertEqual(mask("a@x.com " + AWS, skip=["EMAIL"]), "a@x.com <AWS_KEY_1>")

    def test_large_input_is_fast(self):
        import time

        start = time.monotonic()
        for chunk in ["a", "1", "eyJ", "a.", "a@", "a://", "0 1", "-----BEGIN ", "계좌", "국민 1-", "12-", "사업자"]:
            mask(chunk * (300_000 // len(chunk)))
        self.assertLess(time.monotonic() - start, 20)

    def test_many_different_values_are_fast(self):
        import time

        text = "\n".join(f"010-{i // 10000:04d}-{i % 10000:04d}" for i in range(30_000))
        start = time.monotonic()
        masked = mask(text)
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual(masked.split("\n")[-1], "<PHONE_30000>")

    def test_ordinary_business_text_is_left_alone(self):
        # 잘못 찾는 비율을 재는 글(scripts/measure.py). 여기서 무엇이든 찾으면 규칙이 나빠진 것이다.
        text = (Path(__file__).parent / "ordinary.txt").read_text("utf-8")
        lines = [line for line in text.splitlines() if line.strip() and not line.startswith("#")]
        self.assertGreaterEqual(len(lines), 150)
        self.assertEqual([line for line in lines if mask(line) != line], [])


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
        self.assertEqual(config.load().expose, [])
        _, out, _ = self.run_main("config", "--expose", "phone,email")
        self.assertEqual(config.load().expose, ["EMAIL", "PHONE"])
        self.assertRegex(out, r"EMAIL +노출")
        self.assertRegex(out, r"RRN +가림")
        self.run_main("config", "--mask", "EMAIL")
        self.assertEqual(config.load().expose, ["PHONE"])
        self.run_main("config", "--reset")
        self.assertEqual(config.load().expose, [])

    def test_words(self):
        _, out, _ = self.run_main("config", "--word", " 프로젝트 가온 ", "--word", "Apollo", "--word", "apollo")
        self.assertEqual(config.load().words, ["프로젝트 가온", "Apollo"])
        self.assertIn("금칙어 2개", out)
        self.assertNotIn("가온", out)  # 금칙어 자체가 비밀일 수 있다
        r = Cli.run_cli(self, data="프로젝트 가온 APOLLO".encode())
        self.assertEqual(r.stdout.decode(), "<WORD_1> <WORD_2>")
        self.run_main("config", "--expose", "EMAIL", "--unword", "APOLLO")
        self.assertEqual(config.load(), (["EMAIL"], ["프로젝트 가온"]))
        self.run_main("config", "--reset")
        self.assertEqual(config.load(), ([], ["프로젝트 가온"]))
        with self.assertRaises(SystemExit):
            self.run_main("config", "--word", "가")

    def test_cli_uses_config_and_says_so(self):
        config.save(["EMAIL"])
        r = Cli.run_cli(self, data=b"a@x.com 010-1234-5678")
        self.assertEqual(r.stdout, b"a@x.com <PHONE_1>")
        self.assertIn("가리지 않은 종류: EMAIL", r.stderr.decode())

    def test_broken_config_is_an_error(self):
        config.path().parent.mkdir(parents=True, exist_ok=True)
        for bad in ["{", '{"expose": ["NOPE"]}', '["EMAIL"]', '{"words": ["가"]}', '{"words": [1]}']:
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
        config.save(["EMAIL"], ["가온"])
        self.assertIn("<WORD_1> 일정", hook.respond("가온 일정")["reason"])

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


class TryPageTest(unittest.TestCase):
    def test_uses_the_same_code_as_the_extension(self):
        root = Path(__file__).resolve().parent.parent
        for name in ("rules.js", "inspect.js"):
            self.assertEqual((root / "docs/try" / name).read_bytes(), (root / "extension" / name).read_bytes(), name)


if __name__ == "__main__":
    unittest.main()
