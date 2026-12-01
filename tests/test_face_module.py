"""Comprehensive unit and integration tests for Member 2 (face_module)."""

import base64
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import cv2
import numpy as np

import database.db as db_module
from face_module import face_utils
from main import create_app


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
        detector.detect.return_value = (2, np.array([_mock_face_row(), _mock_face_row(60, 60, 30, 30)]))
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

        stored = [{
            "student_id": 10,
            "username": "CS-001",
            "full_name": "Ali Khan",
            "encoding": np.ones(128, dtype=np.float32).tobytes(),
        }]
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
            {"student_id": 1, "username": "CS-001", "full_name": "Student One", "encoding": np.ones(128, dtype=np.float32).tobytes()},
            {"student_id": 2, "username": "CS-002", "full_name": "Student Two", "encoding": np.ones(128, dtype=np.float32).tobytes()},
        ]
        res = face_utils.match_face_in_frame(_make_dummy_bgr_image(), stored)
        self.assertTrue(res["matched"])
        self.assertEqual(res["student_id"], 2)
        self.assertEqual(res["username"], "CS-002")
        self.assertEqual(res["confidence"], 89.0)

    def test_save_student_face_image(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            rel_path = face_utils.save_student_face_image(_make_dummy_bgr_image(), 99, tmpdir)
            self.assertEqual(rel_path, "faces/student_99.jpg")
            self.assertTrue(os.path.exists(os.path.join(tmpdir, "student_99.jpg")))


class TestFaceRoutes(unittest.TestCase):
    """Integration tests for face_module/face_routes.py with isolated SQLite DB."""

    @classmethod
    def setUpClass(cls):
        cls._orig_db_path = db_module.DB_PATH
        cls._temp_dir = tempfile.TemporaryDirectory()
        db_module.DB_PATH = Path(cls._temp_dir.name) / "test_attendance.db"

        cls.app = create_app()
        cls.app.config["TESTING"] = True
        cls.client = cls.app.test_client()

        cls.admin_id = db_module.execute(
            "INSERT INTO users (username, password_hash, full_name, email, role) VALUES (?, ?, ?, ?, 'admin')",
            ("admin1", "hash", "Admin User", "admin@test.com"),
        )
        cls.teacher_id = db_module.execute(
            "INSERT INTO users (username, password_hash, full_name, email, role) VALUES (?, ?, ?, ?, 'teacher')",
            ("teacher1", "hash", "Prof. Sara", "sara@test.com"),
        )
        cls.other_teacher_id = db_module.execute(
            "INSERT INTO users (username, password_hash, full_name, email, role) VALUES (?, ?, ?, ?, 'teacher')",
            ("teacher2", "hash", "Prof. Bilal", "bilal@test.com"),
        )
        cls.student1_id = db_module.execute(
            "INSERT INTO users (username, password_hash, full_name, email, role) VALUES (?, ?, ?, ?, 'student')",
            ("2024-CS-01", "hash", "Ayesha Noor", "ayesha@test.com"),
        )
        cls.student2_id = db_module.execute(
            "INSERT INTO users (username, password_hash, full_name, email, role) VALUES (?, ?, ?, ?, 'student')",
            ("2024-CS-02", "hash", "Zain Raza", "zain@test.com"),
        )

        cls.subject1_id = db_module.execute(
            "INSERT INTO subjects (code, name, teacher_id) VALUES (?, ?, ?)",
            ("CS101", "Intro to Programming", cls.teacher_id),
        )
        cls.subject2_id = db_module.execute(
            "INSERT INTO subjects (code, name, teacher_id) VALUES (?, ?, ?)",
            ("CS202", "Database Systems", cls.other_teacher_id),
        )

        db_module.execute(
            "INSERT INTO enrollments (student_id, subject_id) VALUES (?, ?)",
            (cls.student1_id, cls.subject1_id),
        )

    @classmethod
    def tearDownClass(cls):
        db_module.DB_PATH = cls._orig_db_path
        cls._temp_dir.cleanup()

    def setUp(self):
        db_module.execute("DELETE FROM attendance")
        db_module.execute("DELETE FROM face_data")
        with self.client.session_transaction() as sess:
            sess.clear()

    def tearDown(self):
        for sid in (self.student1_id, self.student2_id):
            img_path = os.path.join(self.app.root_path, "static", "faces", f"student_{sid}.jpg")
            if os.path.exists(img_path):
                os.remove(img_path)

    def _login_as(self, user_id, role, full_name):
        with self.client.session_transaction() as sess:
            sess["user_id"] = user_id
            sess["role"] = role
            sess["full_name"] = full_name

    def test_register_page_access_control(self):
        res = self.client.get("/face/register")
        self.assertEqual(res.status_code, 302)

        self._login_as(self.student1_id, "student", "Ayesha Noor")
        res = self.client.get("/face/register")
        self.assertEqual(res.status_code, 403)

        self._login_as(self.teacher_id, "teacher", "Prof. Sara")
        res = self.client.get("/face/register")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"2024-CS-01", res.data)

        self._login_as(self.admin_id, "admin", "Admin User")
        res = self.client.get("/face/register")
        self.assertEqual(res.status_code, 200)

    def test_attendance_page_subjects_by_role(self):
        self._login_as(self.teacher_id, "teacher", "Prof. Sara")
        res = self.client.get("/face/attendance")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"CS101", res.data)
        self.assertNotIn(b"CS202", res.data)

        self._login_as(self.student1_id, "student", "Ayesha Noor")
        res = self.client.get(f"/face/attendance?subject_id={self.subject1_id}")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"CS101", res.data)
        self.assertNotIn(b"CS202", res.data)

        self._login_as(self.admin_id, "admin", "Admin User")
        res = self.client.get("/face/attendance")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"CS101", res.data)
        self.assertIn(b"CS202", res.data)

    def test_api_register_validation_errors(self):
        self._login_as(self.admin_id, "admin", "Admin User")

        res = self.client.post("/face/api/register", json={"image": _make_base64_data_url()})
        self.assertEqual(res.status_code, 400)

        res = self.client.post("/face/api/register", json={"student_id": "abc", "image": _make_base64_data_url()})
        self.assertEqual(res.status_code, 400)

        res = self.client.post("/face/api/register", json={"student_id": 99999, "image": _make_base64_data_url()})
        self.assertEqual(res.status_code, 404)

    @patch("face_module.face_routes.extract_single_face_encoding")
    def test_api_register_webcam_and_reupload_updates_row(self, mock_extract):
        self._login_as(self.teacher_id, "teacher", "Prof. Sara")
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

        rows = db_module.query("SELECT * FROM face_data WHERE student_id = ?", (self.student1_id,))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["image_path"], f"faces/student_{self.student1_id}.jpg")

    @patch("face_module.face_routes.match_face_in_frame")
    def test_api_recognize_unmatched_and_not_enrolled(self, mock_match):
        self._login_as(self.teacher_id, "teacher", "Prof. Sara")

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
        self._login_as(self.teacher_id, "teacher", "Prof. Sara")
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


if __name__ == "__main__":
    unittest.main()