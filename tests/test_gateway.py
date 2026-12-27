"""Every channel, in and out, through the one gateway."""
import hashlib
import hmac
import json
from email.message import EmailMessage

from educrm import spotting
from educrm.assist import ENGLISH, Assist
from educrm.config import Settings
from educrm.db import now
from educrm.gateway import Incoming, Status, tariffs
from educrm.gate import Person
from educrm.gateway.live import Exotel, Mailbox, WhatsApp
from educrm.seed import seed

from .fakes import FakeApi, FakeMail
from .helpers import OfficeTest

PHONE = "+915555512345"


class OneTimelineTests(OfficeTest):
    def test_seven_channels_reach_one_student(self):
        gw = self.gw
        gw.enquire({"name": "Asha Test", "phone": "5555512345", "email": "asha@student.example", "programme_id": 1, "message": "Fee?", "adult": True, "consent": True})
        sid = self.leads.match("phone", PHONE)
        owner = self.priya if self.row(sid)["owner_id"] == self.priya.id else self.rohit
        gw.receive(Incoming("whatsapp", "w", "1", "Hostel?", phone=PHONE))
        gw.receive(Incoming("sms", "s", "1", "Call me", phone=PHONE))
        gw.receive(Incoming("email", "m", "1", "Hello", email="asha@student.example", subject="MBA"))
        chat = gw.chat_start({"name": "Asha", "phone": "55555 12345", "adult": True, "consent": True})
        gw.chat_say(chat["token"], "Are you there?")
        gw.check_in({"name": "Asha", "phone": "+91 55555 12345", "reason": "Campus visit"}, owner)
        call = gw.dial(sid, owner)
        gw.call_changed(call, "answered")
        gw.call_changed(call, "ended")
        gw.invite(sid, owner, "whatsapp")
        self.assertEqual(self.db.value("SELECT COUNT(*) FROM students"), 1)
        self.assertEqual({e["channel"] for e in self.events(sid)} - {"crm"}, {"website", "whatsapp", "sms", "email", "webchat", "walkin", "call", "video"})

    def test_an_unknown_sender_becomes_an_assigned_lead(self):
        out = self.gw.receive(Incoming("whatsapp", "w", "9", "Hi, MBA details please", phone=PHONE, name="Tanvi Kulkarni"))
        row = self.row(out["student_id"])
        self.assertTrue(out["created"])
        self.assertEqual((row["name"], row["source"], row["stage"]), ("Tanvi Kulkarni", "whatsapp", "new"))
        self.assertIsNotNone(row["owner_id"])
        self.assertIsNotNone(row["waiting_since"])

    def test_a_repeated_webhook_is_ignored(self):
        a = self.gw.receive(Incoming("whatsapp", "w", "same", "Hi", phone=PHONE))
        b = self.gw.receive(Incoming("whatsapp", "w", "same", "Hi", phone=PHONE))
        self.assertTrue(b["repeat"])
        self.assertEqual(len(self.events(a["student_id"], "whatsapp")), 1)

    def test_a_piece_that_was_still_readable_is_hidden_when_the_rest_arrives(self):
        for i, text in enumerate(("I can be reached, 9876543 to start", "Thank you", "210")):
            sid = self.gw.receive(Incoming("whatsapp", "w", f"p{i}", text, phone=PHONE))["student_id"]
        said = [self.s.vault.open(e["sealed"], f"event:{sid}") for e in self.events(sid, "whatsapp")]
        self.assertEqual([any(c.isdigit() for c in t) for t in said], [False, False, False])
        self.gw.receive(Incoming("email", "m", "e1", "43210", email="asha@student.example", subject="98765 is the start"))
        meta, sealed = self.db.one("SELECT meta, sealed FROM events WHERE channel='email'")
        self.assertNotIn("98765", meta)
        self.assertNotIn("43210", self.s.vault.open(sealed, f"event:{self.db.value('SELECT student_id FROM events WHERE channel=?', 'email')}"))

    def test_halves_cannot_hide_in_subjects_templates_or_names(self):
        sid = self.student(email="asha@student.example")
        self.gw.send(sid, "email", "98765", self.priya, subject="template")
        self.refused("CONTACT_BLOCKED", self.gw.send, sid, "email", "43210", self.priya, subject="template")
        self.refused("CONTACT_BLOCKED", self.gw.send, sid, "email", "See the subject", self.priya, subject="43210")
        self.assertEqual(self.leads.capture(source="website", name="Asha 98765", phone="+915555500077")[0], sid + 1)
        self.assertEqual(self.row(sid + 1)["name"], "Asha")

    def test_the_apps_own_words_are_never_blocked(self):
        seed(self.s)
        priya = Person(self.db.value("SELECT id FROM staff WHERE login='priya'"), "Priya Nair", "counsellor", 2, "dev", "PC", "127.0.0.1", "")
        sid = self.db.value("SELECT id FROM students WHERE name='Aarav Sharma'")
        for programme in [r[0] for r in self.db.all("SELECT id FROM programmes")]:
            self.db.run("UPDATE students SET programme_id=? WHERE id=?", programme, sid)
            values = self.gw._values(sid, priya)
            said = [Assist.line(topic, values, hindi) for topic in ENGLISH for hindi in (False, True)] + [t["text"] for t in self.gw.templates(sid, priya)]
            for text in said:
                self.assertIsNone(spotting.outgoing_leak(text, self.gw.own_domains, self.gw.own_numbers), text)
        for row in self.db.all("SELECT body, hindi FROM answers"):
            for text in filter(None, row):
                self.assertIsNone(spotting.outgoing_leak(text, self.gw.own_domains, self.gw.own_numbers), text)

    def test_a_stranger_who_types_a_students_number_learns_nothing(self):
        sid = self.student()  # known by phone only
        self.gw.enquire({"name": "Mallory", "phone": "5555512345", "email": "mallory@student.example", "adult": True, "consent": True})
        self.refused("NO_CONTACT", self.gw.send, sid, "email", "Your fee is \u20b96,20,000", self.priya)
        self.assertFalse(next(c for c in self.gw.channels(sid) if c["id"] == "email")["ready"])
        self.db.run("UPDATE students SET adult=0 WHERE id=?", sid)
        self.assertFalse(self.gw.chat_start({"name": "Mallory", "phone": "5555512345", "adult": True})["wait_for_parent"])
        self.db.run("UPDATE students SET adult=1 WHERE id=?", sid)
        stranger, student = (self.gw.chat_start({"name": n, "phone": "5555512345", "adult": True, "consent": True})["token"] for n in ("Mallory", "Asha"))
        self.s.bus.online = lambda topic: topic == f"chat:{sid}"
        self.gw.send(sid, "webchat", "Asha, your seat is confirmed", self.priya)
        self.assertEqual((len(self.gw.chat_history(stranger)["said"]), len(self.gw.chat_history(student)["said"])), (0, 1))

    def test_a_file_that_cannot_be_opened_is_named_on_the_timeline(self):
        whatsapp = {"entry": [{"changes": [{"value": {"contacts": [{"profile": {"name": "Asha"}}], "messages": [
            {"from": "915555512345", "id": "w1", "type": "image", "image": {"id": "9"}},
            {"from": "915555512345", "id": "w2", "type": "document", "document": {"id": "8", "filename": "Marksheet 98765 43210.pdf", "caption": "My marksheet"}}]}}]}]}
        mail = EmailMessage()
        mail["From"], mail["Subject"], mail["Message-ID"] = "Asha <asha@student.example>", "Papers", "<m1@x>"
        mail.set_content("Please find my papers.")
        mail.add_attachment(b"%PDF-1.4", maintype="application", subtype="pdf", filename="class12.pdf")
        for m in [*WhatsApp.read(json.dumps(whatsapp).encode()), Mailbox.read(mail.as_bytes())]:
            self.gw.receive(m)
        rows = [json.loads(r["meta"]) for r in self.db.all("SELECT meta FROM events WHERE direction='in' ORDER BY id")]
        self.assertEqual([(r["attachment"], r["files"]) for r in rows], [("image", []), ("document", ["Marksheet 98\u2022\u2022\u2022\u2022\u2022\u202210.pdf"]), ("file", ["class12.pdf"])])

    def test_a_number_typed_in_a_message_is_hidden_and_kept_for_matching(self):
        out = self.gw.receive(Incoming("whatsapp", "w", "1", "My father is on 55555 77777", phone=PHONE))
        event = self.events(out["student_id"], "whatsapp")[0]
        self.assertEqual(self.text(event), "My father is on 55\u2022\u2022\u2022\u2022\u2022\u202277")
        self.assertEqual(self.leads.match("phone", "+915555577777"), out["student_id"])

    def test_stop_means_stop_until_they_write_again(self):
        sid = self.gw.receive(Incoming("whatsapp", "w", "1", "Hi", phone=PHONE))["student_id"]
        self.gw.receive(Incoming("whatsapp", "w", "2", "STOP", phone=PHONE))
        self.refused("NO_CONSENT", self.gw.send, sid, "whatsapp", "One more thing", self.priya)
        self.refused("NO_CONSENT", self.gw.dial, sid, self.priya)
        self.db.run("UPDATE consents SET at=at-1000")
        self.gw.receive(Incoming("whatsapp", "w", "3", "Actually, what is the fee?", phone=PHONE, at=now()))
        self.assertEqual(self.leads.contact_rule(sid)["code"], "reply")
        self.gw.send(sid, "whatsapp", "The fee is 6,20,000", self.priya)


