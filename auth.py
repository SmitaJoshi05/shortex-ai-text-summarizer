import click
import hmac
from flask import Blueprint, current_app, redirect, render_template, request, url_for
from sqlalchemy import delete, func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from db import AuthSession, User, db
from security import current_user, establish_session, limiter, revoke_current_session

from services.accounts import dummy_hash, find_user, hasher, normalize_email, valid_new_password, verify_password

auth_bp = Blueprint("auth", __name__)


def login_account_key():
    # Bound input and avoid storing email addresses in rate-limit keys.
    raw = request.form.get("email", "")
    try:
        raw = normalize_email(raw)
    except ValueError:
        raw = raw.strip().lower()[:254]
    return hmac.digest(current_app.secret_key.encode(), b"login-account:" + raw.encode(), "sha256").hex()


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
    return redirect(url_for("summaries.dashboard"))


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
    return redirect(url_for("summaries.dashboard"))


@auth_bp.post("/logout")
def logout():
    # Also revoke the server-side token, so an old cookie cannot be replayed.
    current_user()
    revoke_current_session()
    db.session.commit()
    return redirect(url_for("summaries.landing"))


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

