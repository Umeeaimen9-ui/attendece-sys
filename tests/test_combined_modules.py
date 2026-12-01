"""Combined end-to-end integration tests spanning all 4 project modules."""

import base64
from datetime import date
from io import BytesIO
from unittest.mock import patch

import cv2
import numpy as np
from openpyxl import load_workbook

from authentication.auth_service import create_user
from database.db import query


def _dummy_base64_image():
    """Return a valid base64-encoded JPEG data URL for face API calls."""
    img = np.zeros((100, 100, 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    encoded = base64.b64encode(buf.tobytes()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _login(client, username, password):
    """Log in through Member 1's /login route and follow redirect."""
    return client.post(
        "/login",
        data={"username": username, "password": password},
        follow_redirects=True,
    )


def test_end_to_end_all_four_modules_workflow(client):
    """Exercise Member 1 -> Member 2 -> Member 3 -> Member 4 in one integrated flow."""
    # 1. Database & Auth (Member 1): verify tables exist & seed users
    tables = {
        row["name"]
        for row in query("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {
        "users",
        "subjects",
        "enrollments",
        "face_data",
        "attendance",
        "attendance_edit_log",
    }.issubset(tables)

    create_user("admin_e2e", "admin123", "System Admin", "admin")
    teacher_id = create_user("teacher_e2e", "teach123", "Prof. Ayesha", "teacher")
    stu1_id = create_user("2024-CS-101", "pass123", "Ali Raza", "student")
    stu2_id = create_user("2024-CS-102", "pass123", "Safa Naeem", "student")

    # 2. Admin Panel (Member 1): create subject & enroll both students
    admin_res = _login(client, "admin_e2e", "admin123")
    assert admin_res.status_code == 200
    assert b"System Overview" in admin_res.data

    client.post(
        "/admin/subjects/add",
        data={"code": "CS501", "name": "Software Engineering", "teacher_id": teacher_id},
        follow_redirects=True,
    )
    subject = query("SELECT * FROM subjects WHERE code = 'CS501'", one=True)
    assert subject is not None
    sub_id = subject["id"]

    client.post(
        f"/admin/subjects/{sub_id}/enroll",
        data={"student_ids": [str(stu1_id), str(stu2_id)]},
        follow_redirects=True,
    )

    # 3. Face Module (Member 2): register Student 1 face & mark attendance by face
    with (
        patch("face_module.face_routes.extract_single_face_encoding") as mock_extract,
        patch("face_module.face_routes.save_student_face_image") as mock_save,
    ):
        mock_extract.return_value = (np.ones(128, dtype=np.float32).tobytes(), None)
        mock_save.return_value = f"faces/student_{stu1_id}.jpg"
        reg_res = client.post(
            "/face/api/register",
            json={"student_id": stu1_id, "image": _dummy_base64_image()},
        )
        assert reg_res.status_code == 200
        assert reg_res.get_json()["success"] is True

    client.get("/logout")
    _login(client, "2024-CS-101", "pass123")

    with patch("face_module.face_routes.match_face_in_frame") as mock_match:
        mock_match.return_value = {
            "found": True,
            "matched": True,
            "student_id": stu1_id,
            "username": "2024-CS-101",
            "full_name": "Ali Raza",
            "confidence": 94.5,
            "box": {"top": 10, "right": 60, "bottom": 60, "left": 10},
        }
        rec_res = client.post(
            "/face/api/recognize",
            json={"subject_id": sub_id, "image": _dummy_base64_image()},
        )
        assert rec_res.status_code == 200
        assert rec_res.get_json()["status"] == "marked"

    # 4. Teacher Portal & Excel Export (Member 3): mark Student 2 absent & export .xlsx
    client.get("/logout")
    teacher_res = _login(client, "teacher_e2e", "teach123")
    assert teacher_res.status_code == 200
    assert b"CS501" in teacher_res.data

    today_str = date.today().isoformat()
    client.post(
        "/teacher/attendance/mark",
        data={
            "subject_id": sub_id,
            "student_id": stu2_id,
            "attendance_date": today_str,
            "status": "absent",
            "reason": "Absent in lecture",
        },
        follow_redirects=True,
    )

    export_res = client.get(f"/teacher/export?subject_id={sub_id}&date={today_str}")
    assert export_res.status_code == 200
    ws = load_workbook(BytesIO(export_res.data)).active
    sheet_values = [
        ws.cell(row=r, column=c).value
        for r in range(1, ws.max_row + 1)
        for c in range(1, ws.max_column + 1)
    ]
    assert "Ali Raza" in sheet_values
    assert "Safa Naeem" in sheet_values

    # 5. Student Portal (Member 4): verify dashboard, history, and mark-attendance
    client.get("/logout")
    stu1_dash = _login(client, "2024-CS-101", "pass123")
    assert stu1_dash.status_code == 200
    assert b"Registered" in stu1_dash.data
    assert b"100.0%" in stu1_dash.data
    assert b"On Track" in stu1_dash.data

    stu1_hist = client.get(f"/student/history?subject_id={sub_id}&status=present")
    assert stu1_hist.status_code == 200
    assert b"Face Recognition" in stu1_hist.data

    stu1_mark = client.get("/student/mark-attendance")
    assert stu1_mark.status_code == 200
    assert b"Marked Today" in stu1_mark.data
    assert f"/face/attendance?subject_id={sub_id}".encode() in stu1_mark.data

    client.get("/logout")
    stu2_dash = _login(client, "2024-CS-102", "pass123")
    assert stu2_dash.status_code == 200
    assert b"Not Registered" in stu2_dash.data
    assert b"0.0%" in stu2_dash.data
    assert b"Low Attendance Warning" in stu2_dash.data

    stu2_hist = client.get("/student/history?status=absent")
    assert stu2_hist.status_code == 200
    assert b"Manual" in stu2_hist.data
    assert b"CS501" in stu2_hist.data


def test_cross_module_teacher_edit_updates_student_dashboard(client):
    """Teacher manual edit in Member 3 immediately updates Member 4 student stats."""
    create_user("admin_sync", "admin123", "Admin Sync", "admin")
    teacher_id = create_user("teach_sync", "teach123", "Dr. Kamran", "teacher")
    stu_id = create_user("2024-CS-200", "pass123", "Zara Khan", "student")

    _login(client, "admin_sync", "admin123")
    client.post(
        "/admin/subjects/add",
        data={"code": "CS601", "name": "Operating Systems", "teacher_id": teacher_id},
        follow_redirects=True,
    )
    sub_id = query("SELECT id FROM subjects WHERE code = 'CS601'", one=True)["id"]
    client.post(
        f"/admin/subjects/{sub_id}/enroll",
        data={"student_ids": [str(stu_id)]},
        follow_redirects=True,
    )
    client.get("/logout")

    today_str = date.today().isoformat()
    _login(client, "teach_sync", "teach123")
    client.post(
        "/teacher/attendance/mark",
        data={
            "subject_id": sub_id,
            "student_id": stu_id,
            "attendance_date": today_str,
            "status": "absent",
            "reason": "Initial mark",
        },
        follow_redirects=True,
    )
    client.get("/logout")

    _login(client, "2024-CS-200", "pass123")
    res_low = client.get("/student/")
    assert b"0.0%" in res_low.data
    assert b"Low Attendance Warning" in res_low.data
    client.get("/logout")

    _login(client, "teach_sync", "teach123")
    client.post(
        "/teacher/attendance/mark",
        data={
            "subject_id": sub_id,
            "student_id": stu_id,
            "attendance_date": today_str,
            "status": "present",
            "reason": "Student was present late",
        },
        follow_redirects=True,
    )
    client.get("/logout")

    _login(client, "2024-CS-200", "pass123")
    res_ok = client.get("/student/")
    assert b"100.0%" in res_ok.data
    assert b"On Track" in res_ok.data
    assert b"Low Attendance Warning" not in res_ok.data


def test_all_modules_role_access_and_navbar_integration(client):
    """Verify role guards and unified navbar rendering across all module portals."""
    create_user("admin_nav2", "pass123", "Admin User", "admin")
    create_user("teach_nav2", "pass123", "Teacher User", "teacher")
    create_user("stu_nav2", "pass123", "Student User", "student")

    # Guest access redirects to /login across protected portals
    for protected in ("/admin/", "/teacher/", "/student/", "/face/register", "/face/attendance"):
        res = client.get(protected, follow_redirects=False)
        assert res.status_code == 302
        assert "/login" in res.headers["Location"]

    # Student role boundaries & navbar
    _login(client, "stu_nav2", "pass123")
    assert client.get("/admin/").status_code == 403
    assert client.get("/teacher/").status_code == 403
    assert client.get("/face/register").status_code == 403
    stu_page = client.get("/student/")
    assert stu_page.status_code == 200
    assert b"Smart Attendance" in stu_page.data
    assert b"Logout" in stu_page.data
    assert client.get("/face/attendance").status_code == 200
    client.get("/logout")

    # Teacher role boundaries & navbar
    _login(client, "teach_nav2", "pass123")
    assert client.get("/admin/").status_code == 403
    assert client.get("/student/").status_code == 403
    teach_page = client.get("/teacher/")
    assert teach_page.status_code == 200
    assert b"Smart Attendance" in teach_page.data
    assert client.get("/face/register").status_code == 200
    client.get("/logout")

    # Admin role boundaries & navbar
    _login(client, "admin_nav2", "pass123")
    assert client.get("/teacher/").status_code == 403
    assert client.get("/student/").status_code == 403
    admin_page = client.get("/admin/")
    assert admin_page.status_code == 200
    assert b"Smart Attendance" in admin_page.data
    assert client.get("/face/register").status_code == 200
