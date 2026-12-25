"""
src/auth.py — Upstream Clinical AI: Authentication Utilities

Provides password hashing, verification, and JWT token management for the
FastAPI backend. Intended to be imported by api.py only.

Configuration:
    SECRET_KEY               : Loaded from the .env file (required in production).
    ALGORITHM                : HS256 (HMAC + SHA-256).
    ACCESS_TOKEN_EXPIRE_MINUTES: Session lifetime in minutes (default: 120).
"""

# ── Standard library ──────────────────────────────────────────────────────────
import os
from datetime import datetime, timedelta
from typing import Optional

# ── Third-party ───────────────────────────────────────────────────────────────
from uuid import uuid4
import bcrypt
import jwt
from dotenv import load_dotenv

# ── Configuration ─────────────────────────────────────────────────────────────
load_dotenv()

SECRET_KEY: str = os.environ["SECRET_KEY"]
ALGORITHM: str = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES: int = 120


# ── Password Utilities ────────────────────────────────────────────────────────

def hash_password(password: str) -> str:
    """Hash a plain-text password using bcrypt with an auto-generated salt.

    Args:
        password: The plain-text password string to hash.

    Returns:
        A bcrypt-hashed password string (UTF-8 decoded), safe to store in the DB.
    """
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(password.encode("utf-8"), salt)
    return hashed.decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain-text password against a stored bcrypt hash.

    Args:
        plain_password: The raw password string provided by the user at login.
        hashed_password: The bcrypt hash string stored in the database.

    Returns:
        True if the password matches the hash, False otherwise.
    """
    return bcrypt.checkpw(
        plain_password.encode("utf-8"),
        hashed_password.encode("utf-8"),
    )


# ── JWT Token Utilities ───────────────────────────────────────────────────────

def create_access_token(data: dict) -> str:
    """Generate a signed JWT access token with an expiry timestamp.

    Args:
        data: A dict of claims to embed in the token payload. Must include
            a 'sub' (subject) key containing the doctor's database ID as a string.

    Returns:
        A signed JWT string that can be returned to the client and used
        in the Authorization header for subsequent requests.
    """
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire, "jti": uuid4().hex})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def verify_token(token: str) -> Optional[dict]:
    """Decode and validate a JWT access token.

    Args:
        token: The raw JWT string from the Authorization header.

    Returns:
        The decoded payload dict if the token is valid and not expired.
        Returns None if the token is expired or has an invalid signature.
    """
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError:
        return None