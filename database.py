"""SQLite database connection and initialization helpers."""
import os
import sqlite3
from flask import current_app, g


def get_db():
    """Return a per-request SQLite connection with foreign keys enabled."""
    if "db" not in g:
        db_path = current_app.config["DATABASE"]
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        g.db = conn
    return g.db


def close_db(e=None):
    """Close the database connection at the end of a request."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Create all tables defined in schema.sql."""
    db = get_db()
    schema_path = os.path.join(current_app.root_path, "schema.sql")
    with open(schema_path, "r", encoding="utf-8") as f:
        db.executescript(f.read())
    db.commit()


def init_app(app):
    """Register teardown handler with the Flask app."""
    app.teardown_appcontext(close_db)
