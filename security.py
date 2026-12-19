import hashlib
import secrets
import re
import time

from flask import current_app, g, session
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import delete

from db import AuthSession, User, db

csrf = CSRFProtect()
limiter = Limiter(key_func=get_remote_address, default_limits=[])


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def valid_session_token(token):
    return isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", token) is not None


def current_user():
    """Load and validate the signed cookie against a revocable server-side session."""
    if "current_user" in g:
        return g.current_user
    g.current_user = None
    token = session.get("auth_token")
    uid = session.get("user_id")
    if valid_session_token(token) and type(uid) is int and uid > 0:
        record = db.session.get(AuthSession, digest(token))
        if record and record.user_id == uid and record.expires_at > int(time.time()):
            g.current_user = db.session.get(User, uid)
    if g.current_user is None and (token is not None or uid is not None):
        session.clear()
    return g.current_user


def revoke_current_session():
    token = session.get("auth_token")
    if valid_session_token(token):
        record = db.session.get(AuthSession, digest(token))
        if record and record.user_id == session.get("user_id"):
            db.session.delete(record)
    session.clear()
    g.current_user = None


def establish_session(user_id):
    revoke_current_session()
    now = int(time.time())
    db.session.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
    token = secrets.token_urlsafe(32)
    expires_at = now + int(current_app.permanent_session_lifetime.total_seconds())
    db.session.add(AuthSession(token_digest=digest(token), user_id=user_id, expires_at=expires_at))
    db.session.commit()
    session.clear()
    session.permanent = True
    session["user_id"] = user_id
    session["auth_token"] = token



def login_required(view):
    from functools import wraps
    from flask import redirect, url_for

    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)
    return wrapped
