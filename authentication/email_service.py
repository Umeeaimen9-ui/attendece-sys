"""Minimal outgoing email helper used by the forgot-password flow.

Configure SMTP with environment variables:
    SMTP_HOST, SMTP_PORT (default 587), SMTP_USERNAME, SMTP_PASSWORD,
    SMTP_FROM (defaults to SMTP_USERNAME), SMTP_USE_SSL ("true" for port 465).

If SMTP_HOST is not set, the message is printed to the server log instead,
which is convenient for local development.
"""

import os
import smtplib
from email.message import EmailMessage


def smtp_configured():
    return bool(os.environ.get("SMTP_HOST"))


def send_email(to_address, subject, body):
    """Send a plain-text email. Returns True on success, False otherwise."""
    if not smtp_configured():
        print(
            f"[EMAIL - SMTP not configured] To: {to_address}\n"
            f"Subject: {subject}\n\n{body}",
            flush=True,
        )
        return True

    host = os.environ["SMTP_HOST"]
    port = int(os.environ.get("SMTP_PORT", "587"))
    username = os.environ.get("SMTP_USERNAME")
    password = os.environ.get("SMTP_PASSWORD")
    sender = os.environ.get("SMTP_FROM") or username
    use_ssl = os.environ.get("SMTP_USE_SSL", "false").lower() == "true"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_address
    msg.set_content(body)

    try:
        if use_ssl:
            server = smtplib.SMTP_SSL(host, port, timeout=15)
        else:
            server = smtplib.SMTP(host, port, timeout=15)
            server.starttls()
        with server:
            if username and password:
                server.login(username, password)
            server.send_message(msg)
        return True
    except (smtplib.SMTPException, OSError) as exc:
        print(f"[EMAIL ERROR] Could not send email to {to_address}: {exc}", flush=True)
        return False
