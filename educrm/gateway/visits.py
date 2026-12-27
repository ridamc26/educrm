"""Web chat, website enquiries and walk-ins: the channels the institute owns itself."""
from __future__ import annotations

import json
import secrets
from datetime import datetime

from ..contacts import normalise_email, normalise_phone
from ..db import now
from ..gate import MINUTE, Person, Refused
from .core import token_hash
from .messages import Incoming
from .video import Video


class Gateway(Video):
    """The complete gateway: messages, calls, video, chat, website and front desk."""

    # ---- details typed by a visitor ---------------------------------------

    def _details(self, form: dict) -> dict:
        phone, email = normalise_phone(form.get("phone", "")), normalise_email(form.get("email", ""))
        if form.get("phone") and not phone:
            raise Refused("BAD_INPUT", "Check the mobile number. It should have 10 digits.", field="phone")
        if form.get("email") and not email:
            raise Refused("BAD_INPUT", "Check the email address.", field="email")
        if not phone and not email:
            raise Refused("BAD_INPUT", "Enter a mobile number so we can reply.", field="phone")
        if not str(form.get("name", "")).strip():
            raise Refused("BAD_INPUT", "Enter your name.", field="name")
        adult = form.get("adult")
        parent = normalise_phone(form.get("parent_phone", ""))
        if adult is False and not parent:
            raise Refused("BAD_INPUT", "Enter a parent's mobile number. We ask them before we contact you.", field="parent_phone")
        if adult is False and parent == phone:
            raise Refused("BAD_INPUT", "Enter a parent's number that is different from yours.", field="parent_phone")
        programme = form.get("programme_id")
        if programme and not self.db.one("SELECT 1 FROM programmes WHERE id=?", programme):
            raise Refused("BAD_INPUT", "Choose a programme from the list.", field="programme_id")
        return {"name": str(form["name"]), "phone": phone, "email": email, "city": str(form.get("city", "")), "programme_id": programme or None,
                "language": str(form.get("language", "English")), "adult": adult if isinstance(adult, bool) else None,
                "guardian": str(form.get("parent_name", "")), "guardian_phone": parent if adult is False else None, "consent": bool(form.get("consent"))}

    def _arrived(self, student_id: int, created: bool, details: dict) -> None:
        """Assign after the first event, and ask a parent straight away for a minor."""
        if self.outside and details["phone"]:
            name = " ".join(details["name"].split())[:60]
            self.outside.meet(details["phone"], name, "Wrote to the college just now")
            if details["guardian_phone"]:
                self.outside.meet(details["guardian_phone"], " ".join(details["guardian"].split())[:60] or f"{name}'s parent", f"{name}'s parent")
        if not self.db.value("SELECT owner_id FROM students WHERE id=?", student_id):
            self.leads.assign(student_id)
        elif not created:  # a new student was given out, and their counsellor told, when the question came in
            self.leads.notify(student_id, "student", why="message")
        rule = self.leads.contact_rule(student_id)
        if rule.get("code") == "parent" and not rule["asked"] and not rule["refused"] and details.get("guardian_phone"):
            self.ask_consent(student_id)

    # ---- website form ------------------------------------------------------

    def enquire(self, form: dict) -> dict:
        details = self._details(form)
        student_id, created = self.leads.capture(source="website", assign=False, **details)
        programme = self.db.value("SELECT name FROM programmes WHERE id=?", details["programme_id"])
        self.receive(Incoming("website", "form", secrets.token_hex(12), str(form.get("message", ""))[:1000],
                              meta={"about": programme} if programme else {}), student_id=student_id, kind="enquiry", quiet=True)
        self._arrived(student_id, created, details)
        return {"ok": True, "parent": details["adult"] is False, **self._given_to(student_id)}  # the same answer for new and known students

    def _given_to(self, student_id: int) -> dict:
        """In the demo only: whose screen to look at."""
        name = self.settings.demo and self.db.value("SELECT p.name FROM students s JOIN staff p ON p.id=s.owner_id WHERE s.id=?", student_id)
        return {"given_to": name} if name else {}

    # ---- web chat ----------------------------------------------------------

    def chat_start(self, form: dict) -> dict:
        details = self._details(form)
        student_id, created = self.leads.capture(source="webchat", assign=False, **details)
        token = self._new_link("chat", student_id, 24)
        programme = self.db.value("SELECT name FROM programmes WHERE id=?", details["programme_id"])
        self.leads.add_event(student_id, "webchat", "in", "enquiry", meta={"chat": token_hash(token)[:10], **({"about": programme} if programme else {})})
        if not created:  # anyone can type someone else's number, so say it is unproven
            self.db.run("UPDATE links SET code_hash='unproven' WHERE token_hash=?", token_hash(token))
        self._arrived(student_id, created, details)
        return {"token": token, "name": details["name"].split()[0], "wait_for_parent": details["adult"] is False, **self._given_to(student_id)}  # says nothing about what we already know

    def chat_topic(self, token: str) -> str:
        return f"chat:{self._link(token, 'chat')['student_id']}"

    def chat_say(self, token: str, text: str) -> None:
        link = self._link(token, "chat")
        if not text.strip():
            return
        if link["code_hash"] and link["code_hash"] == token_hash(text.strip()) and not link["checked_at"]:
            self.db.run("UPDATE links SET checked_at=?, code_hash=NULL WHERE token_hash=?", now(), link["token_hash"])
            self.leads.add_event(link["student_id"], "webchat", "in", "checked", meta={"chat": link["token_hash"][:10]})
            self.log.write("chat.checked", student_id=link["student_id"])
            self.bus.send(f"chat:{link['student_id']}", "message")
            self.leads.notify(link["student_id"], "student", why="message")
            return
        meta = {"chat": link["token_hash"][:10]}
        if link["code_hash"] and not link["checked_at"]:
            meta["unproven"] = True
        self.receive(Incoming("webchat", "chat", secrets.token_hex(12), text[:2000], meta=meta), student_id=link["student_id"])
        self.bus.send(f"chat:{link['student_id']}", "message")

    def chat_history(self, token: str) -> dict:
        """Only what was said in this chat. Nothing else about the student."""
        link = self._link(token, "chat")
        rows = self.db.all("SELECT * FROM events WHERE student_id=? AND channel='webchat' AND kind IN ('message','checked') AND at>=? ORDER BY at, id",
                           link["student_id"], link["ends_at"] - 24 * 60 * MINUTE)
        said = []
        for r in rows:
            chat = json.loads(r["meta"]).get("chat")
            if chat != link["token_hash"][:10]:
                continue  # another chat with the same student, which may be somebody else
            said.append({"id": r["id"], "at": r["at"], "mine": r["direction"] == "in", "kind": r["kind"],
                         "text": self.vault.open(r["sealed"], f"event:{r['student_id']}") if r["sealed"] else "",
                         "by": (self.db.value("SELECT name FROM staff WHERE id=?", r["staff_id"]) or "").split(" ")[0]})
        return {"said": said, "needs_code": bool(link["code_hash"] and link["code_hash"] != "unproven" and not link["checked_at"])}

    def chat_link(self, student_id: int):
        """The visitor's current chat, if they still have it open. One that was confirmed with a code comes before any other."""
        row = self.db.one("SELECT * FROM links WHERE student_id=? AND kind='chat' AND ends_at>? ORDER BY checked_at IS NOT NULL DESC, ends_at DESC, rowid DESC LIMIT 1", student_id, now())
        return row if row and self.bus.online(f"chat:{student_id}") else None

    def chat_open(self, student_id: int) -> bool:
        return self.chat_link(student_id) is not None

    def _deliver_chat(self, student_id: int, text: str, staff: Person) -> int:
        link = self.chat_link(student_id)
        if not link:
            raise Refused("OFFLINE", "The student has left the chat. Reply by another channel.", 409)
        event_id = self.leads.add_event(student_id, "webchat", "out", "message", text, meta={"chat": link["token_hash"][:10]}, status="delivered", staff_id=staff.id, provider="chat")
        self.log.write("message.sent", **staff.who, student_id=student_id, channel="webchat")
        self.answered(student_id, staff, said=text)
        self.bus.send(f"chat:{student_id}", "message")
        self.leads.notify(student_id, "student", why="sent")
        return event_id

    def chat_check(self, student_id: int, staff: Person) -> None:
        """Text a code to the number on file. Only its owner can type it into the chat."""
        self.parent_first(student_id)
        link = self.chat_link(student_id)
        if not link:
            raise Refused("OFFLINE", "The student has left the chat.", 409)
        code = f"{secrets.randbelow(9000) + 1000}"
        self._deliver(student_id, "sms", f"{code} is your code for the chat with {self.settings.institute}. Do not share it.", staff=staff, system=True, hidden_link=code, strict=True,
                      template={"title": "Chat code", "name": "chat_code", "language": "en", "values": [code]})
        self.db.run("UPDATE links SET code_hash=?, checked_at=NULL WHERE token_hash=?", token_hash(code), link["token_hash"])
        self.bus.send(f"chat:{student_id}", "message")

    # ---- front desk ----------------------------------------------------------

    def check_in(self, form: dict, staff: Person) -> dict:
        """A student is standing at the front desk."""
        details = self._details(form)
        details["consent"] = False
        student_id, created = self.leads.capture(source="walkin", assign=False, **details)
        start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        number = self.db.value("SELECT COUNT(*) FROM events WHERE channel='walkin' AND at>=?", int(start.timestamp() * 1000)) + 1
        self.receive(Incoming("walkin", "desk", secrets.token_hex(12), str(form.get("reason", ""))[:300], meta={"number": number}),
                     student_id=student_id, kind="visit", quiet=True)
        self.db.run("UPDATE students SET at_desk_since=? WHERE id=?", now(), student_id)
        self.log.write("visit.checked_in", **staff.who, student_id=student_id)
        self._arrived(student_id, created, details)
        s = self.db.one("SELECT s.*, p.name AS owner, g.name AS programme FROM students s LEFT JOIN staff p ON p.id=s.owner_id LEFT JOIN programmes g ON g.id=s.programme_id WHERE s.id=?", student_id)
        return {"id": student_id, "number": number, "created": created, "name": s["name"], "owner": s["owner"], "programme": s["programme"], "why": s["assigned_why"],
                "contacts": [json.loads(c["shown"]) for c in self.db.all("SELECT shown FROM contacts WHERE student_id=? AND label='own'", student_id)]}

    def meet(self, student_id: int, staff: Person) -> None:
        """The counsellor has come to the desk."""
        since = self.db.value("SELECT at_desk_since FROM students WHERE id=?", student_id)
        if not since:
            return
        row = self.db.one("SELECT id, meta FROM events WHERE student_id=? AND channel='walkin' ORDER BY id DESC LIMIT 1", student_id)
        self.db.run("UPDATE events SET meta=?, staff_id=? WHERE id=?", json.dumps({**json.loads(row["meta"]), "waited": round((now() - since) / 1000)}), staff.id, row["id"])
        self.db.run("UPDATE students SET at_desk_since=NULL WHERE id=?", student_id)
        self.log.write("visit.met", **staff.who, student_id=student_id)
        self.answered(student_id, staff)
        self.leads.notify(student_id)

    def tick(self) -> None:
        self.tick_calls()
        self.tick_video()
