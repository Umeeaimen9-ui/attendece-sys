import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone

from werkzeug.security import generate_password_hash, check_password_hash
from database.db import query, execute

VALID_ROLES = ("admin", "teacher", "student")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_-]{3,30}$")
FULL_NAME_RE = re.compile(r"^[A-Za-z]+(?: [A-Za-z]+)*$")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
MIN_PASSWORD_LENGTH = 6
RESET_TOKEN_TTL_MINUTES = 30
_TS_FORMAT = "%Y-%m-%d %H:%M:%S"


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


# ---------------------------------------------------------------------------
# Password reset (forgot password)
# ---------------------------------------------------------------------------

def _hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def find_users_for_reset(identifier):
    """
    Return active users matching a username/roll number or an email address.
    Email matching is case-insensitive; email is not unique, so a list is returned.
    """
    identifier = (identifier or "").strip()
    if not identifier:
        return []
    return query(
        "SELECT * FROM users WHERE is_active = 1 "
        "AND (username = ? OR (email IS NOT NULL AND lower(email) = lower(?)))",
        (identifier, identifier),
    )


def create_password_reset_token(user_id):
    """
    Create a single-use reset token for the user and return the raw token.
    Any earlier unused tokens for that user are invalidated.
    Only the SHA-256 hash of the token is stored in the database.
    """
    execute(
        "UPDATE password_reset_tokens SET used = 1 WHERE user_id = ? AND used = 0",
        (user_id,),
    )
    token = secrets.token_urlsafe(32)
    expires_at = (_utcnow() + timedelta(minutes=RESET_TOKEN_TTL_MINUTES)).strftime(_TS_FORMAT)
    execute(
        "INSERT INTO password_reset_tokens (user_id, token_hash, expires_at) VALUES (?, ?, ?)",
        (user_id, _hash_token(token), expires_at),
    )
    return token


def get_valid_reset_token(token):
    """Return the token row if the token exists, is unused, unexpired and its user is active."""
    if not token:
        return None
    row = query(
        "SELECT t.*, u.is_active FROM password_reset_tokens t "
        "JOIN users u ON u.id = t.user_id WHERE t.token_hash = ?",
        (_hash_token(token),),
        one=True,
    )
    if row is None or row["used"] or not row["is_active"]:
        return None
    if datetime.strptime(row["expires_at"], _TS_FORMAT) < _utcnow():
        return None
    return row


def reset_password_with_token(token, new_password):
    """
    Set a new password using a reset token, then consume the token.
    Raises ValueError if the token is invalid/expired or the password is too short.
    """
    if len(new_password or "") < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    row = get_valid_reset_token(token)
    if row is None:
        raise ValueError("This password reset link is invalid or has expired.")

    execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (generate_password_hash(new_password), row["user_id"]),
    )
    # Consume this token and any other outstanding tokens for the user
    execute(
        "UPDATE password_reset_tokens SET used = 1 WHERE user_id = ?",
        (row["user_id"],),
    )
    return row["user_id"]
