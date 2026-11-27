from datetime import datetime

from authentication.auth_service import create_user
from database.db import execute


def _login_as(client, user_id, role, full_name, username):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["role"] = role
        sess["full_name"] = full_name
        sess["username"] = username


def test_student_routes_require_login(client):
    """Guests accessing student routes are redirected to /login."""
    for path in ("/student/", "/student/history", "/student/mark-attendance"):
        res = client.get(path, follow_redirects=False)
        assert res.status_code == 302
        assert "/login" in res.headers["Location"]


def test_non_student_forbidden(client):
    """Teachers and admins cannot access student-only routes."""
    teacher_id = create_user("t_guard", "pass123", "Teacher Guard", "teacher")
    _login_as(client, teacher_id, "teacher", "Teacher Guard", "t_guard")

    res = client.get("/student/")
    assert res.status_code == 403


def test_teacher_placeholder_still_works(client):
    """Teacher placeholder remains functional while Member 3 is pending."""
    teacher_id = create_user("t_place", "pass123", "Teacher Place", "teacher")
    _login_as(client, teacher_id, "teacher", "Teacher Place", "t_place")

    res = client.get("/teacher/")
    assert res.status_code == 200
    assert b"Teacher Portal" in res.data
    assert b"Smart Attendance" in res.data


def test_student_dashboard_zero_classes_and_stats(client):
    """Dashboard handles 0-class subjects safely and flags < 75% attendance."""
    teacher_id = create_user("t_safa", "pass123", "Sir Ali", "teacher")
    student_id = create_user("2024-CS-10", "pass123", "Safa Naeem", "student")

    sub_zero = execute(
        "INSERT INTO subjects (code, name, teacher_id) VALUES (?, ?, ?)",
        ("CS100", "Intro to Computing", teacher_id),
    )
    sub_low = execute(
        "INSERT INTO subjects (code, name, teacher_id) VALUES (?, ?, ?)",
        ("CS201", "Data Structures", teacher_id),
    )
    sub_ok = execute(
        "INSERT INTO subjects (code, name, teacher_id) VALUES (?, ?, ?)",
        ("CS301", "Databases", teacher_id),
    )

    for sid in (sub_zero, sub_low, sub_ok):
        execute("INSERT INTO enrollments (student_id, subject_id) VALUES (?, ?)", (student_id, sid))

    # CS201: 2 present out of 4 classes = 50.0% (< 75% -> Low Warning)
    for i, status in enumerate(("present", "present", "absent", "absent"), start=1):
        execute(
            "INSERT INTO attendance (student_id, subject_id, attendance_date, attendance_time, status, marked_by) "
            "VALUES (?, ?, ?, '09:00:00', ?, 'face')",
            (student_id, sub_low, f"2026-11-0{i}", status),
        )

    # CS301: 3 present out of 4 classes = 75.0% (>= 75% -> On Track)
    for i, status in enumerate(("present", "present", "present", "absent"), start=1):
        execute(
            "INSERT INTO attendance (student_id, subject_id, attendance_date, attendance_time, status, marked_by) "
            "VALUES (?, ?, ?, '10:00:00', ?, 'manual')",
            (student_id, sub_ok, f"2026-11-1{i}", status),
        )

    _login_as(client, student_id, "student", "Safa Naeem", "2024-CS-10")
    res = client.get("/student/")
    assert res.status_code == 200
    assert b"Safa Naeem" in res.data
    assert b"2024-CS-10" in res.data
    assert b"Not Registered" in res.data
    assert b"No Classes" in res.data
    assert b"50.0%" in res.data
    assert b"75.0%" in res.data
    assert b"Low Attendance Warning" in res.data
    assert b"On Track" in res.data


def test_student_history_filters(client):
    """History page filters accurately by subject_id and status."""
    teacher_id = create_user("t_hist", "pass123", "Dr. Sara", "teacher")
    student_id = create_user("2024-CS-20", "pass123", "Hina", "student")

    sub1 = execute("INSERT INTO subjects (code, name, teacher_id) VALUES ('CS101', 'OOP', ?)", (teacher_id,))
    sub2 = execute("INSERT INTO subjects (code, name, teacher_id) VALUES ('CS102', 'OS', ?)", (teacher_id,))
    execute("INSERT INTO enrollments (student_id, subject_id) VALUES (?, ?)", (student_id, sub1))
    execute("INSERT INTO enrollments (student_id, subject_id) VALUES (?, ?)", (student_id, sub2))

    execute(
        "INSERT INTO attendance (student_id, subject_id, attendance_date, attendance_time, status, marked_by) "
        "VALUES (?, ?, '2026-11-20', '09:15:00', 'present', 'face')",
        (student_id, sub1),
    )
    execute(
        "INSERT INTO attendance (student_id, subject_id, attendance_date, attendance_time, status, marked_by) "
        "VALUES (?, ?, '2026-11-21', '11:00:00', 'absent', 'manual')",
        (student_id, sub2),
    )

    _login_as(client, student_id, "student", "Hina", "2024-CS-20")

    res_all = client.get("/student/history")
    assert res_all.status_code == 200
    assert b"CS101" in res_all.data and b"CS102" in res_all.data

    res_filtered = client.get(f"/student/history?subject_id={sub1}&status=present")
    assert res_filtered.status_code == 200
    assert b"2026-11-20" in res_filtered.data
    assert b"2026-11-21" not in res_filtered.data


def test_student_mark_attendance_page(client):
    """Subject selection page links to /face/attendance?subject_id=<id> and detects today's mark."""
    teacher_id = create_user("t_mark", "pass123", "Prof. Bilal", "teacher")
    student_id = create_user("2024-CS-30", "pass123", "Zain", "student")
    execute("INSERT INTO face_data (student_id, image_path) VALUES (?, 'static/faces/30.jpg')", (student_id,))

    sub_id = execute("INSERT INTO subjects (code, name, teacher_id) VALUES ('CS401', 'AI', ?)", (teacher_id,))
    execute("INSERT INTO enrollments (student_id, subject_id) VALUES (?, ?)", (student_id, sub_id))

    today = datetime.now().strftime("%Y-%m-%d")
    execute(
        "INSERT INTO attendance (student_id, subject_id, attendance_date, attendance_time, status, marked_by) "
        "VALUES (?, ?, ?, '08:30:00', 'present', 'face')",
        (student_id, sub_id, today),
    )

    _login_as(client, student_id, "student", "Zain", "2024-CS-30")
    res = client.get("/student/mark-attendance")
    assert res.status_code == 200
    assert f"/face/attendance?subject_id={sub_id}".encode() in res.data
    assert b"Marked Today" in res.data


def test_admin_users_page_keeps_role_variable(client):
    """Base navbar must not shadow the `role` context variable in Admin user pages."""
    admin_id = create_user("admin_nav", "pass123", "Admin Nav", "admin")
    _login_as(client, admin_id, "admin", "Admin Nav", "admin_nav")

    res = client.get("/admin/users/student")
    assert res.status_code == 200
    assert b"/admin/users/student/add" in res.data
    assert b"/admin/users/admin/add" not in res.data

