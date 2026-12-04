"""Tests for the forgot-password / reset-password flow."""

from unittest.mock import patch

from authentication.auth_service import (
    authenticate,
    create_password_reset_token,
    create_user,
    get_valid_reset_token,
    reset_password_with_token,
)
from database.db import execute


def _make_user(email="stu@example.com"):
    return create_user("2024-CS-01", "OldPass@1", "Stu Dent", "student", email=email)


def test_forgot_password_page_renders(client):
    response = client.get("/forgot-password")
    assert response.status_code == 200
    assert b"Send Reset Link" in response.data


def test_login_page_links_to_forgot_password(client):
    assert b"/forgot-password" in client.get("/login").data


def test_forgot_password_sends_email_with_valid_link(client):
    _make_user()
    with patch("authentication.auth_routes.send_email") as mock_send:
        response = client.post("/forgot-password", data={"identifier": "STU@example.com"})
    assert response.status_code == 302
    mock_send.assert_called_once()
    to_address, _subject, body = mock_send.call_args.args
    assert to_address == "stu@example.com"
    token = body.split("/reset-password/")[1].split()[0]
    assert get_valid_reset_token(token) is not None


def test_forgot_password_unknown_user_gives_generic_response(client):
    with patch("authentication.auth_routes.send_email") as mock_send:
        response = client.post("/forgot-password", data={"identifier": "nobody"}, follow_redirects=True)
    mock_send.assert_not_called()
    assert b"If an account" in response.data


def test_forgot_password_user_without_email_not_sent(client):
    _make_user(email=None)
    with patch("authentication.auth_routes.send_email") as mock_send:
        client.post("/forgot-password", data={"identifier": "2024-CS-01"})
    mock_send.assert_not_called()


def test_reset_password_route_changes_password(client):
    user_id = _make_user()
    token = create_password_reset_token(user_id)
    assert client.get(f"/reset-password/{token}").status_code == 200

    response = client.post(
        f"/reset-password/{token}",
        data={"password": "NewPass@1", "confirm_password": "NewPass@1"},
    )
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]
    assert authenticate("2024-CS-01", "NewPass@1") is not None
    assert authenticate("2024-CS-01", "OldPass@1") is None
    # Token is single-use
    assert get_valid_reset_token(token) is None


def test_reset_password_mismatch_rejected(client):
    token = create_password_reset_token(_make_user())
    response = client.post(
        f"/reset-password/{token}",
        data={"password": "NewPass@1", "confirm_password": "different"},
    )
    assert response.status_code == 400
    assert authenticate("2024-CS-01", "OldPass@1") is not None


def test_reset_password_short_password_rejected():
    token = create_password_reset_token(_make_user())
    try:
        reset_password_with_token(token, "123")
        assert False, "expected ValueError"
    except ValueError:
        pass
    assert get_valid_reset_token(token) is not None


def test_invalid_token_redirects(client):
    response = client.get("/reset-password/not-a-real-token")
    assert response.status_code == 302
    assert "/forgot-password" in response.headers["Location"]


def test_expired_token_rejected():
    token = create_password_reset_token(_make_user())
    execute("UPDATE password_reset_tokens SET expires_at = '2000-01-01 00:00:00'")
    assert get_valid_reset_token(token) is None


def test_new_token_invalidates_previous():
    user_id = _make_user()
    first = create_password_reset_token(user_id)
    second = create_password_reset_token(user_id)
    assert get_valid_reset_token(first) is None
    assert get_valid_reset_token(second) is not None


def test_inactive_user_token_rejected():
    user_id = _make_user()
    token = create_password_reset_token(user_id)
    execute("UPDATE users SET is_active = 0 WHERE id = ?", (user_id,))
    assert get_valid_reset_token(token) is None
