"""Admin panel routes for managing students, teachers, subjects, and enrollments."""

import os
import re
import sqlite3
from datetime import datetime
from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
)

from authentication.auth_service import (
    create_user,
    get_user_by_username,
    update_user_profile,
    validate_email,
    validate_full_name,
    validate_password,
    validate_username,
)
from database.db import execute, query
from face_module.face_utils import (
    decode_base64_image,
    decode_image_from_bytes,
    extract_single_face_encoding,
    save_student_face_image,
)

admin_bp = Blueprint("admin", __name__)

SUBJECT_CODE_PATTERN = re.compile(r"^(?=.*[A-Z])(?=.*\d)[A-Z0-9][A-Z0-9-]{1,13}[A-Z0-9]$")


@admin_bp.before_request
def admin_only():
    """Allow only authenticated admin users into this blueprint."""
    if "user_id" not in session:
        return redirect("/login")
    if session.get("role") != "admin":
        abort(403)


def _validate_subject_input(code, name, teacher_id):
    """Validate subject code, subject name, and optional teacher assignment."""
    cleaned_code = (code or "").strip().upper()
    cleaned_name = " ".join((name or "").strip().split())

    if not SUBJECT_CODE_PATTERN.match(cleaned_code):
        raise ValueError(
            "Subject code must be 3 to 15 characters (letters, numbers, optional '-'), "
            "and contain both letters and numbers (e.g., CS101 or CS-101)."
        )
    if len(cleaned_name) < 3 or len(cleaned_name) > 100 or not re.search(r"[A-Za-z].*[A-Za-z]", cleaned_name):
        raise ValueError("Subject name must be 3 to 100 characters and contain valid letters.")

    cleaned_teacher_id = None
    if teacher_id:
        teacher = query(
            "SELECT id FROM users WHERE id = ? AND role = 'teacher' AND is_active = 1",
            (teacher_id,),
            one=True,
        )
        if not teacher:
            raise ValueError("Selected teacher is invalid or inactive.")
        cleaned_teacher_id = teacher["id"]

    return cleaned_code, cleaned_name, cleaned_teacher_id


def _extract_optional_face_from_form():
    """Return (encoding_bytes, bgr_image) if a face image was provided, else (None, None)."""
    webcam_data = (request.form.get("face_image_data") or "").strip()
    uploaded_file = request.files.get("face_image")

    bgr_image = None
    if webcam_data:
        bgr_image = decode_base64_image(webcam_data)
    elif uploaded_file and uploaded_file.filename:
        bgr_image = decode_image_from_bytes(uploaded_file.read())
    else:
        return None, None

    if bgr_image is None:
        raise ValueError("Invalid face image provided. Please recapture or upload a valid JPG/PNG photo.")

    encoding_bytes, error = extract_single_face_encoding(bgr_image)
    if error:
        raise ValueError(f"Face registration error: {error}")

    return encoding_bytes, bgr_image


# ---------- Dashboard ----------
@admin_bp.route("/")
def dashboard():
    student_count = query("SELECT COUNT(*) c FROM users WHERE role='student'", one=True)["c"]
    teacher_count = query("SELECT COUNT(*) c FROM users WHERE role='teacher'", one=True)["c"]
    subject_count = query("SELECT COUNT(*) c FROM subjects", one=True)["c"]
    attendance_count = query("SELECT COUNT(*) c FROM attendance", one=True)["c"]

    counts = {
        "students": student_count,
        "teachers": teacher_count,
        "subjects": subject_count,
        "attendance": attendance_count,
    }
    return render_template("admin/dashboard.html", counts=counts)


# ---------- Students & Teachers Management ----------
def check_role(role):
    if role not in ("student", "teacher"):
        abort(404)


