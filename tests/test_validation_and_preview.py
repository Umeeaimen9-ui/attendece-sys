"""Tests for strict user validation, 8-char password limit, and student face preview/registration."""

import base64
import os
from unittest.mock import patch

import cv2
import numpy as np

from authentication.auth_service import create_user
from database.db import execute, query


def _dummy_b64():
    img = np.zeros((80, 80, 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


def _login_session(client, user_id, role, full_name):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["role"] = role
        sess["full_name"] = full_name


def test_user_validation_rules_and_exact_8_char_password(client):
    admin_id = create_user("adm_val", "Pass1234", "Admin User", "admin")
    _login_session(client, admin_id, "admin", "Admin User")

    # Reject special chars in full name, invalid email, and 7-char or 9-char password
    res = client.post(
        "/admin/users/student/add",
        data={
            "username": "2024-CS-55",
            "full_name": "Ali@123!",
            "email": "bad@email",
            "password": "short77",
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert b"Invalid input, registration failed" in res.data
    assert b"no numbers or special characters" in res.data
    assert b"valid full email address" in res.data
    assert b"exactly 8 characters" in res.data

    # Reject 9-char password
    res9 = client.post(
        "/admin/users/student/add",
        data={
            "username": "2024-CS-55",
            "full_name": "Ali Raza",
            "email": "ali.raza@university.edu.pk",
            "password": "123456789",
        },
        follow_redirects=True,
    )
    assert b"exactly 8 characters" in res9.data

    # Accept valid full name, full email, and exact 8-char password
    res_ok = client.post(
        "/admin/users/student/add",
        data={
            "username": "2024-CS-55",
            "full_name": "Ali Raza",
            "email": "ali.raza@university.edu.pk",
            "password": "Pass1234",
        },
        follow_redirects=True,
    )
    assert res_ok.status_code == 200
    assert b"added successfully" in res_ok.data


def test_user_form_ui_labels_and_face_preview_elements(client):
    admin_id = create_user("adm_ui1", "Pass1234", "Admin UI", "admin")
    _login_session(client, admin_id, "admin", "Admin UI")

    form_html = client.get("/admin/users/student/add").data
    assert b"Initial Password" not in form_html
    assert b"togglePasswordBtn" in form_html

    reg_html = client.get("/face/register").data
    assert b"Capture Preview" in reg_html
    assert b"Retake" in reg_html
    assert b"Confirm &amp; Register Face" in reg_html


@patch("face_module.face_routes.extract_single_face_encoding")
def test_student_can_register_own_face_only(mock_extract, client):
    mock_extract.return_value = (np.ones(128, dtype=np.float32).tobytes(), None)
    s1 = create_user("2024-CS-61", "Pass1234", "Student One", "student")
    s2 = create_user("2024-CS-62", "Pass1234", "Student Two", "student")

    _login_session(client, s1, "student", "Student One")

    # Student cannot register another student's face
    res_forbidden = client.post(
        "/face/api/register",
        json={"student_id": s2, "image": _dummy_b64()},
    )
    assert res_forbidden.status_code == 403

    # Student can register/recapture their own face
    res_own = client.post(
        "/face/api/register",
        json={"student_id": s1, "image": _dummy_b64()},
    )
    assert res_own.status_code == 200
    assert res_own.get_json()["success"] is True
    assert len(query("SELECT * FROM face_data WHERE student_id = ?", (s1,))) == 1

    img_path = os.path.join(client.application.root_path, "static", "faces", f"student_{s1}.jpg")
    if os.path.exists(img_path):
        os.remove(img_path)
    execute("DELETE FROM face_data")