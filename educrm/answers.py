"""The answer book, and the questions students are still waiting on.

The programme sheet answers the common questions. For the rest, a counsellor writes the
answer once and a team lead approves it. From then on every draft can use it. A question
that neither covers stays on the student's page until somebody answers it.
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from functools import lru_cache

from .db import Database, now
from .gate import Person, Refused
from .questions import Asked, kinds, matters, read, tidy
from .vault import Vault

SHEET = {"visit", "hostel", "scholarship", "deadline", "eligibility", "fees", "duration"}  # what the programme sheet holds. Documents, loans and placements are for the answer book.
FILLER = {"available", "availability", "option", "options", "facility", "facilities", "possible", "allowed", "provided", "kind", "arrangement"}


@lru_cache(maxsize=2048)
def stem(word: str) -> str:
    """Installments and instalment are the same word here."""
    word = re.sub(r"([a-z])\1", r"\1", word)
    while len(word) > 4 and (end := next((e for e in ("ing", "es", "ed", "s") if word.endswith(e) and len(word) - len(e) >= 3), "")):
        word = word[:-len(end)]
    return word


def stems(text: str) -> frozenset:
    return frozenset(stem(w) for w in matters(tidy(text)))


def asked_in(text: str) -> list[Asked]:
    """The questions in a message. One that the programme sheet says nothing about is left to the answer book."""
    return [q if set(q.lines) <= SHEET else Asked(q.text, (), q.lines[0], tuple(matters(tidy(q.text)))) for q in read(text)]


@dataclass(frozen=True)
class Entry:
    id: int
    programme_id: int | None
    body: str
    hindi: str
    asked: tuple  # for each way of asking it: (its words, the words that set it apart)
    kinds: frozenset
    words: frozenset  # every word the question or the answer deals with

    def fits(self, asked: Asked) -> float:
        """How well this answers the question. 0 means it does not."""
        text = tidy(asked.text)
        need = frozenset(stem(w) for w in matters(text)) - {stem(w) for w in FILLER}
        if not need or not need <= self.words or not kinds(text) <= self.kinds:
            return 0
        return max((len(need & words) / len(need | words) for words, apart in self.asked if apart <= need), default=0)


class Answers:
    def __init__(self, db: Database, vault: Vault):
        self.db, self.vault = db, vault
        self.hide = lambda text: (text, [])  # the gateway puts its own here
        self._entries: list[Entry] | None = None
        self.lock = threading.RLock()

    # ---- the book ----------------------------------------------------------

    def _book(self) -> list[Entry]:
        with self.lock:  # so a list read just before a change cannot be kept after it
            if self._entries is None:
                self._entries = [self._entry(r) for r in self.db.all("SELECT * FROM answers WHERE state='approved'")]
            return self._entries

    @staticmethod
    def _entry(row) -> Entry:
        ways = [row["question"], *json.loads(row["also"])]
        asked = []
        for way in ways:
            words = stems(way) - {stem(w) for w in FILLER}
            found = asked_in(way)
            asked.append((words, frozenset(stem(w) for q in found for w in q.words) & words or words))
        body = stems(row["body"])
        return Entry(row["id"], row["programme_id"], row["body"], row["hindi"], tuple(asked), frozenset().union(*(kinds(tidy(w)) for w in ways)), frozenset().union(body, *(w for w, _ in asked)))

    def find(self, asked: Asked, programme_id: int | None, waiting: bool = False) -> Entry | None:
        """The approved answer that deals with everything in this question. Or one still waiting for approval."""
        entries = [self._entry(r) for r in self.db.all("SELECT * FROM answers WHERE state='waiting'")] if waiting else self._book()
        best = max(((e.fits(asked), e.programme_id is not None, e) for e in entries if e.programme_id in (None, programme_id)), key=lambda x: x[:2], default=(0, 0, None))
        return best[2] if best[0] else None

    def forget(self) -> None:
        with self.lock:
            self._entries = None

    def _clean(self, body: dict) -> dict:
        question, text, hindi = (self.hide(" ".join(str(body.get(k) or "").split()))[0] for k in ("question", "body", "hindi"))
        if len(question) < 4 or len(text) < 2:
            raise Refused("BAD_INPUT", "Write the question and the answer.")
        if len(question) > 200 or max(len(text), len(hindi)) > 600:
            raise Refused("BAD_INPUT", "Keep the question under 200 characters and the answer under 600.")
        if not matters(tidy(question)):
            raise Refused("BAD_INPUT", "Write the question in full, so it can be recognised next time.")
        also = [self.hide(" ".join(str(x).split()))[0][:200] for x in body.get("also", []) if str(x).strip()][:12] if isinstance(body.get("also"), list) else []
        programme = int(body["programme_id"]) if body.get("programme_id") else None
        if programme and not self.db.one("SELECT 1 FROM programmes WHERE id=?", programme):
            raise Refused("BAD_INPUT", "Choose a programme from the list.")
        return {"question": question, "body": text, "hindi": hindi, "also": json.dumps(also, ensure_ascii=False), "programme_id": programme}

    def add(self, body: dict, by: Person) -> dict:
        """A lead's or manager's answer is used at once. A counsellor's waits for one of them."""
        values, t = self._clean(body), now()
        approved = by.role != "counsellor"
        answer = self.db.run("INSERT INTO answers(programme_id,question,also,body,hindi,state,written_by,written_at,approved_by,approved_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                             values["programme_id"], values["question"], values["also"], values["body"], values["hindi"], "approved" if approved else "waiting", by.id, t, by.id if approved else None, t if approved else None)
        self.forget()
        return {"id": answer, "approved": approved}

    def change(self, answer_id: int, body: dict, by: Person) -> str:
        row = self.db.one("SELECT * FROM answers WHERE id=? AND state<>'removed'", answer_id)
        if not row:
            raise Refused("NOT_FOUND", "That answer is no longer in the book.", 404)
        if body.get("remove") is True:
            self.db.run("UPDATE answers SET state='removed' WHERE id=?", answer_id)
            done = "removed"
        else:
            values = self._clean({**dict(row), "also": json.loads(row["also"]), **{k: body[k] for k in ("question", "body", "hindi", "also", "programme_id") if k in body}})
            self.db.run("UPDATE answers SET programme_id=?, question=?, also=?, body=?, hindi=?, state='approved', approved_by=?, approved_at=? WHERE id=?",
                        values["programme_id"], values["question"], values["also"], values["body"], values["hindi"], by.id, now(), answer_id)
            done = "approved" if row["state"] == "waiting" else "changed"
        self.forget()
        return done

    # ---- questions students asked --------------------------------------------

    def note(self, student_id: int, event_id: int, text: str, at: int, programme_id: int | None, answered: bool = False) -> int:
        """Read one message that came in and keep each question in it. Returns how many have no ready answer."""
        left = 0
        for asked in asked_in(text):
            ready = bool(asked.lines or self.find(asked, programme_id))
            left += not ready
            self.db.run("INSERT INTO questions(student_id,event_id,at,about,state,had_answer,sealed) VALUES(?,?,?,?,?,?,?)", student_id, event_id, at,
                        (asked.lines or (asked.near or "other",))[0], "done" if answered else "ready" if ready else "open", int(ready), self.vault.seal(asked.text[:400], f"question:{student_id}"))
        return left

    def waiting(self, student_id: int) -> list[dict]:
        """What this student still wants to know, oldest first, each with its answer if there is one."""
        programme = self.db.value("SELECT programme_id FROM students WHERE id=?", student_id)
        rows = self.db.all("SELECT * FROM (SELECT * FROM questions WHERE student_id=? AND state<>'done' ORDER BY at DESC, id DESC LIMIT 12) ORDER BY at, id", student_id)
        return [self.with_answer(r, programme) for r in rows]

    def with_answer(self, row, programme_id: int | None) -> dict:
        """One stored question, read again, with the approved answer that fits it now."""
        text = self.vault.open(row["sealed"], f"question:{row['student_id']}")
        asked = next(iter(asked_in(text)), None) or Asked(text)
        return {"id": row["id"], "student_id": row["student_id"], "at": row["at"], "text": text, "asked": asked, "entry": None if asked.lines else self.find(asked, programme_id)}

    def replied(self, student_id: int, text: str | None = None) -> None:
        """The office has answered, in writing or, with no text, by talking to the student.

        Questions with a ready answer are done. One without stays until a reply deals with it
        or the counsellor ticks it off, because "I will check" answers nothing.
        """
        if text == "":
            return
        programme = self.db.value("SELECT programme_id FROM students WHERE id=?", student_id)
        for q in self.waiting(student_id):
            if q["entry"] and text and (q["entry"].body in text or q["entry"].hindi and q["entry"].hindi in text):
                self.db.run("UPDATE answers SET used=used+1 WHERE id=?", q["entry"].id)
            if q["entry"] or q["asked"].lines and programme or text and mentions(text, q["asked"]):
                self.db.run("UPDATE questions SET state='done' WHERE id=?", q["id"])

    def settle(self, student_id: int, question_id: int) -> None:
        self.db.run("UPDATE questions SET state='done' WHERE id=? AND student_id=?", question_id, student_id)

    def catch_up(self) -> None:
        """Read the messages that came in before EduCRM kept questions. Runs once for each set of data."""
        if self.db.setting("questions_read"):
            return
        last = {r[0]: (r[1], r[2]) for r in self.db.all(
            "SELECT student_id, MAX(at), MAX(id) FROM events WHERE (direction='out' AND kind='message' AND status<>'failed') OR (kind IN ('call','video') AND status='done') GROUP BY student_id")}
        programme = {r[0]: r[1] for r in self.db.all("SELECT id, programme_id FROM students WHERE erased_at IS NULL")}
        with self.db.writing():
            for r in self.db.all("SELECT id, student_id, at, sealed FROM events WHERE direction='in' AND sealed IS NOT NULL AND kind IN ('message','enquiry') ORDER BY at, id"):
                if r["student_id"] in programme:
                    text = self.vault.open(r["sealed"], f"event:{r['student_id']}")
                    self.note(r["student_id"], r["id"], text, r["at"], programme[r["student_id"]], answered=(r["at"], r["id"]) <= last.get(r["student_id"], (0, 0)))
            self.db.set_setting("questions_read", "1")


def mentions(reply: str, asked: Asked) -> bool:
    """Does this reply deal with the question? Quoting the question back does not count."""
    text = reply.replace(asked.text, " ").replace(asked.text.rstrip("?"), " ")
    said = {stem(w) for w in tidy(text).split()}
    return bool(asked.words) and any(stem(w) in said for w in asked.words)
