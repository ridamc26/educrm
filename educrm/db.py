"""SQLite storage. One file, no database server to buy, patch or expose."""
from __future__ import annotations

import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS teams(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, level TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS programmes(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, level TEXT NOT NULL, duration TEXT NOT NULL,
  fee INTEGER NOT NULL, hostel INTEGER NOT NULL, deadline TEXT NOT NULL, starts TEXT NOT NULL,
  eligibility TEXT NOT NULL, scholarship TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS staff(
  id INTEGER PRIMARY KEY, login TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('counsellor','lead','manager')),
  team_id INTEGER REFERENCES teams(id), languages TEXT NOT NULL DEFAULT '["English"]',
  capacity INTEGER NOT NULL DEFAULT 60, on_duty INTEGER NOT NULL DEFAULT 1,
  extension TEXT NOT NULL DEFAULT '', password TEXT NOT NULL,
  failed INTEGER NOT NULL DEFAULT 0, retry_at INTEGER NOT NULL DEFAULT 0,
  frozen TEXT, resumed_at INTEGER NOT NULL DEFAULT 0, last_assigned INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1);

CREATE TABLE IF NOT EXISTS devices(
  id TEXT PRIMARY KEY, label TEXT NOT NULL, public_key TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('waiting','registered','removed')),
  code TEXT, browser TEXT, asked_at INTEGER NOT NULL, decided_at INTEGER, decided_by INTEGER,
  last_seen INTEGER, last_ip TEXT);

CREATE TABLE IF NOT EXISTS sessions(
  token_hash TEXT PRIMARY KEY, staff_id INTEGER NOT NULL REFERENCES staff(id),
  device_id TEXT NOT NULL REFERENCES devices(id), started_at INTEGER NOT NULL,
  seen_at INTEGER NOT NULL, ends_at INTEGER NOT NULL, locked INTEGER NOT NULL DEFAULT 0,
  ended_at INTEGER, ended_why TEXT);

CREATE TABLE IF NOT EXISTS networks(
  id INTEGER PRIMARY KEY, cidr TEXT NOT NULL UNIQUE, label TEXT NOT NULL, added_at INTEGER NOT NULL);

CREATE TABLE IF NOT EXISTS students(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, city TEXT NOT NULL DEFAULT '',
  programme_id INTEGER REFERENCES programmes(id), language TEXT NOT NULL DEFAULT 'English',
  source TEXT NOT NULL, stage TEXT NOT NULL DEFAULT 'new', stage_at INTEGER NOT NULL, closed_why TEXT,
  team_id INTEGER REFERENCES teams(id), owner_id INTEGER REFERENCES staff(id),
  assigned_at INTEGER, assigned_why TEXT,
  created_at INTEGER NOT NULL, first_reply_at INTEGER, last_in_at INTEGER, last_out_at INTEGER,
  waiting_since INTEGER, at_desk_since INTEGER, next_at INTEGER, next_note TEXT,
  adult INTEGER, guardian TEXT, erased_at INTEGER);
CREATE INDEX IF NOT EXISTS students_owner ON students(owner_id, stage);
CREATE INDEX IF NOT EXISTS students_team ON students(team_id, stage);

CREATE TABLE IF NOT EXISTS contacts(
  id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK(kind IN ('phone','email','whatsapp')), label TEXT NOT NULL DEFAULT 'own',
  sealed BLOB NOT NULL, fingerprint TEXT NOT NULL, shown TEXT NOT NULL, added_at INTEGER NOT NULL,
  UNIQUE(student_id, fingerprint));
CREATE INDEX IF NOT EXISTS contacts_fingerprint ON contacts(fingerprint);

CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
  at INTEGER NOT NULL, channel TEXT NOT NULL, direction TEXT NOT NULL CHECK(direction IN ('in','out','office')),
  kind TEXT NOT NULL, sealed BLOB, meta TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL DEFAULT 'done',
  staff_id INTEGER REFERENCES staff(id), provider TEXT, provider_ref TEXT, cost_paise REAL NOT NULL DEFAULT 0,
  UNIQUE(provider, provider_ref));
CREATE INDEX IF NOT EXISTS events_student ON events(student_id, at);
CREATE INDEX IF NOT EXISTS events_kind ON events(kind, at);
CREATE INDEX IF NOT EXISTS events_staff ON events(staff_id, at);
CREATE INDEX IF NOT EXISTS events_channel ON events(channel, direction, at);

