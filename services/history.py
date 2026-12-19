import time
from datetime import datetime, timezone

import click
from sqlalchemy import delete, insert, literal, or_, select

from db import AuthSession, Summary, db

RETENTION_CHOICES = {"30": 30, "90": 90, "forever": None}


def save_summary(user_id, summary, retention, token_digest):
    """Authorize and insert in a single statement after potentially slow inference."""
    now = int(time.time())
    days = RETENTION_CHOICES[retention]
    expiry = now + days * 86400 if days else None
    valid_session = select(
        AuthSession.user_id, literal(summary), literal(now), literal(expiry),
    ).where(
        AuthSession.token_digest == token_digest,
        AuthSession.user_id == user_id,
        AuthSession.expires_at > now,
    )
    statement = insert(Summary).from_select(
        ["user_id", "summary", "created_at", "expires_at"], valid_session,
    ).returning(Summary.id)
    saved = db.session.execute(statement).scalar_one_or_none() is not None
    db.session.commit()
    return saved


def visible_history(user_id):
    return Summary.query.filter(
        Summary.user_id == user_id,
        or_(Summary.expires_at.is_(None), Summary.expires_at > int(time.time())),
    )


def history_page(user_id, page, per_page, order, search=""):
    query = visible_history(user_id)
    if search:
        query = query.filter(Summary.summary.icontains(search, autoescape=True))
    # Legacy dates remain unknown; they sort last in either direction.
    if order == "oldest":
        query = query.order_by(Summary.created_at.asc().nulls_last(), Summary.id.asc())
    else:
        query = query.order_by(Summary.created_at.desc().nulls_last(), Summary.id.desc())
    return query.paginate(page=page, per_page=per_page, error_out=False, max_per_page=100)


def delete_summaries(user_id, summary_id=None):
    statement = delete(Summary).where(Summary.user_id == user_id)
    if summary_id is not None:
        statement = statement.where(Summary.id == summary_id)
    result = db.session.execute(statement)
    db.session.commit()
    return result.rowcount


def format_utc(value):
    return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if value is not None else "Unknown"


def register_retention_command(app):
    app.add_template_filter(format_utc, "utc_time")

    @app.cli.command("purge-expired-summaries")
    def purge_expired_summaries():
        """Delete only summaries whose explicitly selected retention has expired."""
        result = db.session.execute(delete(Summary).where(Summary.expires_at <= int(time.time())))
        count = result.rowcount
        db.session.commit()
        click.echo(f"Purged {count} expired summaries.")
