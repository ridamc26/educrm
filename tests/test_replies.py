"""Reading questions, drafting replies, the answer book, and missed calls."""
import re
import time
import unittest
from pathlib import Path

from educrm import questions
from educrm.answers import SHEET, asked_in, mentions, stem
from educrm.assist import ENGLISH, HINDI
from educrm.gateway.calls import RING_SECONDS, SORRY
from educrm.gateway.messages import Incoming

from .helpers import OfficeTest

PHONE = "+915555512345"


class ReadingTests(unittest.TestCase):
    def test_a_labelled_set_of_messages_is_read_as_a_person_would(self):
        """775 invented messages in English, Hindi and Hinglish. No question may be passed over or answered with the wrong line."""
        wrong, total = [], 0
        for line in (Path(__file__).parent / "questions.txt").read_text(encoding="utf-8").splitlines():
            if line.startswith("#") or "=>" not in line:
                continue
            message, want = (part.strip() for part in line.split("=>"))
            want, got, total = [w.strip() for w in want.split(",")] if want else [], questions.read(message), total + 1
            same = len(want) == len(got) and all(
                "+".join(asked.lines) == w if not w.startswith("?") else not asked.lines and (w == "?" or set(w[1:].split("/")) & set(asked.words)) for w, asked in zip(want, got))
            if not same:
                wrong.append((message, want, [asked.lines or asked.words for asked in got]))
        self.assertGreater(total, 700)
        self.assertEqual(wrong, [])

    def test_every_line_answers_its_own_subject_and_nothing_else(self):
        self.assertEqual((set(ENGLISH), set(HINDI)), (SHEET, SHEET))
        self.assertEqual(set(questions.LINES) - SHEET, {"documents", "loan", "placements"})  # these need an approved answer
        for subject in ("hostel", "fees", "scholarship", "placements", "loan"):
            asked, = questions.read(f"Is there a jacuzzi with the {subject}?")
            self.assertEqual((asked.lines, "jacuzzi" in asked.words), ((), True), subject)

    def test_hostile_messages_are_read_quickly(self):
        for text in ("when ", "fees ", "fees, ", "fee,and ", "a, ", ", ", "admission form ", "is ", "?", "and ", "what is the fee and ", "0 ", "क्या ", "x" * 60 + " ", "x"):
            started = time.perf_counter()
            found = questions.read((text * 4000)[:3999] + "?")
            self.assertLess(time.perf_counter() - started, 1.5, text)
            self.assertLessEqual(len(found), questions.MOST)

    def test_a_question_at_the_end_of_a_long_letter_is_found(self):
        letter = "Dear sir, " + "my son has finished school and we are looking for a good course for him " * 12 + ". Is there wifi in the hostel? " + "We live in Patna. " * 40 + "What is the fee for BCA?"
        self.assertEqual([asked.text for asked in questions.read(letter)], ["Is there wifi in the hostel?", "What is the fee for BCA?"])

    def test_a_reply_that_only_quotes_the_question_does_not_answer_it(self):
        asked, = questions.read("Is there wifi in the hostel?")
        self.assertEqual((asked.words, asked.near), (("wifi",), "hostel"))
        self.assertFalse(mentions("You asked: \u201cIs there wifi in the hostel?\u201d I will check.", asked))
        self.assertTrue(mentions("Yes, every room has WiFi.", asked))
        self.assertEqual(stem("installments"), stem("instalment"))


