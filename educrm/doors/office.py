"""The office door: the CRM itself, behind network, device, session and role checks."""
from __future__ import annotations

import html
import json
import logging

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from ..bus import stream
from ..db import now
from ..gate import Refused, _hash
from ..office_api import ALL, ROUTES, OfficeApi
from .assets import COMMON, OFFICE_RULES, Assets
from .public import Throttle, TooBig, read_body

notes = logging.getLogger("educrm")
NO_STORE = {**OFFICE_RULES, "Cache-Control": "no-store"}
QUIET = {"SIGN_IN", "LOCKED", "BAD_INPUT", "NOT_FOUND", "REASON_NEEDED"}  # everyday answers, not refusals worth logging

OUTSIDE_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>EduCRM opens only in the office</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#1d3a9e;color:#1a2760;font:17px/1.5 system-ui,sans-serif}
main{box-sizing:border-box;background:#fff;width:min(35.6rem,92vw);padding:2.2rem 2.2rem 2rem 3.4rem;position:relative}main:before{content:"";position:absolute;inset:0 auto 0 2.2rem;border-left:2px solid #e4575c}
h1{font-size:1.6rem;line-height:1.2;margin:0 0 .7rem}p{margin:.6rem 0}b{font-weight:600}</style>
<main><h1>EduCRM opens only in the office</h1><p>Student data stays on the office network. You are connecting from <b>%s</b>, which is outside it.</p>
<p>Come back on an office computer. This attempt was logged and the manager can see it.</p></main></html>"""


RELAYED = {b"forwarded", b"via", b"x-forwarded-for", b"x-real-ip", b"cf-connecting-ip", b"cf-ray"}


class OfficeDoor:
    """An ASGI app. `pretend_ip` lets the demo behave like a connection from home."""

    def __init__(self, crm, pretend_ip: str | None = None):
        self.crm, self.pretend_ip = crm, pretend_ip
        self.api = OfficeApi(crm)
        self.assets = Assets(["office", "shared"], OFFICE_RULES)
        self.sign_ins = Throttle(30)
        routes = [Route(path, self._guard(getattr(self.api, name), roles, 1 << 20 if name == "bring_in" else 1 << 16), methods=[method]) for method, path, roles, name in ROUTES]
        routes += [
            Route("/api/hello", self._hello, methods=["POST"]), Route("/api/device/register", self._register, methods=["POST"]),
            Route("/api/sign-in", self._sign_in, methods=["POST"]), Route("/api/sign-out", self._guard(self._sign_out, ALL, allow_locked=True), methods=["POST"]),
            Route("/api/lock", self._guard(self._lock, ALL), methods=["POST"]), Route("/api/unlock", self._guard(self._unlock, ALL, allow_locked=True), methods=["POST"]),
            Route("/api/live", self._live, methods=["GET"]),
            Route("/api/export/{rest:path}", self._export, methods=["GET", "POST"]), Route("/api/export", self._export, methods=["GET", "POST"]),
            Route("/api/students/export", self._export, methods=["GET", "POST"]), Route("/api/students.csv", self._export, methods=["GET"]),
            Route("/api/{rest:path}", self._nothing, methods=["GET", "POST", "PUT", "PATCH", "DELETE"]),
            Route("/", self._page), Route("/{name:path}", self._asset),
        ]
        self.app = Starlette(routes=routes)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # Check 1, before anything else runs. Only the connection's own address counts. A request that a
        # proxy or tunnel passed on is refused, so a tunnel set up by mistake cannot let anyone in.
        ip = self.pretend_ip or (scope["client"][0] if scope.get("client") else "")
        relayed = any(name in RELAYED for name, _ in scope["headers"])
        if relayed or not self.crm.gate.office_network(ip):
            await run_in_threadpool(self.crm.gate.refused, "OUTSIDE_OFFICE", ip=ip, what=f"{scope['method']} {scope['path']}")
            await self._outside(scope, "a tunnel or proxy" if relayed and not self.pretend_ip else ip)(scope, receive, send)
            return
        scope["office_ip"] = ip
        await self.app(scope, receive, send)

    def _outside(self, scope, ip: str) -> Response:
        if scope["path"].startswith("/api/"):
            return self._error(Refused("OUTSIDE_OFFICE"))
        return HTMLResponse(OUTSIDE_PAGE % html.escape(ip), 403, {**COMMON, "Cache-Control": "no-store", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"})

    @staticmethod
    def _answer(data=None) -> JSONResponse:
        return JSONResponse(data if data is not None else {"ok": True}, 200, NO_STORE)

    @staticmethod
    def _error(r: Refused) -> JSONResponse:
        return JSONResponse({"error": {"code": r.code, "message": r.message, **r.extra}}, r.status, NO_STORE)

    # ---- the checks ------------------------------------------------------------

    @staticmethod
    def _target(request: Request) -> str:
        return request.url.path + (f"?{request.url.query}" if request.url.query else "")

    @staticmethod
    def _token(request: Request) -> str:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        return token if scheme == "Bearer" else ""

    def _device(self, request: Request, raw: bytes) -> dict:
        return self.crm.gate.check_proof(request.method, self._target(request), raw, self._token(request), request.headers.get("x-educrm-proof", ""))

    def _refusal(self, request: Request, r: Refused) -> Response:
        if r.code not in QUIET:
            header = request.headers.get("x-educrm-proof", "").split(".")[0]
            known = self.crm.db.value("SELECT id FROM devices WHERE id=?", header[:20])
            person = self.crm.db.value("SELECT staff_id FROM sessions WHERE token_hash=?", _hash(self._token(request)))  # whose sign-in was used
            self.crm.gate.refused(r.code, ip=request.scope["office_ip"], device_id=known, staff_id=person, what=f"{request.method} {request.url.path}")
        return self._error(r)

    def _guard(self, work, roles, limit: int = 1 << 16, allow_locked: bool = False):
        """Wrap one function with checks 2, 3 and 4."""
        def run(request: Request, raw: bytes) -> Response:
            try:
                device = self._device(request, raw)
                active = request.headers.get("x-educrm-quiet") != "1"  # background refreshes do not keep a screen awake
                person = self.crm.gate.person(self._token(request), device, request.scope["office_ip"], active, allow_locked)
                if person.role not in roles:
                    raise Refused("NOT_ALLOWED")
                body = json.loads(raw) if raw else {}
                if not isinstance(body, dict):
                    raise ValueError
                return self._answer(work(person, body, **request.path_params))
            except Refused as r:
                return self._refusal(request, r)
            except (ValueError, TypeError, KeyError) as error:
                notes.info("Bad request to %s: %s", request.url.path, type(error).__name__)
                return self._error(Refused("BAD_INPUT", "That could not be read. Check what you entered."))
            except Exception:
                notes.exception("Error in %s", request.url.path)
                return JSONResponse({"error": {"code": "ERROR", "message": "Something went wrong on the server. Try again."}}, 500, NO_STORE)

        async def endpoint(request: Request) -> Response:
            try:
                raw = await read_body(request, limit)
            except TooBig:
                return self._error(Refused("BAD_INPUT", "That is too long.", 413))
            return await run_in_threadpool(run, request, raw)
        return endpoint

    # ---- before sign-in ----------------------------------------------------------

    async def _hello(self, request: Request) -> Response:
        """What a computer may know before it is trusted: the clock, and its own status."""
        def work(raw: bytes) -> dict:
            body, s, gate = json.loads(raw or b"{}"), self.crm.settings, self.crm.gate
            status = gate.describe_device(gate.device_id(str(body["public_key"]))) if body.get("public_key") else {"status": "unknown"}
            out = {"now": now(), "institute": s.institute, "demo": s.demo, "device": status, "network": gate.office_network(request.scope["office_ip"])}
            if s.demo and status["status"] == "registered":
                from ..seed import DEMO_PASSWORD
                people = self.crm.db.all("SELECT login, name, role FROM staff WHERE active=1 ORDER BY (role='counsellor') DESC, (role='lead') DESC, id")
                out |= {"people": [dict(p) for p in people], "password": DEMO_PASSWORD}
            return out
        return await self._plain(request, work)

    async def _register(self, request: Request) -> Response:
        def work(raw: bytes) -> dict:
            body = json.loads(raw)
            return self.crm.gate.ask_to_register(str(body["public_key"]), str(body.get("label", "")), str(body.get("browser", "")), request.scope["office_ip"], str(body.get("setup", "")))
        return await self._plain(request, work, self.sign_ins)

    async def _sign_in(self, request: Request) -> Response:
        def work(raw: bytes) -> dict:
            body = json.loads(raw)
            return self.crm.gate.sign_in(str(body.get("login", "")), str(body.get("password", "")), self._device(request, raw), request.scope["office_ip"])
        return await self._plain(request, work, self.sign_ins)

    async def _plain(self, request: Request, work, throttle: Throttle | None = None) -> Response:
        """The three requests a computer may make before anyone has signed in."""
        if throttle and not throttle.allow(request.scope["office_ip"]):
            return self._error(Refused("TRY_LATER", "Too many tries. Wait a minute and try again."))
        try:
            return self._answer(await run_in_threadpool(work, await read_body(request, 4096)))
        except TooBig:
            return self._error(Refused("BAD_INPUT", "That is too long.", 413))
        except Refused as r:
            return await run_in_threadpool(self._refusal, request, r)
        except (ValueError, TypeError, KeyError):
            return self._error(Refused("BAD_INPUT", "That could not be read."))

    # ---- session -------------------------------------------------------------------

    def _sign_out(self, person, _: dict) -> None:
        self.crm.gate.sign_out(person)

    def _lock(self, person, _: dict) -> None:
        self.crm.gate.lock(person)

    def _unlock(self, person, body: dict) -> None:
        self.crm.gate.unlock(person, str(body.get("password", "")))

    async def _live(self, request: Request) -> Response:
        """Live notices for one signed-in person. They carry ids only."""
        def check():
            return self.crm.gate.person(self._token(request), self._device(request, b""), request.scope["office_ip"], active=False)
        try:
            person = await run_in_threadpool(check)
        except Refused as r:
            return await run_in_threadpool(self._refusal, request, r)
        topics = [f"staff:{person.id}", f"device:{person.device_id}"] + ([f"team:{person.team_id}"] if person.role == "lead" else []) + (["managers"] if person.role == "manager" else [])
        joined = lambda: self.crm.bus.send({f"team:{person.team_id}", "managers"}, "floor")  # noqa: E731
        return StreamingResponse(stream(self.crm.bus, *topics, joined=joined), media_type="text/event-stream", headers=NO_STORE)

    # ---- everything else -------------------------------------------------------------

    async def _export(self, request: Request) -> Response:
        """There is no export. Asking for one is logged and raises an alert."""
        def work() -> Response:
            who = {}
            try:
                device = self._device(request, b"")
                who = {"device_id": device["id"], "staff_id": self.crm.gate.person(self._token(request), device, request.scope["office_ip"]).id}
            except Refused:
                pass
            self.crm.gate.refused("EXPORT_BLOCKED", ip=request.scope["office_ip"], what=request.url.path, **who)
            return self._error(Refused("EXPORT_BLOCKED"))
        return await run_in_threadpool(work)

    async def _nothing(self, request: Request) -> Response:
        return self._error(Refused("NOT_FOUND", "There is nothing at this address.", 404))

    async def _page(self, request: Request) -> Response:
        return self.assets.reply(request, "/index.html")

    async def _asset(self, request: Request) -> Response:
        return self.assets.reply(request, "/" + request.path_params["name"])
