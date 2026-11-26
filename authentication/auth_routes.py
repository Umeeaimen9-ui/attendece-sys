from flask import Blueprint, render_template, request, redirect, session, flash
from authentication.auth_service import authenticate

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
