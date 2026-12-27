"""Email through a real mail server: Postfix takes the letters in, Dovecot keeps the mailboxes.

Runs as root where Postfix and Dovecot 2.3 are installed (Ubuntu 24.04: apt install postfix dovecot-imapd
dovecot-lmtpd) and is skipped otherwise. Dovecot 2.4 wants its settings written differently. The test starts
its own copies with their own folders and ports, and stops them again.
"""
import imaplib
import os
import re
import shutil
import smtplib
import socket
import subprocess
import tempfile
import time
import unittest
from email import message_from_bytes, policy
from email.message import EmailMessage
from pathlib import Path

from .helpers import OfficeTest

READY = (getattr(os, "geteuid", lambda: 1)() == 0 and shutil.which("postfix") and shutil.which("dovecot")
         and subprocess.run(["dovecot", "--version"], capture_output=True, text=True).stdout.startswith("2.3."))
OFFICE, STUDENT, PASSWORD = "admissions@jacaranda.test", "asha@student.test", "secret"
DOVECOT = """
base_dir = {dir}/run
log_path = {dir}/dovecot.log
protocols = imap lmtp
listen = 127.0.0.1
ssl = no
disable_plaintext_auth = no
first_valid_uid = 1
mail_location = maildir:{dir}/mail/%u
passdb {{
  driver = static
  args = password={password}
}}
userdb {{
  driver = static
  args = uid=nobody gid=nogroup home={dir}/mail/%u allow_all_users=yes
}}
service imap-login {{
  inet_listener imap {{
    port = {imap}
  }}
  inet_listener imaps {{
    port = 0
  }}
}}
service lmtp {{
  inet_listener lmtp {{
    address = 127.0.0.1
    port = {lmtp}
  }}
}}
"""
POSTFIX = """
compatibility_level = 3.6
maillog_file = {dir}/postfix.log
queue_directory = {dir}/queue
data_directory = {dir}/data
command_directory = /usr/sbin
daemon_directory = /usr/lib/postfix/sbin
mail_owner = postfix
setgid_group = postdrop
inet_interfaces = 127.0.0.1
inet_protocols = ipv4
myhostname = mail.jacaranda.test
mydestination =
mynetworks = 127.0.0.0/8
smtpd_relay_restrictions = permit_mynetworks, reject
virtual_mailbox_domains = jacaranda.test, student.test
virtual_mailbox_maps = static:all
virtual_transport = lmtp:inet:127.0.0.1:{lmtp}
"""


def ports(n):
    held = [socket.socket() for _ in range(n)]
    for s in held:
        s.bind(("127.0.0.1", 0))
    found = [s.getsockname()[1] for s in held]
    for s in held:
        s.close()
    return found


