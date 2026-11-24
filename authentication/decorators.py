from functools import wraps
from flask import session, redirect, url_for, abort


def login_required(view):
    """Decorator: Ensures user is logged in, else redirects to login page."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)
    return wrapped


def role_required(*roles):
    """
    Decorator: Ensures user has one of the allowed roles.
    Usage: @role_required("admin") or @role_required("teacher", "admin")
    """
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if "user_id" not in session:
                return redirect(url_for("auth.login"))
            if session.get("role") not in roles:
                abort(403) # Forbidden
            return view(*args, **kwargs)
        return wrapped
    return decorator
