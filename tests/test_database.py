import sqlite3
from database.db import query, execute

def test_database_tables_creation():
    """Verify all 6 tables exist in the database."""
    tables = query("SELECT name FROM sqlite_master WHERE type='table'")
    names = [t["name"] for t in tables]
    
    assert "users" in names
    assert "subjects" in names
    assert "enrollments" in names
    assert "face_data" in names
    assert "attendance" in names
    assert "attendance_edit_log" in names

def test_insert_and_query_user():
    """Verify inserting and querying a user record."""
    user_id = execute(
        "INSERT INTO users (username, password_hash, full_name, role) VALUES (?, ?, ?, ?)",
        ("2024-CS-01", "hashed_pwd_123", "Ali Khan", "student")
    )
    
    user = query("SELECT * FROM users WHERE id = ?", (user_id,), one=True)
    
    assert user is not None
    assert user["username"] == "2024-CS-01"
    assert user["full_name"] == "Ali Khan"
    assert user["role"] == "student"

def test_duplicate_username_prevented():
    """Verify unique constraint prevents duplicate usernames / roll numbers."""
    execute(
        "INSERT INTO users (username, password_hash, full_name, role) VALUES (?, ?, ?, ?)",
        ("2024-CS-01", "hash1", "Ali Khan", "student")
    )
    
    try:
        execute(
            "INSERT INTO users (username, password_hash, full_name, role) VALUES (?, ?, ?, ?)",
            ("2024-CS-01", "hash2", "Duplicate User", "student")
        )
        assert False, "Duplicate username should raise IntegrityError"
    except sqlite3.IntegrityError:
        assert True

def test_foreign_key_constraint():
    """Verify foreign key blocks assigning a non-existent teacher to a subject."""
    try:
        execute(
            "INSERT INTO subjects (code, name, teacher_id) VALUES (?, ?, ?)",
            ("CS101", "Programming", 9999)  # 9999 does not exist in users table
        )
        assert False, "Non-existent teacher_id should violate foreign key"
    except sqlite3.IntegrityError:
        assert True

def test_duplicate_attendance_prevented():
    """Verify database blocks marking duplicate attendance for the same student, subject, and date."""
    u_id = execute("INSERT INTO users (username, password_hash, full_name, role) VALUES (?, ?, ?, ?)",
                   ("2024-CS-02", "hash", "Sara Ahmed", "student"))
    s_id = execute("INSERT INTO subjects (code, name) VALUES (?, ?)", ("CS101", "OOP"))
    
    execute("INSERT INTO attendance (student_id, subject_id, attendance_date, status) VALUES (?, ?, ?, ?)",
            (u_id, s_id, "2026-11-26", "present"))
    
    try:
        execute("INSERT INTO attendance (student_id, subject_id, attendance_date, status) VALUES (?, ?, ?, ?)",
                (u_id, s_id, "2026-11-26", "present"))
        assert False, "Duplicate attendance on the same date should be blocked"
    except sqlite3.IntegrityError:
        assert True