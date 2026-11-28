"""Database schema, CRUD, and constraint tests."""

import sqlite3

from database.db import execute, query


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
    cols = "(username, password_hash, full_name, role)"
    sql = f"INSERT INTO users {cols} VALUES (?, ?, ?, ?)"
    user_id = execute(sql, ("2024-CS-01", "hash123", "Ali Khan", "student"))

    user = query("SELECT * FROM users WHERE id = ?", (user_id,), one=True)

    assert user is not None
    assert user["username"] == "2024-CS-01"
    assert user["full_name"] == "Ali Khan"
    assert user["role"] == "student"


def test_duplicate_username_prevented():
    """Verify unique constraint prevents duplicate usernames."""
    cols = "(username, password_hash, full_name, role)"
    sql = f"INSERT INTO users {cols} VALUES (?, ?, ?, ?)"
    execute(sql, ("2024-CS-01", "hash1", "Ali Khan", "student"))

    try:
        execute(sql, ("2024-CS-01", "hash2", "Duplicate User", "student"))
        assert False, "Duplicate username should raise IntegrityError"
    except sqlite3.IntegrityError:
        assert True


def test_foreign_key_constraint():
    """Verify foreign key blocks non-existent teacher_id on subjects."""
    sql = "INSERT INTO subjects (code, name, teacher_id) VALUES (?, ?, ?)"
    try:
        execute(sql, ("CS101", "Programming", 9999))
        assert False, "Non-existent teacher_id should violate foreign key"
    except sqlite3.IntegrityError:
        assert True


def test_duplicate_attendance_prevented():
    """Verify database blocks duplicate attendance on the same date."""
    u_cols = "(username, password_hash, full_name, role)"
    u_sql = f"INSERT INTO users {u_cols} VALUES (?, ?, ?, ?)"
    u_id = execute(u_sql, ("2024-CS-02", "hash", "Sara Ahmed", "student"))

    s_sql = "INSERT INTO subjects (code, name) VALUES (?, ?)"
    s_id = execute(s_sql, ("CS101", "OOP"))

    a_cols = "(student_id, subject_id, attendance_date, status)"
    a_sql = f"INSERT INTO attendance {a_cols} VALUES (?, ?, ?, ?)"
    execute(a_sql, (u_id, s_id, "2026-11-26", "present"))

    try:
        execute(a_sql, (u_id, s_id, "2026-11-26", "present"))
        assert False, "Duplicate attendance on same date should be blocked"
    except sqlite3.IntegrityError:
        assert True
