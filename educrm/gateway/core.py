"""Messages in and messages out, for every channel.

`receive` and `send` are the only two ways a message touches the CRM. They are
also the only places that open a sealed phone number or address, and what they
open goes to a provider, never to a screen.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
from datetime import datetime

from .. import contacts, spotting
from ..answers import Answers
from ..bus import Bus
from ..config import Settings
from ..db import Database, now
from ..gate import MINUTE, Gate, Person, Refused
from ..leads import SOURCES, Leads
from ..logbook import Logbook
from ..vault import Vault
from . import tariffs
from .live import Exotel, Mailbox, WhatsApp
from .messages import DeliveryError, Incoming, Outgoing, Status

DAY = 24 * 60 * MINUTE
HOUR = 60 * MINUTE
STOP_WORDS = {"stop", "unsubscribe", "stop messages", "do not contact", "dont contact me", "band karo", "\u092c\u0902\u0926 \u0915\u0930\u094b", "\u0930\u094b\u0915\u0947\u0902"}
notes = logging.getLogger("educrm")
TALKING = ("whatsapp", "sms", "email", "webchat", "call", "video", "walkin")


def rupees(amount: int) -> str:
    """Indian digit grouping: 620000 becomes ₹6,20,000."""
    text = str(int(amount))
    head, tail = text[:-3], text[-3:]
    head = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head)
    return "\u20b9" + (f"{head},{tail}" if head else tail)


def nice_date(iso: str) -> str:
    try:
        d = datetime.strptime(iso, "%Y-%m-%d")
        return f"{d.day} {d:%B %Y}"
    except ValueError:
        return iso


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Core:
    def __init__(self, db: Database, vault: Vault, log: Logbook, bus: Bus, gate: Gate, leads: Leads, settings: Settings, outside=None):
        self.db, self.vault, self.log, self.bus, self.gate, self.leads, self.settings = db, vault, log, bus, gate, leads, settings
        self.outside = outside
        self.answers = Answers(db, vault)
        self.answers.hide = self.hide
        self.live: dict[str, object] = {}
        if settings.whatsapp_token and settings.whatsapp_phone_id:
            self.live["whatsapp"] = WhatsApp(settings)
        if settings.exotel_sid and settings.exotel_key and settings.exotel_token:
            self.live["sms"] = self.live["call"] = Exotel(settings)
        if settings.email_smtp and settings.email_address:
            self.live["email"] = Mailbox(settings)

    # ---- helpers ---------------------------------------------------------

    @property
    def own_domains(self) -> set[str]:
        host = re.sub(r"^https?://|[:/].*$", "", self.settings.student_url)
        return {d for d in (self.settings.institute_domain, host, self.settings.email_address.rpartition("@")[2]) if d}

    @property
    def own_numbers(self) -> set[str]:
        s = self.settings
        return {n for n in map(contacts.normalise_phone, (*s.institute_phones.split(","), s.asterisk_line, s.exotel_caller_id)) if n}

    def hide(self, text: str, before: list[str] = ()) -> tuple[str, list[tuple[str, str]]]:
        """Black out contact details, except the institute's own."""
        return spotting.hide_contacts(text, self.own_domains, self.own_numbers, before)

    def _lately(self, student_id: int, direction: str, staff_id: int | None = None) -> list[tuple[int, str]]:
        """What was written in the last day, oldest first, for a number that travels in pieces. The subject of an email counts too."""
        rows = self.db.all("SELECT id, sealed, meta FROM events WHERE student_id=? AND direction=? AND (? IS NULL OR staff_id=?) AND kind IN ('message','enquiry') AND sealed IS NOT NULL AND at>? "
                           "ORDER BY id DESC LIMIT 60", student_id, direction, staff_id, staff_id, now() - DAY)
        said = []
        for r in reversed(rows):
            subject = json.loads(r["meta"]).get("subject")
            said += [(0, subject)] if subject else []
            said.append((r["id"], self.vault.open(r["sealed"], f"event:{student_id}")))
        return said

    def provider(self, channel: str, address: str = ""):
        """The live account, or the simulator for synthetic students in a demo."""
        live = self.live.get(channel)
        if live and not contacts.is_synthetic(address):
            return live
        if self.outside:
            return self.outside
        raise Refused("CHANNEL_OFF", f"{SOURCES.get(channel, channel)} is not connected yet. Add its account to the .env file.", 409)

    def _open_contact(self, student_id: int, channel: str, label: str = "own", strict: bool = False) -> tuple[str, str]:
        """Unseal one address for delivery. The value stays inside the gateway.

        `strict` accepts only the student's own registered contact, for private links.
        """
        kinds = ("email",) if channel == "email" else ("phone", "whatsapp") if channel == "whatsapp" else ("phone",)
        marks = ",".join("?" * len(kinds))
        row = self.db.one(
            f"SELECT * FROM contacts WHERE student_id=? AND kind IN ({marks}) AND label IN (?, 'second') "
            "ORDER BY (label=?) DESC, (kind='phone') DESC, id DESC LIMIT 1", student_id, *kinds, label, label)
        if not row or (row["label"] != label and (strict or label == "parent")):
            missing = "a parent's mobile number" if label == "parent" else "an email address" if channel == "email" else "a mobile number"
            raise Refused("NO_CONTACT", f"Add {missing} for this student first.", 409)
        return self.vault.open(row["sealed"], f"contact:{student_id}"), row["kind"]

    def _new_link(self, kind: str, student_id: int, hours: float, event_id: int | None = None) -> str:
        token = secrets.token_urlsafe(18)
        self.db.run("INSERT INTO links(token_hash,kind,student_id,event_id,ends_at) VALUES(?,?,?,?,?)",
                    token_hash(token), kind, student_id, event_id, now() + int(hours * HOUR))
        return token

    def _link(self, token: str, kind: str):
        row = self.db.one("SELECT * FROM links WHERE token_hash=? AND kind=?", token_hash(token or ""), kind)
        if not row or row["ends_at"] < now():
            raise Refused("LINK_ENDED", "This link has expired. Ask your counsellor for a new one.", 410)
        return row

    # ---- in --------------------------------------------------------------

    def receive(self, m: Incoming, student_id: int | None = None, kind: str = "message", quiet: bool = False) -> dict:
        """Take one message from any channel and put it on the right student's timeline."""
        text, found = self.hide(m.text.strip()[:4000])
        at = min(m.at or now(), now())
        meta = dict(m.meta)
        if m.subject:
            meta["subject"] = self.hide(m.subject)[0]
        if meta.get("files"):
            meta["files"] = [self.hide(str(name)[:80])[0] for name in meta["files"][:5]]
        created = False
        with self.db.writing():  # one at a time, so two notices of one message, or two messages from one new number, cannot cross
            seen = self.db.one("SELECT id, student_id FROM events WHERE provider=? AND provider_ref=?", m.provider, m.ref)
            if seen:  # providers resend webhooks; the student only wrote once
                return {"student_id": seen["student_id"], "event_id": seen["id"], "created": False, "repeat": True}
            if student_id is None:
                source = m.channel if m.channel in SOURCES else "website"
                student_id, created = self.leads.capture(source=source, name=m.name, phone=m.phone, email=m.email, handle=m.handle, assign=False)
            lately = [*self._lately(student_id, "in"), *([(0, meta["subject"])] if m.subject else [])]
            before = [said for _, said in lately]
            for k, cleaned in spotting.earlier_pieces(text, before, self.own_numbers).items():  # a piece that was still readable
                if lately[k][0]:
                    self.db.run("UPDATE events SET sealed=? WHERE id=?", self.vault.seal(cleaned, f"event:{student_id}"), lately[k][0])
                elif m.subject and k == len(lately) - 1:
                    meta["subject"] = cleaned
            text = self.hide(text, before)[0]
            if text and not self.db.value("SELECT owner_id FROM students WHERE id=?", student_id):
                self.leads.read_first_words(student_id, text)
            saved = sum(self.leads.add_contact(student_id, k, v, "second") for k, v in found)
            if saved:
                meta["saved"] = saved  # shown as "Saved as another contact"
            event_id = self.leads.add_event(student_id, m.channel, "in", kind, text, meta=meta, provider=m.provider, ref=m.ref, at=at)
            self.db.run("UPDATE students SET last_in_at=?, waiting_since=COALESCE(waiting_since,?) WHERE id=?", at, at, student_id)
        if kind in ("message", "enquiry") and text:
            self._note_questions(student_id, event_id, text, at)
        self.log.write("message.received", student_id=student_id, channel=m.channel)
        if re.sub(r"[^\w\s]", "", m.text).strip().lower() in STOP_WORDS:
            self.leads.set_consent(student_id, "withdrawn", via=m.channel)
            self.db.run("UPDATE students SET waiting_since=NULL WHERE id=?", student_id)
        if created or not self.db.value("SELECT owner_id FROM students WHERE id=?", student_id):
            self.leads.assign(student_id)
        if not quiet:
            self.leads.notify(student_id, "student", why="message", channel=m.channel, created=created)
        return {"student_id": student_id, "event_id": event_id, "created": created, "repeat": False}

    def _note_questions(self, student_id: int, event_id: int, text: str, at: int) -> None:
        """Keep what the student asked, so no question is forgotten. The message counts even if this fails."""
        try:
            with self.db.writing():
                self.answers.note(student_id, event_id, text, at, self.db.value("SELECT programme_id FROM students WHERE id=?", student_id))
        except Exception:
            notes.exception("The questions in a message could not be read")

    def status(self, s: Status) -> None:
        """Delivery ticks from the provider."""
        order = {"sending": 0, "sent": 1, "delivered": 2, "read": 3, "failed": 4}
        row = self.db.one("SELECT id, student_id, status FROM events WHERE provider=? AND provider_ref=?", s.provider, s.ref)
        if row and order.get(s.state, 0) > order.get(row["status"], 0):
            self.db.run("UPDATE events SET status=? WHERE id=?", s.state, row["id"])
            self.leads.notify(row["student_id"], "ticks")

    # ---- out -------------------------------------------------------------

    def send(self, student_id: int, channel: str, text: str, staff: Person, *, subject: str = "", template_id: int | None = None) -> int:
        """Send one message as this counsellor. Returns the timeline event."""
        if channel not in ("whatsapp", "sms", "email", "webchat"):
            raise Refused("BAD_INPUT", "Choose WhatsApp, SMS, email or web chat.")
        rule = self.leads.contact_rule(student_id)
        if not rule["open"]:
            raise Refused("NO_CONSENT", rule["why"], 409)
        template = None
        if template_id:
            template = self._fill(template_id, student_id, staff)
            text, subject = template["text"], subject or template["title"]
        text = text.strip()
        if not text:
            raise Refused("BAD_INPUT", "Write a message first.")
        if len(text) > 2000:
            raise Refused("BAD_INPUT", "Keep the message under 2,000 characters.")
        self._stop_leaks(student_id, f"{subject}\n{text}" if channel == "email" else text, staff)
        if channel == "sms" and not template:
            raise Refused("TEMPLATE_NEEDED", "SMS in India needs an approved template. Pick one from the list.", 422)
        if channel == "whatsapp" and not template and not self._whatsapp_window(student_id):
            raise Refused("TEMPLATE_NEEDED", "This student has not written on WhatsApp in the last 24 hours. Pick an approved template.", 422)
        if channel == "webchat":
            return self._deliver_chat(student_id, text, staff)
        return self._deliver(student_id, channel, text, staff=staff, subject=subject, template=template)

    def _stop_leaks(self, student_id: int, text: str, staff: Person) -> None:
        leak = spotting.outgoing_leak(text, self.own_domains, self.own_numbers, [said for _, said in self._lately(student_id, "out", staff.id)])
        if leak:
            self.log.write("message.blocked", **staff.who, student_id=student_id, found=leak)
            self.gate.alert("CONTACT_BLOCKED", person=staff)
            raise Refused("CONTACT_BLOCKED", f"Take out the {leak}. Conversations stay in EduCRM, so personal contacts cannot be shared.", 422)

    def _deliver(self, student_id: int, channel: str, text: str, *, staff: Person | None = None, subject: str = "", template: dict | None = None,
                 label: str = "own", system: bool = False, hidden_link: str = "", strict: bool = False) -> int:
        address, address_kind = self._open_contact(student_id, channel, label, strict)
        provider = self.provider(channel, address)
        cost = tariffs.message(channel, template=bool(template), replies_this_month=self._free_replies_used())
        meta = {k: v for k, v in {"subject": subject if channel == "email" else "", "template": (template or {}).get("title", ""),
                                  "to": "parent" if label == "parent" else ""}.items() if v}
        shown = text.replace(hidden_link, "[private link]") if hidden_link else text
        event_id = self.leads.add_event(student_id, channel, "out", "message", shown, meta=meta, status="sending",
                                        staff_id=staff.id if staff else None, provider=provider.name, cost=cost)
        try:
            ref = provider.send(Outgoing(channel, address, text, str(event_id), address_kind, subject, template))
        except DeliveryError as error:
            self.db.run("UPDATE events SET status='failed', cost_paise=0, meta=? WHERE id=?", json.dumps({**meta, "error": str(error)}), event_id)
            self.log.write("message.failed", **(staff.who if staff else {}), student_id=student_id, channel=channel)
            raise Refused("NOT_SENT", f"Not sent. {error}.", 502) from error
        self.db.run("UPDATE events SET status='sent', provider_ref=? WHERE id=?", ref, event_id)
        self.log.write("message.sent", **(staff.who if staff else {}), student_id=student_id, channel=channel)
        if staff and not system:
            self.answered(student_id, staff, said=text)
        self.leads.notify(student_id, "student", why="sent")
        return event_id

    def answered(self, student_id: int, staff: Person, at: int | None = None, said: str | None = None) -> None:
        """The office has replied: stop the waiting clock. Questions the reply leaves out stay open."""
        t = at or now()
        self.answers.replied(student_id, said)
        self.db.run("UPDATE students SET waiting_since=NULL, last_out_at=?, first_reply_at=COALESCE(first_reply_at,?) WHERE id=?", t, t, student_id)
        if self.db.value("SELECT stage FROM students WHERE id=?", student_id) == "new":
            self.leads.move(student_id, "contacted", by=staff, auto="First reply sent")

    def _free_replies_used(self) -> int:
        """Free-form WhatsApp replies sent this calendar month."""
        start = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return self.db.value(
            "SELECT COUNT(*) FROM (SELECT 1 FROM events WHERE channel='whatsapp' AND direction='out' AND at>=? AND meta NOT LIKE '%\"template\"%' LIMIT ?)",
            int(start.timestamp() * 1000), tariffs.WHATSAPP_FREE_REPLIES)

    def _whatsapp_window(self, student_id: int) -> int:
        """When the free-text window closes, or 0 if it is already closed."""
        last = self.db.value("SELECT MAX(at) FROM events WHERE student_id=? AND channel='whatsapp' AND direction='in'", student_id)
        return last + DAY if last and last + DAY > now() else 0

    def channels(self, student_id: int) -> list[dict]:
        """What the reply box should offer for this student, cheapest facts included."""
        have = {r[0] for r in self.db.all("SELECT DISTINCT kind FROM contacts WHERE student_id=? AND label IN ('own','second')", student_id)}
        window = self._whatsapp_window(student_id)
        used = self._free_replies_used()
        chat = self.chat_open(student_id)
        on = lambda c: bool(self.outside or c in self.live)  # noqa: E731
        return [
            {"id": "whatsapp", "ready": on("whatsapp") and bool(have & {"phone", "whatsapp"}), "free_text": bool(window), "until": window or None,
             "cost": tariffs.message("whatsapp", template=not window, replies_this_month=used)},
            {"id": "sms", "ready": on("sms") and "phone" in have, "free_text": False, "until": None, "cost": tariffs.SMS},
            {"id": "email", "ready": on("email") and "email" in have, "free_text": True, "until": None, "cost": tariffs.EMAIL},
            {"id": "webchat", "ready": chat, "free_text": True, "until": None, "cost": 0},
        ]

    # ---- templates -------------------------------------------------------

    def _values(self, student_id: int, staff: Person | None) -> dict:
        """What a template may mention. Facts come from the programme sheet only."""
        row = self.db.one("SELECT name, programme_id FROM students WHERE id=?", student_id)
        first = row["name"].split()[0]
        values = {"name": "there" if first == "Enquiry" else first, "institute": self.settings.institute,
                  "counsellor": staff.name.split()[0] if staff else "The admissions team"}
        p = self.db.one("SELECT * FROM programmes WHERE id=?", row["programme_id"])
        if p:
            values |= {"programme": p["name"], "duration": p["duration"], "fee": rupees(p["fee"]), "hostel": rupees(p["hostel"]),
                       "deadline": nice_date(p["deadline"]), "starts": nice_date(p["starts"]),
                       "scholarship": p["scholarship"], "eligibility": p["eligibility"]}
        return values

    def _fill(self, template_id: int, student_id: int, staff: Person | None) -> dict:
        row = self.db.one("SELECT * FROM templates WHERE id=?", template_id)
        if not row:
            raise Refused("BAD_INPUT", "Pick a template from the list.")
        values, wanted = self._values(student_id, staff), re.findall(r"{(\w+)}", row["body"])
        if any(w not in values for w in wanted):
            raise Refused("BAD_INPUT", "Choose the programme first, so the template can be filled in.")
        slug = re.sub(r"\W+", "_", row["name"].lower()).strip("_")
        return {"id": row["id"], "title": row["name"], "text": row["body"].format(**values), "name": slug,
                "language": "hi" if row["language"] == "Hindi" else "en", "values": [values[w] for w in wanted]}

    def templates(self, student_id: int, staff: Person) -> list[dict]:
        ready = []
        for row in self.db.all("SELECT id, language, purpose FROM templates ORDER BY id"):
            try:
                filled = self._fill(row["id"], student_id, staff)
            except Refused:
                continue
            ready.append({"id": row["id"], "title": filled["title"], "text": filled["text"], "language": row["language"], "purpose": row["purpose"]})
        return ready

    # ---- consent and the student's own rights ----------------------------

    def ask_consent(self, student_id: int, staff: Person | None = None) -> None:
        """Send a private link where the student, or a parent, can say yes or no."""
        student = self.db.one("SELECT * FROM students WHERE id=?", student_id)
        if student["erased_at"]:
            raise Refused("BAD_INPUT", "This student's details were erased.")
        parent = student["adult"] == 0
        last = self.leads.consent(student_id)
        if last["state"] in ("refused", "withdrawn") and now() - last["at"] < 90 * DAY:
            raise Refused("BAD_INPUT", "They said no less than 90 days ago, so you cannot ask again yet.", 409)
        token = self._new_link("consent", student_id, 7 * 24)
        url = f"{self.settings.student_url}/c/{token}"
        first = student["name"].split()[0]
        text = (f"{first} asked {self.settings.institute} about admission. {first} is under 18, so we need a parent's permission before we reply: {url}"
                if parent else f"{self.settings.institute}: may we contact you about your admission enquiry? Choose here: {url}")
        channel = "sms" if parent else "whatsapp" if self.db.one("SELECT 1 FROM contacts WHERE student_id=? AND kind='phone' AND label='own'", student_id) else "email"
        self._deliver(student_id, channel, text, staff=staff, template={"title": "Permission request", "name": "permission_request", "language": "en", "values": [url]},
                      subject="May we contact you?", label="parent" if parent else "own", system=True, hidden_link=url)
        self.leads.set_consent(student_id, "asked", via=channel, given_by="parent" if parent else "student")

    def consent_page(self, token: str) -> dict:
        row = self._link(token, "consent")
        s = self.db.one("SELECT name, adult, guardian FROM students WHERE id=?", row["student_id"])
        return {"student": s["name"].split()[0], "parent": s["adult"] == 0, "institute": self.settings.institute, "answered": bool(row["used_at"]),
                "state": self.leads.consent(row["student_id"])["state"]}

    def answer_consent(self, token: str, agree: bool) -> None:
        row = self._link(token, "consent")
        parent = self.db.value("SELECT adult FROM students WHERE id=?", row["student_id"]) == 0
        self.db.run("UPDATE links SET used_at=? WHERE token_hash=?", now(), row["token_hash"])
        self.leads.set_consent(row["student_id"], "given" if agree else "refused", via="private link", given_by="parent" if parent else "student")
        if agree:
            self.db.run("UPDATE students SET waiting_since=COALESCE(waiting_since,?) WHERE id=? AND first_reply_at IS NULL", now(), row["student_id"])
        self.leads.notify(row["student_id"], "student", why="consent")

    def parent_first(self, student_id: int) -> None:
        """Nothing goes to a student under 18 before a parent has agreed, not even a code or a copy of their data."""
        rule = self.leads.contact_rule(student_id)
        if rule["code"] == "parent":
            raise Refused("NO_CONSENT", rule["why"], 409)

    def send_copy(self, student_id: int, staff: Person) -> None:
        """Right to access: the student gets their data, on their own phone or inbox. Under 18, a parent comes first."""
        self.parent_first(student_id)
        channel = "sms" if self.db.one("SELECT 1 FROM contacts WHERE student_id=? AND kind='phone' AND label='own'", student_id) else "email"
        token = self._new_link("copy", student_id, 48)
        url = f"{self.settings.student_url}/d/{token}"
        self._deliver(student_id, channel, f"Here is what {self.settings.institute} holds about you. This private link works for 48 hours: {url}",
                      staff=staff, subject="Your data", template={"title": "Copy of your data", "name": "data_copy", "language": "en", "values": [url]}, system=True, hidden_link=url, strict=True)
        self.log.write("student.copy_sent", **staff.who, student_id=student_id)

    def read_copy(self, token: str) -> dict:
        row = self._link(token, "copy")
        sid = row["student_id"]
        s = self.db.one("SELECT s.*, p.name AS programme FROM students s LEFT JOIN programmes p ON p.id=s.programme_id WHERE s.id=?", sid)
        talks = self.db.all("SELECT channel, direction, kind, at FROM events WHERE student_id=? AND channel<>'crm' ORDER BY at DESC LIMIT 100", sid)
        self.log.write("student.copy_opened", student_id=sid)
        return {"institute": self.settings.institute, "name": s["name"], "city": s["city"], "programme": s["programme"], "language": s["language"],
                "source": SOURCES.get(s["source"], s["source"]), "since": s["created_at"], "consent": self.leads.consent(sid),
                "contacts": [json.loads(c["shown"]) for c in self.db.all("SELECT shown FROM contacts WHERE student_id=?", sid)],
                "talks": [dict(t) for t in talks]}