@admin_bp.route("/users/<role>")
def users_list(role):
    check_role(role)
    if role == "student":
        users = query(
            """
            SELECT u.*, fd.image_path AS face_image_path
            FROM users u
            LEFT JOIN face_data fd ON fd.student_id = u.id
            WHERE u.role = 'student'
            ORDER BY u.full_name
            """
        )
    else:
        users = query("SELECT * FROM users WHERE role = 'teacher' ORDER BY full_name")
    return render_template("admin/users.html", users=users, role=role)


@admin_bp.route("/users/<role>/add", methods=["GET", "POST"])
def user_add(role):
    check_role(role)
    form_data = {}
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip()
        form_data = {"username": username, "full_name": full_name, "email": email}

        try:
            cleaned_username = validate_username(username, role)
            validate_full_name(full_name)
            validate_email(email, required=True)
            validate_password(password)
            if get_user_by_username(cleaned_username):
                raise ValueError(f"Username '{cleaned_username}' already exists.")

            encoding_bytes, bgr_image = (None, None)
            if role == "student":
                encoding_bytes, bgr_image = _extract_optional_face_from_form()

            user_id = create_user(
                username=username,
                password=password,
                full_name=full_name,
                role=role,
                email=email,
                require_email=True,
            )

            if role == "student" and encoding_bytes is not None:
                faces_dir = os.path.join(current_app.root_path, "static", "faces")
                image_rel_path = save_student_face_image(bgr_image, user_id, faces_dir)
                now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                execute(
                    """
                    INSERT INTO face_data (student_id, encoding, image_path, registered_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (user_id, sqlite3.Binary(encoding_bytes), image_rel_path, now_str),
                )
                flash(f"Student '{full_name}' added and face registered successfully.", "success")
            else:
                flash(f"{role.capitalize()} '{full_name}' added successfully.", "success")
            return redirect(f"/admin/users/{role}")
        except ValueError as e:
            flash(str(e), "danger")
    return render_template("admin/user_form.html", role=role, user=None, form_data=form_data)


@admin_bp.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
def user_edit(user_id):
    user = query("SELECT * FROM users WHERE id = ?", (user_id,), one=True)
    if not user or user["role"] == "admin":
        abort(404)

    role = user["role"]
    form_data = {
        "username": user["username"],
        "full_name": user["full_name"],
        "email": user["email"] or "",
    }
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip()
        form_data = {"username": username, "full_name": full_name, "email": email}
        try:
            update_user_profile(user_id, username, full_name, email, require_email=True)
            flash(f"{role.capitalize()} profile updated successfully.", "success")
            return redirect(f"/admin/users/{role}")
        except ValueError as e:
            flash(str(e), "danger")

    return render_template("admin/user_form.html", role=role, user=user, form_data=form_data)


@admin_bp.route("/users/<int:user_id>/toggle", methods=["POST"])
def user_toggle(user_id):
    user = query("SELECT * FROM users WHERE id = ?", (user_id,), one=True)
    if not user or user["role"] == "admin":
        abort(404)
    new_status = 0 if user["is_active"] else 1
    execute("UPDATE users SET is_active = ? WHERE id = ?", (new_status, user_id))
    status_str = "activated" if new_status else "deactivated"
    flash(f"User '{user['full_name']}' has been {status_str}.", "success")
    return redirect(f"/admin/users/{user['role']}")


# ---------- Subjects Management ----------
def get_teachers():
    return query("SELECT id, full_name FROM users WHERE role='teacher' AND is_active=1 ORDER BY full_name")


@admin_bp.route("/subjects")
def subjects_list():
    subjects = query("""
        SELECT s.*, u.full_name AS teacher_name,
               (SELECT COUNT(*) FROM enrollments e WHERE e.subject_id = s.id) AS student_count
        FROM subjects s
        LEFT JOIN users u ON u.id = s.teacher_id
        ORDER BY s.code
    """)
    return render_template("admin/subjects.html", subjects=subjects)


@admin_bp.route("/subjects/add", methods=["GET", "POST"])
def subject_add():
    form_data = {}
    if request.method == "POST":
        raw_code = request.form.get("code", "")
        raw_name = request.form.get("name", "")
        raw_teacher_id = request.form.get("teacher_id") or None
        form_data = {"code": raw_code, "name": raw_name, "teacher_id": raw_teacher_id}
        try:
            code, name, teacher_id = _validate_subject_input(raw_code, raw_name, raw_teacher_id)
            execute(
                "INSERT INTO subjects (code, name, teacher_id) VALUES (?, ?, ?)",
                (code, name, teacher_id),
            )
            flash(f"Subject '{code} - {name}' created successfully.", "success")
            return redirect("/admin/subjects")
        except ValueError as e:
            flash(str(e), "danger")
        except sqlite3.IntegrityError:
            flash(f"Subject code '{raw_code.strip().upper()}' already exists.", "danger")
    return render_template("admin/subject_form.html", subject=None, teachers=get_teachers(), form_data=form_data)


@admin_bp.route("/subjects/<int:subject_id>/edit", methods=["GET", "POST"])
def subject_edit(subject_id):
    subject = query("SELECT * FROM subjects WHERE id = ?", (subject_id,), one=True)
    if not subject:
        abort(404)
    form_data = {
        "code": subject["code"],
        "name": subject["name"],
        "teacher_id": subject["teacher_id"],
    }
    if request.method == "POST":
        raw_code = request.form.get("code", "")
        raw_name = request.form.get("name", "")
        raw_teacher_id = request.form.get("teacher_id") or None
        form_data = {"code": raw_code, "name": raw_name, "teacher_id": raw_teacher_id}
        try:
            code, name, teacher_id = _validate_subject_input(raw_code, raw_name, raw_teacher_id)
            execute(
                "UPDATE subjects SET code=?, name=?, teacher_id=? WHERE id=?",
                (code, name, teacher_id, subject_id),
            )
            flash("Subject updated successfully.", "success")
            return redirect("/admin/subjects")
        except ValueError as e:
            flash(str(e), "danger")
        except sqlite3.IntegrityError:
            flash(f"Subject code '{raw_code.strip().upper()}' already exists.", "danger")
    return render_template("admin/subject_form.html", subject=subject, teachers=get_teachers(), form_data=form_data)


@admin_bp.route("/subjects/<int:subject_id>/delete", methods=["POST"])
def subject_delete(subject_id):
    used = query("SELECT COUNT(*) c FROM attendance WHERE subject_id = ?", (subject_id,), one=True)["c"]
    if used > 0:
        flash("Cannot delete this subject: attendance records already exist for it.", "danger")
    else:
        execute("DELETE FROM enrollments WHERE subject_id = ?", (subject_id,))
        execute("DELETE FROM subjects WHERE id = ?", (subject_id,))
        flash("Subject deleted successfully.", "success")
    return redirect("/admin/subjects")


# ---------- Student Enrollment in Subjects ----------
@admin_bp.route("/subjects/<int:subject_id>/enroll", methods=["GET", "POST"])
def subject_enroll(subject_id):
    subject = query("SELECT * FROM subjects WHERE id = ?", (subject_id,), one=True)
    if not subject:
        abort(404)
    if request.method == "POST":
        selected_ids = request.form.getlist("student_ids")
        execute("DELETE FROM enrollments WHERE subject_id = ?", (subject_id,))
        for sid in selected_ids:
            execute("INSERT INTO enrollments (student_id, subject_id) VALUES (?, ?)", (sid, subject_id))
        flash(f"Enrollments updated for {subject['code']}.", "success")
        return redirect("/admin/subjects")

    students = query("SELECT id, username, full_name FROM users WHERE role='student' AND is_active=1 ORDER BY username")
    enrolled_rows = query("SELECT student_id FROM enrollments WHERE subject_id = ?", (subject_id,))
    enrolled = {r["student_id"] for r in enrolled_rows}
    return render_template("admin/enroll.html", subject=subject, students=students, enrolled=enrolled)
