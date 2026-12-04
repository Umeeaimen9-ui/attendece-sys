"""Teacher portal routes for attendance viewing, editing, and export."""

from datetime import date, datetime
from flask import (
    Blueprint,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from authentication.decorators import role_required
from database.db import execute, query
from teacher.excel_export import build_attendance_workbook

teacher_bp = Blueprint("teacher", __name__)

XLSX_PREFIX = "application/vnd.openxmlformats-officedocument"
XLSX_MIME = f"{XLSX_PREFIX}.spreadsheetml.sheet"


def _get_teacher_subjects(teacher_id):
    """Return subjects taught by the teacher with today's stats."""
    sql = """
        SELECT
            s.id,
            s.code,
            s.name,
            (
                SELECT COUNT(*)
                FROM enrollments e
                WHERE e.subject_id = s.id
            ) AS student_count,
            (
                SELECT COUNT(*)
                FROM attendance a
                WHERE a.subject_id = s.id
                  AND a.attendance_date = ?
                  AND a.status = 'present'
            ) AS present_today
        FROM subjects s
        WHERE s.teacher_id = ?
        ORDER BY s.code ASC
    """
    return query(sql, (date.today().isoformat(), teacher_id))


def _get_owned_subject(subject_id, teacher_id):
    """Fetch subject only if it is assigned to the given teacher."""
    sql = (
        "SELECT id, code, name, teacher_id FROM subjects "
        "WHERE id = ? AND teacher_id = ?"
    )
    return query(sql, (subject_id, teacher_id), one=True)


def _parse_iso_date(value, fallback):
    """Parse YYYY-MM-DD string or return fallback."""
    if not value:
        return fallback
    try:
        parsed = datetime.strptime(value.strip(), "%Y-%m-%d").date()
        return parsed.isoformat()
    except ValueError:
        return fallback


def _fetch_day_records(subject_id, attendance_date):
    """Return all active enrolled students and their status for a date."""
    sql = """
        SELECT
            u.id AS student_id,
            u.username,
            u.full_name,
            a.id AS attendance_id,
            a.attendance_date,
            a.attendance_time,
            a.status,
            a.marked_by
        FROM enrollments e
        JOIN users u ON u.id = e.student_id
        LEFT JOIN attendance a
            ON a.student_id = u.id
           AND a.subject_id = e.subject_id
           AND a.attendance_date = ?
        WHERE e.subject_id = ?
          AND u.role = 'student'
          AND u.is_active = 1
        ORDER BY u.full_name ASC
    """
    return query(sql, (attendance_date, subject_id))


def _fetch_range_records(subject_id, start_date, end_date):
    """Return recorded attendance rows within a date range."""
    sql = """
        SELECT
            u.username,
            u.full_name,
            a.attendance_date,
            a.attendance_time,
            a.status,
            a.marked_by
        FROM attendance a
        JOIN users u ON u.id = a.student_id
        WHERE a.subject_id = ?
          AND a.attendance_date BETWEEN ? AND ?
        ORDER BY a.attendance_date DESC, u.full_name ASC
    """
    return query(sql, (subject_id, start_date, end_date))


def _validate_mark_form(teacher_id):
    """Validate manual mark/edit form data and return (payload, error)."""
    subject_id = request.form.get("subject_id", type=int)
    student_id = request.form.get("student_id", type=int)
    att_date = _parse_iso_date(request.form.get("attendance_date"), None)
    status = (request.form.get("status") or "").strip().lower()
    reason = " ".join((request.form.get("reason") or "").strip().split())

    error = None
    if not subject_id or not student_id or not att_date:
        error = "Invalid attendance submission."
    elif not _get_owned_subject(subject_id, teacher_id):
        error = "Unauthorized: you do not teach this subject."
    elif status not in ("present", "absent"):
        error = "Status must be 'present' or 'absent'."
    elif not reason:
        error = "Reason is required when manually editing attendance."
    elif len(reason) < 3:
        error = "Reason must be at least 3 characters long."
    elif len(reason) > 250:
        error = "Reason cannot exceed 250 characters."
    else:
        enroll_sql = """
            SELECT 1
            FROM enrollments e
            JOIN users u ON u.id = e.student_id
            WHERE e.student_id = ?
              AND e.subject_id = ?
              AND u.role = 'student'
              AND u.is_active = 1
        """
        if not query(enroll_sql, (student_id, subject_id), one=True):
            error = "Student is not enrolled in this subject."

    payload = {
        "subject_id": subject_id,
        "student_id": student_id,
        "attendance_date": att_date,
        "status": status,
        "reason": reason,
    }
    return payload, error


def _apply_mark_change(payload, teacher_id):
    """Insert or update attendance and write an audit log entry."""
    now_time = datetime.now().strftime("%H:%M:%S")
    find_sql = """
        SELECT id, status
        FROM attendance
        WHERE student_id = ? AND subject_id = ? AND attendance_date = ?
    """
    params = (
        payload["student_id"],
        payload["subject_id"],
        payload["attendance_date"],
    )
    existing = query(find_sql, params, one=True)
    new_status = payload["status"]

    if existing is None:
        insert_sql = """
            INSERT INTO attendance (
                student_id, subject_id, attendance_date,
                attendance_time, status, marked_by
            )
            VALUES (?, ?, ?, ?, ?, 'manual')
        """
        att_id = execute(insert_sql, (*params, now_time, new_status))
        old_status = "not_marked"
        msg = f"Marked attendance as {new_status.title()}."
    elif existing["status"] == new_status:
        return f"No change made: already {new_status}.", "info"
    else:
        att_id = existing["id"]
        old_status = existing["status"]
        update_sql = """
            UPDATE attendance
            SET status = ?, attendance_time = ?, marked_by = 'manual'
            WHERE id = ?
        """
        execute(update_sql, (new_status, now_time, att_id))
        msg = f"Updated: {old_status.title()} to {new_status.title()}."

    log_sql = """
        INSERT INTO attendance_edit_log (
            attendance_id, edited_by, old_status, new_status, reason
        )
        VALUES (?, ?, ?, ?, ?)
    """
    log_params = (
        att_id,
        teacher_id,
        old_status,
        new_status,
        payload["reason"],
    )
    execute(log_sql, log_params)
    return msg, "success"


def _fetch_audit_logs(teacher_id, subject_id):
    """Return manual edit history filtered by teacher and optional subject."""
    sql = """
        SELECT
            l.id,
            l.old_status,
            l.new_status,
            l.reason,
            l.edited_at,
            a.attendance_date,
            s.code AS subject_code,
            s.name AS subject_name,
            stu.username AS student_username,
            stu.full_name AS student_name,
            ed.full_name AS edited_by_name
        FROM attendance_edit_log l
        JOIN attendance a ON a.id = l.attendance_id
        JOIN subjects s ON s.id = a.subject_id
        JOIN users stu ON stu.id = a.student_id
        JOIN users ed ON ed.id = l.edited_by
        WHERE s.teacher_id = ?
    """
    params = [teacher_id]
    if subject_id:
        sql += " AND s.id = ?"
        params.append(subject_id)
    sql += " ORDER BY l.edited_at DESC, l.id DESC"
    return query(sql, tuple(params))


@teacher_bp.route("/")
@role_required("teacher")
def dashboard():
    """Render the teacher dashboard with assigned subjects."""
    teacher_id = session["user_id"]
    subjects = _get_teacher_subjects(teacher_id)
    return render_template(
        "teacher/dashboard.html",
        subjects=subjects,
        today=date.today().isoformat(),
    )


@teacher_bp.route("/attendance")
@teacher_bp.route("/attendance/<int:subject_id>")
@role_required("teacher")
def view_attendance(subject_id=None):
    """Render attendance records filtered by subject and date."""
    teacher_id = session["user_id"]
    subjects = _get_teacher_subjects(teacher_id)
    today_str = date.today().isoformat()

    if not subjects:
        flash("No subjects are assigned to your account yet.", "warning")
        empty = {"total": 0, "present": 0, "absent": 0, "not_marked": 0}
        return render_template(
            "teacher/attendance.html",
            subjects=[],
            selected_subject=None,
            selected_date=today_str,
            records=[],
            summary=empty,
        )

    arg_id = request.args.get("subject_id", type=int)
    chosen_id = arg_id or subject_id or subjects[0]["id"]
    selected_subject = _get_owned_subject(chosen_id, teacher_id)
    if not selected_subject:
        flash("Subject not found or not assigned to you.", "danger")
        return redirect(url_for("teacher.dashboard"))

    raw_date = (request.args.get("date") or "").strip()
    selected_date = _parse_iso_date(raw_date, None)
    if raw_date and not selected_date:
        flash("Invalid date format provided. Showing today's records.", "warning")
    if not selected_date:
        selected_date = today_str
    records = _fetch_day_records(selected_subject["id"], selected_date)

    summary = {
        "total": len(records),
        "present": sum(1 for r in records if r["status"] == "present"),
        "absent": sum(1 for r in records if r["status"] == "absent"),
        "not_marked": sum(1 for r in records if r["status"] is None),
    }
    return render_template(
        "teacher/attendance.html",
        subjects=subjects,
        selected_subject=selected_subject,
        selected_date=selected_date,
        records=records,
        summary=summary,
    )


@teacher_bp.route("/attendance/mark", methods=["POST"])
@role_required("teacher")
def mark_attendance():
    """Handle manual attendance marking or editing with audit logging."""
    teacher_id = session["user_id"]
    payload, error = _validate_mark_form(teacher_id)

    if error:
        flash(error, "danger")
        if payload["subject_id"] and payload["attendance_date"]:
            target = url_for(
                "teacher.view_attendance",
                subject_id=payload["subject_id"],
                date=payload["attendance_date"],
            )
            return redirect(target)
        return redirect(url_for("teacher.dashboard"))

    msg, category = _apply_mark_change(payload, teacher_id)
    flash(msg, category)
    target = url_for(
        "teacher.view_attendance",
        subject_id=payload["subject_id"],
        date=payload["attendance_date"],
    )
    return redirect(target)


@teacher_bp.route("/audit-log")
@role_required("teacher")
def audit_log():
    """Render the manual attendance edit audit log."""
    teacher_id = session["user_id"]
    subjects = _get_teacher_subjects(teacher_id)
    subject_id = request.args.get("subject_id", type=int)
    logs = _fetch_audit_logs(teacher_id, subject_id)

    return render_template(
        "teacher/audit_log.html",
        subjects=subjects,
        selected_subject_id=subject_id,
        logs=logs,
    )


@teacher_bp.route("/export")
@role_required("teacher")
def export_excel():
    """Export attendance report as a formatted .xlsx file."""
    teacher_id = session["user_id"]
    subject_id = request.args.get("subject_id", type=int)
    if not subject_id:
        flash("Please choose a subject to export.", "warning")
        return redirect(url_for("teacher.dashboard"))

    subject = _get_owned_subject(subject_id, teacher_id)
    if not subject:
        flash("Subject not found or unauthorized.", "danger")
        return redirect(url_for("teacher.dashboard"))

    today_str = date.today().isoformat()
    raw_date = (request.args.get("date") or "").strip()
    raw_start = (request.args.get("start_date") or "").strip()
    raw_end = (request.args.get("end_date") or "").strip()

    single_date = _parse_iso_date(raw_date, None) if raw_date else today_str
    if raw_date and not single_date:
        flash("Invalid date format for Excel export.", "danger")
        return redirect(url_for("teacher.view_attendance", subject_id=subject_id))

    start_date = _parse_iso_date(raw_start, None) if raw_start else single_date
    end_date = _parse_iso_date(raw_end, None) if raw_end else single_date
    if (raw_start and not start_date) or (raw_end and not end_date):
        flash("Invalid start or end date format for Excel export.", "danger")
        return redirect(url_for("teacher.view_attendance", subject_id=subject_id))

    if start_date > end_date:
        flash("Start date cannot be after end date.", "danger")
        return redirect(url_for("teacher.view_attendance", subject_id=subject_id))

    code = subject["code"]
    if start_date == end_date:
        rows = _fetch_day_records(subject_id, start_date)
        filename = f"attendance_{code}_{start_date}.xlsx"
    else:
        rows = _fetch_range_records(subject_id, start_date, end_date)
        filename = f"attendance_{code}_{start_date}_to_{end_date}.xlsx"

    wb_io = build_attendance_workbook(rows, subject, start_date, end_date)
    return send_file(
        wb_io,
        as_attachment=True,
        download_name=filename,
        mimetype=XLSX_MIME,
    )
