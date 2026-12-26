"""Phone calls. The gateway places and receives them, so nobody sees a number."""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field

from ..contacts import normalise_phone
from ..db import now
from ..gate import Person, Refused
from . import tariffs
from .core import HOUR, Core
from .messages import DeliveryError

RING_SECONDS = 25
SORRY = "Sorry we missed your call"
OUTCOMES = ("Interested", "Call back later", "Wants details", "Not interested", "Wrong number", "Did not answer")


@dataclass
class Call:
    event_id: int
    student_id: int
    direction: str
    number: str
    provider: object
    rang_at: int
    staff_id: int | None = None
    targets: set[int] = field(default_factory=set)
    answered_at: int | None = None
    reached: bool = True  # False while only the counsellor's desk phone is ringing


class Calls(Core):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._calls: dict[int, Call] = {}
        self._missed: list[tuple[int, int]] = []  # students whose call nobody answered, and when they rang
        self._turn = threading.RLock()  # the phone network and a browser can both change one call at once
        if self.settings.asterisk_host and self.settings.asterisk_secret:
            from .asterisk import Asterisk
            self.live["call"] = Asterisk(self.settings, self.call_changed, self._arrived_by_phone)

    def _arrived_by_phone(self, number: str, ref: str, channel: str) -> None:
        """Our own phone server has a caller waiting."""
        phone, server = normalise_phone(number), self.live["call"]
        if phone:
            self.ring_in(phone, ref, server, before=lambda event_id: server.matched(ref, event_id, channel))

    def forget(self) -> None:
        """Demo only: calls and callers from before fresh data was loaded."""
        with self._turn:
            self._calls.clear()
            self._missed.clear()

    def on_call(self, staff_id: int) -> int | None:
        """The call this person is on, if any."""
        return next((c.event_id for c in list(self._calls.values()) if c.staff_id == staff_id), None)

    def dial(self, student_id: int, staff: Person) -> int:
        """Ring the student. Returns the call's timeline event."""
        rule = self.leads.contact_rule(student_id)
        if not rule["open"]:
            raise Refused("NO_CONSENT", rule["why"], 409)
        number, _ = self._open_contact(student_id, "call")
        provider = self.provider("call", number)
        with self._turn:
            if self.on_call(staff.id):
                raise Refused("BUSY", "Finish the call you are on first.", 409)
            event_id = self.leads.add_event(student_id, "call", "out", "call", status="ringing", staff_id=staff.id, provider=provider.name)
            self._calls[event_id] = Call(event_id, student_id, "out", number, provider, now(), staff.id, reached=provider is self.outside)
        self.log.write("call.started", **staff.who, student_id=student_id)
        try:
            ref = provider.dial(event_id, self.db.value("SELECT extension FROM staff WHERE id=?", staff.id), number)
        except DeliveryError as error:
            self.call_changed(event_id, "failed")
            raise Refused("NOT_SENT", f"The call did not start. {error}.", 502) from error
        self.db.run("UPDATE events SET provider_ref=? WHERE id=?", ref, event_id)
        self.leads.notify(student_id, "student", why="call")
        return event_id

    def ring_in(self, number: str, ref: str, provider, before=None) -> int:
        """A student is calling the institute. Ring their own counsellor first."""
        with self.db.writing():
            seen = self.db.value("SELECT id FROM events WHERE provider=? AND provider_ref=?", provider.name, ref)
            if seen:
                return seen
            student_id, created = self.leads.capture(source="call", phone=number, assign=False)
            event_id = self.leads.add_event(student_id, "call", "in", "call", status="ringing", provider=provider.name, ref=ref)
        t = now()
        self.db.run("UPDATE students SET last_in_at=? WHERE id=?", t, student_id)
        if created or not self.db.value("SELECT owner_id FROM students WHERE id=?", student_id):
            self.leads.assign(student_id)
        call = self._calls[event_id] = Call(event_id, student_id, "in", number, provider, t)
        row = self.db.one("SELECT owner_id, team_id FROM students WHERE id=?", student_id)
        free = [r["id"] for r in self.db.all("SELECT id FROM staff WHERE role='counsellor' AND on_duty=1 AND active=1 AND frozen IS NULL AND (? IS NULL OR team_id=?)", row["team_id"], row["team_id"])
                if self.bus.online(f"staff:{r['id']}") and not self.on_call(r["id"])]
        call.targets = {row["owner_id"]} if row["owner_id"] in free else set(free[:3])
        self.log.write("call.received", student_id=student_id)
        if before:
            before(event_id)
        if call.targets:
            self.bus.send({f"staff:{i}" for i in call.targets}, "ringing", event_id=event_id, id=student_id)
        else:
            self.call_changed(event_id, "missed")
        return event_id

    def answer(self, event_id: int, staff: Person) -> int:
        with self._turn:
            call = self._calls.get(event_id)
            if not call or call.staff_id or staff.id not in call.targets:
                raise Refused("CALL_OVER", "This call was already answered or has ended.", 409)
            if self.on_call(staff.id):
                raise Refused("BUSY", "Finish the call you are on first.", 409)
            call.staff_id = staff.id
        self.db.run("UPDATE events SET staff_id=? WHERE id=?", staff.id, event_id)
        self.log.write("call.answered", **staff.who, student_id=call.student_id)
        if hasattr(call.provider, "connect"):  # our own phone server brings the caller to the desk phone
            try:
                call.provider.connect(event_id, self.db.value("SELECT extension FROM staff WHERE id=?", staff.id))
            except DeliveryError as error:
                call.staff_id = None  # someone else may still pick it up
                raise Refused("CALL_OVER", f"{error}.", 409) from error
        else:
            self.call_changed(event_id, "answered")
        return call.student_id

    def call_changed(self, event_id: int, state: str, seconds: int | None = None) -> None:
        """The phone network, or either person, changed the call."""
        with self._turn:
            self._call_changed(event_id, state, seconds)

    def _call_changed(self, event_id: int, state: str, seconds: int | None) -> None:
        call = self._calls.get(event_id)
        if not call:
            return
        t = now()
        if state == "ringing":  # the desk phone was picked up, so the student's phone is ringing now
            call.rang_at, call.reached = t, True
        elif state == "answered":
            if call.answered_at:
                return
            call.answered_at = t
            self.db.run("UPDATE events SET status='answered' WHERE id=?", event_id)
            if call.staff_id:
                self.answered(call.student_id, self._staff(call.staff_id))
        else:
            del self._calls[event_id]
            if call.answered_at:
                length = seconds if seconds is not None else max(1, round((t - call.answered_at) / 1000))
                meta = json.loads(self.db.value("SELECT meta FROM events WHERE id=?", event_id))
                self.db.run("UPDATE events SET status='done', meta=?, cost_paise=? WHERE id=?", json.dumps({**meta, "seconds": length}, ensure_ascii=False),
                            tariffs.call(length) if call.direction == "out" else 0, event_id)
                state = "ended"
            else:
                state = "failed" if state == "failed" else "missed"
                self.db.run("UPDATE events SET status=? WHERE id=?", state, event_id)
                if call.direction == "in":  # a missed call is a student waiting for us
                    self.db.run("UPDATE students SET waiting_since=COALESCE(waiting_since,?) WHERE id=?", call.rang_at, call.student_id)
                    self._missed.append((call.student_id, call.rang_at))
        if call.provider is self.outside:
            self.outside.call_changed(call.number, event_id, state)
        people = {f"staff:{i}" for i in call.targets | ({call.staff_id} if call.staff_id else set())}
        self.bus.send(people, "call", event_id=event_id, id=call.student_id, state=state, staff_id=call.staff_id)
        self.leads.notify(call.student_id, "student", why="call")

    def _staff(self, staff_id: int) -> Person:
        row = self.db.one("SELECT * FROM staff WHERE id=?", staff_id)
        return Person(row["id"], row["name"], row["role"], row["team_id"], "", "", "", "")

    def hang_up(self, event_id: int, staff: Person) -> None:
        call = self._calls.get(event_id)
        if not call:
            return
        if staff.id != call.staff_id and staff.id not in call.targets:
            raise Refused("NOT_ALLOWED")
        if hasattr(call.provider, "hang_up"):
            try:
                call.provider.hang_up(event_id)
            except DeliveryError as error:
                raise Refused("USE_PHONE", f"{error}. Hang up on your desk phone.", 502) from error
        elif call.provider is not self.outside and call.answered_at:
            raise Refused("USE_PHONE", "Hang up on your desk phone.", 409)
        self.call_changed(event_id, "ended")

    def wrap(self, event_id: int, staff: Person, outcome: str, note: str = "") -> int:
        """Record what came out of the call. Takes one tap."""
        row = self.db.one("SELECT * FROM events WHERE id=? AND kind IN ('call','video')", event_id)
        if not row or row["staff_id"] != staff.id:
            raise Refused("NOT_FOUND", "That call is not yours to close.", 404)
        if outcome not in OUTCOMES:
            raise Refused("BAD_INPUT", "Choose what came out of the call.")
        clean, _ = self.hide(note.strip()[:1000])
        meta = {**json.loads(row["meta"]), "outcome": outcome}
        self.db.run("UPDATE events SET meta=?, sealed=? WHERE id=?", json.dumps(meta, ensure_ascii=False),
                    self.vault.seal(clean, f"event:{row['student_id']}") if clean else None, event_id)
        self.log.write("call.closed", **staff.who, student_id=row["student_id"], outcome=outcome)
        stage = self.db.value("SELECT stage FROM students WHERE id=?", row["student_id"])
        if outcome in ("Interested", "Wants details") and stage in ("new", "contacted"):
            self.leads.move(row["student_id"], "counselling", by=staff, auto=f"Call outcome: {outcome}")
        self.leads.notify(row["student_id"])
        return row["student_id"]

    def _text_back(self, student_id: int, rang_at: int) -> None:
        """Nobody answered, so tell the student at once that somebody will ring back. The waiting clock keeps running."""
        if not self.leads.rules()["text_back"] or not self.leads.contact_rule(student_id)["open"]:
            return
        if self.db.one("SELECT 1 FROM events WHERE student_id=? AND direction='out' AND (at>? OR at>? AND meta LIKE ?) LIMIT 1", student_id, rang_at, now() - 3 * HOUR, f'%"{SORRY}"%'):
            return  # somebody was quicker, or they rang again
        values = self._values(student_id, None)
        owner = self.db.value("SELECT p.name FROM students s JOIN staff p ON p.id=s.owner_id WHERE s.id=?", student_id)
        who = f"{owner.split()[0]} from {values['institute']}" if owner else values["institute"]
        text = f"Hi {values['name']}, sorry we missed your call. {who} will ring you back soon."
        channel = "whatsapp" if self.db.one("SELECT 1 FROM events WHERE student_id=? AND channel='whatsapp' AND direction='in' LIMIT 1", student_id) else "sms"
        try:
            self._deliver(student_id, channel, text, system=True, template={"title": SORRY, "name": "missed_call", "language": "en", "values": [values["name"], who]})
        except Refused:
            pass  # no account for this channel. The call still waits on the counsellor's list

    def tick_calls(self) -> None:
        while self._missed:
            self._text_back(*self._missed.pop(0))
        t = now()
        for call in list(self._calls.values()):
            if call.answered_at:
                continue
            ringing = (t - call.rang_at) / 1000
            if call.provider is self.outside and call.direction == "out" and ringing > 3 and not self.outside.holding(call.number):
                self.call_changed(call.event_id, "answered")  # nobody holds this demo phone, so the demo line picks up
            elif ringing > RING_SECONDS + (15 if call.provider is not self.outside else 0):
                self.call_changed(call.event_id, "missed" if call.reached or not hasattr(call.provider, "connect") else "failed")
