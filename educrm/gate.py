"""The gate: who may open student data, from which computer, on which network.

Four checks run in this order on every request to the office door:

1. Network. The caller's address must be on the office list. The address comes
   from the connection itself; forwarded-address headers are ignored.
2. Device. The browser signs every request with a private key it cannot export.
   The matching public key must belong to a computer a manager approved.
3. Session. The sign-in belongs to one device. Copied to another, it is dead.
4. Role. Each person reaches only the students their role covers.
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import secrets
import threading
import time
from dataclasses import dataclass
from functools import lru_cache

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from .bus import Bus
from .config import Settings
from .db import Database, now
from .logbook import Logbook
from .vault import check_password, hash_password

MINUTE = 60_000
CLOCK_ALLOWANCE = 2 * MINUTE

MESSAGES = {
    "OUTSIDE_OFFICE": (403, "Student data opens only on the office network."),
    "DEVICE_NOT_REGISTERED": (403, "This computer is not registered with the office."),
    "DEVICE_WAITING": (403, "A manager has not approved this computer yet."),
    "BAD_PROOF": (401, "This request was not signed by a registered office computer."),
    "REPLAYED": (401, "This request was already used once."),
    "CLOCK": (401, "This request is too old to accept."),
    "SIGN_IN": (401, "Sign in to continue."),
    "WRONG_PASSWORD": (401, "That name and password do not match."),
    "TRY_LATER": (429, "Too many wrong passwords. Try again in 5 minutes."),
    "OTHER_DEVICE": (401, "This sign-in belongs to a different computer."),
    "KEY_COPIED": (403, "This computer's key is in use at another address. If you just changed networks, try again in two minutes."),
    "LOCKED": (423, "Enter your password to continue."),
    "FROZEN": (423, "Your access is paused because many student records were opened quickly. Ask your manager to resume it."),
    "NOT_ALLOWED": (403, "Your role does not include this."),
    "NOT_YOURS": (404, "This student is not in your list."),
    "EXPORT_BLOCKED": (403, "Bulk export is switched off for everyone. This attempt was logged."),
    "GUESSING": (429, "You have tried many numbers that are not on your list. Wait 10 minutes, or search by name."),
}

# Refusals that a manager should hear about straight away.
ALERTS = {
    "OUTSIDE_OFFICE": "Someone tried to open EduCRM from outside the office",
    "DEVICE_NOT_REGISTERED": "Someone tried to sign in on an unregistered computer",
    "OTHER_DEVICE": "A copied sign-in was used on another computer",
    "KEY_COPIED": "One computer's key was used at two addresses. It may have been copied",
    "KEY_MOVED": "A computer signed in from an address it has not used before",
    "REPLAYED": "A captured request was sent a second time",
    "EXPORT_BLOCKED": "Someone tried to export student data",
    "GUESSING": "Someone tried one phone number after another",
    "TRY_LATER": "Repeated wrong passwords",
    "FROZEN": "Access paused: many student records opened quickly",
    "BACKUP_FAILED": "The backup did not work. Check that the backup drive is connected and has room",
    "CONTACT_BLOCKED": "A counsellor tried to share a personal contact",
    "FORGED_MESSAGE": "A forged message reached the public door",
}
ALREADY_RAISED = {"FROZEN", "CONTACT_BLOCKED", "KEY_MOVED"}  # these alerts are raised where the act happens


class Refused(Exception):
    def __init__(self, code: str, message: str | None = None, status: int | None = None, **extra):
        default = MESSAGES.get(code, (400, "That did not work."))
        self.code, self.status, self.message = code, status or default[0], message or default[1]
        self.extra = extra
        super().__init__(self.message)


@dataclass(frozen=True)
class Person:
    id: int
    name: str
    role: str
    team_id: int | None
    device_id: str
    device_label: str
    ip: str
    token_hash: str

    @property
    def who(self) -> dict:
        """Identity fields for the logbook."""
        return {"staff_id": self.id, "device_id": self.device_id, "ip": self.ip}


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _unb64url(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def signed_text(method: str, target: str, stamp: str, nonce: str, token: str, body: bytes) -> bytes:
    """Exactly what the browser signs. Changing any part breaks the signature."""
    parts = [method, target, stamp, nonce, _hash(token), hashlib.sha256(body).hexdigest()]
    return "\n".join(parts).encode()


class Gate:
    def __init__(self, db: Database, log: Logbook, bus: Bus, settings: Settings):
        self.db, self.log, self.bus, self.settings = db, log, bus, settings
        self._keys: dict[str, ec.EllipticCurvePublicKey] = {}
        self._used: dict[str, int] = {}
        self._quiet: dict[tuple, int] = {}
        self._lock = threading.Lock()

    # ---- 1. network -----------------------------------------------------

    def office_network(self, ip: str) -> str | None:
        """Name of the office network this address belongs to, or None. The list is read each time, so a change counts at once."""
        try:
            address = ipaddress.ip_address(ip)
        except ValueError:
            return None
        if getattr(address, "ipv4_mapped", None):
            address = address.ipv4_mapped
        for row in self.db.all("SELECT cidr, label FROM networks"):
            network = _network(row["cidr"])
            if address.version == network.version and address in network:
                return row["label"]
        return None

    def add_network(self, cidr: str, label: str, by: Person | None = None) -> int:
        try:
            network = ipaddress.ip_network(cidr.strip(), strict=False)
        except ValueError:
            raise Refused("BAD_INPUT", "Enter a network such as 192.168.1.0/24.") from None
        if network.prefixlen < (8 if network.version == 4 else 32):
            raise Refused("BAD_INPUT", "That range is too wide to be one office.")
        if self.db.one("SELECT 1 FROM networks WHERE cidr=?", str(network)):
            raise Refused("BAD_INPUT", "That network is already on the list.")
        row = self.db.run("INSERT INTO networks(cidr,label,added_at) VALUES(?,?,?)", str(network), label.strip() or "Office", now())
        self.log.write("network.added", **(by.who if by else {}), network=str(network))
        return row

    def remove_network(self, network_id: int, by: Person) -> None:
        row = self.db.one("SELECT * FROM networks WHERE id=?", network_id)
        if not row:
            raise Refused("NOT_FOUND", "That network is no longer on the list.", 404)
        remaining = [r["cidr"] for r in self.db.all("SELECT cidr FROM networks WHERE id<>?", network_id)]
        if not any(_contains(cidr, by.ip) for cidr in remaining):
            raise Refused("BAD_INPUT", "You are connected through this network. Removing it would lock you out.")
        self.db.run("DELETE FROM networks WHERE id=?", network_id)
        self.log.write("network.removed", **by.who, network=row["cidr"])

    # ---- 2. device ------------------------------------------------------

    @staticmethod
    def device_id(public_key: str) -> str:
        """A device is named after its own public key, so ids cannot be borrowed."""
        try:
            raw = base64.b64decode(public_key, validate=True)
            key = serialization.load_der_public_key(raw)
        except Exception:
            raise Refused("BAD_PROOF") from None
        if not isinstance(key, ec.EllipticCurvePublicKey) or key.curve.name != "secp256r1":
            raise Refused("BAD_PROOF")
        return hashlib.sha256(raw).hexdigest()[:20]

    def ask_to_register(self, public_key: str, label: str, browser: str, ip: str, setup: str = "") -> dict:
        """A new computer asks to join. A one-time setup link approves the first one."""
        device_id = self.device_id(public_key)
        label = " ".join(label.split())[:40] or "Unnamed computer"
        known = self.db.one("SELECT * FROM devices WHERE id=?", device_id)
        if known and known["status"] == "registered":
            return self.describe_device(device_id)
        if self.db.value("SELECT COUNT(*) FROM devices WHERE status='waiting'") >= 50 and not known:
            raise Refused("TRY_LATER", "Too many computers are waiting. Ask a manager to clear the list.")
        approved = bool(setup) and self._use_setup(setup)
        code = f"{secrets.randbelow(10**6):06d}"
        self.db.run(
            "INSERT INTO devices(id,label,public_key,status,code,browser,asked_at,decided_at,last_ip) VALUES(?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET label=excluded.label, status=excluded.status, code=excluded.code, "
            "asked_at=excluded.asked_at, decided_at=excluded.decided_at, last_ip=excluded.last_ip",
            device_id, label, public_key, "registered" if approved else "waiting", code, browser[:120], now(),
            now() if approved else None, ip,
        )
        self.log.write("device.registered" if approved else "device.asked", device_id=device_id, ip=ip, setup_link=approved)
        self.bus.send("managers", "security")
        return self.describe_device(device_id)

    def describe_device(self, device_id: str) -> dict:
        row = self.db.one("SELECT * FROM devices WHERE id=?", device_id)
        if not row:
            return {"status": "unknown"}
        return {"status": row["status"], "label": row["label"], "code": row["code"] if row["status"] == "waiting" else None}

    def decide_device(self, device_id: str, approve: bool, by: Person) -> None:
        row = self.db.one("SELECT * FROM devices WHERE id=?", device_id)
        if not row:
            raise Refused("NOT_FOUND", "That computer is no longer on the list.", 404)
        if not approve and device_id == by.device_id:
            raise Refused("BAD_INPUT", "You are using this computer. Remove it from another one.")
        with self.db.writing():
            self.db.run(
                "UPDATE devices SET status=?, decided_at=?, decided_by=? WHERE id=?",
                "registered" if approve else "removed", now(), by.id, device_id,
            )
            if not approve:
                self.db.run(
                    "UPDATE sessions SET ended_at=?, ended_why='device removed' WHERE device_id=? AND ended_at IS NULL", now(), device_id
                )
        self.log.write("device.registered" if approve else "device.removed", **by.who, device=device_id)
        self.bus.send("managers", "security")
        if not approve:
            self.bus.send(f"device:{device_id}", "removed")

    def new_setup_token(self, minutes: int = 30) -> str:
        """Printed on the server only, so using it needs access to that machine."""
        token = secrets.token_urlsafe(18)
        self.db.set_setting("setup_hash", _hash(token))
        self.db.set_setting("setup_ends", str(now() + minutes * MINUTE))
        return token

    def _use_setup(self, token: str) -> bool:
        with self.db.writing():
            good = secrets.compare_digest(self.db.setting("setup_hash"), _hash(token)) and now() < int(self.db.setting("setup_ends", "0"))
            if good:
                self.db.set_setting("setup_hash", "used")
            return good

    def check_proof(self, method: str, target: str, body: bytes, token: str, header: str) -> dict:
        """Confirm that a registered computer signed exactly this request, once."""
        try:
            device_id, stamp, nonce, signature = header.split(".")
            sent_at, raw = int(stamp), _unb64url(signature)
        except (ValueError, AttributeError):
            raise Refused("BAD_PROOF") from None
        device = self.db.one("SELECT * FROM devices WHERE id=?", device_id)
        if not device or device["status"] == "removed":
            raise Refused("DEVICE_NOT_REGISTERED")
        if len(raw) != 64 or not 8 <= len(nonce) <= 64:
            raise Refused("BAD_PROOF")
        key = self._keys.get(device_id)
        if key is None:
            key = self._keys[device_id] = serialization.load_der_public_key(base64.b64decode(device["public_key"]))
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        try:
            key.verify(der, signed_text(method, target, stamp, nonce, token, body), ec.ECDSA(hashes.SHA256()))
        except InvalidSignature:
            raise Refused("BAD_PROOF") from None
        if abs(now() - sent_at) > CLOCK_ALLOWANCE:
            raise Refused("CLOCK")
        with self._lock:
            if f"{device_id}.{nonce}" in self._used:
                raise Refused("REPLAYED")
            self._used[f"{device_id}.{nonce}"] = now() + 2 * CLOCK_ALLOWANCE
        if device["status"] == "waiting":
            raise Refused("DEVICE_WAITING")
        return dict(device)

    # ---- 3. session -----------------------------------------------------

    def _one_place(self, device: dict, ip: str) -> bool:
        """A key in use at one address is refused at any other, since the second one may be a copy. True if it has not moved."""
        if not device["last_ip"] or not device["last_seen"] or _place(device["last_ip"]) == _place(ip):
            return True
        if now() - device["last_seen"] < 2 * MINUTE:
            raise Refused("KEY_COPIED")
        return False

    def sign_in(self, login: str, password: str, device: dict, ip: str) -> dict:
        self._one_place(device, ip)
        staff = self.db.one("SELECT * FROM staff WHERE login=? AND active=1", login.strip().lower())
        if staff and staff["retry_at"] > now():
            raise Refused("TRY_LATER")
        # Hash even for an unknown name, so timing does not reveal who works here.
        good = check_password(password, staff["password"] if staff else _DECOY)
        if staff and not good:
            self._wrong_password(staff["id"], device_id=device["id"], ip=ip)
        if not staff or not good:
            raise Refused("WRONG_PASSWORD")
        if device["last_seen"] and _place(device["last_ip"] or ip) != _place(ip) and not self.db.one("SELECT 1 FROM log WHERE device_id=? AND ip=? AND action='signin' LIMIT 1", device["id"], ip):
            self.alert("KEY_MOVED", ip=ip, device_id=device["id"], staff_id=staff["id"])
        token = secrets.token_urlsafe(32)
        t = now()
        with self.db.writing():
            self.db.run("UPDATE staff SET failed=0, retry_at=0 WHERE id=?", staff["id"])
            self.db.run(
                "INSERT INTO sessions(token_hash,staff_id,device_id,started_at,seen_at,ends_at) VALUES(?,?,?,?,?,?)",
                _hash(token), staff["id"], device["id"], t, t, t + self.settings.session_hours * 60 * MINUTE,
            )
            self.db.run("UPDATE devices SET last_seen=?, last_ip=? WHERE id=?", t, ip, device["id"])
        self.log.write("signin", staff_id=staff["id"], device_id=device["id"], ip=ip)
        return {"token": token, "staff_id": staff["id"]}

    def _wrong_password(self, staff_id: int, **where) -> None:
        """Count a wrong password, at sign-in or on a locked screen. The fifth closes the account for five minutes."""
        with self.db.writing():
            failed = self.db.value("SELECT failed FROM staff WHERE id=?", staff_id) + 1
            hold = now() + 5 * MINUTE if failed >= 5 else 0
            self.db.run("UPDATE staff SET failed=?, retry_at=? WHERE id=?", 0 if hold else failed, hold, staff_id)
            self.log.write("signin.failed", staff_id=staff_id, **where)
        if hold:
            raise Refused("TRY_LATER")

    def person(self, token: str, device: dict, ip: str, active: bool = True, allow_locked: bool = False) -> Person:
        """The signed-in person, if this session belongs to this device."""
        row = self.db.one(
            "SELECT s.*, p.name, p.role, p.team_id, p.frozen, p.active FROM sessions s JOIN staff p ON p.id=s.staff_id WHERE s.token_hash=?",
            _hash(token or ""),
        )
        t = now()
        if not row or row["ended_at"] or row["ends_at"] < t or not row["active"]:
            raise Refused("SIGN_IN")
        if row["device_id"] != device["id"]:
            raise Refused("OTHER_DEVICE")
        if not self._one_place(device, ip):
            raise Refused("SIGN_IN")  # at a new address, start with the password
        person = Person(row["staff_id"], row["name"], row["role"], row["team_id"], device["id"], device["label"], ip, row["token_hash"])
        locked = row["locked"]
        if not locked and t - row["seen_at"] > self.settings.idle_minutes * MINUTE:
            self.db.run("UPDATE sessions SET locked=1 WHERE token_hash=?", row["token_hash"])
            self.log.write("session.locked", **person.who, idle=True)
            locked = 1
        if allow_locked:
            return person
        if locked:
            raise Refused("LOCKED")
        if row["frozen"]:
            raise Refused("FROZEN")
        if active and t - row["seen_at"] > 15_000:
            with self.db.writing():
                self.db.run("UPDATE sessions SET seen_at=? WHERE token_hash=?", t, row["token_hash"])
                self.db.run("UPDATE devices SET last_seen=?, last_ip=? WHERE id=?", t, ip, device["id"])
        return person

    def lock(self, person: Person) -> None:
        self.db.run("UPDATE sessions SET locked=1 WHERE token_hash=?", person.token_hash)
        self.log.write("session.locked", **person.who, idle=False)

    def unlock(self, person: Person, password: str) -> None:
        staff = self.db.one("SELECT password, retry_at FROM staff WHERE id=?", person.id)
        if staff["retry_at"] > now():
            raise Refused("TRY_LATER")
        if not check_password(password, staff["password"]):
            self._wrong_password(person.id, device_id=person.device_id, ip=person.ip)
            raise Refused("WRONG_PASSWORD", "That password does not match.")
        with self.db.writing():
            self.db.run("UPDATE staff SET failed=0 WHERE id=?", person.id)
            self.db.run("UPDATE sessions SET locked=0, seen_at=? WHERE token_hash=?", now(), person.token_hash)
        self.log.write("session.unlocked", **person.who)

    def sign_out(self, person: Person) -> None:
        self.db.run("UPDATE sessions SET ended_at=?, ended_why='signed out' WHERE token_hash=?", now(), person.token_hash)
        self.log.write("signout", **person.who)

    # ---- views, freezes and alerts --------------------------------------

    def record_view(self, person: Person, student_id: int, why: str = "") -> None:
        """Log that a record was opened. Pause anyone opening records like a scraper."""
        with self.db.writing():  # counting and logging are one step, so a hundred requests at once are still counted one by one
            frozen, resumed = self.db.one("SELECT frozen, resumed_at FROM staff WHERE id=?", person.id)
            since = max(now() - self.settings.view_window_minutes * MINUTE, resumed or 0)
            seen = {
                r[0] for r in self.db.all(
                    "SELECT DISTINCT student_id FROM log WHERE staff_id=? AND at>=? AND action='student.viewed'", person.id, since)
            }
            over = student_id not in seen and len(seen) >= self.settings.view_limit
            if not frozen and not over:
                self.log.write("student.viewed", **person.who, student_id=student_id, **({"why": why} if why else {}))
                return
            if not frozen:
                self.db.run("UPDATE staff SET frozen=? WHERE id=?", "many records opened quickly", person.id)
                self.log.write("access.paused", **person.who, records=len(seen), minutes=self.settings.view_window_minutes)
        if not frozen:
            self.alert("FROZEN", person=person)
            self.bus.send(f"staff:{person.id}", "frozen")
        raise Refused("FROZEN")

    def allow_number(self, person: Person, action: str, limit: int, **detail) -> None:
        """Log one use of a phone number, unless this person has used too many in ten minutes.

        The screen shows two digits at each end, which leaves a million possible numbers. Without
        this limit, a script could try them all in an hour and learn a hidden number.
        """
        with self.db.writing():
            since = max(now() - 10 * MINUTE, self.db.value("SELECT resumed_at FROM staff WHERE id=?", person.id) or 0)
            used = self.db.value("SELECT COUNT(*) FROM log WHERE staff_id=? AND at>=? AND action=?", person.id, since, action)
            if used < limit:
                self.log.write(action, **person.who, **detail)
                return
        raise Refused("GUESSING")

    def allow_list(self, person: Person, rows: int) -> None:
        """An imported list could hold a guess in every row, so its rows are counted too."""
        used = sum(json.loads(r["detail"]).get("rows", 0) for r in self.db.all("SELECT detail FROM log WHERE staff_id=? AND at>? AND action='list.imported'", person.id, now() - 24 * 60 * MINUTE))
        most = 20_000 if person.role == "manager" else 2_000
        if used + rows > most:
            raise Refused("TOO_MANY", f"You can bring in {most:,} students a day. Bring in the rest tomorrow.", 429)

    def resume(self, staff_id: int, by: Person) -> None:
        logged = self.db.value("SELECT MAX(at) FROM log WHERE staff_id=?", staff_id) or 0  # counting starts afresh, after everything so far
        self.db.run("UPDATE staff SET frozen=NULL, resumed_at=? WHERE id=?", max(now(), logged + 1), staff_id)
        self.log.write("access.resumed", **by.who, person=staff_id)
        self.bus.send(f"staff:{staff_id}", "resumed")

    def refused(self, code: str, *, ip: str, device_id=None, staff_id=None, what: str = "") -> None:
        """Log a refusal once per half minute per source, so a flood cannot bury the log."""
        key, t = (code, ip, device_id, staff_id), now()
        with self._lock:
            if self._quiet.get(key, 0) > t:
                return
            self._quiet[key] = t + 30_000
        self.log.write("refused", ip=ip, device_id=device_id, staff_id=staff_id, code=code, what=what[:80])
        if code in ALERTS and code not in ALREADY_RAISED:
            self.alert(code, ip=ip, device_id=device_id, staff_id=staff_id)

    def alert(self, kind: str, *, person: Person | None = None, ip=None, device_id=None, staff_id=None) -> None:
        if person:
            ip, device_id, staff_id = person.ip, person.device_id, person.id
        with self.db.writing():
            same = self.db.one(
                "SELECT id FROM alerts WHERE kind=? AND closed_at IS NULL AND staff_id IS ? AND device_id IS ? AND ip IS ?",
                kind, staff_id, device_id, ip,
            )
            if same:
                self.db.run("UPDATE alerts SET times=times+1, at=? WHERE id=?", now(), same["id"])
            else:
                self.db.run(
                    "INSERT INTO alerts(at,kind,title,staff_id,device_id,ip) VALUES(?,?,?,?,?,?)",
                    now(), kind, ALERTS[kind], staff_id, device_id, ip,
                )
        self.bus.send("managers", "security")

    def tidy(self) -> None:
        """Forget used request numbers once they are too old to be replayed anyway."""
        t = now()
        with self._lock:
            self._used = {k: v for k, v in self._used.items() if v > t}
            self._quiet = {k: v for k, v in self._quiet.items() if v > t}

    def forget(self) -> None:
        """Demo only: after fresh data, the next refusal is logged even if the same one was just seen."""
        with self._lock:
            self._quiet.clear()


_network = lru_cache(maxsize=256)(ipaddress.ip_network)


def _place(ip: str) -> str:
    """One name for each address: a screen on the server itself may use either of two."""
    ip = ip.removeprefix("::ffff:")
    return "127.0.0.1" if ip == "::1" else ip


def _contains(cidr: str, ip: str) -> bool:
    network, address = _network(cidr), ipaddress.ip_address(ip)
    if getattr(address, "ipv4_mapped", None):
        address = address.ipv4_mapped
    return address.version == network.version and address in network


def add_staff(db: Database, login: str, name: str, role: str, password: str, team_id=None, languages=("English",), capacity=60, extension="") -> int:
    return db.run(
        "INSERT INTO staff(login,name,role,team_id,languages,capacity,extension,password) VALUES(?,?,?,?,?,?,?,?)",
        login.lower(), name, role, team_id, json.dumps(list(languages)), capacity, extension, hash_password(password),
    )


_DECOY = hash_password(secrets.token_hex(8))
