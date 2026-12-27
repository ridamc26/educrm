"""Live accounts: Meta WhatsApp Cloud API, Exotel (SMS and calls), and any mailbox.

Request and webhook formats follow the providers' own documentation, read on
26 December 2026:
  developers.facebook.com/documentation/business-messaging/whatsapp
  developer.exotel.com/docs/voice-v3 and /docs/sms-api
Synthetic students are refused here, so demo data can never reach a live network.
"""
from __future__ import annotations

import base64
import email
import email.policy
import hashlib
import hmac
import imaplib
import json
import re
import smtplib
import ssl
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr

from ..config import Settings
from ..contacts import is_synthetic, normalise_email, normalise_phone
from .messages import DeliveryError, Incoming, Outgoing, Status

LOCAL = ("127.0.0.1", "localhost")


def _post(url: str, headers: dict, body: bytes) -> dict:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=10) as reply:
            return json.loads(reply.read() or b"{}")
    except urllib.error.HTTPError as error:
        raise DeliveryError(f"The provider answered {error.code}") from error
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        raise DeliveryError("The provider could not be reached") from error


def _refuse_synthetic(address: str) -> None:
    if is_synthetic(address):
        raise DeliveryError("This is a synthetic student. Live channels do not contact synthetic students")


class WhatsApp:
    name = "whatsapp-cloud"

    def __init__(self, s: Settings):
        self.s = s

    def send(self, m: Outgoing) -> str:
        _refuse_synthetic(m.to)
        # A user who hides their number is reached by id, in "recipient".
        target = {"recipient": m.to} if m.to_kind == "whatsapp" else {"to": m.to.lstrip("+")}
        payload = {"messaging_product": "whatsapp", "recipient_type": "individual", **target}
        if m.template:
            payload |= {"type": "template", "template": {
                "name": m.template["name"], "language": {"code": m.template["language"]},
                "components": [{"type": "body", "parameters": [{"type": "text", "text": v} for v in m.template["values"]]}]}}
        else:
            payload |= {"type": "text", "text": {"preview_url": False, "body": m.text}}
        reply = _post(f"{self.s.whatsapp_api}/{self.s.whatsapp_phone_id}/messages",
                      {"Authorization": f"Bearer {self.s.whatsapp_token}", "Content-Type": "application/json"}, json.dumps(payload).encode())
        try:
            return reply["messages"][0]["id"]
        except (KeyError, IndexError, TypeError):
            raise DeliveryError("WhatsApp did not confirm the message") from None

    @staticmethod
    def genuine(body: bytes, signature: str, secret: str) -> bool:
        """Meta signs every webhook with the app secret. Anything else is a forgery."""
        wanted = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return bool(secret) and hmac.compare_digest(wanted, signature or "")

    @staticmethod
    def read(body: bytes) -> list[Incoming | Status]:
        found: list[Incoming | Status] = []
        for entry in json.loads(body).get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                people = value.get("contacts", [])
                for i, m in enumerate(value.get("messages", [])):
                    person = people[i] if i < len(people) else (people[0] if people else {})
                    sender = m.get("from") or person.get("wa_id")
                    kind = m.get("type", "text")
                    text = m.get("text", {}).get("body", "") if kind == "text" else (
                        m.get("button", {}).get("text") or m.get(kind, {}).get("caption") or "") if kind != "reaction" else m.get(kind, {}).get("emoji", "")
                    found.append(Incoming(
                        "whatsapp", WhatsApp.name, m["id"], text, phone=normalise_phone("+" + sender) if sender else None,
                        handle=m.get("from_user_id") or person.get("user_id"), name=person.get("profile", {}).get("name", ""),
                        at=int(m["timestamp"]) * 1000 if str(m.get("timestamp", "")).isdigit() else None,
                        meta={} if kind in ("text", "button", "interactive", "reaction") else {"attachment": kind, "files": [name for name in [m.get(kind, {}).get("filename")] if name]}))
                for s in value.get("statuses", []):
                    found.append(Status(WhatsApp.name, s["id"], s.get("status", "")))
        return found