CREATE TABLE IF NOT EXISTS consents(
  id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
  state TEXT NOT NULL CHECK(state IN ('asked','given','withdrawn','refused')),
  given_by TEXT NOT NULL DEFAULT 'student', notice TEXT NOT NULL, via TEXT NOT NULL, at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS consents_student ON consents(student_id, at);

CREATE TABLE IF NOT EXISTS links(
  token_hash TEXT PRIMARY KEY, kind TEXT NOT NULL, student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
  event_id INTEGER, ends_at INTEGER NOT NULL, used_at INTEGER, code_hash TEXT, checked_at INTEGER);

CREATE TABLE IF NOT EXISTS templates(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, language TEXT NOT NULL, body TEXT NOT NULL, purpose TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS answers(
  id INTEGER PRIMARY KEY, programme_id INTEGER REFERENCES programmes(id), question TEXT NOT NULL,
  also TEXT NOT NULL DEFAULT '[]', body TEXT NOT NULL, hindi TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL CHECK(state IN ('waiting','approved','removed')), written_by INTEGER REFERENCES staff(id), written_at INTEGER NOT NULL,
  approved_by INTEGER REFERENCES staff(id), approved_at INTEGER, used INTEGER NOT NULL DEFAULT 0);

CREATE TABLE IF NOT EXISTS questions(
  id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
  event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE, at INTEGER NOT NULL, about TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('ready','open','done')), had_answer INTEGER NOT NULL, sealed BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS questions_student ON questions(student_id, state);
CREATE INDEX IF NOT EXISTS questions_state ON questions(state, at);
CREATE INDEX IF NOT EXISTS questions_at ON questions(at);

CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY, at INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
  staff_id INTEGER, device_id TEXT, ip TEXT, times INTEGER NOT NULL DEFAULT 1, closed_at INTEGER, closed_by INTEGER);

CREATE TABLE IF NOT EXISTS log(
  seq INTEGER PRIMARY KEY, at INTEGER NOT NULL, staff_id INTEGER, device_id TEXT, ip TEXT,
  action TEXT NOT NULL, student_id INTEGER, detail TEXT NOT NULL, prev TEXT NOT NULL, mark TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS log_student ON log(student_id);
CREATE INDEX IF NOT EXISTS log_staff ON log(staff_id, at);
CREATE INDEX IF NOT EXISTS log_at ON log(at);
CREATE TRIGGER IF NOT EXISTS log_no_edit BEFORE UPDATE ON log
  BEGIN SELECT RAISE(ABORT, 'the log cannot be edited'); END;
CREATE TRIGGER IF NOT EXISTS log_no_delete BEFORE DELETE ON log
  BEGIN SELECT RAISE(ABORT, 'the log cannot be deleted'); END;
"""


def now() -> int:
    """Current time in milliseconds."""
    return int(time.time() * 1000)


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._writing = threading.RLock()
        self._open: list[sqlite3.Connection] = []
        self._connection().executescript(SCHEMA)

    def _connection(self) -> sqlite3.Connection:
        connection = getattr(self._local, "connection", None)
        if connection is None:
            connection = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False, timeout=10)
            connection.row_factory = sqlite3.Row
            connection.executescript(
                "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA foreign_keys=ON;"
                "PRAGMA secure_delete=ON; PRAGMA busy_timeout=10000;"
            )
            self._local.connection = connection
            self._local.depth = 0
            self._open.append(connection)
        return connection

    def all(self, sql: str, *args) -> list[sqlite3.Row]:
        return self._connection().execute(sql, args).fetchall()

    def one(self, sql: str, *args) -> sqlite3.Row | None:
        return self._connection().execute(sql, args).fetchone()

    def each(self, sql: str, *args):
        """Go through a large result without loading it all at once."""
        yield from self._connection().execute(sql, args)

    def value(self, sql: str, *args):
        row = self.one(sql, *args)
        return row[0] if row else None

    @contextmanager
    def writing(self):
        """One writer at a time. Nested blocks join the outer transaction."""
        with self._writing:
            connection = self._connection()
            if self._local.depth == 0:
                connection.execute("BEGIN IMMEDIATE")
            self._local.depth += 1
            try:
                yield connection
            except BaseException:
                self._local.depth -= 1
                if self._local.depth == 0:
                    connection.execute("ROLLBACK")
                raise
            else:
                self._local.depth -= 1
                if self._local.depth == 0:
                    connection.execute("COMMIT")

    def run(self, sql: str, *args) -> int:
        """Run one write. Returns the new row id."""
        with self.writing() as connection:
            return connection.execute(sql, args).lastrowid

    def setting(self, key: str, default: str = "") -> str:
        found = self.value("SELECT value FROM settings WHERE key=?", key)
        return default if found is None else found

    def set_setting(self, key: str, value: str) -> None:
        self.run("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", key, value)

    @contextmanager
    def rebuilding(self):
        """Demo only: empty every table and fill them again as one change. Everyone else sees the old data until it is complete."""
        with self._writing:
            connection = self._connection()
            connection.execute("PRAGMA foreign_keys=OFF")  # SQLite ignores this once a change has begun
            try:
                with self.writing():
                    for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
                        connection.execute(f'DROP TABLE "{name}"')
                    statement = ""
                    for line in SCHEMA.splitlines(keepends=True):
                        statement += line
                        if sqlite3.complete_statement(statement):
                            connection.execute(statement)
                            statement = ""
                    yield
            finally:
                connection.execute("PRAGMA foreign_keys=ON")

    def close(self) -> None:
        for connection in self._open:
            try:
                connection.close()
            except sqlite3.Error:
                pass
        self._open.clear()
        self._local = threading.local()
