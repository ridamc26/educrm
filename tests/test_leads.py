"""Capture, matching, assignment, pipeline, consent and erasure."""
import json

from educrm.db import now
from educrm.gateway.messages import Incoming

from .helpers import OfficeTest


class CaptureTests(OfficeTest):
    def test_the_same_number_is_always_the_same_student(self):
        first, created = self.leads.capture(source="website", name="Asha", phone="+915555512345")
        self.assertTrue(created)
        again, created = self.leads.capture(source="whatsapp", name="Someone", phone="+915555512345", email="asha@student.example")
        self.assertEqual((again, created), (first, False))
        by_mail, created = self.leads.capture(source="email", email="asha@student.example")
        self.assertEqual((by_mail, created), (first, False))
        self.assertEqual(self.row(first)["name"], "Asha")

    def test_nothing_readable_is_stored(self):
        self.student(phone="+915555512345", email="asha@student.example")
        stored = json.dumps([[str(v) for v in r] for r in self.db.all("SELECT * FROM contacts")])
        for secret in ("5555512345", "asha@"):
            self.assertNotIn(secret, stored)

    def test_a_name_field_cannot_smuggle_a_number(self):
        sid = self.student(name="Asha 98765 43210")
        self.assertNotIn("43210", self.row(sid)["name"])

    def test_a_closed_student_who_returns_is_reopened(self):
        sid = self.student()
        self.leads.move(sid, "closed", why="Joined elsewhere")
        self.leads.capture(source="website", phone="+915555512345")
        self.assertEqual(self.row(sid)["stage"], "contacted")


class ImpostorTests(OfficeTest):
    """Someone fills in the public form with a student's number and their own details."""

    def setUp(self):
        super().setUp()
        self.sid = self.student(phone="+915555512345", email="asha@student.example")
        self.form = {"name": "Mallory", "phone": "5555512345", "email": "mallory@student.example", "adult": False, "parent_name": "M", "parent_phone": "5555566666", "consent": True}

    def test_private_links_still_go_only_to_the_real_student(self):
        self.gw.enquire({**self.form, "adult": True})
        self.gw.send_copy(self.sid, self.priya)
        self.assertEqual(self.s.outside.history("mallory@student.example"), [])
        self.assertIn("/d/", self.s.outside.history("+915555512345")[-1]["text"])

    def test_a_real_parent_cannot_be_replaced(self):
        self.db.run("UPDATE students SET adult=0 WHERE id=?", self.sid)
        self.leads.add_contact(self.sid, "phone", "+915555577777", "parent")
        self.gw.enquire(self.form)
        self.gw.ask_consent(self.sid)
        self.assertEqual(self.s.outside.history("+915555566666"), [])
        self.assertEqual(len(self.s.outside.history("+915555577777")), 2)  # one from the form, one asked by hand

    def test_under_18_not_even_a_copy_or_a_code_goes_out_before_a_parent_agrees(self):
        self.db.run("UPDATE students SET adult=0 WHERE id=?", self.sid)
        before = len(self.s.outside.history("+915555512345"))
        self.refused("NO_CONSENT", self.gw.send_copy, self.sid, self.priya)
        self.refused("NO_CONSENT", self.gw.chat_check, self.sid, self.priya)
        self.assertEqual(len(self.s.outside.history("+915555512345")), before)

    def test_a_typed_form_cannot_undo_a_stop(self):
        self.leads.set_consent(self.sid, "withdrawn", via="whatsapp")
        self.gw.enquire({**self.form, "adult": True})
        self.assertEqual(self.leads.consent(self.sid)["state"], "withdrawn")

    def test_a_copy_needs_a_registered_contact(self):
        sid = self.leads.capture(source="whatsapp", name="Hidden", handle="IN.demo1")[0]
        self.leads.add_contact(sid, "phone", "+915555588888", "second")
        self.refused("NO_CONTACT", self.gw.send_copy, sid, self.priya)


