"""What each message or minute costs, before 18% GST. Sources are in docs/cost-per-seat.xlsx."""
from __future__ import annotations

# Paise, checked 26 December 2026. An office can set its own rates in .env.
WHATSAPP = 11.5  # one reply after the free tier, or one approved template
WHATSAPP_FREE_REPLIES = 1000  # per business number per month
SMS = 22.5  # includes the operator's DLT charge
CALL_MINUTE = 12.0  # a stand-in: no published rate could be confirmed, so set your own
EMAIL = 0.0  # the institute's own mailbox

FREE = ("webchat", "video", "walkin")


def use(settings) -> None:
    """Take this office's own rates."""
    global WHATSAPP, SMS, CALL_MINUTE
    WHATSAPP, SMS, CALL_MINUTE = settings.whatsapp_paise, settings.sms_paise, settings.call_paise


def message(channel: str, *, template: bool, replies_this_month: int) -> float:
    if channel == "whatsapp":
        return 0.0 if not template and replies_this_month < WHATSAPP_FREE_REPLIES else WHATSAPP
    return {"sms": SMS, "email": EMAIL}.get(channel, 0.0)


def call(seconds: int) -> float:
    return round(-(-max(seconds, 0) // 60) * CALL_MINUTE, 2)
