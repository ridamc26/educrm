"""Calls through the office's own phone server and a plain SIP trunk.

Asterisk is open source and runs on the same small computer as EduCRM, so the only
charge is the telephone company's. EduCRM talks to it over its local management
port. Desk phones show the institute's number for every call, in and out; the
student's number stays between EduCRM and Asterisk.

The dial plan it needs is in deploy/asterisk/.
"""
from __future__ import annotations

import logging
import queue
import socket
import threading
import time
from typing import Callable

from ..config import Settings
from .messages import DeliveryError

notes = logging.getLogger("educrm")
LINE = "\r\n"


class Asterisk:
    name = "asterisk"

    def __init__(self, s: Settings, changed: Callable, arrived: Callable):
        """`changed(event_id, state, seconds)` and `arrived(number, ref)` report back to the gateway."""
        self.s, self._changed, self._arrived = s, changed, arrived
        self._socket: socket.socket | None = None
        self._lock = threading.Lock()
        self._channels: dict[int, str] = {}  # our event id -> Asterisk's channel
        self._waiting: dict[str, int] = {}  # an incoming call's Asterisk id -> our event id
        self._answers: dict[str, dict | None] = {}  # None until the phone server replies
        self._ready = threading.Condition()
        self._events: queue.SimpleQueue = queue.SimpleQueue()
        self._closing = False
        self._number = 0
        threading.Thread(target=self._keep_connected, name="educrm-asterisk", daemon=True).start()
        threading.Thread(target=self._report, name="educrm-asterisk-events", daemon=True).start()

    # ---- what the gateway asks for ------------------------------------------

    def dial(self, event_id: int, extension: str, number: str) -> str:
        """Ring the counsellor's desk phone, then the student."""
        ref = self._channels[event_id] = f"educrm-{event_id}-{int(time.time())}"  # we name the call, so it can be cancelled at any moment
        reply = self._ask("Originate", ChannelId=ref, Channel=self.s.asterisk_desk.format(extension=extension), Context="educrm-out", Exten=number.lstrip("+"), Priority="1",
                          CallerID=f'"Admissions" <{self.s.asterisk_line}>', Timeout="25000", Async="true", Variable=f"__EDUCRM_ID={event_id}")
        if reply.get("Response") != "Success":
            raise DeliveryError(f"The phone server said: {reply.get('Message', 'no')}")
        return ref

    def connect(self, event_id: int, extension: str) -> None:
        """A counsellor pressed Answer: bring the waiting student to their desk phone."""
        channel = self._channels.get(event_id)
        if not channel or self._ask("Redirect", Channel=channel, Context="educrm-desk", Exten=extension, Priority="1").get("Response") != "Success":
            raise DeliveryError("The caller has hung up")

    def hang_up(self, event_id: int) -> None:
        channel = self._channels.get(event_id)
        if channel:
            self._ask("Hangup", Channel=channel, Cause="16")

    def matched(self, ref: str, event_id: int, channel: str) -> None:
        self._waiting[ref] = event_id
        self._channels[event_id] = channel

    @property
    def online(self) -> bool:
        return self._socket is not None

    def close(self) -> None:
        self._closing = True
        self._events.put(None)
        if self._socket:
            try:
                self._socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    # ---- the management connection --------------------------------------------

    def _send(self, action: str, fields: dict) -> str:
        with self._lock:
            if not self._socket:
                raise DeliveryError("The phone server is not answering")
            self._number += 1
            mark = f"educrm-{self._number}"
            lines = [f"Action: {action}", f"ActionID: {mark}"]
            for key, value in fields.items():  # a line break in a value would start a new command
                lines.append(f"{key}: {str(value).replace(chr(13), ' ').replace(chr(10), ' ')}")
            try:
                self._socket.sendall((LINE.join(lines) + LINE * 2).encode())
            except OSError as error:
                raise DeliveryError("The phone server is not answering") from error
            return mark

    def _ask(self, action: str, **fields) -> dict:
        with self._ready:
            mark = self._send(action, fields)
            self._answers[mark] = None
            self._ready.wait_for(lambda: self._answers[mark], timeout=5)
            answer = self._answers.pop(mark)
        if not answer:
            raise DeliveryError("The phone server did not answer in time")
        return answer

    def _keep_connected(self) -> None:
        host, _, port = self.s.asterisk_host.partition(":")
        while not self._closing:
            try:
                with socket.create_connection((host, int(port or 5038)), timeout=5) as connection:
                    connection.settimeout(None)
                    reader = connection.makefile("r", encoding="utf-8", errors="replace", newline="\n")
                    reader.readline()  # the greeting
                    self._socket = connection
                    self._send("Login", {"Username": self.s.asterisk_user, "Secret": self.s.asterisk_secret, "Events": "user"})
                    self._listen(reader)
            except OSError:
                pass
            finally:
                self._socket = None
            if not self._closing:
                time.sleep(3)

    def _listen(self, reader) -> None:
        packet: dict[str, str] = {}
        for line in reader:
            line = line.rstrip("\r\n")
            if line:
                key, _, value = line.partition(":")
                packet.setdefault(key.strip(), value.strip())
                continue
            if "Response" in packet and "ActionID" in packet:
                if packet.get("Message") == "Authentication failed":
                    notes.error("Asterisk refused the sign-in. Check EDUCRM_ASTERISK_USER and EDUCRM_ASTERISK_SECRET")
                    self._closing = True
                    return
                with self._ready:
                    if packet["ActionID"] in self._answers:  # else nobody is waiting for it any more
                        self._answers[packet["ActionID"]] = packet
                        self._ready.notify_all()
            elif packet.get("UserEvent") == "EduCRM":
                self._events.put(packet)
            packet = {}

    def _report(self) -> None:
        """Handle events one at a time, in the order they happened."""
        while (packet := self._events.get()) is not None:
            self._follow(packet)

    def _follow(self, p: dict) -> None:
        """Turn a dial plan event into a call state."""
        try:
            state, event_id = p.get("State"), int(p["Id"]) if p.get("Id", "").isdigit() else self._waiting.get(p.get("Ref", ""))
            if state == "incoming":
                self._arrived(p.get("From", ""), p.get("Ref", ""), p.get("Channel", ""))
            elif event_id and state in ("ringing", "answered"):
                self._changed(event_id, state, None)
            elif event_id and state == "over":
                self._channels.pop(event_id, None)
                self._waiting.pop(p.get("Ref", ""), None)
                self._changed(event_id, "ended", int(p["Seconds"]) if p.get("Seconds", "").isdigit() else None)
        except Exception:
            notes.exception("Could not follow a phone server event")
