"""Main application entry point for the attendance system."""

import os
from flask import Flask, redirect, session

from database.db import init_db, query
from authentication.auth_service import create_user
from authentication.auth_routes import auth_bp, ROLE_HOME
from admin.admin_routes import admin_bp
from face_module.face_routes import face_bp
from student.student_routes import student_bp
from teacher.teacher_routes import teacher_bp


def _ensure_default_admin():
    """Create a default admin on fresh startup if no admin exists."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    if query("SELECT id FROM users WHERE role = 'admin'", one=True):
        return

    username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
    password = os.environ.get("ADMIN_PASSWORD", "Admin@12345")
    try:
        create_user(username, password, "System Admin", "admin")
    except ValueError as exc:
        print(f"[WARN] Could not create default admin: {exc}")


def create_app():
    """Create and configure the Flask application."""
    flask_app = Flask(__name__)
    default_key = "dev-secret-change-in-production-12345"
    flask_app.secret_key = os.environ.get("SECRET_KEY", default_key)

    # Initialize all database tables and default admin on start
    init_db()
    _ensure_default_admin()

    # Register blueprints
    flask_app.register_blueprint(auth_bp)
    flask_app.register_blueprint(admin_bp, url_prefix="/admin")
    flask_app.register_blueprint(face_bp)
    flask_app.register_blueprint(student_bp, url_prefix="/student")
    flask_app.register_blueprint(teacher_bp, url_prefix="/teacher")

    @flask_app.route("/")
    def index():
        """Send logged-in user to their portal, or guest to login."""
        role = session.get("role")
        if role and role in ROLE_HOME:
            return redirect(ROLE_HOME[role])
        return redirect("/login")

    return flask_app


app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="0.0.0.0", port=port, debug=debug_mode)