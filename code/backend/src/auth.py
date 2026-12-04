from datetime import datetime, timedelta, timezone
import re
import secrets
from typing import Optional

from fastapi import Depends, HTTPException, status, Request
from fastapi.security import OAuth2PasswordBearer
import bcrypt
from sqlalchemy.orm import Session
import jwt
from jwt.exceptions import InvalidTokenError

from .database import get_db
from .models import User
from .config import config

# Configuration
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30  # Aligned with cookie max-age (30 minutes)

_PASSWORD_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_PASSWORD_UPPER_RE = re.compile(r"[A-Z]")
_PASSWORD_LOWER_RE = re.compile(r"[a-z]")
_PASSWORD_DIGIT_RE = re.compile(r"[0-9]")
_PASSWORD_SYMBOL_RE = re.compile(r"[^A-Za-z0-9\s]")


def validate_password_strength(password: str) -> str:
    """Validate strong password policy and bcrypt 72-byte ceiling."""
    if not isinstance(password, str) or not password:
        raise ValueError("Password is required.")
    if _PASSWORD_CONTROL_RE.search(password):
        raise ValueError("Password cannot contain control characters.")
    if len(password) < 12:
        raise ValueError("Password must be at least 12 characters long.")
    if len(password.encode("utf-8")) > 72:
        raise ValueError("Password must be 72 UTF-8 bytes or fewer.")
    if not _PASSWORD_UPPER_RE.search(password):
        raise ValueError("Password must include at least one uppercase letter.")
    if not _PASSWORD_LOWER_RE.search(password):
        raise ValueError("Password must include at least one lowercase letter.")
    if not _PASSWORD_DIGIT_RE.search(password):
        raise ValueError("Password must include at least one digit.")
    if not _PASSWORD_SYMBOL_RE.search(password):
        raise ValueError("Password must include at least one special character.")
    return password


def generate_secure_random_password(length: int = 16) -> str:
    """Generate a CSPRNG password satisfying all complexity rules."""
    if length < 12 or length > 64:
        raise ValueError("Password length must be between 12 and 64 characters.")
    upper = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    lower = "abcdefghijkmnopqrstuvwxyz"
    digits = "23456789"
    symbols = "!@#$%^&*-_=+?"
    all_chars = upper + lower + digits + symbols

    chars = [
        secrets.choice(upper),
        secrets.choice(lower),
        secrets.choice(digits),
        secrets.choice(symbols),
    ]
    chars.extend(secrets.choice(all_chars) for _ in range(length - len(chars)))
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)

def verify_password(plain_password, hashed_password):
    return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))

def get_password_hash(password):
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, config.JWT_SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

def get_token_from_cookie(request: Request):
    token = request.cookies.get("access_token")
    if not token:
        auth_header = request.headers.get("Authorization")
        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header[7:]
    if token:
        token = token.strip('"').strip("'")
        if token.startswith("Bearer "):
            token = token[7:]
        elif token.startswith("Bearer%20"):
            token = token[9:]
    return token

def get_current_user(request: Request, db: Session = Depends(get_db)):
    token = get_token_from_cookie(request)
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated"
        )
    try:
        payload = jwt.decode(token, config.JWT_SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        token_version = payload.get("tv", 0)
        if username is None:
            raise credentials_exception
    except InvalidTokenError:
        raise credentials_exception

    user = db.query(User).filter(User.username == username).first()
    if user is None:
        raise credentials_exception
    if token_version != (user.token_version or 0):
        raise credentials_exception
    return user


def get_current_admin_user(current_user: User = Depends(get_current_user)):
    if not (current_user.is_admin or current_user.role in ("admin", "super_admin")):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The user doesn't have enough privileges"
        )
    return current_user


def get_current_super_admin_user(current_user: User = Depends(get_current_user)):
    if current_user.role != "super_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Super admin privileges required"
        )
    return current_user
