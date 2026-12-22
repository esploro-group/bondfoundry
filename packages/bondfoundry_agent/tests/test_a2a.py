"""A2A router + peer queue tests.

Cover the invariants that matter for AIR-PREV-22 active patterns:

- cross-tenant message → PermissionError
- self-send → PermissionError (SoD)
- queue fills → A2AProtocolError
- audit sink fires for every message and the audit_id flows back
- reply preserves request_id
"""

from __future__ import annotations

import pytest
from bondfoundry_agent.a2a import A2APeer, A2AProtocolError, A2ARouter


def _router_with_audit():
    """Return a router with a list-backed audit sink that records every message."""
    log: list[dict] = []

    def sink(payload: dict) -> int:
        log.append(payload)
        return len(log)

    return A2ARouter(audit_sink=sink), log


async def test_send_routes_to_recipient_inbox():
    router, log = _router_with_audit()
    router.register(session_id="s1", tenant_id="acme")
    peer2 = router.register(session_id="s2", tenant_id="acme")

    msg = await router.send(
        sender_session_id="s1",
        recipient_session_id="s2",
        content={"q": "hedge ratio?"},
    )
    received = await peer2.receive_one(timeout=0.1)
    assert received is not None
    assert received.content == {"q": "hedge ratio?"}
    assert received.audit_id == msg.audit_id == 1
    assert log[0]["event_type"] == "MULTI_AGENT_MESSAGE"


async def test_cross_tenant_send_is_blocked():
    router, _ = _router_with_audit()
    router.register(session_id="s1", tenant_id="acme")
    router.register(session_id="s9", tenant_id="holdco")

    with pytest.raises(PermissionError, match="cross-tenant"):
        await router.send(
            sender_session_id="s1",
            recipient_session_id="s9",
            content={"hi": "there"},
        )


async def test_self_send_is_blocked():
    router, _ = _router_with_audit()
    router.register(session_id="s1", tenant_id="acme")

    with pytest.raises(PermissionError, match="self-send"):
        await router.send(
            sender_session_id="s1",
            recipient_session_id="s1",
            content={},
        )


async def test_unknown_recipient_raises_protocol_error():
    router, _ = _router_with_audit()
    router.register(session_id="s1", tenant_id="acme")
    with pytest.raises(A2AProtocolError):
        await router.send(
            sender_session_id="s1",
            recipient_session_id="s-missing",
            content={},
        )


async def test_reply_preserves_request_id():
    router, _ = _router_with_audit()
    router.register(session_id="s1", tenant_id="acme")
    router.register(session_id="s2", tenant_id="acme")

    request = await router.send(
        sender_session_id="s1",
        recipient_session_id="s2",
        content={"q": "?"},
    )
    reply = await router.reply(
        sender_session_id="s2",
        in_reply_to=request,
        content={"a": "!"},
    )
    assert reply.request_id == request.request_id
    assert reply.role == "reply"


async def test_inbox_full_raises_protocol_error():
    peer = A2APeer(session_id="s1", max_pending=2)
    await peer.deliver(_dummy(peer.session_id, "m1"))
    await peer.deliver(_dummy(peer.session_id, "m2"))
    with pytest.raises(A2AProtocolError, match="inbox full"):
        await peer.deliver(_dummy(peer.session_id, "m3"))


async def test_peers_in_tenant_filters_correctly():
    router, _ = _router_with_audit()
    router.register(session_id="s1", tenant_id="acme")
    router.register(session_id="s2", tenant_id="acme")
    router.register(session_id="s9", tenant_id="holdco")

    assert sorted(router.peers_in_tenant("acme")) == ["s1", "s2"]
    assert sorted(router.peers_in_tenant("holdco")) == ["s9"]


async def test_audit_sink_failure_does_not_break_delivery():
    def bad_sink(_payload):
        raise RuntimeError("audit DB down")

    router = A2ARouter(audit_sink=bad_sink)
    router.register(session_id="s1", tenant_id="acme")
    peer2 = router.register(session_id="s2", tenant_id="acme")

    msg = await router.send(sender_session_id="s1", recipient_session_id="s2", content={})
    assert msg.audit_id is None
    delivered = await peer2.receive_one(timeout=0.1)
    assert delivered is not None


@pytest.mark.parametrize("bad_value", [0, -1, True])
def test_invalid_max_pending_rejected(bad_value):
    with pytest.raises(ValueError, match="max_pending must be a positive integer"):
        A2APeer("s1", max_pending=bad_value)


def test_router_register_rejects_invalid_max_pending_without_adding_peer():
    router = A2ARouter()
    with pytest.raises(ValueError, match="max_pending must be a positive integer"):
        router.register(session_id="bad", tenant_id="acme", max_pending=0)
    assert list(router.peers_in_tenant("acme")) == []


async def test_inbox_max_pending_one_raises_on_second_deliver():
    peer = A2APeer(session_id="s1", max_pending=1)
    await peer.deliver(_dummy(peer.session_id, "m1"))
    with pytest.raises(A2AProtocolError, match="inbox full"):
        await peer.deliver(_dummy(peer.session_id, "m2"))


def _dummy(recipient_id: str, request_id: str):
    from bondfoundry_agent.a2a.peer import A2AMessage

    return A2AMessage(
        request_id=request_id,
        sender_session_id="x",
        recipient_session_id=recipient_id,
        tenant_id="acme",
        role="request",
        content={},
    )
