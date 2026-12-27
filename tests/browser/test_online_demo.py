"""Follows the online demo's guide in a real browser, from a plain web host like the one it is published on.

Needs Playwright and a built demo (see online_demo/build.py):
    EDUCRM_ONLINE_DEMO=site python -m unittest tests.browser.test_online_demo
"""
import functools
import http.server
import os
import re
import shutil
import threading
import unittest

SITE = os.environ.get("EDUCRM_ONLINE_DEMO")
if not SITE:
    raise unittest.SkipTest("Set EDUCRM_ONLINE_DEMO to a built online demo")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from .test_journeys import ARGS, CONTRAST  # noqa: E402


class Host(http.server.SimpleHTTPRequestHandler):
    """Files under /educrm/, with their types and nothing else."""
    extensions_map = {".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".wasm": "application/wasm", "": "application/octet-stream"}

    def translate_path(self, path):
        return super().translate_path(path.removeprefix("/educrm"))

    def log_message(self, *_):
        pass


class OnlineDemo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Host, directory=SITE))
        threading.Thread(target=cls.host.serve_forever, daemon=True).start()
        cls.address = f"http://localhost:{cls.host.server_port}/educrm/"
        cls.play = sync_playwright().start()
        chrome = shutil.which("google-chrome") or shutil.which("chrome")
        cls.browser = cls.play.chromium.launch(args=ARGS, **({"executable_path": chrome} if chrome else {}))

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.play.stop()
        cls.host.shutdown()

    def open(self, width, height):
        page = self.browser.new_context(viewport={"width": width, "height": height}).new_page()
        page.set_default_timeout(15000)
        self.problems, self.elsewhere = [], []
        page.on("pageerror", lambda e: self.problems.append(str(e)))
        page.on("console", lambda m: self.problems.append(m.text) if m.type == "error" else None)
        page.on("request", lambda r: self.elsewhere.append(r.url) if not r.url.startswith((self.address, "data:", "about:")) else None)
        page.goto(self.address)
        expect(page.locator("#loading")).to_have_count(0, timeout=120000)
        self.guide, self.next = page.locator("#guide"), page.locator("#guide .next")
        self.addCleanup(page.context.close)
        return page, *(page.frame_locator(f"iframe[name={n}]") for n in ("priya", "phone", "meera"))

    def test_the_guide_from_start_to_finish(self):
        page, priya, phone, meera = self.open(1366, 680)
        expect(priya.locator(".student-head")).to_contain_text("Aarav Sharma")
        self.assertEqual(page.evaluate(CONTRAST), [])
        self.next.click()
        self.guide.get_by_role("button", name="Type it on his phone").click()
        phone.locator(".write button").click()
        said = priya.locator(".timeline .entry").last
        expect(said).to_contain_text("Is there wifi in the hostel?")
        self.assertNotIn("02020", said.inner_text())
        self.next.click()
        priya.get_by_role("button", name="Write a reply").click()
        expect(priya.locator(".gaps")).to_contain_text("Is there wifi in the hostel?")
        words = priya.locator("textarea[aria-label=Message]")
        expect(words).to_have_value(re.compile("Hostel is optional"))
        self.next.click()
        self.guide.get_by_role("button", name="Type it for Priya").click()
        expect(words).to_have_value("Message me on 98765 43210")
        priya.locator("button.send").click()
        expect(priya.locator(".toast-bad")).to_contain_text("Take out the phone number")
        self.next.click()
        priya.get_by_role("button", name="Call", exact=True).click()
        phone.get_by_role("button", name="Answer").click()
        phone.get_by_role("button", name="End call").click()
        priya.locator(".callbar.wrap >> text=Interested >> nth=0").click()
        priya.locator(".callbar.wrap .primary").click()
        self.next.click()
        expect(page.frame_locator("iframe[name=home]").locator("h1")).to_have_text("EduCRM opens only in the office")
        self.next.click()
        expect(meera.get_by_text("Someone tried to open EduCRM from outside the office").first).to_be_visible()
        meera.get_by_role("tab", name="Break-in test").click()
        meera.get_by_role("button", name="Run the break-in test").click()
        expect(meera.get_by_text("20 of 20 attacks stopped")).to_be_visible(timeout=90000)
        self.next.click()
        expect(self.guide).to_be_hidden()
        expect(meera.locator(".rail")).to_be_visible()  # the screens stay when the guide goes
        self.assertGreater(page.locator("#screens").bounding_box()["height"], 500)
        self.assertEqual((self.problems, self.elsewhere), ([], []))

    def test_private_links_open_on_the_phone_and_the_demo_starts_again(self):
        page, priya, phone, meera = self.open(1366, 680)
        priya.get_by_role("button", name="Video", exact=True).click()
        priya.get_by_role("menuitem", name=re.compile("WhatsApp")).click()
        phone.get_by_role("link", name="Join the video call").click()
        student = page.frame_locator("iframe[name=browser]")
        student.get_by_role("button", name="Join the call").click()
        expect(priya.locator(".video-room .time")).to_have_text(re.compile(r"0:0[1-9]"))
        priya.locator(".video-room .danger").click()
        expect(student.locator("h1")).to_have_text("The call has ended")
        page.get_by_role("button", name="Back to the phone").click()
        page.locator("nav button", has_text="Meera").click()
        meera.locator(".rail .me").click()
        meera.get_by_role("menuitem", name="Start the demo again").click()
        meera.get_by_role("button", name="Start again").click()
        expect(meera.locator(".demo-people")).to_be_visible(timeout=60000)
        page.locator("nav button", has_text="Priya").click()
        priya.locator(".demo-people button", has_text="Priya").click()
        expect(priya.locator(".student-head")).to_contain_text("Aarav Sharma")
        self.assertEqual((self.problems, self.elsewhere), ([], []))

    def test_on_a_phone_one_thing_shows_at_a_time(self):
        page, priya, phone, _ = self.open(390, 760)
        self.next.click()
        self.guide.get_by_role("button", name="Type it on his phone").click()
        expect(page.locator("#screens")).to_be_hidden()
        phone.locator(".write button").click()
        self.next.click()
        expect(page.locator("#phone")).to_be_hidden()
        expect(priya.locator(".timeline .entry").last).to_contain_text("wifi")
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
        self.assertEqual(self.problems, [])


if __name__ == "__main__":
    unittest.main()