class DraftTests(OfficeTest):
    def ask(self, *texts, **kw):
        sid = self.student(**kw)
        for text in texts:
            self.say(text)
        return sid

    def say(self, text):
        self.ref = getattr(self, "ref", 0) + 1
        self.gw.receive(Incoming("whatsapp", "outside", f"m{self.ref}", phone=PHONE, text=text))

    def open(self, sid):
        return [q["text"] for q in self.s.assist.open_questions(sid, self.priya)]

    def test_a_draft_points_out_the_question_it_does_not_cover(self):
        sid = self.ask("Is hostel compulsory? And is there wifi in the hostel?")
        draft = self.s.assist.draft(sid, self.priya)
        self.assertIn("Hostel is optional", draft["text"])
        self.assertNotIn("wifi", draft["text"].lower())
        self.assertEqual([(m["text"], m["words"], m["near"]) for m in draft["missed"]], [("Is there wifi in the hostel?", ["wifi"], "the hostel")])

    def test_when_nothing_is_covered_the_draft_says_we_will_check(self):
        sid = self.ask("Is there a gym?")
        draft = self.s.assist.draft(sid, self.priya)
        self.assertRegex(draft["text"], r"You asked: \u201cIs there a gym\?\u201d I will check and tell you (today|tomorrow)\.")
        self.gw.send(sid, "whatsapp", draft["text"], self.priya)
        self.assertEqual(self.open(sid), ["Is there a gym?"])  # a promise is not an answer
        step = self.s.assist.next_step(self.row(sid))
        self.assertEqual((step["do"], "Is there a gym?" in step["text"]), ("answer", True))
        self.gw.send(sid, "whatsapp", "Yes, there is a gym beside the hostel.", self.priya)
        self.assertEqual(self.open(sid), [])

    def test_a_question_stays_open_until_it_is_answered(self):
        sid = self.ask("What is the fee? Is there a gym?")
        self.gw.send(sid, "whatsapp", self.s.assist.draft(sid, self.priya)["text"], self.priya)
        self.say("Thank you ma'am")
        self.assertEqual(self.open(sid), ["Is there a gym?"])
        self.assertEqual(self.s.assist.draft(sid, self.priya)["topics"], [])  # the fee is not repeated
        question = self.s.assist.open_questions(sid, self.priya)[0]["id"]
        self.s.answers.settle(sid, question)
        self.assertEqual(self.open(sid), [])

    def test_only_approved_words_answer_what_the_sheet_does_not_hold(self):
        for text, near in (("Which documents do I need?", "documents"), ("Can I get an education loan?", "a loan"), ("What is the average package?", "placements"), ("Will I get my money back?", "fees"), ("Where is the hostel?", "the hostel")):
            sid = self.ask(text, name=f"Asks {near}")
            draft = self.s.assist.draft(sid, self.priya)
            self.assertEqual([(m["text"], m["near"]) for m in draft["missed"]], [(text, near)])
            self.assertIn("I will check", draft["text"])
            self.gw.db.run("DELETE FROM contacts WHERE student_id=?", sid)  # the next one writes from the same number
        self.s.answers.add({"question": "Can I get an education loan?", "body": "Yes, our partner banks can help."}, self.kavita)
        sid = self.ask("Can I get an education loan?", name="Asks again")
        self.assertIn("our partner banks can help", self.s.assist.draft(sid, self.priya)["text"])

    def test_a_question_waits_for_the_programme(self):
        sid = self.ask("What is the fee?", programme_id=None)
        draft = self.s.assist.draft(sid, self.priya)
        self.assertIn("Which programme", draft["text"])
        self.gw.send(sid, "whatsapp", draft["text"], self.priya)
        self.leads.set_programme(sid, 1)
        self.assertIn("\u20b96,20,000", self.s.assist.draft(sid, self.priya)["text"])  # asked before we knew the programme

    def test_an_approved_answer_is_used_by_every_draft(self):
        sid = self.ask("Hostel me wifi hai kya?")
        out = self.s.answers.add({"question": "Is there wifi in the hostel?", "body": "Yes, every hostel room has wifi."}, self.priya)
        self.assertEqual((out["approved"], len(self.s.assist.draft(sid, self.priya)["missed"])), (False, 1))  # a counsellor's answer waits
        self.s.answers.change(out["id"], {}, self.kavita)
        draft = self.s.assist.draft(sid, self.priya)
        self.assertIn("Yes, every hostel room has wifi.", draft["text"])
        self.assertEqual((draft["missed"], draft["from"]), ([], "answer book"))
        self.gw.send(sid, "whatsapp", draft["text"], self.priya)
        self.assertEqual(self.db.value("SELECT used FROM answers WHERE id=?", out["id"]), 1)
        for text in ("How fast is the wifi?", "Is there wifi in the canteen?", "Is there a hostel?"):
            self.assertIsNone(self.s.answers.find(questions.read(text)[0], 1), text)

    def test_an_answer_for_one_programme_stays_there(self):
        self.s.answers.add({"question": "Is there an internship?", "body": "Yes, eight weeks after the first year.", "programme_id": 1}, self.kavita)
        asked = questions.read("Is there an internship?")[0]
        self.assertIsNotNone(self.s.answers.find(asked, 1))
        self.assertIsNone(self.s.answers.find(asked, 2))

    def test_the_book_keeps_contacts_out_and_checks_what_is_written(self):
        out = self.s.answers.add({"question": "Who runs the gym?", "body": "Mr Rao, call 98765 43210 for a card."}, self.kavita)
        self.assertNotIn("43210", self.db.value("SELECT body FROM answers WHERE id=?", out["id"]))
        for bad in ({"question": "Is it?", "body": "Yes."}, {"question": "Is there a gym?", "body": ""}, {"question": "Is there a gym?", "body": "x" * 700}, {"question": "Is there a gym?", "body": "Yes.", "programme_id": 99}):
            self.refused("BAD_INPUT", self.s.answers.add, bad, self.kavita)
        self.s.answers.change(out["id"], {"remove": True}, self.kavita)
        self.refused("NOT_FOUND", self.s.answers.change, out["id"], {}, self.kavita)

    def test_a_hindi_answer_is_used_for_a_hindi_question(self):
        self.s.answers.add({"question": "Is there wifi in the hostel?", "also": ["क्या हॉस्टल में वाईफाई है?"], "body": "Yes, every room has wifi.", "hindi": "हाँ, हर कमरे में वाईफाई है।"}, self.kavita)
        sid = self.ask("हॉस्टल में वाईफाई है क्या?")
        self.assertIn("हर कमरे में वाईफाई है", self.s.assist.draft(sid, self.priya)["text"])

    def test_erasing_a_student_erases_their_questions(self):
        sid = self.ask("Is there a gym?")
        sealed = self.db.value("SELECT sealed FROM questions WHERE student_id=?", sid)
        self.assertNotIn(b"gym", sealed)
        self.leads.erase(sid, self.kavita)
        self.assertEqual(self.db.value("SELECT COUNT(*) FROM questions"), 0)

    def test_old_messages_are_read_once_after_an_upgrade(self):
        sid = self.ask("What is the fee? Is there a gym?")
        self.gw.send(sid, "whatsapp", "The fee is \u20b96,20,000 a year.", self.priya)
        self.say("Is there a pool?")
        self.db.run("DELETE FROM questions")
        self.s.answers.catch_up()
        self.s.answers.catch_up()
        states = [r[0] for r in self.db.all("SELECT state FROM questions ORDER BY id")]
        self.assertEqual(states, ["done", "done", "open"])

    def test_a_fault_in_reading_never_loses_a_message(self):
        self.s.answers.note = lambda *a, **k: 1 / 0
        with self.assertLogs("educrm", "ERROR"):
            sid = self.ask("Is there a gym?")
        self.assertEqual(self.text(self.events(sid, "whatsapp")[0]), "Is there a gym?")

    def test_a_local_model_may_not_answer_an_open_question(self):
        self.s.settings.ollama_model = "llama3.2"
        sid = self.ask("What is the fee? Is there a gym?")
        said = {}
        self.s.assist._reword = lambda text, asked, hindi, missed: said.update(asked=asked, missed=[q["text"] for q in missed])
        self.s.assist.draft(sid, self.priya)
        self.assertEqual(said, {"asked": "What is the fee?", "missed": ["Is there a gym?"]})


