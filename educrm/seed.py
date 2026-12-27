"""Synthetic data for demos and tests.

Every person here is invented. Phone numbers use +91 55555 xxxxx, which no Indian
operator can route, and addresses use the reserved .example domain, so nothing in
this file can reach a real person. The same seed always gives the same people;
times are set relative to now so the demo always looks like today.
"""
from __future__ import annotations

import base64
import json
import random
from datetime import datetime, timedelta

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from .answers import asked_in
from .assist import Assist
from .db import now
from .gate import MINUTE, Gate, add_staff
from .gateway import tariffs
from .gateway.calls import SORRY
from .gateway.core import nice_date, rupees

HOUR, DAY = 60 * MINUTE, 24 * 60 * MINUTE
DEMO_PASSWORD = "demo2026"

STAFF = [
    # login, name, role, team, languages
    ("meera", "Meera Krishnan", "manager", None, ["English", "Tamil"]),
    ("kavita", "Kavita Rao", "lead", 2, ["English", "Hindi", "Kannada"]),
    ("arjun", "Arjun Mehta", "lead", 1, ["English", "Hindi", "Gujarati"]),
    ("priya", "Priya Nair", "counsellor", 2, ["English", "Hindi", "Malayalam"]),
    ("rohit", "Rohit Verma", "counsellor", 2, ["English", "Hindi", "Punjabi"]),
    ("sana", "Sana Shaikh", "counsellor", 2, ["English", "Hindi", "Urdu", "Marathi"]),
    ("karthik", "Karthik Iyer", "counsellor", 2, ["English", "Tamil", "Kannada"]),
    ("neha", "Neha Joshi", "counsellor", 1, ["English", "Hindi", "Gujarati", "Marathi"]),
    ("imran", "Imran Ali", "counsellor", 1, ["English", "Hindi", "Urdu", "Telugu"]),
    ("ananya", "Ananya Das", "counsellor", 1, ["English", "Bengali", "Hindi"]),
    ("vikram", "Vikram Gowda", "counsellor", 1, ["English", "Kannada", "Telugu"]),
]

PROGRAMMES = [
    # name, level, duration, fee, hostel, deadline in days, eligibility, scholarship
    ("MBA", "Postgraduate", "2 years", 620000, 135000, 20, "any degree with 50% and a CAT, XAT, MAT or CMAT score", "CAT 80 percentile and above gets 25% off tuition"),
    ("MBA Business Analytics", "Postgraduate", "2 years", 680000, 135000, 20, "any degree with 50%, maths in class 12, and a CAT, XAT, MAT or CMAT score", "CAT 85 percentile and above gets 30% off tuition"),
    ("M.Com", "Postgraduate", "2 years", 160000, 110000, 48, "a commerce degree with 50%", "a first class degree gets 15% off tuition"),
    ("BBA", "Undergraduate", "3 years", 285000, 110000, 34, "class 12 with 55%", "85% and above in class 12 gets 40% off tuition"),
    ("BCA", "Undergraduate", "3 years", 240000, 110000, 34, "class 12 with 50% and maths or computer science", "85% and above in class 12 gets 40% off tuition"),
    ("B.Com Honours", "Undergraduate", "3 years", 195000, 110000, 48, "class 12 commerce with 55%", "90% and above in class 12 gets 50% off tuition"),
]

TEMPLATES = [
    ("Programme details", "English", "Details", "Hi {name}, thank you for your interest in {programme} at {institute}. The fee is {fee} a year for {duration}. Last date to apply: {deadline}. Reply here with any question. {counsellor}"),
    ("Deadline reminder", "English", "Reminder", "Hi {name}, the last date to apply for {programme} at {institute} is {deadline}. Need help with the form? Reply here. {counsellor}"),
    ("Missed you", "English", "Follow-up", "Hi {name}, I tried to call you about {programme}. When is a good time to talk? {counsellor}, {institute}"),
    ("Documents needed", "English", "Application", "Hi {name}, to complete your {programme} application please keep your mark sheets, photo ID and a passport photo ready. {counsellor}, {institute}"),
    ("Visit confirmed", "English", "Visit", "Hi {name}, your campus visit at {institute} is confirmed. Ask for {counsellor} at the front desk."),
    ("कार्यक्रम की जानकारी", "Hindi", "Details", "नमस्ते {name}, {institute} में {programme} की फीस {fee} प्रति वर्ष है। आवेदन की अंतिम तिथि {deadline} है। कोई प्रश्न हो तो यहीं लिखें। {counsellor}"),
    ("अंतिम तिथि", "Hindi", "Reminder", "नमस्ते {name}, {programme} के लिए आवेदन की अंतिम तिथि {deadline} है। फ़ॉर्म में मदद चाहिए तो यहीं लिखें। {counsellor}"),
]

DEVICES = ["Manager cabin", "PG counter 1", "PG counter 2", "PG counter 3", "PG counter 4", "UG counter 1", "UG counter 2", "UG counter 3", "UG counter 4", "Front desk"]

