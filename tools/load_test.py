"""How many counsellors can one small server carry?

    python tools/load_test.py            50, 100 and 200 seats, 30 seconds each
    python tools/load_test.py 200 60     one size, one length

Every simulated counsellor has their own registered computer and signs every
request, as a real browser does. Each works far faster than a person: an action
about every six seconds, all day, with no breaks.
"""
import http.client
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from educrm.breakin import Computer  # noqa: E402

PORTS = (18470, 18471, 18472)
STUDENTS_EACH = 35


def prepare(folder: Path, seats: int) -> list[dict]:
    """A synthetic office of this size, with sessions already open."""
    from educrm.config import Settings
    from educrm.db import now
    from educrm.gate import _hash
    from educrm.seed import seed
    from educrm.system import EduCRM
    from educrm.vault import hash_password
    crm = EduCRM(Settings(data_dir=folder))
    seed(crm)
    people, password, t = [], hash_password("load-test-only"), now()
    with crm.db.writing():
        for i in range(seats):
            pc, token = Computer(), os.urandom(16).hex()
            staff = crm.db.run("INSERT INTO staff(login,name,role,team_id,capacity,on_duty,extension,password) VALUES(?,?,'counsellor',2,500,0,'1',?)", f"load{i}", f"Load Test {i}", password)
            crm.db.run("INSERT INTO devices(id,label,public_key,status,asked_at) VALUES(?,?,?,'registered',?)", pc.id, f"Load {i}", pc.public_key, t)
            crm.db.run("INSERT INTO sessions(token_hash,staff_id,device_id,started_at,seen_at,ends_at) VALUES(?,?,?,?,?,?)", _hash(token), staff, pc.id, t, t, t + 3_600_000)
            students = []
            for k in range(STUDENTS_EACH):
                sid = crm.db.run("INSERT INTO students(name,programme_id,source,stage,stage_at,team_id,owner_id,created_at,waiting_since,first_reply_at) VALUES(?,1,'website','counselling',?,2,?,?,?,?)",
                                 f"Student {i}-{k}", t, staff, t, t if k < 6 else None, t)
                crm.leads.add_contact(sid, "phone", f"+9155555{(20000 + i * STUDENTS_EACH + k) % 100000:05d}")
                crm.leads.add_contact(sid, "email", f"s{i}.{k}@student.example")
                for text in ("What is the fee?", "The fee is on the programme sheet.", "Is hostel available?", "Yes, it is optional."):
                    crm.leads.add_event(sid, "email", "in" if text.endswith("?") else "out", "message", text, at=t - 60_000)
                students.append(sid)
            people.append({"pc": pc, "token": token, "students": students})
    crm.close()
    return people


def server(folder: Path) -> subprocess.Popen:
    code = (f"import sys; sys.path.insert(0, {str(ROOT)!r})\nfrom pathlib import Path\nfrom educrm.config import Settings\nfrom educrm.system import EduCRM\nfrom educrm.serve import Doors\n"
            f"Doors(EduCRM(Settings(data_dir=Path({str(folder)!r}), office_port={PORTS[0]}, public_port={PORTS[1]}, home_port={PORTS[2]}, view_limit=1000))).run_forever()")
    return subprocess.Popen([sys.executable, "-c", code])


def usage(pid: int) -> tuple[float, float] | None:
    """(CPU seconds, memory in MB) of the server. Linux only."""
    try:
        parts = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        memory = next(int(line.split()[1]) for line in Path(f"/proc/{pid}/status").read_text().splitlines() if line.startswith("VmRSS"))
        return (int(parts[11]) + int(parts[12])) / os.sysconf("SC_CLK_TCK"), memory / 1024
    except (OSError, StopIteration, ValueError, AttributeError):
        return None


def work(person: dict, end: float, times: list, errors: list) -> None:
    connection, r = http.client.HTTPConnection("127.0.0.1", PORTS[0], timeout=30), random.Random(person["pc"].id)

    def ask(method, target, data=None):
        body = json.dumps(data).encode() if data is not None else b""
        headers = {"x-educrm-proof": person["pc"].proof(method, target, body, person["token"]), "authorization": f"Bearer {person['token']}"}
        start = time.perf_counter()
        connection.request(method, target, body or None, headers)
        reply = connection.getresponse()
        reply.read()
        times.append((time.perf_counter() - start) * 1000)
        if reply.status != 200:
            errors.append(f"{target.split('/')[-1]} {reply.status}")
    time.sleep(r.random() * 6)
    while time.time() < end:
        sid = r.choice(person["students"])
        try:
            ask("GET", "/api/today")
            ask("POST", f"/api/students/{sid}/open", {})
            choice = r.random()
            if choice < .45:
                ask("POST", f"/api/students/{sid}/draft", {})
                ask("POST", f"/api/students/{sid}/send", {"channel": "email", "text": "The fee is on the programme sheet."})
            elif choice < .7:
                ask("POST", f"/api/students/{sid}/note", {"text": "Wants to talk to parents first."})
            elif choice < .8:
                ask("POST", "/api/pipeline", {})
        except (OSError, http.client.HTTPException) as error:
            errors.append(type(error).__name__)
            connection.close()
        time.sleep(3 + r.random() * 6)
    connection.close()


def run(seats: int, seconds: int) -> dict:
    folder = Path(tempfile.mkdtemp())
    try:
        people = prepare(folder, seats)
        process = server(folder)
        time.sleep(3)
        times, errors, end = [], [], time.time() + seconds
        before, start = usage(process.pid), time.time()
        threads = [threading.Thread(target=work, args=(p, end, times, errors)) for p in people]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        after, took = usage(process.pid), time.time() - start
        process.terminate()
        process.wait(10)
        times.sort()
        at = lambda part: times[min(int(len(times) * part), len(times) - 1)]  # noqa: E731
        return {"seats": seats, "requests": len(times), "per_second": round(len(times) / took, 1), "typical_ms": round(at(.5), 1), "slowest_5pc_ms": round(at(.95), 1), "slowest_ms": round(times[-1]), "errors": len(errors), "why": errors[:3],
                "cpu_percent_of_one_core": round(100 * (after[0] - before[0]) / took) if before and after else None, "memory_mb": round(after[1]) if after else None, "database_mb": round(sum(f.stat().st_size for f in folder.glob("educrm.db*")) / 1e6, 1)}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    sizes = [int(sys.argv[1])] if len(sys.argv) > 1 else [50, 100, 200]
    length = int(sys.argv[2]) if len(sys.argv) > 2 else 30
    for size in sizes:
        print(json.dumps(run(size, length)), flush=True)
