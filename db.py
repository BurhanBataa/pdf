import os
from contextlib import contextmanager

import psycopg2
from psycopg2.extras import RealDictCursor
from werkzeug.security import check_password_hash, generate_password_hash


def database_url():
    return os.environ.get(
        "DATABASE_URL",
        "postgresql://pdfreplace:pdfreplace@127.0.0.1:5432/pdfreplace"
    )


@contextmanager
def get_conn():
    conn = psycopg2.connect(database_url())
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id SERIAL PRIMARY KEY,
                    google_id TEXT UNIQUE,
                    email TEXT UNIQUE NOT NULL,
                    password_hash TEXT,
                    name TEXT,
                    picture TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    last_login_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash TEXT")
            cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_secret TEXT")
            cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_enabled BOOLEAN NOT NULL DEFAULT FALSE")
            cur.execute("ALTER TABLE users ALTER COLUMN google_id DROP NOT NULL")


def create_employee(email, password, name=None):
    email = email.strip().lower()
    password_hash = generate_password_hash(password)

    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                INSERT INTO users (email, password_hash, name)
                VALUES (%s, %s, %s)
                ON CONFLICT (email) DO UPDATE SET
                    password_hash = EXCLUDED.password_hash,
                    name = COALESCE(EXCLUDED.name, users.name)
                RETURNING id, google_id, email, name, picture, totp_enabled
                """,
                (email, password_hash, name or email)
            )
            return dict(cur.fetchone())


def authenticate_employee(email, password):
    email = (email or "").strip().lower()

    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, google_id, email, password_hash, name, picture,
                       totp_secret, totp_enabled
                FROM users
                WHERE email = %s
                """,
                (email,)
            )
            row = cur.fetchone()

    if not row or not row.get("password_hash"):
        return None

    if not check_password_hash(row["password_hash"], password or ""):
        return None

    user = dict(row)
    user.pop("password_hash", None)
    return user


def save_totp_secret(user_id, secret):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                UPDATE users
                SET totp_secret = %s,
                    totp_enabled = TRUE,
                    last_login_at = NOW()
                WHERE id = %s
                RETURNING id, google_id, email, name, picture, totp_secret, totp_enabled
                """,
                (secret, user_id)
            )
            row = cur.fetchone()
            return dict(row) if row else None


def touch_login(user_id):
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE users SET last_login_at = NOW() WHERE id = %s",
                (user_id,)
            )


def get_user(user_id):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, google_id, email, name, picture, totp_secret, totp_enabled
                FROM users
                WHERE id = %s
                """,
                (user_id,)
            )
            row = cur.fetchone()
            return dict(row) if row else None


def get_user_by_email(email):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, google_id, email, name, picture
                FROM users
                WHERE email = %s
                """,
                ((email or "").strip().lower(),)
            )
            row = cur.fetchone()
            return dict(row) if row else None
