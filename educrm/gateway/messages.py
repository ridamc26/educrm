"""The two shapes every channel is reduced to: one coming in, one going out."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Incoming:
    channel: str  # whatsapp, sms, email, webchat, website, call, walkin
    provider: str
    ref: str  # the provider's own id, so a repeated webhook is ignored
    text: str = ""
    phone: str | None = None
    email: str | None = None
    handle: str | None = None  # WhatsApp id, when the sender hides their number
    name: str = ""
    subject: str = ""
    at: int | None = None
    meta: dict = field(default_factory=dict)


@dataclass
class Outgoing:
    channel: str
    to: str
    text: str
    ref: str  # our event id
    to_kind: str = "phone"
    subject: str = ""
    template: dict | None = None  # {"name", "language", "values"} for approved templates


@dataclass
class Status:
    provider: str
    ref: str
    state: str  # sent, delivered, read, failed


class DeliveryError(Exception):
    """The provider did not accept a message."""
