"""잘못 찾는 비율(오탐)과 검사에 걸리는 시간을 잰다. 결과는 docs/measure.md에 적어 둔다.

  python scripts/measure.py                    평범한 업무 글(tests/ordinary.txt)과 속도
  python scripts/measure.py --lines 내글.txt    내 글로 재기. 한 줄을 한 건으로 본다
  python scripts/measure.py --code 폴더         소스 코드에서 찾은 것을 종류별로 세기
  --show                                       찾은 줄을 보여 줌
"""

import argparse
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from garigae.core import Masker, find  # noqa: E402

CODE = {".py", ".js", ".ts", ".java", ".go", ".rb", ".c", ".h", ".cpp", ".cs", ".php", ".sh", ".json", ".yml", ".yaml",
        ".toml", ".ini", ".cfg", ".md", ".txt", ".html", ".css", ".sql"}


def lines_of(path: Path) -> list:
    text = path.read_text("utf-8", errors="replace")
    return [line for line in text.splitlines() if line.strip() and not line.startswith("#")]


def by_line(paths: list, show: bool) -> None:
    """한 줄을 한 건으로 보고, 무엇이든 찾은 줄의 비율을 낸다."""
    cases = [line for path in paths for line in lines_of(path)]
    labels: Counter = Counter()
    flagged = []
    for line in cases:
        found = find(line)
        if found:
            flagged.append((line, found))
            labels.update(f.label for f in found)
    rate = 100 * len(flagged) / len(cases) if cases else 0
    print(f"{len(cases)}건 중 {len(flagged)}건에서 찾음 ({rate:.1f}%)")
    for label, n in labels.most_common():
        print(f"  {label} {n}")
    if show:
        for line, found in flagged:
            print(f"  [{', '.join(f.label for f in found)}] {line[:120]}")


def in_code(folder: Path, show: bool) -> None:
    """소스 코드 폴더에서 찾은 것을 종류별로 센다. 어느 것이 오탐인지는 사람이 보고 가려야 한다."""
    files = [p for p in sorted(folder.rglob("*")) if p.is_file() and p.suffix in CODE]
    labels: Counter = Counter()
    lines = size = 0
    started = time.perf_counter()
    for path in files:
        try:
            text = path.read_text("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        lines += text.count("\n")
        size += len(text)
        for f in find(text):
            labels[f.label] += 1
            if show:
                print(f"  [{f.label}] {path.relative_to(folder)}: {text[max(0, f.start - 30):f.end + 10]!r}")
    spent = time.perf_counter() - started
    print(f"파일 {len(files)}개, {lines:,}줄, {size / 1e6:.1f}MB를 {spent:.1f}초에 검사 ({size / 1e6 / spent:.1f}MB/초)")
    for label, n in labels.most_common():
        print(f"  {label} {n}")


def speed() -> None:
    """글의 길이별로 찾아서 가리는 데 걸리는 시간. 다섯 번 재서 가운데 값을 낸다."""
    ordinary = lines_of(ROOT / "tests" / "ordinary.txt")
    personal = ["연락처는 010-1234-5678입니다.", "메일은 kim@example.com으로 보내 주세요.", "주민등록번호 900101-1234568"]
    for size in (1_000, 10_000, 100_000, 1_000_000):
        parts, total, i = [], 0, 0
        while total < size:
            line = personal[i % 3] if i % 20 == 19 else ordinary[i % len(ordinary)]
            parts.append(line)
            total += len(line) + 1
            i += 1
        text = "\n".join(parts)[:size]
        times = []
        for _ in range(5):
            masker = Masker()
            started = time.perf_counter()
            masker.mask(text)
            times.append((time.perf_counter() - started) * 1000)
        print(f"  {size:>9,}자  {statistics.median(times):8.1f}ms  가린 것 {masker.total:,}건")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--lines", type=Path, nargs="+", metavar="FILE")
    p.add_argument("--code", type=Path, metavar="DIR")
    p.add_argument("--show", action="store_true")
    args = p.parse_args()
    if args.code:
        in_code(args.code, args.show)
        return 0
    by_line(args.lines or [ROOT / "tests" / "ordinary.txt"], args.show)
    if not args.lines:
        print("찾아서 가리는 시간 (Python)")
        speed()
    return 0


if __name__ == "__main__":
    sys.exit(main())
