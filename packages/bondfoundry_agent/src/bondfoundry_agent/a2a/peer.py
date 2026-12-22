"""A2A message shape + per-peer queue.

Each agent session has one queue. ``send`` enqueues; ``receive_one``
pops the next message. The router validates cross-session policy
before calling either. Queues are bounded — exceeding the bound
returns ``A2AProtocolError`` so a misbehaving peer can't memory-pin
the receiver.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any


class A2AProtocolError(Exception):
    """Raised when A2A delivery fails (queue full, peer unknown, etc.)."""


@dataclass(frozen=True)
class A2AMessage:
    """One A2A envelope.

    ``request_id`` ties replies back to the originating message; the
    receiver echoes it on the corresponding ``A2AMessage`` so the
    sender can correlate. ``audit_id`` is the audit row written when
    the message was accepted into the router (for evidence-pack joins).
    """

    request_id: str
    sender_session_id: str
    recipient_session_id: str
    tenant_id: str
    role: str  # "request" | "reply" | "broadcast"
    content: dict[str, Any]
    ts: float = field(default_factory=time.time)
    audit_id: int | None = None


class A2APeer:
    """A bounded per-session inbox."""

    def __init__(self, session_id: str, *, max_pending: int = 128) -> None:
        if isinstance(max_pending, bool) or not isinstance(max_pending, int) or max_pending <= 0:
            raise ValueError(f"max_pending must be a positive integer, got {max_pending!r}")
        self.session_id = session_id
        self._queue: asyncio.Queue[A2AMessage] = asyncio.Queue(maxsize=max_pending)

    async def deliver(self, message: A2AMessage) -> None:
        try:
            self._queue.put_nowait(message)
        except asyncio.QueueFull as exc:
            raise A2AProtocolError(
                f"peer {self.session_id} inbox full ({self._queue.maxsize})"
            ) from exc

    async def receive_one(self, timeout: float | None = None) -> A2AMessage | None:
        try:
            return await asyncio.wait_for(self._queue.get(), timeout=timeout)
        except TimeoutError:
            return None

    def pending(self) -> int:
        return self._queue.qsize()


__all__ = ["A2AMessage", "A2APeer", "A2AProtocolError"]