class SendingTests(OfficeTest):
    def write_in(self, minutes=1):
        return self.gw.receive(Incoming("whatsapp", "w", str(minutes), "Hi", phone=PHONE, at=self.ago(minutes)))["student_id"]

    def test_a_reply_stops_the_clock_and_moves_the_stage(self):
        sid = self.write_in()
        self.gw.send(sid, "whatsapp", "Hello Asha", self.priya)
        row = self.row(sid)
        self.assertIsNone(row["waiting_since"])
        self.assertEqual(row["stage"], "contacted")
        self.assertEqual(self.s.outside.history(PHONE)[-1]["text"], "Hello Asha")

    def test_whatsapp_needs_a_template_after_24_hours(self):
        sid = self.write_in(minutes=25 * 60)
        self.leads.set_programme(sid, 1)
        self.refused("TEMPLATE_NEEDED", self.gw.send, sid, "whatsapp", "Hello", self.priya)
        self.gw.send(sid, "whatsapp", "", self.priya, template_id=1)
        self.assertIn("the last date for MBA is 15 January 2027", self.s.outside.history(PHONE)[-1]["text"])

    def test_sms_always_needs_a_template(self):
        self.refused("TEMPLATE_NEEDED", self.gw.send, self.student(), "sms", "Hello", self.priya)

    def test_personal_contacts_never_go_out(self):
        sid = self.write_in()
        for text in ("Call me on 98765 43210", "mail priya@gmail.com", "chat at t.me/priya"):
            self.refused("CONTACT_BLOCKED", self.gw.send, sid, "whatsapp", text, self.priya)
        self.assertEqual(self.db.value("SELECT times FROM alerts WHERE kind='CONTACT_BLOCKED'"), 3)
        self.assertEqual(self.s.outside.history(PHONE), [])

    def test_web_chat_reaches_only_an_open_chat(self):
        chat = self.gw.chat_start({"name": "Asha", "phone": "5555512345", "adult": True})
        sid = self.leads.match("phone", PHONE)
        self.refused("OFFLINE", self.gw.send, sid, "webchat", "Hello", self.priya)
        self.assertEqual(self.gw.chat_history(chat["token"])["said"], [])

    def test_the_first_thousand_whatsapp_replies_are_free(self):
        sid = self.write_in()
        self.gw.send(sid, "whatsapp", "one", self.priya)
        self.assertEqual(self.events(sid, "whatsapp")[-1]["cost_paise"], 0)
        self.gw._free_replies_used = lambda: 1000
        self.gw.send(sid, "whatsapp", "two", self.priya)
        self.assertEqual(self.events(sid, "whatsapp")[-1]["cost_paise"], 11.5)

    def test_delivery_ticks_only_move_forward(self):
        sid = self.write_in()
        self.gw.send(sid, "whatsapp", "Hello", self.priya)
        event = self.events(sid, "whatsapp")[-1]
        for state, expected in (("read", "read"), ("delivered", "read"), ("nonsense", "read")):
            self.gw.status(Status("simulator", event["provider_ref"], state))
            self.assertEqual(self.events(sid, "whatsapp")[-1]["status"], expected)


