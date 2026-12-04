"""Unified single-file test suite covering all 4 modules and end-to-end integration."""

import base64
import io
import os
import sqlite3
import tempfile
import unittest
from datetime import date, datetime
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
from openpyxl import load_workbook

import database.db as db_module
from authentication.auth_service import (
    authenticate,
    create_user,
    get_user_by_id,
    get_user_by_username,
)
from database.db import execute, query
from face_module import face_utils
from main import create_app


# ==============================================================================
# Shared Helpers
# ==============================================================================

def _login_as(client, user_id, role, full_name, username):
    """Populate Flask session as the specified user."""
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["role"] = role
        sess["full_name"] = full_name
        sess["username"] = username


def _login_via_route(client, username, password):
    """Log in through /login and follow redirect."""
    return client.post(
        "/login",
        data={"username": username, "password": password},
        follow_redirects=True,
    )


def _seed_subject_with_students():
    """Create a teacher, a subject, and two enrolled students."""
    t_id = create_user("t_m3", "Pass@123", "Prof. Ayesha", "teacher")
    s1_id = create_user("2024-CS-01", "Pass@123", "Ali Raza", "student")
    s2_id = create_user("2024-CS-02", "Pass@123", "Sara Ahmed", "student")

    sub_sql = "INSERT INTO subjects (code, name, teacher_id) VALUES (?, ?, ?)"
    sub_id = execute(sub_sql, ("CS101", "Data Structures", t_id))

    enr_sql = "INSERT INTO enrollments (student_id, subject_id) VALUES (?, ?)"
    execute(enr_sql, (s1_id, sub_id))
    execute(enr_sql, (s2_id, sub_id))
    return t_id, sub_id, s1_id, s2_id


def _make_dummy_bgr_image():
    """Create a small valid BGR image for testing."""
    return np.zeros((120, 120, 3), dtype=np.uint8)


def _make_jpeg_bytes():
    """Encode a dummy image into valid JPEG bytes."""
    ok, buf = cv2.imencode(".jpg", _make_dummy_bgr_image())
    assert ok
    return buf.tobytes()


