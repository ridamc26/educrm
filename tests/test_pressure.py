"""Many things at the same moment, and people who try to work around the rules."""
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

from educrm.backup import backup, erase_again, patiently, restore
from educrm.bus import stream
from educrm.config import Settings
from educrm.db import now
from educrm.gate import MINUTE, Person, Refused
from educrm.gateway.messages import Incoming
from educrm.office_api import OfficeApi
from educrm.seed import seed
from educrm.serve import Doors, open_port, port_free
from educrm.system import EduCRM

from .helpers import OfficeTest


def together(*jobs, limit=30):
    """Start every job at the same moment. Returns their answers, and fails if any of them hangs."""
    gate, answers = threading.Barrier(len(jobs)), [None] * len(jobs)

    def run(i, job):
        gate.wait()
        try:
            answers[i] = job()
        except Refused as r:
            answers[i] = r.code
    threads = [threading.Thread(target=run, args=(i, job), daemon=True) for i, job in enumerate(jobs)]
    for t in threads:
        t.start()
    until = time.monotonic() + limit
    for t in threads:
        t.join(max(until - time.monotonic(), 0))
    if any(t.is_alive() for t in threads):
        raise AssertionError("The server froze")
    return answers


class CrowdTests(OfficeTest):
    settings = {"view_limit": 10, "guess_limit": 5}

    def test_enquiries_and_log_entries_at_once_do_not_freeze_the_server(self):
        def enquire(k):
            for i in range(40):
                self.gw.enquire({"name": f"Test {k}", "phone": f"55555{k}{i:04d}", "programme_id": 1, "adult": True, "consent": True, "message": "What is the fee?"})

        def look():
            for _ in range(300):
                self.s.log.write("student.viewed", staff_id=self.priya.id, student_id=1)
        together(lambda: enquire(1), lambda: enquire(2), look, look, self.s.log.seal, self.s.log.seal)
        self.assertEqual(self.db.value("SELECT COUNT(*) FROM students"), 80)
        self.s.log.seal()
        self.assertTrue(self.s.log.verify()["ok"])

    def test_messages_at_once_from_a_new_number_make_one_student(self):
        together(*(lambda i=i: self.gw.receive(Incoming("whatsapp", "outside", f"m{i}", phone="+915555512345", text="Hello")) for i in range(8)))
        self.assertEqual((self.db.value("SELECT COUNT(*) FROM students"), self.db.value("SELECT COUNT(*) FROM events WHERE kind='message'")), (1, 8))

    def test_one_message_delivered_many_times_counts_once(self):
        together(*(lambda: self.gw.receive(Incoming("whatsapp", "outside", "same", phone="+915555512345", text="Hello")) for _ in range(6)))
        self.assertEqual(self.db.value("SELECT COUNT(*) FROM events WHERE kind='message'"), 1)

    def test_records_opened_at_the_same_instant_still_stop_at_the_limit(self):
        answers = together(*(lambda i=i: self.s.gate.record_view(self.priya, i) for i in range(1, 41)))
        self.assertEqual(answers.count(None), 10)
        self.assertEqual(answers.count("FROZEN"), 30)

    def test_a_hidden_number_cannot_be_found_by_trying(self):
        sid, api = self.student("+915555512377"), OfficeApi(self.s)
        self.leads.assign(sid, self.rohit.id)
        for i in range(5):
            self.assertEqual(api.find(self.priya, {"q": f"555552{i}377"})["found"], [])
        self.refused("GUESSING", api.find, self.priya, {"q": "5555512377"})  # the right number, but the sixth try
        self.assertEqual([f["name"] for f in api.find(self.rohit, {"q": "5555512377"})["found"]], ["Asha Test"])  # their own students cost nothing
        self.assertEqual(len(api.find(self.kavita, {"q": "Asha"})["found"]), 1)

    def test_a_closing_reason_hides_the_number_in_it(self):
        sid = self.student()
        self.leads.move(sid, "closed", by=self.priya, why="Joined another college, call 98765 43210")
        self.assertNotIn("43210", str(dict(self.row(sid))) + "".join(e["meta"] for e in self.events(sid)))

    def test_an_erased_student_stays_erased_after_a_restore(self):
        gone, kept = self.student("+915555500001", "Gone Student"), self.student("+915555500002", "Kept Student")
        file = backup(self.s, self.dir / "backups")
        self.leads.erase(gone, self.kavita)
        old = Path(restore(file, self.s.vault, self.dir / "older.db"))
        self.s.db.close()
        patiently(os.replace, old, self.dir / "educrm.db")
        for extra in ("educrm.db-wal", "educrm.db-shm"):
            patiently((self.dir / extra).unlink, True)
        again = EduCRM(Settings(data_dir=self.dir))
        self.addCleanup(again.close)
        self.assertEqual(again.db.value("SELECT name FROM students WHERE id=?", gone), "Gone Student")  # the backup is older than the request
        self.assertEqual(erase_again(again, self.dir / "keys" / "erased.list"), 1)
        self.assertEqual([again.db.value("SELECT name FROM students WHERE id=?", s) for s in (gone, kept)], ["Erased student", "Kept Student"])
        self.assertEqual(erase_again(again, self.dir / "keys" / "erased.list"), 0)

    def test_a_screen_that_closes_early_is_not_left_online(self):
        async def visit():
            screen = stream(self.s.bus, "staff:1")
            await screen.aclose()  # closed before its first notice
            self.assertFalse(self.s.bus.online("staff:1"))
            screen = stream(self.s.bus, "staff:1")
            await anext(screen)
            self.assertTrue(self.s.bus.online("staff:1"))
            await screen.aclose()
        asyncio.run(visit())
        self.assertFalse(self.s.bus.online("staff:1"))


