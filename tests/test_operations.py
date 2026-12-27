"""Backup, restore, the assistant and the seed."""
import contextlib
import io
import itertools
import json
import os
import re
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from educrm import seed as seeding
from educrm.assist import HINDI
from educrm.__main__ import _restore
from educrm.backup import backup, patiently, restore, tidy
from educrm.config import ROOT, Settings
from educrm.db import Database, now
from educrm.gateway import Incoming
from educrm.system import EduCRM
from educrm.vault import Vault, VaultError

from .fakes import FakeApi
from .helpers import OfficeTest


class BackupTests(OfficeTest):
    def test_a_backup_is_unreadable_and_restores_exactly(self):
        sid = self.student(name="Asha Backup")
        file = backup(self.s, self.dir / "drive")
        self.assertNotIn(b"Asha Backup", file.read_bytes())
        self.assertNotIn(b"SQLite format", file.read_bytes())
        copy = Database(restore(file, self.s.vault, self.dir / "restored.db"))
        self.addCleanup(copy.close)
        self.assertEqual(copy.value("SELECT name FROM students WHERE id=?", sid), "Asha Backup")
        sealed = copy.value("SELECT sealed FROM contacts WHERE student_id=?", sid)
        self.assertEqual(self.s.vault.open(sealed, f"contact:{sid}"), "+915555512345")

    def test_altered_cut_or_foreign_backups_are_refused(self):
        self.student()
        file = backup(self.s, self.dir / "drive")
        raw = file.read_bytes()
        middle = len(raw) // 2
        for name, data in (("altered", raw[:middle] + bytes([raw[middle] ^ 1]) + raw[middle + 1:]), ("cut", raw[:-100]), ("other", b"hello")):
            bad = self.dir / name
            bad.write_bytes(data)
            with self.assertRaises(VaultError):
                restore(bad, self.s.vault, self.dir / "x.db")
        with self.assertRaises(VaultError):
            restore(file, Vault(os.urandom(32)), self.dir / "x.db")
        self.assertFalse((self.dir / "x.db").exists())


    def test_the_first_backup_runs_straight_after_the_start(self):
        self.student()
        self.s.start()
        end = time.time() + 6
        while not self.db.setting("last_backup") and time.time() < end:
            time.sleep(0.1)
        self.assertTrue(list((self.dir / "backups").glob("*.backup")))

    def test_a_failed_restore_leaves_the_present_data_alone(self):
        self.student(name="Asha Present")
        self.s.log.write("test.entry")
        good = backup(self.s, self.dir / "drive")
        self.student(phone="+915555512399", name="Added Later")
        self.s.close()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = str(s.getsockname()[1])

        def command(*words):
            return subprocess.run([sys.executable, "-m", "educrm", *words], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60,
                                  env={**os.environ, "EDUCRM_DATA_DIR": str(self.dir), "EDUCRM_OFFICE_PORT": port, "PYTHONIOENCODING": "utf-8"})

        def names():
            copy = Database(self.dir / "educrm.db")
            found = {r["name"] for r in copy.all("SELECT name FROM students")}
            copy.close()
            return found
        cut = self.dir / "cut.backup"
        cut.write_bytes(good.read_bytes()[:-50])
        failed = command("restore", str(cut))
        self.assertEqual((failed.returncode, failed.stderr), (1, ""), failed.stdout)
        self.assertIn("Your present data was not changed", failed.stdout)
        self.assertEqual(names(), {"Asha Present", "Added Later"})
        self.assertEqual(command("restore", str(good)).returncode, 0)
        self.assertEqual(names(), {"Asha Present"})
        self.assertEqual(len(list(self.dir.glob("before-restore-*.db"))), 1)
        self.assertEqual(command("check-log").returncode, 0)
        with socket.create_server(("127.0.0.1", int(port))):  # EduCRM is running
            self.assertIn("Stop it first", command("restore", str(good)).stdout)
        self.assertEqual(names(), {"Asha Present"})

    def test_a_restore_waits_for_a_virus_scanner_or_puts_everything_back(self):
        self.student(name="Asha Present")
        file, moves, real = backup(self.s, self.dir / "drive"), [], Path.replace
        self.student(phone="+915555512399", name="Added Later")

        def move(path, to, held_for):  # Windows refuses to move a file that a scanner is reading
            moves.append(path.name)
            if path.name == "restoring.db" and moves.count("restoring.db") <= held_for:
                raise PermissionError(13, "Access is denied")
            return real(path, to)

        for held_for, code, present in ((10**6, 1, {"Asha Present", "Added Later"}), (3, 0, {"Asha Present"})):
            with self.subTest(held_for=held_for), socket.socket() as free, io.StringIO() as said:
                free.bind(("127.0.0.1", 0))
                self.s.settings.office_port = free.getsockname()[1]
                free.close()
                moves.clear()
                with mock.patch.object(Path, "replace", lambda path, to: move(path, to, held_for)), mock.patch("educrm.backup.time.sleep"), \
                        mock.patch("educrm.backup.time.monotonic", side_effect=itertools.count()), contextlib.redirect_stdout(said):
                    self.assertEqual(_restore(self.s, SimpleNamespace(file=str(file))), code)
                self.assertIn("Restored." if present == {"Asha Present"} else "Your present data was not changed", said.getvalue())
                self.s = EduCRM(Settings(data_dir=self.dir))
                self.assertEqual({r["name"] for r in self.s.db.all("SELECT name FROM students")}, present)

    def test_a_missing_or_wrong_key_stops_the_start(self):
        sid = self.student(name="Asha Key")
        self.s.close()
        key = self.dir / "keys" / "master.key"
        right = key.read_bytes()
        patiently(key.unlink)
        with self.assertRaisesRegex(VaultError, "key file is missing"):
            EduCRM(Settings(data_dir=self.dir))
        self.assertFalse(key.exists())  # no new key was made
        Vault.open_or_create(key)
        with self.assertRaisesRegex(VaultError, "different EduCRM"):
            EduCRM(Settings(data_dir=self.dir))
        key.write_bytes(right)
        self.s = EduCRM(Settings(data_dir=self.dir))
        sealed = self.s.db.value("SELECT sealed FROM contacts WHERE student_id=?", sid)
        self.assertEqual(self.s.vault.open(sealed, f"contact:{sid}"), "+915555512345")

    def test_old_backups_are_cleared_so_the_drive_never_fills(self):
        drive = self.dir / "drive"
        drive.mkdir()
        start = datetime(2026, 1, 1, 0, 5)
        for day in range(400):
            for hour in (0, 12):
                (drive / f"educrm-{start + timedelta(days=day, hours=hour):%Y%m%d-%H%M%S}.backup").touch()
        (drive / "holiday photos.zip").touch()
        tidy(drive)
        left = sorted(f.name for f in drive.glob("*.backup"))
        self.assertEqual(len(left), 14 + 10)  # two weeks, then the ten months before them
        self.assertEqual(left[-1], "educrm-20270204-120500.backup")
        self.assertIn("educrm-20260331-120500.backup", left)  # the last one of its month
        self.assertTrue((drive / "holiday photos.zip").exists())

    def test_one_backup_a_day_and_an_alert_when_it_fails(self):
        self.s.daily_backup()  # an empty office has nothing to back up
        self.assertFalse((self.dir / "backups").exists())
        self.student()
        self.s.daily_backup()
        self.s.daily_backup()
        self.assertEqual(len(list((self.dir / "backups").glob("*.backup"))), 1)
        self.s.settings.backup_dir = str(self.dir / "educrm.db" / "unplugged")  # no such drive
        with self.assertRaises(OSError):
            self.s.make_backup()
        self.assertEqual(self.db.value("SELECT kind FROM alerts WHERE closed_at IS NULL"), "BACKUP_FAILED")
        self.assertEqual(list(self.dir.glob("*.tmp")), [])  # no readable copy is left behind


