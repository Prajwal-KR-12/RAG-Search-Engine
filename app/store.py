"""SQLite owns metadata and access rules; source files never live in public static files."""
import hashlib
import hmac
import os
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DATA = Path(os.getenv("RAG_DATA_DIR", "data"))


@contextmanager
def db():
    DATA.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATA / "rag.sqlite", timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000).hex()


def init():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users (
          id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, salt TEXT NOT NULL,
          password TEXT NOT NULL, team TEXT NOT NULL, admin INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS sessions (
          token TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
          expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS documents (
          id TEXT PRIMARY KEY, title TEXT NOT NULL, filename TEXT NOT NULL, kind TEXT NOT NULL,
          teams TEXT NOT NULL, status TEXT NOT NULL, error TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS chunks (
          id TEXT PRIMARY KEY, document_id TEXT REFERENCES documents(id) ON DELETE CASCADE,
          page INTEGER, heading TEXT, text TEXT NOT NULL, embedding TEXT, embedding_model TEXT);
        CREATE INDEX IF NOT EXISTS chunk_document ON chunks(document_id);
        """)


def create_user(username, password, team, admin=False):
    salt = secrets.token_hex(16)
    with db() as c:
        c.execute("INSERT OR IGNORE INTO users(username,salt,password,team,admin) VALUES(?,?,?,?,?)",
                  (username, salt, password_hash(password, salt), team, int(admin)))


def verify(user, password):
    return hmac.compare_digest(user["password"], password_hash(password, user["salt"]))
