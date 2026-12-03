from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from typing import List, Optional

from fastapi import HTTPException, status
from sqlalchemy import func, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..auth import get_password_hash
from ..bot_defense import login_rate_limiter
from ..config import config
from ..exceptions import ConflictError, EntityNotFoundError, ValidationError
from ..logger import app_logger
from ..models import PasswordResetToken, User
from ..schemas import AdminUserCreate
from .email_service import EmailDeliveryError, EmailService

GENERIC_RESET_MESSAGE = (
    "If an administrator account matches that identifier, password reset instructions "
    "have been sent to its registered email address."
)


def _mask_identifier(value: str) -> str:
    cleaned = (value or "").strip()
    return f"{cleaned[:2]}***" if len(cleaned) > 2 else "***"


def _hash_reset_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class UserService:
    """Business logic for Super Admin user provisioning and secure password resets."""

    def __init__(self, db: Session, email_service: Optional[EmailService] = None):
        self.db = db
        self.email_service = email_service or EmailService()

    def list_staff_users(self) -> List[User]:
        """Return all admin and super_admin accounts ordered with super_admins first."""
        users = (
            self.db.query(User)
            .filter(or_(User.is_admin == True, User.role.in_(("admin", "super_admin"))))
            .all()
        )
        return sorted(users, key=lambda u: (0 if u.role == "super_admin" else 1, u.username.lower()))

    def create_admin_user(self, payload: AdminUserCreate, actor: User) -> User:
        """Provision a new admin or super_admin account with unique username & email."""
        username_low = payload.username.lower()
        email_low = payload.email.lower()

        existing = (
            self.db.query(User)
            .filter(
                or_(
                    func.lower(User.username) == username_low,
                    func.lower(User.email) == email_low,
                    func.lower(User.username) == email_low,
                    func.lower(User.email) == username_low,
                )
            )
            .first()
        )
        if existing:
            if existing.username.lower() == username_low:
                raise ConflictError("An account with this username already exists.")
            if existing.email.lower() == email_low:
                raise ConflictError("An account with this email address already exists.")
            raise ConflictError("Username or email conflicts with an existing account.")

        new_user = User(
            username=payload.username,
            email=payload.email,
            password_hash=get_password_hash(payload.password),
            is_admin=True,
            role=payload.role,
            token_version=0,
        )
        try:
            self.db.add(new_user)
            self.db.commit()
            self.db.refresh(new_user)
            app_logger.info(
                "Staff account created",
                extra={
                    "actor_username": actor.username,
                    "created_username": new_user.username,
                    "role": new_user.role,
                },
            )
            return new_user
        except SQLAlchemyError as exc:
            self.db.rollback()
            app_logger.error("Failed to create staff account", extra={"error": str(exc)})
            raise

    def delete_admin_user(self, user_id: int, actor: User) -> None:
        """Delete an admin account while preventing self-deletion and last super_admin removal."""
        if user_id is None or user_id <= 0:
            raise EntityNotFoundError("User", user_id)

        target = self.db.query(User).filter(User.id == user_id).first()
        if not target:
            raise EntityNotFoundError("User", user_id)

        if target.id == actor.id:
            raise ValidationError("You cannot delete your own account.")

        if target.role == "super_admin":
            super_admin_count = self.db.query(User).filter(User.role == "super_admin").count()
            if super_admin_count <= 1:
                raise ValidationError("Cannot remove the last super admin account.")

        try:
            deleted_username = target.username
            deleted_role = target.role
            self.db.delete(target)
            self.db.commit()
            app_logger.info(
                "Staff account deleted",
                extra={
                    "actor_username": actor.username,
                    "deleted_username": deleted_username,
                    "deleted_role": deleted_role,
                },
            )
        except SQLAlchemyError as exc:
            self.db.rollback()
            app_logger.error("Failed to delete staff account", extra={"error": str(exc), "user_id": user_id})
            raise

    def request_password_reset(
        self,
        identifier: str,
        client_ip: str,
        should_dispatch: bool = True,
    ) -> str:
        """
        Issue a single-use SHA-256 hashed reset token and email it to the matching admin.
        Returns an identical constant message regardless of whether the account exists.
        """
        if not self.email_service.is_configured():
            app_logger.error("Password reset requested while email transport is not configured")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Password reset email service is not configured. Please contact a Super Admin.",
            )

        ident_low = identifier.strip().lower()
        masked = _mask_identifier(identifier)

        user = (
            self.db.query(User)
            .filter(
                or_(
                    func.lower(User.username) == ident_low,
                    func.lower(User.email) == ident_low,
                ),
                or_(User.is_admin == True, User.role.in_(("admin", "super_admin"))),
            )
            .first()
        )

        if user is None or not should_dispatch:
            # Exercise equivalent hashing work when skipping to avoid timing side channels
            _hash_reset_token(secrets.token_urlsafe(32))
            app_logger.info(
                "Password reset request handled without email dispatch",
                extra={"identifier_prefix": masked, "suppressed": user is not None},
            )
            return GENERIC_RESET_MESSAGE

        now = datetime.now(timezone.utc)
        raw_token = secrets.token_urlsafe(32)
        token_hash = _hash_reset_token(raw_token)
        expires_at = now + timedelta(minutes=config.PASSWORD_RESET_EXPIRE_MINUTES)

        try:
            # Invalidate any previously issued unused tokens for this user
            (
                self.db.query(PasswordResetToken)
                .filter(
                    PasswordResetToken.user_id == user.id,
                    PasswordResetToken.used_at.is_(None),
                )
                .update({"used_at": now}, synchronize_session=False)
            )
            reset_row = PasswordResetToken(
                user_id=user.id,
                token_hash=token_hash,
                expires_at=expires_at,
                requested_ip=client_ip[:64] if client_ip else None,
            )
            self.db.add(reset_row)
            self.db.commit()
        except SQLAlchemyError as exc:
            self.db.rollback()
            app_logger.error("Database error storing password reset token", extra={"error": str(exc)})
            raise

        try:
            self.email_service.send_password_reset_email(
                to_email=user.email,
                username=user.username,
                raw_token=raw_token,
                expires_minutes=config.PASSWORD_RESET_EXPIRE_MINUTES,
            )
        except EmailDeliveryError as exc:
            # Revoke the unsent token and log the error without exposing account existence
            try:
                reset_row.used_at = datetime.now(timezone.utc)
                self.db.commit()
            except SQLAlchemyError:
                self.db.rollback()
            app_logger.error(
                "Password reset email delivery failed",
                extra={"identifier_prefix": masked, "error": str(exc)},
            )

        return GENERIC_RESET_MESSAGE

    def confirm_password_reset(self, raw_token: str, new_password: str, client_ip: str) -> User:
        """
        Verify a single-use reset token, update the password hash, invalidate all unused tokens,
        and bump token_version to revoke every existing JWT session cookie.
        """
        cleaned_token = (raw_token or "").strip()
        if not cleaned_token:
            raise ValidationError("Invalid or expired password reset token.")

        candidate_hash = _hash_reset_token(cleaned_token)
        token_row = (
            self.db.query(PasswordResetToken)
            .filter(PasswordResetToken.token_hash == candidate_hash)
            .first()
        )
        if not token_row or not hmac.compare_digest(token_row.token_hash, candidate_hash):
            raise ValidationError("Invalid or expired password reset token.")

        now = datetime.now(timezone.utc)
        if token_row.used_at is not None:
            raise ValidationError("Invalid or expired password reset token.")

        expires_at = token_row.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= now:
            raise ValidationError("Invalid or expired password reset token.")

        user = token_row.user
        if not user or not (user.is_admin or user.role in ("admin", "super_admin")):
            raise ValidationError("Invalid or expired password reset token.")

        try:
            token_row.used_at = now
            (
                self.db.query(PasswordResetToken)
                .filter(
                    PasswordResetToken.user_id == user.id,
                    PasswordResetToken.used_at.is_(None),
                )
                .update({"used_at": now}, synchronize_session=False)
            )
            user.password_hash = get_password_hash(new_password)
            user.token_version = (user.token_version or 0) + 1
            self.db.commit()
            self.db.refresh(user)
        except SQLAlchemyError as exc:
            self.db.rollback()
            app_logger.error("Database error confirming password reset", extra={"error": str(exc)})
            raise

        login_rate_limiter.record_login_success(client_ip, user.username)
        login_rate_limiter.record_login_success(client_ip, user.email)
        app_logger.info(
            "Password reset completed and active sessions revoked",
            extra={"username": user.username, "ip": client_ip},
        )
        return user
