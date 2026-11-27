"""Test cases for Member 3 Teacher Portal, Audit Log, and Excel Export."""

from datetime import date
from io import BytesIO

from openpyxl import load_workbook

from authentication.auth_service import create_user
from database.db import execute, query


def _login_as(client, user_id, role, full_name, username):
    """Populate Flask session as the specified user."""
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["role"] = role
        sess["full_name"] = full_name
        sess["username"] = username


def _seed_subject_with_students():
    """Create a teacher, a subject, and two enrolled students."""
    t_id = create_user("t_m3", "pass123", "Prof. Ayesha", "teacher")
    s1_id = create_user("2024-CS-01", "pass123", "Ali Raza", "student")
    s2_id = create_user("2024-CS-02", "pass123", "Sara Ahmed", "student")

    sub_sql = "INSERT INTO subjects (code, name, teacher_id) VALUES (?, ?, ?)"
    sub_id = execute(sub_sql, ("CS101", "Data Structures", t_id))

    enr_sql = "INSERT INTO enrollments (student_id, subject_id) VALUES (?, ?)"
    execute(enr_sql, (s1_id, sub_id))
    execute(enr_sql, (s2_id, sub_id))
    return t_id, sub_id, s1_id, s2_id


def test_teacher_routes_require_login(client):
    """Guests accessing teacher routes are redirected to /login."""
    paths = (
        "/teacher/",
        "/teacher/attendance",
        "/teacher/audit-log",
        "/teacher/export?subject_id=1",
    )
    for path in paths:
        res = client.get(path, follow_redirects=False)
        assert res.status_code == 302
        assert "/login" in res.headers["Location"]


def test_non_teacher_forbidden(client):
    """Students cannot access teacher-only routes."""
    stu_id = create_user("2024-CS-99", "pass123", "Stu Guard", "student")
    _login_as(client, stu_id, "student", "Stu Guard", "2024-CS-99")
    res = client.get("/teacher/")
    assert res.status_code == 403


def test_teacher_dashboard_shows_only_owned_subjects(client):
    """Dashboard lists only subjects assigned to the logged-in teacher."""
    t1_id, _, _, _ = _seed_subject_with_students()
    t2_id = create_user("t_other", "pass123", "Other Teacher", "teacher")
    sql = "INSERT INTO subjects (code, name, teacher_id) VALUES (?, ?, ?)"
    execute(sql, ("CS999", "Secret Course", t2_id))

    _login_as(client, t1_id, "teacher", "Prof. Ayesha", "t_m3")
    res = client.get("/teacher/")
    assert res.status_code == 200
    assert b"CS101" in res.data
    assert b"Data Structures" in res.data
    assert b"CS999" not in res.data


def test_teacher_attendance_view_and_ownership_guard(client):
    """Attendance view lists enrolled students and blocks unowned."""
    t1_id, sub_id, s1_id, _ = _seed_subject_with_students()
    t2_id = create_user("t_other2", "pass123", "Teacher Two", "teacher")
    sql = "INSERT INTO subjects (code, name, teacher_id) VALUES (?, ?, ?)"
    other_sub = execute(sql, ("CS888", "Other Course", t2_id))

    today_str = date.today().isoformat()
    att_sql = """
        INSERT INTO attendance (
            student_id, subject_id, attendance_date, status, marked_by
        )
        VALUES (?, ?, ?, 'present', 'face')
    """
    execute(att_sql, (s1_id, sub_id, today_str))

    _login_as(client, t1_id, "teacher", "Prof. Ayesha", "t_m3")
    res = client.get(f"/teacher/attendance/{sub_id}?date={today_str}")
    assert res.status_code == 200
    assert b"Ali Raza" in res.data
    assert b"Sara Ahmed" in res.data
    assert b"Not Marked" in res.data

    url = f"/teacher/attendance/{other_sub}"
    blocked = client.get(url, follow_redirects=True)
    assert blocked.status_code == 200
    assert b"not assigned to you" in blocked.data


