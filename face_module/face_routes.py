"""Flask Blueprint routes for face registration and attendance marking."""

import os
import sqlite3
from datetime import datetime
from flask import Blueprint, current_app, jsonify, render_template, request, session

from authentication.decorators import login_required
from database.db import execute, query
from face_module.face_utils import (
    decode_base64_image,
    decode_image_from_bytes,
    extract_single_face_encoding,
    match_face_in_frame,
    save_student_face_image,
)

face_bp = Blueprint("face", __name__, url_prefix="/face")


@face_bp.route("/register", methods=["GET"])
@login_required
def register_page():
    """Show student face registration status (students see only their own account)."""
    role = session.get("role")
    user_id = session.get("user_id")

    if role == "student":
        students = query(
            """
            SELECT u.id, u.username, u.full_name, u.email,
                   fd.image_path, fd.registered_at
            FROM users u
            LEFT JOIN face_data fd ON fd.student_id = u.id
            WHERE u.id = ? AND u.role = 'student' AND u.is_active = 1
            """,
            (user_id,),
        )
    elif role in ("admin", "teacher"):
        students = query(
            """
            SELECT u.id, u.username, u.full_name, u.email,
                   fd.image_path, fd.registered_at
            FROM users u
            LEFT JOIN face_data fd ON fd.student_id = u.id
            WHERE u.role = 'student' AND u.is_active = 1
            ORDER BY u.username
            """
        )
    else:
        return jsonify({"success": False, "message": "Forbidden"}), 403

    return render_template("face_module/register_face.html", students=students)


@face_bp.route("/api/register", methods=["POST"])
@login_required
def api_register_face():
    """Register or update a student's face encoding from webcam or uploaded image."""
    if request.is_json:
        data = request.get_json(silent=True) or {}
        student_id = data.get("student_id")
        image_data = data.get("image")
        bgr_image = decode_base64_image(image_data) if image_data else None
    else:
        student_id = request.form.get("student_id")
        uploaded_file = request.files.get("image")
        bgr_image = (
            decode_image_from_bytes(uploaded_file.read())
            if uploaded_file and uploaded_file.filename
            else None
        )

    if not student_id:
        return jsonify({"success": False, "message": "Invalid input, registration failed: Please select a student."}), 400

    try:
        student_id = int(student_id)
    except ValueError:
        return jsonify({"success": False, "message": "Invalid input, registration failed: Invalid student ID."}), 400

    role = session.get("role")
    if role == "student" and student_id != session.get("user_id"):
        return jsonify({"success": False, "message": "Students can only register or recapture their own face."}), 403
    if role not in ("admin", "teacher", "student"):
        return jsonify({"success": False, "message": "Forbidden."}), 403

    student = query(
        "SELECT id, username, full_name FROM users WHERE id = ? AND role = 'student'",
        (student_id,),
        one=True,
    )
    if not student:
        return jsonify({"success": False, "message": "Invalid input, registration failed: Student not found."}), 404

    encoding_bytes, error = extract_single_face_encoding(bgr_image)
    if error:
        return jsonify({"success": False, "message": f"Invalid input, registration failed: {error}"}), 400

    faces_dir = os.path.join(current_app.root_path, "static", "faces")
    image_rel_path = save_student_face_image(bgr_image, student_id, faces_dir)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    execute(
        """
        INSERT INTO face_data (student_id, encoding, image_path, registered_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(student_id) DO UPDATE SET
            encoding = excluded.encoding,
            image_path = excluded.image_path,
            registered_at = excluded.registered_at
        """,
        (student_id, sqlite3.Binary(encoding_bytes), image_rel_path, now_str),
    )

    return jsonify(
        {
            "success": True,
            "message": f"Face registered successfully for {student['full_name']} ({student['username']}).",
            "image_path": image_rel_path,
        }
    )