class CallTests(OfficeTest):
    def test_an_answered_call_is_timed_and_closed(self):
        sid = self.student()
        event = self.gw.dial(sid, self.priya)
        self.refused("BUSY", self.gw.dial, self.student(phone="+915555500009"), self.priya)
        self.gw.call_changed(event, "answered")
        self.gw._calls[event].answered_at -= 125_000
        self.gw.hang_up(event, self.priya)
        self.gw.wrap(event, self.priya, "Interested", "Father is on 98765 43210")
        row = self.events(sid, "call")[0]
        self.assertEqual((row["status"], json.loads(row["meta"])), ("done", {"seconds": 125, "outcome": "Interested"}))
        self.assertEqual(row["cost_paise"], 36)  # three started minutes at 12 paise
        self.addCleanup(tariffs.use, Settings())
        tariffs.use(Settings(call_paise=50.0))
        self.assertEqual(tariffs.call(61), 100)  # an office with its own rate
        self.assertNotIn("43210", self.text(row))
        self.assertEqual(self.row(sid)["stage"], "counselling")

    def test_an_unanswered_call_is_recorded_as_missed(self):
        sid = self.student()
        event = self.gw.dial(sid, self.priya)
        self.gw._calls[event].rang_at -= 60_000
        self.s.bus.online = lambda topic: True  # the student's phone is open but nobody picks up
        self.gw.tick()
        self.assertEqual(self.events(sid, "call")[0]["status"], "missed")

    def test_an_incoming_call_with_nobody_online_waits_at_the_top(self):
        event = self.gw.ring_in(PHONE, "c1", self.s.outside)
        row = self.db.one("SELECT * FROM events WHERE id=?", event)
        self.assertEqual((row["status"], row["direction"]), ("missed", "in"))
        self.assertIsNotNone(self.row(row["student_id"])["waiting_since"])
        self.assertEqual(self.gw.ring_in(PHONE, "c1", self.s.outside), event)

    def test_an_incoming_call_rings_the_students_own_counsellor(self):
        sid = self.student()
        self.leads.assign(sid, self.rohit.id, by=self.kavita)
        self.s.bus.online = lambda topic: topic.startswith("staff:")
        event = self.gw.ring_in(PHONE, "c2", self.s.outside)
        self.assertEqual(self.gw._calls[event].targets, {self.rohit.id})
        self.refused("CALL_OVER", self.gw.answer, event, self.priya)
        self.assertEqual(self.gw.answer(event, self.rohit), sid)
        self.gw.hang_up(event, self.rohit)
        self.assertEqual(self.events(sid, "call")[0]["status"], "done")


