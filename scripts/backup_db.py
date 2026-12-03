import sqlite3
from datetime import datetime
from pathlib import Path

DB_FILE = Path("database/attendance.db")
BACKUP_DIR = Path("backups")


def backup_database():
    if not DB_FILE.exists():
        print("No database file found at:", DB_FILE)
        return
    BACKUP_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = BACKUP_DIR / f"attendance_backup_{stamp}.db"

    src = sqlite3.connect(DB_FILE)
    dst = sqlite3.connect(target)
    with dst:
        src.backup(dst)
    dst.close()
    src.close()

    status = sqlite3.connect(target).execute("PRAGMA integrity_check;").fetchone()[0]
    print(f"Backup created: {target} | Integrity Check: {status}")


if __name__ == "__main__":
    backup_database()