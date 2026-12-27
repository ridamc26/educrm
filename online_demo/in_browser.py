"""Runs EduCRM inside a browser tab. Nothing in `educrm/` is changed for it.

A browser's own Python has no threads and no network ports. This file supplies the three things
EduCRM needs instead: work is done at once where it would use a thread, the doors are reached by a
function call where they would use a port, and a timer runs the background jobs.
"""
from __future__ import annotations

import asyncio
import hashlib
import http.client
import json
import urllib.parse
from pathlib import Path

import anyio.to_thread

if not hasattr(hashlib, "scrypt"):  # left out of the browser's Python, but `cryptography` has the same function
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    def _scrypt(password, *, salt, n, r, p, maxmem=0, dklen=64):
        return Scrypt(salt=salt, length=dklen, n=n, r=r, p=p).derive(password)
    hashlib.scrypt = _scrypt


async def _at_once(work, *args, **_):
    return work(*args)

anyio.to_thread.run_sync = _at_once  # every place that would hand work to a thread

from educrm import breakin  # noqa: E402  (after the changes above)
from educrm.config import Settings  # noqa: E402
from educrm.doors.office import OfficeDoor  # noqa: E402
from educrm.doors.public import public_door  # noqa: E402
from educrm.seed import seed  # noqa: E402
from educrm.system import EduCRM  # noqa: E402

HERE = "127.0.0.1"  # the office network, as on the server's own screen


class Door:
    """One of EduCRM's doors, reached by a function call."""

    def __init__(self, app):
        self.app = app

    async def ask(self, method: str, target: str, headers, body: bytes, start, piece, address: str = HERE) -> None:
        """Pass on one request. The reply comes back through `start(status, headers)` and `piece(bytes)`."""
        path, _, query = target.partition("?")
        text = lambda x: x if isinstance(x, bytes) else str(x).encode("latin-1")  # noqa: E731
        scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1", "method": method, "scheme": "http",
                 "path": urllib.parse.unquote(path), "raw_path": path.encode(), "query_string": query.encode(), "root_path": "",
                 "headers": [(text(k).lower(), text(v)) for k, v in headers], "client": (address, 0), "server": ("localhost", 80)}

        async def receive() -> dict:
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message: dict) -> None:
            if message["type"] == "http.response.start":
                start(message["status"], json.dumps({k.decode(): v.decode("latin-1") for k, v in message["headers"]}))
            elif message.get("body"):
                piece(message["body"])
        await self.app(scope, receive, send)


doors: dict[int, Door] = {}


class Loopback:
    """Takes the place of `http.client.HTTPConnection` when EduCRM calls its own ports: the break-in
    test does, and so does the demo phone, which posts to the public door as WhatsApp would."""

    def __init__(self, host: str, port: int, source_address=None, **_):
        self.door, self.address = doors[port], source_address[0] if source_address else HERE

    def request(self, method: str, target: str, body: bytes | None = None, headers: dict | None = None) -> None:
        self.status, self._pieces = 0, []

        def start(status: int, _: str) -> None:
            self.status = status
        work = self.door.ask(method, target, (headers or {}).items(), body or b"", start, self._pieces.append, self.address)
        try:
            work.send(None)  # these requests never have to wait, so one step finishes them
        except StopIteration:
            return
        work.close()
        raise RuntimeError("This request tried to wait")

    def getresponse(self) -> "Loopback":
        return self

    def read(self) -> bytes:
        return b"".join(self._pieces)

    def close(self) -> None:
        pass


class OneByOne:
    """Takes the place of a pool of threads. In the browser, requests meant to arrive together follow each other."""

    def __init__(self, _: int):
        pass

    def __enter__(self) -> "OneByOne":
        return self

    def __exit__(self, *_) -> None:
        pass

    def map(self, work, items):
        return map(work, items)


crm: EduCRM | None = None
_open: dict[int, asyncio.Task] = {}


def start(student_url: str, folder: str = "/data") -> str:
    """Make the invented college and open its doors. Returns the one-time link that registers a computer."""
    global crm
    http.client.HTTPConnection, breakin.ThreadPoolExecutor = Loopback, OneByOne
    crm = EduCRM(Settings(data_dir=Path(folder), public_url=student_url, visitor_header="x-visitor", idle_minutes=240))
    seed(crm)
    s = crm.settings
    doors.update({s.office_port: Door(OfficeDoor(crm)), s.public_port: Door(public_door(crm)), s.home_port: Door(OfficeDoor(crm, pretend_ip=breakin.HOME))})
    crm.answers.catch_up()
    return crm.gate.new_setup_token()


async def keep_time() -> None:
    run_due = crm.jobs()
    while True:
        run_due()
        await asyncio.sleep(0.5)


async def ask(number: int, port: int, method: str, target: str, headers: str, body: str, start, piece) -> None:
    """One request from a screen. `stop` ends it early, as closing a tab would."""
    _open[number] = asyncio.current_task()
    try:
        await doors[port].ask(method, target, json.loads(headers).items(), body.encode(), start, piece)
    except asyncio.CancelledError:
        pass
    finally:
        _open.pop(number, None)


def stop(number: int) -> None:
    if number in _open:
        _open[number].cancel()
