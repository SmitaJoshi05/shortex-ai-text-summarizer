"""Versioned SQLite upgrade from the unversioned Phase 2 schema.

Never infer dates for historical records or discard invalid legacy rows.
"""
from sqlalchemy import inspect
from sqlalchemy.exc import SQLAlchemyError

VERSION = 1


def upgrade(engine):
    from db import db, Summary, AuthSession
    try:
        with engine.connect() as connection:
            # Serialize concurrent application startup and make SQLite DDL transactional.
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            try:
                tables = set(inspect(connection).get_table_names())
                if "shortex_schema_version" in tables:
                    versions = connection.exec_driver_sql(
                        "SELECT version FROM shortex_schema_version"
                    ).scalars().all()
                    if versions != [VERSION]:
                        raise RuntimeError("Unsupported Shortex schema version.")
                    connection.commit()
                    return
                expected = {"user", "summary", "auth_session"}
                if tables & expected:
                    if "user" not in tables:
                        raise RuntimeError("Incomplete legacy database; restore or repair before migration.")
                    if {c["name"] for c in inspect(connection).get_columns("user")} != {"id", "email", "password"}:
                        raise RuntimeError("Unexpected legacy user schema; migration stopped.")
                    if connection.exec_driver_sql(
                        "SELECT 1 FROM sqlite_master WHERE type='trigger' AND tbl_name IN ('summary','auth_session')"
                    ).first():
                        raise RuntimeError("Custom legacy triggers require manual migration review.")
                    for table in tables - expected:
                        if any(fk["referred_table"] in {"summary", "auth_session"}
                               for fk in inspect(connection).get_foreign_keys(table)):
                            raise RuntimeError("Custom legacy references require manual migration review.")
                    legacy = {
                        "summary": (Summary, {"id", "user_id", "text", "summary"},
                                    "INSERT INTO summary (id, user_id, text, summary) SELECT id, user_id, text, summary FROM summary_phase2"),
                        "auth_session": (AuthSession, {"token_digest", "user_id", "expires_at"},
                                         "INSERT INTO auth_session (token_digest, user_id, expires_at) SELECT token_digest, user_id, expires_at FROM auth_session_phase2"),
                    }
                    for name, (model, columns, copy_sql) in legacy.items():
                        if name not in tables:
                            continue
                        actual = {c["name"] for c in inspect(connection).get_columns(name)}
                        if actual != columns:
                            raise RuntimeError("Unexpected legacy schema; migration stopped without changes.")
                        old = name + "_phase2"
                        if old in tables:
                            raise RuntimeError("Unexpected migration backup table; migration stopped.")
                        # Existing index names are global in SQLite. Remove only known old indexes
                        # after the rename, then recreate through the new model.
                        connection.exec_driver_sql(f"ALTER TABLE {name} RENAME TO {old}")
                        for index in inspect(connection).get_indexes(old):
                            if index["name"] not in {"ix_auth_session_user_id", "ix_auth_session_expires_at"}:
                                raise RuntimeError("Unexpected legacy index; migration stopped.")
                            connection.exec_driver_sql(f'DROP INDEX "{index["name"]}"')
                        model.__table__.create(connection)
                        connection.exec_driver_sql(copy_sql)
                        connection.exec_driver_sql(f"DROP TABLE {old}")
                db.metadata.create_all(connection)
                if connection.exec_driver_sql("PRAGMA foreign_key_check").first():
                    raise RuntimeError("Legacy foreign key violations; migration stopped.")
                connection.exec_driver_sql(
                    "CREATE TABLE shortex_schema_version (version INTEGER PRIMARY KEY)"
                )
                connection.exec_driver_sql("INSERT INTO shortex_schema_version VALUES (?)", (VERSION,))
                connection.commit()
            except Exception:
                connection.rollback()
                raise
    except SQLAlchemyError:
        raise RuntimeError("Database migration failed; no migration was committed. Check legacy data and backup.") from None
