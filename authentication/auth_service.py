from werkzeug.security import generate_password_hash, check_password_hash
from database.db import query, execute

VALID_ROLES = ("admin", "teacher", "student")


def get_user_by_username(username):
    """Retrieve user record by unique username/roll number."""
    return query("SELECT * FROM users WHERE username = ?", (username,), one=True)


def get_user_by_id(user_id):
    """Retrieve user record by primary key id."""
    return query("SELECT * FROM users WHERE id = ?", (user_id,), one=True)


def create_user(username, password, full_name, role, email=None):
    """
    Creates a new user with a hashed password.
    Validates role, password length, and uniqueness of username.
    """
    if role not in VALID_ROLES:
        raise ValueError(f"Invalid role '{role}'. Must be one of {VALID_ROLES}")
    if len(password) < 6:
        raise ValueError("Password must be at least 6 characters long.")
    if get_user_by_username(username):
        raise ValueError(f"Username '{username}' already exists.")

    hashed_pw = generate_password_hash(password)
    return execute(
        "INSERT INTO users (username, password_hash, full_name, email, role) VALUES (?, ?, ?, ?, ?)",
        (username, hashed_pw, full_name, email, role),
    )


def authenticate(username, password):
    """
    Validates credentials.
    Returns the user row if valid and account is active, otherwise None.
    """
    user = get_user_by_username(username)
    if user and user["is_active"] and check_password_hash(user["password_hash"], password):
        return user
    return None