def wait_for(check, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        found = check()
        if found:
            return found
        time.sleep(0.2)
    return check()


@unittest.skipUnless(READY or os.environ.get("EDUCRM_NEEDS_MAIL"), "Postfix or Dovecot 2.3 is not installed, or this is not root")
class MailServerTests(OfficeTest):
    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp(prefix="educrm-mail-", dir="/var/tmp"))
        cls.home.chmod(0o755)
        cls.smtp, cls.imap, cls.lmtp = ports(3)
        for name in ("mail", "queue", "data", "postfix"):
            (cls.home / name).mkdir()
        shutil.chown(cls.home / "mail", "nobody", "nogroup")
        shutil.chown(cls.home / "data", "postfix")
        (cls.home / "dovecot.conf").write_text(DOVECOT.format(dir=cls.home, imap=cls.imap, lmtp=cls.lmtp, password=PASSWORD))
        (cls.home / "postfix" / "main.cf").write_text(POSTFIX.format(dir=cls.home, lmtp=cls.lmtp))
        master = Path("/usr/share/postfix/master.cf.dist")
        services = re.sub(r"^smtp(\s+inet\s)", rf"127.0.0.1:{cls.smtp}\1", (master if master.exists() else Path("/etc/postfix/master.cf")).read_text(), count=1, flags=re.M)
        (cls.home / "postfix" / "master.cf").write_text(re.sub(r"^(\S+\s+(?:inet|unix|fifo|pass)\s+\S+\s+\S+\s+)[y-](\s)", r"\1n\2", services, flags=re.M))  # nothing runs in a changed root
        with open(cls.home / "dovecot.out", "wb") as out:
            cls.dovecot = subprocess.Popen(["dovecot", "-F", "-c", str(cls.home / "dovecot.conf")], stdout=out, stderr=out)
        subprocess.run(["postfix", "-c", str(cls.home / "postfix"), "start"], check=True, capture_output=True, timeout=60)

        def answers(port):
            with socket.socket() as s:
                return s.connect_ex(("127.0.0.1", port)) == 0
        if not wait_for(lambda: all(map(answers, (cls.smtp, cls.imap, cls.lmtp)))):
            logs = [f"{name}:\n{(cls.home / name).read_text()[-900:]}" for name in ("dovecot.out", "dovecot.log", "postfix.log") if (cls.home / name).exists()]
            raise AssertionError(f"The mail server did not start. Ports: {[answers(p) for p in (cls.smtp, cls.imap, cls.lmtp)]}. Dovecot: {cls.dovecot.poll()}.\n" + "\n".join(logs))

    @classmethod
    def tearDownClass(cls):
        subprocess.run(["postfix", "-c", str(cls.home / "postfix"), "stop"], capture_output=True, timeout=60)
        cls.dovecot.terminate()
        cls.dovecot.wait(20)
        shutil.rmtree(cls.home, ignore_errors=True)

    def setUp(self):
        self.settings = {"email_address": OFFICE, "email_password": PASSWORD, "email_smtp": f"127.0.0.1:{self.smtp}", "email_imap": f"127.0.0.1:{self.imap}"}
        super().setUp()

    def post(self, text, subject="MBA", **headers):
        letter = EmailMessage()
        letter["From"], letter["To"], letter["Subject"], letter["Message-ID"] = f"Asha Test <{STUDENT}>", OFFICE, subject, f"<{time.time_ns()}@student.test>"
        for name, value in headers.items():
            letter[name.replace("_", "-")] = value
        letter.set_content(text)
        with smtplib.SMTP("127.0.0.1", self.smtp, timeout=20) as server:
            server.send_message(letter)

    def mailbox(self):
        with imaplib.IMAP4("127.0.0.1", self.imap, timeout=20) as box:
            box.login(STUDENT, PASSWORD)
            box.select("INBOX")
            return [message_from_bytes(box.fetch(n, "(RFC822)")[1][0][1], policy=policy.default) for n in box.search(None, "ALL")[1][0].split()]

    def test_a_letter_comes_in_and_the_answer_goes_out(self):
        self.post("What is the MBA fee? My number is 98765 43210.")
        self.assertEqual(wait_for(self.s.collect_mail), 1)
        [student] = self.db.all("SELECT * FROM students")
        said = lambda: [self.s.vault.open(e["sealed"], f"event:{student['id']}") for e in self.events(student["id"], "email") if e["direction"] == "in"]  # noqa: E731
        self.assertEqual((student["name"], student["source"]), ("Asha Test", "email"))
        self.assertIn("What is the MBA fee?", said()[0])
        self.assertNotIn("43210", said()[0])
        self.assertEqual(self.s.collect_mail(), 0, "a letter is read once")

        self.gw.send(student["id"], "email", "Hi Asha. The MBA fee is \u20b96,20,000 a year.\nPriya", self.priya, subject="Re: MBA")
        [answer] = wait_for(self.mailbox)
        self.assertEqual((answer["Subject"], answer["From"].addresses[0].addr_spec), ("Re: MBA", OFFICE))
        self.assertIn("\u20b96,20,000", answer.get_content())

        self.post(f"Thank you!\n\nOn Sun, 27 Dec 2026 at 20:30, Admissions wrote:\n> {answer.get_content()}", "Re: MBA", In_Reply_To=answer["Message-ID"])
        self.post("I am out of office", "Automatic reply", Auto_Submitted="auto-replied")
        self.assertEqual(wait_for(self.s.collect_mail), 1)
        self.assertEqual((said()[-1], self.db.value("SELECT COUNT(*) FROM students")), ("Thank you!", 1))
