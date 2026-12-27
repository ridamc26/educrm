"""The online demo runs the same program inside a browser tab. These tests check it without a browser."""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from online_demo.build import ROOT, build

# What a browser tab does not have is taken away first, so the demo must manage without it.
INSIDE = r"""
import asyncio, json, socket, sys, threading
from online_demo import in_browser as demo
from educrm.breakin import Computer, run_all

def missing(*_, **__):
    raise RuntimeError("a browser tab has no threads and no ports")

me = Computer()

async def ask(port, method, target, data=None, token=""):
    body, got = json.dumps(data) if data is not None else "", []
    headers = {"X-EduCRM-Proof": me.proof(method, target, body.encode(), token), "Authorization": f"Bearer {token}"}
    await demo.ask(1, port, method, target, json.dumps(headers), body, lambda status, _: got.append(status), got.append)
    text = b"".join(got[1:]).decode()
    return got[0], json.loads(text) if text.startswith("{") else text

async def main():
    threading.Thread.start = socket.socket.bind = socket.socket.connect = missing
    setup = demo.start("https://demo.example/student", sys.argv[1])
    assert (await ask(8470, "POST", "/api/device/register", {"public_key": me.public_key, "label": "Tab", "setup": setup}))[1]["status"] == "registered"
    hello = (await ask(8470, "POST", "/api/hello", {"public_key": me.public_key}))[1]
    token = (await ask(8470, "POST", "/api/sign-in", {"login": "priya", "password": hello["password"]}))[1]["token"]
    status, page = await ask(8472, "GET", "/")
    assert status == 403 and "opens only in the office" in page
    heard = []
    live = asyncio.ensure_future(demo.ask(2, 8470, "GET", "/api/live", json.dumps({"X-EduCRM-Proof": me.proof("GET", "/api/live", b"", token), "Authorization": f"Bearer {token}"}), "", lambda *_: None, heard.append))
    jobs = asyncio.ensure_future(demo.keep_time())
    await asyncio.sleep(0.1)
    aarav = demo.crm.db.value("SELECT id FROM students WHERE name='Aarav Sharma'")
    assert (await ask(8471, "POST", "/phone/write", {"phone": "+915555501001", "channel": "whatsapp", "text": "Is there wifi in the hostel? My other number is 55555 02020"}))[0] == 200
    status, student = await ask(8470, "POST", f"/api/students/{aarav}/open", {}, token)
    said = json.dumps(student)
    assert status == 200 and "wifi in the hostel" in said and "02020" not in said
    await asyncio.sleep(0.7)
    assert any(b"event: student" in piece and f'"id": {aarav}'.encode() in piece for piece in heard), heard
    demo.stop(2)
    await live
    assert not demo.crm.bus.online("managers") and not demo.crm.bus._listeners, "a closed screen is forgotten"
    jobs.cancel()
    failed = [r["title"] for r in run_all(demo.crm) if not r["held"]]
    assert not failed, failed
asyncio.run(main())
demo.crm.close()
print("fine")
"""


class OnlineDemo(unittest.TestCase):
    def test_it_runs_without_threads_or_ports(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            done = subprocess.run([sys.executable, "-W", "ignore", "-c", INSIDE, folder], cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "fine"), done.stderr[-2000:])

    def test_the_page_is_built_from_the_real_screens(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "site"
            build(out)  # stops by itself if a screen still points at the top of the site
            for source, name in (("office", "office"), ("public", "student")):
                real = {p.name for p in (ROOT / "web" / source).rglob("*.*")}
                self.assertLessEqual(real, {p.name for p in (out / name).rglob("*.*")})
            for page in [*(out / "office").glob("*.html"), *(out / "student").glob("*.html")]:
                text = page.read_text(encoding="utf-8")
                self.assertLess(text.index("frame.js"), text.index('type="module"'), page.name)  # it must run first
                self.assertIn("connect-src 'self'", text)
            for script in out.rglob("*.js"):  # every import leads to a file that is there
                for near in re.findall(r'from "(\.[^"]+)"', script.read_text(encoding="utf-8")):
                    if "pyodide" not in near:
                        self.assertTrue((script.parent / near).exists(), f"{script.name}: {near}")


if __name__ == "__main__":
    unittest.main()
