import os

from flask import Blueprint, render_template, request, redirect, session, flash, url_for

from authentication.auth_service import (
    MIN_PASSWORD_LENGTH,
    RESET_TOKEN_TTL_MINUTES,
    authenticate,
    create_password_reset_token,
    find_users_for_reset,
    get_valid_reset_token,
    reset_password_with_token,
)
from authentication.email_service import send_email

auth_bp = Blueprint("auth", __name__)

# Landing page URL per user role
ROLE_HOME = {
    "admin": "/admin/",
    "teacher": "/teacher/",
    "student": "/student/",
}


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = authenticate(username, password)
        if user is None:
            flash("Invalid username or password, or account is deactivated.", "danger")
            return render_template("login.html"), 401

        # Set session keys agreed upon with team
        session.clear()
        session["user_id"] = user["id"]
        session["role"] = user["role"]
        session["full_name"] = user["full_name"]
        session["username"] = user["username"]

        flash(f"Welcome back, {user['full_name']}!", "success")
        return redirect(ROLE_HOME.get(user["role"], "/login"))

    return render_template("login.html")


@auth_bp.route("/logout")
def logout():
    session.clear()
    flash("You have been successfully logged out.", "info")
    return redirect("/login")


def _reset_link(token):
    """Build an absolute reset URL; APP_BASE_URL overrides the host behind proxies."""
    base_url = os.environ.get("APP_BASE_URL", "").rstrip("/")
    if base_url:
        return f"{base_url}{url_for('auth.reset_password', token=token)}"
    return url_for("auth.reset_password", token=token, _external=True)


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip()
        if not identifier:
            flash("Please enter your username, roll number or email.", "warning")
            return render_template("forgot_password.html"), 400

        for user in find_users_for_reset(identifier):
            if not user["email"]:
                continue  # No address on file: user must ask an administrator
            token = create_password_reset_token(user["id"])
            body = (
                f"Hello {user['full_name']},\n\n"
                f"A password reset was requested for your account '{user['username']}'.\n"
                f"Open the link below to choose a new password. "
                f"It expires in {RESET_TOKEN_TTL_MINUTES} minutes and can be used once.\n\n"
                f"{_reset_link(token)}\n\n"
                "If you did not request this, you can ignore this email.\n"
            )
            send_email(user["email"], "Password reset - Attendance System", body)

        # Same response whether or not an account matched, so accounts cannot be enumerated
        flash(
            "If an account with a registered email matches, a password reset link has been sent. "
            "If you have no email on file, please contact your administrator.",
            "info",
        )
        return redirect("/login")

    return render_template("forgot_password.html")


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    if get_valid_reset_token(token) is None:
        flash("This password reset link is invalid or has expired. Please request a new one.", "danger")
        return redirect("/forgot-password")

    if request.method == "POST":
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        if password != confirm:
            flash("Passwords do not match.", "danger")
            return render_template("reset_password.html", min_length=MIN_PASSWORD_LENGTH), 400
        try:
            reset_password_with_token(token, password)
        except ValueError as exc:
            flash(str(exc), "danger")
            return render_template("reset_password.html", min_length=MIN_PASSWORD_LENGTH), 400

        session.clear()
        flash("Your password has been reset. Please sign in with your new password.", "success")
        return redirect("/login")

    return render_template("reset_password.html", min_length=MIN_PASSWORD_LENGTH)
