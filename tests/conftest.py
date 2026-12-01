"""Pytest fixtures for isolated test database and Flask test client."""

from pathlib import Path

import pytest

from database import db
from main import create_app

TEST_DB = Path(__file__).resolve().parent / "test_attendance.db"


@pytest.fixture(autouse=True)
def setup_test_database():
    """Point database calls to an isolated test database for each test."""
    db.DB_PATH = TEST_DB
    if TEST_DB.exists():
        TEST_DB.unlink()
    db.init_db()
    yield
    if TEST_DB.exists():
        TEST_DB.unlink()


@pytest.fixture
def client():
    """Return a Flask test client for testing routes and sessions."""
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client