class AssignmentTests(OfficeTest):
    def test_the_first_message_says_which_team_and_which_language(self):
        for pid, name, level in ((11, "BCA", "Undergraduate"), (12, "B.Com Honours", "Undergraduate")):
            self.db.run("INSERT INTO programmes(id,name,level,duration,fee,hostel,deadline,starts,eligibility,scholarship) VALUES(?,?,?,'3 years',1,1,'2027-01-15','2027-07-19','','')", pid, name, level)
        for i, (text, programme, language) in enumerate((("Hi, I want MBA details. Mujhe Hindi me batao", "MBA", "Hindi"), ("B.Com ki fees kitni hai aur last date kab hai", "B.Com Honours", "Hindi"), ("एमबीए की फीस कितनी है", "MBA", "Hindi"),
                                                          ("I did BBA and want an MBA", None, "English"), ("Please call me in Tamil about BCA", "BCA", "Tamil"), ("I don't know Hindi, please reply in English", None, "English"), ("Hello", None, "English"))):
            sid = self.gw.receive(Incoming("whatsapp", "outside", f"first{i}", phone=f"+9155555990{i:02d}", text=text))["student_id"]
            row = self.db.one("SELECT s.language, p.name FROM students s LEFT JOIN programmes p ON p.id=s.programme_id WHERE s.id=?", sid)
            self.assertEqual((row["name"], row["language"]), (programme, language), text)
        first = self.row(self.db.value("SELECT student_id FROM contacts WHERE fingerprint=?", self.s.vault.fingerprint("phone", "+915555599000")))
        self.assertIn("Hindi", json.loads(self.db.value("SELECT languages FROM staff WHERE id=?", first["owner_id"])))

    def test_programme_decides_the_team(self):
        self.assertEqual(self.row(self.student(programme_id=2))["owner_id"], self.neha.id)

    def test_language_comes_first_then_room(self):
        hindi = self.student(phone="+915555500001", language="Hindi")
        self.assertEqual(self.row(hindi)["owner_id"], self.priya.id)
        self.assertIn("speaks Hindi", self.row(hindi)["assigned_why"])
        english = self.student(phone="+915555500002")
        self.assertEqual(self.row(english)["owner_id"], self.rohit.id)
        self.assertIn("most room (0 of 60", self.row(english)["assigned_why"])

    def test_someone_at_their_desk_comes_before_someone_with_more_room(self):
        self.student(phone="+915555500001", language="Hindi")  # Priya's, so Rohit has more room now
        self.s.bus.online = lambda topic: topic == f"staff:{self.priya.id}"
        new = self.student(phone="+915555500002")
        self.assertEqual((self.row(new)["owner_id"], self.row(new)["assigned_why"]), (self.priya.id, "Priya is signed in and has room (1 of 60 students)"))
        hindi = self.student(phone="+915555500003", language="Hindi")
        self.assertTrue(self.row(hindi)["assigned_why"].startswith("Priya speaks Hindi and has room"), "nothing to choose between, so nothing to say")
        self.db.set_setting("assignment", '{"present": false}')
        self.assertEqual(self.row(self.student(phone="+915555500004"))["owner_id"], self.rohit.id)

    def test_every_new_enquiry_is_given_out_once(self):
        form = {"name": "New Person", "adult": True, "consent": True}
        self.gw.enquire({**form, "phone": "5555500011", "message": "Is there a gym?"})
        self.gw.chat_start({**form, "phone": "5555500012"})
        self.gw.check_in({**form, "phone": "5555500013", "reason": "Campus visit"}, self.priya)
        for phone in ("+915555500011", "+915555500012", "+915555500013"):
            sid = self.leads.match("phone", phone)
            self.assertEqual(self.db.value("SELECT COUNT(*) FROM events WHERE student_id=? AND kind='assigned'", sid), 1, phone)
        self.assertIn(("New Person", "+915555500011"), [(p["name"], p["phone"]) for p in self.s.outside.people()], "in a demo, the visitor's own phone can be held")

    def test_students_spread_evenly(self):
        for i in range(20):
            self.student(phone=f"+91555551{i:04d}")
        self.assertEqual({self.leads.load(self.priya.id), self.leads.load(self.rohit.id)}, {10})

    def test_off_duty_and_full_counsellors_are_skipped(self):
        self.db.run("UPDATE staff SET on_duty=0 WHERE id=?", self.priya.id)
        self.db.run("UPDATE staff SET capacity=1 WHERE id=?", self.rohit.id)
        self.assertEqual(self.row(self.student(phone="+915555500001"))["owner_id"], self.rohit.id)
        waiting = self.student(phone="+915555500002")
        self.assertIsNone(self.row(waiting)["owner_id"])
        self.assertEqual(self.row(waiting)["assigned_why"], "Nobody on duty has room")

    def test_an_untouched_lead_moves_on_but_an_answered_one_stays(self):
        a, b = self.student(phone="+915555500001"), self.student(phone="+915555500002")
        first_owner = self.row(a)["owner_id"]
        self.db.run("UPDATE students SET assigned_at=?", self.ago(31))
        self.db.run("UPDATE students SET first_reply_at=? WHERE id=?", now(), b)
        self.assertEqual(self.leads.pass_on_untouched(self.ago(60)), 1)
        self.assertNotEqual(self.row(a)["owner_id"], first_owner)
        self.assertIn("had not replied in 30 minutes", self.row(a)["assigned_why"])
        self.assertEqual(self.leads.pass_on_untouched(self.ago(60)), 0)

    def test_a_lead_can_choose_a_counsellor(self):
        sid = self.student()
        self.leads.assign(sid, self.rohit.id, by=self.kavita)
        self.assertEqual(self.row(sid)["assigned_why"], "Chosen by Kavita Rao")
        self.refused("BAD_INPUT", self.leads.assign, sid, self.kavita.id, by=self.kavita)


