"""Is EduCRM still quick after a year of use?

    python tools/year_test.py

Builds one year for a 50-seat office in a temporary folder: 20,000 students, 1.2
million timeline events and a million log entries, about 1.2 GB. Then it times the
screens people use most. "First" is the first call; "again" is the next one.
"""
import random
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from educrm.config import Settings  # noqa: E402
from educrm.db import now  # noqa: E402
from educrm.gate import Person  # noqa: E402
from educrm.logbook import _mark  # noqa: E402
from educrm.office_api import OfficeApi  # noqa: E402
from educrm.seed import seed  # noqa: E402
from educrm.system import EduCRM  # noqa: E402

STUDENTS, EVENTS, LOG_ENTRIES = 20_000, 1_200_000, 1_000_000
YEAR = 365 * 86_400_000


def build(crm: EduCRM) -> None:
    r, t = random.Random(1), now()
    text = crm.vault.seal("What is the fee for the MBA programme and is hostel compulsory?", "event:x")
    with crm.db.writing() as c:
        first = c.execute("SELECT MAX(id) FROM students").fetchone()[0] + 1
        c.executemany("INSERT INTO students(id,name,programme_id,source,stage,stage_at,team_id,owner_id,created_at,first_reply_at,last_in_at) VALUES(?,?,?,'website',?,?,2,?,?,?,?)",
                      [(first + i, f"Student {i}", 1 + i % 6, r.choice(["closed", "enrolled", "closed", "counselling", "applied"]), t - r.randrange(YEAR), 4 + i % 8, t - r.randrange(YEAR), t, t) for i in range(STUDENTS)])
        c.executemany("INSERT INTO events(student_id,at,channel,direction,kind,sealed,meta,status,staff_id,cost_paise) VALUES(?,?,?,?,?,?,?,'done',?,0.1)",
                      ((first + r.randrange(STUDENTS), t - r.randrange(YEAR), r.choice(["whatsapp", "whatsapp", "call", "email", "crm"]), r.choice(["in", "out"]), r.choice(["message", "message", "call", "stage"]),
                        text, '{"to":"applied","from":"contacted"}', 4 + i % 8) for i in range(EVENTS)))
        seq, mark = c.execute("SELECT seq, mark FROM log ORDER BY seq DESC LIMIT 1").fetchone()

        def entries():
            nonlocal seq, mark
            for i in range(LOG_ENTRIES):
                seq += 1
                entry = [seq, t, 4 + i % 8, "computer", "10.20.1.5", "student.viewed", first + r.randrange(STUDENTS), "{}"]
                before, mark = mark, _mark(crm.vault.log_key, mark, entry)
                yield (*entry, before, mark)
        c.executemany("INSERT INTO log VALUES(?,?,?,?,?,?,?,?,?,?)", entries())
    crm.db._connection().execute("ANALYZE")


def main() -> None:
    folder = Path(tempfile.mkdtemp(prefix="educrm-year-"))
    crm = EduCRM(Settings(data_dir=folder, view_limit=10**9))
    try:
        seed(crm)
        print("Building a year of data. This takes a minute or two.", flush=True)
        build(crm)
        size = sum(f.stat().st_size for f in folder.glob("educrm.db*")) / 1e6
        print(f"Database: {size:,.0f} MB\n\n{'':22}{'first':>10}{'again':>10}")
        api, one = OfficeApi(crm), crm.db.value
        person = lambda login: Person(one("SELECT id FROM staff WHERE login=?", login), login, one("SELECT role FROM staff WHERE login=?", login), one("SELECT team_id FROM staff WHERE login=?", login), "pc", "PC", "127.0.0.1", "")  # noqa: E731
        priya, kavita, meera = person("priya"), person("kavita"), person("meera")
        aarav = one("SELECT id FROM students WHERE name='Aarav Sharma'")
        for name, call in (("My day", lambda: api.today(priya, {})), ("Open a student", lambda: api.open(priya, {}, aarav)), ("Find by name", lambda: api.find(kavita, {"q": "aar"})),
                           ("Pipeline", lambda: api.pipeline(priya, {})), ("Team", lambda: api.floor(kavita, {})), ("Overview", lambda: api.overview(meera, {})),
                           ("Security", lambda: api.security(meera, {})), ("Log, one page", lambda: api.read_log(meera, {})), ("Check the whole log", crm.log.verify)):
            times = []
            for _ in range(2):
                start = time.perf_counter()
                call()
                times.append((time.perf_counter() - start) * 1000)
            print(f"{name:22}{times[0]:>7,.1f} ms{times[1]:>7,.1f} ms", flush=True)
    finally:
        crm.close()
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    main()
