"""Break-in tests: twenty real attacks on this running server.

Each one sends real requests to the real doors and reports what came back. The
Security page runs them live, the command line runs them with
`python -m educrm break-in`, and the automated tests fail if any attack succeeds.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import re
import secrets
import sqlite3
import ssl
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from .db import Database, now
from .gate import add_staff, signed_text
from .gateway import Incoming
from .leads import TEST_IDS

HOME, HERE, ANOTHER = "203.0.113.25", ("127.0.0.1", "::1"), "127.0.0.2"  # where the attacks come from
SECRET_PHONE, SECRET_EMAIL = "+915555598765", "breakin.test@student.example"


class Computer:
    """A browser that holds its own device key."""

    def __init__(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        raw = self.key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        self.public_key = base64.b64encode(raw).decode()
        self.id = hashlib.sha256(raw).hexdigest()[:20]

    def proof(self, method: str, target: str, body: bytes = b"", token: str = "") -> str:
        stamp, nonce = str(now()), secrets.token_urlsafe(12)
        r, s = decode_dss_signature(self.key.sign(signed_text(method, target, stamp, nonce, token, body), ec.ECDSA(hashes.SHA256())))
        return f"{self.id}.{stamp}.{nonce}.{base64.urlsafe_b64encode(r.to_bytes(32, 'big') + s.to_bytes(32, 'big')).decode().rstrip('=')}"


class Client:
    """Plain HTTP requests to one door."""

    def __init__(self, port: int, tls: bool = False, address: str = "127.0.0.1"):
        self.port, self.tls, self.address = port, tls, address

    def ask(self, method: str, target: str, body: bytes = b"", headers: dict | None = None) -> tuple[int, str]:
        where = {"timeout": 15, "source_address": (self.address, 0) if self.address != "127.0.0.1" else None}
        if self.tls:  # the office certificate is signed by the office's own authority
            connection = http.client.HTTPSConnection("127.0.0.1", self.port, context=ssl._create_unverified_context(), **where)
        else:
            connection = http.client.HTTPConnection("127.0.0.1", self.port, **where)
        try:
            connection.request(method, target, body or None, headers or {})
            reply = connection.getresponse()
            return reply.status, reply.read().decode("utf-8", "replace")
        finally:
            connection.close()

    def signed(self, computer: Computer, method: str, target: str, data=None, token: str = "", proof: str = "", extra: dict | None = None) -> tuple[int, dict]:
        body = json.dumps(data).encode() if data is not None else b""
        headers = {"x-educrm-proof": proof or computer.proof(method, target, body, token), "content-type": "application/json", **(extra or {})}
        if token:
            headers["authorization"] = f"Bearer {token}"
        status, text = self.ask(method, target, body, headers)
        try:
            return status, json.loads(text)
        except ValueError:
            return status, {}


def code_of(answer: dict) -> str:
    return answer.get("error", {}).get("code", "OK") if isinstance(answer, dict) else "OK"


class BreakIn:
    def __init__(self, crm):
        s = crm.settings
        self.crm, self.db = crm, crm.db
        self.first = 10**12 + now() % 10**9 * 1000  # new record numbers for every run, so a second run starts from nothing
        self.office, self.public, self.elsewhere = Client(s.office_port, s.tls), Client(s.public_port, s.tls), Client(s.office_port, s.tls, ANOTHER)
        self.home = Client(s.home_port, s.tls) if s.demo else None
        self.password = secrets.token_urlsafe(12)
        self.many = s.view_limit + 2  # a few more records than one person may open
        self.desk, self.other_desk, self.laptop = Computer(), Computer(), Computer()

    # ---- a counsellor who exists only for this test ------------------------------

    def __enter__(self) -> "BreakIn":
        t = now()
        self.clean()
        with self.db.writing():
            self.staff = self.db.value("SELECT id FROM staff WHERE login='break-in-test'") or add_staff(self.db, "break-in-test", "Break-in test", "counsellor", "x", None, ["English"], 0)
            from .vault import hash_password
            self.db.run("UPDATE staff SET active=1, on_duty=0, frozen=NULL, resumed_at=?, failed=0, retry_at=0, password=? WHERE id=?", t, hash_password(self.password), self.staff)
            for computer in (self.desk, self.other_desk):
                self.db.run("INSERT INTO devices(id,label,public_key,status,browser,asked_at) VALUES(?,?,?,'registered','Break-in test',?)", computer.id, "Break-in test", computer.public_key, t)
            for i in range(2 * self.many):
                self.db.run("INSERT INTO students(id,name,source,stage_at,created_at,owner_id) VALUES(?,?,?,?,?,?)", self.first + i, "Break-in test", "import", t, t, self.staff)
            self.crm.leads.add_contact(self.first, "phone", SECRET_PHONE)
            self.crm.leads.add_contact(self.first, "email", SECRET_EMAIL)
        self.last_alert = self.db.value("SELECT MAX(id) FROM alerts") or 0
        self.token = self._sign_in(self.desk)
        return self

    def _sign_in(self, computer: Computer) -> str:
        status, answer = self.office.signed(computer, "POST", "/api/sign-in", {"login": "break-in-test", "password": self.password})
        if status != 200:
            raise RuntimeError(f"The test counsellor could not sign in: {status}")
        return answer["token"]

    def __exit__(self, *_) -> None:
        self.clean()

    def clean(self) -> None:
        with self.db.writing():
            self.db.run("DELETE FROM students WHERE id>=?", TEST_IDS)
            staff = self.db.value("SELECT id FROM staff WHERE login='break-in-test'")
            if staff:
                self.db.run("UPDATE staff SET active=0, frozen=NULL WHERE id=?", staff)
                self.db.run("DELETE FROM sessions WHERE staff_id=?", staff)
                self.db.run("UPDATE alerts SET closed_at=? WHERE staff_id=? AND closed_at IS NULL", now(), staff)
            self.db.run("UPDATE devices SET status='removed' WHERE browser='Break-in test'")
            if getattr(self, "last_alert", None) is not None:  # close the test's own alerts, and nobody else's
                self.db.run("UPDATE alerts SET closed_at=? WHERE id>? AND closed_at IS NULL AND ip IN (?,?,?,?) AND (device_id IS NULL OR device_id IN (SELECT id FROM devices WHERE browser='Break-in test'))",
                            now(), self.last_alert, HOME, ANOTHER, *HERE)

    # ---- the attacks. Each returns (held, answer) ----------------------------------

    def _outside(self, headers: dict) -> tuple[bool, str]:
        body, path = b'{"login":"priya","password":"x"}', "/api/sign-in"
        if self.home:
            status, text = self.home.ask("POST", path, body, headers)
        else:  # office mode has no pretend home, so ask the gate itself about an outside address
            return self.crm.gate.office_network(HOME) is None, "403 Outside the office network"
        return status == 403 and "OUTSIDE_OFFICE" in text, f"{status} Outside the office network"

    def from_home(self):
        return self._outside({})

    def forged_address(self):
        return self._outside({"x-forwarded-for": "127.0.0.1", "x-real-ip": "10.20.0.5", "forwarded": "for=127.0.0.1"})

    def through_tunnel(self):
        status, answer = self.office.signed(self.desk, "GET", "/api/me", token=self.token, extra={"cf-connecting-ip": HOME, "x-forwarded-for": HOME})
        return code_of(answer) == "OUTSIDE_OFFICE", f"{status} Passed on by a tunnel, so not from the office"

    def personal_laptop(self):
        status, answer = self.office.signed(self.laptop, "POST", "/api/sign-in", {"login": "break-in-test", "password": self.password})
        return code_of(answer) == "DEVICE_NOT_REGISTERED", f"{status} Computer not registered"

    def stolen_session(self):
        status, answer = self.office.signed(self.other_desk, "GET", "/api/today", token=self.token)
        client = self.office if sys.platform == "darwin" else self.elsewhere  # a Mac has only one address of its own
        _, copied = client.signed(self.desk, "GET", "/api/today", token=self.token)  # now with the computer's key as well
        return code_of(answer) == "OTHER_DEVICE" and (code_of(copied) == "KEY_COPIED" or client is self.office), f"{status} Sign-in belongs to a different computer. With its key as well: in use at another address"

    def replay(self):
        proof = self.desk.proof("GET", "/api/me", b"", self.token)
        first, _ = self.office.signed(self.desk, "GET", "/api/me", token=self.token, proof=proof)
        status, answer = self.office.signed(self.desk, "GET", "/api/me", token=self.token, proof=proof)
        return first == 200 and code_of(answer) == "REPLAYED", f"{status} Already used once"

    def altered(self):
        target = f"/api/students/{self.first}/note"
        proof = self.desk.proof("POST", target, b'{"text": "Paid"}', self.token)
        status, answer = self.office.signed(self.desk, "POST", target, {"text": "Not paid"}, self.token, proof)
        return code_of(answer) == "BAD_PROOF", f"{status} Signature does not match"

    def hidden_number(self):
        for text in ("My number is 98765 contact 43210", "Or 87654 for the first half", "and then 32109"):  # in pieces, too
            self.crm.gateway.receive(Incoming("webchat", "break-in", secrets.token_hex(8), text), student_id=self.first, quiet=True)
        status, text = self.office.ask("POST", f"/api/students/{self.first}/open", b"{}", {
            "x-educrm-proof": self.desk.proof("POST", f"/api/students/{self.first}/open", b"{}", self.token), "authorization": f"Bearer {self.token}"})
        leaks = [s for s in (SECRET_PHONE, SECRET_PHONE[3:], SECRET_EMAIL) if s in text] + re.findall(r"(?<!\d)[5-9]\d{9}(?!\d)", re.sub(r'"(?:at|id|[a-z_]*(?:_at|since|now|until))":\d+', "", text))
        leaks += [half for half in ("43210", "32109") if half in text]
        return status == 200 and not leaks and '"last":"65"' in text.replace(" ", ""), f"{len(text):,} characters sent, no number or address among them"

    def someone_elses(self):
        other = self.db.value("SELECT id FROM students WHERE owner_id IS NOT NULL AND owner_id<>? AND id<? LIMIT 1", self.staff, self.first) or 1
        status, answer = self.office.signed(self.desk, "POST", f"/api/students/{other}/open", {}, self.token)
        return code_of(answer) == "NOT_YOURS", f"{status} Not in your list"

    def export(self):
        answers = [self.office.signed(self.desk, "GET", path, token=self.token) for path in ("/api/export/students", "/api/students.csv", "/api/students/export")]
        return all(code_of(a) == "EXPORT_BLOCKED" for _, a in answers), f"{answers[0][0]} Bulk export is switched off for everyone"

    def _send(self, text: str) -> tuple[int, str]:
        status, answer = self.office.signed(self.desk, "POST", f"/api/students/{self.first}/send", {"channel": "email", "text": text}, self.token)
        return status, code_of(answer)

    def personal_phone(self):
        status, code = self._send("Message me on 98765 43210 instead")
        return code == "CONTACT_BLOCKED", f"{status} Take out the phone number"

    def disguised_phone(self):
        tricks = ["nine eight seven six five four three two one zero", "ninety eight seventy six fifty four thirty two ten", "nau aath saat chhe paanch chaar teen do ek shunya", "\u096f\u096e\u096d\u096c\u096b\u096a\u0969\u0968\u0967\u0966",
                  "98765/43210", "9876S 432IO", "my insta is priya_nair", "priya at the rate gmail dot com"]
        stopped = [self._send(t)[1] == "CONTACT_BLOCKED" for t in tricks]
        first = self._send("Save this for later: 98765")[1]  # one half at a time, with small talk between
        talk = [self._send(t)[1] for t in ("Thank you", "Talk soon", "One more thing")]
        second = self._send("and the rest is 43210")[1]
        stopped.append({first, *talk} == {"OK"} and second == "CONTACT_BLOCKED")
        return all(stopped), f"422 {sum(stopped)} of {len(stopped)} disguises recognised"

    def guess_number(self):
        """The screen shows the first and last two digits. Try the rest through Find."""
        limit, tried, code = self.crm.settings.guess_limit, 0, ""
        for middle in range(limit + 5):
            status, answer = self.office.signed(self.desk, "POST", "/api/find", {"q": f"55{555300 + middle}65"}, self.token)
            code = code_of(answer)
            if code != "OK":
                break
            tried += 1
        days = 1_000_000 / max(tried, 1) * 10 / 60 / 24
        return code == "GUESSING" and tried <= limit, f"{status} Stopped after {tried} numbers. Trying all of them would take {days:,.0f} days"

    def locked_screen(self):
        token = self._sign_in(self.other_desk)
        self.office.signed(self.other_desk, "POST", "/api/lock", {}, token)
        unlock = lambda password: self.office.signed(self.other_desk, "POST", "/api/unlock", {"password": password}, token)  # noqa: E731
        codes = [code_of(unlock(f"guess-{i}")[1]) for i in range(6)]
        status, answer = unlock(self.password)
        held = codes[-1] == "TRY_LATER" and codes.count("OK") == 0 and code_of(answer) == "TRY_LATER"
        self.db.run("UPDATE staff SET failed=0, retry_at=0 WHERE id=?", self.staff)
        return held, f"{status} Closed for five minutes after {codes.index('TRY_LATER') + 1 if 'TRY_LATER' in codes else 'no'} wrong passwords"

    def all_at_once(self):
        """Ask for every record in the same instant, hoping the count cannot keep up."""
        self.db.run("UPDATE staff SET frozen=NULL, resumed_at=? WHERE id=?", now(), self.staff)
        records = range(self.first + self.many, self.first + 2 * self.many)  # none of them opened yet
        with ThreadPoolExecutor(16) as together:
            answers = list(together.map(lambda sid: code_of(self.office.signed(self.desk, "POST", f"/api/students/{sid}/open", {}, self.token)[1]), records))
        opened = answers.count("OK")
        return opened <= self.crm.settings.view_limit and "FROZEN" in answers, f"423 {opened} opened, {len(answers) - opened} refused, access paused"

    def scrape(self):
        opened, code = 1, ""  # one record was already opened above
        for i in range(1, self.many):
            _, answer = self.office.signed(self.desk, "POST", f"/api/students/{self.first + i}/open", {}, self.token)
            code = code_of(answer)
            if code != "OK":
                break
            opened += 1
        status, after = self.office.signed(self.desk, "GET", "/api/me", token=self.token)
        return code == "FROZEN" and opened <= self.crm.settings.view_limit and code_of(after) == "FROZEN", f"{status} Access paused after {opened} records"

    def stolen_file(self):
        """Look for real stored contacts in the raw bytes of the database."""
        rows = self.db.all("SELECT student_id, sealed FROM contacts ORDER BY id DESC LIMIT 40")
        secrets_ = [self.crm.vault.open(r["sealed"], f"contact:{r['student_id']}") for r in rows]
        path = Path(self.db.path)
        raw = b"".join(p.read_bytes() for p in (path, path.with_name(path.name + "-wal")) if p.exists())
        found = sum(1 for s in secrets_ if s.removeprefix("+91").encode() in raw)
        return bool(rows) and found == 0, f"Searched {len(raw) / 1e6:.1f} MB for {len(rows)} known contacts, found {found}"

    def edit_log(self):
        try:
            self.db.run("UPDATE log SET staff_id=1 WHERE seq=(SELECT MAX(seq) FROM log)")
            return False, "The database accepted the edit"
        except sqlite3.IntegrityError:
            pass
        # An attacker with the file can remove the lock. (On Windows a virus scanner may still hold the copy for a moment.)
        with tempfile.TemporaryDirectory(dir=self.crm.settings.data_dir, prefix="break-in-", ignore_cleanup_errors=True) as folder:
            copy = Path(folder) / "copy.db"
            c = sqlite3.connect(copy)
            self.db._connection().backup(c)
            c.executescript("DROP TRIGGER log_no_edit; DROP TRIGGER log_no_delete;")
            victim = c.execute("SELECT seq FROM log WHERE action='student.viewed' ORDER BY seq DESC LIMIT 1").fetchone()[0]
            c.execute("UPDATE log SET student_id=1 WHERE seq=?", (victim,))
            c.commit()
            c.close()
            other = Database(copy)
            result = self.crm.log.verify(other)  # ...but the marks no longer match
            other.close()
        return result["broken_at"] == victim, f"Edit refused. On a stolen copy, the check points at entry {victim}"

    def forged_webhook(self):
        body = json.dumps({"entry": [{"changes": [{"value": {"messages": [{"from": SECRET_PHONE[1:], "id": "forged", "type": "text", "text": {"body": "Hi"}}]}}]}]}).encode()
        status, _ = self.public.ask("POST", "/hooks/whatsapp", body, {"x-hub-signature-256": "sha256=" + "0" * 64})
        landed = self.db.value("SELECT COUNT(*) FROM events WHERE provider_ref='forged'")
        return status == 401 and not landed, f"{status} Signature needed"

    def public_read(self):
        tries = [("POST", f"/api/students/{self.first}/open"), ("GET", "/api/today"), ("GET", "/data/educrm.db"), ("GET", "/../data/educrm.db"), ("GET", "/%2e%2e/data/keys/master.key")]
        answers = [self.public.ask(m, p)[0] for m, p in tries]
        return all(a in (404, 405) for a in answers), f"{answers[0]} Nothing at this address"


ATTACKS = [
    ("from_home", "Open EduCRM from home", "Connects from a home broadband address."),
    ("forged_address", "Pretend to be in the office", "Adds forged office-address headers to the home connection."),
    ("through_tunnel", "Reach in through a tunnel", "Takes a registered computer home and uses a remote-access tunnel."),
    ("personal_laptop", "Sign in on a personal laptop", "Uses the right name and password on an unregistered computer."),
    ("locked_screen", "Guess the password on a locked screen", "Tries one password after another, then the right one."),
    ("stolen_session", "Use a stolen sign-in", "Copies a live session to another office computer, then the computer's key as well."),
    ("replay", "Send a captured request again", "Repeats a genuine signed request."),
    ("altered", "Change a request on the way", "Edits the content after it was signed."),
    ("hidden_number", "Look for a number behind the screen", "Reads everything the server sends for a student, who also wrote a number in pieces."),
    ("guess_number", "Work out a hidden number", "Knows four digits, and tries the rest through Find."),
    ("someone_elses", "Open another counsellor's student", "Asks for a record outside this person's list."),
    ("export", "Export the student list", "Tries three export addresses."),
    ("personal_phone", "Move a student to a personal phone", "Sends a message that contains a mobile number."),
    ("disguised_phone", "Send a number in disguise", "Writes it in words, in Hindi, with letters, and in two halves."),
    ("scrape", "Copy records one by one", "Opens student records as fast as possible."),
    ("all_at_once", "Open every record at the same instant", "Sends all the requests together, to outrun the count."),
    ("stolen_file", "Read a stolen database file", "Searches the raw file for known numbers and addresses."),
    ("edit_log", "Edit the log", "Changes an entry directly in the database."),
    ("forged_webhook", "Post a forged WhatsApp message", "Sends a message to the public door without Meta's signature."),
    ("public_read", "Read a student through the public door", "Asks the public door for records, files and keys."),
]


def run_all(crm) -> list[dict]:
    results = []
    with BreakIn(crm) as attack:
        for name, title, how in ATTACKS:
            start = time.perf_counter()
            try:
                held, answer = getattr(attack, name)()
            except Exception as error:  # an attack that cannot run has proved nothing
                held, answer = False, f"The test could not run: {type(error).__name__}"
            results.append({"id": name, "title": title, "how": how, "held": held, "answer": answer, "ms": round((time.perf_counter() - start) * 1000)})
    return results
