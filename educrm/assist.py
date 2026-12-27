"""Help for the counsellor: what to do next, a short summary, and a first draft.

Everything here runs on the office server. Drafts are built from the programme sheet
and the approved answer book, so a fee or deadline is never invented. A question that
neither answers is pointed out, never passed over. If an Ollama model is installed on
this server, it rewords the draft. No cloud model is ever called, because that would
send student conversations out of the office.
"""
from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime

from . import spotting
from .answers import Answers, mentions
from .config import Settings
from .db import Database, now
from .gate import MINUTE
from .leads import SOURCES, Leads
from .vault import Vault

DAY = 24 * 60 * MINUTE

ENGLISH = {
    "fees": "The {programme} fee is {fee} a year for {duration}.",
    "hostel": "Hostel is optional and costs {hostel} a year, meals included.",
    "scholarship": "On scholarships: {scholarship}.",
    "deadline": "The last date to apply is {deadline}. Classes start on {starts}.",
    "eligibility": "For {programme} you need: {eligibility}.",
    "documents": "Please keep your mark sheets, photo ID and a passport photo ready. You can upload them with the application.",
    "visit": "You are welcome to visit. Which day suits you? I will meet you at the front desk.",
    "placements": "I will send you the latest placement report for {programme} today.",
    "loan": "Our partner banks can help with an education loan. I can send you the list of papers they ask for.",
    "duration": "The {programme} takes {duration}.",
}
HINDI = {  # no line shows whether the counsellor is a man or a woman
    "fees": "{programme} की फीस {fee} प्रति वर्ष है।",
    "hostel": "हॉस्टल लेना ज़रूरी नहीं है। इसका खर्च भोजन सहित {hostel} प्रति वर्ष है।",
    "scholarship": "छात्रवृत्ति की पूरी जानकारी आपको अभी भेज रहे हैं।",
    "deadline": "आवेदन की अंतिम तिथि {deadline} है।",
    "eligibility": "योग्यता की पूरी जानकारी आपको अभी भेज रहे हैं।",
    "documents": "कृपया अपनी मार्कशीट, फोटो पहचान पत्र और एक फोटो तैयार रखें।",
    "visit": "आप कैंपस ज़रूर आइए। आपको कौन सा दिन ठीक रहेगा?",
    "placements": "{programme} की प्लेसमेंट रिपोर्ट आपको आज ही भेज देंगे।",
    "loan": "हमारे सहयोगी बैंक शिक्षा ऋण में मदद करते हैं। बैंकों की सूची आपको भेज रहे हैं।",
    "duration": "{programme} की अवधि {years} साल है।",
}


THROUGH = {"website": "the college website", "webchat": "web chat", "whatsapp": "WhatsApp", "sms": "SMS", "call": "a phone call", "email": "email",
           "walkin": "a walk-in", "fair": "an education fair", "import": "an imported list"}
ABOUT = {"fees": "fees", "hostel": "the hostel", "scholarship": "scholarships", "deadline": "the last date", "eligibility": "eligibility",
         "documents": "documents", "visit": "a campus visit", "placements": "placements", "loan": "a loan", "duration": "the length of the course"}
HINDI_LETTERS = re.compile(r"[\u0900-\u097f]")


