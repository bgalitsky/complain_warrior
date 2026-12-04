"""Opaque, revocable login sessions shared by Flask and Streamlit.

Sessions identify either a verified Google email or a local CW username.
The browser receives a random secret. SQLite stores only its SHA-256 digest.
"""
import hashlib
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

COOKIE_NAME = "__Host-cw_session"
SESSION_SECONDS = 12 * 60 * 60
TOKEN_DB = os.environ.get(
    "GMAIL_TOKEN_DB", str(Path(__file__).resolve().parent / "cw_gmail_tokens.sqlite")
)


def _connect(db_path):
    con = sqlite3.connect(db_path)
    con.execute("""CREATE TABLE IF NOT EXISTS cw_login_sessions (
        digest TEXT PRIMARY KEY, email TEXT NOT NULL, expires_at REAL NOT NULL
    )""")
    return con


def _digest(secret):
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def is_local_account(identity):
    return isinstance(identity, str) and re.fullmatch(r"cw:[a-z0-9][a-z0-9_.-]{2,39}", identity) is not None


def local_login(username, password, *, register, remote, db_path=TOKEN_DB):
    """Return a namespaced case owner after verifying or creating credentials."""
    username = username.strip().lower()
    owner = "cw:" + username
    if not is_local_account(owner) or not 1 <= len(password) <= 128:
        raise ValueError("Enter a valid username and password.")
    if register and len(password) < 12:
        raise ValueError("Choose a password with at least 12 characters.")
    con = _connect(db_path)
    try:
        with con:
            con.execute("""CREATE TABLE IF NOT EXISTS cw_local_accounts (
                owner TEXT PRIMARY KEY, password_hash TEXT NOT NULL)""")
            con.execute("""CREATE TABLE IF NOT EXISTS cw_auth_attempts (
                source TEXT PRIMARY KEY, window INTEGER NOT NULL, attempts INTEGER NOT NULL)""")
            # Bound expensive password verification and signup per source, across workers.
            window = int(time.time()) // 600
            source = _digest("local-auth:" + remote)
            con.execute("DELETE FROM cw_auth_attempts WHERE window < ?", (window,))
            con.execute("""INSERT INTO cw_auth_attempts VALUES (?, ?, 1)
                ON CONFLICT(source) DO UPDATE SET attempts=attempts+1""", (source, window))
            attempts = con.execute("SELECT attempts FROM cw_auth_attempts WHERE source=?", (source,)).fetchone()[0]
        if attempts > 30:
            raise ValueError("Too many sign-in attempts. Try again in ten minutes.")
        if register:
            password_hash = generate_password_hash(password, method="scrypt")
            with con:
                try:
                    con.execute("INSERT INTO cw_local_accounts VALUES (?, ?)", (owner, password_hash))
                except sqlite3.IntegrityError:
                    raise ValueError("That username is unavailable.") from None
        else:
            row = con.execute("SELECT password_hash FROM cw_local_accounts WHERE owner=?", (owner,)).fetchone()
            if not row or not check_password_hash(row[0], password):
                raise ValueError("Incorrect username or password.")
        return owner
    finally:
        con.close()


def create_session(email, db_path=TOKEN_DB):
    email = email.strip().lower()
    if not is_local_account(email) and "@" not in email:
        raise ValueError("An authenticated account is required")
    secret = secrets.token_urlsafe(32)
    con = _connect(db_path)
    try:
        with con:
            con.execute("DELETE FROM cw_login_sessions WHERE expires_at <= ?", (time.time(),))
            con.execute("INSERT INTO cw_login_sessions VALUES (?, ?, ?)",
                        (_digest(secret), email, time.time() + SESSION_SECONDS))
    finally:
        con.close()
    return secret


def session_email(secret, db_path=TOKEN_DB):
    if not isinstance(secret, str) or not 32 <= len(secret) <= 128:
        return None
    con = _connect(db_path)
    try:
        row = con.execute(
            "SELECT email FROM cw_login_sessions WHERE digest=? AND expires_at>?",
            (_digest(secret), time.time()),
        ).fetchone()
        return row[0] if row else None
    finally:
        con.close()


def revoke_session(secret, db_path=TOKEN_DB):
    if not secret:
        return
    con = _connect(db_path)
    try:
        with con:
            con.execute("DELETE FROM cw_login_sessions WHERE digest=?", (_digest(secret),))
    finally:
        con.close()
