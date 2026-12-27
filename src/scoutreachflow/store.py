"""SQLite is the single source of truth. Network work never holds a transaction."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

from .privacy import private_state
from .attachments import prepare_attachments
from .core import WorkflowError, canonical, digest, now, parse_time, stamp, profile_hash


class Store:
    def __init__(self, path: str | Path, config: dict):
        path = Path(path)
        private_state(path)
        self.db = sqlite3.connect(path, timeout=15, isolation_level=None)
        try:
            self._initialize(config)
        except BaseException:
            self.db.close()
            raise

    def _initialize(self, config: dict):
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, payload TEXT NOT NULL, expires TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS companies(
          domain TEXT PRIMARY KEY, name TEXT NOT NULL, decision TEXT NOT NULL,
          record TEXT NOT NULL, checked_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS messages(
          id TEXT PRIMARY KEY, domain TEXT NOT NULL, recipient TEXT NOT NULL,
          kind TEXT NOT NULL, parent_id TEXT, subject TEXT NOT NULL, body TEXT NOT NULL,
          content_hash TEXT NOT NULL, approval_hash TEXT, auto_eligible INTEGER NOT NULL,
          evidence_hash TEXT, attachments TEXT NOT NULL DEFAULT '[]',
          status TEXT NOT NULL DEFAULT 'draft', message_id TEXT NOT NULL UNIQUE,
          in_reply_to TEXT, created_at TEXT NOT NULL, sent_at TEXT, provider_receipt TEXT,
          UNIQUE(domain, kind, parent_id));
        CREATE UNIQUE INDEX IF NOT EXISTS one_initial ON messages(domain) WHERE kind='initial';
        CREATE UNIQUE INDEX IF NOT EXISTS one_acknowledgement ON messages(domain) WHERE kind='acknowledgement';
        CREATE TABLE IF NOT EXISTS attempts(
          id INTEGER PRIMARY KEY, message_id TEXT NOT NULL, kind TEXT NOT NULL,
          local_day TEXT NOT NULL, status TEXT NOT NULL, attempted_at TEXT NOT NULL,
          FOREIGN KEY(message_id) REFERENCES messages(id));
        CREATE TABLE IF NOT EXISTS suppressions(
          key TEXT PRIMARY KEY, reason TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS incoming(
          id TEXT PRIMARY KEY, domain TEXT NOT NULL, parent_id TEXT NOT NULL,
          sender TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL,
          received_at TEXT NOT NULL, category TEXT NOT NULL, human_confirmed INTEGER NOT NULL DEFAULT 0,
          FOREIGN KEY(parent_id) REFERENCES messages(id));
        CREATE TABLE IF NOT EXISTS audit(
          id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, event TEXT NOT NULL, data TEXT NOT NULL);
        """)
        with self.transaction():
            if "attachments" not in {row[1] for row in self.db.execute("PRAGMA table_info(messages)")}:
                self.db.execute("ALTER TABLE messages ADD COLUMN attachments TEXT NOT NULL DEFAULT '[]'")
            fingerprint = profile_hash(config)
            existing = self.meta("config_hash")
            if existing and existing != fingerprint:
                raise WorkflowError("Configuration changed. Use a new state file; import prior contact history first.")
            self.set_meta("config_hash", fingerprint)
            if not self.meta("created_at"):
                self.set_meta("created_at", stamp())

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        else:
            self.db.execute("COMMIT")

    def meta(self, key):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set_meta(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, str(value)))

    def audit(self, event, data):
        self.db.execute("INSERT INTO audit(created_at,event,data) VALUES (?,?,?)", (stamp(), event, canonical(data)))

    def cached(self, key):
        row = self.db.execute("SELECT * FROM cache WHERE key=?", (key,)).fetchone()
        return json.loads(row["payload"]) if row and parse_time(row["expires"]) > now() else None

    def cache(self, key, payload, hours):
        self.db.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?)", (
            key, canonical(payload), stamp(now() + timedelta(hours=hours))))

    def cleanup_cache(self, apply=False):
        cutoff = stamp()
        with self.transaction():
            count = self.db.execute("SELECT COUNT(*) FROM cache WHERE expires <= ?", (cutoff,)).fetchone()[0]
            if apply:
                self.db.execute("DELETE FROM cache WHERE expires <= ?", (cutoff,))
                self.audit("expired_cache_cleanup", {"deleted": count})
        return {"dry_run": not apply, "expired_cache_rows": count, "deleted": count if apply else 0}

    def suppression(self, host, email=""):
        row = self.db.execute("SELECT reason FROM suppressions WHERE key IN (?,?)", (host, email)).fetchone()
        return row[0] if row else None

    def suppress(self, key, reason):
        self.db.execute("INSERT OR REPLACE INTO suppressions VALUES (?,?,?)", (key, reason, stamp()))
        if "@" in key:
            self.db.execute("UPDATE messages SET status='cancelled',approval_hash=NULL WHERE recipient=? AND status='draft'", (key,))
        else:
            self.db.execute("UPDATE messages SET status='cancelled',approval_hash=NULL WHERE domain=? AND status='draft'", (key,))
        self.audit("suppression", {"key": key, "reason": reason})

    def company(self, host):
        return self.db.execute("SELECT * FROM companies WHERE domain=?", (host,)).fetchone()

    def record_company(self, host, name, decision, record, when=None):
        self.db.execute("INSERT OR REPLACE INTO companies VALUES (?,?,?,?,?)", (
            host, name, decision, canonical(record), stamp(when)))

    def has_initial_recipient(self, recipient, host):
        return self.db.execute("SELECT 1 FROM messages WHERE kind='initial' AND recipient=? AND domain!=?", (recipient, host)).fetchone() is not None

    def has_initial(self, host):
        return self.db.execute("SELECT 1 FROM messages WHERE domain=? AND kind='initial'", (host,)).fetchone() is not None

    def draft(self, config, host, recipient, kind, subject, body, auto_eligible=False,
              parent_id=None, in_reply_to=None, evidence_hash=None, replace=False, attachments=None):
        attachments = attachments or []
        content = {"sender": config["profile"]["email"], "recipient": recipient, "subject": subject,
                   "body": body, "kind": kind, "parent": parent_id, "in_reply_to": in_reply_to}
        if attachments:
            content["attachments"] = attachments
        content_hash = digest(content)
        identifier = digest([self.meta("config_hash"), host, kind, parent_id])[:24]
        if kind == "acknowledgement":
            existing = self.db.execute("SELECT id FROM messages WHERE domain=? AND kind='acknowledgement'", (host,)).fetchone()
            if existing:
                return existing[0]
        sender_host = config["profile"]["email"].rsplit("@", 1)[1]
        message_id = f"<os-{identifier}@{sender_host}>"
        self.db.execute("""INSERT OR IGNORE INTO messages
          (id,domain,recipient,kind,parent_id,subject,body,content_hash,auto_eligible,
           message_id,in_reply_to,created_at,evidence_hash,attachments) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            identifier, host, recipient, kind, parent_id, subject, body, content_hash,
            int(auto_eligible), message_id, in_reply_to, stamp(), evidence_hash, canonical(attachments)))
        if replace:
            previous = self.message(identifier)
            if (previous["content_hash"] != content_hash or previous["evidence_hash"] != evidence_hash
                    or previous["attachments"] != canonical(attachments)):
                self.db.execute("""UPDATE messages SET recipient=?,subject=?,body=?,content_hash=?,
                  approval_hash=NULL,auto_eligible=?,evidence_hash=?,attachments=? WHERE id=? AND status='draft'""", (
                    recipient, subject, body, content_hash, int(auto_eligible), evidence_hash, canonical(attachments), identifier))
        return identifier

    def message(self, identifier):
        row = self.db.execute("SELECT * FROM messages WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise WorkflowError("Unknown draft ID.")
        return row

    def approve(self, identifier, expected_hash, config=None):
        with self.transaction():
            row = self.message(identifier)
            if row["status"] != "draft" or row["content_hash"] != expected_hash:
                raise WorkflowError("Draft changed or cannot be approved. Export and review its current contents.")
            if config is not None:
                prepare_attachments(config, row)
            self.db.execute("UPDATE messages SET approval_hash=? WHERE id=?", (expected_hash, identifier))
            self.audit("approved", {"id": identifier, "content_hash": expected_hash})

    def edit(self, identifier, body, subject=None):
        if not isinstance(body, str) or not body.strip() or len(body) > 12000:
            raise WorkflowError("Use a nonempty plain text body under 12000 characters.")
        with self.transaction():
            row = self.message(identifier)
            if row["status"] != "draft":
                raise WorkflowError("Only unsent drafts can be edited.")
            subject = subject or row["subject"]
            from .core import one_line
            one_line(subject, "subject", 200)
            # A revision always requires a fresh manual approval, including in automatic mode.
            new_hash = digest([row["content_hash"], subject, body])
            self.db.execute("UPDATE messages SET body=?,subject=?,content_hash=?,approval_hash=NULL,auto_eligible=0 WHERE id=?", (
                body, subject, new_hash, identifier))
            self.audit("edited", {"id": identifier, "content_hash": new_hash})