def _make_base64_data_url():
    """Encode a dummy image as a browser canvas base64 data URL."""
    encoded = base64.b64encode(_make_jpeg_bytes()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _mock_face_row(x=10, y=10, w=50, h=50):
    """Build a 15-element YuNet detection row [x, y, w, h, landmarks..., score]."""
    row = np.zeros(15, dtype=np.float32)
    row[0], row[1], row[2], row[3], row[14] = x, y, w, h, 0.99
    return row


# ==============================================================================
# 1. Member 1 — Database Schema, CRUD & Constraints
# ==============================================================================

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


# ==============================================================================
# 2. Member 1 — Authentication & Session Routes
# ==============================================================================

def test_create_user_hashes_password():
    """Verify password is encrypted and not stored in plain text."""
    create_user("student_test", "Secret@123", "Test Student", "student")
    user = get_user_by_username("student_test")

    assert user is not None
    assert user["password_hash"] != "Secret@123"
    assert len(user["password_hash"]) > 20


def test_create_user_invalid_role():
    """Verify only valid roles ('admin', 'teacher', 'student') are accepted."""
    try:
        create_user("bad_role", "Pass@1234", "Bad Role", "hacker")
        assert False, "Should raise ValueError for invalid role"
    except ValueError as e:
        assert "Invalid role" in str(e)


def test_create_user_short_password():
    """Verify passwords shorter than 8 characters are rejected."""
    try:
        create_user("short_user", "123", "Short Pass", "student")
        assert False, "Should raise ValueError for short password"
    except ValueError as e:
        assert "at least 8 characters" in str(e)


def test_authenticate_success():
    """Verify authenticate returns the user dict on correct credentials."""
    create_user("teacher_ali", "Pass@1234", "Sir Ali", "teacher")
    user = authenticate("teacher_ali", "Pass@1234")

    assert user is not None
    assert user["full_name"] == "Sir Ali"
    assert user["role"] == "teacher"


def test_authenticate_wrong_password():
    """Verify authenticate returns None when given an incorrect password."""
    create_user("teacher_sara", "Pass@1234", "Dr. Sara", "teacher")
    user = authenticate("teacher_sara", "wrong_password")

    assert user is None


def test_authenticate_inactive_user():
    """Verify deactivated user accounts cannot authenticate."""
    uid = create_user("blocked_user", "Pass@1234", "Blocked Student", "student")
    execute("UPDATE users SET is_active = 0 WHERE id = ?", (uid,))

    user = authenticate("blocked_user", "Pass@1234")
    assert user is None


def test_login_route_success(client):
    """Verify /login route validates credentials and redirects to role portal."""
    create_user("admin_login", "Admin@123", "Admin Name", "admin")

    response = client.post(
        "/login",
        data={"username": "admin_login", "password": "Admin@123"},
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert "/admin/" in response.headers["Location"]


def test_login_route_invalid(client):
    """Verify /login route returns 401 when given invalid credentials."""
    create_user("student_login", "Student@123", "Student Name", "student")

    response = client.post(
        "/login",
        data={"username": "student_login", "password": "wrong"},
        follow_redirects=True,
    )

    assert response.status_code == 401
    assert b"Invalid username or password" in response.data


def test_logout_route(client):
    """Verify /logout clears session and redirects to /login."""
    response = client.get("/logout", follow_redirects=False)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


# ==============================================================================
# 3. Member 1 — Admin Panel & Enrollment
# ==============================================================================

def test_admin_guest_redirected_to_login(client):
    """Verify unauthenticated visitors to /admin/ are redirected to login."""
    response = client.get("/admin/", follow_redirects=False)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_student_cannot_access_admin(client):
    """Verify students accessing /admin/ receive 403 Forbidden."""
    create_user("student_sara", "Pass@123", "Sara Ahmed", "student")

    with client.session_transaction() as sess:
        sess["user_id"] = 1
        sess["role"] = "student"
        sess["full_name"] = "Sara Ahmed"

    response = client.get("/admin/")
    assert response.status_code == 403


def test_admin_dashboard_access(client):
    """Verify admin can view the dashboard."""
    admin_id = create_user("admin_boss", "Pass@123", "Admin Boss", "admin")

    with client.session_transaction() as sess:
        sess["user_id"] = admin_id
        sess["role"] = "admin"
        sess["full_name"] = "Admin Boss"

    response = client.get("/admin/")
    assert response.status_code == 200
    assert b"System Overview" in response.data


def test_admin_add_student(client):
    """Verify admin can create a new student account."""
    admin_id = create_user("admin_user", "Pass@123", "Admin", "admin")

    with client.session_transaction() as sess:
        sess["user_id"] = admin_id
        sess["role"] = "admin"
        sess["full_name"] = "Admin"

    response = client.post(
        "/admin/users/student/add",
        data={
            "username": "2024-CS-99",
            "full_name": "New Student",
            "email": "new@uni.edu",
            "password": "Pass@1234",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    student = get_user_by_username("2024-CS-99")
    assert student is not None
    assert student["full_name"] == "New Student"


def test_admin_toggle_user_status(client):
    """Verify admin can deactivate and activate user accounts."""
    admin_id = create_user("admin_toggle", "Pass@123", "Admin", "admin")
    st_id = create_user("student_toggle", "Pass@123", "Student", "student")

    with client.session_transaction() as sess:
        sess["user_id"] = admin_id
        sess["role"] = "admin"
        sess["full_name"] = "Admin"

    client.post(f"/admin/users/{st_id}/toggle", follow_redirects=True)
    assert get_user_by_id(st_id)["is_active"] == 0

    client.post(f"/admin/users/{st_id}/toggle", follow_redirects=True)
    assert get_user_by_id(st_id)["is_active"] == 1


def test_admin_subject_and_enrollment(client):
    """Verify admin can add a subject, assign a teacher, and enroll students."""
    admin_id = create_user("admin_sub", "Pass@123", "Admin", "admin")
    t_id = create_user("teacher_sub", "Pass@123", "Teacher Sub", "teacher")
    st_id = create_user("student_sub", "Pass@123", "Student Sub", "student")

    with client.session_transaction() as sess:
        sess["user_id"] = admin_id
        sess["role"] = "admin"
        sess["full_name"] = "Admin"

    client.post(
        "/admin/subjects/add",
        data={
            "code": "CS301",
            "name": "Database Systems",
            "teacher_id": t_id,
        },
        follow_redirects=True,
    )

    subject = query("SELECT * FROM subjects WHERE code='CS301'", one=True)
    assert subject is not None
    assert subject["name"] == "Database Systems"

    client.post(
        f"/admin/subjects/{subject['id']}/enroll",
        data={"student_ids": [str(st_id)]},
        follow_redirects=True,
    )

    enrolled = query(
        "SELECT * FROM enrollments WHERE subject_id=? AND student_id=?",
        (subject["id"], st_id),
        one=True,
    )
    assert enrolled is not None


# ==============================================================================
# 4. Member 2 — Face Recognition Utils & Routes
# ==============================================================================

class TestFaceUtils(unittest.TestCase):
    """Unit tests for face_module/face_utils.py."""

    def test_decode_image_from_bytes_valid_and_invalid(self):
        img = face_utils.decode_image_from_bytes(_make_jpeg_bytes())
        self.assertIsNotNone(img)
        self.assertEqual(img.shape, (120, 120, 3))
        self.assertIsNone(face_utils.decode_image_from_bytes(b"not-an-image"))

    def test_decode_base64_image_with_prefix(self):
        img = face_utils.decode_base64_image(_make_base64_data_url())
        self.assertIsNotNone(img)
        self.assertEqual(img.shape, (120, 120, 3))

    def test_extract_single_face_encoding_none_image(self):
        enc, err = face_utils.extract_single_face_encoding(None)
        self.assertIsNone(enc)
        self.assertIn("Invalid", err)

    @patch("face_module.face_utils._get_models")
    def test_extract_single_face_encoding_no_face(self, mock_get_models):
        detector, recognizer = MagicMock(), MagicMock()
        detector.detect.return_value = (0, None)
        mock_get_models.return_value = (detector, recognizer)

        enc, err = face_utils.extract_single_face_encoding(_make_dummy_bgr_image())
        self.assertIsNone(enc)
        self.assertIn("No face detected", err)

    @patch("face_module.face_utils._get_models")
    def test_extract_single_face_encoding_multiple_faces(self, mock_get_models):
        detector, recognizer = MagicMock(), MagicMock()
        detector.detect.return_value = (
            2,
            np.array([_mock_face_row(), _mock_face_row(60, 60, 30, 30)]),
        )
        mock_get_models.return_value = (detector, recognizer)

        enc, err = face_utils.extract_single_face_encoding(_make_dummy_bgr_image())
        self.assertIsNone(enc)
        self.assertIn("Multiple faces detected", err)

    @patch("face_module.face_utils._get_models")
    def test_extract_single_face_encoding_success(self, mock_get_models):
        detector, recognizer = MagicMock(), MagicMock()
        detector.detect.return_value = (1, np.array([_mock_face_row()]))
        recognizer.alignCrop.return_value = _make_dummy_bgr_image()
        recognizer.feature.return_value = np.ones((1, 128), dtype=np.float32)
        mock_get_models.return_value = (detector, recognizer)

        enc, err = face_utils.extract_single_face_encoding(_make_dummy_bgr_image())
        self.assertIsNone(err)
        self.assertIsInstance(enc, bytes)
        self.assertEqual(len(enc), 128 * 4)

    def test_match_face_in_frame_invalid_image(self):
        res = face_utils.match_face_in_frame(None, [])
        self.assertFalse(res["found"])
        self.assertFalse(res["matched"])

    @patch("face_module.face_utils._get_models")
    def test_match_face_in_frame_no_face_detected(self, mock_get_models):
        detector, recognizer = MagicMock(), MagicMock()
        detector.detect.return_value = (0, None)
        mock_get_models.return_value = (detector, recognizer)

        res = face_utils.match_face_in_frame(_make_dummy_bgr_image(), [])
        self.assertFalse(res["found"])
        self.assertFalse(res["matched"])

    @patch("face_module.face_utils._get_models")
    def test_match_face_in_frame_no_stored_records(self, mock_get_models):
        detector, recognizer = MagicMock(), MagicMock()
        detector.detect.return_value = (1, np.array([_mock_face_row()]))
        mock_get_models.return_value = (detector, recognizer)

        res = face_utils.match_face_in_frame(_make_dummy_bgr_image(), [])
        self.assertTrue(res["found"])
        self.assertFalse(res["matched"])
        self.assertIn("No faces registered", res["message"])

    @patch("face_module.face_utils._get_models")
    def test_match_face_in_frame_below_threshold(self, mock_get_models):
        detector, recognizer = MagicMock(), MagicMock()
        detector.detect.return_value = (1, np.array([_mock_face_row()]))
        recognizer.alignCrop.return_value = _make_dummy_bgr_image()
        recognizer.feature.return_value = np.ones((1, 128), dtype=np.float32)
        recognizer.match.return_value = 0.20
        mock_get_models.return_value = (detector, recognizer)

        stored = [
            {
                "student_id": 10,
                "username": "CS-001",
                "full_name": "Ali Khan",
                "encoding": np.ones(128, dtype=np.float32).tobytes(),
            }
        ]
        res = face_utils.match_face_in_frame(_make_dummy_bgr_image(), stored)
        self.assertTrue(res["found"])
        self.assertFalse(res["matched"])
        self.assertEqual(res["message"], "Face not recognized.")

    @patch("face_module.face_utils._get_models")
    def test_match_face_in_frame_picks_highest_score(self, mock_get_models):
        detector, recognizer = MagicMock(), MagicMock()
        detector.detect.return_value = (1, np.array([_mock_face_row(5, 5, 60, 60)]))
        recognizer.alignCrop.return_value = _make_dummy_bgr_image()
        recognizer.feature.return_value = np.ones((1, 128), dtype=np.float32)
        recognizer.match.side_effect = [0.42, 0.89]
        mock_get_models.return_value = (detector, recognizer)

        stored = [
            {
                "student_id": 1,
                "username": "CS-001",
                "full_name": "Student One",
                "encoding": np.ones(128, dtype=np.float32).tobytes(),
            },
            {
                "student_id": 2,
                "username": "CS-002",
                "full_name": "Student Two",
                "encoding": np.ones(128, dtype=np.float32).tobytes(),
            },
        ]
        res = face_utils.match_face_in_frame(_make_dummy_bgr_image(), stored)
        self.assertTrue(res["matched"])
        self.assertEqual(res["student_id"], 2)
        self.assertEqual(res["username"], "CS-002")
        self.assertEqual(res["confidence"], 89.0)

    def test_save_student_face_image(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            rel_path = face_utils.save_student_face_image(
                _make_dummy_bgr_image(), 99, tmpdir
            )
            self.assertEqual(rel_path, "faces/student_99.jpg")
            self.assertTrue(os.path.exists(os.path.join(tmpdir, "student_99.jpg")))


class TestFaceRoutes(unittest.TestCase):
    """Integration tests for face_module/face_routes.py."""

    def setUp(self):
        self._temp_dir = None
        self._orig_db_path = db_module.DB_PATH

        if db_module.DB_PATH.name != "test_attendance.db":
            self._temp_dir = tempfile.TemporaryDirectory()
            db_module.DB_PATH = Path(self._temp_dir.name) / "test_attendance.db"

        self.app = create_app()
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

        user_sql = (
            "INSERT INTO users (username, password_hash, full_name, email, role) "
            "VALUES (?, ?, ?, ?, ?)"
        )
        self.admin_id = db_module.execute(
            user_sql, ("admin1", "hash", "Admin User", "admin@test.com", "admin")
        )
        self.teacher_id = db_module.execute(
            user_sql, ("teacher1", "hash", "Prof. Sara", "sara@test.com", "teacher")
        )
        self.other_teacher_id = db_module.execute(
            user_sql, ("teacher2", "hash", "Prof. Bilal", "bilal@test.com", "teacher")
        )
        self.student1_id = db_module.execute(
            user_sql, ("2024-CS-01", "hash", "Ayesha Noor", "ayesha@test.com", "student")
        )
        self.student2_id = db_module.execute(
            user_sql, ("2024-CS-02", "hash", "Zain Raza", "zain@test.com", "student")
        )

        self.subject1_id = db_module.execute(
            "INSERT INTO subjects (code, name, teacher_id) VALUES (?, ?, ?)",
            ("CS101", "Intro to Programming", self.teacher_id),
        )
        self.subject2_id = db_module.execute(
            "INSERT INTO subjects (code, name, teacher_id) VALUES (?, ?, ?)",
            ("CS202", "Database Systems", self.other_teacher_id),
        )
        db_module.execute(
            "INSERT INTO enrollments (student_id, subject_id) VALUES (?, ?)",
            (self.student1_id, self.subject1_id),
        )

    def tearDown(self):
        for sid in (self.student1_id, self.student2_id):
            img_path = os.path.join(
                self.app.root_path, "static", "faces", f"student_{sid}.jpg"
            )
            if os.path.exists(img_path):
                os.remove(img_path)

        if self._temp_dir is not None:
            db_module.DB_PATH = self._orig_db_path
            self._temp_dir.cleanup()

    def _login_face(self, user_id, role, full_name):
        with self.client.session_transaction() as sess:
            sess["user_id"] = user_id
            sess["role"] = role
            sess["full_name"] = full_name

    def test_register_page_access_control(self):
        res = self.client.get("/face/register")
        self.assertEqual(res.status_code, 302)

        self._login_face(self.student1_id, "student", "Ayesha Noor")
        res = self.client.get("/face/register")
        self.assertEqual(res.status_code, 403)

        self._login_face(self.teacher_id, "teacher", "Prof. Sara")
        res = self.client.get("/face/register")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"2024-CS-01", res.data)

        self._login_face(self.admin_id, "admin", "Admin User")
        res = self.client.get("/face/register")
        self.assertEqual(res.status_code, 200)

    def test_attendance_page_subjects_by_role(self):
        self._login_face(self.teacher_id, "teacher", "Prof. Sara")
        res = self.client.get("/face/attendance")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"CS101", res.data)
        self.assertNotIn(b"CS202", res.data)

        self._login_face(self.student1_id, "student", "Ayesha Noor")
        res = self.client.get(f"/face/attendance?subject_id={self.subject1_id}")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"CS101", res.data)
        self.assertNotIn(b"CS202", res.data)

        self._login_face(self.admin_id, "admin", "Admin User")
        res = self.client.get("/face/attendance")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"CS101", res.data)
        self.assertIn(b"CS202", res.data)

    def test_api_register_validation_errors(self):
        self._login_face(self.admin_id, "admin", "Admin User")

        res = self.client.post(
            "/face/api/register", json={"image": _make_base64_data_url()}
        )
        self.assertEqual(res.status_code, 400)

        res = self.client.post(
            "/face/api/register",
            json={"student_id": "abc", "image": _make_base64_data_url()},
        )
        self.assertEqual(res.status_code, 400)

        res = self.client.post(
            "/face/api/register",
            json={"student_id": 99999, "image": _make_base64_data_url()},
        )
        self.assertEqual(res.status_code, 404)

    @patch("face_module.face_routes.extract_single_face_encoding")
    def test_api_register_webcam_and_reupload_updates_row(self, mock_extract):
        self._login_face(self.teacher_id, "teacher", "Prof. Sara")
        mock_extract.return_value = (np.ones(128, dtype=np.float32).tobytes(), None)

        res = self.client.post(
            "/face/api/register",
            json={"student_id": self.student1_id, "image": _make_base64_data_url()},
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.get_json()["success"])

        mock_extract.return_value = (np.full(128, 2.0, dtype=np.float32).tobytes(), None)
        res = self.client.post(
            "/face/api/register",
            data={
                "student_id": str(self.student1_id),
                "image": (io.BytesIO(_make_jpeg_bytes()), "face.jpg"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.get_json()["success"])

        rows = db_module.query(
            "SELECT * FROM face_data WHERE student_id = ?", (self.student1_id,)
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            rows[0]["image_path"], f"faces/student_{self.student1_id}.jpg"
        )

    @patch("face_module.face_routes.match_face_in_frame")
    def test_api_recognize_unmatched_and_not_enrolled(self, mock_match):
        self._login_face(self.teacher_id, "teacher", "Prof. Sara")

        mock_match.return_value = {
            "found": True,
            "matched": False,
            "box": {"top": 1, "right": 2, "bottom": 3, "left": 0},
            "message": "Face not recognized.",
        }
        res = self.client.post(
            "/face/api/recognize",
            json={"subject_id": self.subject1_id, "image": _make_base64_data_url()},
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["status"], "unmatched")

        mock_match.return_value = {
            "found": True,
            "matched": True,
            "box": {"top": 1, "right": 2, "bottom": 3, "left": 0},
            "student_id": self.student2_id,
            "username": "2024-CS-02",
            "full_name": "Zain Raza",
            "confidence": 91.5,
        }
        res = self.client.post(
            "/face/api/recognize",
            json={"subject_id": self.subject1_id, "image": _make_base64_data_url()},
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["status"], "not_enrolled")
        self.assertEqual(len(db_module.query("SELECT * FROM attendance")), 0)

    @patch("face_module.face_routes.match_face_in_frame")
    def test_api_recognize_marks_once_and_prevents_duplicate(self, mock_match):
        self._login_face(self.teacher_id, "teacher", "Prof. Sara")
        mock_match.return_value = {
            "found": True,
            "matched": True,
            "box": {"top": 10, "right": 50, "bottom": 50, "left": 10},
            "student_id": self.student1_id,
            "username": "2024-CS-01",
            "full_name": "Ayesha Noor",
            "confidence": 88.4,
        }

        res1 = self.client.post(
            "/face/api/recognize",
            json={"subject_id": self.subject1_id, "image": _make_base64_data_url()},
        )
        self.assertEqual(res1.status_code, 200)
        self.assertEqual(res1.get_json()["status"], "marked")

        res2 = self.client.post(
            "/face/api/recognize",
            json={"subject_id": self.subject1_id, "image": _make_base64_data_url()},
        )
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res2.get_json()["status"], "already_marked")

        rows = db_module.query(
            "SELECT * FROM attendance WHERE student_id = ? AND subject_id = ?",
            (self.student1_id, self.subject1_id),
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "present")
        self.assertEqual(rows[0]["marked_by"], "face")


# ==============================================================================
# 5. Member 3 — Teacher Portal, Audit Log & Excel Export
# ==============================================================================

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
    stu_id = create_user("2024-CS-99", "Pass@123", "Stu Guard", "student")
    _login_as(client, stu_id, "student", "Stu Guard", "2024-CS-99")
    res = client.get("/teacher/")
    assert res.status_code == 403


def test_teacher_dashboard_shows_only_owned_subjects(client):
    """Dashboard lists only subjects assigned to the logged-in teacher."""
    t1_id, _, _, _ = _seed_subject_with_students()
    t2_id = create_user("t_other", "Pass@123", "Other Teacher", "teacher")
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
    t2_id = create_user("t_other2", "Pass@123", "Teacher Two", "teacher")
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
    extra_stu = create_user("2024-CS-77", "Pass@123", "Unenrolled", "student")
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


# ==============================================================================
# 6. Member 4 — Student Portal & Unified Navbar
# ==============================================================================

def test_student_routes_require_login(client):
    """Guests accessing student routes are redirected to /login."""
    for path in ("/student/", "/student/history", "/student/mark-attendance"):
        res = client.get(path, follow_redirects=False)
        assert res.status_code == 302
        assert "/login" in res.headers["Location"]


def test_non_student_forbidden(client):
    """Teachers and admins cannot access student-only routes."""
    teacher_id = create_user("t_guard", "Pass@123", "Teacher Guard", "teacher")
    _login_as(client, teacher_id, "teacher", "Teacher Guard", "t_guard")

    res = client.get("/student/")
    assert res.status_code == 403


def test_teacher_portal_accessible_with_navbar(client):
    """Teacher portal renders cleanly with the unified navbar."""
    teacher_id = create_user("t_place", "Pass@123", "Teacher Place", "teacher")
    _login_as(client, teacher_id, "teacher", "Teacher Place", "t_place")

    res = client.get("/teacher/")
    assert res.status_code == 200
    assert b"Teacher Portal" in res.data
    assert b"Smart Attendance" in res.data


def test_student_dashboard_zero_classes_and_stats(client):
    """Dashboard handles 0-class subjects safely and flags < 75% attendance."""
    teacher_id = create_user("t_safa", "Pass@123", "Sir Ali", "teacher")
    student_id = create_user("2024-CS-10", "Pass@123", "Safa Naeem", "student")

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
        execute(
            "INSERT INTO enrollments (student_id, subject_id) VALUES (?, ?)",
            (student_id, sid),
        )

    for i, status in enumerate(("present", "present", "absent", "absent"), start=1):
        execute(
            "INSERT INTO attendance "
            "(student_id, subject_id, attendance_date, attendance_time, status, marked_by) "
            "VALUES (?, ?, ?, '09:00:00', ?, 'face')",
            (student_id, sub_low, f"2026-11-0{i}", status),
        )

    for i, status in enumerate(("present", "present", "present", "absent"), start=1):
        execute(
            "INSERT INTO attendance "
            "(student_id, subject_id, attendance_date, attendance_time, status, marked_by) "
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
    teacher_id = create_user("t_hist", "Pass@123", "Dr. Sara", "teacher")
    student_id = create_user("2024-CS-20", "Pass@123", "Hina", "student")

    sub1 = execute(
        "INSERT INTO subjects (code, name, teacher_id) VALUES ('CS101', 'OOP', ?)",
        (teacher_id,),
    )
    sub2 = execute(
        "INSERT INTO subjects (code, name, teacher_id) VALUES ('CS102', 'OS', ?)",
        (teacher_id,),
    )
    execute("INSERT INTO enrollments (student_id, subject_id) VALUES (?, ?)", (student_id, sub1))
    execute("INSERT INTO enrollments (student_id, subject_id) VALUES (?, ?)", (student_id, sub2))

    execute(
        "INSERT INTO attendance "
        "(student_id, subject_id, attendance_date, attendance_time, status, marked_by) "
        "VALUES (?, ?, '2026-11-20', '09:15:00', 'present', 'face')",
        (student_id, sub1),
    )
    execute(
        "INSERT INTO attendance "
        "(student_id, subject_id, attendance_date, attendance_time, status, marked_by) "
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
    teacher_id = create_user("t_mark", "Pass@123", "Prof. Bilal", "teacher")
    student_id = create_user("2024-CS-30", "Pass@123", "Zain", "student")
    execute(
        "INSERT INTO face_data (student_id, image_path) VALUES (?, 'static/faces/30.jpg')",
        (student_id,),
    )

    sub_id = execute(
        "INSERT INTO subjects (code, name, teacher_id) VALUES ('CS401', 'AI', ?)",
        (teacher_id,),
    )
    execute("INSERT INTO enrollments (student_id, subject_id) VALUES (?, ?)", (student_id, sub_id))

    today = datetime.now().strftime("%Y-%m-%d")
    execute(
        "INSERT INTO attendance "
        "(student_id, subject_id, attendance_date, attendance_time, status, marked_by) "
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
    admin_id = create_user("admin_nav", "Pass@123", "Admin Nav", "admin")
    _login_as(client, admin_id, "admin", "Admin Nav", "admin_nav")

    res = client.get("/admin/users/student")
    assert res.status_code == 200
    assert b"/admin/users/student/add" in res.data
    assert b"/admin/users/admin/add" not in res.data


# ==============================================================================
# 7. Cross-Module End-to-End Integration (All 4 Modules Combined)
# ==============================================================================

def test_end_to_end_all_four_modules_workflow(client):
    """Exercise Member 1 -> Member 2 -> Member 3 -> Member 4 in one integrated flow."""
    create_user("admin_e2e", "Admin@123", "System Admin", "admin")
    teacher_id = create_user("teacher_e2e", "Teach@123", "Prof. Ayesha", "teacher")
    stu1_id = create_user("2024-CS-101", "Pass@123", "Ali Raza", "student")
    stu2_id = create_user("2024-CS-102", "Pass@123", "Safa Naeem", "student")

    admin_res = _login_via_route(client, "admin_e2e", "Admin@123")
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

    with (
        patch("face_module.face_routes.extract_single_face_encoding") as mock_extract,
        patch("face_module.face_routes.save_student_face_image") as mock_save,
    ):
        mock_extract.return_value = (np.ones(128, dtype=np.float32).tobytes(), None)
        mock_save.return_value = f"faces/student_{stu1_id}.jpg"
        reg_res = client.post(
            "/face/api/register",
            json={"student_id": stu1_id, "image": _make_base64_data_url()},
        )
        assert reg_res.status_code == 200
        assert reg_res.get_json()["success"] is True

    client.get("/logout")
    _login_via_route(client, "2024-CS-101", "Pass@123")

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
            json={"subject_id": sub_id, "image": _make_base64_data_url()},
        )
        assert rec_res.status_code == 200
        assert rec_res.get_json()["status"] == "marked"

    client.get("/logout")
    teacher_res = _login_via_route(client, "teacher_e2e", "Teach@123")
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

    client.get("/logout")
    stu1_dash = _login_via_route(client, "2024-CS-101", "Pass@123")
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
    stu2_dash = _login_via_route(client, "2024-CS-102", "Pass@123")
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
    create_user("admin_sync", "Admin@123", "Admin Sync", "admin")
    teacher_id = create_user("teach_sync", "Teach@123", "Dr. Kamran", "teacher")
    stu_id = create_user("2024-CS-200", "Pass@123", "Zara Khan", "student")

    _login_via_route(client, "admin_sync", "Admin@123")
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
    _login_via_route(client, "teach_sync", "Teach@123")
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

    _login_via_route(client, "2024-CS-200", "Pass@123")
    res_low = client.get("/student/")
    assert b"0.0%" in res_low.data
    assert b"Low Attendance Warning" in res_low.data
    client.get("/logout")

    _login_via_route(client, "teach_sync", "Teach@123")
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

    _login_via_route(client, "2024-CS-200", "Pass@123")
    res_ok = client.get("/student/")
    assert b"100.0%" in res_ok.data
    assert b"On Track" in res_ok.data
    assert b"Low Attendance Warning" not in res_ok.data


def test_all_modules_role_access_and_navbar_integration(client):
    """Verify role guards and unified navbar rendering across all module portals."""
    create_user("admin_nav2", "Pass@123", "Admin User", "admin")
    create_user("teach_nav2", "Pass@123", "Teacher User", "teacher")
    create_user("stu_nav2", "Pass@123", "Student User", "student")

    for protected in ("/admin/", "/teacher/", "/student/", "/face/register", "/face/attendance"):
        res = client.get(protected, follow_redirects=False)
        assert res.status_code == 302
        assert "/login" in res.headers["Location"]

    _login_via_route(client, "stu_nav2", "Pass@123")
    assert client.get("/admin/").status_code == 403
    assert client.get("/teacher/").status_code == 403
    assert client.get("/face/register").status_code == 403
    stu_page = client.get("/student/")
    assert stu_page.status_code == 200
    assert b"Smart Attendance" in stu_page.data
    assert b"Logout" in stu_page.data
    assert client.get("/face/attendance").status_code == 200
    client.get("/logout")

    _login_via_route(client, "teach_nav2", "Pass@123")
    assert client.get("/admin/").status_code == 403
    assert client.get("/student/").status_code == 403
    teach_page = client.get("/teacher/")
    assert teach_page.status_code == 200
    assert b"Smart Attendance" in teach_page.data
    assert client.get("/face/register").status_code == 200
    client.get("/logout")

    _login_via_route(client, "admin_nav2", "Pass@123")
    assert client.get("/teacher/").status_code == 403
    assert client.get("/student/").status_code == 403
    admin_page = client.get("/admin/")
    assert admin_page.status_code == 200
    assert b"Smart Attendance" in admin_page.data
    assert client.get("/face/register").status_code == 200


# ==============================================================================
# 8. Input Validation, Profile Edit, Reset Removal & Inline Face Registration
# ==============================================================================

def test_create_user_password_requires_special_char():
    """Passwords without special characters or digits are rejected."""
    try:
        create_user("stu_nospec", "Password123", "Ali Khan", "student")
        assert False, "Password without special char should raise ValueError"
    except ValueError as e:
        assert "special character" in str(e)


def test_create_user_email_and_roll_no_validation():
    """Roll number length (5-20) and email format are strictly validated."""
    try:
        create_user("123", "Pass@1234", "Short Roll", "student", "valid@uni.edu")
        assert False, "Short roll no should raise ValueError"
    except ValueError as e:
        assert "5 to 20 characters" in str(e)

    try:
        create_user("2024-CS-88", "Pass@1234", "Bad Email", "student", "not-an-email")
        assert False, "Invalid email should raise ValueError"
    except ValueError as e:
        assert "valid email address" in str(e)


def test_admin_reset_password_removed_and_profile_edit_works(client):
    """Reset password route/UI is removed and Admin can edit teacher/student profiles."""
    admin_id = create_user("admin_ed", "Admin@123", "Admin Editor", "admin")
    stu_id = create_user("2024-CS-55", "Pass@1234", "Old Name", "student", "old@uni.edu")
    teach_id = create_user("prof_old", "Teach@123", "Old Prof", "teacher", "prof@uni.edu")
    _login_as(client, admin_id, "admin", "Admin Editor", "admin_ed")

    # Reset password button absent and route returns 404
    stu_list = client.get("/admin/users/student")
    assert b"Reset Password" not in stu_list.data
    assert b"Edit Profile" in stu_list.data
    assert client.post(f"/admin/users/{stu_id}/reset", data={"new_password": "New@1234"}).status_code == 404

    # Edit student profile
    res_stu = client.post(
        f"/admin/users/{stu_id}/edit",
        data={"username": "2024-CS-56", "full_name": "Updated Student", "email": "upd@uni.edu"},
        follow_redirects=True,
    )
    assert res_stu.status_code == 200
    updated_stu = get_user_by_id(stu_id)
    assert updated_stu["username"] == "2024-CS-56"
    assert updated_stu["full_name"] == "Updated Student"
    assert updated_stu["email"] == "upd@uni.edu"

    # Edit teacher profile with invalid email is rejected
    res_bad = client.post(
        f"/admin/users/{teach_id}/edit",
        data={"username": "prof_new", "full_name": "New Prof", "email": "bad-email"},
        follow_redirects=True,
    )
    assert b"valid email address" in res_bad.data
    assert get_user_by_id(teach_id)["username"] == "prof_old"


def test_admin_add_student_requires_email_and_supports_inline_face_registration(client):
    """Adding a student validates email and supports inline face registration."""
    admin_id = create_user("admin_faceadd", "Admin@123", "Admin Face", "admin")
    _login_as(client, admin_id, "admin", "Admin Face", "admin_faceadd")

    # Missing email is rejected
    res_no_email = client.post(
        "/admin/users/student/add",
        data={
            "username": "2024-CS-70",
            "full_name": "No Email Student",
            "email": "",
            "password": "Pass@1234",
        },
        follow_redirects=True,
    )
    assert b"Email address is required" in res_no_email.data
    assert get_user_by_username("2024-CS-70") is None

    # Valid student + inline face capture registers user & face_data together
    with (
        patch("admin.admin_routes.extract_single_face_encoding") as mock_extract,
        patch("admin.admin_routes.save_student_face_image") as mock_save,
    ):
        mock_extract.return_value = (np.ones(128, dtype=np.float32).tobytes(), None)
        mock_save.return_value = "faces/student_inline.jpg"
        res_ok = client.post(
            "/admin/users/student/add",
            data={
                "username": "2024-CS-71",
                "full_name": "Face Student",
                "email": "face@uni.edu",
                "password": "Pass@1234",
                "face_image_data": _make_base64_data_url(),
            },
            follow_redirects=True,
        )
        assert res_ok.status_code == 200
        assert b"face registered successfully" in res_ok.data
        stu = get_user_by_username("2024-CS-71")
        assert stu is not None
        face_row = query("SELECT * FROM face_data WHERE student_id = ?", (stu["id"],), one=True)
        assert face_row is not None
        assert face_row["image_path"] == "faces/student_inline.jpg"


def test_admin_subject_code_validation(client):
    """Subject code rejects invalid formats like numbers-only or too short."""
    admin_id = create_user("admin_subj", "Admin@123", "Admin Subj", "admin")
    _login_as(client, admin_id, "admin", "Admin Subj", "admin_subj")

    res_bad = client.post(
        "/admin/subjects/add",
        data={"code": "123", "name": "Data Structures", "teacher_id": ""},
        follow_redirects=True,
    )
    assert b"Subject code must be 3 to 15 characters" in res_bad.data
    assert query("SELECT * FROM subjects WHERE code = '123'", one=True) is None


def test_face_and_student_add_pages_show_camera_warnings(client):
    """Camera cleaning & face visibility warnings appear on registration and attendance pages."""
    admin_id = create_user("admin_warn", "Admin@123", "Admin Warn", "admin")
    _login_as(client, admin_id, "admin", "Admin Warn", "admin_warn")

    for path in ("/admin/users/student/add", "/face/register", "/face/attendance"):
        res = client.get(path)
        assert res.status_code == 200
        assert b"clean your camera lens" in res.data


def test_teacher_additional_input_validations(client):
    """Teacher manual edit enforces min reason length and export validates date range."""
    t_id, sub_id, _, s2_id = _seed_subject_with_students()
    today_str = date.today().isoformat()
    _login_as(client, t_id, "teacher", "Prof. Ayesha", "t_m3")

    res_short = client.post(
        "/teacher/attendance/mark",
        data={
            "subject_id": sub_id,
            "student_id": s2_id,
            "attendance_date": today_str,
            "status": "present",
            "reason": "ok",
        },
        follow_redirects=True,
    )
    assert b"at least 3 characters" in res_short.data

    res_bad_range = client.get(
        f"/teacher/export?subject_id={sub_id}&start_date=2026-12-10&end_date=2026-12-01",
        follow_redirects=True,
    )
    assert b"Start date cannot be after end date" in res_bad_range.data


if __name__ == "__main__":
    unittest.main()