PLACES = {
    "Hindi": (["Delhi", "Lucknow", "Patna", "Jaipur", "Bhopal", "Kanpur", "Ranchi"],
              ["Aditya", "Riya", "Saurabh", "Pooja", "Nikhil", "Shreya", "Ankit", "Kritika", "Mohit", "Sakshi", "Rahul", "Tanya", "Gaurav", "Nidhi", "Yash", "Muskan"],
              ["Mishra", "Tiwari", "Yadav", "Saxena", "Chauhan", "Srivastava", "Rawat", "Pandey", "Jain", "Agarwal"]),
    "Bengali": (["Kolkata", "Siliguri", "Durgapur", "Asansol"], ["Arnab", "Debjani", "Souvik", "Rituparna", "Subhajit", "Moumita", "Anirban", "Payel"], ["Banerjee", "Mukherjee", "Sarkar", "Dutta", "Bose", "Roy"]),
    "Kannada": (["Mysuru", "Hubballi", "Bengaluru", "Mangaluru"], ["Chethan", "Kavya", "Naveen", "Ashwini", "Darshan", "Bhavana", "Prajwal", "Sahana"], ["Gowda", "Hegde", "Shetty", "Bhat", "Patil", "Murthy"]),
    "Tamil": (["Chennai", "Coimbatore", "Madurai", "Salem"], ["Karthika", "Sudharsan", "Nivetha", "Vignesh", "Harini", "Pradeep", "Abinaya", "Surya"], ["Raman", "Subramanian", "Natarajan", "Selvam", "Murugan"]),
    "Telugu": (["Hyderabad", "Vijayawada", "Visakhapatnam", "Warangal"], ["Sai Teja", "Lavanya", "Harsha", "Mounika", "Rakesh", "Swathi", "Praneeth", "Keerthi"], ["Reddy", "Rao", "Naidu", "Chowdary", "Varma"]),
    "Marathi": (["Pune", "Nagpur", "Nashik", "Mumbai"], ["Omkar", "Rutuja", "Siddhesh", "Vaishnavi", "Tejas", "Gauri", "Shubham", "Mrunal"], ["Kulkarni", "Deshmukh", "Jadhav", "Pawar", "Shinde", "Kale"]),
    "Malayalam": (["Kochi", "Thrissur", "Kozhikode"], ["Anjali", "Sreejith", "Meenakshi", "Jithin", "Athira", "Nandakumar", "Aswathy"], ["Nambiar", "Pillai", "Kurup", "Varghese", "Warrier"]),
    "Punjabi": (["Amritsar", "Ludhiana", "Jalandhar"], ["Gurleen", "Manpreet", "Jaskaran", "Navjot", "Arshdeep", "Kirandeep"], ["Sandhu", "Dhillon", "Sidhu", "Grewal", "Bedi"]),
    "Urdu": (["Lucknow", "Aligarh", "Hyderabad"], ["Sameer", "Aafreen", "Faizan", "Nida", "Zaid", "Hiba"], ["Siddiqui", "Ansari", "Rizvi", "Hashmi", "Kidwai"]),
    "Gujarati": (["Ahmedabad", "Surat", "Vadodara", "Rajkot"], ["Dhruvi", "Jay", "Hetal", "Parth", "Khushi", "Mihir"], ["Patel", "Shah", "Trivedi", "Desai", "Modha"]),
    "English": (["Bengaluru", "Kochi", "Mumbai", "Guwahati", "Panaji", "Shillong", "Chandigarh"], ["Joel", "Maria", "Farhan", "Zoya", "Aman", "Simran", "Rohan", "Ishaan", "Alisha", "Kevin", "Leah", "Dev", "Tara", "Neil", "Rhea", "Arnav", "Naina", "Kunal"], ["Thomas", "Fernandes", "Sethi", "D'Souza", "Kapoor", "George", "Baruah", "Malhotra", "Lobo", "Anand", "Pinto", "Bakshi"]),
}

QUESTIONS = {
    "fees": ["What is the fee for {p}?", "Fees kitni hai {p} ki?", "Can I pay the fee in instalments?", "Please share the full fee structure", "Is there any EMI option for the fee?"],
    "hostel": ["Is hostel available for girls?", "Is hostel compulsory in first year?", "Hostel me single room milega?", "How far is the hostel from the campus?"],
    "scholarship": ["Is there any scholarship?", "I scored well in my exams. Any scholarship for {p}?", "Does the scholarship cover all years?"],
    "deadline": ["What is the last date to apply?", "Kab tak apply kar sakte hain?", "Is the deadline likely to be extended?"],
    "eligibility": ["What is the cut off for {p}?", "Am I eligible with 58%?", "Is work experience needed?"],
    "documents": ["Which documents do I need to upload?", "My transcript will come next week, is that ok?", "Do I need a migration certificate now?"],
    "placements": ["How are the placements?", "Which companies came last year?", "What is the average package?"],
    "loan": ["Do you help with an education loan?", "Which bank gives the loan?"],
    "visit": ["Can I visit the campus this Saturday?", "Can my parents come and see the campus?"],
}
ANSWERS = [
    # question, other ways of asking it, answer, answer in Hindi, who wrote it, who approved it
    ("Can I pay the fee in instalments?", ["Is there any EMI option for the fee?", "Fees kist me de sakte hain?"], "Yes, you can pay each year's fee in two parts, in July and January, at no extra cost.",
     "हाँ, हर साल की फीस जुलाई और जनवरी में दो किस्तों में दे सकते हैं। इसका अलग से कोई खर्च नहीं है।", "priya", "kavita"),
    ("Is hostel available for girls?", ["Is there a separate hostel for girls?", "Is the hostel safe for girls?"], "Yes, girls have their own hostel block, with a warden and a guard day and night.", "", "sana", "kavita"),
    ("Can I get a single room in the hostel?", ["Hostel me single room milega?"], "There are a few single rooms, for \u20b940,000 a year more. Tell us early and we will note your request.", "", "rohit", "kavita"),
    ("How far is the hostel from the campus?", ["Is the hostel inside the campus?", "Where is the hostel?"], "The hostel is on the campus, five minutes on foot from the classrooms.", "", "neha", "arjun"),
    ("Does the scholarship cover all years?", ["Is the scholarship for both years?"], "The scholarship continues every year if you score 60% or more in that year's exams.", "", "karthik", "kavita"),
    ("Is the deadline likely to be extended?", [], "The last date is not usually extended, so please apply before it.", "", "imran", "arjun"),
    ("Is work experience needed?", ["Can freshers apply?"], "No, most students join straight after their degree. Work experience helps in the interview.", "", "sana", "kavita"),
    ("Can I send my transcript later?", ["My transcript will come next week, is that ok?"], "Yes, apply now and upload the transcript as soon as it arrives.", "", "priya", "kavita"),
    ("Do I need a migration certificate now?", [], "Not now. Bring your migration certificate when classes start.", "", "vikram", "arjun"),
    ("How do I apply?", ["Apply kaise karu?", "What is the admission process?"], "You can apply on our website in about ten minutes. Keep your mark sheets ready.", "", "ananya", "arjun"),
    ("Can I pay the application fee by UPI?", ["Can I pay by UPI?"], "Yes, UPI works. The payment page shows a QR code at the last step.", "", "priya", "kavita"),
    ("Which documents do I need?", ["What documents are required for admission?", "Please send the list of documents", "Which papers should I keep ready?", "Do I have to upload my class 10 marksheet?", "Do I need a photo ID?",
                                    "What certificates should I bring?", "What should I bring for admission?", "What documents are needed?", "Which papers have to be uploaded?", "Kaunse documents chahiye?", "Kagaz kaun se chahiye?", "कौन से दस्तावेज़ चाहिए?", "कौन से कागज़ लगेंगे?", "कौन से डॉक्यूमेंट चाहिए?"],
     "Please keep your mark sheets, photo ID and a passport photo ready. You can upload them with the application.", "कृपया अपनी मार्कशीट, फोटो पहचान पत्र और एक फोटो तैयार रखें।", "sana", "kavita"),
    ("Can I get an education loan?", ["Do you help with a bank loan?", "Is loan facility available?", "How can I apply for an education loan?", "Loan milega kya?", "Do you have tie ups with banks?", "Bank se loan kaise milega?", "क्या लोन मिल सकता है?", "क्या पढ़ाई के लिए लोन मिल जाएगा?"],
     "Our partner banks can help with an education loan. We can send you the list of papers they ask for.", "हमारे सहयोगी बैंक शिक्षा ऋण में मदद करते हैं। बैंकों की सूची आपको भेज सकते हैं।", "rohit", "arjun"),
    ("How are the placements?", ["Can I see the placement report?", "How many students got placed?", "Which companies come for placements?", "What is the placement record?", "Placement kaisa hai?", "Who are the top recruiters?", "प्लेसमेंट कैसा है?"],
     "Our latest placement report names every company and package. It is on our website, and we can go through it with you on a call.", "हमारी नई प्लेसमेंट रिपोर्ट वेबसाइट पर है। उसमें हर कंपनी और पैकेज का नाम है।", "neha", "kavita"),
    ("Is there a late fee?", [], "Yes, \u20b9500 for each week after the due date.", "", "rohit", None),
]
CURIOUS = ["Is there a gym on campus?", "Do you have a sports quota?", "Is there a gym?", "Is the course approved by AICTE?", "Can I change my course after the first year?"]  # nobody has answered these yet
CALL_NOTES = {
    "Interested": ["Clear about the programme. Wants to talk to parents first.", "Comparing us with two other colleges. Asked about placements.", "Ready to apply. Will start the form tonight.", "Liked the curriculum. Wants a campus visit."],
    "Wants details": ["Asked for the fee breakup by email.", "Wants the hostel details before deciding.", "Asked for the scholarship slabs."],
    "Call back later": ["In class. Free after 5 pm.", "Travelling today. Call tomorrow morning."],
    "Did not answer": [""],
}
NEXT_NOTES = ["Check if the form is submitted", "Share the scholarship details", "Confirm the campus visit", "Ask about the loan approval", "Check if transcripts are ready", "Talk to the parent about fees", "Remind about the last date"]
CLOSED_WHY = ["Joined another college", "Fee is too high", "Chose a different city", "Dropped the plan this year", "Not eligible"]


