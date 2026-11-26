from authentication.auth_service import create_user, authenticate, get_user_by_username
from database.db import execute

def test_create_user_hashes_password():
    """Verify password is encrypted and not stored in plain text."""
    create_user("student_test", "SecretPassword123", "Test Student", "student")
    user = get_user_by_username("student_test")
    
    assert user is not None
    assert user["password_hash"] != "SecretPassword123"
    assert len(user["password_hash"]) > 20

def test_create_user_invalid_role():
    """Verify only valid roles ('admin', 'teacher', 'student') are accepted."""
    try:
        create_user("bad_role", "password123", "Bad Role", "hacker")
        assert False, "Should raise ValueError for invalid role"
    except ValueError as e:
        assert "Invalid role" in str(e)

def test_create_user_short_password():
    """Verify passwords shorter than 6 characters are rejected."""
    try:
        create_user("short_user", "123", "Short Pass", "student")
        assert False, "Should raise ValueError for short password"
    except ValueError as e:
        assert "at least 6 characters" in str(e)

def test_authenticate_success():
    """Verify authenticate returns the user dict on correct credentials."""
    create_user("teacher_ali", "pass1234", "Sir Ali", "teacher")
    user = authenticate("teacher_ali", "pass1234")
    
    assert user is not None
    assert user["full_name"] == "Sir Ali"
    assert user["role"] == "teacher"

def test_authenticate_wrong_password():
    """Verify authenticate returns None when given an incorrect password."""
    create_user("teacher_sara", "pass1234", "Dr. Sara", "teacher")
    user = authenticate("teacher_sara", "wrong_password")
    
    assert user is None

def test_authenticate_inactive_user():
    """Verify deactivated user accounts cannot authenticate."""
    uid = create_user("blocked_user", "pass1234", "Blocked Student", "student")
    execute("UPDATE users SET is_active = 0 WHERE id = ?", (uid,))
    
    user = authenticate("blocked_user", "pass1234")
    assert user is None

def test_login_route_success(client):
    """Verify /login route validates credentials and redirects to role portal."""
    create_user("admin_login", "admin123", "Admin Name", "admin")
    
    response = client.post("/login", data={"username": "admin_login", "password": "admin123"}, follow_redirects=False)
    
    assert response.status_code == 302
    assert "/admin/" in response.headers["Location"]

def test_login_route_invalid(client):
    """Verify /login route returns 401 when given invalid credentials."""
    create_user("student_login", "student123", "Student Name", "student")
    
    response = client.post("/login", data={"username": "student_login", "password": "wrong"}, follow_redirects=True)
    
    assert response.status_code == 401
    assert b"Invalid username or password" in response.data

def test_logout_route(client):
    """Verify /logout clears session and redirects to /login."""
    response = client.get("/logout", follow_redirects=False)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]