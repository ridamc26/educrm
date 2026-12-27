"""Leads: capture, match, assign, move through the pipeline, and record consent."""
from __future__ import annotations

import json
import re

from . import contacts, spotting
from .bus import Bus
from .config import Settings
from .db import Database, now
from .gate import MINUTE, Refused
from .logbook import Logbook
from .vault import Vault

STAGES = {
    "new": "New enquiry",
    "contacted": "Contacted",
    "counselling": "Counselling",
    "applied": "Applied",
    "offer": "Offer made",
    "enrolled": "Enrolled",
    "closed": "Not joining",
}
OPEN_STAGES = ("new", "contacted", "counselling", "applied", "offer")
SOURCES = {
    "website": "College website", "webchat": "Web chat", "whatsapp": "WhatsApp", "sms": "SMS", "call": "Phone call",
    "email": "Email", "walkin": "Walk-in", "fair": "Education fair", "import": "Imported list",
}
CHANNELS = ("call", "whatsapp", "sms", "email", "webchat", "video", "walkin")
LANGUAGES = ("English", "Hindi", "Bengali", "Kannada", "Tamil", "Telugu", "Marathi", "Malayalam", "Urdu", "Punjabi", "Gujarati")
NOTICE = "2026-12"  # version of the privacy notice students agree to
TEST_IDS = 900_000_000  # the break-in test's own records live above this, so they never touch a real one


SCRIPTS = {"Hindi": "\u0900-\u097f", "Bengali": "\u0980-\u09ff", "Punjabi": "\u0a00-\u0a7f", "Gujarati": "\u0a80-\u0aff", "Tamil": "\u0b80-\u0bff", "Telugu": "\u0c00-\u0c7f",
           "Kannada": "\u0c80-\u0cff", "Malayalam": "\u0d00-\u0d7f", "Urdu": "\u0600-\u06ff"}
HINDI_NAMES = {"एमबीए": "mba", "बीबीए": "bba", "बीसीए": "bca", "बीकॉम": "bcom", "एमकॉम": "mcom"}
_NAMED = "|".join(x.lower() for x in LANGUAGES)
_SPOKEN = re.compile(rf"\b(?:in|speak|speaks|know|knows|prefer|only)\s+({_NAMED})\b|\b({_NAMED})\s+(?:me|mein|main|mai|please|pls|speaking|speaker|bolo|baat|alli|lo|la|te)\b")
_HINGLISH = re.compile(r"\b(?:hai|hain|kya|kitna|kitni|kitne|mujhe|mujhko|chahiye|batao|bataiye|batana|kaise|kaisa|kab|kahan|aur|ke|ki|ka|mein|nahi|karna|hoga|milega|sakta|sakti)\b")


def language_of(text: str) -> str | None:
    """The language a student asks for, or writes in. None if it says nothing."""
    said = text.lower()
    asked = [(m.group(1) or m.group(2)).title() for m in _SPOKEN.finditer(said) if not re.search(r"\b(?:don'?t|dont|do not|not|no|cannot|can'?t|never|nahi|nahin)\b[^.!?,;]{0,24}$", said[:m.start()]) and not re.match(r"[^.!?,;]{0,12}\b(?:nahi|nahin|not)\b", said[m.end():])]
    if asked:
        return asked[-1]
    letters = {language: len(re.findall(f"[{span}]", text)) for language, span in SCRIPTS.items()}
    most = max(letters, key=letters.get)
    return most if letters[most] >= 4 else "Hindi" if len(_HINGLISH.findall(text.lower())) >= 3 else None


def programme_of(text: str, programmes: list) -> int | None:
    """The one programme a message names. None if it names several, or none."""
    text = re.sub("|".join(HINDI_NAMES), lambda m: f" {HINDI_NAMES[m.group()]} ", text.lower())
    plain = re.sub(r"\b([bm]) (com|ba|ca)\b", r"\1\2", " ".join(re.sub(r"[^\w\s]", "", text).split()))  # "B.Com" and "b com" are "bcom"
    families: dict[str, list] = {}
    for p in programmes:
        first, *rest = re.sub(r"[^\w\s]", "", p["name"].lower()).split()
        families.setdefault(first, []).append((rest, p["id"]))
    named = [f for f in families if re.search(rf"\b{re.escape(f)}\b", plain)]
    if len(named) != 1:
        return None
    family = families[named[0]]
    special = [i for rest, i in family if any(re.search(rf"\b{re.escape(w)}\b", plain) for w in rest)]
    usual = [i for rest, i in family if not rest] or [i for _, i in family]
    return special[0] if len(special) == 1 else usual[0] if len(usual) == 1 else None


