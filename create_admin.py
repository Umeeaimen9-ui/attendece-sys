from getpass import getpass
from database.db import init_db
from authentication.auth_service import create_user

def main():
    print("=== Initializing Attendance Database ===")
    init_db()
    print("Database tables initialized successfully.\n")

    print("=== Create Super Admin Account ===")
    username = input("Admin username: ").strip()
    if not username:
        print("Error: Username cannot be blank.")
        return

    full_name = input("Admin full name: ").strip()
    if not full_name:
        print("Error: Full name cannot be blank.")
        return

    email = input("Admin email (optional, press Enter to skip): ").strip() or None

    password = getpass("Password (minimum 6 characters): ")
    password = getpass("Password (exact 8 characters): ")
    if len(password) != 8:
        print("Error: Password must be exactly 8 characters.")
        return
    confirm = getpass("Confirm Password: ")
    if password != confirm:
        print("Error: Passwords do not match.")
        return

    try:
        create_user(username, password, full_name, "admin", email)
        print(f"\n[SUCCESS] Admin account '{username}' created successfully!")
        print("You can now run 'python main.py' and log in at http://127.0.0.1:5000/login")
    except Exception as e:
        print(f"\n[ERROR] Failed to create admin: {e}")

if __name__ == "__main__":
    main()
