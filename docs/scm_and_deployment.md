# Software Configuration Management & Deployment Plan

## 1. Deployment Strategy: Staged Verification + Scheduled Recreate + Pilot Rollout

### Why Blue-Green Deployment Is Not Suitable
Our system uses a single-file SQLite database (`database/attendance.db`). Running two simultaneous production environments (Blue and Green) causes split-brain writes and data conflicts because SQLite does not support multi-server concurrent writes.

### Selected Strategy
1. **Staged Verification (`development` -> `staging`):** All PRs are tested by GitHub Actions (`ci-cd.yml`) and verified inside a Docker staging container (`docker-compose.staging.yml` on port `5001`, `staging.yml`).
2. **Scheduled Recreate Deployment (Off-Hours):** During a scheduled maintenance window (when no classes are running), the old service instance is replaced so zero SQLite writes occur, a verified database backup is taken (`scripts/backup_db.py`), the new release from `main` is deployed to **Render** via `.github/workflows/ci-cd.yml` (`RENDER_DEPLOY_HOOK_URL`), and `/login` is smoke-tested (`PRODUCTION_URL`).
3. **Pilot Rollout:** Face recognition attendance (`face_module/`) is rolled out first to one pilot subject/class alongside manual teacher verification before full-campus rollout.
4. **Rollback:** Revert to the previous Git tag and restore the pre-deploy database snapshot with `scripts/restore_db.py`.

---

## 2. Configuration Item (CI) Registry

| CI Number | Artifact / Directory | Module / Owner | Status |
|---|---|---|---|
| **CI-01** | `main.py` | App Entry & Blueprints (M1/M4) | Controlled (Git) |
| **CI-02** | `create_admin.py` | CLI Admin Seeder (M1) | Controlled (Git) |
| **CI-03** | `requirements.txt` | Pinned Dependencies (M1) | Controlled (Git) |
| **CI-04** | `Dockerfile` | Production Docker Image (M1) | Controlled (Git) |
| **CI-05** | `docker-compose.staging.yml` | Local Staging Config (M1/M4) | Controlled (Git) |
| **CI-06** | `Procfile` | Process Definition (M1) | Controlled (Git) |
| **CI-07** | `.gitignore` | Ignore Rules (M1) | Controlled (Git) |
| **CI-08** | `README.md` | Project Overview & Setup Guide (All) | Controlled (Git) |
| **CI-10 – CI-12** | `.github/workflows/ci-cd.yml`, `staging.yml` | CI/CD & Staging Pipelines (M1/M4) | Controlled (Git) |
| **CI-20 – CI-22** | `database/__init__.py`, `database/db.py` | SQLite Schema & Helpers (M1) | Controlled (Git) |
| **CI-30 – CI-34** | `authentication/*` | Auth Service, Routes & Decorators (M1) | Controlled (Git) |
| **CI-40 – CI-42** | `admin/*` | Admin Panel Routes (M1) | Controlled (Git) |
| **CI-50 – CI-53** | `face_module/*` | YuNet & SFace Recognition (M2) | Controlled (Git) |
| **CI-60 – CI-63** | `teacher/*` | Teacher Portal & Excel Export (M3) | Controlled (Git) |
| **CI-70 – CI-72** | `student/*` | Student Portal & Stats (M4) | Controlled (Git) |
| **CI-80 – CI-85** | `templates/*` | Jinja2 + Bootstrap 5 UI (M1–M4) | Controlled (Git) |
| **CI-90 – CI-92** | `scripts/backup_db.py`, `scripts/restore_db.py` | Backup & Recovery Scripts (M1) | Controlled (Git) |
| **CI-100 – CI-102** | `tests/conftest.py`, `tests/test_all_modules.py` | 55-Test Automated Suite (All) | Controlled (Git) |
| **CI-110 – CI-111** | `docs/scm_and_deployment.md` | SCM & Release Plan (M1/M4) | Controlled (Git) |
| **NC-01 / NC-02** | `database/attendance.db`, `backups/`, `.venv/`, `.env` | Runtime Data & Secrets | Uncontrolled (`.gitignore` + 3-2-1 Backup) |