import sqlite3
from flask import Blueprint, render_template, request, redirect, session, flash, abort
from werkzeug.security import generate_password_hash

from database.db import query, execute
from authentication.auth_service import create_user, validate_user_input

admin_bp = Blueprint("admin", __name__)


# Guard running before every route in admin blueprint: Only authenticated admins allowed
@admin_bp.before_request
def admin_only():
    if "user_id" not in session:
        return redirect("/login")
    if session.get("role") != "admin":
        abort(403)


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
    users = query("SELECT * FROM users WHERE role = ? ORDER BY full_name", (role,))
    return render_template("admin/users.html", users=users, role=role)


@admin_bp.route("/users/<role>/add", methods=["GET", "POST"])
def user_add(role):
    check_role(role)
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip() or None

        errors = validate_user_input(
            username=username,
            password=password,
            full_name=full_name,
            role=role,
            email=email,
            check_unique=True,
        )
        if errors:
            flash("Invalid input, registration failed. Please fix the highlighted field(s).", "danger")
            return render_template(
                "admin/user_form.html",
                role=role,
                errors=errors,
                form_data={
                    "username": username,
                    "full_name": full_name,
                    "email": email or "",
                },
            )

        try:
            create_user(
                username=username,
                password=password,
                full_name=full_name,
                role=role,
                email=email,
            )
            flash(f"{role.capitalize()} '{full_name}' added successfully.", "success")
            return redirect(f"/admin/users/{role}")
        except ValueError as e:
            flash(f"Invalid input, registration failed: {e}", "danger")
            return render_template(
                "admin/user_form.html",
                role=role,
                errors=errors,
                form_data={
                    "username": username,
                    "full_name": full_name,
                    "email": email or "",
                },
            )
    return render_template("admin/user_form.html", role=role, errors={}, form_data={})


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


@admin_bp.route("/users/<int:user_id>/reset", methods=["POST"])
def user_reset(user_id):
    user = query("SELECT * FROM users WHERE id = ?", (user_id,), one=True)
    if not user or user["role"] == "admin":
        abort(404)
    new_pw = request.form.get("new_password", "")
    if len(new_pw) != 8:
        flash("Invalid input: Password must be exactly 8 characters long.", "danger")
    else:
        execute("UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(new_pw), user_id))
        flash(f"Password reset for '{user['full_name']}'.", "success")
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
    if request.method == "POST":
        code = request.form.get("code", "").strip().upper()
        name = request.form.get("name", "").strip()
        teacher_id = request.form.get("teacher_id") or None
        try:
            execute("INSERT INTO subjects (code, name, teacher_id) VALUES (?, ?, ?)",
                    (code, name, teacher_id))
            flash(f"Subject '{code} - {name}' created successfully.", "success")
            return redirect("/admin/subjects")
        except sqlite3.IntegrityError:
            flash(f"Subject code '{code}' already exists.", "danger")
    return render_template("admin/subject_form.html", subject=None, teachers=get_teachers())


@admin_bp.route("/subjects/<int:subject_id>/edit", methods=["GET", "POST"])
def subject_edit(subject_id):
    subject = query("SELECT * FROM subjects WHERE id = ?", (subject_id,), one=True)
    if not subject:
        abort(404)
    if request.method == "POST":
        code = request.form.get("code", "").strip().upper()
        name = request.form.get("name", "").strip()
        teacher_id = request.form.get("teacher_id") or None
        try:
            execute("UPDATE subjects SET code=?, name=?, teacher_id=? WHERE id=?",
                    (code, name, teacher_id, subject_id))
            flash("Subject updated successfully.", "success")
            return redirect("/admin/subjects")
        except sqlite3.IntegrityError:
            flash(f"Subject code '{code}' already exists.", "danger")
    return render_template("admin/subject_form.html", subject=subject, teachers=get_teachers())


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