def test_manual_mark_edit_and_audit_log(client):
    """Manual mark/edit updates attendance and records audit history."""
    t_id, sub_id, _, s2_id = _seed_subject_with_students()
    today_str = date.today().isoformat()
    _login_as(client, t_id, "teacher", "Prof. Ayesha", "t_m3")

    client.post(
        "/teacher/attendance/mark",
        data={
            "subject_id": sub_id,
            "student_id": s2_id,
            "attendance_date": today_str,
            "status": "present",
            "reason": "Camera offline",
        },
        follow_redirects=True,
    )

    client.post(
        "/teacher/attendance/mark",
        data={
            "subject_id": sub_id,
            "student_id": s2_id,
            "attendance_date": today_str,
            "status": "absent",
            "reason": "Marked wrong student",
        },
        follow_redirects=True,
    )

    cond = "student_id = ? AND subject_id = ?"
    rows = query(f"SELECT * FROM attendance WHERE {cond}", (s2_id, sub_id))
    assert len(rows) == 1
    assert rows[0]["status"] == "absent"
    assert rows[0]["marked_by"] == "manual"

    logs = query(
        "SELECT * FROM attendance_edit_log WHERE attendance_id = ?",
        (rows[0]["id"],),
    )
    assert len(logs) == 2
    assert logs[0]["old_status"] == "not_marked"
    assert logs[1]["old_status"] == "present"
    assert logs[1]["new_status"] == "absent"

    audit_res = client.get(f"/teacher/audit-log?subject_id={sub_id}")
    assert audit_res.status_code == 200
    assert b"Marked wrong student" in audit_res.data


def test_manual_mark_validation_and_guards(client):
    """Blank reasons and unenrolled students are rejected."""
    t_id, sub_id, _, s2_id = _seed_subject_with_students()
    extra_stu = create_user("2024-CS-77", "pass123", "Unenrolled", "student")
    today_str = date.today().isoformat()
    _login_as(client, t_id, "teacher", "Prof. Ayesha", "t_m3")

    res_blank = client.post(
        "/teacher/attendance/mark",
        data={
            "subject_id": sub_id,
            "student_id": s2_id,
            "attendance_date": today_str,
            "status": "present",
            "reason": "   ",
        },
        follow_redirects=True,
    )
    assert b"Reason is required" in res_blank.data

    res_unenrolled = client.post(
        "/teacher/attendance/mark",
        data={
            "subject_id": sub_id,
            "student_id": extra_stu,
            "attendance_date": today_str,
            "status": "present",
            "reason": "Testing guard",
        },
        follow_redirects=True,
    )
    assert b"not enrolled" in res_unenrolled.data


def test_excel_export_single_day_and_range(client):
    """Excel export streams valid .xlsx workbooks for day and range."""
    t_id, sub_id, s1_id, _ = _seed_subject_with_students()
    today_str = date.today().isoformat()
    att_sql = """
        INSERT INTO attendance (
            student_id, subject_id, attendance_date, status, marked_by
        )
        VALUES (?, ?, ?, 'present', 'face')
    """
    execute(att_sql, (s1_id, sub_id, today_str))

    _login_as(client, t_id, "teacher", "Prof. Ayesha", "t_m3")
    url = f"/teacher/export?subject_id={sub_id}&date={today_str}"
    res = client.get(url)
    assert res.status_code == 200
    assert "spreadsheetml.sheet" in res.content_type

    ws = load_workbook(BytesIO(res.data)).active
    values = [
        ws.cell(row=r, column=c).value
        for r in range(1, ws.max_row + 1)
        for c in range(1, ws.max_column + 1)
    ]
    assert "Ali Raza" in values
    assert "Sara Ahmed" in values

    base = f"/teacher/export?subject_id={sub_id}"
    range_url = f"{base}&start_date={today_str}&end_date={today_str}"
    range_res = client.get(range_url)
    assert range_res.status_code == 200