class MissedCallTests(OfficeTest):
    settings = {"mode": "demo"}

    def miss(self, ref="c1"):
        event = self.gw.ring_in(PHONE, ref, self.s.outside)
        if event in self.gw._calls:
            self.gw._calls[event].rang_at -= (RING_SECONDS + 1) * 1000
        self.gw.tick()
        self.gw.tick()

    def sent(self, sid):
        return [self.text(e) for e in self.events(sid) if e["direction"] == "out" and SORRY in e["meta"]]

    def test_a_missed_call_is_answered_with_a_message_at_once(self):
        sid = self.student(name="Asha Test")
        self.miss()
        self.assertEqual(len(self.sent(sid)), 1)
        self.assertRegex(self.sent(sid)[0], r"^Hi Asha, sorry we missed your call\. \w+ from .+ will ring you back soon\.$")
        self.assertIsNotNone(self.row(sid)["waiting_since"])  # a person still has to ring back
        self.miss("c2")
        self.assertEqual(len(self.sent(sid)), 1)  # not again within three hours

    def test_nobody_is_messaged_against_their_wish(self):
        minor = self.student(adult=False)
        self.miss()
        self.assertEqual(self.sent(minor), [])
        self.db.set_setting("assignment", '{"text_back": false}')
        self.db.run("UPDATE students SET adult=1 WHERE id=?", minor)
        self.miss("c3")
        self.assertEqual(self.sent(minor), [])
