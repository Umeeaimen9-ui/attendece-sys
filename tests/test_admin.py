from authentication.auth_service import create_user, get_user_by_id, get_user_by_username
from database.db import query

def test_admin_guest_redirected_to_login(client):
    """Verify unauthenticated visitors to /admin/ are redirected to login."""
    response = client.get("/admin/", follow_redirects=False)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]

def test_student_cannot_access_admin(client):
    """Verify students accessing /admin/ receive 403 Forbidden."""
    create_user("student_sara", "pass123", "Sara Ahmed", "student")
    
    with client.session_transaction() as sess:
        sess["user_id"] = 1
        sess["role"] = "student"
        sess["full_name"] = "Sara Ahmed"
    
    response = client.get("/admin/")
    assert response.status_code == 403

def test_admin_dashboard_access(client):
    """Verify admin can view the dashboard."""
    admin_id = create_user("admin_boss", "pass123", "Admin Boss", "admin")
    
    with client.session_transaction() as sess:
        sess["user_id"] = admin_id
        sess["role"] = "admin"
        sess["full_name"] = "Admin Boss"
    
    response = client.get("/admin/")
    assert response.status_code == 200
    assert b"System Overview" in response.data

def test_admin_add_student(client):
    """Verify admin can create a new student account."""
    admin_id = create_user("admin_user", "pass123", "Admin", "admin")
    
    with client.session_transaction() as sess:
        sess["user_id"] = admin_id
        sess["role"] = "admin"
        sess["full_name"] = "Admin"
    
    response = client.post("/admin/users/student/add", data={
        "username": "2024-CS-99",
        "full_name": "New Student",
        "email": "new@uni.edu",
        "password": "password123"
    }, follow_redirects=True)
    
    assert response.status_code == 200
    student = get_user_by_username("2024-CS-99")
    assert student is not None
    assert student["full_name"] == "New Student"

def test_admin_toggle_user_status(client):
    """Verify admin can deactivate and activate user accounts."""
    admin_id = create_user("admin_toggle", "pass123", "Admin", "admin")
    st_id = create_user("student_toggle", "pass123", "Student", "student")
    
    with client.session_transaction() as sess:
        sess["user_id"] = admin_id
        sess["role"] = "admin"
        sess["full_name"] = "Admin"

    # Deactivate student
    client.post(f"/admin/users/{st_id}/toggle", follow_redirects=True)
    assert get_user_by_id(st_id)["is_active"] == 0

    # Reactivate student
    client.post(f"/admin/users/{st_id}/toggle", follow_redirects=True)
    assert get_user_by_id(st_id)["is_active"] == 1

def test_admin_subject_and_enrollment(client):
    """Verify admin can add a subject, assign a teacher, and enroll students."""
    admin_id = create_user("admin_sub", "pass123", "Admin", "admin")
    t_id = create_user("teacher_sub", "pass123", "Teacher Sub", "teacher")
    st_id = create_user("student_sub", "pass123", "Student Sub", "student")
    
    with client.session_transaction() as sess:
        sess["user_id"] = admin_id
        sess["role"] = "admin"
        sess["full_name"] = "Admin"

    # 1. Add subject
    client.post("/admin/subjects/add", data={
        "code": "CS301",
        "name": "Database Systems",
        "teacher_id": t_id
    }, follow_redirects=True)

    subject = query("SELECT * FROM subjects WHERE code='CS301'", one=True)
    assert subject is not None
    assert subject["name"] == "Database Systems"

    # 2. Enroll student into subject
    client.post(f"/admin/subjects/{subject['id']}/enroll", data={
        "student_ids": [str(st_id)]
    }, follow_redirects=True)

    enrolled = query("SELECT * FROM enrollments WHERE subject_id=? AND student_id=?", (subject["id"], st_id), one=True)
    assert enrolled is not None