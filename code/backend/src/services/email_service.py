from email.message import EmailMessage
from html import escape
import smtplib
import ssl
from typing import Optional
from urllib.parse import quote, urlparse

import requests

from ..config import config
from ..logger import app_logger


class EmailDeliveryError(Exception):
    """Raised when an outbound email cannot be delivered by the configured transport."""


def _mask_email(email_address: str) -> str:
    """Mask an email address for safe structured logging without leaking PII."""
    cleaned = (email_address or "").strip()
    if "@" not in cleaned:
        return "***"
    local, domain = cleaned.split("@", 1)
    prefix = local[:2] if len(local) >= 2 else local[:1]
    return f"{prefix}***@{domain}"


class EmailService:
    """Transactional email sender supporting SMTP (STARTTLS/SSL) and Resend HTTPS API."""

    RESEND_ENDPOINT = "https://api.resend.com/emails"

    def _validated_public_app_url(self) -> str:
        """Return validated PUBLIC_APP_URL or raise EmailDeliveryError if invalid/missing."""
        base_url = (config.PUBLIC_APP_URL or "").strip().rstrip("/")
        if not base_url:
            raise EmailDeliveryError("PUBLIC_APP_URL is not configured.")
        parsed = urlparse(base_url)
        allowed_schemes = {"https"} if config.IS_PRODUCTION else {"http", "https"}
        if parsed.scheme.lower() not in allowed_schemes or not parsed.netloc:
            raise EmailDeliveryError("PUBLIC_APP_URL has an invalid scheme or host.")
        return base_url

    def is_configured(self) -> bool:
        """Return True when a valid public app URL and an email transport are configured."""
        has_from = bool((config.SMTP_FROM_EMAIL or "").strip())
        has_resend = bool((config.RESEND_API_KEY or "").strip())
        has_smtp = bool((config.SMTP_HOST or "").strip())
        base_url = (config.PUBLIC_APP_URL or "").strip().rstrip("/")
        if not base_url or not has_from or not (has_resend or has_smtp):
            return False
        parsed = urlparse(base_url)
        allowed_schemes = {"https"} if config.IS_PRODUCTION else {"http", "https"}
        return parsed.scheme.lower() in allowed_schemes and bool(parsed.netloc)

    def send_password_reset_email(
        self,
        to_email: str,
        username: str,
        raw_token: str,
        expires_minutes: Optional[int] = None,
    ) -> None:
        """Send a single-use password reset email. Never logs the raw token or credentials."""
        if not self.is_configured():
            raise EmailDeliveryError("Email transport is not configured.")

        ttl_minutes = expires_minutes if expires_minutes is not None else config.PASSWORD_RESET_EXPIRE_MINUTES
        base_url = self._validated_public_app_url()
        reset_url = f"{base_url}/login?reset_token={quote(raw_token, safe='')}"

        subject = "Academic Artifact Database — Password Reset Request"
        plain_body = (
            f"Hello {username},\n\n"
            "A password reset was requested for your administrator account on the Academic Artifact Database.\n\n"
            f"Reset link (valid for {ttl_minutes} minutes, single use):\n"
            f"{reset_url}\n\n"
            f"Or enter this one-time reset token on the Reset Password screen:\n"
            f"{raw_token}\n\n"
            "If you did not request this password reset, you can safely ignore this email. "
            "Your current password will remain unchanged.\n"
        )
        safe_user = escape(username)
        safe_url = escape(reset_url)
        safe_token = escape(raw_token)
        html_body = (
            "<!doctype html><html><body style=\"font-family:system-ui,-apple-system,sans-serif;color:#111827;line-height:1.5;\">"
            "<div style=\"max-width:560px;margin:0 auto;padding:24px;border:1px solid #e5e7eb;border-radius:8px;\">"
            "<h2 style=\"margin-top:0;color:#111827;\">Password Reset Request</h2>"
            f"<p>Hello <strong>{safe_user}</strong>,</p>"
            "<p>A password reset was requested for your administrator account on the Academic Artifact Database.</p>"
            f"<p><a href=\"{safe_url}\" style=\"display:inline-block;padding:10px 18px;background:#2563eb;color:#ffffff;text-decoration:none;border-radius:6px;font-weight:600;\">Reset Password</a></p>"
            f"<p style=\"font-size:14px;color:#374151;\">This link and token expire in <strong>{ttl_minutes} minutes</strong> and can only be used once.</p>"
            "<p style=\"font-size:13px;color:#4b5563;\">One-time reset token:</p>"
            f"<pre style=\"background:#f3f4f6;padding:10px 12px;border-radius:6px;font-size:13px;overflow-x:auto;\">{safe_token}</pre>"
            "<p style=\"font-size:12px;color:#6b7280;margin-bottom:0;\">If you did not request this reset, please ignore this email. Your password has not been changed.</p>"
            "</div></body></html>"
        )

        if (config.RESEND_API_KEY or "").strip():
            self._send_via_resend(to_email, subject, plain_body, html_body)
            app_logger.info(
                "Password reset email dispatched",
                extra={"recipient": _mask_email(to_email), "transport": "resend"},
            )
            return

        self._send_via_smtp(to_email, subject, plain_body, html_body)
        app_logger.info(
            "Password reset email dispatched",
            extra={"recipient": _mask_email(to_email), "transport": "smtp"},
        )

    def _send_via_resend(self, to_email: str, subject: str, plain_body: str, html_body: str) -> None:
        """Dispatch email through Resend's HTTPS API with strict timeout."""
        try:
            response = requests.post(
                self.RESEND_ENDPOINT,
                headers={
                    "Authorization": f"Bearer {config.RESEND_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": config.SMTP_FROM_EMAIL,
                    "to": [to_email],
                    "subject": subject,
                    "text": plain_body,
                    "html": html_body,
                },
                timeout=config.SMTP_TIMEOUT_SECONDS,
            )
            if response.status_code >= 400:
                raise EmailDeliveryError(f"Resend API returned HTTP {response.status_code}")
        except EmailDeliveryError:
            raise
        except requests.RequestException as exc:
            raise EmailDeliveryError(f"Resend request failed: {exc}") from exc

    def _send_via_smtp(self, to_email: str, subject: str, plain_body: str, html_body: str) -> None:
        """Dispatch email through SMTP using SSL or STARTTLS with strict timeout."""
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = config.SMTP_FROM_EMAIL
        msg["To"] = to_email
        msg.set_content(plain_body)
        msg.add_alternative(html_body, subtype="html")

        ssl_context = ssl.create_default_context()
        try:
            if config.SMTP_USE_SSL:
                with smtplib.SMTP_SSL(
                    config.SMTP_HOST,
                    config.SMTP_PORT,
                    timeout=config.SMTP_TIMEOUT_SECONDS,
                    context=ssl_context,
                ) as server:
                    if config.SMTP_USERNAME and config.SMTP_PASSWORD:
                        server.login(config.SMTP_USERNAME, config.SMTP_PASSWORD)
                    server.send_message(msg)
            else:
                with smtplib.SMTP(
                    config.SMTP_HOST,
                    config.SMTP_PORT,
                    timeout=config.SMTP_TIMEOUT_SECONDS,
                ) as server:
                    server.ehlo()
                    if config.SMTP_USE_TLS:
                        server.starttls(context=ssl_context)
                        server.ehlo()
                    if config.SMTP_USERNAME and config.SMTP_PASSWORD:
                        server.login(config.SMTP_USERNAME, config.SMTP_PASSWORD)
                    server.send_message(msg)
        except Exception as exc:
            raise EmailDeliveryError(f"SMTP delivery failed: {exc}") from exc
