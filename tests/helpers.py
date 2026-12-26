"""A small office for tests: one team lead, three counsellors, two programmes."""
import shutil
import tempfile
import unittest
from pathlib import Path

from educrm.config import Settings
from educrm.db import now
from educrm.gate import Person, Refused, add_staff
from educrm.system import EduCRM

MINUTE = 60_000


class OfficeTest(unittest.TestCase):
    settings: dict = {}

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.s = EduCRM(Settings(data_dir=self.dir, **self.settings))
        self.db, self.gw, self.leads = self.s.db, self.s.gateway, self.s.leads
        self.db.run("INSERT INTO teams(id,name,level) VALUES(1,'Undergraduate','Undergraduate'),(2,'Postgraduate','Postgraduate')")
        for pid, name, level in ((1, "MBA", "Postgraduate"), (2, "BBA", "Undergraduate")):
            self.db.run("INSERT INTO programmes(id,name,level,duration,fee,hostel,deadline,starts,eligibility,scholarship) VALUES(?,?,?,'2 years',620000,135000,'2027-01-15','2027-07-19','any degree','25% off')", pid, name, level)
        self.priya = self.staff("priya", "Priya Nair", 2, ["English", "Hindi"])
        self.rohit = self.staff("rohit", "Rohit Verma", 2, ["English"])
        self.neha = self.staff("neha", "Neha Joshi", 1, ["English", "Hindi"])
        self.kavita = self.staff("kavita", "Kavita Rao", 2, ["English"], role="lead")
        self.db.run("INSERT INTO templates(id,name,language,purpose,body) VALUES(1,'Deadline reminder','English','Reminder','Hi {name}, the last date for {programme} is {deadline}. {counsellor}')")

    def tearDown(self):
        self.s.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def staff(self, login, name, team, languages, role="counsellor", capacity=60):
        sid = add_staff(self.db, login, name, role, "pw", team, languages, capacity, f"10{len(login)}")
        return Person(sid, name, role, team, "dev", "PC", "127.0.0.1", "")

    def student(self, phone="+915555512345", name="Asha Test", programme_id=1, **kw):
        return self.leads.capture(source=kw.pop("source", "website"), name=name, phone=phone, programme_id=programme_id, **kw)[0]

    def row(self, sid):
        return self.db.one("SELECT * FROM students WHERE id=?", sid)

    def events(self, sid, channel=None):
        rows = self.db.all("SELECT * FROM events WHERE student_id=? ORDER BY id", sid)
        return [r for r in rows if channel is None or r["channel"] == channel]

    def text(self, event):
        return self.s.vault.open(event["sealed"], f"event:{event['student_id']}") if event["sealed"] else ""

    def refused(self, code, fn, *args, **kwargs):
        with self.assertRaises(Refused) as caught:
            fn(*args, **kwargs)
        self.assertEqual(caught.exception.code, code, caught.exception.message)
        return caught.exception.message

    @staticmethod
    def ago(minutes):
        return now() - int(minutes * MINUTE)