class AssistTests(OfficeTest):
    def ask(self, text, **kw):
        sid = self.student(**kw)
        self.gw.receive(Incoming("whatsapp", "outside", "first", phone="+915555512345", text=text))
        self.db.run("UPDATE students SET waiting_since=? WHERE id=?", self.ago(8), sid)
        return sid

    def test_drafts_use_only_the_programme_sheet(self):
        draft = self.s.assist.draft(self.ask("What is the fee and is hostel compulsory?"), self.priya)
        self.assertIn("\u20b96,20,000 a year", draft["text"])
        self.assertIn("\u20b91,35,000", draft["text"])
        self.assertEqual(set(draft["topics"]), {"fees", "hostel"})
        self.assertEqual(draft["from"], "programme sheet")

    def test_a_draft_answers_everything_asked_since_the_last_reply(self):
        sid = self.ask("Is hostel compulsory? What is the last date?")
        self.gw.receive(Incoming("whatsapp", "outside", "second", phone="+915555512345", text="And is there any scholarship?"))
        draft = self.s.assist.draft(sid, self.priya)
        self.assertEqual(draft["topics"], ["hostel", "deadline", "scholarship"])
        self.gw.send(sid, "whatsapp", draft["text"], self.priya)
        self.gw.receive(Incoming("whatsapp", "outside", "third", phone="+915555512345", text="What is the fee?"))
        self.assertEqual(self.s.assist.draft(sid, self.priya)["topics"], ["fees"])  # nothing is answered twice

    def test_hindi_drafts_fit_a_man_or_a_woman(self):
        for word in (*HINDI.values(), self.s.assist.draft(self.ask("नमस्ते"), self.rohit)["text"]):
            self.assertNotRegex(word, "(ती|ता) हूँ|ूँग[ीा]")

    def test_a_hindi_question_gets_a_hindi_draft(self):
        draft = self.s.assist.draft(self.ask("फीस कितनी है?"), self.priya)
        self.assertRegex(draft["text"], "[\u0900-\u097f]")
        self.assertIn("\u20b96,20,000", draft["text"])

    def test_the_next_step_is_always_one_clear_action(self):
        sid = self.ask("Hello")
        step = lambda: self.s.assist.next_step(self.row(sid))["do"]  # noqa: E731
        self.assertEqual(step(), "call")  # brand new: ring first
        self.db.run("UPDATE students SET stage='contacted', first_reply_at=1 WHERE id=?", sid)
        self.assertEqual(step(), "reply")
        self.db.run("UPDATE students SET waiting_since=NULL WHERE id=?", sid)
        self.assertEqual(step(), "plan")
        self.db.run("UPDATE students SET at_desk_since=? WHERE id=?", now(), sid)
        self.assertEqual(step(), "meet")
        for at in (now() - 7300000, now() + 60000):
            self.db.run("UPDATE students SET at_desk_since=NULL, next_at=?, next_note='Send the AMCAT date and 0% loan {ago}' WHERE id=?", at, sid)
            text = self.s.assist.next_step(self.row(sid))["text"]
            self.assertTrue(text.endswith(": Send the AMCAT date and 0% loan {ago}."), text)  # the note stays as it was written

    def test_a_local_model_may_reword_but_not_change_a_fee(self):
        api = FakeApi({"/api/generate": (200, {"response": ""})})
        self.addCleanup(api.close)
        self.s.settings.ollama_url, self.s.settings.ollama_model = api.url, "llama3.2"
        sid = self.ask("What is the fee?")
        api.answers["/api/generate"] = (200, {"response": "Hello Asha! The MBA fee is \u20b96,20,000 a year for 2 years. Shall we talk today? Priya"})
        self.assertTrue(self.s.assist.draft(sid, self.priya)["text"].startswith("Hello Asha!"))
        api.answers["/api/generate"] = (200, {"response": "The fee is \u20b95,00,000 a year."})
        self.assertEqual(self.s.assist.draft(sid, self.priya)["from"], "programme sheet")
        self.assertNotIn("5555512345", json.dumps(api.requests))


