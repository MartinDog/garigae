"""Claude Code 플러그인에서 pip 설치 없이 garigae를 실행한다."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from garigae.cli import main  # noqa: E402

sys.exit(main())