@face_bp.route("/attendance", methods=["GET"])
@login_required
def attendance_page():
    """Display live face-recognition attendance scanner for a selected subject."""
    role = session.get("role")
    user_id = session.get("user_id")
    selected_subject_id = request.args.get("subject_id", type=int)

    if role == "teacher":
        subjects = query(
            "SELECT id, code, name FROM subjects WHERE teacher_id = ? ORDER BY code",
            (user_id,),
        )
    elif role == "student":
        subjects = query(
            """
            SELECT s.id, s.code, s.name
            FROM subjects s
            JOIN enrollments e ON e.subject_id = s.id
            WHERE e.student_id = ?
            ORDER BY s.code
            """,
            (user_id,),
        )
    else:
        subjects = query("SELECT id, code, name FROM subjects ORDER BY code")

    return render_template(
        "face_module/mark_attendance.html",
        subjects=subjects,
        selected_subject_id=selected_subject_id,
    )


@face_bp.route("/api/recognize", methods=["POST"])
@login_required
def api_recognize_attendance():
    """Recognize face from webcam frame and mark attendance in SQLite."""
    data = request.get_json(silent=True) or {}
    subject_id = data.get("subject_id")
    image_data = data.get("image")

    if not subject_id or not image_data:
        return jsonify({"success": False, "message": "Subject and camera frame are required."}), 400

    try:
        subject_id = int(subject_id)
    except ValueError:
        return jsonify({"success": False, "message": "Invalid subject ID."}), 400

    bgr_image = decode_base64_image(image_data)

    stored_records = query(
        """
        SELECT fd.student_id, fd.encoding, u.username, u.full_name
        FROM face_data fd
        JOIN users u ON u.id = fd.student_id
        WHERE u.role = 'student' AND u.is_active = 1
        """
    )

    result = match_face_in_frame(bgr_image, stored_records)
    if not result["matched"]:
        return jsonify({"success": True, "status": "unmatched", **result})

    student_id = result["student_id"]
    student_name = result["full_name"]
    roll_no = result["username"]

    enrolled = query(
        "SELECT 1 FROM enrollments WHERE student_id = ? AND subject_id = ?",
        (student_id, subject_id),
        one=True,
    )
    if not enrolled:
        return jsonify(
            {
                "success": True,
                "status": "not_enrolled",
                "box": result["box"],
                "student_name": student_name,
                "roll_no": roll_no,
                "message": f"{student_name} ({roll_no}) is not enrolled in this subject.",
            }
        )

    today = datetime.now().strftime("%Y-%m-%d")
    current_time = datetime.now().strftime("%H:%M:%S")

    existing = query(
        """
        SELECT id, attendance_time, status
        FROM attendance
        WHERE student_id = ? AND subject_id = ? AND attendance_date = ?
        """,
        (student_id, subject_id, today),
        one=True,
    )
    if existing:
        return jsonify(
            {
                "success": True,
                "status": "already_marked",
                "box": result["box"],
                "student_name": student_name,
                "roll_no": roll_no,
                "confidence": result["confidence"],
                "message": f"Already marked today for {student_name} ({roll_no}).",
            }
        )

    try:
        execute(
            """
            INSERT INTO attendance (student_id, subject_id, attendance_date, attendance_time, status, marked_by)
            VALUES (?, ?, ?, ?, 'present', 'face')
            """,
            (student_id, subject_id, today, current_time),
        )
    except sqlite3.IntegrityError:
        return jsonify(
            {
                "success": True,
                "status": "already_marked",
                "box": result["box"],
                "student_name": student_name,
                "roll_no": roll_no,
                "confidence": result["confidence"],
                "message": f"Already marked today for {student_name} ({roll_no}).",
            }
        )

    return jsonify(
        {
            "success": True,
            "status": "marked",
            "box": result["box"],
            "student_name": student_name,
            "roll_no": roll_no,
            "confidence": result["confidence"],
            "time": current_time,
            "message": f"Attendance marked! Welcome, {student_name} ({roll_no}).",
        }
    )