def tidy_name(raw: str) -> str:
    name = " ".join(re.sub(r"[^\w\s.'\-]|\d", " ", raw or "").split())[:60]  # no digits: a name goes into every template
    return spotting.hide_contacts(name)[0]


class Leads:
    def __init__(self, db: Database, vault: Vault, log: Logbook, bus: Bus, settings: Settings):
        self.db, self.vault, self.log, self.bus, self.settings = db, vault, log, bus, settings

    # ---- contact details -------------------------------------------------

    def match(self, kind: str, value: str) -> int | None:
        """Find the student who uses this number or address, without storing it readably."""
        return self.db.value(
            "SELECT c.student_id FROM contacts c JOIN students s ON s.id=c.student_id "
            "WHERE c.fingerprint=? AND s.erased_at IS NULL ORDER BY (c.label='own') DESC, (s.stage='closed'), s.created_at DESC LIMIT 1",
            self.vault.fingerprint(kind, value),
        )

    def add_contact(self, student_id: int, kind: str, value: str, label: str = "own") -> bool:
        fingerprint = self.vault.fingerprint(kind, value)
        if self.db.one("SELECT 1 FROM contacts WHERE student_id=? AND fingerprint=?", student_id, fingerprint):
            return False
        self.db.run(
            "INSERT INTO contacts(student_id,kind,label,sealed,fingerprint,shown,added_at) VALUES(?,?,?,?,?,?,?)",
            student_id, kind, label, self.vault.seal(value, f"contact:{student_id}"), fingerprint,
            json.dumps(contacts.mask(kind, value)), now(),
        )
        return True

    # ---- timeline --------------------------------------------------------

    def add_event(self, student_id: int, channel: str, direction: str, kind: str, text: str = "", *, meta: dict | None = None,
                  status="done", staff_id=None, provider=None, ref=None, cost=0.0, at=None) -> int:
        return self.db.run(
            "INSERT INTO events(student_id,at,channel,direction,kind,sealed,meta,status,staff_id,provider,provider_ref,cost_paise) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            student_id, at or now(), channel, direction, kind, self.vault.seal(text, f"event:{student_id}") if text else None,
            json.dumps(meta or {}, ensure_ascii=False), status, staff_id, provider, ref, cost,
        )

    def notify(self, student_id: int, kind: str = "student", **data) -> None:
        """Tell the counsellor, their team lead and open dashboards that something changed."""
        row = self.db.one("SELECT owner_id, team_id FROM students WHERE id=?", student_id)
        if row:
            self.bus.send({f"staff:{row['owner_id']}", f"team:{row['team_id']}", "managers"}, kind, id=student_id, **data)

    # ---- capture ---------------------------------------------------------

    def capture(self, *, source: str, name: str = "", phone: str | None = None, email: str | None = None, handle: str | None = None, city: str = "",
                programme_id: int | None = None, language: str = "English", adult: bool | None = None, guardian: str = "",
                guardian_phone: str | None = None, consent: bool = False, assign: bool = True) -> tuple[int, bool]:
        """Add a student, or find the existing one with this number or address."""
        if not phone and not email and not handle:
            raise Refused("BAD_INPUT", "Enter a mobile number or an email address.")
        with self.db.writing():  # looking and adding are one step, so two messages at once cannot make two records
            for kind, value in (("phone", phone), ("whatsapp", handle), ("email", email)):
                existing = self.match(kind, value) if value else None
                if existing:
                    self._fill_gaps(existing, name, phone, email, handle, city, programme_id, adult, guardian, guardian_phone, consent, source)
                    return existing, False
            t = now()
            level = self.db.value("SELECT level FROM programmes WHERE id=?", programme_id)
            student_id = self.db.run(
                "INSERT INTO students(id,name,city,programme_id,language,source,stage,stage_at,team_id,created_at,waiting_since,adult,guardian) "
                "VALUES((SELECT COALESCE(MAX(id),0)+1 FROM students WHERE id<?),?,?,?,?,?,'new',?,?,?,?,?,?)", TEST_IDS,
                tidy_name(name) or (f"Enquiry ending {phone[-2:]}" if phone else f"Enquiry by {SOURCES.get(source, source)}"), tidy_name(city), programme_id,
                language if language in LANGUAGES else "English", source, t,
                self.db.value("SELECT id FROM teams WHERE level=?", level) if level else None,
                t, t, None if adult is None else int(adult), tidy_name(guardian) or None,
            )
            if phone:
                self.add_contact(student_id, "phone", phone)
            if email:
                self.add_contact(student_id, "email", email)
            if handle:
                self.add_contact(student_id, "whatsapp", handle)
            if guardian_phone:
                self.add_contact(student_id, "phone", guardian_phone, "parent")
            if consent and adult is not False:
                self.set_consent(student_id, "given", via=source)
            self.log.write("student.added", student_id=student_id, source=source)
        if assign:
            self.assign(student_id)
        return student_id, True

    def _fill_gaps(self, student_id, name, phone, email, handle, city, programme_id, adult, guardian, guardian_phone, consent, source) -> None:
        """A returning student may tell us something we did not have.

        Anyone can type someone else's number into a form, so new details are kept
        as second contacts. They never replace the student's own contact or parent,
        and private links are never sent to them. What a stranger typed into a public form
        is not written to at all until a counsellor has asked the student about it.
        """
        row = self.db.one("SELECT * FROM students WHERE id=?", student_id)
        with self.db.writing():
            for kind, value in (("phone", phone), ("email", email), ("whatsapp", handle)):
                if value:
                    self.add_contact(student_id, kind, value, "typed" if source in ("website", "webchat") else "second")
            if guardian_phone and not self.db.one("SELECT 1 FROM contacts WHERE student_id=? AND label='parent'", student_id):
                self.add_contact(student_id, "phone", guardian_phone, "parent")
            if row["name"].startswith("Enquiry ") and tidy_name(name):
                self.db.run("UPDATE students SET name=? WHERE id=?", tidy_name(name), student_id)
            if row["programme_id"] is None and programme_id:
                self.set_programme(student_id, programme_id)
            if row["adult"] is None and adult is not None:
                self.db.run("UPDATE students SET adult=?, guardian=? WHERE id=?", int(adult), tidy_name(guardian) or None, student_id)
            if row["stage"] == "closed":
                self.db.run("UPDATE students SET stage='contacted', stage_at=?, closed_why=NULL WHERE id=?", now(), student_id)
                self.add_event(student_id, "crm", "office", "stage", meta={"from": "closed", "to": "contacted", "auto": "The student got in touch again"})
            if consent and adult is not False and self.consent(student_id)["state"] in ("none", "asked"):
                self.set_consent(student_id, "given", via=source)

    def set_programme(self, student_id: int, programme_id: int) -> None:
        level = self.db.value("SELECT level FROM programmes WHERE id=?", programme_id)
        if not level:
            raise Refused("BAD_INPUT", "Choose a programme from the list.")
        self.db.run(
            "UPDATE students SET programme_id=?, team_id=COALESCE((SELECT id FROM teams WHERE level=?), team_id) WHERE id=?",
            programme_id, level, student_id,
        )

    def read_first_words(self, student_id: int, text: str) -> None:
        """A first message often names the programme and shows the language. Both decide who should answer it."""
        s = self.db.one("SELECT programme_id, language FROM students WHERE id=?", student_id)
        programme = None if s["programme_id"] else programme_of(text, self.db.all("SELECT id, name FROM programmes"))
        if programme:
            self.set_programme(student_id, programme)
        language = language_of(text) if s["language"] == "English" else None
        if language and language != "English":
            self.db.run("UPDATE students SET language=? WHERE id=?", language, student_id)

    # ---- assignment ------------------------------------------------------

    def rules(self) -> dict:
        stored = json.loads(self.db.setting("assignment", "{}"))
        return {"method": "room", "language": True, "present": True, "pass_minutes": self.settings.pass_minutes, "pass_on": True, "text_back": True, **stored}

    def load(self, staff_id: int) -> int:
        return self.db.value(
            "SELECT COUNT(*) FROM students WHERE owner_id=? AND stage IN ('new','contacted','counselling','applied','offer')", staff_id)

    def choose(self, student_id: int, skip: set[int] = frozenset()) -> tuple[int | None, str]:
        """Pick a counsellor and say why in words the counsellor will see."""
        student, rules = self.db.one("SELECT * FROM students WHERE id=?", student_id), self.rules()
        team = student["team_id"]
        people = self.db.all(
            "SELECT p.*, (SELECT COUNT(*) FROM students s WHERE s.owner_id=p.id AND s.stage IN ('new','contacted','counselling','applied','offer')) AS open "
            "FROM staff p WHERE p.role='counsellor' AND p.active=1 AND p.on_duty=1 AND p.frozen IS NULL AND (? IS NULL OR p.team_id=?)", team, team)
        free = [p for p in people if p["open"] < p["capacity"] and p["id"] not in skip]
        if not free:
            return None, "Nobody on duty has room" if people else "Nobody is on duty"
        why = []
        if rules["language"] and student["language"] != "English":
            speakers = [p for p in free if student["language"] in json.loads(p["languages"])]
            if speakers:
                free, why = speakers, [f"speaks {student['language']}"]
        here = [p for p in free if self.bus.online(f"staff:{p['id']}")]
        if rules["present"] and here and len(here) < len(free):
            free, why = here, [*why, "is signed in"]
        if rules["method"] == "turns":
            pick = min(free, key=lambda p: (p["last_assigned"], p["id"]))
            why.append("next in turn")
        else:
            pick = min(free, key=lambda p: (p["open"] / max(p["capacity"], 1), p["last_assigned"], p["id"]))
            why.append(f"has {'the most room' if len(free) > 1 else 'room'} ({pick['open']} of {pick['capacity']} students)")
        return pick["id"], f"{pick['name'].split()[0]} " + ", ".join(why[:-1]) + (" and " if why[1:] else "") + why[-1]

    def assign(self, student_id: int, to: int | None = None, *, by=None, skip: set[int] = frozenset(), why: str = "") -> int | None:
        if to is None:
            to, reason = self.choose(student_id, skip)
        else:
            person = self.db.one("SELECT * FROM staff WHERE id=? AND role='counsellor' AND active=1", to)
            if not person:
                raise Refused("BAD_INPUT", "Choose a counsellor from the list.")
            reason = f"Chosen by {by.name}" if by else "Chosen by hand"
        reason = f"{why}. {reason}" if why else reason
        before = self.db.value("SELECT owner_id FROM students WHERE id=?", student_id)
        t = now()
        with self.db.writing():
            self.db.run(
                "UPDATE students SET owner_id=?, assigned_at=?, assigned_why=?, team_id=COALESCE((SELECT team_id FROM staff WHERE id=?), team_id) WHERE id=?",
                to, t, reason, to, student_id)
            if to:
                self.db.run("UPDATE staff SET last_assigned=? WHERE id=?", t, to)
                self.add_event(student_id, "crm", "office", "assigned", meta={"to": to, "from": before, "why": reason}, staff_id=by.id if by else None)
        self.log.write("student.assigned", **(by.who if by else {}), student_id=student_id, to=to, before=before)
        self.notify(student_id, "student", why="assigned")
        if before and before != to:
            self.bus.send(f"staff:{before}", "student", id=student_id, why="moved")
        return to

    def pass_on_untouched(self, since: int) -> int:
        """Give a new lead to someone else if nobody has contacted them in time."""
        rules = self.rules()
        if not rules["pass_on"]:
            return 0
        cutoff = now() - rules["pass_minutes"] * MINUTE
        stale = self.db.all(
            "SELECT s.id, s.owner_id, p.name FROM students s LEFT JOIN staff p ON p.id=s.owner_id "
            "WHERE s.stage='new' AND s.first_reply_at IS NULL AND s.erased_at IS NULL AND s.assigned_at BETWEEN ? AND ?", since, cutoff)
        moved = 0
        for row in stale:
            target, _ = self.choose(row["id"], skip={row["owner_id"]} if row["owner_id"] else set())
            if target:
                reason = f"{row['name'].split()[0]} had not replied in {rules['pass_minutes']} minutes" if row["name"] else "Was unassigned"
                self.assign(row["id"], skip={row["owner_id"]} if row["owner_id"] else set(), why=reason)
                moved += 1
        return moved

    # ---- pipeline --------------------------------------------------------

    def move(self, student_id: int, stage: str, *, by=None, why: str = "", auto: str = "") -> None:
        if stage not in STAGES:
            raise Refused("BAD_INPUT", "Choose a stage from the list.")
        row = self.db.one("SELECT stage, programme_id FROM students WHERE id=?", student_id)
        if row["stage"] == stage:
            return
        if stage in ("applied", "offer", "enrolled") and not row["programme_id"]:
            raise Refused("BAD_INPUT", "Choose the programme first, then move this student.")
        why = spotting.hide_contacts(why.strip())[0][:120]
        if stage == "closed" and not why:
            raise Refused("BAD_INPUT", "Say why the student is not joining.")
        t = now()
        with self.db.writing():
            self.db.run(
                "UPDATE students SET stage=?, stage_at=?, closed_why=?, "
                "next_at=CASE WHEN ? IN ('closed','enrolled') THEN NULL ELSE next_at END, "
                "waiting_since=CASE WHEN ? IN ('closed','enrolled') THEN NULL ELSE waiting_since END WHERE id=?",
                stage, t, why if stage == "closed" else None, stage, stage, student_id)
            self.add_event(student_id, "crm", "office", "stage", meta={"from": row["stage"], "to": stage, **({"auto": auto} if auto else {}), **({"why": why} if why else {})},
                           staff_id=by.id if by else None)
        self.log.write("student.moved", **(by.who if by else {}), student_id=student_id, stage=stage)
        self.notify(student_id)

    def plan_next(self, student_id: int, at: int | None, note: str = "", by=None) -> None:
        if at is not None and not now() - 24 * 60 * MINUTE < at < now() + 400 * 24 * 60 * MINUTE:
            raise Refused("BAD_INPUT", "Choose a date in the next year.")
        self.db.run("UPDATE students SET next_at=?, next_note=? WHERE id=?", at, spotting.hide_contacts(note.strip())[0][:140], student_id)
        self.log.write("student.planned", **(by.who if by else {}), student_id=student_id)
        self.notify(student_id)

    # ---- consent ---------------------------------------------------------

    def set_consent(self, student_id: int, state: str, *, via: str, given_by: str = "student") -> None:
        self.db.run("INSERT INTO consents(student_id,state,given_by,notice,via,at) VALUES(?,?,?,?,?,?)", student_id, state, given_by, NOTICE, via, now())
        self.add_event(student_id, "crm", "in" if state != "asked" else "office", "consent", meta={"state": state, "by": given_by, "via": via})
        self.log.write(f"consent.{state}", student_id=student_id, by=given_by, via=via)

    def consent(self, student_id: int) -> dict:
        row = self.db.one("SELECT * FROM consents WHERE student_id=? ORDER BY id DESC LIMIT 1", student_id)
        return dict(row) if row else {"state": "none", "given_by": None, "notice": None, "via": None, "at": None}

    def contact_rule(self, student_id: int) -> dict:
        """May the office contact this student now? Says what to do if not."""
        student, consent = self.db.one("SELECT adult, last_in_at, erased_at FROM students WHERE id=?", student_id), self.consent(student_id)
        if student["erased_at"]:
            return {"open": False, "code": "erased", "why": "This student's details were erased at their request."}
        if student["adult"] == 0 and not (consent["state"] == "given" and consent["given_by"] == "parent"):
            asked = consent["state"] == "asked"
            refused = consent["state"] in ("refused", "withdrawn")
            why = ("The parent said no, so you cannot contact this student." if refused else
                   "This student is under 18. The parent has been asked and has not answered yet." if asked else
                   "This student is under 18. A parent must agree before you can message or call.")
            return {"open": False, "code": "parent", "asked": asked, "refused": refused, "why": why}
        if consent["state"] in ("withdrawn", "refused"):
            if (student["last_in_at"] or 0) > consent["at"]:
                return {"open": True, "code": "reply", "why": "They opted out earlier, then wrote again. Reply only to what they asked."}
            return {"open": False, "code": "stopped", "why": "This student asked not to be contacted."}
        return {"open": True, "code": "open", "why": ""}

    # ---- erase -----------------------------------------------------------

    def erase(self, student_id: int, by=None) -> None:
        """Remove everything that identifies the student. Counts and the log stay."""
        from .backup import note_erased
        note_erased(self.settings, self.vault, student_id, self.db.value("SELECT created_at FROM students WHERE id=?", student_id))
        with self.db.writing():
            self.db.run("DELETE FROM contacts WHERE student_id=?", student_id)
            self.db.run("DELETE FROM links WHERE student_id=?", student_id)
            self.db.run("DELETE FROM questions WHERE student_id=?", student_id)
            self.db.run("UPDATE events SET sealed=NULL, meta='{}' WHERE student_id=?", student_id)
            self.db.run(
                "UPDATE students SET name='Erased student', city='', guardian=NULL, next_at=NULL, next_note=NULL, waiting_since=NULL, "
                "at_desk_since=NULL, erased_at=?, stage='closed', closed_why='Erased on request' WHERE id=?", now(), student_id)
        self.log.write("student.erased", **(by.who if by else {}), student_id=student_id)
        self.notify(student_id)
