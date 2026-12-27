"""Acesso ao banco: PostgreSQL (produção) ou SQLite (desenvolvimento local)."""
import os
import sqlite3
from contextlib import contextmanager

URL = os.environ.get("DATABASE_URL", "").strip()
IS_PG = URL.startswith(("postgres://", "postgresql://"))
SQLITE_PATH = os.environ.get("SQLITE_PATH", "vitoria.db")

if IS_PG:
    import psycopg
    from psycopg.rows import dict_row


@contextmanager
def tx(lock=False):
    """Transação. Com lock=True, as reservas são processadas uma de cada vez."""
    if IS_PG:
        conn = psycopg.connect(URL, row_factory=dict_row)
    else:
        conn = sqlite3.connect(SQLITE_PATH, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE" if lock else "BEGIN")

    def q(sql, params=()):
        if not IS_PG:
            sql = sql.replace("%s", "?")
        cur = conn.execute(sql, params or None) if IS_PG else conn.execute(sql, params)
        return [dict(r) for r in cur.fetchall()] if cur.description else []

    try:
        if IS_PG and lock:
            q("SELECT pg_advisory_xact_lock(811043)")
        yield q
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS images (id {pk}, mime TEXT NOT NULL, data {blob} NOT NULL);
CREATE TABLE IF NOT EXISTS services (
  id {pk}, name TEXT NOT NULL, category TEXT NOT NULL DEFAULT '', short TEXT NOT NULL DEFAULT '',
  details TEXT NOT NULL DEFAULT '', price_cents INTEGER, duration_min INTEGER NOT NULL,
  image_id INTEGER REFERENCES images(id), active INTEGER NOT NULL DEFAULT 1,
  home_ok INTEGER NOT NULL DEFAULT 1, sort INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS gallery (
  id {pk}, image_id INTEGER NOT NULL REFERENCES images(id), title TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL DEFAULT '', home INTEGER NOT NULL DEFAULT 0, sort INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS users (
  id {pk}, first_name TEXT NOT NULL, last_name TEXT NOT NULL, login_key TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL, phone TEXT NOT NULL DEFAULT '', must_change INTEGER NOT NULL DEFAULT 0,
  version INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS appointments (
  id {pk}, protocol TEXT NOT NULL UNIQUE, user_id INTEGER NOT NULL REFERENCES users(id),
  name TEXT NOT NULL, phone TEXT NOT NULL, service_id INTEGER NOT NULL REFERENCES services(id),
  service_name TEXT NOT NULL, price_cents INTEGER, fee_cents INTEGER NOT NULL DEFAULT 0,
  duration_min INTEGER NOT NULL, date TEXT NOT NULL, start_min INTEGER NOT NULL,
  location TEXT NOT NULL CHECK (location IN ('estudio','domicilio')),
  address TEXT NOT NULL DEFAULT '', district TEXT NOT NULL DEFAULT '', city TEXT NOT NULL DEFAULT '',
  reference TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL CHECK (status IN ('pendente','aguardando','confirmado','cancelado','concluido')),
  before_min INTEGER NOT NULL, after_min INTEGER NOT NULL,
  abs_start INTEGER NOT NULL, abs_end INTEGER NOT NULL, cancel_reason TEXT NOT NULL DEFAULT '',
  req_type TEXT, req_date TEXT, req_start INTEGER, req_reason TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_appt_date ON appointments(date);
CREATE TABLE IF NOT EXISTS codes (
  id {pk}, appointment_id INTEGER NOT NULL REFERENCES appointments(id), code_hash TEXT NOT NULL UNIQUE,
  expires_at TEXT NOT NULL, used_at TEXT, attempts INTEGER NOT NULL DEFAULT 0, revoked INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS hours (id {pk}, weekday INTEGER NOT NULL, start_min INTEGER NOT NULL, end_min INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS day_hours (id {pk}, date TEXT NOT NULL, start_min INTEGER NOT NULL, end_min INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS blocks (id {pk}, date TEXT NOT NULL, start_min INTEGER NOT NULL, end_min INTEGER NOT NULL, reason TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS notifications (
  id {pk}, kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, appointment_id INTEGER,
  created_at TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS history (id {pk}, appointment_id INTEGER NOT NULL, at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS messages (
  id {pk}, appointment_id INTEGER, at TEXT NOT NULL, recipient TEXT NOT NULL, phone TEXT NOT NULL,
  template TEXT NOT NULL, preview TEXT NOT NULL, status TEXT NOT NULL, error TEXT NOT NULL DEFAULT '', wa_id TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS attempts (id {pk}, key TEXT NOT NULL, at DOUBLE PRECISION NOT NULL);
"""

# Última barreira contra horário duplicado, garantida pelo próprio PostgreSQL.
PG_NO_OVERLAP = """
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'appt_no_overlap') THEN
    ALTER TABLE appointments ADD CONSTRAINT appt_no_overlap
      EXCLUDE USING gist (int4range(abs_start, abs_end) WITH &&)
      WHERE (status IN ('pendente','aguardando','confirmado','concluido'));
  END IF;
END $$
"""


def init_schema(q):
    sql = SCHEMA.format(
        pk="SERIAL PRIMARY KEY" if IS_PG else "INTEGER PRIMARY KEY AUTOINCREMENT",
        blob="BYTEA" if IS_PG else "BLOB",
    )
    for stmt in sql.split(";"):
        if stmt.strip():
            q(stmt)
    if IS_PG:
        q(PG_NO_OVERLAP)
