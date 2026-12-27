"""Vault, contact masking, logbook and gate, tested on their own."""
import base64
import hashlib
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from educrm import contacts, spotting
from educrm.bus import Bus
from educrm.config import Settings, read_env_file
from educrm.db import Database, now
from educrm.gate import Gate, Refused, add_staff, signed_text
from educrm.logbook import Logbook
from educrm.vault import Vault, VaultError, check_password, hash_password


class Computer:
    """Stands in for a browser that holds a device key."""

    def __init__(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        raw = self.key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        self.public = base64.b64encode(raw).decode()
        self.id = hashlib.sha256(raw).hexdigest()[:20]

    def proof(self, method, target, body=b"", token="", at=None, nonce=None):
        stamp, nonce = str(at or now()), nonce or os.urandom(9).hex()
        r, s = decode_dss_signature(self.key.sign(signed_text(method, target, stamp, nonce, token, body), ec.ECDSA(hashes.SHA256())))
        raw = r.to_bytes(32, "big") + s.to_bytes(32, "big")
        return f"{self.id}.{stamp}.{nonce}.{base64.urlsafe_b64encode(raw).decode().rstrip('=')}"


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.vault = Vault.open_or_create(self.dir / "keys/master.key")
        self.db = Database(self.dir / "educrm.db")
        self.log = Logbook(self.db, self.vault, self.dir / "keys/log.seal")
        self.gate = Gate(self.db, self.log, Bus(), Settings(data_dir=self.dir, view_limit=5))

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def refused(self, code, fn, *args, **kwargs):
        with self.assertRaises(Refused) as caught:
            fn(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)


class VaultTests(Base):
    def test_a_sealed_value_opens_only_in_its_own_row(self):
        blob = self.vault.seal("+915555501234", "contact:1")
        self.assertNotIn(b"5555501234", blob)
        self.assertEqual(self.vault.open(blob, "contact:1"), "+915555501234")
        with self.assertRaises(VaultError):
            self.vault.open(blob, "contact:2")

    def test_another_key_opens_nothing(self):
        blob = self.vault.seal("secret", "x")
        with self.assertRaises(VaultError):
            Vault(os.urandom(32)).open(blob, "x")

    def test_fingerprints_match_only_with_the_same_key(self):
        self.assertEqual(self.vault.fingerprint("phone", "+911"), self.vault.fingerprint("phone", "+911"))
        self.assertNotEqual(self.vault.fingerprint("phone", "+911"), Vault(os.urandom(32)).fingerprint("phone", "+911"))

    def test_passwords_are_salted(self):
        self.assertNotEqual(hash_password("a"), hash_password("a"))
        self.assertTrue(check_password("a", hash_password("a")))
        self.assertFalse(check_password("b", hash_password("a")))
        self.assertFalse(check_password("b", "nonsense"))

    def test_env_file_ignores_blanks_and_placeholders(self):
        file = self.dir / ".env"
        file.write_text('\ufeffA="one"\n#B=2\nC=\nD=Please enter API Key\nE = five \n', encoding="utf-8")
        self.assertEqual(read_env_file(file), {"A": "one", "E": "five"})


class ContactTests(unittest.TestCase):
    def test_phone_formats(self):
        for raw in ("9876543210", "+91 98765 43210", "09876543210", "919876543210", "98765-43210", "\u096f\u096e\u096d\u096c\u096b\u096a\u0969\u0968\u0967\u0966"):
            self.assertEqual(contacts.normalise_phone(raw), "+919876543210", raw)
        for raw in ("", "12345", "1234567890", "620000", "not a number"):
            self.assertIsNone(contacts.normalise_phone(raw), raw)

    def test_a_number_in_pieces_is_hidden_and_stopped(self):
        for text in ("hi my number is 98765 contact 43210 please", "98765 comes first, and a little later you will see 43210", "nine eight seven six five is half. four three two one zero is the rest",
                     "987 friends 654 more 3210 less", "\u096f\u096e\u096d\u096c\u096b then a word \u096a\u0969\u0968\u0967\u0966"):
            clean, _ = spotting.hide_contacts(text)
            self.assertFalse(any(c.isdigit() for c in clean) or "zero" in clean, clean)
            self.assertEqual(spotting.outgoing_leak(text, set(), set()), "phone number", text)
        self.assertNotIn("43210", spotting.hide_contacts("the rest is 43210", before=["it starts 98765", "wait", "one", "two", "three"])[0])
        self.assertEqual(spotting.outgoing_leak("and then 43210", set(), set(), ["98765", *["Thank you"] * 40]), "phone number")
        for text in ("My roll number is 98765 and form number 43210", "Born 1998, passed 2019, rank 45210", "I got 98.76 in CAT and 85000 in pay", "Pin code 731123, marks 9123", "The fee is 6,20,000 and hostel 1,35,000"):
            self.assertEqual(spotting.hide_contacts(text), (text, []))

    def test_tricks_a_counsellor_might_try_are_stopped(self):
        for text, before in (("My number ends with 43210 and starts with 98765", ()), ("98,765 43,210", ()), ("id 98765 code 43210", ()), ("10", ["98765432"]), ("210", ["Hello", "9876543"]), ("My number is 98765", ()),
                             ("ombattu entu elu aaru aidu nalku mooru eradu ondu sonne", ()), ("insta priya_nair", ())):
            self.assertIsNotNone(spotting.outgoing_leak(text, set(), set(), before), text)

    def test_ordinary_sentences_are_left_alone(self):
        for text in ("I study at Jadavpur. In 12th I got 88%", "The fee is 84750 per semester and the hostel is 62350 a year.", "I live in Chennai 600042 and scored 1145 in 12th.", "M.Com fee is 1,60,000 a year", "B.Com Honours needs 55% in class 12.",
                     "I got 9876 rank in JEE and 543 in BITSAT", "Slots are at 9, 10, 11, 12, 2, 3 and 4", "Classes start on 19 July 2027 at 9:30 am in room 204", "We have 180 seats and 9876 applied last year"):
            self.assertIsNone(spotting.outgoing_leak(text, set(), set()), text)
            if "Slots" not in text:
                self.assertEqual(spotting.hide_contacts(text), (text, []))

    def test_a_number_said_in_pairs_is_hidden_and_stopped(self):
        for text in ("my number is ninety eight seventy six five four three two one zero", "Ninety-eight, seventy-six, fifty-four, thirty-two, ten", "98 seventy six 54 thirty two 10", "nine eight oh five four three two one double zero",
                     "atthanve chhihattar chauvan battis das", "\u0905\u091f\u094d\u0920\u093e\u0928\u0935\u0947 \u091b\u093f\u0939\u0924\u094d\u0924\u0930 \u091a\u094c\u0935\u0928 \u092c\u0924\u094d\u0924\u0940\u0938 \u0926\u0938"):
            self.assertIn("\u2022", spotting.hide_contacts(text)[0], text)
            self.assertEqual(spotting.outgoing_leak(text, set(), set()), "phone number", text)
        for text in ("I scored ninety eight percent in class ten and eighty five in class twelve", "Rohan Das ke saath baat karni hai, das baje", "The fee is six lakh twenty thousand, hostel one lakh thirty five thousand",
                     "Twenty one seats are left in section seven, thirty two in section nine", "marks: ninety eight, eighty seven, seventy six, ninety"):
            self.assertEqual(spotting.hide_contacts(text), (text, []))
            self.assertIsNone(spotting.outgoing_leak(text, set(), set()), text)

    def test_numbers_in_text_are_hidden_however_they_are_written(self):
        for text in ("call 98765 43210", "9 8 7 6 5 4 3 2 1 0", "(+91) 98765.43210", "on 28-12-2026 98765 43210", "wa.me/919876543210"):
            clean, found = spotting.hide_contacts(text)
            self.assertEqual(found, [("phone", "+919876543210")], text)
            self.assertNotIn("43210", clean.replace(" ", ""))

    def test_fees_dates_and_marks_stay_readable(self):
        for text in ("Fee is 6,20,000 and hostel 1,10,000", "28-12-2026 at 10:30", "91.4% in class 12, rank 45821", "80, 90, 85, 88, 92"):
            self.assertEqual(spotting.hide_contacts(text), (text, []))

    def test_personal_contacts_cannot_be_sent_out(self):
        own = {"jacaranda.example"}
        for text in ("my number is 98765 43210", "write to priya@gmail.com", "priya at gmail dot com", "t.me/priya", "see bit.ly/x1"):
            self.assertIsNotNone(spotting.outgoing_leak(text, own, set()), text)
        for text in ("Fee is 6,20,000", "See jacaranda.example/fees", "Write to admissions@jacaranda.example", "Dr. Rao will call. Thank you."):
            self.assertIsNone(spotting.outgoing_leak(text, own, set()), text)


class LogbookTests(Base):
    def fill(self, n=30):
        for i in range(n):
            self.log.write("student.viewed", staff_id=1, student_id=i)
        self.log.seal()

    def tampered(self, sql):
        self.db._connection().execute("PRAGMA wal_checkpoint(TRUNCATE)")
        copy = self.dir / "copy.db"
        shutil.copy(self.dir / "educrm.db", copy)
        with sqlite3.connect(copy) as c:
            c.executescript("DROP TRIGGER log_no_edit; DROP TRIGGER log_no_delete;" + sql)
        c.close()
        other = Database(copy)
        try:
            return self.log.verify(other)
        finally:
            other.close()

    def test_an_untouched_log_checks_out(self):
        self.fill()
        self.assertEqual(self.log.verify()["checked"], 30)
        self.assertTrue(self.log.verify()["ok"])

    def test_the_database_refuses_edits(self):
        self.fill()
        for sql in ("UPDATE log SET staff_id=2", "DELETE FROM log WHERE seq=3"):
            with self.assertRaises(sqlite3.IntegrityError):
                self.db.run(sql)

    def test_edits_gaps_and_cut_endings_are_found(self):
        self.fill()
        self.assertEqual(self.tampered("UPDATE log SET staff_id=2 WHERE seq=15;")["broken_at"], 15)
        self.assertEqual(self.tampered("DELETE FROM log WHERE seq=7;")["broken_at"], 7)
        self.assertEqual(self.tampered("DELETE FROM log WHERE seq>25;")["broken_at"], 26)


class GateTests(Base):
    def setUp(self):
        super().setUp()
        self.gate.add_network("192.168.1.0/24", "Office LAN")
        self.pc = Computer()
        self.gate.ask_to_register(self.pc.public, "Counter 1", "Chrome", "192.168.1.5", self.gate.new_setup_token())
        add_staff(self.db, "priya", "Priya Nair", "counsellor", "right")

    def device(self, computer=None, **kw):
        computer = computer or self.pc
        return self.gate.check_proof("GET", "/api/today", b"", "", computer.proof("GET", "/api/today", **kw))

    def test_only_office_addresses_pass(self):
        self.assertEqual(self.gate.office_network("192.168.1.77"), "Office LAN")
        self.assertEqual(self.gate.office_network("::ffff:192.168.1.77"), "Office LAN")
        for ip in ("192.168.2.1", "203.0.113.9", "::1", "", "testclient"):
            self.assertIsNone(self.gate.office_network(ip), ip)

    def test_an_office_cannot_be_the_whole_internet(self):
        self.refused("BAD_INPUT", self.gate.add_network, "0.0.0.0/0", "All")
        self.refused("BAD_INPUT", self.gate.add_network, "hello", "All")

    def test_a_setup_link_works_once(self):
        token = self.gate.new_setup_token()
        first, second = Computer(), Computer()
        self.assertEqual(self.gate.ask_to_register(first.public, "A", "", "x", token)["status"], "registered")
        self.assertEqual(self.gate.ask_to_register(second.public, "B", "", "x", token)["status"], "waiting")

    def test_an_unapproved_computer_waits(self):
        stranger = Computer()
        self.refused("DEVICE_NOT_REGISTERED", self.device, stranger)
        self.gate.ask_to_register(stranger.public, "My laptop", "Chrome", "192.168.1.9")
        self.refused("DEVICE_WAITING", self.device, stranger)

    def test_a_signature_covers_the_whole_request_once(self):
        proof = self.pc.proof("POST", "/api/x", b'{"a":1}', "tok")
        check = self.gate.check_proof
        self.refused("BAD_PROOF", check, "POST", "/api/x", b'{"a":2}', "tok", proof)
        self.refused("BAD_PROOF", check, "POST", "/api/y", b'{"a":1}', "tok", proof)
        self.refused("BAD_PROOF", check, "GET", "/api/x", b'{"a":1}', "tok", proof)
        self.refused("BAD_PROOF", check, "POST", "/api/x", b'{"a":1}', "other", proof)
        self.assertEqual(check("POST", "/api/x", b'{"a":1}', "tok", proof)["label"], "Counter 1")
        self.refused("REPLAYED", check, "POST", "/api/x", b'{"a":1}', "tok", proof)
        self.refused("CLOCK", self.device, at=now() - 10 * 60_000)
        for junk in ("", "a.b.c", "a.b.c.d", None):
            self.refused("BAD_PROOF", check, "GET", "/", b"", "", junk)

    def test_a_copied_sign_in_is_useless_elsewhere(self):
        token = self.gate.sign_in("priya", "right", self.device(), "192.168.1.5")["token"]
        self.assertEqual(self.gate.person(token, self.device(), "192.168.1.5").name, "Priya Nair")
        other = Computer()
        self.gate.ask_to_register(other.public, "Counter 2", "", "x", self.gate.new_setup_token())
        self.refused("OTHER_DEVICE", self.gate.person, token, self.device(other), "192.168.1.6")

    def test_removing_a_computer_ends_its_sessions(self):
        token = self.gate.sign_in("priya", "right", self.device(), "192.168.1.5")["token"]
        manager = Computer()
        self.gate.ask_to_register(manager.public, "Manager PC", "", "x", self.gate.new_setup_token())
        add_staff(self.db, "meera", "Meera", "manager", "pw")
        device = self.device(manager)
        boss = self.gate.person(self.gate.sign_in("meera", "pw", device, "192.168.1.2")["token"], device, "192.168.1.2")
        self.gate.decide_device(self.pc.id, False, boss)
        self.refused("DEVICE_NOT_REGISTERED", self.device)
        self.refused("SIGN_IN", self.gate.person, token, {"id": self.pc.id, "label": ""}, "192.168.1.5")
        self.refused("BAD_INPUT", self.gate.decide_device, manager.id, False, boss)

    def test_wrong_passwords_are_slowed_down(self):
        for _ in range(4):
            self.refused("WRONG_PASSWORD", self.gate.sign_in, "priya", "wrong", self.device(), "x")
        self.refused("TRY_LATER", self.gate.sign_in, "priya", "wrong", self.device(), "x")
        self.refused("TRY_LATER", self.gate.sign_in, "priya", "right", self.device(), "x")
        self.refused("WRONG_PASSWORD", self.gate.sign_in, "nobody", "x", self.device(), "x")

    def test_an_idle_screen_locks(self):
        token = self.gate.sign_in("priya", "right", self.device(), "x")["token"]
        self.db.run("UPDATE sessions SET seen_at=seen_at-?", 21 * 60_000)
        self.refused("LOCKED", self.gate.person, token, self.device(), "x")
        person = self.gate.person(token, self.device(), "x", allow_locked=True)
        self.refused("WRONG_PASSWORD", self.gate.unlock, person, "wrong")
        self.gate.unlock(person, "right")
        self.assertEqual(self.gate.person(token, self.device(), "x").id, person.id)

    def test_opening_records_like_a_scraper_pauses_access(self):
        token = self.gate.sign_in("priya", "right", self.device(), "x")["token"]
        person = self.gate.person(token, self.device(), "x")
        for student in (1, 2, 3, 4, 5, 5, 5, 1):
            self.gate.record_view(person, student)
        self.refused("FROZEN", self.gate.record_view, person, 6)
        self.refused("FROZEN", self.gate.person, token, self.device(), "x")
        self.assertEqual(self.db.value("SELECT COUNT(*) FROM alerts WHERE kind='FROZEN'"), 1)
        self.gate.resume(person.id, person)
        self.gate.record_view(self.gate.person(token, self.device(), "x"), 6)

    def test_repeated_refusals_do_not_flood_the_log(self):
        for _ in range(50):
            self.gate.refused("OUTSIDE_OFFICE", ip="203.0.113.9")
        self.assertEqual(self.db.value("SELECT COUNT(*) FROM log WHERE action='refused'"), 1)


if __name__ == "__main__":
    unittest.main()
