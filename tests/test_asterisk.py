"""Calls through a real Asterisk phone server.

Runs when `asterisk` is installed (Ubuntu: sudo apt install asterisk) and is skipped
otherwise. It uses the dial plan from deploy/asterisk/ as it is, with the desk phones
and the telephone company replaced by simple stand-ins inside Asterisk.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from educrm.config import ROOT

from .helpers import OfficeTest

BINARY = shutil.which("asterisk")
STUDENT = "+919876543210"
STAND_INS = """
[world]                              ; the telephone company and the student's phone
exten => 919876543299,1,Wait(40)     ; this student never answers
exten => _X.,1,Wait(1)
 same => n,Answer()
 same => n,Wait(3)
 same => n,Hangup()
[desks]
exten => 1099,1,Wait(60)             ; this desk phone is never picked up
exten => _X.,1,Answer()              ; the others are picked up at once
 same => n,Wait(60)
[student-calls]
exten => s,1,Set(CALLERID(num)=9876543210)
 same => n,Goto(educrm-in,08047100000,1)
"""


def wait_for(check, seconds=12):
    end = time.time() + seconds
    while time.time() < end:
        found = check()
        if found:
            return found
        time.sleep(0.1)
    return check()


@unittest.skipUnless(BINARY or os.environ.get("EDUCRM_NEEDS_ASTERISK"), "Asterisk is not installed")
class RealAsteriskTests(OfficeTest):
    @classmethod
    def setUpClass(cls):
        cls.pbx = Path(tempfile.mkdtemp())
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        plan = (ROOT / "deploy/asterisk/extensions_educrm.conf").read_text(encoding="utf-8")
        plan = plan.replace("PJSIP/${EXTEN}@${EDUCRM_TRUNK}", "Local/${EXTEN}@world").replace("PJSIP/${EXTEN}", "Local/${EXTEN}@desks").replace("[globals](+)", "[globals]")
        manager = (ROOT / "deploy/asterisk/manager_educrm.conf").read_text(encoding="utf-8")
        files = {
            "asterisk.conf": f"[directories]\nastetcdir => {cls.pbx}\nastrundir => {cls.pbx}\nastlogdir => {cls.pbx}\nastspooldir => {cls.pbx}\nastdbdir => {cls.pbx}\n",
            "manager.conf": f"[general]\nenabled = yes\nport = {cls.port}\nbindaddr = 127.0.0.1\n{manager}", "extensions.conf": plan + STAND_INS, "cdr.conf": "[general]\nenable=no\n", "logger.conf": "[logfiles]\nconsole => error\n",
            "modules.conf": "[modules]\nautoload=no\n" + "".join(f"load = {m}.so\n" for m in ("pbx_config", "app_dial", "app_userevent", "app_stack", "app_echo", "func_callerid", "func_channel", "res_timing_timerfd", "res_clioriginate", "format_pcm", "codec_ulaw", "bridge_simple", "bridge_softmix", "bridge_holding", "bridge_native_rtp", "bridge_builtin_features")),
        }
        for name, text in files.items():
            (cls.pbx / name).write_text(text, encoding="utf-8")
        cls.server = subprocess.Popen([BINARY, "-f", "-C", str(cls.pbx / "asterisk.conf")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        cls.server.wait(10)
        shutil.rmtree(cls.pbx, ignore_errors=True)

    def setUp(self):
        self.settings = {"asterisk_host": f"127.0.0.1:{self.port}", "asterisk_secret": "choose-a-long-random-secret", "asterisk_line": "08047100000", "asterisk_desk": "Local/{extension}@desks"}
        super().setUp()
        self.assertTrue(wait_for(lambda: self.gw.live["call"].online, 20), "Asterisk did not start")
        time.sleep(0.3)

    def tearDown(self):
        self.cli("channel request hangup all")
        super().tearDown()

    def cli(self, command):
        return subprocess.run([BINARY, "-C", str(self.pbx / "asterisk.conf"), "-rx", command], capture_output=True, text=True, timeout=10).stdout

    def event(self, eid):
        return self.db.one("SELECT * FROM events WHERE id=?", eid)

    def test_an_outgoing_call_is_answered_timed_and_ends(self):
        event = self.gw.dial(self.student(phone=STUDENT), self.priya)
        self.assertTrue(wait_for(lambda: self.event(event)["status"] == "answered"))
        self.assertTrue(wait_for(lambda: self.event(event)["status"] == "done"))
        self.assertIn(json.loads(self.event(event)["meta"])["seconds"], (2, 3, 4))

    def test_the_browser_can_end_the_call(self):
        event = self.gw.dial(self.student(phone=STUDENT), self.priya)
        self.assertTrue(wait_for(lambda: self.event(event)["status"] == "answered"))
        self.gw.hang_up(event, self.priya)
        self.assertEqual(self.event(event)["status"], "done")
        self.assertTrue(wait_for(lambda: "0 active channels" in self.cli("core show channels"), 6), self.cli("core show channels"))

    def test_a_call_cancelled_before_the_desk_phone_is_picked_up_never_reaches_the_student(self):
        self.db.run("UPDATE staff SET extension='1099' WHERE id=?", self.priya.id)
        placed = lambda: int(re.search(r"(\d+) calls? processed", self.cli("core show channels"))[1])  # noqa: E731
        before = placed()
        event = self.gw.dial(self.student(phone=STUDENT), self.priya)
        self.assertTrue(wait_for(lambda: "@desks" in self.cli("core show channels")))
        self.assertFalse(self.gw._calls[event].reached)
        self.gw.hang_up(event, self.priya)
        self.assertTrue(wait_for(lambda: "0 active channels" in self.cli("core show channels"), 6), self.cli("core show channels"))
        self.assertEqual(placed() - before, 1)  # the desk phone's leg, and no other

    def test_a_desk_phone_nobody_picks_up_is_not_recorded_as_a_missed_call_by_the_student(self):
        self.db.run("UPDATE staff SET extension='1099' WHERE id=?", self.priya.id)
        event = self.gw.dial(self.student(phone=STUDENT), self.priya)
        self.gw._calls[event].rang_at -= 60_000
        self.gw.tick_calls()
        self.assertEqual(self.event(event)["status"], "failed")

    def test_nobody_answers(self):
        event = self.gw.dial(self.student(phone="+919876543299"), self.priya)
        self.assertTrue(wait_for(lambda: self.gw._calls[event].reached))
        time.sleep(1)
        self.assertEqual(self.event(event)["status"], "ringing")
        self.gw.hang_up(event, self.priya)
        self.assertEqual(self.event(event)["status"], "missed")

    def test_an_incoming_call_reaches_the_counsellor_who_presses_answer(self):
        sid = self.student(phone=STUDENT, name="Ravi Real")
        self.leads.assign(sid, self.priya.id, by=self.kavita)
        self.s.bus.online = lambda topic: topic == f"staff:{self.priya.id}"
        self.cli("channel originate Local/s@student-calls application Wait 40")
        call = wait_for(lambda: next(iter(self.gw._calls.values()), None))
        self.assertEqual((call.student_id, call.targets), (sid, {self.priya.id}))
        call.targets.add(self.rohit.id)
        self.assertEqual(self.gw.answer(call.event_id, self.priya), sid)
        self.refused("CALL_OVER", self.gw.answer, call.event_id, self.rohit)  # two people cannot take one call
        self.assertTrue(wait_for(lambda: self.event(call.event_id)["status"] == "answered"))
        time.sleep(1.2)
        self.gw.hang_up(call.event_id, self.priya)
        self.assertEqual(self.event(call.event_id)["status"], "done")

    def test_a_caller_who_hangs_up_becomes_a_missed_call(self):
        self.s.bus.online = lambda topic: topic.startswith("staff:")
        self.cli("channel originate Local/s@student-calls application Wait 40")
        call = wait_for(lambda: next(iter(self.gw._calls.values()), None))
        self.cli("channel request hangup all")  # the student gives up
        self.assertTrue(wait_for(lambda: self.event(call.event_id)["status"] == "missed"))
        self.assertIsNotNone(self.row(call.student_id)["waiting_since"])

    def test_desk_phones_see_the_institutes_number_only(self):
        event = self.gw.dial(self.student(phone=STUDENT), self.priya)
        self.assertTrue(wait_for(lambda: self.event(event)["status"] == "answered"))
        desk = next(line for line in self.cli("core show channels concise").splitlines() if "@desks" in line and ";2" in line)
        shown = self.cli(f"core show channel {desk.split('!')[0]}")
        for field in ("Caller ID:", "Connected Line ID:"):
            value = next(line for line in shown.splitlines() if field in line)
            self.assertNotIn("9876543210", value)
        self.assertIn("08047100000", shown)
        self.gw.hang_up(event, self.priya)


class NoPhoneServerTests(OfficeTest):
    settings = {"asterisk_host": "127.0.0.1:9", "asterisk_secret": "x"}

    def test_a_missing_phone_server_is_a_clear_message(self):
        message = self.refused("NOT_SENT", self.gw.dial, self.student(phone=STUDENT), self.priya)
        self.assertIn("The phone server is not answering", message)
        self.assertIsNone(self.gw.on_call(self.priya.id))


if __name__ == "__main__":
    unittest.main()