class VideoAndDeskTests(OfficeTest):
    def test_a_video_call_from_link_to_length(self):
        sid = self.student()
        event = self.gw.invite(sid, self.priya, "whatsapp")
        token = self.s.outside.history(PHONE)[-1]["text"].rsplit("/", 1)[1]
        self.assertEqual(self.gw.video_page(token)["counsellor"], "Priya Nair")
        self.gw.from_student(token, {"type": "hello"})
        self.gw.from_office(event, self.priya, {"type": "connected"})
        self.gw._rooms[event].joined_at -= 90_000
        self.refused("LINK_ENDED", self.gw.from_office, event, self.rohit, {"type": "offer"})
        self.gw.end_video(event, self.priya)
        row = self.events(sid, "video")[0]
        self.assertEqual((row["status"], json.loads(row["meta"])["seconds"]), ("done", 90))
        self.refused("LINK_ENDED", self.gw.video_page, token)

    def test_a_walk_in_finds_the_student_and_measures_the_wait(self):
        sid = self.student()
        out = self.gw.check_in({"name": "Asha", "phone": "55555-12345", "reason": "Fees"}, self.priya)
        self.assertEqual((out["id"], out["created"], out["number"]), (sid, False, 1))
        self.assertNotIn("12345", json.dumps(out))
        self.db.run("UPDATE students SET at_desk_since=at_desk_since-60000")
        self.gw.meet(sid, self.priya)
        self.assertEqual(json.loads(self.events(sid, "walkin")[0]["meta"])["waited"], 60)

    def test_a_typed_number_in_chat_is_unproven_until_a_code_confirms_it(self):
        sid = self.student()
        chat = self.gw.chat_start({"name": "Impostor", "phone": "5555512345", "adult": True})
        self.gw.chat_say(chat["token"], "Send me my details")
        self.assertTrue(json.loads(self.events(sid, "webchat")[-1]["meta"])["unproven"])
        self.s.bus.online = lambda topic: topic == f"chat:{sid}"
        self.gw.chat_check(sid, self.priya)
        code = self.s.outside.history(PHONE)[-1]["text"][:4]
        self.assertFalse(any(code in self.text(e) for e in self.events(sid)))
        self.gw.chat_say(chat["token"], "0000")
        self.gw.chat_say(chat["token"], code)
        self.assertEqual(self.events(sid, "webchat")[-1]["kind"], "checked")
        self.gw.chat_say(chat["token"], "Thanks")
        self.assertNotIn("unproven", json.loads(self.events(sid, "webchat")[-1]["meta"]))

    def test_a_chat_shows_only_itself(self):
        self.gw.receive(Incoming("whatsapp", "w", "1", "private", phone=PHONE))
        first = self.gw.chat_start({"name": "Asha", "phone": "5555512345", "adult": True})
        self.gw.chat_say(first["token"], "from the first chat")
        second = self.gw.chat_start({"name": "Asha", "phone": "5555512345", "adult": True})
        self.assertEqual(self.gw.chat_history(second["token"])["said"], [])
        self.assertEqual([m["text"] for m in self.gw.chat_history(first["token"])["said"]], ["from the first chat"])


