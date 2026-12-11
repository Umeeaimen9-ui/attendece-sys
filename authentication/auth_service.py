import re
from werkzeug.security import generate_password_hash, check_password_hash
from database.db import query, execute

VALID_ROLES = ("admin", "teacher", "student")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_-]{3,30}$")
FULL_NAME_RE = re.compile(r"^[A-Za-z]+(?: [A-Za-z]+)*$")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def get_user_by_username(username):
    """Retrieve user record by unique username/roll number."""
    return query("SELECT * FROM users WHERE username = ?", (username,), one=True)


def get_user_by_id(user_id):
    """Retrieve user record by primary key id."""
    return query("SELECT * FROM users WHERE id = ?", (user_id,), one=True)


def validate_user_input(username, password, full_name, role, email=None, check_unique=True):
    """Validate all user registration fields and return a dict of field-specific errors."""
    errors = {}

    if role not in VALID_ROLES:
        errors["role"] = f"Invalid role '{role}'. Must be one of {VALID_ROLES}."

    clean_username = (username or "").strip()
    if not clean_username:
        errors["username"] = "Username / Roll Number is required."
    elif not USERNAME_RE.fullmatch(clean_username):
        errors["username"] = "Use 3-30 characters: letters, numbers, '-' or '_' only (no spaces or special characters)."
    elif check_unique and get_user_by_username(clean_username):
        errors["username"] = f"Username '{clean_username}' already exists."

    clean_name = (full_name or "").strip()
    if not clean_name:
        errors["full_name"] = "Full name is required."
    elif len(clean_name) < 2 or len(clean_name) > 80:
        errors["full_name"] = "Full name must be between 2 and 80 characters."
    elif not FULL_NAME_RE.fullmatch(clean_name):
        errors["full_name"] = "Full name must contain only letters and single spaces (no numbers or special characters)."

    clean_email = (email or "").strip()
    if clean_email:
        if len(clean_email) > 254 or not EMAIL_RE.fullmatch(clean_email):
            errors["email"] = "Enter a valid full email address (e.g. name@university.edu)."

    pw = password or ""
    if len(pw) != 8:
        errors["password"] = "Password must be exactly 8 characters long."

    return errors


def create_user(username, password, full_name, role, email=None):
    """
    Creates a new user with a hashed password.
    Validates all fields, role, exact 8-char password length, and uniqueness of username.
    """
    clean_username = (username or "").strip()
    clean_name = (full_name or "").strip()
    clean_email = (email or "").strip() or None

    errors = validate_user_input(
        clean_username, password, clean_name, role, clean_email, check_unique=True
    )
    if errors:
        raise ValueError("Invalid input, registration failed: " + " ".join(errors.values()))

    hashed_pw = generate_password_hash(password)
    return execute(
        "INSERT INTO users (username, password_hash, full_name, email, role) VALUES (?, ?, ?, ?, ?)",
        (clean_username, hashed_pw, clean_name, clean_email, role),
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