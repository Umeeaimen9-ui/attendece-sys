from datetime import datetime
from flask import Blueprint, abort, render_template, request, session

from authentication.decorators import role_required
from database.db import query

student_bp = Blueprint("student", __name__)

LOW_ATTENDANCE_THRESHOLD = 75.0


def _get_student_profile(student_id):
    """Fetch student user details and face registration status."""
    student = query(
        "SELECT id, username, full_name, email, created_at FROM users WHERE id = ? AND role = 'student'",
        (student_id,),
        one=True,
    )
    if not student:
        abort(404)

    face_record = query(
        "SELECT image_path, registered_at FROM face_data WHERE student_id = ?",
        (student_id,),
        one=True,
    )
    return student, face_record


def _get_subject_attendance_stats(student_id):
    """Return enrolled subjects with present count, total classes, and percentage."""
    rows = query(
        """
        SELECT
            s.id,
            s.code,
            s.name,
            u.full_name AS teacher_name,
            (
                SELECT COUNT(DISTINCT a_all.attendance_date)
                FROM attendance a_all
                WHERE a_all.subject_id = s.id
            ) AS total_classes,
            (
                SELECT COUNT(*)
                FROM attendance a_stu
                WHERE a_stu.subject_id = s.id
                  AND a_stu.student_id = ?
                  AND a_stu.status = 'present'
            ) AS present_count
        FROM enrollments e
        JOIN subjects s ON s.id = e.subject_id
        LEFT JOIN users u ON u.id = s.teacher_id
        WHERE e.student_id = ?
        ORDER BY s.code
        """,
        (student_id, student_id),
    )

    subjects = []
    overall_present = 0
    overall_total = 0
    low_count = 0

    for row in rows:
        total_classes = row["total_classes"] or 0
        present_count = row["present_count"] or 0
        absent_count = max(0, total_classes - present_count)
        percentage = round((present_count / total_classes) * 100, 1) if total_classes > 0 else 0.0
        is_low = total_classes > 0 and percentage < LOW_ATTENDANCE_THRESHOLD

        if is_low:
            low_count += 1

        overall_present += present_count
        overall_total += total_classes

        subjects.append(
            {
                "id": row["id"],
                "code": row["code"],
                "name": row["name"],
                "teacher_name": row["teacher_name"] or "Not Assigned",
                "total_classes": total_classes,
                "present_count": present_count,
                "absent_count": absent_count,
                "percentage": percentage,
                "is_low": is_low,
            }
        )

    overall_percentage = (
        round((overall_present / overall_total) * 100, 1) if overall_total > 0 else 0.0
    )
    overall = {
        "present_count": overall_present,
        "total_classes": overall_total,
        "percentage": overall_percentage,
        "is_low": overall_total > 0 and overall_percentage < LOW_ATTENDANCE_THRESHOLD,
        "subject_count": len(subjects),
        "low_count": low_count,
    }
    return subjects, overall


@student_bp.route("/")
@role_required("student")
def dashboard():
    """Student Dashboard showing profile, face status, and attendance summary."""
    student_id = session["user_id"]
    student, face_record = _get_student_profile(student_id)
    subjects, overall = _get_subject_attendance_stats(student_id)

    return render_template(
        "student/dashboard.html",
        student=student,
        face_record=face_record,
        subjects=subjects,
        overall=overall,
        threshold=LOW_ATTENDANCE_THRESHOLD,
    )


@student_bp.route("/history")
@role_required("student")
def history():
    """Date-wise attendance log filterable by subject and status."""
    student_id = session["user_id"]
    selected_subject_id = request.args.get("subject_id", type=int)
    selected_status = request.args.get("status", "").strip().lower()
    if selected_status not in ("present", "absent"):
        selected_status = ""

    enrolled_subjects = query(
        """
        SELECT s.id, s.code, s.name
        FROM enrollments e
        JOIN subjects s ON s.id = e.subject_id
        WHERE e.student_id = ?
        ORDER BY s.code
        """,
        (student_id,),
    )

    sql = """
        SELECT a.id, a.attendance_date, a.attendance_time, a.status, a.marked_by,
               s.id AS subject_id, s.code AS subject_code, s.name AS subject_name
        FROM attendance a
        JOIN subjects s ON s.id = a.subject_id
        WHERE a.student_id = ?
    """
    params = [student_id]

    if selected_subject_id:
        sql += " AND a.subject_id = ?"
        params.append(selected_subject_id)

    if selected_status:
        sql += " AND a.status = ?"
        params.append(selected_status)

    sql += " ORDER BY a.attendance_date DESC, a.attendance_time DESC, a.id DESC"
    records = query(sql, tuple(params))

    return render_template(
        "student/history.html",
        records=records,
        enrolled_subjects=enrolled_subjects,
        selected_subject_id=selected_subject_id,
        selected_status=selected_status,
    )


@student_bp.route("/mark-attendance")
@role_required("student")
def mark_attendance():
    """Subject selection page that routes directly to Member 2's face scanner."""
    student_id = session["user_id"]
    _, face_record = _get_student_profile(student_id)
    today = datetime.now().strftime("%Y-%m-%d")

    subjects = query(
        """
        SELECT s.id, s.code, s.name, u.full_name AS teacher_name,
               (
                   SELECT a.status
                   FROM attendance a
                   WHERE a.student_id = ? AND a.subject_id = s.id AND a.attendance_date = ?
                   LIMIT 1
               ) AS today_status
        FROM enrollments e
        JOIN subjects s ON s.id = e.subject_id
        LEFT JOIN users u ON u.id = s.teacher_id
        WHERE e.student_id = ?
        ORDER BY s.code
        """,
        (student_id, today, student_id),
    )

    return render_template(
        "student/mark_attendance.html",
        subjects=subjects,
        face_record=face_record,
        today=today,
    )
