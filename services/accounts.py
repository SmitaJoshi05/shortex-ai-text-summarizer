"""Account validation and password verification, independent of HTTP routes."""
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from email_validator import EmailNotValidError, validate_email
from sqlalchemy import func
from werkzeug.security import check_password_hash

from db import User

hasher = PasswordHasher()
# A dummy hash prevents a missing user from bypassing the expensive verification step.
dummy_hash = hasher.hash("not-a-user-password")


def normalize_email(value):
    if len(value) > 254:
        raise ValueError("Invalid email")
    try:
        email = validate_email(value.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError as exc:
        raise ValueError("Invalid email") from exc
    if len(email) > 100:
        raise ValueError("Invalid email")
    return email


def valid_new_password(password):
    return 12 <= len(password) <= 128 and len(password.encode("utf-8")) <= 512


def find_user(email):
    # An older database may have mixed-case addresses. Ambiguous accounts fail closed.
    matches = User.query.filter(func.lower(User.email) == email).limit(2).all()
    return matches[0] if len(matches) == 1 else None


def verify_password(stored, password):
    try:
        if stored.startswith("$argon2id$"):
            return hasher.verify(stored, password)
        if stored.startswith(("scrypt:", "pbkdf2:")):
            return check_password_hash(stored, password)
    except (ValueError, VerificationError, InvalidHashError):
        return False
    # Never compare or authenticate legacy plaintext passwords.
    try:
        hasher.verify(dummy_hash, password)
    except VerificationError:
        pass
    return False


