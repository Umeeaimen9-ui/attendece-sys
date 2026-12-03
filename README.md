# Smart Attendance System using Face Recognition

A web-based Smart Attendance Management System built with **Python**, **Flask**, **SQLite**, **OpenCV (YuNet & SFace)**, and **Bootstrap 5**. The system automates classroom attendance via live webcam face recognition while providing dedicated portals for **Admins**, **Teachers**, and **Students**.

---

## Team Modules & Features

| Module | Directory | Key Capabilities |
|---|---|---|
| **Database, Auth & Admin Panel** | `database/`, `authentication/`, `admin/` | SQLite schema & helpers (`query`, `execute`), hashed login/logout & `@role_required` guards, Admin dashboard, user management (activate/deactivate, password reset), subject CRUD, and student enrollment. |
| **Face Recognition** | `face_module/` | Student face registration (webcam capture or image upload) using OpenCV YuNet face detection and SFace embeddings, plus live webcam attendance scanning (`/face/attendance?subject_id=<id>`) with duplicate-marking protection. |
| **Teacher Portal & Excel Export** | `teacher/` | Assigned-subject dashboard, date-wise attendance roster, manual attendance marking/editing with mandatory audit-log reasons (`attendance_edit_log`), and `.xlsx` report export via `openpyxl`. |
| **Student Portal & UI Polish** | `student/`, `templates/student/`, `templates/base.html` | Student dashboard with profile & face registration status, subject-wise & overall attendance percentages, safe 0-class handling, `< 75%` low-attendance warnings, filterable date-wise history, subject selection for face scanning, and a unified responsive Bootstrap 5 navbar. |

---

## Project Structure

```text
attendece-sys/
├── main.py                        # Flask app factory (create_app) & blueprint registration
├── create_admin.py                # Interactive CLI script to create the initial Admin user
├── requirements.txt               # Python runtime, test, and lint dependencies
├── Dockerfile                     # Production/staging container image (Gunicorn on port 5000)
├── docker-compose.staging.yml     # Local staging deployment on port 5001
├── Procfile                       # Gunicorn process definition for cloud deployment (e.g., Render)
├── .github/workflows/
│   ├── ci-cd.yml                  # Lint, security check, pytest + coverage, Docker/ZIP build, CD deploy
│   └── staging.yml                # Staging test report, Docker build, and route smoke checks
├── database/                      # SQLite connection, schema initialization, and query helpers
├── authentication/                # Login, logout, password hashing, and role decorators
├── admin/                         # Admin blueprint routes
├── face_module/                   # OpenCV YuNet/SFace detection, encoding, and recognition routes
├── teacher/                       # Teacher blueprint routes and Excel workbook builder
├── student/                       # Student blueprint routes and attendance stats logic
├── templates/                     # Bootstrap 5 Jinja2 templates (base, login, admin, face, teacher, student)
└── tests/
    ├── conftest.py                # Isolated test_attendance.db & Flask test_client fixtures
    └── test_all_modules.py        # Combined 55-test suite covering all 4 modules & E2E workflows
```

---

## Database Schema (`database/db.py`)

- `users` — Admins, teachers, and students (`username` stores roll number for students)
- `subjects` — Course code, name, and assigned `teacher_id`
- `enrollments` — Many-to-many mapping between students and subjects
- `face_data` — Stored SFace binary encodings and captured face image paths
- `attendance` — Daily attendance records (`present`/`absent`, `face`/`manual`) with `UNIQUE (student_id, subject_id, attendance_date)`
- `attendance_edit_log` — Audit trail for manual edits made by teachers

---

## Quick Start (Local Development)

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

### 2. Create the First Admin Account
```bash
python create_admin.py
```

### 3. Run the Application
```bash
python main.py
```
Open **`http://127.0.0.1:5000`** in your browser and sign in with your Admin credentials.

---

## Running Automated Tests & Linter

All unit, route, and cross-module end-to-end tests are combined in `tests/test_all_modules.py`:

```bash
# Run the full test suite (55 tests)
python -m pytest -v

# Run with coverage (same as CI)
python -m pytest -v --cov=database --cov=authentication --cov=admin --cov-report=term-missing

# Critical syntax & lint check
flake8 . --count --select=E9,F63,F7,F82 --show-source --statistics --exclude=venv,.venv
```

---

## Docker & CI/CD Deployment

### Local Staging with Docker Compose
```bash
docker compose -f docker-compose.staging.yml up --build
```
The staging container runs on **`http://127.0.0.1:5001`**.

### CI/CD Workflows (`.github/workflows/`)
- **Staging (`staging.yml`)**: On pushes/PRs to `staging`, runs `pytest`, publishes a test summary table, builds the Docker image, and smoke-tests `/login` and auth redirects (`/admin/`, `/teacher/`, `/student/`).
- **Main CI/CD (`ci-cd.yml`)**:
  1. **Lint & Security**: Runs `flake8` critical checks and verifies no `.db` or `.env` files are tracked in Git.
  2. **Pytest & Coverage**: Boots `create_app()` and runs the full `pytest` suite with coverage.
  3. **Build Artifact**: Builds the Docker image and packages `attendance-system-v2.zip` on `development` and `main`.
  4. **Production Deploy (`main` only)**: Triggers `RENDER_DEPLOY_HOOK_URL` (if configured in GitHub Secrets) and verifies `GET /login` returns HTTP `200` at `PRODUCTION_URL`.