class Exotel:
    """SMS and calls. Exotel rings the counsellor's desk first, then the student,
    and shows the institute's number to both. The student's number never reaches a screen."""

    name = "exotel"

    def __init__(self, s: Settings):
        self.s = s

    def _call(self, path: str, fields: dict) -> dict:
        login = base64.b64encode(f"{self.s.exotel_key}:{self.s.exotel_token}".encode()).decode()
        return _post(f"{self.s.exotel_api}/v1/Accounts/{self.s.exotel_sid}/{path}.json",
                     {"Authorization": f"Basic {login}", "Content-Type": "application/x-www-form-urlencoded"},
                     urllib.parse.urlencode({k: v for k, v in fields.items() if v}).encode())

    def _hook(self, path: str) -> str:
        return f"{self.s.student_url}/hooks/{path}?key={urllib.parse.quote(self.s.exotel_hook_secret)}"

    def send(self, m: Outgoing) -> str:
        _refuse_synthetic(m.to)
        reply = self._call("Sms/send", {
            "From": self.s.exotel_caller_id, "To": m.to, "Body": m.text, "DltEntityId": self.s.dlt_entity_id,
            "DltTemplateId": (m.template or {}).get("dlt_id", ""), "StatusCallback": self._hook("sms-status")})
        try:
            return reply["SMSMessage"]["Sid"]
        except (KeyError, TypeError):
            raise DeliveryError("Exotel did not confirm the SMS") from None

    def dial(self, event_id: int, extension: str, number: str) -> str:
        _refuse_synthetic(number)
        reply = self._call("Calls/connect", {
            "From": extension, "To": number, "CallerId": self.s.exotel_caller_id, "CallType": "trans", "TimeOut": "30", "Record": "false",
            "StatusCallback": self._hook("call-status"), "StatusCallbackEvents[0]": "terminal", "StatusCallbackEvents[1]": "answered",
            "StatusCallbackContentType": "application/json", "CustomField": str(event_id)})
        try:
            return reply["Call"]["Sid"]
        except (KeyError, TypeError):
            raise DeliveryError("Exotel did not start the call") from None

    @staticmethod
    def genuine(key: str, secret: str) -> bool:
        """Exotel does not sign webhooks, so its callback address carries a secret."""
        return bool(secret) and hmac.compare_digest(key.encode(), secret.encode())

    @staticmethod
    def read_sms(fields: dict) -> Incoming:
        return Incoming("sms", Exotel.name, fields["SmsSid"], fields.get("Body", ""), phone=normalise_phone(fields.get("From", "")))

    @staticmethod
    def read_call(fields: dict) -> dict:
        """An answered or finished call: {ref, event_id, state, seconds}."""
        done = fields.get("EventType") != "answered"
        state = {"completed": "ended", "busy": "missed", "no-answer": "missed", "failed": "failed"}.get(fields.get("Status", ""), "ended") if done else "answered"
        custom = str(fields.get("CustomField") or "")
        return {"ref": fields.get("CallSid", ""), "event_id": int(custom) if custom.isdigit() else None, "state": state,
                "seconds": int(float(fields.get("ConversationDuration") or fields.get("Duration") or 0))}


class Mailbox:
    """Any ordinary mailbox: SMTP to send, IMAP to collect."""

    name = "mailbox"

    def __init__(self, s: Settings):
        self.s = s

    @staticmethod
    def _split(address: str, port: int) -> tuple[str, int]:
        host, _, given = address.partition(":")
        return host, int(given or port)

    def send(self, m: Outgoing) -> str:
        _refuse_synthetic(m.to)
        message = EmailMessage()
        message["From"], message["To"] = f"{self.s.institute} <{self.s.email_address}>", m.to
        message["Subject"] = m.subject or f"From {self.s.institute}"
        message["Message-ID"] = make_msgid(domain=self.s.email_address.rpartition("@")[2] or "educrm.local")
        message.set_content(m.text)
        host, port = self._split(self.s.email_smtp, 465)
        try:
            if port == 465:
                server = smtplib.SMTP_SSL(host, port, timeout=15, context=ssl.create_default_context())
            else:
                server = smtplib.SMTP(host, port, timeout=15)
            with server:
                if port != 465 and host not in LOCAL:
                    server.starttls(context=ssl.create_default_context())
                if self.s.email_password and (port == 465 or host not in LOCAL):
                    server.login(self.s.email_address, self.s.email_password)
                server.send_message(message)
        except (OSError, smtplib.SMTPException) as error:
            raise DeliveryError("The mail server did not accept the message") from error
        return message["Message-ID"]

    def collect(self) -> list[Incoming]:
        """Fetch unread mail and mark it read."""
        host, port = self._split(self.s.email_imap, 993)
        box = imaplib.IMAP4(host, port, timeout=15) if host in LOCAL else imaplib.IMAP4_SSL(host, port, timeout=15, ssl_context=ssl.create_default_context())
        found = []
        with box:
            box.login(self.s.email_address, self.s.email_password)
            box.select("INBOX")
            _, ids = box.search(None, "UNSEEN")
            for number in (ids[0] or b"").split()[:50]:
                _, parts = box.fetch(number, "(RFC822)")
                raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
                message = self.read(raw) if raw else None
                if message:
                    found.append(message)
                box.store(number, "+FLAGS", "\\Seen")
        return found

    @staticmethod
    def read(raw: bytes) -> Incoming | None:
        m = email.message_from_bytes(raw, policy=email.policy.default)
        name, address = parseaddr(str(m.get("From", "")))
        address = normalise_email(address)
        if not address or m.get("Auto-Submitted", "no").lower() != "no":
            return None  # out-of-office replies and bounces are not enquiries
        part = m.get_body(preferencelist=("plain", "html"))
        text = part.get_content() if part else ""
        if part and part.get_content_type() == "text/html":
            text = re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", " ", text))
        ref = str(m.get("Message-ID") or hashlib.sha256(raw).hexdigest())
        files = [str(a.get_filename() or "")[:60] for a in m.iter_attachments()] if m.is_multipart() else []
        return Incoming("email", Mailbox.name, ref, _new_part(text), email=address, name=name, subject=str(m.get("Subject", ""))[:150],
                        meta={"attachment": "file", "files": [f for f in files if f][:5]} if files else {})


def _new_part(text: str) -> str:
    """Keep what the student wrote, not the earlier mail quoted below it."""
    kept = []
    for line in text.replace("\r", "").split("\n"):
        if re.match(r"^\s*On .{5,120} wrote:\s*$", line) or re.match(r"^-{2,}\s*Original Message", line, re.I):
            break
        if not line.startswith(">"):
            kept.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()[:4000]
