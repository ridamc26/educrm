"""The outside world, for demos: Meta, the phone operator, the mail server and the
student's own phone.

It lives in its own file and knows only what a carrier would know: addresses and
the messages that passed through. What a student sends from here comes back in the
provider's real webhook format, signed, through the same public door as live traffic.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from email.message import EmailMessage
from pathlib import Path

from ..bus import Bus
from ..db import now
from .messages import Outgoing


class Outside:
    name = "simulator"

    def __init__(self, path: Path, bus: Bus, whatsapp_secret: str, exotel_secret: str):
        self.bus, self.whatsapp_secret, self.exotel_secret = bus, whatsapp_secret, exotel_secret
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(
            "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;"
            "CREATE TABLE IF NOT EXISTS people(phone TEXT PRIMARY KEY, email TEXT, name TEXT, about TEXT, place INTEGER);"
            "CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, address TEXT, channel TEXT, mine INTEGER, subject TEXT, text TEXT, at INTEGER);"
            "CREATE INDEX IF NOT EXISTS messages_address ON messages(address, at);")

    def _run(self, sql: str, *args) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    @contextmanager
    def rebuilding(self):
        """Empty every phone and fill it again as one change. A phone that asks meanwhile waits."""
        with self._lock:
            self._db.execute("BEGIN")
            try:
                self._db.execute("DELETE FROM people")
                self._db.execute("DELETE FROM messages")
                yield
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---- people whose phones we can hold in a demo -------------------------

    def add_person(self, phone: str, name: str, about: str, email: str = "", place: int = 0) -> None:
        self._run("INSERT OR REPLACE INTO people(phone,email,name,about,place) VALUES(?,?,?,?,?)", phone, email, name, about, place)

    def meet(self, phone: str, name: str, about: str) -> None:
        """Someone new wrote to the college. In a demo, their phone can be held too, to see our reply arrive."""
        self._run("INSERT OR IGNORE INTO people(phone,email,name,about,place) VALUES(?,'',?,?,99)", phone, name, about)

    def people(self) -> list[dict]:
        return [dict(r) for r in self._run("SELECT * FROM people ORDER BY place, name")]

    def remember(self, address: str, channel: str, mine: bool, text: str, at: int | None = None, subject: str = "") -> None:
        self._run("INSERT INTO messages(address,channel,mine,subject,text,at) VALUES(?,?,?,?,?,?)", address, channel, int(mine), subject, text, at or now())

    def history(self, *addresses: str) -> list[dict]:
        marks = ",".join("?" * len(addresses))
        rows = self._run(f"SELECT * FROM (SELECT * FROM messages WHERE address IN ({marks}) ORDER BY at DESC, id DESC LIMIT 200) ORDER BY at, id", *addresses)
        return [dict(r) for r in rows]

    # ---- the office reaches the student ------------------------------------

    def send(self, m: Outgoing) -> str:
        self.remember(m.to, m.channel, False, m.text, subject=m.subject)
        self.bus.send(f"phone:{m.to}", "message", channel=m.channel)
        return f"sim-{secrets.token_hex(8)}"

    def dial(self, event_id: int, extension: str, number: str) -> str:
        self.bus.send(f"phone:{number}", "call", state="ringing", event_id=event_id)
        return f"sim-call-{event_id}"

    def call_changed(self, number: str, event_id: int, state: str) -> None:
        self.bus.send(f"phone:{number}", "call", state=state, event_id=event_id)

    def holding(self, number: str) -> bool:
        """Is someone holding this phone in an open window?"""
        return self.bus.online(f"phone:{number}")

    # ---- the student reaches the office ------------------------------------

    def write(self, address: str, channel: str, text: str, name: str = "", subject: str = "", hide_number: bool = False) -> dict:
        """What the provider would post to our public door for this message."""
        self.remember(address, channel, True, text, subject=subject)
        if channel == "whatsapp":
            contact = {"profile": {"name": name}, "user_id": handle_for(address)}
            message = {"id": f"wamid.{secrets.token_hex(12)}", "timestamp": str(now() // 1000), "type": "text", "text": {"body": text},
                       "from_user_id": handle_for(address)}
            if not hide_number:
                contact["wa_id"] = message["from"] = address.lstrip("+")
            body = json.dumps({"object": "whatsapp_business_account", "entry": [{"id": "0", "changes": [{"field": "messages", "value": {
                "messaging_product": "whatsapp", "contacts": [contact], "messages": [message]}}]}]}, ensure_ascii=False).encode()
            signature = "sha256=" + hmac.new(self.whatsapp_secret.encode(), body, hashlib.sha256).hexdigest()
            return {"path": "/hooks/whatsapp", "body": body, "headers": {"x-hub-signature-256": signature, "content-type": "application/json"}}
        if channel == "sms":
            return {"path": "/hooks/sms", "query": {"key": self.exotel_secret}, "fields": {"SmsSid": secrets.token_hex(12), "From": address, "Body": text}}
        mail = EmailMessage()
        mail["From"], mail["To"], mail["Subject"] = f"{name} <{address}>", "admissions@jacaranda.example", subject or "Question about admission"
        mail["Message-ID"] = f"<{secrets.token_hex(12)}@student.example>"
        mail.set_content(text)
        return {"path": "/hooks/email", "query": {"key": self.exotel_secret}, "body": mail.as_bytes()}


def handle_for(address: str) -> str:
    """A stand-in for the business-scoped id that Meta gives each WhatsApp user."""
    return "IN.demo" + hashlib.sha256(address.encode()).hexdigest()[:16]
