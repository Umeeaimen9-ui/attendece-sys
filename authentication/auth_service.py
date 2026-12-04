"""Authentication, user validation, and password security helpers."""

import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone

from werkzeug.security import check_password_hash, generate_password_hash
from database.db import execute, query

VALID_ROLES = ("admin", "teacher", "student")
MIN_PASSWORD_LENGTH = 6
RESET_TOKEN_TTL_MINUTES = 30
_TS_FORMAT = "%Y-%m-%d %H:%M:%S"

EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
ROLL_NO_PATTERN = re.compile(r"^[A-Za-z0-9_-]{5,20}$")
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")
FULL_NAME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z\s.'-]{1,79}$")
SPECIAL_CHAR_PATTERN = re.compile(r"[^A-Za-z0-9\s]")

PASSWORD_HINT = (
    "Password must be at least 8 characters long and include at least "
    "1 letter, 1 number, and 1 special character (e.g., !@#$%^&*)."
)


def validate_username(username, role):
    """Validate roll number (student) or username (teacher/admin)."""
    cleaned = (username or "").strip()
    if role == "student":
        if not ROLL_NO_PATTERN.match(cleaned):
            raise ValueError(
                "Roll number must be 5 to 20 characters and contain only "
                "letters, numbers, '-' or '_'."
            )
    else:
        if not USERNAME_PATTERN.match(cleaned):
            raise ValueError(
                "Username must be 3 to 30 characters and contain only "
                "letters, numbers, '.', '-' or '_'."
            )
    return cleaned


def validate_full_name(full_name):
    """Validate user's full name."""
    cleaned = " ".join((full_name or "").strip().split())
    if len(cleaned) < 2 or len(cleaned) > 80 or not FULL_NAME_PATTERN.match(cleaned):
        raise ValueError(
            "Full name must be 2 to 80 characters and contain only letters, "
            "spaces, '.', '-' or apostrophes."
        )
    return cleaned


def validate_email(email, required=False):
    """Validate email address format."""
    cleaned = (email or "").strip()
    if not cleaned:
        if required:
            raise ValueError("Email address is required.")
        return None
    if len(cleaned) > 120 or not EMAIL_PATTERN.match(cleaned):
        raise ValueError("Please enter a valid email address (e.g., user@university.edu).")
    return cleaned.lower()


def validate_password(password):
    """Enforce minimum length and complexity (letter, digit, special character)."""
    if not password or len(password) < 8:
        raise ValueError(PASSWORD_HINT)
    has_letter = any(c.isalpha() for c in password)
    has_digit = any(c.isdigit() for c in password)
    has_special = bool(SPECIAL_CHAR_PATTERN.search(password))
    if not (has_letter and has_digit and has_special):
        raise ValueError(PASSWORD_HINT)
    return password


def get_user_by_username(username):
    """Retrieve user record by unique username/roll number."""
    return query("SELECT * FROM users WHERE username = ?", (username,), one=True)


def get_user_by_id(user_id):
    """Retrieve user record by primary key id."""
    return query("SELECT * FROM users WHERE id = ?", (user_id,), one=True)


def create_user(username, password, full_name, role, email=None, require_email=False):
    """
    Create a new user with validated fields and a hashed password.
    Validates role, username/roll number, full name, email, and password strength.
    """
    if role not in VALID_ROLES:
        raise ValueError(f"Invalid role '{role}'. Must be one of {VALID_ROLES}")

    cleaned_username = validate_username(username, role)
    cleaned_name = validate_full_name(full_name)
    cleaned_email = validate_email(email, required=require_email)
    validate_password(password)

    if get_user_by_username(cleaned_username):
        raise ValueError(f"Username '{cleaned_username}' already exists.")

    hashed_pw = generate_password_hash(password)
    return execute(
        "INSERT INTO users (username, password_hash, full_name, email, role) VALUES (?, ?, ?, ?, ?)",
        (cleaned_username, hashed_pw, cleaned_name, cleaned_email, role),
    )


def update_user_profile(user_id, username, full_name, email, require_email=True):
    """Update an existing student or teacher profile with full validation."""
    user = get_user_by_id(user_id)
    if not user or user["role"] == "admin":
        raise ValueError("User not found.")

    cleaned_username = validate_username(username, user["role"])
    cleaned_name = validate_full_name(full_name)
    cleaned_email = validate_email(email, required=require_email)

    existing = get_user_by_username(cleaned_username)
    if existing and existing["id"] != user_id:
        raise ValueError(f"Username '{cleaned_username}' is already taken.")

    execute(
        "UPDATE users SET username = ?, full_name = ?, email = ? WHERE id = ?",
        (cleaned_username, cleaned_name, cleaned_email, user_id),
    )


def authenticate(username, password):
    """
    Validate credentials.
    Returns the user row if valid and account is active, otherwise None.
    """
    user = get_user_by_username((username or "").strip())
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
