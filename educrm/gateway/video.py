"""Video counselling, straight from browser to browser.

The gateway only introduces the two sides. Picture and sound do not pass through
a video company, so there is nothing to pay per minute and nothing is recorded.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from ..db import now
from ..gate import Person, Refused
from .calls import Calls
from .core import HOUR


@dataclass
class Room:
    event_id: int
    student_id: int
    staff_id: int
    opened_at: int
    joined_at: int | None = None


class Video(Calls):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._rooms: dict[int, Room] = {}

    def forget(self) -> None:
        super().forget()
        self._rooms.clear()

    def invite(self, student_id: int, staff: Person, channel: str) -> int:
        """Send the student a private video link and open the room."""
        rule = self.leads.contact_rule(student_id)
        if not rule["open"]:
            raise Refused("NO_CONSENT", rule["why"], 409)
        if channel not in ("whatsapp", "sms", "email"):
            raise Refused("BAD_INPUT", "Send the link by WhatsApp, SMS or email.")
        for room in list(self._rooms.values()):
            if room.staff_id == staff.id:
                self.end_video(room.event_id)
        event_id = self.leads.add_event(student_id, "video", "out", "video", status="waiting", staff_id=staff.id)
        token = self._new_link("video", student_id, 2, event_id)
        url = f"{self.settings.student_url}/v/{token}"
        text = f"{staff.name.split()[0]} from {self.settings.institute} is ready for your video call. Join here: {url}"
        try:
            self._deliver(student_id, channel, text, staff=staff, subject="Your video call", hidden_link=url, system=True,
                          template={"title": "Video call link", "name": "video_link", "language": "en", "values": [staff.name.split()[0], url]})
        except Refused:
            self.db.run("DELETE FROM events WHERE id=?", event_id)
            raise
        self._rooms[event_id] = Room(event_id, student_id, staff.id, now())
        self.log.write("video.invited", **staff.who, student_id=student_id)
        self.answered(student_id, staff, said="")  # a link answers nothing yet
        return event_id

    def _room_for(self, token: str) -> Room:
        room = self._rooms.get(self._link(token, "video")["event_id"])
        if not room:
            raise Refused("LINK_ENDED", "This video call has ended.", 410)
        return room

    def video_page(self, token: str) -> dict:
        room = self._room_for(token)
        return {"institute": self.settings.institute, "counsellor": self.db.value("SELECT name FROM staff WHERE id=?", room.staff_id)}

    def video_topic(self, token: str) -> str:
        return f"video:{self._room_for(token).event_id}"

    def from_student(self, token: str, data: dict) -> None:
        """Pass a connection note from the student's browser to the counsellor's."""
        room = self._room_for(token)
        if data.get("type") == "bye":
            self.end_video(room.event_id)
            return
        self.bus.send(f"staff:{room.staff_id}", "video", event_id=room.event_id, id=room.student_id, signal=data)

    def from_office(self, event_id: int, staff: Person, data: dict) -> None:
        room = self._rooms.get(event_id)
        if not room or room.staff_id != staff.id:
            raise Refused("LINK_ENDED", "This video call has ended.", 410)
        if data.get("type") == "connected" and not room.joined_at:
            room.joined_at = now()
            self.db.run("UPDATE events SET status='answered', at=? WHERE id=?", room.joined_at, event_id)  # the call starts when they join
            self.leads.notify(room.student_id, "student", why="video")
            return
        self.bus.send(f"video:{event_id}", "signal", **data)

    def end_video(self, event_id: int, staff: Person | None = None) -> None:
        room = self._rooms.get(event_id)
        if not room:
            return
        if staff and staff.id != room.staff_id:
            raise Refused("NOT_ALLOWED")
        del self._rooms[event_id]
        seconds = round((now() - room.joined_at) / 1000) if room.joined_at else 0
        self.db.run("UPDATE events SET status=?, meta=? WHERE id=?", "done" if room.joined_at else "missed", json.dumps({"seconds": max(seconds, 1)} if room.joined_at else {}), event_id)
        self.db.run("UPDATE links SET ends_at=? WHERE event_id=? AND kind='video'", now(), event_id)
        self.bus.send(f"video:{event_id}", "signal", type="bye")
        self.bus.send(f"staff:{room.staff_id}", "video", event_id=event_id, id=room.student_id, signal={"type": "bye"})
        self.leads.notify(room.student_id, "student", why="video")

    def tick_video(self) -> None:
        for room in list(self._rooms.values()):
            if now() - (room.joined_at or room.opened_at) > 2 * HOUR:
                self.end_video(room.event_id)
