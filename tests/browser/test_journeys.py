"""Whole journeys in a real browser: office on one side, student's phone on the other.

Optional. Needs Playwright (`pip install playwright`) and Chrome:
    python -m unittest tests.browser.test_journeys
Set EDUCRM_BROWSER=msedge to use Microsoft Edge, and EDUCRM_SHOTS=folder to keep a screenshot of each step.
"""
import os
import re
import shutil
import socket
import tempfile
import unittest
from pathlib import Path

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    raise unittest.SkipTest("Playwright is not installed") from None

from educrm.config import Settings
from educrm.gateway.core import nice_date
from educrm.seed import seed
from educrm.serve import Doors
from educrm.system import EduCRM

SHOTS = os.environ.get("EDUCRM_SHOTS")
ARGS = ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-features=WebRtcHideLocalIpsWithMdns", "--no-sandbox"]


CONTRAST = """() => {
  const parse = (c) => { const n = c.match(/[\\d.]+/g).map(Number); return n.length < 4 ? [...n, 1] : n; };
  const light = ([r, g, b]) => [r, g, b].map((v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }).reduce((sum, v, i) => sum + v * [.2126, .7152, .0722][i], 0);
  const behind = (el) => { let [r, g, b, a] = [255, 255, 255, 1]; const chain = []; for (let e = el; e; e = e.parentElement) chain.unshift(e); for (const e of chain) { const s = getComputedStyle(e), c = parse(s.backgroundColor); [r, g, b] = [r, g, b].map((v, i) => v * (1 - c[3]) + c[i] * c[3]); if (s.backgroundImage !== "none") return null; } return [r, g, b]; };
  const out = [], walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) {
    const el = walk.currentNode.parentElement, text = walk.currentNode.textContent.trim(), box = el.getBoundingClientRect(), s = getComputedStyle(el);
    if (!text || !box.width || !box.height || s.visibility === "hidden" || el.closest("[aria-hidden=true], :disabled, option, noscript, .watermark") || !el.checkVisibility({ opacityProperty: true })) continue;
    const back = behind(el), size = parseFloat(s.fontSize), large = size >= 24 || (size >= 18.6 && Number(s.fontWeight) >= 700);
    if (!back) continue;
    const [a, b] = [light(parse(s.color)), light(back)].sort((x, y) => y - x), ratio = (a + .05) / (b + .05);
    if (ratio < (large ? 3 : 4.5)) out.push(`${text.slice(0, 40)}: ${ratio.toFixed(1)}`);
  }
  return [...new Set(out)].slice(0, 12);
}"""


def ports(n):
    held = [socket.socket() for _ in range(n)]
    for s in held:
        s.bind(("127.0.0.1", 0))
    found = [s.getsockname()[1] for s in held]
    for s in held:
        s.close()
    return found