class LockTests(OfficeTest):
    def test_a_locked_screen_cannot_be_opened_by_trying_passwords(self):
        for _ in range(4):
            self.refused("WRONG_PASSWORD", self.s.gate.unlock, self.priya, "wrong")
        self.refused("TRY_LATER", self.s.gate.unlock, self.priya, "wrong")
        self.refused("TRY_LATER", self.s.gate.unlock, self.priya, "pw")  # even the right one has to wait
        self.db.run("UPDATE staff SET retry_at=? WHERE id=?", now() - MINUTE, self.priya.id)
        self.s.gate.unlock(self.priya, "pw")


class StartTests(OfficeTest):
    settings = {"mode": "demo"}

    def test_a_port_in_use_is_noticed_on_either_address(self):
        for held in open_port("127.0.0.1", 0):  # one on 127.0.0.1 and one on ::1, each with a number of its own
            self.assertEqual(held.proto, socket.IPPROTO_TCP)  # without this every reply waits 40 ms
            held.listen()
            self.addCleanup(held.close)
            self.assertFalse(port_free("127.0.0.1", held.getsockname()[1]))

    def test_starting_fresh_never_wipes_a_window_that_is_open(self):
        ports = [open_port("127.0.0.1", 0) for _ in range(3)]
        numbers = [p[0].getsockname()[1] for p in ports]
        for p in ports:
            for s in p:
                s.close()
        self.s.settings.office_port, self.s.settings.public_port, self.s.settings.home_port = numbers
        self.student(name="Still Here")
        env = {**os.environ, "EDUCRM_DATA_DIR": str(self.dir), "EDUCRM_OFFICE_PORT": str(numbers[0]), "EDUCRM_PUBLIC_PORT": str(numbers[1]), "EDUCRM_HOME_PORT": str(numbers[2]), "PYTHONIOENCODING": "utf-8"}
        root = Path(__file__).resolve().parents[1]
        with Doors(self.s):
            out = subprocess.run([sys.executable, "-m", "educrm", "serve", "--fresh"], cwd=root, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(self.db.value("SELECT name FROM students"), "Still Here")
        self.assertIn("already open in another window, so nothing was reloaded", out.stdout + out.stderr)
        self.assertEqual(out.returncode, 1)


class FreshDemoTests(unittest.TestCase):
    """"Start the demo again" while other screens are open. A half-loaded demo once shut every computer out until a restart."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        with socket.socket() as a, socket.socket() as b, socket.socket() as c:
            for s in (a, b, c):
                s.bind(("127.0.0.1", 0))
            office, public, home = (s.getsockname()[1] for s in (a, b, c))
        self.s = EduCRM(Settings(data_dir=self.dir, office_port=office, public_port=public, home_port=home))
        seed(self.s)
        self.doors = Doors(self.s).__enter__()
        self.addCleanup(self.doors.__exit__)
        self.office, self.phones = f"http://127.0.0.1:{office}", f"http://127.0.0.1:{public}"

    def test_nobody_is_shut_out_while_fresh_data_loads(self):
        done, seen = threading.Event(), {"page": set(), "hello": set(), "phones": set(), "networks": set(), "book": set()}

        def look(name, ask):
            while not done.is_set():
                seen[name].add(ask())

        def people():
            with urllib.request.urlopen(urllib.request.Request(f"{self.phones}/phone/people", b"{}", {"Content-Type": "application/json"}), timeout=20) as reply:
                return len(json.loads(reply.read())["people"])

        def again():
            try:
                for _ in range(2):
                    seed(self.s)
                    time.sleep(0.05)
            finally:
                done.set()
        together(again, lambda: look("page", lambda: urllib.request.urlopen(self.office + "/", timeout=20).status),
                 lambda: look("phones", people),
                 lambda: look("networks", lambda: self.s.gate.office_network("127.0.0.1")),
                 lambda: look("book", lambda: len(self.s.answers._book())), limit=90)
        self.assertEqual(seen["page"], {200})
        self.assertEqual(seen["phones"], {7})
        self.assertEqual(seen["networks"], {"This computer"})
        self.assertEqual(seen["book"], {11})
        self.assertTrue(self.s.log.verify()["ok"])
        self.assertEqual(self.s.db.all("PRAGMA foreign_key_check"), [])
        self.assertEqual(self.s.db.value("SELECT COUNT(*) FROM alerts WHERE ip='127.0.0.1'"), 0)

    def test_every_open_screen_and_phone_hears_of_fresh_data(self):
        async def listen():
            office, phone = self.s.bus.listen("staff:4"), self.s.bus.listen("phone:+915555510001")
            await asyncio.get_running_loop().run_in_executor(None, seed, self.s)
            await asyncio.sleep(0.05)
            return [[x.queue.get_nowait().split("\n")[0] for _ in range(x.queue.qsize())] for x in (office, phone)]
        office, phone = asyncio.run(listen())
        self.assertIn("event: removed", office)
        self.assertIn("event: message", phone)

    def test_what_the_server_remembers_goes_with_the_old_data(self):
        self.s.gate.refused("OUTSIDE_OFFICE", ip="203.0.113.25", what="GET /")
        manager = Person(1, "Meera", "manager", None, "d", "Server PC", "127.0.0.1", "")
        self.s.answers.add({"question": "Is there wifi in the hostel?", "body": "Yes, in every room."}, manager)
        self.assertEqual(len(self.s.answers._book()), 12)
        seed(self.s)
        self.assertEqual(len(self.s.answers._book()), 11)
        self.s.gate.refused("OUTSIDE_OFFICE", ip="203.0.113.25", what="GET /")  # the same visitor, seconds later
        self.assertEqual(self.s.db.value("SELECT COUNT(*) FROM alerts WHERE ip='203.0.113.25'"), 1)