class SeedTests(OfficeTest):
    def test_every_seeded_contact_is_synthetic(self):
        seeding.seed(self.s)
        contacts = [self.s.vault.open(r["sealed"], f"contact:{r['student_id']}") for r in self.db.all("SELECT * FROM contacts")]
        self.assertGreater(len(contacts), 500)
        self.assertTrue(all(re.fullmatch(r"\+9155555\d{5}|[a-z.\-\d]+@student\.example", c) for c in contacts))
        self.assertTrue(self.s.log.verify()["ok"])

    def test_the_seed_repeats_and_resets(self):
        seeding.seed(self.s)
        names = [r[0] for r in self.db.all("SELECT name FROM students ORDER BY id")]
        seeding.seed(self.s)
        self.assertEqual(names, [r[0] for r in self.db.all("SELECT name FROM students ORDER BY id")])

    def test_office_data_cannot_be_overwritten_by_the_demo(self):
        self.s.settings.mode = "office"
        with self.assertRaises(RuntimeError):
            seeding.seed(self.s)
        self.s.settings.mode = "demo"

    def test_settings_come_from_the_env_file(self):
        env = self.dir / ".env"
        env.write_text("EDUCRM_MODE=office\nEDUCRM_OFFICE_PORT=9001\nEDUCRM_LAN=yes\nEDUCRM_WHATSAPP_TOKEN=Please enter API Key\n", encoding="utf-8")
        s = Settings.load(env)
        self.assertEqual((s.mode, s.office_port, s.lan, s.whatsapp_token, s.tls), ("office", 9001, True, "", True))
