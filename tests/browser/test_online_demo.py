"""Follows the online demo's guide in a real browser, from a plain web host like the one it is published on.

Needs Playwright and a built demo (see online_demo/build.py):
    EDUCRM_ONLINE_DEMO=site python -m unittest tests.browser.test_online_demo
EDUCRM_ENGINE=firefox or webkit (the engine of Safari) follows the guide in that browser, and joins a page in
Chrome with a phone that uses it:
    python -m unittest -k guide -k real_phone tests.browser.test_online_demo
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


class Relay:
    """Stands in for the public message relay: every note goes to whoever follows its topic. It keeps what it saw."""

    def __init__(self):
        self.follows, self.seen = [], bytearray()

    def take(self, socket):
        held = bytearray()

        def heard(message):
            held.extend(message)
            while len(held) > 1:
                size, at = 0, 1
                while at < len(held):
                    size |= (held[at] & 127) << 7 * (at - 1)
                    at += 1
                    if held[at - 1] < 128:
                        break
                if len(held) < at + size:
                    return
                whole, body = bytes(held[:at + size]), bytes(held[at:at + size])
                del held[:at + size]
                kind = whole[0] >> 4
                if kind == 1:
                    socket.send(bytes([0x20, 2, 0, 0]))
                elif kind == 8:
                    self.follows.append((socket, body[4:4 + int.from_bytes(body[2:4], "big")]))
                elif kind == 3:
                    self.seen += body
                    for other, topic in self.follows:
                        if topic == body[2:2 + int.from_bytes(body[:2], "big")]:
                            other.send(whole)
        socket.on_message(heard)


class OnlineDemo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Host, directory=SITE))
        threading.Thread(target=cls.host.serve_forever, daemon=True).start()
        cls.address = f"http://localhost:{cls.host.server_port}/educrm/"
        cls.play = sync_playwright().start()
        cls.engine, chrome = os.environ.get("EDUCRM_ENGINE"), shutil.which("google-chrome") or shutil.which("chrome")
        cls.chrome = cls.play.chromium.launch(args=ARGS, **({"executable_path": chrome} if chrome else {}))
        cls.browser = getattr(cls.play, cls.engine).launch() if cls.engine else cls.chrome

    @classmethod
    def tearDownClass(cls):
        for browser in {cls.browser, cls.chrome}:
            browser.close()
        cls.play.stop()
        cls.host.shutdown()

    def open(self, width, height, relay=None, browser=None):
        context = (browser or self.browser).new_context(viewport={"width": width, "height": height})
        context.route_web_socket(re.compile("^wss:"), relay.take if relay else lambda _: None)  # without one, nobody answers
        page = context.new_page()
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
        priya.locator("button.send").click()
        expect(phone.locator("body")).to_contain_text("Hostel is optional")
        self.next.click()
        self.guide.get_by_role("button", name="Type it for Priya").click()
        expect(words).to_have_value("Message me on 98765 43210")
        priya.locator("button.send").click()
        expect(priya.locator(".composer .warn[role=alert]")).to_contain_text("Take out the phone number")
        self.next.click()
        priya.get_by_role("button", name="Call", exact=True).click()
        phone.get_by_role("button", name="Answer").click()
        phone.get_by_role("button", name="End call").click()
        priya.locator(".callbar.wrap >> text=Interested >> nth=0").click()
        priya.locator(".callbar.wrap .primary").click()
        self.next.click()
        kavita = page.frame_locator("iframe[name=kavita]")
        expect(kavita.locator("body")).to_contain_text("Is there a late fee?")
        kavita.get_by_role("button", name="Approve").first.click()
        self.next.click()
        expect(page.frame_locator("iframe[name=home]").locator("h1")).to_have_text("EduCRM opens only in the office")
        self.next.click()
        meera.get_by_role("button", name="Run the break-in test").click()
        expect(meera.get_by_text("20 of 20 attacks stopped")).to_be_visible(timeout=90000)
        meera.get_by_role("tab", name="Needs attention").click()
        expect(meera.get_by_text("Someone tried to open EduCRM from outside the office").first).to_be_visible()
        self.next.click()
        meera.get_by_label("What was lost?").select_option(label="PG counter 1")
        meera.get_by_role("button", name="Show who was affected").click()
        expect(meera.locator(".report")).to_contain_text("Draft report for the Data Protection Board")
        self.next.click()  # the last step asks a relay for a code, and none answers here
        expect(page.locator(".code")).to_contain_text("Use the phone here instead", timeout=20000)
        self.next.click()
        expect(self.guide).to_be_hidden()
        expect(priya.locator(".rail")).to_be_visible()  # the screens stay when the guide goes
        self.assertGreater(page.locator("#screens").bounding_box()["height"], 500)
        page.get_by_role("button", name="Guide", exact=True).click()
        expect(self.guide).to_be_visible()  # and it can come back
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

    def test_a_real_phone_joins_by_the_code(self):
        relay = Relay()
        page, priya, _, meera = self.open(1366, 680, relay, self.chrome)
        page.context.grant_permissions(["clipboard-read", "clipboard-write"])
        page.get_by_role("button", name="Use a real phone").click()
        expect(page.locator(".code svg")).to_be_visible()
        page.get_by_role("button", name="Copy the link").click()
        link = page.evaluate("navigator.clipboard.readText()")
        context = self.browser.new_context(viewport={"width": 390, "height": 780}, has_touch=True, **({} if self.engine == "firefox" else {"is_mobile": True}))
        self.addCleanup(context.close)
        context.route_web_socket(re.compile("^wss:"), relay.take)
        phone = context.new_page()
        phone.set_default_timeout(15000)
        phone.on("pageerror", lambda e: self.problems.append(str(e)))
        phone.goto(link)
        phone.get_by_role("button", name="Ask the college a question").click()
        expect(page.locator(".said")).to_have_text("1 phone has joined")
        form = phone.frame_locator("iframe[name=website]").locator("#form")
        form.get_by_label("Your name").fill("Rahul Guest")
        form.get_by_label("Mobile number", exact=True).fill("98765 43210")
        form.get_by_label("Your question").fill("Is there a gym on campus?")
        form.get_by_label("Yes", exact=True).check()
        form.get_by_label("You may contact me").check()
        form.get_by_role("button", name="Ask us").click()
        expect(phone.frame_locator("iframe[name=website]").locator(".thanks")).to_contain_text("In this demo it went to Priya Nair")
        row = priya.locator(".queue-row", has_text="Rahul Guest")
        row.click()
        expect(priya.locator(".timeline")).to_contain_text("Is there a gym on campus?")
        self.assertNotIn("43210", priya.locator("body").inner_text())
        phone.frame_locator("iframe[name=website]").get_by_role("link", name="Open your phone").click()
        mine = phone.frame_locator("iframe[name=phone]")
        expect(mine.locator(".screen header")).to_contain_text("Rahul Guest's phone")
        priya.get_by_role("button", name="Call", exact=True).click()
        mine.get_by_role("button", name="Answer").click()
        mine.get_by_role("button", name="End call").click()
        phone.get_by_role("button", name="Open EduCRM").click()
        expect(phone.frame_locator("iframe[name=home]").locator("h1")).to_have_text("EduCRM opens only in the office")
        self.assertLessEqual(phone.evaluate("document.documentElement.scrollWidth"), 390)
        # From the phone, the office door stays shut whatever it asks for, and the relay learns nothing.
        asked = """async ([door, method, target]) => new Promise((done) => window.educrm.ask("phone", { method, target, body: "{}" }, { start: done, piece() {}, done() {}, failed: () => done(0) }, door))"""
        for door, method, target in (("office", "POST", "/api/hello"), ("public", "POST", "/api/hello"), ("home", "POST", "/api/hello"), ("home", "GET", "/api/me"), ("public", "GET", "/hooks/whatsapp"), ("public", "POST", "/hooks/sms")):
            self.assertEqual(phone.evaluate(asked, [door, method, target]), 403, (door, method, target))
        self.assertFalse(any(word in relay.seen for word in (b"Rahul", b"43210", b"gym", b"/open/", b"phone-")))
        page.get_by_role("button", name="Disconnect all phones").click()
        expect(page.locator(".share")).to_have_count(0)
        page.locator("nav button", has_text="Meera").click()
        meera.locator(".rail a[data-screen=security]").click()
        expect(meera.get_by_text("Someone tried to open EduCRM from outside the office").first).to_be_visible()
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
