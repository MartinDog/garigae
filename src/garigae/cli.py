import argparse
import codecs
import sys
from typing import List, Optional, Tuple

from . import __version__, clipboard, config, hook
from .core import Masker, find
from .rules import LABELS, clean_words


def _decode(data: bytes) -> Tuple[str, str]:
    # 구버전 PowerShell의 `>`는 UTF-16으로 저장한다. 그대로 두면 아무것도 못 찾는다.
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        try:
            return data.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", "surrogateescape"), "utf-8"


def _read(path: str) -> Tuple[str, str]:
    if path == "-":
        return _decode(sys.stdin.buffer.read())
    with open(path, "rb") as f:
        return _decode(f.read())


def _labels(value: str) -> List[str]:
    labels = [v.strip().upper() for v in value.split(",") if v.strip()]
    unknown = [v for v in labels if v not in LABELS]
    if unknown:
        raise argparse.ArgumentTypeError(
            f"알 수 없는 종류: {', '.join(unknown)} (가능: {', '.join(LABELS)})"
        )
    return labels


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="garigae",
        description="붙여넣기 전에 로그와 코드의 키·개인정보를 가립니다.",
        epilog="설정: garigae config --help  |  관리 서버: garigae serve, https, backup, autostart --help  |  "
        "종료 코드: 0 정상, 1 --check에서 발견, 2 오류",
    )
    p.add_argument("files", nargs="*", metavar="FILE", help="생략하면 표준 입력")
    p.add_argument("--clip", action="store_true", help="클립보드 내용을 바로 가림")
    p.add_argument("--check", action="store_true", help="바꾸지 않고 위치만 출력")
    p.add_argument(
        "--skip", type=_labels, default=[], metavar="종류,...",
        help=f"이번 실행에서 제외할 종류: {', '.join(LABELS)}",
    )
    p.add_argument("-q", "--quiet", action="store_true", help="요약을 출력하지 않음")
    p.add_argument("--version", action="version", version=__version__)
    return p


def _config(argv: List[str]) -> int:
    p = argparse.ArgumentParser(
        prog="garigae config",
        description="어떤 종류를 가리고 어떤 종류를 노출할지 저장합니다. "
        "CLI와 Claude Code 플러그인에 함께 적용됩니다.",
    )
    p.add_argument("--expose", type=_labels, default=[], metavar="종류,...",
                   help="가리지 않고 노출할 종류")
    p.add_argument("--mask", type=_labels, default=[], metavar="종류,...",
                   help="다시 가릴 종류")
    p.add_argument("--word", action="append", default=[], metavar="말",
                   help="금칙어를 더함. 프로젝트 이름, 거래처 이름처럼 나가면 안 되는 말")
    p.add_argument("--unword", action="append", default=[], metavar="말", help="금칙어를 뺌")
    p.add_argument("--reset", action="store_true", help="모든 종류를 가림 (기본값). 금칙어는 지우지 않음")
    args = p.parse_args(argv)

    saved = config.load()
    expose = (set() if args.reset else set(saved.expose)) | set(args.expose)
    expose -= set(args.mask)
    removed = {word.strip().lower() for word in args.unword}
    try:
        words = [w for w in clean_words(saved.words + args.word) if w.lower() not in removed]
    except ValueError as e:
        p.error(str(e))
    if args.reset or args.expose or args.mask or args.word or args.unword:
        config.save(expose, words)
    print(f"설정 파일: {config.path()}")
    for label in LABELS:
        print(f"  {label:<13} {'노출' if label in expose else '가림'}")
    # 금칙어 자체가 비밀일 수 있다. 화면이나 AI의 대화에 남지 않게 개수만 보여 준다.
    print(f"금칙어 {len(words)}개" + (" (설정 파일에서 볼 수 있습니다)" if words else ""))
    return 0


def _check(name: str, text: str, skip: List[str], words: List[str]) -> bool:
    findings = find(text, skip, words)
    line = 1
    pos = 0
    for f in findings:
        line += text.count("\n", pos, f.start)
        pos = f.start
        print(f"{name}:{line}: {f.label}")  # 값은 출력하지 않는다.
    return bool(findings)


def _summary(masker: Masker, exposed: List[str]) -> str:
    if masker.counts:
        text = f"garigae: {masker.total}개를 가렸습니다 ({masker.summary()})"
    else:
        text = "garigae: 찾은 항목이 없습니다. 붙여넣기 전에 직접 확인하세요."
    if exposed:
        text += f"\ngarigae: 설정에 따라 가리지 않은 종류: {', '.join(exposed)}"
    return text


def _run(argv: List[str]) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.clip and args.files:
        parser.error("--clip과 FILE은 함께 쓸 수 없습니다.")

    exposed, words = config.load()
    skip = args.skip + exposed
    masker = Masker(skip, words)
    if args.clip:
        text = clipboard.read()
        if args.check:
            return int(_check("clipboard", text, skip, words))
        masked = masker.mask(text)
        if masked != text:
            clipboard.write(masked)
    else:
        paths = args.files or ["-"]
        # 모두 읽은 뒤에 출력해, 중간에 실패해도 일부만 나가지 않게 한다.
        inputs = [(path, *_read(path)) for path in paths]
        if args.check:
            hits = [
                _check("stdin" if path == "-" else path, text, skip, words)
                for path, text, _ in inputs
            ]
            return int(any(hits))
        for _, text, _ in inputs:
            masker.reserve(text)
        for _, text, encoding in inputs:
            errors = "surrogateescape" if encoding == "utf-8" else "strict"
            sys.stdout.buffer.write(masker.mask(text).encode(encoding, errors))
        sys.stdout.buffer.flush()

    if not args.quiet:
        print(_summary(masker, exposed), file=sys.stderr)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    # 이름이 config, hook, serve, autostart인 파일은 ./config처럼 경로로 적는다.
    if argv[:1] == ["hook"]:
        return hook.main()  # 실패하면 Claude Code가 프롬프트를 막도록 예외를 그대로 둔다.
    try:
        if argv[:1] == ["config"]:
            return _config(argv[1:])
        if argv[:1] == ["serve"]:
            from . import server  # 훅이 느려지지 않게, 쓸 때만 불러온다.

            return server.main(argv[1:])
        if argv[:1] == ["backup"]:
            from . import backup

            return backup.main(argv[1:])
        if argv[:1] == ["https"]:
            from . import tls

            return tls.main(argv[1:])
        if argv[:1] == ["autostart"]:
            from . import autostart

            return autostart.main(argv[1:])
        return _run(argv)
    except clipboard.ClipboardError as e:
        print(f"garigae: 클립보드를 가리지 못했습니다. {e}", file=sys.stderr)
        return 2
    except (config.ConfigError, OSError) as e:
        print(f"garigae: {e}", file=sys.stderr)
        return 2
