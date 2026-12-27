"""The public door: messages come in, student records never go out.

Webhooks must carry the provider's signature or secret. The only pages here are
the college website and single-use private links. There is no sign-in, no search
and no route that returns a student record.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.parse

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response, StreamingResponse
from starlette.routing import Route

from ..bus import stream
from ..contacts import normalise_phone
from ..gate import Refused
from ..gateway import Status
from ..gateway.live import Exotel, Mailbox, WhatsApp
from .assets import PUBLIC_RULES, Assets

notes = logging.getLogger("educrm")
LIMIT = 256 * 1024


class Throttle:
    """At most `count` tries per minute from one address."""

    def __init__(self, count: int):
        self.count, self._seen, self._lock = count, {}, threading.Lock()

    def allow(self, key: str) -> bool:
        t = time.monotonic()
        with self._lock:
            recent = [x for x in self._seen.get(key, []) if t - x < 60]
            allowed = len(recent) < self.count
            if allowed:
                recent.append(t)
            self._seen[key] = recent
            if len(self._seen) > 5000:
                self._seen = {k: v for k, v in self._seen.items() if v and t - v[-1] < 60}
            return allowed


class TooBig(Exception):
    pass


async def read_body(request: Request, limit: int = LIMIT) -> bytes:
    body = bytearray()
    async for piece in request.stream():
        body += piece
        if len(body) > limit:
            raise TooBig
    return bytes(body)


def public_door(crm) -> Starlette:
    gw, settings = crm.gateway, crm.settings
    assets = Assets(["public", "shared"], PUBLIC_RULES)
    forms, chats = Throttle(12), Throttle(60)

    def visitor(request: Request) -> str:
        """The visitor's address. Only a tunnel on this same computer may pass one on in a header."""
        ip = request.client.host if request.client else "?"
        if settings.visitor_header and ip in ("127.0.0.1", "::1"):
            return request.headers.get(settings.visitor_header, ip)[:45]
        return ip

    def answer(data=None, status: int = 200) -> JSONResponse:
        return JSONResponse(data if data is not None else {"ok": True}, status, {**PUBLIC_RULES, "Cache-Control": "no-store"})

    def handler(work, throttle: Throttle | None = None):
        """Wrap a plain function: read JSON, run it off the event loop, turn refusals into messages."""
        async def endpoint(request: Request) -> Response:
            if throttle and not throttle.allow(visitor(request)):
                return answer({"error": {"code": "TRY_LATER", "message": "Too many tries. Wait a minute and try again."}}, 429)
            try:
                raw = await read_body(request)
                data = json.loads(raw) if raw else {}
                if not isinstance(data, dict):
                    raise ValueError
                return answer(await run_in_threadpool(work, data, **request.path_params))
            except TooBig:
                return answer({"error": {"code": "TOO_BIG", "message": "That is too long."}}, 413)
            except ValueError:
                return answer({"error": {"code": "BAD_INPUT", "message": "That could not be read."}}, 400)
            except Refused as r:
                return answer({"error": {"code": r.code, "message": r.message, **r.extra}}, r.status)
            except Exception:
                notes.exception("Public door error on %s", request.url.path.split("/")[1])
                return answer({"error": {"code": "ERROR", "message": "Something went wrong. Please try again."}}, 500)
        return endpoint

    def page(name: str):
        async def endpoint(request: Request) -> Response:
            return assets.reply(request, name)
        return endpoint

    async def asset(request: Request) -> Response:
        return assets.reply(request, "/" + request.path_params["name"])

    # ---- webhooks: signed or refused ----------------------------------------

    def forged(channel: str, ip: str) -> Response:
        crm.gate.refused("FORGED_MESSAGE", ip=ip, what=channel)
        return PlainTextResponse("Signature needed", 401)

    async def whatsapp_check(request: Request) -> Response:
        q = request.query_params
        if q.get("hub.mode") == "subscribe" and settings.whatsapp_verify_token and q.get("hub.verify_token") == settings.whatsapp_verify_token:
            return PlainTextResponse(q.get("hub.challenge", ""))
        return PlainTextResponse("No", 403)

    def take_whatsapp(raw: bytes) -> None:
        for item in WhatsApp.read(raw):
            gw.status(item) if isinstance(item, Status) else gw.receive(item)

    def take_exotel(kind: str, fields: dict) -> None:
        if kind == "sms":
            message = Exotel.read_sms(fields)
            if message.phone:
                gw.receive(message)
        elif kind == "sms-status":
            gw.status(Status(Exotel.name, fields.get("SmsSid", ""), {"sent": "delivered", "failed": "failed", "failed_dnd": "failed"}.get(fields.get("Status", ""), "sent")))
        elif kind == "call-status":
            change = Exotel.read_call(fields)
            if change["event_id"]:
                gw.call_changed(change["event_id"], change["state"], change["seconds"] or None)
        elif kind == "call":
            number = normalise_phone(fields.get("CallFrom") or fields.get("From", ""))
            if number:
                gw.ring_in(number, fields.get("CallSid", ""), gw.live.get("call") or crm.outside)
        elif kind == "email":
            message = Mailbox.read(fields["raw"])
            if message:
                gw.receive(message)

    async def hook(request: Request) -> Response:
        kind, ip = request.path_params["kind"], visitor(request)
        try:
            raw = await read_body(request)
        except TooBig:
            return PlainTextResponse("Too large", 413)
        if kind == "whatsapp":
            if not WhatsApp.genuine(raw, request.headers.get("x-hub-signature-256", ""), settings.whatsapp_app_secret):
                return forged(kind, ip)
            work = (take_whatsapp, raw)
        elif kind in ("sms", "sms-status", "call", "call-status", "email"):
            if not Exotel.genuine(request.query_params.get("key", ""), settings.exotel_hook_secret):
                return forged(kind, ip)
            if kind == "email":
                fields = {"raw": raw}
            elif "json" in request.headers.get("content-type", ""):
                fields = json.loads(raw or b"{}")
            else:
                fields = {**dict(request.query_params), **dict(urllib.parse.parse_qsl(raw.decode("utf-8", "replace")))}
            work = (take_exotel, kind, fields)
        else:
            return PlainTextResponse("Not found", 404)
        try:
            await run_in_threadpool(*work)
        except Exception:  # answer 500 so the provider tries again
            notes.exception("Could not take in a %s webhook", kind)
            return PlainTextResponse("Try again", 500)
        return PlainTextResponse("OK")

    # ---- live updates for one chat, one video call ----------------------------

    async def follow(request: Request, topic_of, token: str) -> Response:
        try:
            topic = await run_in_threadpool(topic_of, token)
        except Refused as r:
            return answer({"error": {"code": r.code, "message": r.message}}, r.status)
        return StreamingResponse(stream(crm.bus, topic), media_type="text/event-stream",
                                 headers={**PUBLIC_RULES, "Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    async def chat_stream(request: Request) -> Response:
        return await follow(request, gw.chat_topic, request.path_params["token"])

    async def video_stream(request: Request) -> Response:
        return await follow(request, gw.video_topic, request.path_params["token"])

    def programmes(_: dict) -> dict:
        rows = crm.db.all("SELECT id, name, level, duration, eligibility, deadline FROM programmes ORDER BY id")
        return {"institute": settings.institute, "programmes": [dict(r) for r in rows], "demo": settings.demo}

    def say(data: dict) -> None:
        gw.chat_say(str(data.get("token", "")), str(data.get("text", "")))

    def signal(data: dict, token: str) -> None:
        kind = data.get("type")
        if kind not in ("hello", "answer", "ice", "bye"):
            raise Refused("BAD_INPUT", "Unknown step.")
        gw.from_student(token, {k: data[k] for k in ("type", "sdp", "candidate") if k in data})

    routes = [
        Route("/", page("/college.html")),
        Route("/c/{token}", page("/consent.html")),
        Route("/d/{token}", page("/copy.html")),
        Route("/v/{token}", page("/video.html")),
        Route("/hooks/whatsapp", whatsapp_check, methods=["GET"]),
        Route("/hooks/{kind}", hook, methods=["POST"]),
        Route("/open/programmes", handler(programmes), methods=["POST"]),
        Route("/open/enquiry", handler(gw.enquire, forms), methods=["POST"]),
        Route("/open/chat", handler(gw.chat_start, forms), methods=["POST"]),
        Route("/open/chat/say", handler(say, chats), methods=["POST"]),
        Route("/open/chat/history", handler(lambda d: gw.chat_history(str(d.get("token", ""))), Throttle(240)), methods=["POST"]),
        Route("/open/chat/{token}/live", chat_stream, methods=["GET"]),
        Route("/open/consent/{token}", handler(lambda d, token: gw.consent_page(token), Throttle(60)), methods=["POST"]),
        Route("/open/consent/{token}/answer", handler(lambda d, token: gw.answer_consent(token, d.get("agree") is True), forms), methods=["POST"]),
        Route("/open/copy/{token}", handler(lambda d, token: gw.read_copy(token), Throttle(60)), methods=["POST"]),
        Route("/open/video/{token}", handler(lambda d, token: gw.video_page(token), Throttle(60)), methods=["POST"]),
        Route("/open/video/{token}/signal", handler(signal, Throttle(600)), methods=["POST"]),
        Route("/open/video/{token}/live", video_stream, methods=["GET"]),
    ]
    if crm.outside:  # demo only: a student's phone you can hold
        routes += _phone_routes(crm, handler, page)
    routes.append(Route("/{name:path}", asset, methods=["GET"]))
    return Starlette(routes=routes)


def _phone_routes(crm, handler, page) -> list[Route]:
    import http.client

    outside, gw = crm.outside, crm.gateway

    def post_hook(call: dict) -> None:
        """Deliver to our own public door over HTTP, exactly as a provider would."""
        body = call.get("body")
        headers = call.get("headers", {"content-type": "message/rfc822"})
        if body is None:
            body, headers = urllib.parse.urlencode(call["fields"]).encode(), {"content-type": "application/x-www-form-urlencoded"}
        query = "?" + urllib.parse.urlencode(call["query"]) if call.get("query") else ""
        if crm.settings.tls:
            import ssl
            connection = http.client.HTTPSConnection("127.0.0.1", crm.settings.public_port, timeout=10, context=ssl._create_unverified_context())
        else:
            connection = http.client.HTTPConnection("127.0.0.1", crm.settings.public_port, timeout=10)
        try:
            connection.request("POST", call["path"] + query, body, headers)
            if connection.getresponse().status != 200:
                raise Refused("NOT_SENT", "The message was not delivered.", 502)
        finally:
            connection.close()

    def person(phone: str) -> dict:
        found = next((p for p in outside.people() if p["phone"] == phone), None)
        if not found:
            raise Refused("NOT_FOUND", "Choose a phone from the list.", 404)
        return found

    def people(_: dict) -> dict:
        return {"people": outside.people(), "institute": crm.settings.institute}

    def history(data: dict) -> dict:
        who = person(data.get("phone", ""))
        call = next((c for c in list(gw._calls.values()) if c.number == who["phone"]), None)
        return {"person": who, "messages": outside.history(who["phone"], who["email"] or "-"), "ringing": bool(call and not call.answered_at),
                "talking": bool(call and call.answered_at), "incoming": bool(call and call.direction == "out")}

    def write(data: dict) -> None:
        who, channel, text = person(data.get("phone", "")), data.get("channel"), str(data.get("text", "")).strip()
        if channel not in ("whatsapp", "sms", "email") or not text:
            raise Refused("BAD_INPUT", "Write a message first.")
        post_hook(outside.write(who["email"] if channel == "email" else who["phone"], channel, text[:2000], who["name"], str(data.get("subject", ""))[:120]))

    def call(data: dict) -> dict:
        who, step = person(data.get("phone", "")), data.get("step")
        if step == "dial" and sum(1 for c in list(gw._calls.values()) if c.direction == "in" and not c.answered_at) > 2:
            raise Refused("TRY_LATER", "The line is busy. Try again in a minute.", 429)
        if step == "dial":
            post_hook({"path": "/hooks/call", "query": {"key": crm.settings.exotel_hook_secret}, "fields": {"CallSid": f"sim-{time.time_ns()}", "CallFrom": who["phone"]}})
        else:
            active = next((c for c in list(gw._calls.values()) if c.number == who["phone"]), None)
            if active and step in ("answer", "end") and not (step == "answer" and active.direction == "in"):
                gw.call_changed(active.event_id, "answered" if step == "answer" else "ended")
        return history(data)

    async def live(request: Request) -> Response:
        phone = "+" + request.path_params["phone"]
        return StreamingResponse(stream(crm.bus, f"phone:{phone}", f"phone:{next((p['email'] for p in outside.people() if p['phone'] == phone), '-')}"),
                                 media_type="text/event-stream", headers={**PUBLIC_RULES, "Cache-Control": "no-store"})

    return [
        Route("/phone", page("/phone.html")),
        Route("/phone/people", handler(people), methods=["POST"]),
        Route("/phone/history", handler(history), methods=["POST"]),
        Route("/phone/write", handler(write), methods=["POST"]),
        Route("/phone/call", handler(call), methods=["POST"]),
        Route("/phone/{phone}/live", live, methods=["GET"]),
    ]
