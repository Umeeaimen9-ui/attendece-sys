import os
from flask import Flask, redirect, render_template, session

from database.db import init_db
from authentication.auth_routes import auth_bp, ROLE_HOME
from authentication.decorators import role_required
from admin.admin_routes import admin_bp
from face_module.face_routes import face_bp


def create_app():
    app = Flask(__name__)
    app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-in-production-12345")

    # Initialize all database tables on start
    init_db()

    # Register blueprints
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(face_bp)
    

    # Root route: sends logged-in user to their role portal, or guest to login
    @app.route("/")
    def index():
        role = session.get("role")
        if role and role in ROLE_HOME:
            return redirect(ROLE_HOME[role])
        return redirect("/login")

    # Helpful placeholder routes for Members 3 & 4 while they develop their modules:
    @app.route("/teacher/")
    @role_required("teacher")
    def teacher_home():
        return render_template(
            "placeholder.html",
            role_name="Teacher",
            assigned_member="Member 3 (Attendance Records & Excel Export)"
        )

    @app.route("/student/")
    @role_required("student")
    def student_home():
        return render_template(
            "placeholder.html",
            role_name="Student",
            assigned_member="Member 4 (Student Portal & Attendance Dashboard)"
        )

    return app


app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="0.0.0.0", port=port, debug=debug_mode)