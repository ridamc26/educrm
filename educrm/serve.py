"""Runs the doors: office, public and, in a demo, a pretend home connection."""
from __future__ import annotations

import asyncio
import errno
import http.client
import json
import os
import signal
import socket
import ssl
import threading

import uvicorn

from .doors.office import OfficeDoor
from .doors.public import public_door
from .system import EduCRM

HOME_ADDRESS = "203.0.113.25"  # a documentation address, never a real one


class _Server(uvicorn.Server):
    """Three servers share one loop, so signals are handled once, below."""

    def capture_signals(self):
        import contextlib
        return contextlib.nullcontext()


def _bind(host: str, port: int) -> socket.socket:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    s = socket.socket(family, socket.SOCK_STREAM, socket.IPPROTO_TCP)  # named, or asyncio leaves small replies waiting 40 ms for company
    try:
        if os.name == "posix":  # lets EduCRM restart at once; on Windows the same option would let two programs share a port
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if family == socket.AF_INET6:
            s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        s.bind((host, port))
    except OSError:
        s.close()
        raise
    return s


def open_port(host: str, port: int) -> list[socket.socket]:
    """Take a port, on both of this computer's own addresses.

    Browsers on Windows try ::1 first when asked for localhost, and wait before they try
    127.0.0.1. Answering on both keeps every click quick.
    """
    held = [_bind(host, port)]
    try:
        held.append(_bind("::1", port))
    except OSError as error:
        if error.errno in (errno.EADDRINUSE, errno.EACCES):
            held[0].close()
            raise
    return held  # a computer without IPv6 simply has one


def port_free(host: str, port: int) -> bool:
    try:
        for s in open_port(host, port):
            s.close()
        return True
    except OSError:
        return False


def is_educrm(port: int, tls: bool = False) -> bool:
    """Is the program that holds this port another EduCRM window?"""
    try:
        if tls:
            c = http.client.HTTPSConnection("127.0.0.1", port, timeout=3, context=ssl._create_unverified_context())
        else:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            c.request("POST", "/api/hello", b"{}")
            said = json.loads(c.getresponse().read())
            return "institute" in said or (said.get("error") or {}).get("code") == "OUTSIDE_OFFICE"
        finally:
            c.close()
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return False


def _calm(loop: asyncio.AbstractEventLoop, context: dict) -> None:
    """Closing a tab in the middle of a request is normal. Windows reports it as an error, so stay quiet about it."""
    if not isinstance(context.get("exception"), (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
        loop.default_exception_handler(context)


class Doors:
    def __init__(self, crm: EduCRM):
        self.crm, s = crm, crm.settings
        host = "0.0.0.0" if s.lan else "127.0.0.1"
        common = {"access_log": False, "log_level": "warning", "server_header": False, "proxy_headers": False, "timeout_keep_alive": 75, "timeout_graceful_shutdown": 1, "lifespan": "off", "ws": "none"}
        if s.tls:
            from .certificate import office_certificate
            cert, key, self.authority = office_certificate(s.data_dir / "keys", s.institute)
            common |= {"ssl_certfile": str(cert), "ssl_keyfile": str(key)}
        plan = [(OfficeDoor(crm), host, s.office_port), (public_door(crm), host, s.public_port)]
        if s.demo:
            plan.append((OfficeDoor(crm, pretend_ip=HOME_ADDRESS), "127.0.0.1", s.home_port))
        self.plan = plan
        self.servers = [_Server(uvicorn.Config(app, host=h, port=p, **common)) for app, h, p in plan]
        self._held: list[list[socket.socket]] = []

    def open(self) -> list[int]:
        """Take every port now, before anything else changes. Returns the ports that are busy."""
        busy = []
        for _, host, port in self.plan:
            try:
                self._held.append(open_port(host, port))
            except OSError:
                busy.append(port)
        if busy:
            self._let_go()
        return busy

    def _let_go(self) -> None:
        for held in self._held:
            for s in held:
                s.close()
        self._held = []

    async def run(self) -> None:
        if not self._held and (busy := self.open()):
            raise OSError(f"Port {', '.join(map(str, busy))} is already in use")
        asyncio.get_running_loop().set_exception_handler(_calm)
        self.crm.start()
        try:
            await asyncio.gather(*(s.serve(sockets=held) for s, held in zip(self.servers, self._held)))
        finally:
            self.crm.close()

    def stop(self, *_) -> None:
        self.crm.bus.close()
        for s in self.servers:
            s.should_exit = True

    def run_forever(self) -> None:
        signal.signal(signal.SIGINT, self.stop)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, self.stop)
        asyncio.run(self.run())

    # Used by the tests: run in the background, then stop.
    def __enter__(self) -> "Doors":
        self._thread = threading.Thread(target=lambda: asyncio.run(self.run()), daemon=True)
        self._thread.start()
        import time
        for _ in range(200):
            if all(s.started for s in self.servers):
                return self
            time.sleep(0.05)
        raise RuntimeError("The servers did not start")

    def __exit__(self, *_) -> None:
        self.stop()
        self._thread.join(timeout=10)