class Journeys(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        cls.office, cls.public, cls.home = ports(3)
        cls.crm = EduCRM(Settings(data_dir=cls.dir, office_port=cls.office, public_port=cls.public, home_port=cls.home))
        cls.doors = Doors(cls.crm).__enter__()
        cls.play = sync_playwright().start()
        chrome, chosen = shutil.which("google-chrome") or shutil.which("chrome"), os.environ.get("EDUCRM_BROWSER")
        cls.browser = cls.play.chromium.launch(args=ARGS, **({"channel": chosen} if chosen else {"executable_path": chrome} if chrome else {}))

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.play.stop()
        cls.doors.__exit__()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        seed(self.crm)
        self.crm.gateway._calls.clear()
        self.doors.plan[0][0].sign_ins._seen.clear()  # these tests sign in faster than any person
        self.problems = []
        self.pc = self.context()
        page = self.page(self.pc)
        page.goto(f"http://localhost:{self.office}/#setup={self.crm.gate.new_setup_token()}")
        page.click("#cover button.primary")
        expect(page.locator(".demo-people")).to_be_visible()
        page.close()

    def tearDown(self):
        for context in list(self.browser.contexts):
            context.close()
        self.assertEqual(self.problems, [], "The browser reported errors")

    def context(self, **kw):
        return self.browser.new_context(viewport={"width": 1366, "height": 768}, **kw)

    def page(self, context):
        page = context.new_page()
        page.set_default_timeout(9000)
        page.on("pageerror", lambda e: self.problems.append(f"{page.url}: {e}"))
        page.on("console", lambda m: self.problems.append(m.text) if m.type == "error" and "status of 4" not in m.text else None)
        return page

    def sign_in(self, name, context=None, clock=False):
        page = self.page(context or self.pc)
        if clock:
            page.clock.install()
        page.goto(f"http://localhost:{self.office}/")
        page.click(f".demo-people button:has-text('{name}')")
        expect(page.locator(".rail")).to_be_visible()
        return page

    def phone(self, name):
        page = self.page(self.context())
        page.goto(f"http://localhost:{self.public}/phone#{name.replace(' ', '%20')}")
        expect(page.locator(".people [aria-current]")).to_contain_text(name)
        return page

    def shot(self, page, name):
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            page.wait_for_timeout(350)
            page.screenshot(path=f"{SHOTS}/{name}.png")

    # ---- the journeys -----------------------------------------------------------

    def test_a_whatsapp_question_is_answered_with_a_draft(self):
        office, phone = self.sign_in("Priya"), self.phone("Aarav Sharma")
        expect(office.locator(".student-head h1")).to_have_text("Aarav Sharma")
        phone.fill(".write textarea", "Also, is there wifi in the hostel? My other number is 55555 02020")
        phone.click(".write button")
        expect(office.locator(".timeline .entry").last).to_contain_text("is there wifi in the hostel")
        expect(office.locator(".timeline .entry").last.locator(".words .bar")).to_have_count(1)
        self.assertNotIn("02020", office.content())
        expect(office.locator(".gaps")).to_contain_text("One question has no ready answer")
        office.click("text=Draft a reply")
        words = office.locator(".composer textarea")
        expect(words).to_have_value(re.compile("₹1,35,000"))
        self.assertNotIn("wifi", words.input_value())
        self.shot(office, "01-draft")
        office.click("text=Say you will check")
        expect(words).to_have_value(re.compile(r"wifi in the hostel\?” I will check and tell you \w+\. Shall I call you"))
        expect(office.locator(".gaps")).to_contain_text("One question has no ready answer")  # a promise is not an answer
        office.click(".composer .send")
        expect(phone.locator(".chat li").last).to_contain_text("₹1,35,000")
        expect(office.locator(".next")).to_contain_text("Still to answer: “Is there wifi in the hostel?”")
        office.fill(".composer textarea", "Yes Aarav, every hostel room has wifi.")
        expect(office.locator(".gaps")).to_contain_text("Your reply covers everything they asked")
        office.click(".composer .send")
        expect(office.locator(".next")).to_contain_text(re.compile("follow-up", re.I))
        expect(office.locator(".gaps")).to_be_hidden()
        self.shot(phone, "02-phone")

    def test_one_written_answer_serves_every_student(self):
        office, phone, lead = self.sign_in("Priya"), self.phone("Aarav Sharma"), self.sign_in("Kavita")
        phone.fill(".write textarea", "Is there wifi in the hostel?")
        phone.click(".write button")
        office.click("text=Write an answer")
        expect(office.locator("dialog input").first).to_have_value("Is there wifi in the hostel?")
        office.fill("dialog textarea >> nth=0", "Yes, every hostel room has free wifi.")
        self.shot(office, "28-answer")
        office.click("dialog button.primary")
        expect(office.locator(".composer textarea")).to_have_value("Yes, every hostel room has free wifi.")
        expect(lead.locator("#to-approve")).to_have_text("2")
        lead.click(".rail a[data-screen=answers]")
        self.shot(lead, "29-answers")
        lead.click(".alert:has-text('free wifi') >> text=Approve")
        expect(lead.locator("#to-approve")).to_have_text("1")
        expect(lead.locator(".book")).to_contain_text("free wifi")
        expect(lead.locator(".unanswered")).not_to_contain_text("wifi")
        other = self.phone("Harpreet Gill")
        other.fill(".write textarea", "Hostel me wifi hai kya?")
        other.click(".write button")
        office.click(".queue-row:has-text('Harpreet Gill')")
        expect(office.locator(".timeline .entry").last).to_contain_text("Hostel me wifi hai kya?")
        expect(office.locator(".gaps")).to_be_hidden()
        office.click("text=Draft a reply")
        expect(office.locator(".composer textarea")).to_have_value(re.compile("every hostel room has free wifi"))
        lead.click(".book tr:has-text('free wifi') >> text=Remove")
        lead.click("dialog .danger")
        expect(lead.locator(".book")).not_to_contain_text("free wifi")

    def test_the_highlighted_step_writes_the_draft_in_one_click(self):
        office = self.sign_in("Priya", clock=True)
        office.click(".next button:has-text('Write a reply')")
        last_date = nice_date(self.crm.db.value("SELECT deadline FROM programmes WHERE name='MBA'"))
        expect(office.locator(".composer textarea")).to_have_value(re.compile(last_date))
        office.fill(".composer textarea", "My own words")
        office.click(".next button:has-text('Write a reply')")
        office.wait_for_timeout(500)
        expect(office.locator(".composer textarea")).to_have_value("My own words")  # never overwritten
        # The page stays open for a while: every waiting time moves on, and the keyboard keeps its place.
        expect(office.locator(".next")).to_contain_text(re.compile(r"waited 1\d minutes"))
        rows = office.locator(".queue-row:has(.wait)")
        rows.first.focus()
        office.keyboard.press("Tab")
        office.clock.fast_forward("10:40")
        expect(office.locator(".next")).to_contain_text(re.compile(r"waited 2\d minutes"))
        expect(rows.nth(1)).to_be_focused()
        for row in rows.all():
            beside, sentence = row.locator(".wait").inner_text(), row.locator(".why").inner_text()
            self.assertEqual(re.findall(r"\d+", beside), re.findall(r"\d+", sentence), f"{beside}, but: {sentence}")
        rows.nth(1).click()  # this computer's clock now differs from the server's, and the page puts that right
        expect(office.locator(".student-head h1")).to_have_text("Harpreet Gill")

    def test_half_a_laptop_screen_beside_the_phone(self):
        office, phone = self.sign_in("Priya"), self.phone("Aarav Sharma")
        office.set_viewport_size({"width": 850, "height": 650})
        expect(office.locator(".facts")).to_be_hidden()
        expect(office.locator(".student-head .bar").first).to_be_visible()
        office.click("button:has-text('Write a reply')")  # the reply box grows, and his message stays in sight above it
        words = office.locator(".composer textarea")
        expect(words).to_have_value(re.compile("₹1,35,000"))
        expect(office.locator(".timeline .entry").last).to_be_in_viewport(ratio=0.95)
        words.fill("Message me on 98765 43210")
        office.click(".composer .send")
        notice, box = office.locator(".composer .warn[role=alert]"), office.locator(".composer textarea")
        expect(notice).to_be_in_viewport(ratio=1)
        self.assertLess(abs(notice.bounding_box()["y"] + notice.bounding_box()["height"] - box.bounding_box()["y"]), 20, "The notice stands beside the words it is about")
        self.shot(office, "half-screen")
        office.click(".brief >> text=Details")
        expect(office.locator(".facts")).to_contain_text("Came through")
        expect(office.locator(".facts")).to_be_visible()
        office.keyboard.press("Escape")
        expect(office.locator(".facts")).to_be_hidden()
        office.set_viewport_size({"width": 700, "height": 650})  # narrower still: the list steps aside too
        expect(office.locator(".queue")).to_be_hidden()
        office.click("text=My list")
        office.keyboard.press("Escape")
        expect(office.locator(".queue")).to_be_hidden()
        office.click("text=My list")
        office.click(".queue-row:has-text('Aarav')")  # the one already open
        expect(office.locator(".queue")).to_be_hidden()
        office.click("text=My list")
        office.click(".queue-row:has-text('Harpreet')")
        expect(office.locator(".student-head h1")).to_have_text("Harpreet Gill")
        expect(office.locator(".queue")).to_be_hidden()
        phone.set_viewport_size({"width": 430, "height": 700})
        phone.locator(".pick select").select_option(index=2)
        expect(phone.locator(".phone header")).to_contain_text("Harpreet Gill")

    def test_a_personal_number_cannot_be_sent(self):
        office = self.sign_in("Priya")
        office.fill(".composer textarea", "Message me on 98765 43210")
        office.click(".composer .send")
        problem = office.locator(".composer .warn[role=alert]")
        expect(problem).to_contain_text("Take out the phone number")
        self.shot(office, "03-blocked")
        office.fill(".composer textarea", "Message me here instead")
        expect(problem).to_be_hidden()

    def test_the_timeline_can_show_one_channel(self):
        office = self.sign_in("Priya")
        ways = office.locator(".ways button")
        expect(ways).to_have_count(9)  # all, and eight ways to reach the office
        office.locator(".ways button", has_text="Email").click()
        expect(office.locator(".timeline .entry")).to_have_count(2)
        ways.first.click()
        expect(office.locator(".timeline .entry").last).to_contain_text("is hostel compulsory")

    def test_a_call_leaves_the_send_button_free(self):
        office, phone = self.sign_in("Priya"), self.phone("Aarav Sharma")
        office.click(".student-head button:has-text('Call')")
        expect(office.locator(".callbar")).to_be_visible()
        bar, send = office.locator(".callbar").bounding_box(), office.locator(".composer .send").bounding_box()
        self.assertTrue(bar["y"] >= send["y"] + send["height"] or bar["x"] >= send["x"] + send["width"], "The call bar covers Send")
        phone.get_by_role("button", name="Decline").click()

    def test_the_front_desk_hides_the_number_once_it_is_typed(self):
        office = self.sign_in("Priya")
        office.goto(f"http://localhost:{self.office}/#/desk")
        number = office.get_by_label("Mobile number", exact=True)
        number.fill("55555 03030")
        office.get_by_label("Name", exact=True).focus()
        self.assertEqual(number.evaluate("(e) => getComputedStyle(e).webkitTextSecurity"), "disc")

    def test_calls_in_both_directions(self):
        office, phone = self.sign_in("Priya"), self.phone("Aarav Sharma")
        office.click(".student-head .primary")
        expect(office.locator(".callbar")).to_contain_text("Ringing")
        expect(phone.locator(".ring")).to_be_visible()
        self.shot(phone, "04-ringing")
        phone.click(".ring .green")
        expect(office.locator(".callbar.live")).to_be_visible()
        office.wait_for_timeout(1200)
        self.shot(office, "05-live-call")
        office.click(".callbar .danger")
        expect(office.locator(".callbar.wrap")).to_be_visible()
        office.click(".callbar.wrap >> text=Interested >> nth=0")
        office.fill(".callbar.wrap input", "Will apply after the loan is approved")
        office.click(".callbar.wrap >> text=In 3 days")
        self.shot(office, "06-wrap-up")
        office.click(".callbar.wrap .primary")
        expect(office.locator(".callbar")).to_have_count(0)
        expect(office.locator(".timeline .entry").last).to_contain_text("Will apply after the loan")
        phone.click(".apps button:has-text('Phone')")
        phone.click(".dial .green")
        expect(office.locator(".callbar.ringing")).to_contain_text("Aarav Sharma")
        self.shot(office, "07-incoming")
        office.click(".callbar .answer")
        expect(phone.locator(".dial .time")).to_be_visible()
        phone.click(".dial .red")
        expect(office.locator(".callbar.wrap")).to_be_visible()

    def test_every_word_can_be_read(self):
        """Text must stand out from its background (WCAG AA: 4.5 to 1, or 3 to 1 for large text)."""
        phone, office, manager = self.phone("Aarav Sharma"), self.sign_in("Priya"), self.sign_in("Meera")
        faint = {}
        for name, page, steps in (("phone", phone, [f".apps button:has-text('{x}')" for x in ("WhatsApp", "SMS", "Email", "Phone")]),
                                  ("office", office, [f".rail a[data-screen={x}]" for x in ("day", "pipeline", "answers", "desk")]),
                                  ("manager", manager, [f".rail a[data-screen={x}]" for x in ("overview", "team", "answers", "setup", "security")])):
            for step in steps:
                page.click(step)
                page.wait_for_timeout(500)
                found = page.evaluate(CONTRAST)
                if found:
                    faint[f"{name} {step}"] = found
        self.assertEqual(faint, {})

    def test_a_video_call_connects_and_is_timed(self):
        office, phone = self.sign_in("Priya"), self.phone("Aarav Sharma")
        office.click(".student-head button:has-text('Video')")
        office.click(".menu button:has-text('WhatsApp')")
        expect(phone.locator("a:has-text('Join the video call')")).to_be_visible()
        with phone.context.expect_page() as opened:
            phone.click("a:has-text('Join the video call')")
        student = opened.value
        student.on("pageerror", lambda e: self.problems.append(str(e)))
        student.click("text=Join the call")
        expect(office.locator(".video-room .time")).to_have_text(re.compile(r"0:0[1-9]"), timeout=15000)
        for page, who in ((office, "office"), (student, "student")):
            size = page.locator(".picture video").first.evaluate("v => v.videoWidth * v.videoHeight")
            self.assertGreater(size, 0, f"The {who} side shows no picture")
        self.shot(office, "08-video-office")
        self.shot(student, "09-video-student")
        office.click(".video-room .danger")
        expect(student.locator("h1")).to_have_text("The call has ended")
        office.click(".callbar.wrap >> text=Interested >> nth=0")
        office.click(".callbar.wrap .primary")
        expect(office.locator(".timeline .entry").last).to_contain_text("Video call with Priya")

    def test_web_chat_becomes_a_lead_and_answers_live(self):
        visitor, lead = self.page(self.context()), self.sign_in("Kavita")
        visitor.goto(f"http://localhost:{self.public}/")
        visitor.click(".chat-open")
        visitor.fill(".chat-panel [data-key=name] input", "Nisha Verghese")
        visitor.fill(".chat-panel [data-key=phone] input", "55555 03030")
        visitor.select_option(".chat-panel select", label="MBA")
        visitor.check(".chat-panel input[value=yes]")
        visitor.check(".chat-panel .agree input")
        visitor.click(".chat-panel form .button")
        visitor.fill(".chat-panel .write input", "Is there a scholarship?")
        visitor.click(".chat-panel .write button")
        expect(visitor.locator(".chat-panel .mine")).to_contain_text("scholarship")
        sid = self.crm.db.value("SELECT id FROM students WHERE name='Nisha Verghese'")
        lead.goto(f"http://localhost:{self.office}/#/student/{sid}")
        expect(lead.locator(".timeline")).to_contain_text("Is there a scholarship?")
        expect(lead.locator(".composer [aria-selected=true]")).to_contain_text("Web chat")
        lead.click("text=Draft a reply")
        expect(lead.locator(".composer textarea")).to_have_value(re.compile("25%"))
        lead.click(".composer .send")
        expect(visitor.locator(".said li").last).to_contain_text("25%")
        self.shot(visitor, "10-web-chat")
        self.shot(lead, "11-web-chat-office")

    def test_a_walk_in_tells_the_counsellor(self):
        priya, desk = self.sign_in("Priya"), self.sign_in("Kavita")
        desk.click(".rail a[data-screen=desk]")
        desk.fill("input[type=tel] >> nth=0", "5555501007")
        desk.fill("input[type=text] >> nth=0", "Sneha")
        desk.click("text=Check in >> nth=-1")
        expect(desk.locator(".ticket")).to_contain_text("Priya has been told")
        self.shot(desk, "12-front-desk")
        expect(priya.locator(".queue-row").first).to_contain_text("At the front desk now")
        priya.click(".queue-row >> nth=0")
        expect(priya.locator(".next")).to_contain_text("At the front desk now")
        self.shot(priya, "13-at-the-desk")
        priya.click("text=I am with them now")
        expect(priya.locator(".next")).not_to_contain_text("At the front desk now")

    def test_a_parent_opens_the_way_for_a_minor(self):
        ananya_page, parent = self.page(self.pc), self.phone("Moushumi Ghosh")
        ananya_page.goto(f"http://localhost:{self.office}/")
        ananya_page.fill("#login", "ananya")
        ananya_page.fill("#password", "demo2026")
        ananya_page.click("text=Open the register")
        ananya_page.click(".queue-row:has-text('Ishita Ghosh')")
        expect(ananya_page.locator(".student-head .primary")).to_be_disabled()
        self.shot(ananya_page, "14-minor-locked")
        parent.click(".apps button:has-text('SMS')")
        with parent.context.expect_page() as opened:
            parent.click("text=Open the permission page")
        page = opened.value
        page.click(".answers .button >> nth=0")
        expect(page.locator(".wrong")).to_contain_text("Tick the box")
        page.check(".agree input")
        self.shot(page, "15-permission")
        page.click(".answers .button >> nth=0")
        expect(page.locator("h1")).to_contain_text("Thank you")
        expect(ananya_page.locator(".student-head .primary")).to_be_enabled()

    def test_the_pipeline_moves_by_drag_and_can_be_undone(self):
        office = self.sign_in("Priya")
        office.click(".rail a[data-screen=pipeline]")
        slip = office.locator(".slip:has-text('Aarav Sharma')")
        slip.drag_to(office.locator(".column").nth(3))
        expect(office.locator(".column").nth(3)).to_contain_text("Aarav Sharma")
        office.click(".toast .link")
        expect(office.locator(".column").nth(2)).to_contain_text("Aarav Sharma")

    def test_a_new_computer_waits_for_approval_and_home_is_refused(self):
        manager, laptop = self.sign_in("Meera"), self.page(self.context())
        laptop.goto(f"http://localhost:{self.home}/")
        expect(laptop.locator("h1")).to_have_text("EduCRM opens only in the office")
        self.shot(laptop, "16-from-home")
        laptop.goto(f"http://localhost:{self.office}/")
        expect(laptop.locator("h1")).to_have_text("This computer is not registered")
        laptop.fill("#cover input", "Counter 9")
        laptop.click("#cover button.primary")
        code = laptop.locator(".code").inner_text()
        self.shot(laptop, "17-waiting")
        manager.click(".rail a[data-screen=security]")
        expect(manager.locator(".alert.new .code")).to_have_text(code)
        self.shot(manager, "18-approve")
        manager.click(".alert.new .primary")
        expect(laptop.locator(".demo-people")).to_be_visible()

    def test_manager_screens_and_the_break_in_test(self):
        manager = self.sign_in("Meera")
        expect(manager.locator(".chart")).to_be_visible()
        self.shot(manager, "19-overview")
        manager.click(".rail a[data-screen=security]")
        manager.click("[role=tab]:has-text('Break-in test')")
        manager.click("text=Run the break-in test")
        expect(manager.locator(".verdict")).to_have_text("20 of 20 attacks stopped.", timeout=20000)
        self.shot(manager, "20-break-in")
        manager.click("[role=tab]:has-text('Log')")
        manager.click("text=Check for tampering")
        expect(manager.locator(".verdict")).to_contain_text("None was changed or removed")
        self.shot(manager, "21-log")
        manager.click("[role=tab]:has-text('Lost computer')")
        manager.select_option(".security select", label="PG counter 1")
        manager.click("text=Show who was affected")
        expect(manager.locator(".report")).to_contain_text("No phone number or email address was exposed")
        self.shot(manager, "22-lost-computer")
        sid = self.crm.db.value("SELECT id FROM students WHERE name='Sneha Patil'")
        manager.goto(f"http://localhost:{self.office}/#/student/{sid}")
        expect(manager.locator(".ask-why")).to_be_visible()
        manager.click("text=Complaint")
        expect(manager.locator(".student-head h1")).to_have_text("Sneha Patil")
        expect(manager.locator(".composer")).to_be_hidden()

    def test_the_demo_starts_again_with_every_screen_open(self):
        office, meera, phone = self.sign_in("Priya"), self.sign_in("Meera"), self.phone("Aarav Sharma")
        phone.fill(".write textarea", "Is there wifi in the hostel?")
        phone.click(".write button")
        expect(office.locator(".timeline .entry").last).to_contain_text("Is there wifi")
        meera.click(".rail .me")
        meera.click("text=Start the demo again")
        meera.click("dialog button:has-text('Start again')")
        for page, name in ((meera, "Meera"), (office, "Priya")):  # both go back to the sign-in page by themselves, and both can return
            page.click(f".demo-people button:has-text('{name}')")
            expect(page.locator(".rail")).to_be_visible()
        expect(office.locator(".timeline .entry").last).to_contain_text("hostel compulsory")
        expect(phone.locator(".chat li").last).to_contain_text("hostel compulsory")
        phone.fill(".write textarea", "Is there a gym?")
        phone.click(".write button")
        expect(office.locator(".timeline .entry").last).to_contain_text("Is there a gym?")

    def test_setup_adds_a_person_and_edits_a_fee(self):
        manager = self.sign_in("Meera")
        manager.click(".rail a[data-screen=setup]")
        expect(manager.locator(".setup .overview")).to_be_visible()
        self.shot(manager, "25-setup")
        manager.click("[role=tab]:has-text('People')")
        manager.click("text=Add a person")
        manager.fill("dialog input >> nth=0", "Farah Sheikh")
        manager.fill("dialog input >> nth=1", "farah")
        manager.fill("dialog input[type=password]", "first-password")
        self.shot(manager, "26-add-person")
        manager.click("dialog button.primary")
        expect(manager.locator("tr:has-text('Farah Sheikh')")).to_be_visible()
        manager.click("[role=tab]:has-text('Programmes')")
        manager.click("tr:has-text('M.Com') .link")
        manager.fill("dialog input[type=number] >> nth=0", "175000")
        manager.click("dialog button.primary")
        expect(manager.locator("tr:has-text('M.Com')")).to_contain_text("1,75,000")
        self.shot(manager, "27-programmes")

    def test_removing_a_computer_closes_its_screen_at_once(self):
        manager, other = self.sign_in("Meera"), self.context()
        page = self.page(other)
        page.goto(f"http://localhost:{self.office}/#setup={self.crm.gate.new_setup_token()}")
        page.fill("#cover input", "Stolen laptop")
        page.click("#cover button.primary")
        page.click(".demo-people button:has-text('Kavita')")
        expect(page.locator(".rail")).to_be_visible()
        manager.click(".rail a[data-screen=security]")
        manager.click("[role=tab]:has-text('Lost computer')")
        manager.select_option(".security select", label="Stolen laptop")
        manager.click("text=Show who was affected")
        manager.click("text=Shut it out now")
        expect(page.locator("#cover h1")).to_have_text("This computer is not registered")
        expect(manager.locator(".report")).to_contain_text("can no longer open EduCRM")

    def test_lock_find_and_team_moves(self):
        office = self.sign_in("Priya")
        office.keyboard.press("/")
        office.fill("dialog input", "5555501007")
        expect(office.locator(".found button")).to_contain_text("Sneha Patil")
        self.shot(office, "23-find")
        office.keyboard.press("Enter")
        expect(office.locator(".student-head h1")).to_have_text("Sneha Patil")
        office.click(".rail .me")
        office.click("text=Lock the screen")
        expect(office.locator("#cover h1")).to_have_text("Locked")
        office.reload()
        expect(office.locator("#cover h1")).to_have_text("Locked")
        expect(office.locator("#cover")).to_contain_text("Priya Nair")
        office.fill("#cover input", "demo2026")
        office.click("text=Unlock")
        expect(office.locator("#cover")).to_have_count(0)
        expect(office.locator(".student-head h1")).to_have_text("Sneha Patil")
        lead = self.sign_in("Kavita")
        lead.check(".lines input >> nth=0")
        lead.select_option(".pick-bar select", label="Sana Shaikh")
        self.shot(lead, "24-team")
        lead.click(".pick-bar .primary")
        expect(lead.locator(".toast")).to_contain_text("1 student moved")


if __name__ == "__main__":
    unittest.main()
