"""Router dispatch tests — mocked Slack + Teams webhooks via httpx MockTransport."""

from __future__ import annotations

import base64
from datetime import datetime
from decimal import Decimal

import httpx
import pytest
from bondfoundry_notifications.channels import (
    ChannelConfig,
    ChannelType,
    EncryptedChannelStore,
)
from bondfoundry_notifications.events import NotificationEvent, NotificationKind
from bondfoundry_notifications.router import NotificationRouter


@pytest.fixture(autouse=True)
def _set_key(monkeypatch):
    monkeypatch.setenv(
        "BONDFOUNDRY_NOTIFICATIONS_KEY",
        base64.urlsafe_b64encode(b"0" * 32).decode("ascii"),
    )


def _event(
    kind: NotificationKind = NotificationKind.APPROVAL_REQUESTED, include_payload: bool = False
) -> NotificationEvent:
    return NotificationEvent(
        kind=kind,
        tenant_id="demo",
        portfolio_id="demo:treasury",
        actor_id="llm:s1",
        tool="create_trade",
        approval_id="A-9",
        notional_usd=Decimal("100000000"),
        correlation_id="corr-1",
        ts=datetime(2026, 5, 27, 12, 0, 0),
        summary="Trade routed to HITL",
        framework_ref={"risks_addressed": ["AIR-SEC-24"]},
        include_payload=include_payload,
        raw_payload={"isin": "US912828N225", "side": "BUY"},
    )


async def test_dispatch_fires_to_subscribed_slack_only():
    received: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(200)

    store = EncryptedChannelStore()
    store.upsert(
        ChannelConfig(
            tenant_id="demo",
            channel_type=ChannelType.SLACK,
            webhook_url="https://hooks.slack.test/AAA",
            event_types=frozenset({NotificationKind.APPROVAL_REQUESTED}),
        )
    )
    client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    router = NotificationRouter(store, client=client)
    try:
        results = await router.dispatch(_event())
    finally:
        await router.aclose()

    assert len(received) == 1
    assert received[0].url.host == "hooks.slack.test"
    assert all(r.ok for r in results)


async def test_dispatch_skips_event_kinds_not_subscribed():
    received = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(200)

    store = EncryptedChannelStore()
    store.upsert(
        ChannelConfig(
            tenant_id="demo",
            channel_type=ChannelType.SLACK,
            webhook_url="https://hooks.slack.test/AAA",
            event_types=frozenset({NotificationKind.POLICY_VIOLATION}),
        )
    )
    router = NotificationRouter(
        store, client=httpx.AsyncClient(transport=httpx.MockTransport(respond))
    )
    try:
        results = await router.dispatch(_event(NotificationKind.APPROVAL_REQUESTED))
    finally:
        await router.aclose()

    assert not received
    assert not results


async def test_dispatch_fans_out_to_slack_and_teams_in_parallel():
    received_urls = []

    def respond(request: httpx.Request) -> httpx.Response:
        received_urls.append(request.url.host)
        return httpx.Response(200)

    store = EncryptedChannelStore()
    store.upsert(
        ChannelConfig(
            tenant_id="demo",
            channel_type=ChannelType.SLACK,
            webhook_url="https://hooks.slack.test/AAA",
        )
    )
    store.upsert(
        ChannelConfig(
            tenant_id="demo",
            channel_type=ChannelType.TEAMS,
            webhook_url="https://outlook.teams.test/webhookb2/BBB",
        )
    )
    router = NotificationRouter(
        store, client=httpx.AsyncClient(transport=httpx.MockTransport(respond))
    )
    try:
        results = await router.dispatch(_event())
    finally:
        await router.aclose()

    assert sorted(received_urls) == ["hooks.slack.test", "outlook.teams.test"]
    assert len(results) == 2


async def test_pii_guard_strips_raw_payload_unless_channel_opts_in():
    received_bodies = []

    def respond(request: httpx.Request) -> httpx.Response:
        received_bodies.append(request.content.decode())
        return httpx.Response(200)

    store = EncryptedChannelStore()
    store.upsert(
        ChannelConfig(
            tenant_id="demo",
            channel_type=ChannelType.SLACK,
            webhook_url="https://hooks.slack.test/AAA",
            include_payload=False,
        )
    )
    router = NotificationRouter(
        store, client=httpx.AsyncClient(transport=httpx.MockTransport(respond))
    )
    try:
        await router.dispatch(_event(include_payload=False))
    finally:
        await router.aclose()

    assert all("US912828N225" not in body for body in received_bodies)


async def test_webhook_failure_recorded_but_does_not_raise():
    def respond(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    store = EncryptedChannelStore()
    store.upsert(
        ChannelConfig(
            tenant_id="demo",
            channel_type=ChannelType.SLACK,
            webhook_url="https://hooks.slack.test/AAA",
        )
    )
    router = NotificationRouter(
        store, client=httpx.AsyncClient(transport=httpx.MockTransport(respond))
    )
    try:
        results = await router.dispatch(_event())
    finally:
        await router.aclose()

    assert len(results) == 1
    assert not results[0].ok
    assert "boom" in (results[0].error or "")


async def test_webhook_2xx_statuses_report_ok_and_non_2xx_report_failure():
    for status_code, expected_ok in ((202, True), (204, True), (400, False), (500, False)):

        def respond(request: httpx.Request, code: int = status_code) -> httpx.Response:
            return httpx.Response(code)

        store = EncryptedChannelStore()
        store.upsert(
            ChannelConfig(
                tenant_id="demo",
                channel_type=ChannelType.SLACK,
                webhook_url="https://hooks.slack.test/AAA",
            )
        )
        router = NotificationRouter(
            store, client=httpx.AsyncClient(transport=httpx.MockTransport(respond))
        )
        try:
            results = await router.dispatch(_event())
        finally:
            await router.aclose()

        assert len(results) == 1
        assert results[0].status_code == status_code
        assert results[0].ok is expected_ok


async def test_channel_store_encrypts_url_at_rest():
    store = EncryptedChannelStore()
    store.upsert(
        ChannelConfig(
            tenant_id="demo",
            channel_type=ChannelType.SLACK,
            webhook_url="https://hooks.slack.test/SECRET-TOKEN-12345",
        )
    )
    # The masked config should never expose the URL outside resolve()
    masked_repr = repr(store.__dict__)
    assert "SECRET-TOKEN-12345" not in masked_repr
    cfg, url = store.resolve("demo", ChannelType.SLACK)
    assert url == "https://hooks.slack.test/SECRET-TOKEN-12345"
    assert cfg.webhook_url == "<encrypted>"
