"""Live updates: push small notices to open screens. Notices carry ids, not data."""
from __future__ import annotations

import asyncio
import json
import threading


class Listener:
    def __init__(self, topics: set[str], loop: asyncio.AbstractEventLoop):
        self.topics, self.loop = topics, loop
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=500)

    def push(self, message: str | None) -> None:
        try:
            self.queue.put_nowait(message)
        except asyncio.QueueFull:
            pass  # a stalled screen refreshes itself when it reconnects


class Bus:
    def __init__(self):
        self._listeners: set[Listener] = set()
        self._lock = threading.Lock()

    def listen(self, *topics: str) -> Listener:
        listener = Listener(set(topics), asyncio.get_running_loop())
        with self._lock:
            self._listeners.add(listener)
        return listener

    def leave(self, listener: Listener) -> None:
        with self._lock:
            self._listeners.discard(listener)

    def online(self, topic: str) -> bool:
        with self._lock:
            return any(topic in listener.topics for listener in self._listeners)

    def send(self, topics: str | list[str] | set[str], kind: str, **data) -> None:
        wanted = {topics} if isinstance(topics, str) else set(topics)
        self._push([x for x in self._now() if x.topics & wanted], kind, data)

    def send_all(self, kind: str, **data) -> None:
        self._push(self._now(), kind, data)

    def _now(self) -> list[Listener]:
        with self._lock:
            return list(self._listeners)

    def _push(self, targets: list[Listener], kind: str, data: dict) -> None:
        message = f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
        for listener in targets:
            try:
                listener.loop.call_soon_threadsafe(listener.push, message)
            except RuntimeError:
                self.leave(listener)  # that screen's loop has closed

    def close(self) -> None:
        for listener in self._now():
            try:
                listener.loop.call_soon_threadsafe(listener.push, None)
            except RuntimeError:
                pass


async def stream(bus: Bus, *topics: str, joined=None):
    """Server-sent events for one open screen, with a heartbeat.

    Listening starts here, inside the stream, so a screen that closes before its first
    notice is never left on the list as if someone were still sitting there."""
    listener = bus.listen(*topics)
    try:
        if joined:
            joined()
        yield "event: ready\ndata: {}\n\n"
        while True:
            try:
                message = await asyncio.wait_for(listener.queue.get(), timeout=15)
            except asyncio.TimeoutError:
                yield ": still here\n\n"
                continue
            if message is None:
                return
            yield message
    finally:
        bus.leave(listener)
