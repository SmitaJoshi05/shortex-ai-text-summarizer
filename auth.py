import click
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from email_validator import EmailNotValidError, validate_email
from flask import Blueprint, redirect, render_template, request, url_for
from sqlalchemy import delete, func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import check_password_hash

from db import AuthSession, User, db
from security import current_user, digest, establish_session, limiter, revoke_current_session

auth_bp = Blueprint("auth", __name__)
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


def login_account_key():
    # Bound input and avoid storing email addresses in rate-limit keys.
    raw = request.form.get("email", "")
    try:
        raw = normalize_email(raw)
    except ValueError:
        raw = raw.strip().lower()[:254]
    return digest(raw)


@auth_bp.route("/signup", methods=["GET", "POST"])
@limiter.limit("5 per minute; 20 per hour", methods=["POST"])
def signup():
    if request.method == "GET":
        return render_template("auth.html", signup=True)
    try:
        email = normalize_email(request.form.get("email", ""))
    except ValueError:
        return render_template("auth.html", signup=True, error="Enter a valid email address."), 400
    password = request.form.get("password", "")
    if not valid_new_password(password):
        return render_template("auth.html", signup=True, error="Use 12–128 characters for your password."), 400
    try:
        if User.query.filter(func.lower(User.email) == email).first():
            return render_template("auth.html", signup=True, error="Unable to register with those details."), 400
        user = User(email=email, password=hasher.hash(password))
        db.session.add(user)
        db.session.flush()
        establish_session(user.id)
    except IntegrityError:
        db.session.rollback()
        return render_template("auth.html", signup=True, error="Unable to register with those details."), 400
    return redirect(url_for("dashboard"))


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute; 30 per hour", methods=["POST"])
@limiter.limit("10 per 15 minutes", key_func=login_account_key, methods=["POST"])
def login():
    if request.method == "GET":
        return render_template("auth.html", signup=False)
    password = request.form.get("password", "")
    try:
        email = normalize_email(request.form.get("email", ""))
    except ValueError:
        email = None
    user = find_user(email) if email else None
    if len(password) > 128 or len(password.encode("utf-8")) > 512:
        return render_template("auth.html", signup=False, error="Invalid email or password."), 401
    if not verify_password(user.password if user else dummy_hash, password) or user is None:
        return render_template("auth.html", signup=False, error="Invalid email or password."), 401
    if not user.password.startswith("$argon2id$") or hasher.check_needs_rehash(user.password):
        user.password = hasher.hash(password)
    establish_session(user.id)
    return redirect(url_for("dashboard"))


@auth_bp.post("/logout")
def logout():
    # Also revoke the server-side token, so an old cookie cannot be replayed.
    current_user()
    revoke_current_session()
    db.session.commit()
    return redirect(url_for("landing"))


def register_reset_command(app):
    @app.cli.command("reset-password")
    @click.option("--email", prompt=True, help="Existing account email")
    @click.password_option(confirmation_prompt=True)
    def reset_password(email, password):
        """Local administrator recovery for legacy or locked accounts."""
        try:
            email = normalize_email(email)
        except ValueError:
            raise click.ClickException("Unable to reset account.") from None
        if not valid_new_password(password):
            raise click.ClickException("Use 12–128 characters.")
        user = find_user(email)
        if user is None:
            raise click.ClickException("Unable to reset account; verify account uniqueness.")
        try:
            user.password = hasher.hash(password)
            db.session.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            raise click.ClickException("Account reset failed.") from None
        click.echo("Password reset; existing sessions revoked.")
