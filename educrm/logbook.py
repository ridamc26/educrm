"""The logbook: every view, message, change and refusal, in a chain that shows tampering.

Each entry carries a keyed mark over its own content plus the previous entry's
mark. Change, remove or reorder an entry and every later mark stops matching.
The key is not in the database, so a copy of the database cannot be re-marked.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
from pathlib import Path

from .db import Database, now
from .vault import Vault

START = "0" * 64


def _mark(key: bytes, prev: str, entry: list) -> str:
    content = json.dumps(entry, separators=(",", ":"), ensure_ascii=True)
    return hmac.new(key, f"{prev}|{content}".encode(), hashlib.sha256).hexdigest()


class Logbook:
    def __init__(self, db: Database, vault: Vault, seal_file: Path):
        self.db, self._key, self._seal_file = db, vault.log_key, seal_file
        self._sealing = threading.Lock()
        self._sealed = 0

    def write(self, action: str, *, staff_id=None, device_id=None, ip=None, student_id=None, seeded_at: int | None = None, **detail) -> int:
        """Add an entry. `detail` holds ids, counts and codes, never personal data.

        The database's own write lock keeps entries in order. A second lock here could freeze
        the server: some entries are written inside a larger change that already holds the first.
        """
        with self.db.writing() as c:
            last = c.execute("SELECT seq, mark FROM log ORDER BY seq DESC LIMIT 1").fetchone()
            seq, prev = (last["seq"] + 1, last["mark"]) if last else (1, START)
            text = json.dumps(detail, separators=(",", ":"), ensure_ascii=True, sort_keys=True)
            entry = [seq, seeded_at or now(), staff_id, device_id, ip, action, student_id, text]
            c.execute(
                "INSERT INTO log(seq,at,staff_id,device_id,ip,action,student_id,detail,prev,mark) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (*entry, prev, _mark(self._key, prev, entry)),
            )
            return seq

    def seal(self) -> None:
        """Note the latest entry outside the database, so a cut-off tail shows too."""
        with self._sealing:
            last = self.db.one("SELECT seq, mark FROM log ORDER BY seq DESC LIMIT 1")
            if last and last["seq"] != self._sealed:
                note = f"{last['seq']}:{last['mark']}"
                check = hmac.new(self._key, note.encode(), hashlib.sha256).hexdigest()
                self._seal_file.parent.mkdir(parents=True, exist_ok=True)
                fresh = self._seal_file.with_suffix(".new")  # swapped in whole, so a power cut cannot leave half a seal
                fresh.write_text(f"{note}:{check}", encoding="ascii")
                try:
                    os.replace(fresh, self._seal_file)
                except PermissionError:  # Windows, while a virus scanner reads the old one; the next round catches up
                    return
                self._sealed = last["seq"]

    def forget_seal(self) -> None:
        with self._sealing:
            self._sealed = 0
            self._seal_file.unlink(missing_ok=True)

    def verify(self, db: Database | None = None) -> dict:
        """Re-check every entry from the first one."""
        prev, expected, checked = START, 1, 0
        sealed, mark_at_seal = self._read_seal(), None
        for r in (db or self.db).each("SELECT * FROM log ORDER BY seq"):
            entry = [r["seq"], r["at"], r["staff_id"], r["device_id"], r["ip"], r["action"], r["student_id"], r["detail"]]
            if r["seq"] != expected:
                return {"ok": False, "checked": checked, "broken_at": expected, "why": f"Entry {expected} is missing"}
            if r["prev"] != prev or not hmac.compare_digest(r["mark"], _mark(self._key, prev, entry)):
                return {"ok": False, "checked": checked, "broken_at": r["seq"], "why": f"Entry {r['seq']} was changed after it was written"}
            prev, expected, checked = r["mark"], expected + 1, checked + 1
            if sealed and r["seq"] == sealed[0]:
                mark_at_seal = r["mark"]
        if sealed and mark_at_seal != sealed[1]:
            return {"ok": False, "checked": checked, "broken_at": checked + 1, "why": f"The log ends at {checked} but {sealed[0]} entries were sealed"}
        return {"ok": True, "checked": checked, "broken_at": None, "why": ""}

    def _read_seal(self) -> tuple[int, str] | None:
        if not self._seal_file.exists():
            return None
        try:
            seq, mark, check = self._seal_file.read_text(encoding="ascii").split(":")
        except ValueError:
            return (-1, "unreadable")
        wanted = hmac.new(self._key, f"{seq}:{mark}".encode(), hashlib.sha256).hexdigest()
        return (int(seq), mark) if hmac.compare_digest(check, wanted) else (-1, "forged")
