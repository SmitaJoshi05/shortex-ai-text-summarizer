from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event

db = SQLAlchemy()


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(100), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)


class Summary(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    # Original text is legacy-only; new summaries never persist it.
    text = db.Column(db.Text, nullable=True)
    summary = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.Integer, nullable=True)  # UTC epoch; unknown for legacy rows
    expires_at = db.Column(db.Integer, nullable=True)
    __table_args__ = (
        db.Index("ix_summary_owner_created", "user_id", "created_at", "id"),
        db.Index("ix_summary_expires_at", "expires_at"),
        db.CheckConstraint("expires_at IS NULL OR (created_at IS NOT NULL AND expires_at > created_at)",
                           name="ck_summary_expiry"),
        {"sqlite_autoincrement": True},
    )


class AuthSession(db.Model):
    """Revocable session identifier; only its digest is persisted."""
    token_digest = db.Column(db.String(64), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True)
    expires_at = db.Column(db.Integer, nullable=False, index=True)


def init_db(app):
    db.init_app(app)
    from migrations import upgrade
    with app.app_context():
        engine = db.engine
        if engine.dialect.name != "sqlite":
            raise RuntimeError("Phase 3 migrations support SQLite only; no other database was modified.")

        @event.listens_for(engine, "connect")
        def configure_sqlite(connection, _record):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=10000")
            cursor.execute("PRAGMA secure_delete=ON")
            cursor.close()

        upgrade(engine)
