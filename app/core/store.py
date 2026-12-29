"""SQLite metadata store (lead-owned).

Design: AES-GCM encrypted blob columns (produced by app/vault) protect
``cases.payload_enc`` (including title, facts, tasks, correction history and
draft history), ``findings.payload_enc``, and ``evidence.original_enc``.
Non-blob columns — including IDs, workspace (``org_id``), case ``kind``,
``status``, ``sensitive``, timestamps, evidence ``sha256``/``size_bytes``/
``content_type``/``page_count``, findings ``rule_id``/``rule_version``/
``status``, prospective ``audit_events`` chain rows, and ``meta`` schema/KDF/
verifier keys — are stored in plaintext and remain readable from the database
file even while the vault is locked. ``organisations`` and ``backups`` tables
are defined in the schema and currently unused by the UI. This module never
sees keys/passwords.
"""
from __future__ import annotations

import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from app.core.audit import event_hash

SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS organisations (
  id TEXT PRIMARY KEY, name_enc BLOB, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cases (
  id TEXT PRIMARY KEY, org_id TEXT NOT NULL, kind TEXT NOT NULL,
  status TEXT NOT NULL, payload_enc BLOB, payload_nonce BLOB,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, sensitive INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS evidence (
  id TEXT PRIMARY KEY, case_id TEXT NOT NULL, org_id TEXT NOT NULL,
  sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL, content_type TEXT,
  original_enc BLOB, nonce BLOB, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS findings (
  id TEXT PRIMARY KEY, case_id TEXT NOT NULL, rule_id TEXT NOT NULL,
  rule_version TEXT NOT NULL, status TEXT NOT NULL, payload_enc BLOB, nonce BLOB,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit_events (
  id TEXT PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL,
  subject_id TEXT, created_at TEXT NOT NULL, prev_hash TEXT, hash TEXT);
CREATE TABLE IF NOT EXISTS backups (
  id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, created_at TEXT NOT NULL, note TEXT);
"""


class Store:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            # Older evidence has no extracted count. NULL keeps pagination unknown.
            if not any(r["name"] == "page_count" for r in self._conn.execute("PRAGMA table_info(evidence)")):
                self._conn.execute("ALTER TABLE evidence ADD COLUMN page_count INTEGER")
            cur = self._conn.execute("SELECT value FROM meta WHERE key='schema_version'")
            row = cur.fetchone()
            if row is None:
                self._conn.execute("INSERT INTO meta(key,value) VALUES('schema_version',?)",
                                   (str(SCHEMA_VERSION),))
            self._conn.commit()

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex

    def execute(self, sql: str, params: tuple = ()):
        """All access is parameterized; callers must never interpolate values."""
        with self._lock:
            if self._conn.in_transaction:
                return self._conn.execute(sql, params)
            with self._conn:
                return self._conn.execute(sql, params)

    @contextmanager
    def transaction(self, *, immediate=False):
        """Keep the connection private through commit/rollback. Never await inside."""
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield self

    def record_event(self, action: str, subject: str):
        """Append after the business write, while SQLite holds the writer lock."""
        with self._lock:
            if not self._conn.in_transaction:
                raise RuntimeError("Audit event requires a workflow transaction")
            head = self._conn.execute(
                "SELECT hash FROM audit_events ORDER BY rowid DESC LIMIT 1").fetchone()
            prev = head["hash"] if head else None
            actor = "local-app"
            now = datetime.now(timezone.utc).isoformat()
            digest = event_hash(prev, actor, action, subject, now)
            saved = self.execute(
                "INSERT INTO audit_events(id,actor,action,subject_id,created_at,prev_hash,hash) "
                "VALUES(?,?,?,?,?,?,?)",
                (self.new_id(), actor, action, subject, now, prev, digest))
            if saved.rowcount != 1:
                raise sqlite3.IntegrityError("Audit event was not recorded")

    def query(self, sql: str, params: tuple = ()):
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def close(self):
        with self._lock:
            self._conn.close()
