import shutil
import sqlite3
import sys
from pathlib import Path

DB_FILE = Path("database/attendance.db")


def restore_database(backup_path):
    src = Path(backup_path)
    if not src.exists():
        print("Backup file not found:", src)
        sys.exit(1)

    status = sqlite3.connect(src).execute("PRAGMA integrity_check;").fetchone()[0]
    if status != "ok":
        print("Restore aborted! Backup corrupted:", status)
        sys.exit(1)

    DB_FILE.parent.mkdir(exist_ok=True)
    shutil.copy2(src, DB_FILE)
    print(f"Database restored from {src} -> {DB_FILE}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python scripts/restore_db.py backups/<backup_file>.db")
        sys.exit(1)
    restore_database(sys.argv[1])