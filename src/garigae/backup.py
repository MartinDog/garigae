"""관리 서버의 백업과 복구. 내역, 접속 기록, 설정을 압축 파일 하나로 만든다.

백업에는 일부를 가린 내역과 비밀번호의 해시, 보고 주소, 인증서의 개인키가 들어 있다.
암호화하지 않으므로 소유자만 읽을 수 있게 만들고, 보관할 곳은 관리자가 정한다.
"""

import argparse
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from . import config

DATABASE = "reports.db"
SETTINGS = "server.json"
EXTRA = ("tls.crt", "tls.key")
NAME = re.compile(r"garigae-backup-(\d{8}-\d{6})\.zip\Z")
EVERY = 24 * 3600
KEEP = 7


def files(folder: Path) -> List[Path]:
    """우리가 만든 백업 파일을 오래된 것부터 돌려준다."""
    try:
        return sorted((p for p in folder.iterdir() if NAME.match(p.name)), key=lambda p: p.name)
    except OSError:
        return []


def made_at(file: Path) -> float:
    return datetime.strptime(NAME.match(file.name).group(1), "%Y%m%d-%H%M%S").timestamp()


def create(directory: Path, store, folder: Path, keep: int, now: Optional[float] = None) -> Path:
    """백업을 만들고, keep개보다 오래된 백업을 지운다."""
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromtimestamp(time.time() if now is None else now).strftime("%Y%m%d-%H%M%S")
    target = folder / f"garigae-backup-{stamp}.zip"
    part = target.with_suffix(".part")
    with tempfile.TemporaryDirectory(dir=str(directory)) as temp:
        copy = Path(temp) / DATABASE
        store.copy_to(copy)
        try:
            fd = os.open(str(part), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f, zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
                z.write(copy, DATABASE)
                for name in (SETTINGS, *EXTRA):
                    if (directory / name).exists():
                        z.write(directory / name, name)
            os.replace(part, target)  # 만들다 만 파일이 백업으로 남지 않게 한다.
        finally:
            if part.exists():
                part.unlink()
    for old in files(folder)[:-max(keep, 1)]:
        old.unlink()
    return target


def restore(directory: Path, file: Path) -> Path:
    """백업으로 되돌린다. 지금 있던 파일은 지우지 않고 따로 옮겨 둔 폴더를 돌려준다."""
    try:
        with zipfile.ZipFile(file) as z:
            names = set(z.namelist())
            if not {DATABASE, SETTINGS} <= names or names - {DATABASE, SETTINGS, *EXTRA}:
                raise ValueError("garigae의 백업 파일이 아닙니다.")
            contents = {name: z.read(name) for name in names}
        if not isinstance(json.loads(contents[SETTINGS].decode("utf-8")), dict):
            raise ValueError("백업 안의 설정이 올바르지 않습니다.")
    except zipfile.BadZipFile as e:
        raise ValueError(f"백업 파일이 손상되었습니다. ({e})") from e
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(directory)) as temp:
        for name, data in contents.items():
            fd = os.open(str(Path(temp) / name), os.O_WRONLY | os.O_CREAT, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
        db = sqlite3.connect(str(Path(temp) / DATABASE))
        try:
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("백업 안의 내역이 손상되었습니다.")
        except sqlite3.DatabaseError as e:
            raise ValueError(f"백업 안의 내역이 손상되었습니다. ({e})") from e
        finally:
            db.close()
        # 확인을 모두 마친 뒤에 바꾼다.
        aside = directory / datetime.now().strftime("before-restore-%Y%m%d-%H%M%S")
        aside.mkdir()
        for name in (DATABASE, DATABASE + "-journal", SETTINGS, *EXTRA):
            if (directory / name).exists():
                os.replace(directory / name, aside / name)
        for name in contents:
            os.replace(Path(temp) / name, directory / name)
    return aside


def main(argv: List[str]) -> int:
    from . import server

    p = argparse.ArgumentParser(
        prog="garigae backup",
        description="관리 서버의 내역, 접속 기록, 설정을 백업하거나 되돌립니다. "
        "관리 서버는 하루에 한 번 스스로 백업합니다.",
    )
    p.add_argument("--to", type=Path, metavar="DIR", help="백업을 둘 폴더를 바꿈. 다른 디스크를 권합니다")
    p.add_argument("--restore", type=Path, metavar="FILE", help="이 백업으로 되돌림. 서버를 끈 뒤에 씀")
    p.add_argument("--data", type=Path, default=None, metavar="DIR", help="관리 서버의 저장 폴더")
    args = p.parse_args(argv)
    directory = args.data or config.path().parent

    if args.restore:
        if server.control(directory):
            print("관리 서버가 실행 중입니다. garigae serve --stop으로 끈 뒤에 다시 하세요.", file=sys.stderr)
            return 1
        aside = restore(directory, args.restore)
        store = server.Store(directory / DATABASE, keep_days=0, audit_days=0)
        try:
            store.log("(서버)", "", "restore", args.restore.name)
        finally:
            store.close()
        print("백업으로 되돌렸습니다. 서버를 다시 실행하세요.")
        print(f"  되돌리기 전의 파일  {aside}")
        address = server.load_settings(directory).get("address")
        if isinstance(address, str):
            # 직원 PC의 확장에는 백업한 PC의 주소가 들어 있다.
            print(f"  다른 PC로 옮겼으면 공유기의 설정에서 이 PC의 주소를 {address}(으)로 고정하세요.")
            print("  주소가 다르면 직원 PC의 확장 프로그램이 보고하지 못하고, 현황판의 종이 알려 줍니다.")
        return 0

    folder = str(args.to.expanduser().resolve()) if args.to else None
    result = server.control(directory, "backup", timeout=120, folder=folder)
    if result is None:
        if not (directory / DATABASE).exists():
            print(f"백업할 것이 없습니다. 저장 폴더를 확인하세요: {directory}", file=sys.stderr)
            return 1
        store = server.Store(directory / DATABASE, keep_days=0, audit_days=0)
        try:
            app = server.App(directory, server.load_settings(directory), store)
            result = app.backup("(명령)", folder)
        finally:
            store.close()
    if result.get("error"):
        print(result["error"], file=sys.stderr)
        return 1
    print(f"백업했습니다: {result['file']}")
    return 0
