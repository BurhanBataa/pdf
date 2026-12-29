import os
from contextlib import contextmanager

import psycopg2
from psycopg2.extras import RealDictCursor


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
                    google_id TEXT UNIQUE NOT NULL,
                    email TEXT UNIQUE NOT NULL,
                    name TEXT,
                    picture TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    last_login_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )


def upsert_user(google_id, email, name, picture):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                INSERT INTO users (google_id, email, name, picture, last_login_at)
                VALUES (%s, %s, %s, %s, NOW())
                ON CONFLICT (google_id) DO UPDATE SET
                    email = EXCLUDED.email,
                    name = EXCLUDED.name,
                    picture = EXCLUDED.picture,
                    last_login_at = NOW()
                RETURNING id, google_id, email, name, picture
                """,
                (google_id, email, name, picture)
            )
            return dict(cur.fetchone())


def get_user(user_id):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, google_id, email, name, picture
                FROM users
                WHERE id = %s
                """,
                (user_id,)
            )
            row = cur.fetchone()
            return dict(row) if row else None