def ago(ms: int) -> str:
    minutes = max(ms // MINUTE, 0)
    for size, word in ((1440, "day"), (60, "hour"), (1, "minute")):
        if minutes >= size:
            n = minutes // size
            return f"{n} {word}{'s' if n != 1 else ''}"
    return "less than a minute"


def timed(do: str, at: int, sentence: str, **more) -> dict:
    """A step that says how long ago something was. With `at`, an open screen keeps `ago` true as the minutes pass."""
    words = ago(now() - at)
    return {"do": do, "text": sentence.replace("{ago}", words, 1), "at": at, "ago": words, **more}


class Assist:
    def __init__(self, db: Database, vault: Vault, leads: Leads, gateway, settings: Settings):
        self.db, self.vault, self.leads, self.gateway, self.settings = db, vault, leads, gateway, settings
        self.answers: Answers = gateway.answers

    def _last_said(self, student_id: int) -> str:
        row = self.db.one("SELECT sealed FROM events WHERE student_id=? AND direction='in' AND sealed IS NOT NULL AND kind IN ('message','enquiry') ORDER BY at DESC, id DESC LIMIT 1", student_id)
        return self.vault.open(row["sealed"], f"event:{student_id}") if row else ""

    # ---- the one next step -------------------------------------------------

    def next_step(self, s) -> dict:
        """The single most useful thing to do for this student, and why."""
        t, rule = now(), self.leads.contact_rule(s["id"])
        if s["erased_at"]:
            return {"do": "none", "text": "This student's details were erased at their request."}
        if s["at_desk_since"]:
            return timed("meet", s["at_desk_since"], "At the front desk now. Waiting {ago}.")
        if not rule["open"]:
            can_ask = rule["code"] == "parent" and not rule.get("asked") and not rule.get("refused")
            return {"do": "ask" if can_ask else "none", "text": rule["why"]}
        if s["stage"] in ("enrolled", "closed") and not s["waiting_since"]:
            return {"do": "none", "text": "Enrolled. Nothing left to do." if s["stage"] == "enrolled" else f"Not joining: {s['closed_why'] or 'no reason given'}."}
        if s["waiting_since"]:
            last = self.db.one("SELECT channel, kind FROM events WHERE student_id=? AND direction='in' AND channel<>'crm' ORDER BY at DESC, id DESC LIMIT 1", s["id"])
            if last and last["kind"] == "call":
                return timed("call", s["waiting_since"], "Call back. They rang {ago} ago and nobody answered.")
            if s["stage"] == "new" and not s["first_reply_at"]:
                return timed("call", s["waiting_since"], "Make the first call. They enquired {ago} ago.")
            channel = last["channel"] if last else "whatsapp"
            return timed("reply", s["waiting_since"], f"Reply on {SOURCES.get(channel, channel)}. They have waited {{ago}}.", channel=channel)
        left = self.db.one("SELECT * FROM questions WHERE student_id=? AND state='open' ORDER BY at, id LIMIT 1", s["id"])
        if left:
            asked = self.vault.open(left["sealed"], f"question:{s['id']}")
            short = asked if len(asked) <= 90 else asked[:88].rstrip() + "\u2026"
            return {"do": "answer", "text": f"Still to answer: \u201c{short}\u201d"}
        if s["next_at"]:
            note = f": {s['next_note']}" if s["next_note"] else ""
            if s["next_at"] < t:
                return timed("call", s["next_at"], f"Follow-up was due {{ago}} ago{note}.")
            due = datetime.fromtimestamp(s["next_at"] / 1000)
            if due.date() == datetime.now().date():
                clock = f"{due:%I:%M %p}".lstrip("0").lower()
                return {"do": "call", "text": f"Follow-up is due today at {clock}{note}."}
            return {"do": "none", "text": f"Next follow-up is in {ago(s['next_at'] - t)}{note}."}
        return {"do": "plan", "text": "Nothing is planned. Choose the next follow-up."}

    # ---- a short summary for handovers -------------------------------------

    def summary(self, s) -> str:
        programme = self.db.value("SELECT name FROM programmes WHERE id=?", s["programme_id"]) or "a programme"
        parts = [f"Asked about {programme} through {THROUGH.get(s['source'], s['source'])} {ago(now() - s['created_at'])} ago."]
        asked = [ABOUT[r["about"]] for r in self.db.all("SELECT about, MAX(at) AS last FROM questions WHERE student_id=? GROUP BY about ORDER BY last DESC", s["id"]) if r["about"] in ABOUT]
        if asked:
            parts.append(f"Has asked about {_join(asked[:4])}.")
        calls = self.db.all("SELECT meta, at FROM events WHERE student_id=? AND kind IN ('call','video') AND status='done' ORDER BY at DESC", s["id"])
        if calls:
            outcome = json.loads(calls[0]["meta"]).get("outcome")
            times = "once" if len(calls) == 1 else "twice" if len(calls) == 2 else f"{len(calls)} times"
            parts.append(f"Spoke {times}, last {ago(now() - calls[0]['at'])} ago" + (f": {outcome.lower()}." if outcome else "."))
        if s["next_note"]:
            parts.append(f"Next: {s['next_note'].rstrip('.')}.")
        return " ".join(parts)

    # ---- a first draft -----------------------------------------------------

    def draft(self, student_id: int, staff) -> dict:
        """A reply to everything still open, and a list of the questions it does not cover."""
        s = self.db.one("SELECT * FROM students WHERE id=?", student_id)
        values = self.gateway._values(student_id, staff)
        waiting = self.answers.waiting(student_id)
        hindi = bool(HINDI_LETTERS.search(waiting[-1]["text"] if waiting else self._last_said(student_id)))
        lines, topics, covered, missed, book = [], [], [], [], False
        for q in waiting:
            if q["asked"].lines:
                topics += [t for t in q["asked"].lines if t not in topics]
            elif q["entry"]:
                book, answer = True, q["entry"].hindi if hindi and q["entry"].hindi else q["entry"].body
                topics += [answer] if answer not in topics else []
            else:
                missed.append(q)
                continue
            covered.append(q["text"])
        close = "क्या आज आपसे फ़ोन पर बात हो सकती है?" if hindi else {"applied": "Is anything holding up your application?", "offer": "Would you like help with the fee payment?"}.get(s["stage"], "Shall I call you today to go through it?")
        out = {"topics": [t for t in topics if t in ENGLISH], "missed": [self.shown(q, values) for q in missed], "close": close}  # an added line goes before the closing question
        if "programme" not in values:
            text = (f"Hi {values['name']}, thank you for writing to {values['institute']}. Which programme are you interested in? "
                    f"I can then send you the fee, dates and eligibility.\n{values['counsellor']}")
            return {"text": text, "from": "programme sheet", **out}
        lines = [self.line(t, values, hindi) if t in ENGLISH else t for t in topics]
        if hindi:
            body = " ".join(lines) or (f"{self._quoted(missed, True)} इसकी सही जानकारी लेकर आपको {'आज ही' if _today() else 'कल'} बता देंगे।" if missed else
                                       f"{values['programme']} में रुचि दिखाने के लिए धन्यवाद। आप सबसे पहले क्या जानना चाहेंगे?")
            text = f"नमस्ते {values['name']}। {body}{'' if missed and not lines else ' ' + close}\n{values['counsellor']}"
        else:
            body = " ".join(lines) or (f"{self._quoted(missed)} I will check and tell you {'today' if _today() else 'tomorrow'}." if missed else
                                       f"Thank you for your interest in {values['programme']}. What would you like to know first?")
            text = f"Hi {values['name']}. {body}{' ' + close if lines else ''}\n{values['counsellor']}"
        reworded = self._reword(text, " ".join(covered), hindi, missed) if self.settings.ollama_model and lines else None
        sources = " and ".join(name for name, used in (("programme sheet", out["topics"] or not lines), ("answer book", book)) if used)
        return {"text": reworded or text, "from": f"{self.settings.ollama_model} on this server" if reworded else sources, **out}

    @staticmethod
    def line(topic: str, values: dict, hindi: bool = False) -> str:
        """One line of the programme sheet, filled in for this student's programme."""
        years = re.match(r"\d+", values["duration"])
        return (HINDI if hindi else ENGLISH)[topic].format(**values, years=years.group() if years else values["duration"])

    @staticmethod
    def _quoted(missed: list[dict], hindi: bool = False) -> str:
        said = [f"\u201c{q['text']}\u201d" for q in missed[:3]]
        return f"आपने पूछा: {' '.join(said)}" if hindi else f"You asked: {_join(said)}"

    def shown(self, q: dict, values: dict) -> dict:
        """What the reply box needs to know about a question that no ready answer covers."""
        near = q["asked"].near if "programme" in values else None
        hindi = bool(HINDI_LETTERS.search(q["text"]))
        return {"id": q["id"], "at": q["at"], "text": q["text"], "words": [w for w in q["asked"].words if len(w) > 1], "near": ABOUT.get(near), "line": self.line(near, values, hindi) if near else None}

    def open_questions(self, student_id: int, staff) -> list[dict]:
        """Questions that neither the programme sheet nor the answer book covers, for the student's page."""
        if not self.db.one("SELECT 1 FROM questions WHERE student_id=? AND state='open' LIMIT 1", student_id):
            return []
        values = self.gateway._values(student_id, staff)
        return [self.shown(q, values) for q in self.answers.waiting(student_id) if not q["asked"].lines and not q["entry"]]

    def _reword(self, draft: str, question: str, hindi: bool, missed: list[dict]) -> str | None:
        """Let a local model polish the wording. Reject it if it changes a fact, or answers a question nobody has answered."""
        prompt = (f"Reword this reply from a college admissions counsellor so it sounds warm and natural. Keep every number, date and name exactly. "
                  f"Add no new facts. At most 60 words. Write in {'Hindi' if hindi else 'English'}. Return only the reply.\n\nStudent asked: {question}\n\nReply: {draft}")
        body = json.dumps({"model": self.settings.ollama_model, "prompt": prompt, "stream": False, "options": {"temperature": 0.3}}).encode()
        try:
            request = urllib.request.Request(f"{self.settings.ollama_url}/api/generate", data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=20) as reply:
                text = json.loads(reply.read()).get("response", "").strip().strip('"')
        except (OSError, ValueError):
            return None
        if not text or len(text) > 900 or _numbers(text) != _numbers(draft) or any(mentions(text, q["asked"]) and not mentions(draft, q["asked"]) for q in missed):
            return None
        return spotting.hide_contacts(text)[0]


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d[\d,]*", text))


def _today() -> bool:
    """Before 4 pm there is still time to find out today."""
    return datetime.now().hour < 16


def _join(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"