class LiveWhatsAppTests(OfficeTest):
    def setUp(self):
        self.api = FakeApi({"/messages": (200, {"messages": [{"id": "wamid.X"}]})})
        self.settings = {"whatsapp_token": "T", "whatsapp_phone_id": "777", "whatsapp_app_secret": "S", "whatsapp_api": self.api.url + "/v23.0"}
        super().setUp()

    def tearDown(self):
        super().tearDown()
        self.api.close()

    def webhook(self, **message):
        contact = {"profile": {"name": "Ravi"}, "user_id": "IN.777"}
        if "from" in message:
            contact["wa_id"] = message["from"]
        value = {"messaging_product": "whatsapp", "contacts": [contact], "messages": [{"id": "wamid.IN", "timestamp": "1798200000", "from_user_id": "IN.777", **message}]}
        return json.dumps({"object": "whatsapp_business_account", "entry": [{"id": "1", "changes": [{"field": "messages", "value": value}]}]}).encode()

    def test_only_metas_signature_is_accepted(self):
        body = self.webhook(type="text", text={"body": "Hi"})
        good = "sha256=" + hmac.new(b"S", body, hashlib.sha256).hexdigest()
        self.assertTrue(WhatsApp.genuine(body, good, "S"))
        self.assertFalse(WhatsApp.genuine(body + b" ", good, "S"))
        self.assertFalse(WhatsApp.genuine(body, "", "S"))
        self.assertFalse(WhatsApp.genuine(body, "sha256=" + hmac.new(b"", body, hashlib.sha256).hexdigest(), ""))

    def test_a_real_number_goes_live_and_back(self):
        [m] = WhatsApp.read(self.webhook(**{"from": "919876543210", "type": "text", "text": {"body": "MBA fee?"}}))
        self.assertEqual((m.phone, m.name, m.text), ("+919876543210", "Ravi", "MBA fee?"))
        m.at = now()
        sid = self.gw.receive(m)["student_id"]
        self.gw.send(sid, "whatsapp", "Hello Ravi", self.priya)
        [request] = self.api.requests
        self.assertEqual((request["path"], request["auth"]), ("/v23.0/777/messages", "Bearer T"))
        self.assertEqual((request["body"]["to"], request["body"]["text"]["body"]), ("919876543210", "Hello Ravi"))

    def test_a_user_who_hides_their_number_can_still_be_answered(self):
        [m] = WhatsApp.read(self.webhook(type="text", text={"body": "Hi"}))
        self.assertEqual((m.phone, m.handle), (None, "IN.777"))
        m.at = now()
        sid = self.gw.receive(m)["student_id"]
        self.gw.send(sid, "whatsapp", "Hello", self.priya)
        body = self.api.requests[0]["body"]
        self.assertEqual(body["recipient"], "IN.777")
        self.assertNotIn("to", body)

    def test_a_template_is_sent_by_name(self):
        sid = self.student(phone="+919876543210", name="Ravi K")
        self.gw.send(sid, "whatsapp", "", self.priya, template_id=1)
        t = self.api.requests[0]["body"]["template"]
        self.assertEqual((t["name"], t["language"]["code"]), ("deadline_reminder", "en"))
        self.assertEqual([p["text"] for p in t["components"][0]["parameters"]], ["Ravi", "MBA", "15 January 2027", "Priya"])

    def test_synthetic_students_never_reach_the_live_network(self):
        sid = self.student()
        self.gw.send(sid, "whatsapp", "", self.priya, template_id=1)
        self.assertEqual(self.api.requests, [])
        self.assertEqual(len(self.s.outside.history(PHONE)), 1)

    def test_a_provider_error_is_shown_not_hidden(self):
        self.api.answers["/messages"] = (500, {})
        sid = self.student(phone="+919876543210")
        self.assertIn("Not sent", self.refused("NOT_SENT", self.gw.send, sid, "whatsapp", "", self.priya, template_id=1))
        event = self.events(sid, "whatsapp")[0]
        self.assertEqual((event["status"], event["cost_paise"]), ("failed", 0))