class PipelineTests(OfficeTest):
    def test_moves_are_recorded_with_who_and_when(self):
        sid = self.student()
        self.leads.move(sid, "counselling", by=self.priya)
        event = self.events(sid)[-1]
        self.assertEqual((event["kind"], json.loads(event["meta"])["to"], event["staff_id"]), ("stage", "counselling", self.priya.id))

    def test_sensible_rules(self):
        sid = self.student(programme_id=None)
        self.refused("BAD_INPUT", self.leads.move, sid, "applied")
        self.refused("BAD_INPUT", self.leads.move, sid, "closed")
        self.refused("BAD_INPUT", self.leads.move, sid, "nowhere")
        self.leads.set_programme(sid, 1)
        self.leads.move(sid, "applied")
        self.assertEqual(self.row(sid)["stage"], "applied")

    def test_follow_up_notes_hide_numbers(self):
        sid = self.student()
        self.leads.plan_next(sid, now() + 1000, "ring her mother on 98765 43210", by=self.priya)
        self.assertNotIn("43210", self.row(sid)["next_note"])


class ConsentTests(OfficeTest):
    def test_a_minor_is_contacted_only_after_a_parent_agrees(self):
        out = self.gw.enquire({"name": "Ishita", "phone": "5555500004", "programme_id": 2, "adult": False, "parent_phone": "5555500005", "consent": True})
        self.assertTrue(out["parent"])
        sid = self.db.value("SELECT MAX(id) FROM students")
        self.assertFalse(self.leads.contact_rule(sid)["open"])
        self.refused("NO_CONSENT", self.gw.send, sid, "whatsapp", "Hello", self.neha)
        self.refused("NO_CONSENT", self.gw.dial, sid, self.neha)
        self.refused("NO_CONSENT", self.gw.invite, sid, self.neha, "sms")
        self.assertEqual(self.s.outside.history("+915555500004"), [])
        [asked] = self.s.outside.history("+915555500005")
        token = asked["text"].rsplit("/", 1)[1]
        self.assertTrue(self.gw.consent_page(token)["parent"])
        self.gw.answer_consent(token, True)
        self.assertTrue(self.leads.contact_rule(sid)["open"])

    def test_the_private_link_never_shows_on_the_timeline(self):
        sid = self.student()
        self.gw.ask_consent(sid, self.priya)
        token = self.s.outside.history("+915555512345")[-1]["text"].rsplit("/", 1)[1]
        self.assertFalse(any(token in self.text(e) for e in self.events(sid)))

    def test_a_parent_who_says_no_is_not_asked_again(self):
        self.gw.enquire({"name": "Ishita", "phone": "5555500004", "programme_id": 2, "adult": False, "parent_phone": "5555500005"})
        sid = self.db.value("SELECT MAX(id) FROM students")
        self.gw.answer_consent(self.s.outside.history("+915555500005")[0]["text"].rsplit("/", 1)[1], False)
        self.assertIn("said no", self.leads.contact_rule(sid)["why"])
        self.refused("BAD_INPUT", self.gw.ask_consent, sid, self.neha)

    def test_minor_form_needs_a_different_parent_number(self):
        form = {"name": "Ishita", "phone": "5555500004", "adult": False}
        self.refused("BAD_INPUT", self.gw.enquire, form)
        self.refused("BAD_INPUT", self.gw.enquire, {**form, "parent_phone": "5555500004"})

    def test_erasing_a_student_leaves_nothing_personal(self):
        sid = self.student(email="asha@student.example", city="Pune")
        self.gw.send(sid, "email", "Hello Asha", self.priya)
        self.leads.erase(sid, self.kavita)
        self.assertEqual(self.db.value("SELECT COUNT(*) FROM contacts WHERE student_id=?", sid), 0)
        self.assertTrue(all(e["sealed"] is None and e["meta"] == "{}" for e in self.events(sid)))
        self.assertEqual((self.row(sid)["name"], self.row(sid)["city"]), ("Erased student", ""))
        self.refused("NO_CONSENT", self.gw.send, sid, "email", "Hi", self.priya)
        self.assertTrue(self.s.log.verify()["ok"])
        new, created = self.leads.capture(source="website", phone="+915555512345", name="Asha")
        self.assertTrue(created)
        self.assertNotEqual(new, sid)
