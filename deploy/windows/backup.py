"""Copies the database and every image to the backup folder. Safe while the site is running.

Keeps the last 14 daily databases. Images never change once stored, so only new ones are copied.
"""
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
KEEP = 14


def main() -> int:
    from dotenv import dotenv_values

    conf = dotenv_values(BASE / "config.env", encoding="utf-8")
    data = Path(conf.get("DATA_DIR") or BASE / "data")
    to = Path(conf.get("BACKUP_DIR") or BASE / "backups")
    source = data / "aistockbazar3.db"
    if not source.is_file():
        print(f"No database at {source}")
        return 1
    (to / "database").mkdir(parents=True, exist_ok=True)

    # Images first: then every image in the saved database is also in the backup, apart from
    # any uploaded while this runs, which the second pass picks up.
    def images() -> int:
        n = 0
        for f in (data / "media").rglob("*"):
            target = to / "media" / f.relative_to(data / "media")
            if f.is_file() and (not target.exists() or target.stat().st_size != f.stat().st_size):
                target.parent.mkdir(parents=True, exist_ok=True)
                part = target.with_name(target.name + ".part")
                shutil.copy2(f, part)
                os.replace(part, target)
                n += 1
        return n

    copied = images()
    final = to / "database" / f"aistockbazar3-{time.strftime('%Y-%m-%d-%H%M%S')}.db"
    part = final.with_suffix(".part")
    src, dst = sqlite3.connect(source), sqlite3.connect(part)
    try:
        src.backup(dst)
        sound = dst.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        src.close()
        dst.close()
    if sound != "ok":
        print(f"The copied database is damaged: {sound}")
        return 1
    os.replace(part, final)
    copied += images()
    for old in sorted((to / "database").glob("aistockbazar3-*.db"))[:-KEEP]:
        old.unlink()
    print(f"Saved {final.name} and {copied} new image files to {to}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
