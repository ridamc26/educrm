"""What each role can see and do. Every function here runs after the gate has passed."""
from __future__ import annotations

import csv
import io
import json
import re
import threading
from datetime import datetime, timedelta

from . import contacts
from .answers import stems
from .db import now
from .gate import MINUTE, Person, Refused, add_staff
from .gateway.calls import OUTCOMES
from .leads import LANGUAGES, OPEN_STAGES, SOURCES, STAGES
from .vault import hash_password

DAY = 24 * 60 * MINUTE
PAGE = 25  # the most rows any list returns
OPEN = "('new','contacted','counselling','applied','offer')"


def midnight(days_ago: int = 0) -> int:
    start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_ago)
    return int(start.timestamp() * 1000)


def median(values: list[float]) -> float | None:
    values = sorted(values)
    n = len(values)
    return None if not n else values[n // 2] if n % 2 else (values[n // 2 - 1] + values[n // 2]) / 2


class OfficeApi:
    def __init__(self, crm):
        self.crm, self.db, self.gw, self.leads, self.gate, self.log = crm, crm.db, crm.gateway, crm.leads, crm.gate, crm.log
        self._listed: dict[int, dict[int, int]] = {}
        self._totals: dict[tuple, tuple[int, dict]] = {}
        self._lock = threading.Lock()

    # ---- who may see whom ----------------------------------------------------

    def _scope(self, me: Person) -> tuple[str, tuple]:
        if me.role == "counsellor":
            return "s.owner_id=?", (me.id,)
        if me.role == "lead":
            return "s.team_id=?", (me.team_id,)
        return "1=1", ()

    def _student(self, me: Person, sid: int):
        where, args = self._scope(me)
        row = self.db.one(f"SELECT s.* FROM students s WHERE s.id=? AND {where}", sid, *args)
        if not row:
            raise Refused("NOT_YOURS")
        return row

    def _names(self) -> dict[int, str]:
        return {r["id"]: r["name"] for r in self.db.all("SELECT id, name FROM staff")}

    def _saw(self, me: Person, screen: str, ids: list[int]) -> None:
        """Log which students a list put on screen, once per ten minutes each."""
        t = now()
        with self._lock:
            seen = self._listed.setdefault(me.id, {})
            fresh = [i for i in ids if t - seen.get(i, 0) > 10 * MINUTE]
            seen.update({i: t for i in fresh})
        for start in range(0, len(fresh), 50):
            self.log.write("list.viewed", **me.who, screen=screen, students=fresh[start:start + 50])

    # ---- start-up --------------------------------------------------------------

    def me(self, me: Person, _: dict) -> dict:
        s = self.crm.settings
        return {
            "id": me.id, "name": me.name, "role": me.role, "device": me.device_label, "institute": s.institute,
            "team": self.db.value("SELECT name FROM teams WHERE id=?", me.team_id), "on_duty": bool(self.db.value("SELECT on_duty FROM staff WHERE id=?", me.id)),
            "stages": STAGES, "sources": SOURCES, "outcomes": OUTCOMES, "languages": LANGUAGES, "response_minutes": s.response_minutes,
            "programmes": [dict(r) for r in self.db.all("SELECT id, name, level FROM programmes ORDER BY id")],
            "demo": s.demo, "public_url": s.student_url, "on_call": self.gw.on_call(me.id), "view_limit": s.view_limit,
            "live": sorted(self.gw.live), "model": s.ollama_model, "to_approve": self._to_approve() if me.role != "counsellor" else 0,
        }

    # ---- counsellor: my day ------------------------------------------------------

    def _card(self, s, names, programmes) -> dict:
        return {"id": s["id"], "name": s["name"], "city": s["city"], "programme": programmes.get(s["programme_id"]), "stage": s["stage"],
                "owner": names.get(s["owner_id"]), "owner_id": s["owner_id"], "waiting": s["waiting_since"], "desk": s["at_desk_since"], "next_at": s["next_at"],
                "next_note": s["next_note"], "since": s["stage_at"], **self.crm.assist.next_step(s)}

    def _programmes(self) -> dict[int, str]:
        return {r["id"]: r["name"] for r in self.db.all("SELECT id, name FROM programmes")}

    def today(self, me: Person, _: dict) -> dict:
        names, programmes, t = self._names(), self._programmes(), now()
        rows = self.db.all(f"SELECT * FROM students s WHERE s.owner_id=? AND s.erased_at IS NULL AND (s.waiting_since IS NOT NULL OR s.at_desk_since IS NOT NULL OR s.stage IN {OPEN} AND "
                           "(s.next_at<? OR EXISTS(SELECT 1 FROM questions q WHERE q.student_id=s.id AND q.state='open')))", me.id, midnight(-1))
        desk = sorted((r for r in rows if r["at_desk_since"]), key=lambda r: r["at_desk_since"])
        waiting = sorted((r for r in rows if r["waiting_since"] and not r["at_desk_since"]), key=lambda r: r["waiting_since"])
        due = sorted((r for r in rows if not r["waiting_since"] and not r["at_desk_since"]), key=lambda r: r["next_at"] or 0)
        # A student we may not contact yet should not block the queue.
        blocked = [r for r in waiting if not self.leads.contact_rule(r["id"])["open"]]
        waiting = [r for r in waiting if r not in blocked]
        groups = [("desk", desk), ("waiting", waiting), ("due", due), ("blocked", blocked)]
        cards = {key: [self._card(r, names, programmes) for r in found[:PAGE]] for key, found in groups}
        self._saw(me, "my day", [c["id"] for group in cards.values() for c in group])
        start = midnight()
        return {**cards, "counts": {key: len(found) for key, found in groups}, "now": t,
                "done": {"replies": self.db.value("SELECT COUNT(*) FROM events WHERE staff_id=? AND direction='out' AND kind='message' AND at>=?", me.id, start),
                         "calls": self.db.value("SELECT COUNT(*) FROM events WHERE staff_id=? AND kind IN ('call','video') AND status='done' AND at>=?", me.id, start)},
                "open": self.leads.load(me.id)}

    def duty(self, me: Person, body: dict, staff_id: int) -> None:
        target = self.db.one("SELECT * FROM staff WHERE id=? AND role='counsellor'", staff_id)
        allowed = target and (me.id == staff_id or me.role == "manager" or (me.role == "lead" and target["team_id"] == me.team_id))
        if not allowed:
            raise Refused("NOT_ALLOWED")
        self.db.run("UPDATE staff SET on_duty=? WHERE id=?", int(bool(body.get("on"))), staff_id)
        self.log.write("staff.duty", **me.who, person=staff_id, on=bool(body.get("on")))
        self.crm.bus.send({f"team:{target['team_id']}", "managers", f"staff:{staff_id}"}, "floor")

    # ---- one student ---------------------------------------------------------------

    def open(self, me: Person, body: dict, sid: int) -> dict:
        """The student's page. Every opening is logged, and a manager must say why.

        A page that is already open keeps itself up to date (`live`). That adds nothing to the log for ten minutes.
        """
        s = self._student(me, sid)
        last = self.db.one("SELECT detail FROM log WHERE staff_id=? AND student_id=? AND action='student.viewed' AND at>? ORDER BY seq DESC LIMIT 1", me.id, sid, now() - 10 * MINUTE)
        if not last or body.get("live") is not True:
            why = str(body.get("why", "")).strip()[:80] or (json.loads(last["detail"]).get("why", "") if last else "")
            if me.role == "manager" and not why:
                raise Refused("REASON_NEEDED", "Say why you need to open this student's record.", 409)
            self.gate.record_view(me, sid, why)
        names, programmes = self._names(), self._programmes()
        limit = min(int(body.get("events", 60)), 300)
        events = self.db.all("SELECT * FROM (SELECT * FROM events WHERE student_id=? ORDER BY at DESC, id DESC LIMIT ?) ORDER BY at, id", sid, limit + 1)
        more, events = len(events) > limit, events[-limit:]
        call = self.gw.on_call(me.id)
        ways = self.db.all("SELECT channel, COUNT(*) AS n FROM events WHERE student_id=? AND channel<>'crm' AND kind NOT IN ('consent','checked') GROUP BY channel ORDER BY n DESC, channel", sid)
        return {
            "ways": {r["channel"]: r["n"] for r in ways},
            "student": {k: s[k] for k in ("id", "name", "city", "language", "source", "stage", "stage_at", "closed_why", "created_at", "assigned_why", "adult", "guardian",
                                          "next_at", "next_note", "waiting_since", "at_desk_since", "erased_at", "programme_id", "owner_id", "last_in_at")}
            | {"programme": programmes.get(s["programme_id"]), "owner": names.get(s["owner_id"])},
            "contacts": [{"id": c["id"], "label": c["label"], **json.loads(c["shown"])} for c in self.db.all(
                "SELECT id, label, shown FROM contacts WHERE student_id=? AND (kind<>'whatsapp' OR NOT EXISTS(SELECT 1 FROM contacts x WHERE x.student_id=contacts.student_id AND x.kind='phone')) "
                "ORDER BY (label='own') DESC, id", sid)],
            "consent": self.leads.consent(sid), "rule": self.leads.contact_rule(sid), "next": self.crm.assist.next_step(s), "summary": self.crm.assist.summary(s),
            "questions": self.crm.assist.open_questions(sid, me), "channels": self.gw.channels(sid), "events": [self._event(e, names) for e in events], "more": more,
            "call": call if call and self.db.value("SELECT student_id FROM events WHERE id=?", call) == sid else None, "now": now(),
            "chat_unproven": bool((link := self.gw.chat_link(sid)) and link["code_hash"] and not link["checked_at"]),
        }

    def _event(self, e, names) -> dict:
        meta = json.loads(e["meta"])
        if e["kind"] == "assigned":
            meta["to"], meta["from"] = names.get(meta.get("to")), names.get(meta.get("from"))
        return {"id": e["id"], "at": e["at"], "channel": e["channel"], "direction": e["direction"], "kind": e["kind"], "status": e["status"],
                "text": self.crm.vault.open(e["sealed"], f"event:{e['student_id']}") if e["sealed"] else "", "meta": meta, "by": (names.get(e["staff_id"]) or "").split(" ")[0]}

    def send(self, me: Person, body: dict, sid: int) -> dict:
        self._student(me, sid)
        return {"event": self.gw.send(sid, str(body.get("channel", "")), str(body.get("text", "")), me, subject=str(body.get("subject", ""))[:150], template_id=body.get("template"))}

    def templates(self, me: Person, _: dict, sid: int) -> dict:
        self._student(me, sid)
        return {"templates": self.gw.templates(sid, me)}

    def draft(self, me: Person, _: dict, sid: int) -> dict:
        self._student(me, sid)
        return self.crm.assist.draft(sid, me)

    def settle(self, me: Person, _: dict, sid: int, qid: int) -> None:
        """The counsellor has dealt with this question, for example on the phone."""
        self._student(me, sid)
        self.crm.answers.settle(sid, qid)
        self.log.write("question.settled", **me.who, student_id=sid)
        self.leads.notify(sid)

    def note(self, me: Person, body: dict, sid: int) -> dict:
        self._student(me, sid)
        text, found = self.gw.hide(str(body.get("text", "")).strip()[:2000])
        if not text:
            raise Refused("BAD_INPUT", "Write a note first.")
        self.leads.add_event(sid, "crm", "office", "note", text, staff_id=me.id)
        self.log.write("note.added", **me.who, student_id=sid)
        self.leads.notify(sid)
        return {"hidden": len(found)}

    def move(self, me: Person, body: dict, sid: int) -> dict:
        before = self._student(me, sid)["stage"]
        self.leads.move(sid, str(body.get("stage", "")), by=me, why=str(body.get("why", "")))
        return {"before": before}

    def plan(self, me: Person, body: dict, sid: int) -> None:
        self._student(me, sid)
        at = body.get("at")
        self.leads.plan_next(sid, int(at) if at else None, str(body.get("note", "")), me)

    def edit(self, me: Person, body: dict, sid: int) -> None:
        """Change details. A contact can be added or replaced, never read back."""
        self._student(me, sid)
        changed = []
        if "name" in body:
            from .leads import tidy_name
            name = tidy_name(str(body["name"]))
            if not name:
                raise Refused("BAD_INPUT", "Enter a name.")
            self.db.run("UPDATE students SET name=? WHERE id=?", name, sid)
            changed.append("name")
        if body.get("programme_id"):
            self.leads.set_programme(sid, int(body["programme_id"]))
            changed.append("programme")
        if body.get("language") in LANGUAGES:
            self.db.run("UPDATE students SET language=? WHERE id=?", body["language"], sid)
            changed.append("language")
        if "adult" in body and isinstance(body["adult"], bool):
            self.db.run("UPDATE students SET adult=? WHERE id=?", int(body["adult"]), sid)
            changed.append("age")
        if body.get("contact"):
            value, label = str(body["contact"]), body.get("label") if body.get("label") in ("own", "second", "parent") else "second"
            phone, email = contacts.normalise_phone(value), contacts.normalise_email(value)
            if not phone and not email:
                raise Refused("BAD_INPUT", "Enter a 10-digit mobile number or an email address.")
            kind, value = ("phone", phone) if phone else ("email", email)
            self.gate.allow_number(me, "contact.added", self.crm.settings.guess_limit, student_id=sid)
            if label == "own":
                self.db.run("UPDATE contacts SET label='second' WHERE student_id=? AND kind=? AND label='own'", sid, kind)
            if not self.leads.add_contact(sid, kind, value, label):
                self.db.run("UPDATE contacts SET label=? WHERE student_id=? AND fingerprint=?", label, sid, self.crm.vault.fingerprint(kind, value))
            changed.append("contact")
        self.log.write("student.changed", **me.who, student_id=sid, fields=changed)
        self.leads.notify(sid)

    def ask_consent(self, me: Person, _: dict, sid: int) -> None:
        self._student(me, sid)
        self.gw.ask_consent(sid, me)

    def send_copy(self, me: Person, _: dict, sid: int) -> None:
        self._student(me, sid)
        self.gw.send_copy(sid, me)

    def erase(self, me: Person, body: dict, sid: int) -> None:
        self._student(me, sid)
        if body.get("sure") is not True:
            raise Refused("BAD_INPUT", "Confirm that you want to erase this student's details.")
        self.leads.erase(sid, me)

    def chat_check(self, me: Person, _: dict, sid: int) -> None:
        self._student(me, sid)
        self.gw.chat_check(sid, me)

    # ---- calls and video --------------------------------------------------------------

    def dial(self, me: Person, _: dict, sid: int) -> dict:
        self._student(me, sid)
        return {"event": self.gw.dial(sid, me)}

    def call(self, me: Person, _: dict, eid: int) -> dict:
        """What the call bar shows. Only for the people this call belongs to."""
        e = self.db.one("SELECT * FROM events WHERE id=? AND kind='call'", eid)
        live = self.gw._calls.get(eid)
        if not e or not (e["staff_id"] == me.id or (live and me.id in live.targets)):
            raise Refused("NOT_FOUND", "That call is over.", 404)
        s = self.db.one("SELECT s.id, s.name, p.name AS programme FROM students s LEFT JOIN programmes p ON p.id=s.programme_id WHERE s.id=?", e["student_id"])
        return {"event": eid, "id": s["id"], "name": s["name"], "programme": s["programme"], "direction": e["direction"], "status": e["status"],
                "desk": bool(live and not live.answered_at and (not live.reached or (live.direction == "in" and live.staff_id == me.id))),
                "answered_at": live.answered_at if live else None, "seconds": json.loads(e["meta"]).get("seconds"), "outcome": json.loads(e["meta"]).get("outcome"), "now": now()}

    def answer(self, me: Person, _: dict, eid: int) -> dict:
        return {"id": self.gw.answer(eid, me)}

    def hang_up(self, me: Person, _: dict, eid: int) -> None:
        self.gw.hang_up(eid, me)

    def wrap(self, me: Person, body: dict, eid: int) -> None:
        sid = self.gw.wrap(eid, me, str(body.get("outcome", "")), str(body.get("note", "")))
        if body.get("next_at"):
            self.leads.plan_next(sid, int(body["next_at"]), str(body.get("next_note", "")), me)

    def invite(self, me: Person, body: dict, sid: int) -> dict:
        self._student(me, sid)
        return {"event": self.gw.invite(sid, me, str(body.get("channel", "whatsapp")))}

    def signal(self, me: Person, body: dict, eid: int) -> None:
        if body.get("type") not in ("offer", "ice", "connected"):
            raise Refused("BAD_INPUT", "Unknown step.")
        self.gw.from_office(eid, me, {k: body[k] for k in ("type", "sdp", "candidate") if k in body})

    def end_video(self, me: Person, _: dict, eid: int) -> None:
        self.gw.end_video(eid, me)

    # ---- find, front desk, pipeline -------------------------------------------------------

    def find(self, me: Person, body: dict) -> dict:
        """Search by name, or by a full number the student has just told you."""
        q = str(body.get("q", "")).strip()
        phone, email = contacts.normalise_phone(q), contacts.normalise_email(q)
        names, programmes = self._names(), self._programmes()
        mine = lambda r: me.role == "manager" or (me.role == "lead" and r["team_id"] == me.team_id) or r["owner_id"] == me.id  # noqa: E731
        if phone or email:
            sid = self.leads.match("phone" if phone else "email", phone or email)
            row = self.db.one("SELECT * FROM students WHERE id=?", sid) if sid else None
            if not row or not mine(row):  # a number that leads nowhere may be a guess
                self.gate.allow_number(me, "number.tried", self.crm.settings.guess_limit)
            rows = [row] if row else []
        elif len(q) >= 2:
            where, args = self._scope(me)
            like = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            rows = self.db.all(f"SELECT * FROM students s WHERE {where} AND s.erased_at IS NULL AND (s.name LIKE ? ESCAPE '\\' OR s.name LIKE ? ESCAPE '\\') ORDER BY (s.stage='closed'), s.name LIMIT 8",
                               *args, f"{like}%", f"% {like}%")
        else:
            rows = []
        self._saw(me, "search", [r["id"] for r in rows])
        return {"found": [{"id": r["id"], "name": r["name"], "city": r["city"], "programme": programmes.get(r["programme_id"]), "stage": r["stage"],
                           "owner": names.get(r["owner_id"]), "yours": mine(r)} for r in rows], "by_contact": bool(phone or email)}

    def check_in(self, me: Person, body: dict) -> dict:
        self.gate.allow_number(me, "desk.number", 40)  # more than one visitor every 15 seconds is not a front desk
        return self.gw.check_in(body, me)

    def desk(self, me: Person, _: dict) -> dict:
        """Who is at the front desk now. Any role may see this: first name and counsellor only."""
        rows = self.db.all("SELECT s.name, s.at_desk_since, p.name AS owner FROM students s LEFT JOIN staff p ON p.id=s.owner_id WHERE s.at_desk_since>? ORDER BY s.at_desk_since", now() - DAY)
        return {"waiting": [{"name": r["name"].split()[0], "since": r["at_desk_since"], "owner": r["owner"]} for r in rows], "now": now(),
                "today": self.db.value("SELECT COUNT(*) FROM events WHERE channel='walkin' AND kind='visit' AND at>=?", midnight())}

    def meet(self, me: Person, _: dict, sid: int) -> None:
        self._student(me, sid)
        self.gw.meet(sid, me)

    def pipeline(self, me: Person, body: dict) -> dict:
        where, args = self._scope(me)
        if body.get("owner") and me.role != "counsellor":
            where, args = f"{where} AND s.owner_id=?", (*args, int(body["owner"]))
        if body.get("programme"):
            where, args = f"{where} AND s.programme_id=?", (*args, int(body["programme"]))
        names, programmes = self._names(), self._programmes()
        columns = []
        for stage in OPEN_STAGES + ("enrolled",):
            total = self.db.value(f"SELECT COUNT(*) FROM students s WHERE {where} AND s.stage=?", *args, stage)
            rows = [] if me.role == "manager" else self.db.all(
                f"SELECT * FROM students s WHERE {where} AND s.stage=? AND s.erased_at IS NULL ORDER BY s.waiting_since IS NULL, s.waiting_since, s.next_at IS NULL, s.next_at LIMIT ?", *args, stage, PAGE)
            split = [] if me.role != "manager" else self.db.all(
                f"SELECT s.programme_id, COUNT(*) AS n, SUM(s.waiting_since IS NOT NULL) AS waiting FROM students s WHERE {where} AND s.stage=? AND s.erased_at IS NULL GROUP BY s.programme_id ORDER BY n DESC", *args, stage)
            columns.append({"stage": stage, "total": total, "cards": [self._card(r, names, programmes) for r in rows], "split": [{"programme": programmes.get(r["programme_id"]) or "No programme", "n": r["n"]} for r in split], "waiting": sum(r["waiting"] for r in split)})
        self._saw(me, "pipeline", [c["id"] for col in columns for c in col["cards"]])
        people = self.db.all("SELECT id, name FROM staff WHERE role='counsellor' AND active=1 AND (? IS NULL OR team_id=?) ORDER BY name", me.team_id, me.team_id) if me.role != "counsellor" else []
        return {"columns": columns, "people": [dict(p) for p in people], "names_hidden": me.role == "manager", "now": now()}

    # ---- the answer book -------------------------------------------------------------------------

    def _to_approve(self) -> int:
        return self.db.value("SELECT COUNT(*) FROM answers WHERE state='waiting'")

    def answer_book(self, me: Person, _: dict) -> dict:
        """The answers drafts may use, the ones waiting for a lead, and questions that have no answer yet."""
        names, programmes = self._names(), self._programmes()
        rows = self.db.all("SELECT * FROM answers WHERE state='approved' OR state='waiting' AND (?<>'counsellor' OR written_by=?) ORDER BY question COLLATE NOCASE", me.role, me.id)
        book = [{**{k: r[k] for k in ("id", "question", "body", "hindi", "state", "programme_id", "written_at", "used")}, "also": json.loads(r["also"]), "programme": programmes.get(r["programme_id"]),
                 "by": names.get(r["written_by"]), "approved_by": names.get(r["approved_by"])} for r in rows]
        found = self._unanswered(me, names, programmes)
        self._saw(me, "questions", [s["id"] for g in found[:PAGE] for s in g["students"]])
        return {"answers": book, "open": found[:PAGE], "open_total": len(found), "now": now()}

    def _unanswered(self, me: Person, names: dict, programmes: dict) -> list[dict]:
        """Questions that neither the programme sheet nor an approved answer covers, the most asked first."""
        where, args = self._scope(me)
        groups: dict[frozenset, dict] = {}
        for r in self.db.all(f"SELECT q.*, s.name, s.owner_id, s.programme_id FROM questions q JOIN students s ON s.id=q.student_id WHERE {where} AND q.state='open' AND s.erased_at IS NULL ORDER BY q.at DESC LIMIT 200", *args):
            q = self.crm.answers.with_answer(r, r["programme_id"])
            if q["asked"].lines or q["entry"]:
                continue  # it has an answer now
            group = groups.setdefault(stems(q["text"]), {"text": q["text"], "at": r["at"], "programme": programmes.get(r["programme_id"]), "students": {}, "written": bool(self.crm.answers.find(q["asked"], r["programme_id"], waiting=True))})
            group["at"] = min(group["at"], r["at"])
            group["students"][r["student_id"]] = {"id": r["student_id"], "name": r["name"], "owner": names.get(r["owner_id"])}
        found = sorted(groups.values(), key=lambda g: (-len(g["students"]), g["at"]))
        for g in found:
            g["asked_by"], g["students"] = len(g["students"]), [] if me.role == "manager" else list(g["students"].values())[:5]
        return found

    def add_answer(self, me: Person, body: dict) -> dict:
        out = self.crm.answers.add(body, me)
        self.log.write("answer.added", **me.who, answer=out["id"], approved=out["approved"])
        self._answers_changed()
        return out

    def change_answer(self, me: Person, body: dict, aid: int) -> dict:
        done = self.crm.answers.change(aid, body, me)
        self.log.write(f"answer.{done}", **me.who, answer=aid)
        self._answers_changed()
        return {"done": done}

    def _answers_changed(self) -> None:
        everyone = {f"staff:{r[0]}" for r in self.db.all("SELECT id FROM staff WHERE active=1")}
        self.crm.bus.send(everyone, "answers", to_approve=self._to_approve())

    # ---- team lead: the floor -----------------------------------------------------------------

    def floor(self, me: Person, _: dict) -> dict:
        team = me.team_id
        start, late = midnight(), now() - self.crm.settings.response_minutes * MINUTE
        people = []
        for p in self.db.all("SELECT * FROM staff WHERE role='counsellor' AND active=1 AND (? IS NULL OR team_id=?) ORDER BY team_id DESC, name", team, team):
            q = lambda sql, *a: self.db.value(sql, p["id"], *a)  # noqa: B023, E731
            replies = [r[0] / MINUTE for r in self.db.all("SELECT first_reply_at-created_at FROM students WHERE owner_id=? AND first_reply_at IS NOT NULL AND created_at>?", p["id"], now() - 30 * DAY)]
            people.append({"id": p["id"], "name": p["name"], "languages": json.loads(p["languages"]), "on_duty": bool(p["on_duty"]), "paused": bool(p["frozen"]),
                           "online": self.crm.bus.online(f"staff:{p['id']}"), "on_call": bool(self.gw.on_call(p["id"])), "capacity": p["capacity"], "open": self.leads.load(p["id"]),
                           "team": self.db.value("SELECT name FROM teams WHERE id=?", p["team_id"]),
                           "waiting": q("SELECT COUNT(*) FROM students WHERE owner_id=? AND waiting_since IS NOT NULL"), "late": q("SELECT COUNT(*) FROM students WHERE owner_id=? AND waiting_since<?", late),
                           "oldest": q("SELECT MIN(waiting_since) FROM students WHERE owner_id=?"), "due": q(f"SELECT COUNT(*) FROM students WHERE owner_id=? AND next_at<? AND stage IN {OPEN}", midnight(-1)),
                           "calls": q("SELECT COUNT(*) FROM events WHERE staff_id=? AND kind='call' AND status='done' AND at>=?", start),
                           "replies": q("SELECT COUNT(*) FROM events WHERE staff_id=? AND kind='message' AND direction='out' AND at>=?", start), "first_reply": median(replies)})
        names, programmes = self._names(), self._programmes()
        late_rows, unassigned = [], []
        if me.role == "lead":
            late_rows = self.db.all("SELECT * FROM students s WHERE s.team_id=? AND s.waiting_since<? AND s.owner_id IS NOT NULL ORDER BY s.waiting_since LIMIT 12", team, late)
            unassigned = self.db.all(f"SELECT * FROM students s WHERE (s.team_id=? OR s.team_id IS NULL) AND s.owner_id IS NULL AND s.stage IN {OPEN} AND s.erased_at IS NULL ORDER BY s.created_at LIMIT ?", team, PAGE)
        cards = {"late": [self._card(r, names, programmes) for r in late_rows], "unassigned": [self._card(r, names, programmes) for r in unassigned]}
        self._saw(me, "team floor", [c["id"] for g in cards.values() for c in g])
        return {"people": people, **cards, "late_total": sum(p["late"] for p in people), "now": now(),
                "unassigned_total": self.db.value(f"SELECT COUNT(*) FROM students WHERE owner_id IS NULL AND stage IN {OPEN} AND erased_at IS NULL AND (? IS NULL OR team_id=? OR team_id IS NULL)", team, team)}

    def reassign(self, me: Person, body: dict) -> dict:
        ids, to = body.get("ids"), body.get("to")
        if not isinstance(ids, list) or not 1 <= len(ids) <= PAGE:
            raise Refused("BAD_INPUT", f"Choose between 1 and {PAGE} students.")
        target = self.db.one("SELECT * FROM staff WHERE id=? AND role='counsellor' AND active=1", to) if to else None
        if to and (not target or (me.role == "lead" and target["team_id"] != me.team_id)):
            raise Refused("BAD_INPUT", "Choose a counsellor from your team.")
        for sid in ids:
            row = self.db.one("SELECT team_id FROM students WHERE id=?", int(sid))
            if not row or (me.role == "lead" and row["team_id"] not in (me.team_id, None)):
                raise Refused("NOT_YOURS")
        for sid in ids:
            self.leads.assign(int(sid), to, by=me)
        return {"moved": len(ids)}

    def bring_in(self, me: Person, body: dict) -> dict:
        """Import a pasted or uploaded list. Data comes in this way; none goes out."""
        text, source = str(body.get("text", "")), body.get("source") if body.get("source") in ("fair", "import") else "import"
        try:
            sample = text[:2000]
            dialect = csv.Sniffer().sniff(sample, delimiters=",\t;") if any(d in sample for d in ",\t;") else csv.excel
        except csv.Error:
            dialect = csv.excel
        rows = list(csv.reader(io.StringIO(text), dialect))
        if len(rows) < 2:
            raise Refused("BAD_INPUT", "Include a heading row and at least one student.")
        if len(rows) > 501:
            raise Refused("BAD_INPUT", "Import up to 500 students at a time.")
        heads = [h.strip().lower() for h in rows[0]]
        pick = lambda *words: next((i for i, h in enumerate(heads) if any(w in h for w in words)), None)  # noqa: E731
        columns = {"name": pick("name"), "phone": pick("phone", "mobile", "number"), "email": pick("mail"), "city": pick("city", "location"),
                   "programme": pick("programme", "program", "course"), "language": pick("language"), "consent": pick("consent")}
        if columns["name"] is None or (columns["phone"] is None and columns["email"] is None):
            raise Refused("BAD_INPUT", "The heading row needs a name column and a phone or email column.")
        known = {r["name"].lower(): r["id"] for r in self.db.all("SELECT id, name FROM programmes")}
        self.gate.allow_list(me, len(rows) - 1)
        taken, problems = 0, []
        for line, row in enumerate(rows[1:], 2):
            if not any(cell.strip() for cell in row):
                continue
            get = lambda key: row[columns[key]].strip() if columns[key] is not None and columns[key] < len(row) else ""  # noqa: B023, E731
            phone, email = contacts.normalise_phone(get("phone")), contacts.normalise_email(get("email"))
            if not phone and not email:
                problems.append({"line": line, "why": "The phone number or email address is not valid"})
                continue
            programme = known.get(get("programme").lower())
            self.leads.capture(source=source, name=get("name"), phone=phone, email=email, city=get("city"), programme_id=programme, language=get("language").title() or "English",
                                            consent=get("consent").lower() in ("yes", "y", "true", "1"))
            taken += 1
        # How many were already here is not said: it would tell which numbers are known.
        self.log.write("list.imported", **me.who, rows=len(rows) - 1, problems=len(problems))
        return {"taken": taken, "problems": problems[:20], "problem_total": len(problems)}

    # ---- manager: numbers, not names --------------------------------------------------------------

    def overview(self, me: Person, body: dict) -> dict:
        """Totals for the period. Worked out at most every 20 seconds, however many screens are open."""
        days = 7 if body.get("days") == 7 else 30
        key, t = (me.team_id if me.role == "lead" else None, days), now()
        made = self._totals.get(key)
        if not made or t - made[0] > 20_000:
            made = self._totals[key] = (t, self._overview(me, days))
        return made[1]

    def _overview(self, me: Person, days: int) -> dict:
        t, since, before = now(), midnight(days - 1), midnight(2 * days - 1)
        team = me.team_id if me.role == "lead" else None
        f, a = ("AND team_id=?", (team,)) if team else ("", ())
        one = lambda sql, *x: self.db.value(sql, *x)  # noqa: E731
        reached = {"new": 0, "contacted": 1, "counselling": 2, "applied": 3, "offer": 4, "enrolled": 5}
        rows = self.db.all(f"SELECT id, stage, source, owner_id, created_at, first_reply_at FROM students WHERE created_at>=? AND erased_at IS NULL {f}", since, *a)
        earlier = self.db.all(f"SELECT created_at, first_reply_at FROM students WHERE created_at>=? AND created_at<? AND erased_at IS NULL {f}", before, since, *a)
        furthest = {r["id"]: reached.get(r["stage"], 0) for r in rows}
        for r in self.db.each("SELECT student_id, meta FROM events WHERE kind='stage' AND at>=?", since):
            m = json.loads(r["meta"])
            if r["student_id"] in furthest:  # closed students still count for the stages they reached
                furthest[r["student_id"]] = max(furthest[r["student_id"]], reached.get(m.get("from"), 0), reached.get(m.get("to"), 0))
        wait = lambda rs: median([(r["first_reply_at"] - r["created_at"]) / MINUTE for r in rs if r["first_reply_at"]])  # noqa: E731
        target = self.crm.settings.response_minutes
        replied = [r for r in rows if r["first_reply_at"]]
        within = sum(1 for r in replied if r["first_reply_at"] - r["created_at"] <= target * MINUTE)
        by_source: dict[str, list[int]] = {}
        for r in rows:
            got = by_source.setdefault(r["source"], [0, 0])
            got[0] += 1
            got[1] += furthest[r["id"]] >= 3
        daily = [0] * days
        for r in rows:
            daily[min(int((r["created_at"] - since) // DAY), days - 1)] += 1
        month = int(datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
        channels = [dict(r) for r in self.db.all(
            f"SELECT e.channel, SUM(e.direction='in') AS incoming, SUM(e.direction='out') AS outgoing FROM events e {'JOIN students s ON s.id=e.student_id' if team else ''} "
            f"WHERE e.channel<>'crm' AND e.at>=? {f.replace('team_id', 's.team_id')} GROUP BY e.channel", since, *a)]
        spend = {r["channel"]: r["paise"] for r in self.db.all("SELECT channel, SUM(cost_paise) AS paise FROM events WHERE at>=? AND cost_paise>0 GROUP BY channel", month)}
        seats = one("SELECT COUNT(*) FROM staff WHERE role='counsellor' AND active=1")
        asked = [dict(r) for r in self.db.all(f"SELECT q.about, COUNT(*) AS count, SUM(q.had_answer) AS ready FROM questions q JOIN students s ON s.id=q.student_id WHERE q.at>=? {f.replace('team_id', 's.team_id')} "
                                              "GROUP BY q.about ORDER BY q.about='other', count DESC", since, *a)]
        return {"days": days, "enquiries": len(rows), "enquiries_before": len(earlier), "first_reply": wait(rows), "first_reply_before": wait(earlier),
                "within": round(100 * within / len(replied)) if replied else None, "target": target,
                "funnel": [{"stage": s, "count": sum(1 for v in furthest.values() if v >= i)} for s, i in reached.items()],
                "sources": sorted(({"source": k, "enquiries": v[0], "applied": v[1]} for k, v in by_source.items()), key=lambda x: -x["enquiries"]),
                "daily": daily, "since": since, "channels": channels, "asked": asked, "unanswered": [{"text": g["text"], "asked_by": g["asked_by"]} for g in self._unanswered(me, {}, {})[:6]], "spend": spend, "seats": seats, "waiting": one(f"SELECT COUNT(*) FROM students WHERE waiting_since IS NOT NULL {f}", *a),
                "open": one(f"SELECT COUNT(*) FROM students WHERE stage IN {OPEN} {f}", *a), "now": t}

    def rules(self, me: Person, body: dict) -> dict:
        if body:
            method = body.get("method")
            minutes = body.get("pass_minutes")
            if method not in ("room", "turns") or not isinstance(minutes, int) or not 5 <= minutes <= 600:
                raise Refused("BAD_INPUT", "Choose how to share leads, and a time from 5 to 600 minutes.")
            self.db.set_setting("assignment", json.dumps({"method": method, "language": bool(body.get("language")), "present": bool(body.get("present", True)), "pass_on": bool(body.get("pass_on")), "pass_minutes": minutes, "text_back": bool(body.get("text_back", True))}))
            self.log.write("assignment.changed", **me.who, method=method, minutes=minutes)
        recent = self.db.all("SELECT s.assigned_why, s.assigned_at, p.name FROM students s JOIN staff p ON p.id=s.owner_id WHERE s.assigned_why<>'' ORDER BY s.assigned_at DESC LIMIT 6")
        return {"rules": self.leads.rules(), "recent": [dict(r) for r in recent]}

    # ---- manager: people and programmes -------------------------------------------------------------

    def people(self, me: Person, _: dict) -> dict:
        rows = self.db.all("SELECT p.id, p.login, p.name, p.role, p.team_id, p.languages, p.capacity, p.extension, p.on_duty, p.active, t.name AS team FROM staff p LEFT JOIN teams t ON t.id=p.team_id "
                           "WHERE p.login<>'break-in-test' ORDER BY p.active DESC, (p.role='manager') DESC, (p.role='lead') DESC, p.name")
        return {"people": [{**dict(r), "languages": json.loads(r["languages"]), "open": self.leads.load(r["id"]), "you": r["id"] == me.id} for r in rows],
                "teams": [dict(t) for t in self.db.all("SELECT id, name FROM teams ORDER BY id")]}

    def _password(self, body: dict) -> str:
        password = str(body.get("password", ""))
        if len(password) < 10:
            raise Refused("BAD_INPUT", "Use a password of at least 10 characters.")
        return password

    @staticmethod
    def _extension(body: dict) -> str:
        extension = str(body.get("extension") or "").strip()
        if extension and not re.fullmatch(r"\+?\d{2,15}", extension):  # digits only: this goes into a dial command
            raise Refused("BAD_INPUT", "Enter the desk phone's extension or number, digits only.")
        return extension

    def add_person(self, me: Person, body: dict) -> None:
        name, login, role, team = " ".join(str(body.get("name", "")).split())[:60], str(body.get("login", "")).strip().lower(), body.get("role"), body.get("team_id")
        if not name or not login.isalnum() or not 2 <= len(login) <= 30:
            raise Refused("BAD_INPUT", "Enter a name, and a sign-in name with letters and numbers only.")
        if role not in ("counsellor", "lead", "manager"):
            raise Refused("BAD_INPUT", "Choose a role.")
        if role != "manager" and not self.db.one("SELECT 1 FROM teams WHERE id=?", team):
            raise Refused("BAD_INPUT", "Choose a team.")
        if self.db.one("SELECT 1 FROM staff WHERE login=?", login):
            raise Refused("BAD_INPUT", "That sign-in name is taken.")
        languages = [x for x in body.get("languages", []) if x in LANGUAGES] or ["English"]
        person = add_staff(self.db, login, name, role, self._password(body), team if role != "manager" else None, languages, extension=self._extension(body))
        self.log.write("staff.added", **me.who, person=person, role=role)

    def change_person(self, me: Person, body: dict, staff_id: int) -> None:
        """New password, or leave and return. Either way, open sessions end at once."""
        if not self.db.one("SELECT 1 FROM staff WHERE id=?", staff_id):
            raise Refused("NOT_FOUND", "That person is no longer on the list.", 404)
        if "active" in body and staff_id == me.id:
            raise Refused("BAD_INPUT", "You cannot close your own account.")
        if "extension" in body:
            self.db.run("UPDATE staff SET extension=? WHERE id=?", self._extension(body), staff_id)
            self.log.write("staff.changed", **me.who, person=staff_id, desk_phone=True)
            return
        with self.db.writing():
            if body.get("password"):
                self.db.run("UPDATE staff SET password=?, failed=0, retry_at=0 WHERE id=?", hash_password(self._password(body)), staff_id)
            if "active" in body:
                self.db.run("UPDATE staff SET active=? WHERE id=?", int(bool(body["active"])), staff_id)
            self.db.run("UPDATE sessions SET ended_at=?, ended_why='account changed' WHERE staff_id=? AND ended_at IS NULL AND token_hash<>?", now(), staff_id, me.token_hash)
        self.log.write("staff.changed", **me.who, person=staff_id, password=bool(body.get("password")), active=body.get("active"))
        if staff_id != me.id:
            self.crm.bus.send(f"staff:{staff_id}", "removed")

    def programmes(self, me: Person, _: dict) -> dict:
        return {"programmes": [dict(r) for r in self.db.all("SELECT * FROM programmes ORDER BY id")]}

    def save_programme(self, me: Person, body: dict, pid: int = 0) -> None:
        """The programme sheet: the only source for fees and dates in drafts and templates."""
        name = " ".join(str(body.get("name", "")).split())[:60]
        try:
            fee, hostel = int(body.get("fee")), int(body.get("hostel"))
            dates = [datetime.strptime(str(body.get(k)), "%Y-%m-%d").strftime("%Y-%m-%d") for k in ("deadline", "starts")]
        except (TypeError, ValueError):
            raise Refused("BAD_INPUT", "Enter the fees in rupees and both dates.") from None
        if not name or body.get("level") not in ("Undergraduate", "Postgraduate") or not 0 <= fee <= 10**8 or not 0 <= hostel <= 10**8:
            raise Refused("BAD_INPUT", "Enter a name, a level and sensible fees.")
        if self.db.one("SELECT 1 FROM programmes WHERE name=? AND id<>?", name, pid):
            raise Refused("BAD_INPUT", "Another programme already has that name.")
        rest = [str(body.get(k, "")).strip().rstrip(".")[:200] for k in ("duration", "eligibility", "scholarship")]
        values = (name, body["level"], fee, hostel, *dates, *rest)
        if pid:
            self.db.run("UPDATE programmes SET name=?, level=?, fee=?, hostel=?, deadline=?, starts=?, duration=?, eligibility=?, scholarship=? WHERE id=?", *values, pid)
        else:
            pid = self.db.run("INSERT INTO programmes(name,level,fee,hostel,deadline,starts,duration,eligibility,scholarship) VALUES(?,?,?,?,?,?,?,?,?)", *values)
        self.log.write("programme.saved", **me.who, programme=pid)

    def capacity(self, me: Person, body: dict, staff_id: int) -> None:
        n = body.get("capacity")
        if not isinstance(n, int) or not 0 <= n <= 500:
            raise Refused("BAD_INPUT", "Enter a number from 0 to 500.")
        self.db.run("UPDATE staff SET capacity=? WHERE id=? AND role='counsellor'", n, staff_id)
        self.log.write("staff.capacity", **me.who, person=staff_id, capacity=n)

    # ---- manager: security ------------------------------------------------------------------------

    def security(self, me: Person, _: dict) -> dict:
        names, start = self._names(), midnight()
        labels = {d["id"]: d["label"] for d in self.db.all("SELECT id, label FROM devices")}
        count = lambda action: self.db.value("SELECT COUNT(*) FROM log WHERE action=? AND at>=?", action, start)  # noqa: E731
        return {
            "devices": [{**{k: d[k] for k in ("id", "label", "status", "code", "browser", "asked_at", "decided_at", "last_seen", "last_ip")}, "this": d["id"] == me.device_id,
                         "by": names.get(d["decided_by"])} for d in self.db.all("SELECT * FROM devices WHERE status<>'removed' ORDER BY (status='waiting') DESC, label")],
            "networks": [{**dict(n)} for n in self.db.all("SELECT * FROM networks ORDER BY id")],
            "alerts": [{**dict(a), "person": names.get(a["staff_id"]), "device": labels.get(a["device_id"])} for a in self.db.all("SELECT * FROM alerts WHERE closed_at IS NULL ORDER BY at DESC LIMIT 20")],
            "paused": [dict(p) for p in self.db.all("SELECT id, name, frozen FROM staff WHERE frozen IS NOT NULL")],
            "today": {"views": count("student.viewed"), "refused": count("refused"), "blocked": count("message.blocked")},
            "limits": {"views": self.crm.settings.view_limit, "minutes": self.crm.settings.view_window_minutes, "idle": self.crm.settings.idle_minutes}, "now": now(),
            "backup": {"last": int(self.db.setting("last_backup") or 0) or None, "own_drive": bool(self.crm.settings.backup_dir)},
        }

    def back_up(self, me: Person, _: dict) -> dict:
        try:
            return {"bytes": self.crm.make_backup().stat().st_size}
        except OSError as error:
            raise Refused("NOT_SAVED", "The backup did not work. Check that the backup drive is connected and has room.", 500) from error

    def decide_device(self, me: Person, body: dict, device_id: str) -> None:
        self.gate.decide_device(device_id, body.get("approve") is True, me)

    def add_network(self, me: Person, body: dict) -> None:
        self.gate.add_network(str(body.get("cidr", "")), str(body.get("label", ""))[:40], me)

    def remove_network(self, me: Person, _: dict, network_id: int) -> None:
        self.gate.remove_network(network_id, me)

    def close_alert(self, me: Person, _: dict, alert_id: int) -> None:
        self.db.run("UPDATE alerts SET closed_at=?, closed_by=? WHERE id=?", now(), me.id, alert_id)
        self.log.write("alert.closed", **me.who, alert=alert_id)

    def resume(self, me: Person, _: dict, staff_id: int) -> None:
        self.gate.resume(staff_id, me)

    def read_log(self, me: Person, body: dict) -> dict:
        where, args = ["1=1"], []
        for key, column in (("staff", "staff_id"), ("device", "device_id"), ("student", "student_id")):
            if body.get(key):
                where.append(f"{column}=?")
                args.append(body[key])
        kinds = {"views": ("student.viewed", "list.viewed"), "refusals": ("refused", "message.blocked", "access.paused", "signin.failed"),
                 "messages": ("message.sent", "message.received", "call.started", "call.received", "video.invited"),
                 "changes": ("device.registered", "device.removed", "network.added", "network.removed", "staff.added", "staff.changed", "programme.saved", "assignment.changed", "student.erased", "access.resumed", "staff.capacity",
                             "answer.added", "answer.approved", "answer.changed", "answer.removed")}.get(body.get("kind"))
        if kinds:
            where.append(f"action IN ({','.join('?' * len(kinds))})")
            args += kinds
        if body.get("before"):
            where.append("seq<?")
            args.append(int(body["before"]))
        rows = self.db.all(f"SELECT * FROM log WHERE {' AND '.join(where)} ORDER BY seq DESC LIMIT 40", *args)
        names, labels = self._names(), {d["id"]: d["label"] for d in self.db.all("SELECT id, label FROM devices")}
        students = {}
        for r in rows:
            if r["student_id"] and r["student_id"] not in students:
                students[r["student_id"]] = self.db.value("SELECT name FROM students WHERE id=?", r["student_id"])
        return {"entries": [{"seq": r["seq"], "at": r["at"], "who": names.get(r["staff_id"]) or ("System" if r["action"] != "refused" else "Unknown"), "device": labels.get(r["device_id"]), "ip": r["ip"], "action": r["action"],
                             "student": students.get(r["student_id"]), "detail": json.loads(r["detail"]), "mark": r["mark"][:12]} for r in rows], "total": self.db.value("SELECT COUNT(*) FROM log")}

    def verify(self, me: Person, _: dict) -> dict:
        self.log.seal()
        result = self.log.verify()
        self.log.write("log.checked", **me.who, ok=result["ok"])
        return result

    def break_in(self, me: Person, _: dict) -> dict:
        from .breakin import run_all
        self.log.write("breakin.run", **me.who)
        return {"results": run_all(self.crm)}

    def exposure(self, me: Person, body: dict) -> dict:
        """If a computer is lost or an account misused: exactly who must be told."""
        device, staff = body.get("device"), body.get("staff")
        start, end = int(body.get("from") or now() - DAY), int(body.get("to") or now())
        if not device and not staff:
            raise Refused("BAD_INPUT", "Choose a computer or a person.")
        where, args = ("device_id=?", device) if device else ("staff_id=?", staff)
        opened, listed = set(), set()
        for r in self.db.all(f"SELECT action, student_id, detail FROM log WHERE {where} AND at BETWEEN ? AND ? AND action IN ('student.viewed','list.viewed')", args, start, end):
            if r["action"] == "student.viewed":
                opened.add(r["student_id"])
            else:
                listed.update(json.loads(r["detail"]).get("students", []))
        live = {r[0] for r in self.db.all("SELECT id FROM students WHERE erased_at IS NULL")}
        opened, listed = opened & live, (listed - opened) & live
        self.log.write("exposure.checked", **me.who, device=device, person=staff, opened=len(opened), listed=len(listed))
        minors = self.db.value(f"SELECT COUNT(*) FROM students WHERE adult=0 AND id IN ({','.join(str(i) for i in opened | listed) or '0'})")
        what = self.db.value("SELECT label FROM devices WHERE id=?", device) if device else self.db.value("SELECT name FROM staff WHERE id=?", staff)
        gone = bool(self.db.one("SELECT 1 FROM devices WHERE id=? AND status='removed'", device)) if device else not self.db.value("SELECT active FROM staff WHERE id=?", staff)
        return {"what": what, "gone": gone, "from": start, "to": end, "opened": len(opened), "listed": len(listed), "minors": minors, "report_by": now() + 3 * DAY, "now": now()}

    def reset_demo(self, me: Person, _: dict) -> dict:
        from .seed import seed
        made = seed(self.crm)
        with self._lock:
            self._listed.clear()
            self._totals.clear()
        return made


# (method, path, roles, function name). The door refuses anything that is not on this list.
C, L, M = "counsellor", "lead", "manager"
ALL, LEADERS, MANAGER = (C, L, M), (L, M), (M,)
ROUTES = [
    ("GET", "/api/me", ALL, "me"), ("GET", "/api/today", (C,), "today"),
    ("POST", "/api/students/{sid:int}/open", ALL, "open"), ("POST", "/api/students/{sid:int}/send", (C, L), "send"),
    ("GET", "/api/students/{sid:int}/templates", (C, L), "templates"), ("POST", "/api/students/{sid:int}/draft", (C, L), "draft"),
    ("POST", "/api/students/{sid:int}/questions/{qid:int}", (C, L), "settle"),
    ("GET", "/api/answers", ALL, "answer_book"), ("POST", "/api/answers", ALL, "add_answer"), ("POST", "/api/answers/{aid:int}", LEADERS, "change_answer"),
    ("POST", "/api/students/{sid:int}/note", (C, L), "note"), ("POST", "/api/students/{sid:int}/move", (C, L), "move"),
    ("POST", "/api/students/{sid:int}/plan", (C, L), "plan"), ("POST", "/api/students/{sid:int}/edit", (C, L), "edit"),
    ("POST", "/api/students/{sid:int}/consent", (C, L), "ask_consent"), ("POST", "/api/students/{sid:int}/copy", LEADERS, "send_copy"),
    ("POST", "/api/students/{sid:int}/erase", MANAGER, "erase"), ("POST", "/api/students/{sid:int}/check-chat", (C, L), "chat_check"),
    ("POST", "/api/students/{sid:int}/call", (C, L), "dial"), ("POST", "/api/students/{sid:int}/video", (C, L), "invite"),
    ("POST", "/api/students/{sid:int}/meet", (C, L), "meet"), ("POST", "/api/students/assign", LEADERS, "reassign"),
    ("GET", "/api/calls/{eid:int}", ALL, "call"), ("POST", "/api/calls/{eid:int}/answer", (C, L), "answer"),
    ("POST", "/api/calls/{eid:int}/end", (C, L), "hang_up"), ("POST", "/api/calls/{eid:int}/wrap", (C, L), "wrap"),
    ("POST", "/api/video/{eid:int}/signal", (C, L), "signal"), ("POST", "/api/video/{eid:int}/end", (C, L), "end_video"),
    ("POST", "/api/find", ALL, "find"), ("POST", "/api/visits", ALL, "check_in"), ("GET", "/api/visits", ALL, "desk"),
    ("POST", "/api/pipeline", ALL, "pipeline"), ("GET", "/api/floor", LEADERS, "floor"), ("POST", "/api/staff/{staff_id:int}/duty", ALL, "duty"),
    ("POST", "/api/import", LEADERS, "bring_in"), ("POST", "/api/overview", LEADERS, "overview"),
    ("GET", "/api/people", MANAGER, "people"), ("POST", "/api/people", MANAGER, "add_person"), ("POST", "/api/people/{staff_id:int}", MANAGER, "change_person"),
    ("GET", "/api/programmes", MANAGER, "programmes"), ("POST", "/api/programmes", MANAGER, "save_programme"), ("POST", "/api/programmes/{pid:int}", MANAGER, "save_programme"),
    ("GET", "/api/rules", MANAGER, "rules"), ("POST", "/api/rules", MANAGER, "rules"), ("POST", "/api/staff/{staff_id:int}/capacity", MANAGER, "capacity"),
    ("GET", "/api/security", MANAGER, "security"), ("POST", "/api/security/devices/{device_id}", MANAGER, "decide_device"),
    ("POST", "/api/security/networks", MANAGER, "add_network"), ("DELETE", "/api/security/networks/{network_id:int}", MANAGER, "remove_network"),
    ("POST", "/api/security/alerts/{alert_id:int}/close", MANAGER, "close_alert"), ("POST", "/api/security/staff/{staff_id:int}/resume", MANAGER, "resume"),
    ("POST", "/api/security/backup", MANAGER, "back_up"), ("POST", "/api/security/log", MANAGER, "read_log"), ("POST", "/api/security/verify", MANAGER, "verify"),
    ("POST", "/api/security/break-in", MANAGER, "break_in"), ("POST", "/api/security/exposure", MANAGER, "exposure"),
    ("POST", "/api/demo/reset", MANAGER, "reset_demo"),
]