class Seeder:
    def __init__(self, system, seed: int = 26):
        self.s, self.r, self.t0 = system, random.Random(seed), now()
        self.phone_number = 10000
        self.used: dict[int, int] = {}  # how often each answer in the book went into a reply
        self.history: list[tuple] = []  # logbook entries, written in time order at the end

    # ---- time ------------------------------------------------------------

    def office_time(self, days_ago: float, inbound: bool = False) -> int:
        """A believable moment on a past day: office hours for staff, longer for students."""
        day = datetime.fromtimestamp(self.t0 / 1000) - timedelta(days=int(days_ago))
        start, end = (8 * 60, 22 * 60) if inbound else (9 * 60 + 30, 18 * 60 + 15)
        minute = self.r.randint(start, end)
        at = int(day.replace(hour=minute // 60, minute=minute % 60, second=self.r.randint(0, 59), microsecond=0).timestamp() * 1000)
        return min(at, self.t0 - 30 * MINUTE)

    def slot(self, days: int) -> int:
        """A follow-up time on the quarter hour, inside office hours. Today's fall around now."""
        day = datetime.fromtimestamp(self.t0 / 1000) + timedelta(days=days)
        if days == 0:
            near = day + timedelta(minutes=15 * self.r.randint(-3, 11))
            last = day.replace(hour=23, minute=30)
            near = min(max(near, day.replace(hour=0, minute=30)), last)
            return int(near.replace(minute=near.minute // 15 * 15, second=0, microsecond=0).timestamp() * 1000)
        return int(day.replace(hour=self.r.randint(10, 17), minute=self.r.choice([0, 15, 30, 45]), second=0, microsecond=0).timestamp() * 1000)

    # ---- set-up ------------------------------------------------------------

    def run(self) -> dict:
        db = self.s.db
        self.basics()
        self.heroes()
        self.crowd()
        for answer, times in self.used.items():
            db.run("UPDATE answers SET used=? WHERE id=?", times, answer)
        self.s.answers.catch_up()
        self.write_history()
        self.parent_request()
        return {"students": db.value("SELECT COUNT(*) FROM students"), "events": db.value("SELECT COUNT(*) FROM events"),
                "staff": db.value("SELECT COUNT(*) FROM staff"), "log": db.value("SELECT COUNT(*) FROM log")}

    def basics(self) -> None:
        db = self.s.db
        for i, (name, level) in enumerate((("Undergraduate", "Undergraduate"), ("Postgraduate", "Postgraduate")), 1):
            db.run("INSERT INTO teams(id,name,level) VALUES(?,?,?)", i, name, level)
        today = datetime.fromtimestamp(self.t0 / 1000)
        starts = datetime(today.year + (1 if today.month >= 7 else 0), 7, 19)
        for name, level, duration, fee, hostel, days, eligibility, scholarship in PROGRAMMES:
            db.run("INSERT INTO programmes(name,level,duration,fee,hostel,deadline,starts,eligibility,scholarship) VALUES(?,?,?,?,?,?,?,?,?)",
                   name, level, duration, fee, hostel, f"{today + timedelta(days=days):%Y-%m-%d}", f"{starts:%Y-%m-%d}", eligibility, scholarship)
        for i, (login, name, role, team, languages) in enumerate(STAFF):
            add_staff(db, login, name, role, DEMO_PASSWORD, team, languages, 60, f"10{i + 1:02d}")
        for name, language, purpose, body in TEMPLATES:
            db.run("INSERT INTO templates(name,language,purpose,body) VALUES(?,?,?,?)", name, language, purpose, body)
        person = {r["login"]: r["id"] for r in db.all("SELECT id, login FROM staff")}
        for i, (question, also, body, hindi, writer, lead) in enumerate(ANSWERS):
            at = self.t0 - (46 - 3 * i) * DAY if lead else self.t0 - 50 * MINUTE
            db.run("INSERT INTO answers(question,also,body,hindi,state,written_by,written_at,approved_by,approved_at) VALUES(?,?,?,?,?,?,?,?,?)", question, json.dumps(also, ensure_ascii=False), body, hindi,
                   "approved" if lead else "waiting", person[writer], at, person.get(lead), at + 2 * HOUR if lead else None)
        self.s.answers.forget()
        for cidr, label in (("127.0.0.0/8", "This computer"), ("::1/128", "This computer"), ("10.20.0.0/22", "Office LAN")):
            db.run("INSERT INTO networks(cidr,label,added_at) VALUES(?,?,?)", cidr, label, self.t0 - 60 * DAY)
        self.devices = []
        for i, label in enumerate(DEVICES):
            raw = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
            public = base64.b64encode(raw).decode()
            asked = self.t0 - 60 * DAY + i * HOUR
            db.run("INSERT INTO devices(id,label,public_key,status,browser,asked_at,decided_at,decided_by,last_seen,last_ip) VALUES(?,?,?,?,?,?,?,?,?,?)",
                   Gate.device_id(public), label, public, "registered", "Chrome on Windows", asked, asked + 5 * MINUTE, 1, self.t0 - self.r.randint(5, 300) * MINUTE, f"10.20.1.{21 + i}")
            self.devices.append((Gate.device_id(public), f"10.20.1.{21 + i}"))

    # ---- building blocks ---------------------------------------------------

    def student(self, name, programme, city, language, source, owner, days_ago, stage="new", phone=None, email=None, adult=1, consent=True, at=None, guardian=None) -> dict:
        db, leads = self.s.db, self.s.leads
        created = at or self.office_time(days_ago, inbound=True)
        p = db.one("SELECT * FROM programmes WHERE name=?", programme)
        o = db.one("SELECT * FROM staff WHERE login=?", owner)
        if phone is None:
            self.phone_number += self.r.randint(3, 57)
            phone = f"+9155555{self.phone_number:05d}"
        if email is None:
            email = f"{name.lower().replace(' ', '.').replace(chr(39), '')}{self.phone_number % 97}@student.example"
        sid = db.run("INSERT INTO students(name,city,programme_id,language,source,stage,stage_at,team_id,owner_id,assigned_at,assigned_why,created_at,adult,guardian) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     name, city, p["id"], language, source, stage, created, o["team_id"], o["id"], created, "", created, adult, guardian)
        leads.add_contact(sid, "phone", phone)
        if email:
            leads.add_contact(sid, "email", email)
        person = {"id": sid, "name": name, "first": name.split()[0], "phone": phone, "email": email, "p": p, "o": o, "created": created, "stage": stage, "source": source, "language": language}
        if consent:
            db.run("INSERT INTO consents(student_id,state,given_by,notice,via,at) VALUES(?,?,?,?,?,?)", sid, "given", "student", "2026-12", source, created + 20_000)
        return person

    def event(self, s, at, channel, direction, kind, text="", meta=None, status="done", staff=True, cost=0.0) -> int:
        out = direction == "out" or kind in ("note", "stage", "call", "video", "visit") and direction != "in"
        eid = self.s.leads.add_event(s["id"], channel, direction, kind, text, meta=meta, status=status, staff_id=s["o"]["id"] if staff and out else None,
                                     provider="seed", ref=f"seed-{s['id']}-{at}-{self.r.random()}", cost=cost, at=at)
        if at > self.t0 - 6 * DAY and out:
            action = {"message": "message.sent", "call": "call.started", "video": "video.invited"}.get(kind)
            if action:
                self.note(at, s["o"]["id"], action, s["id"], channel=channel)
        return eid

    def note(self, at, staff_id, action, student_id=None, **detail) -> None:
        self.history.append((at, len(self.history), staff_id, action, student_id, detail))

    def assigned(self, s, why) -> None:
        self.s.db.run("UPDATE students SET assigned_why=? WHERE id=?", why, s["id"])
        self.event(s, s["created"] + 2000, "crm", "office", "assigned", meta={"to": s["o"]["id"], "from": None, "why": why}, staff=False)

    def says(self, s, at, channel, text, subject="", **meta) -> None:
        self.event(s, at, channel, "in", "message", text, meta={**({"subject": subject} if subject else {}), **meta})
        self._outside(s, at, channel, True, text, subject)

    def replies(self, s, at, channel, text, subject="", template="", status="read") -> None:
        cost = tariffs.message(channel, template=bool(template), replies_this_month=0)
        self.event(s, at, channel, "out", "message", text, meta={k: v for k, v in {"subject": subject, "template": template}.items() if v},
                   status=status if channel == "whatsapp" else "delivered", cost=cost)
        self._outside(s, at, channel, False, text, subject)

    def _outside(self, s, at, channel, mine, text, subject) -> None:
        if s.get("hero") and self.s.outside and channel in ("whatsapp", "sms", "email"):
            self.s.outside.remember(s["email"] if channel == "email" else s["phone"], channel, mine, text, at, subject)

    def call(self, s, at, seconds, outcome, note="", direction="out", kind="call") -> None:
        answered = seconds > 0
        self.event(s, at, kind, direction, kind, note, meta={**({"seconds": seconds} if answered else {}), **({"outcome": outcome} if outcome else {})},
                   status="done" if answered else "missed", cost=tariffs.call(seconds) if kind == "call" and direction == "out" else 0)

    def stage(self, s, at, frm, to, auto="") -> None:
        self.event(s, at, "crm", "office", "stage", meta={"from": frm, "to": to, **({"auto": auto} if auto else {})})
        self.s.db.run("UPDATE students SET stage=?, stage_at=? WHERE id=?", to, at, s["id"])

    def facts(self, s) -> dict:
        p = s["p"]
        return {"programme": p["name"], "duration": p["duration"], "fee": rupees(p["fee"]), "hostel": rupees(p["hostel"]), "deadline": nice_date(p["deadline"]),
                "starts": nice_date(p["starts"]), "scholarship": p["scholarship"], "eligibility": p["eligibility"]}

    def template(self, s, title) -> str:
        body = next(b for n, _, _, b in TEMPLATES if n == title)
        return body.format(name=s["first"], institute=self.s.settings.institute, counsellor=s["o"]["name"].split()[0], **self.facts(s))

    # ---- the people used in the live demo ----------------------------------

    def heroes(self) -> None:
        t, db, m = self.t0, self.s.db, MINUTE
        people = []

        # Aarav: one student, every channel, one timeline.
        d = lambda days, h, mi: int((datetime.fromtimestamp(t / 1000) - timedelta(days=days)).replace(hour=h, minute=mi, second=12, microsecond=0).timestamp() * 1000)  # noqa: E731
        a = self.student("Aarav Sharma", "MBA", "Kolkata", "Hindi", "website", "priya", 12, phone="+915555501001", email="aarav.sharma@student.example", at=d(12, 10, 5))
        a["hero"] = True
        self.event(a, d(12, 10, 5), "website", "in", "enquiry", "My CAT score is 82 percentile. I want to know about fees and hostel.", meta={"about": "MBA"})
        self.assigned(a, "Priya speaks Hindi and has the most room (21 of 60 students)")
        self.call(a, d(12, 10, 11), 252, "Interested", "Wants fee and hostel details. Comparing two colleges.")
        self.stage(a, d(12, 10, 16), "new", "counselling", "Call outcome: Interested")
        self.replies(a, d(12, 10, 22), "whatsapp", self.template(a, "Programme details"), template="Programme details")
        self.says(a, d(12, 10, 40), "whatsapp", "Thank you ma'am. Is there any scholarship for 82 percentile?")
        self.replies(a, d(12, 10, 46), "whatsapp", "Yes Aarav. CAT 80 percentile and above gets 25% off tuition, so you qualify.")
        self.says(a, d(9, 17, 30), "email", "Please share the fee breakup for both years. My father wants to see it.", "Fee breakup")
        self.replies(a, d(9, 17, 52), "email", "Dear Aarav,\n\nTuition is ₹6,20,000 a year. With your 25% scholarship it comes to ₹4,65,000. Hostel is optional at ₹1,35,000 a year.\n\nPriya Nair", "Re: Fee breakup")
        self.replies(a, d(6, 11, 0), "sms", self.template(a, "Deadline reminder"), template="Deadline reminder")
        self.call(a, d(4, 16, 0), 1100, "Interested", "Both parents joined. They asked about safety and placements.", kind="video")
        self.event(a, d(2, 12, 15), "walkin", "in", "visit", "Came with his father to see the campus", meta={"number": 7, "waited": 340})
        self.event(a, d(2, 13, 5), "crm", "office", "note", "Father prefers a single room. They will apply once the loan is approved.")
        self.says(a, d(1, 20, 10), "webchat", "Can I pay the application fee by UPI?")
        self.replies(a, d(1, 20, 14), "webchat", "Yes, UPI works. The payment page shows a QR code at the last step.")
        self.says(a, t - 14 * m, "whatsapp", "Ma'am is hostel compulsory in first year? And what is the last date to apply?")
        db.run("UPDATE students SET first_reply_at=?, last_in_at=?, last_out_at=?, waiting_since=?, next_at=?, next_note=? WHERE id=?",
               d(12, 10, 11), t - 14 * m, d(1, 20, 14), t - 14 * m, self.slot(1), "Ask about the loan approval", a["id"])
        people.append((a, "Applying for the MBA", 1))

        # Diya: a brand-new enquiry that needs a first call.
        s = self.student("Diya Menon", "MBA Business Analytics", "Kochi", "Malayalam", "website", "priya", 0, phone="+915555501002", email="diya.menon@student.example", at=t - 4 * m)
        s["hero"] = True
        self.event(s, t - 4 * m, "website", "in", "enquiry", "I am a commerce graduate. Is MBA Business Analytics right for me?", meta={"about": "MBA Business Analytics"})
        self.assigned(s, "Priya speaks Malayalam and has room (33 of 60 students)")
        db.run("UPDATE students SET waiting_since=?, last_in_at=? WHERE id=?", t - 4 * m, t - 4 * m, s["id"])
        people.append((s, "Enquired a few minutes ago", 2))

        # Harpreet: a missed call.
        s = self.student("Harpreet Gill", "MBA", "Ludhiana", "Hindi", "whatsapp", "priya", 5, stage="contacted", phone="+915555501003", email="harpreet.gill@student.example")
        s["hero"] = True
        self.says(s, s["created"], "whatsapp", "Hi, I want details of MBA")
        self.assigned(s, "Priya speaks Hindi and has the most room (30 of 60 students)")
        self.replies(s, s["created"] + 9 * m, "whatsapp", self.template(s, "Programme details"), template="Programme details")
        self.stage(s, s["created"] + 9 * m, "new", "contacted", "First reply sent")
        self.call(s, t - 9 * m, 0, "", direction="in")
        sorry = f"Hi Harpreet, sorry we missed your call. Priya from {self.s.settings.institute} will ring you back soon."
        self.event(s, t - 9 * m + 26_000, "whatsapp", "out", "message", sorry, meta={"template": SORRY}, status="read", staff=False, cost=tariffs.message("whatsapp", template=True, replies_this_month=0))
        self._outside(s, t - 9 * m + 26_000, "whatsapp", False, sorry, "")
        db.run("UPDATE students SET first_reply_at=?, waiting_since=?, last_in_at=? WHERE id=?", s["created"] + 9 * m, t - 9 * m, t - 9 * m, s["id"])
        people.append((s, "Called and nobody answered", 3))

        # Ishita: under 18, so a parent must agree first.
        s = self.student("Ishita Ghosh", "BBA", "Kolkata", "Bengali", "website", "ananya", 0, phone="+915555501004", email="ishita.ghosh@student.example", adult=0, consent=False, at=t - 52 * m, guardian="Moushumi Ghosh")
        s["hero"] = True
        self.event(s, t - 52 * m, "website", "in", "enquiry", "I am in class 12. How do I apply for BBA?", meta={"about": "BBA"})
        self.assigned(s, "Ananya speaks Bengali and has the most room (24 of 60 students)")
        self.s.leads.add_contact(s["id"], "phone", "+915555501005", "parent")
        db.run("UPDATE students SET waiting_since=?, last_in_at=? WHERE id=?", t - 52 * m, t - 52 * m, s["id"])
        self.minor = s["id"]
        people.append((s, "17 years old, needs a parent's yes", 4))

        # Rehan: applied, follow-up due today.
        s = self.student("Rehan Qureshi", "MBA", "Lucknow", "Urdu", "fair", "priya", 18, phone="+915555501006", email="rehan.qureshi@student.example")
        self.event(s, s["created"], "walkin", "in", "enquiry", "Met at the Lucknow education fair", meta={"about": "MBA"})
        self.assigned(s, "Chosen by Kavita Rao")
        self.call(s, s["created"] + 26 * HOUR, 318, "Interested", "Ready to apply. Will start the form tonight.")
        self.stage(s, s["created"] + 26 * HOUR + 6 * m, "new", "counselling", "Call outcome: Interested")
        self.stage(s, self.office_time(6), "counselling", "applied")
        self.replies(s, self.office_time(5), "email", "Dear Rehan,\n\nWe have your application. Only the final-year transcript is missing.\n\nPriya Nair", "Your MBA application")
        self.says(s, self.office_time(3, True), "email", "My transcript will come next week, is that ok?", "Re: Your MBA application")
        self.replies(s, self.office_time(2), "email", "That is fine, Rehan. Please upload it as soon as it arrives.\n\nPriya Nair", "Re: Your MBA application")
        db.run("UPDATE students SET first_reply_at=?, last_in_at=?, last_out_at=?, next_at=?, next_note=? WHERE id=?", s["created"] + 26 * HOUR, self.t0 - 3 * DAY, self.t0 - 2 * DAY, self.slot(0), "Check if the transcript has arrived", s["id"])

        # Sneha: has an offer and is about to pay.
        s = self.student("Sneha Patil", "MBA", "Nagpur", "Marathi", "email", "priya", 24, phone="+915555501007", email="sneha.patil@student.example")
        s["hero"] = True
        self.says(s, s["created"], "email", "I would like to know the admission process for MBA.", "MBA admission")
        self.assigned(s, "Priya has the most room (19 of 60 students)")
        self.call(s, s["created"] + 40 * m, 411, "Interested", "Strong profile. CMAT 94 percentile.")
        self.stage(s, s["created"] + 47 * m, "new", "counselling", "Call outcome: Interested")
        self.stage(s, self.office_time(14), "counselling", "applied")
        self.stage(s, self.office_time(3), "applied", "offer")
        self.replies(s, self.office_time(3), "whatsapp", "Congratulations Sneha! Your MBA offer letter is ready. Shall I call you to go through the next steps?")
        self.says(s, self.office_time(2, True), "whatsapp", "Thank you so much! Yes please call me tomorrow")
        self.call(s, self.office_time(1), 265, "Interested", "Will pay the first instalment this week.")
        db.run("UPDATE students SET first_reply_at=?, last_in_at=?, last_out_at=?, next_at=?, next_note=? WHERE id=?", s["created"] + 40 * m, t - 2 * DAY, t - DAY, self.slot(0), "Confirm the first instalment", s["id"])
        people.append((s, "Has an offer, about to pay", 7))

        # Vivek: asked not to be contacted.
        s = self.student("Vivek Reddy", "MBA", "Hyderabad", "Telugu", "fair", "priya", 15, stage="contacted", phone="+915555501008", email="vivek.reddy@student.example")
        self.event(s, s["created"], "walkin", "in", "enquiry", "Met at the Hyderabad education fair", meta={"about": "MBA"})
        self.assigned(s, "Chosen by Kavita Rao")
        self.replies(s, self.office_time(12), "whatsapp", self.template(s, "Deadline reminder"), template="Deadline reminder")
        stop = self.office_time(11, True)
        self.says(s, stop, "whatsapp", "STOP")
        db.run("INSERT INTO consents(student_id,state,given_by,notice,via,at) VALUES(?,?,?,?,?,?)", s["id"], "withdrawn", "student", "2026-12", "whatsapp", stop + 1000)
        self.event(s, stop + 1000, "crm", "in", "consent", meta={"state": "withdrawn", "by": "student", "via": "whatsapp"})
        db.run("UPDATE students SET first_reply_at=?, last_in_at=?, last_out_at=? WHERE id=?", self.t0 - 12 * DAY, stop, self.t0 - 12 * DAY, s["id"])

        if self.s.outside:
            for s, about, place in people:
                self.s.outside.add_person(s["phone"], s["name"], about, s["email"], place)
            self.s.outside.add_person("+915555501005", "Moushumi Ghosh", "Ishita's mother", "", 5)
            self.s.outside.add_person("+915555501009", "Tanvi Kulkarni", "Not in EduCRM yet", "tanvi.kulkarni@student.example", 6)

    def parent_request(self) -> None:
        """Send Ishita's mother the real permission link, through the real gateway."""
        self.s.gateway.ask_consent(self.minor)

    # ---- everyone else -------------------------------------------------------

    def crowd(self) -> None:
        plan = [("priya", 34), ("rohit", 36), ("sana", 33), ("karthik", 31), ("neha", 33), ("imran", 32), ("ananya", 29), ("vikram", 30)]
        used = set()
        for owner, count in plan:
            languages = next(l for login, _, _, _, l in STAFF if login == owner)
            team = next(tm for login, _, _, tm, _ in STAFF if login == owner)
            level = "Postgraduate" if team == 2 else "Undergraduate"
            names = [p[0] for p in PROGRAMMES if p[1] == level]
            for i in range(count):
                language = self.r.choice([l for l in languages if l in PLACES])
                cities, firsts, lasts = PLACES[language]
                name = self.r.choice([f"{f} {l}" for f in firsts for l in lasts if f"{f} {l}" not in used])
                used.add(name)
                stage = self.r.choices(["new", "contacted", "counselling", "applied", "offer", "enrolled", "closed"], [0 if owner == "priya" else 3, 20, 27, 17, 9, 12, 10])[0]
                self.ordinary(name, self.r.choices(names, [5, 3, 2])[0], self.r.choice(cities), language, owner, stage)
            for i in range(17):  # last month's students, mostly settled by now
                language = self.r.choice([l for l in languages if l in PLACES])
                cities, firsts, lasts = PLACES[language]
                name = self.r.choice([f"{f} {l}" for f in firsts for l in lasts if f"{f} {l}" not in used])
                used.add(name)
                self.ordinary(name, self.r.choices(names, [5, 3, 2])[0], self.r.choice(cities), language, owner, self.r.choices(["enrolled", "closed", "offer"], [38, 52, 10])[0], earlier=True)
        self.visitors()
        self.curious()

    def ordinary(self, name, programme, city, language, owner, stage, earlier=False) -> None:
        r, db = self.r, self.s.db
        depth = {"new": 0, "contacted": 1, "counselling": 2, "applied": 3, "offer": 4, "enrolled": 5, "closed": r.choice([1, 2])}[stage]
        age = 0 if stage == "new" else r.randint(31, 59) if earlier else r.randint(max(1, depth * 3 - 2), min(depth * 7 + 9, 44))
        source = r.choices(["website", "whatsapp", "call", "email", "webchat", "walkin", "fair", "sms"], [30, 24, 14, 9, 8, 7, 6, 2])[0]
        at = self.t0 - r.randint(6, 170) * MINUTE if stage == "new" else None
        s = self.student(name, programme, city, language, source, owner, age, at=at, consent=r.random() < .86)
        first_topic = r.choice(list(QUESTIONS))
        question = r.choice(QUESTIONS[first_topic]).format(p=programme)
        if source == "call":
            self.call(s, s["created"], r.randint(70, 260) if stage != "new" else 0, "Wants details" if stage != "new" else "", "", direction="in")
        elif source in ("website", "walkin", "fair"):
            text = {"fair": f"Met at the {city} education fair", "walkin": "Came to ask about admission"}.get(source, question)
            self.event(s, s["created"], "walkin" if source in ("walkin", "fair") else "website", "in", "enquiry", text, meta={"about": programme})
        else:
            self.says(s, s["created"], source, question)
        first = s["o"]["name"].split()[0]
        why = f"{first} speaks {language}" if language != "English" and r.random() < .7 else f"{first} has the most room ({r.randint(14, 36)} of 60 students)"
        self.assigned(s, why)
        if stage == "new":
            db.run("UPDATE students SET waiting_since=?, last_in_at=? WHERE id=?", s["created"], s["created"], s["id"])
            return

        # The conversation so far.
        delay = int(r.lognormvariate(3.1 if earlier else 2.4, .8)) + 2  # the office has been getting faster
        t = s["created"] + delay * MINUTE
        first_reply = t
        steps = ["new", "contacted", "counselling", "applied", "offer", "enrolled"][: depth + 1]
        span = max(age - 1, 1)
        marks = sorted(self.office_time(max(span * (1 - (k + 1) / (len(steps) + .3)), 0)) for k in range(len(steps)))
        last_in = last_out = t
        self.replies(s, t, "whatsapp", self.template(s, "Programme details"), template="Programme details")
        self.stage(s, t, "new", "contacted", "First reply sent")
        for k, step in enumerate(steps[2:], 2):
            mark = max(marks[min(k, len(marks) - 1)], t + 3 * HOUR)
            mark = min(mark, self.t0 - 2 * HOUR)
            for _ in range(r.randint(1, 2)):
                topic = r.choice(list(QUESTIONS))
                when = min(max(t + r.randint(2, 40) * HOUR, t + 5 * MINUTE), mark - 10 * MINUTE)
                if when <= t:
                    continue
                way = r.choices(["whatsapp", "call", "email", "sms", "webchat", "video", "walkin"], [40, 28, 12, 7, 5, 5, 3])[0]
                if way in ("call", "video"):
                    outcome = r.choices(["Interested", "Wants details", "Call back later", "Did not answer"], [5, 3, 1, 2 if way == "call" else 0])[0]
                    self.call(s, when, 0 if outcome == "Did not answer" else r.randint(90, 620) if way == "call" else r.randint(420, 1500), outcome, r.choice(CALL_NOTES[outcome]), kind=way)
                    last_out = when
                elif way == "walkin":
                    self.event(s, when, "walkin", "in", "visit", "Came to see the campus", meta={"number": r.randint(1, 22), "waited": r.randint(60, 900)})
                    last_in = when
                elif way == "sms":
                    self.replies(s, when, "sms", self.template(s, "Deadline reminder"), template="Deadline reminder")
                    last_out = when
                else:
                    subject = "Question about admission" if way == "email" else ""
                    question = r.choice(QUESTIONS[topic]).format(p=programme)
                    self.says(s, when, way, question, subject)
                    reply = when + int(r.lognormvariate(2.3, .8) + 1) * MINUTE
                    self.replies(s, min(reply, self.t0 - HOUR), way, f"Hi {s['first']}, " + self.reply_to(question, s), f"Re: {subject}" if subject else "")
                    last_in, last_out = when, min(reply, self.t0 - HOUR)
                t = max(when, last_out)
            self.stage(s, mark, steps[k - 1], step)
            t = max(t, mark)
        if r.random() < .25:
            self.event(s, min(t + 20 * MINUTE, self.t0 - HOUR), "crm", "office", "note", r.choice(["Parents are supportive.", "Prefers calls after 5 pm.", "Strong academics. Keep in touch.", "Comparing fees with two other colleges."]))
        if stage == "closed":
            why = r.choice(CLOSED_WHY)
            when = min(t + r.randint(3, 60) * HOUR, self.t0 - 3 * HOUR)
            self.event(s, when, "crm", "office", "stage", meta={"from": steps[-1], "to": "closed", "why": why})
            db.run("UPDATE students SET stage='closed', stage_at=?, closed_why=? WHERE id=?", when, why, s["id"])
        waiting = next_at = None
        if stage in ("contacted", "counselling", "applied", "offer"):
            if owner != "priya" and r.random() < .10:
                topic = r.choice(list(QUESTIONS))
                waiting = last_in = self.t0 - int(r.lognormvariate(3.2, .8) + 2) * MINUTE
                self.says(s, waiting, r.choice(["whatsapp", "whatsapp", "email", "sms"]), r.choice(QUESTIONS[topic]).format(p=programme))
            next_at = self.slot(r.choices([-1, 0, r.randint(1, 3), r.randint(4, 11)], [3, 13, 40, 44])[0])
        db.run("UPDATE students SET first_reply_at=?, last_in_at=?, last_out_at=?, waiting_since=?, next_at=?, next_note=? WHERE id=?",
               first_reply, last_in, last_out, waiting, next_at, r.choice(NEXT_NOTES) if next_at else None, s["id"])

    def reply_to(self, question: str, s) -> str:
        """What the office answered: from the programme sheet or the answer book, as a draft would."""
        said = []
        for asked in asked_in(question):
            entry = None if asked.lines else self.s.answers.find(asked, None)
            if entry:
                self.used[entry.id] = self.used.get(entry.id, 0) + 1
            said += [Assist.line(line, self.facts(s)) for line in asked.lines] or ([entry.body] if entry else [])
        return " ".join(said) or "I will find out and tell you today."

    def curious(self) -> None:
        """Questions still waiting for somebody to answer them."""
        rows = self.s.db.all("SELECT s.id, s.waiting_since, s.owner_id FROM students s JOIN staff p ON p.id=s.owner_id WHERE s.waiting_since IS NOT NULL AND s.stage<>'new' AND p.login<>'priya' ORDER BY s.id LIMIT ?", len(CURIOUS))
        for row, question in zip(rows, CURIOUS):
            self.event({"id": row["id"], "o": {"id": row["owner_id"]}}, min(row["waiting_since"] + MINUTE, self.t0 - MINUTE), "whatsapp", "in", "message", question)

    def visitors(self) -> None:
        """Three people who came to the front desk earlier today."""
        rows = self.s.db.all("SELECT id, owner_id, name FROM students WHERE stage='counselling' AND name<>'Aarav Sharma' ORDER BY id LIMIT 40")
        for i, row in enumerate(self.r.sample(rows, 3)):
            at = self.t0 - (190 - 62 * i) * MINUTE
            if datetime.fromtimestamp(at / 1000).date() != datetime.fromtimestamp(self.t0 / 1000).date():
                continue
            person = {"id": row["id"], "o": {"id": row["owner_id"]}}
            self.event(person, at, "walkin", "in", "visit", self.r.choice(["Came to see the hostel", "Wants to talk about fees", "Came with a parent"]), meta={"number": i + 1, "waited": self.r.randint(120, 600)})

    # ---- the logbook of the past week -----------------------------------------

    def write_history(self) -> None:
        db, r = self.s.db, self.r
        desk = {}
        for i, (staff_id,) in enumerate(db.all("SELECT id FROM staff ORDER BY id")):
            desk[staff_id] = self.devices[{1: 0, 2: 1, 3: 5}.get(staff_id, i - 2 if i < 7 else i - 2) % len(self.devices)]
        for staff in db.all("SELECT id, role FROM staff"):
            mine = [x[0] for x in db.all("SELECT id FROM students WHERE owner_id=?", staff["id"])]
            for day in range(5, -1, -1):
                start = self.office_time(day) if day else self.t0 - 5 * HOUR
                self.note(start, staff["id"], "signin")
                for _ in range(r.randint(9, 16) if mine else 0):
                    at = self.office_time(day) if day else self.t0 - r.randint(40, 280) * MINUTE
                    self.note(at, staff["id"], "student.viewed", r.choice(mine))
        late = int((datetime.fromtimestamp(self.t0 / 1000) - timedelta(days=1)).replace(hour=22, minute=41, second=8).timestamp() * 1000)
        self.note(late, None, "refused", code="OUTSIDE_OFFICE", what="GET /")
        for at, _, staff_id, action, student_id, detail in sorted(self.history, key=lambda h: h[:2]):
            device, ip = desk.get(staff_id, (None, "203.0.113.77"))
            self.s.log.write(action, staff_id=staff_id, device_id=device, ip=ip, student_id=student_id, seeded_at=at, **detail)
        db.run("INSERT INTO alerts(at,kind,title,ip,times) VALUES(?,?,?,?,?)", late, "OUTSIDE_OFFICE", "Someone tried to open EduCRM from outside the office", "203.0.113.77", 3)


def seed(system) -> dict:
    """Wipe the demo and fill it again, even while people are using it. Never runs in office mode."""
    if not system.settings.demo:
        raise RuntimeError("Synthetic data can only be loaded in demo mode")
    db = system.db
    kept = {"devices": db.all("SELECT * FROM devices WHERE status='registered' AND decided_by IS NULL"),  # the browser that asked for this must not be locked out
            "settings": db.all("SELECT * FROM settings WHERE key IN ('key_check','setup_hash','setup_ends')")}
    with db.rebuilding(), system.outside.rebuilding(), system.answers.lock:  # in this order, so nobody who waits here holds something we need
        result = Seeder(system).run()
        for table, rows in kept.items():
            for row in map(dict, rows):
                db.run(f"INSERT OR REPLACE INTO {table}({','.join(row)}) VALUES({','.join('?' * len(row))})", *row.values())
    system.log.forget_seal()
    system.log.seal()
    for part in (system.answers, system.gateway, system.gate):  # what they remember is about the old data
        part.forget()
    system.started_at = now()
    system.bus.send_all("removed")  # every open screen goes back to the sign-in page
    system.bus.send_all("message")  # and every open phone shows its new messages
    return result
