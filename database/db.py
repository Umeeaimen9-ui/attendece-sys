import sqlite3
from pathlib import Path

# Database file will reside in this database/ folder as attendance.db
DB_PATH = Path(__file__).resolve().parent / "attendance.db"

# Complete unified schema agreed upon for all 4 team members
SCHEMA = """
-- Member 1 (Auth & Users): System-wide users table
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,      -- Roll number for students, username for teacher/admin
    password_hash TEXT NOT NULL,
    full_name     TEXT NOT NULL,
    email         TEXT,
    role          TEXT NOT NULL CHECK (role IN ('admin', 'teacher', 'student')),
    is_active     INTEGER NOT NULL DEFAULT 1, -- 1 = active, 0 = deactivated
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Member 1 (Auth): One-time password reset tokens (only the SHA-256 hash is stored)
CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    token_hash  TEXT NOT NULL UNIQUE,
    expires_at  TEXT NOT NULL,               -- UTC, format: 'YYYY-MM-DD HH:MM:SS'
    used        INTEGER NOT NULL DEFAULT 0,  -- 1 once the token has been consumed
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Member 1 (Admin): Subjects managed by Admin, taught by Teachers
CREATE TABLE IF NOT EXISTS subjects (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    code       TEXT NOT NULL UNIQUE,          -- e.g., CS101
    name       TEXT NOT NULL,                 -- e.g., Data Structures
    teacher_id INTEGER REFERENCES users(id)   -- Teacher assigned to this subject
);

-- Member 1 (Admin): Enrolls students into subjects
CREATE TABLE IF NOT EXISTS enrollments (
    student_id INTEGER NOT NULL REFERENCES users(id),
    subject_id INTEGER NOT NULL REFERENCES subjects(id),
    PRIMARY KEY (student_id, subject_id)
);

-- Member 2 (Face Recognition): Stores facial embeddings registered for each student
CREATE TABLE IF NOT EXISTS face_data (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id    INTEGER NOT NULL UNIQUE REFERENCES users(id),
    encoding      BLOB,                      -- Pickled/binary numpy array of face encodings
    image_path    TEXT,                      -- Optional file path to captured student photo
    registered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Member 3 (Attendance Records): Recorded attendance per subject & date
CREATE TABLE IF NOT EXISTS attendance (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id      INTEGER NOT NULL REFERENCES users(id),
    subject_id      INTEGER NOT NULL REFERENCES subjects(id),
    attendance_date TEXT NOT NULL,           -- Format: 'YYYY-MM-DD'
    attendance_time TEXT,                    -- Format: 'HH:MM:SS'
    status          TEXT NOT NULL DEFAULT 'present'
                    CHECK (status IN ('present', 'absent')),
    marked_by       TEXT NOT NULL DEFAULT 'face',   -- 'face' or 'manual'
    UNIQUE (student_id, subject_id, attendance_date) -- Prevents duplicate attendance marking
);

-- Member 3 (Audit Log): Track manual edits by teachers or admins
CREATE TABLE IF NOT EXISTS attendance_edit_log (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    attendance_id INTEGER NOT NULL REFERENCES attendance(id),
    edited_by     INTEGER NOT NULL REFERENCES users(id),
    old_status    TEXT,
    new_status    TEXT,
    reason        TEXT,
    edited_at     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db():
    """Connects to SQLite database, enables dictionary-like row access and foreign keys."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row            # Access columns by name: row["username"]
    conn.execute("PRAGMA foreign_keys = ON")  # Enforce foreign key constraints
    return conn


def init_db():
    """Executes schema to create tables if they do not exist yet."""
    conn = get_db()
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


def query(sql, params=(), one=False):
    """
    SELECT helper for the entire team.
    - query("SELECT * FROM users") -> list of rows
    - query("SELECT * FROM users WHERE id = ?", (1,), one=True) -> single row or None
    """
    conn = get_db()
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    if one:
        return rows[0] if rows else None
    return rows


def execute(sql, params=()):
    """
    INSERT / UPDATE / DELETE helper for the entire team.
    Returns the newly inserted row's ID or lastrowid.
    """
    conn = get_db()
    try:
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()