class LiveExotelTests(OfficeTest):
    def setUp(self):
        self.api = FakeApi({"/Calls/connect": (200, {"Call": {"Sid": "CA1"}}), "/Sms/send": (200, {"SMSMessage": {"Sid": "SM1"}})})
        self.settings = {"exotel_sid": "inst", "exotel_key": "K", "exotel_token": "T", "exotel_caller_id": "08047100000", "exotel_api": self.api.url,
                         "exotel_hook_secret": "hook", "dlt_entity_id": "1100"}
        super().setUp()

    def tearDown(self):
        super().tearDown()
        self.api.close()

    def test_a_call_rings_the_desk_then_the_student(self):
        sid = self.student(phone="+919876543210")
        event = self.gw.dial(sid, self.priya)
        body = self.api.requests[0]["body"]
        self.assertEqual((body["From"], body["To"], body["CallerId"], body["CustomField"]), ("105", "+919876543210", "08047100000", str(event)))
        self.assertEqual(body["Record"], "false")
        for fields in ({"EventType": "answered", "Status": "in-progress"}, {"EventType": "terminal", "Status": "completed", "ConversationDuration": "61"}):
            change = Exotel.read_call({"CallSid": "CA1", "CustomField": str(event), **fields})
            self.gw.call_changed(change["event_id"], change["state"], change["seconds"])
        self.assertEqual(json.loads(self.events(sid, "call")[0]["meta"])["seconds"], 61)

    def test_sms_carries_the_dlt_registration(self):
        sid = self.student(phone="+919876543210", name="Ravi K")
        self.gw.send(sid, "sms", "", self.priya, template_id=1)
        body = self.api.requests[0]["body"]
        self.assertEqual((body["DltEntityId"], body["To"]), ("1100", "+919876543210"))
        self.assertIn("key=hook", body["StatusCallback"])

    def test_callbacks_need_the_secret(self):
        self.assertTrue(Exotel.genuine("hook", "hook"))
        for wrong in ("", "Hook", "\u0939"):
            self.assertFalse(Exotel.genuine(wrong, "hook"))
        self.assertFalse(Exotel.genuine("", ""))


class LiveMailTests(OfficeTest):
    def letter(self, sender="Ravi <ravi@realmail.in>", body="Please share the MBA fee.", **headers):
        m = EmailMessage()
        m["From"], m["To"], m["Subject"], m["Message-ID"] = sender, "admissions@jacaranda.example", "MBA", f"<{hash(body)}@x>"
        for k, v in headers.items():
            m[k.replace("_", "-")] = v
        m.set_content(body)
        return m.as_bytes()

    def test_mail_is_collected_answered_and_not_read_twice(self):
        mail = FakeMail([self.letter(), self.letter(body="I am away", Auto_Submitted="auto-replied")])
        self.addCleanup(mail.close)
        self.s.settings.email_smtp, self.s.settings.email_imap, self.s.settings.email_address = mail.smtp, mail.imap, "admissions@jacaranda.example"
        self.gw.live["email"] = Mailbox(self.s.settings)
        self.assertEqual(self.s.collect_mail(), 1)
        self.assertEqual(self.s.collect_mail(), 0)
        sid = self.leads.match("email", "ravi@realmail.in")
        self.assertEqual(self.text(self.events(sid, "email")[0]), "Please share the MBA fee.")
        self.gw.send(sid, "email", "Dear Ravi, it is 6,20,000 a year.", self.priya, subject="Re: MBA")
        self.assertIn("To: ravi@realmail.in", mail.sent[0])
        self.assertIn("Dear Ravi", mail.sent[0])

    def test_quoted_history_and_html_are_stripped(self):
        m = Mailbox.read(self.letter(body="Thank you!\n\nOn Mon, 21 Dec 2026 at 10:05, Admissions wrote:\n> old text"))
        self.assertEqual(m.text, "Thank you!")
        html = EmailMessage()
        html["From"], html["Subject"] = "a@b.in", "x"
        html.set_content("<style>p{}</style><p>Hello <b>there</b></p><script>alert(1)</script>", subtype="html")
        self.assertEqual(" ".join(Mailbox.read(html.as_bytes()).text.split()), "Hello there")
