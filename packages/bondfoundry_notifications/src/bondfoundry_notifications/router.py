"""Per-tenant routing: take a NotificationEvent, fan out to subscribed channels."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

import httpx

from .channels import ChannelType, EncryptedChannelStore
from .events import NotificationEvent
from .slack import build_slack_block_kit
from .teams import build_teams_adaptive_card

logger = logging.getLogger("bondfoundry_notifications.router")


@dataclass(frozen=True)
class DispatchResult:
    channel_type: ChannelType
    status_code: int
    error: str | None = None

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300 and self.error is None


class NotificationRouter:
    """Resolve channels for a tenant, render per protocol, fire webhooks in parallel."""

    def __init__(
        self,
        store: EncryptedChannelStore,
        *,
        client: httpx.AsyncClient | None = None,
        timeout: float = 5.0,
    ) -> None:
        self._store = store
        self._client = client or httpx.AsyncClient(timeout=timeout)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def dispatch(self, event: NotificationEvent) -> list[DispatchResult]:
        results: list[DispatchResult] = []
        sends = []
        for channel_type in self._store.channels_for(event.tenant_id):
            resolved = self._store.resolve(event.tenant_id, channel_type)
            if not resolved:
                continue
            cfg, url = resolved
            if cfg.event_types and event.kind not in cfg.event_types:
                continue
            # Per-channel include-payload flag overrides the event default.
            event_for_send = (
                event
                if cfg.include_payload == event.include_payload
                else _override_include_payload(event, cfg.include_payload)
            )
            body = (
                build_slack_block_kit(event_for_send)
                if channel_type is ChannelType.SLACK
                else build_teams_adaptive_card(event_for_send)
            )
            sends.append(self._send(channel_type, url, body))
        if sends:
            results = list(await asyncio.gather(*sends))
        return results

    async def _send(self, channel_type: ChannelType, url: str, body: dict) -> DispatchResult:
        try:
            response = await self._client.post(url, json=body)
        except httpx.HTTPError as exc:
            logger.warning("notification %s failed: %s", channel_type.value, exc)
            return DispatchResult(channel_type=channel_type, status_code=0, error=str(exc))
        return DispatchResult(channel_type=channel_type, status_code=response.status_code)


def _override_include_payload(event: NotificationEvent, include: bool) -> NotificationEvent:
    return NotificationEvent(
        kind=event.kind,
        tenant_id=event.tenant_id,
        portfolio_id=event.portfolio_id,
        actor_id=event.actor_id,
        tool=event.tool,
        approval_id=event.approval_id,
        notional_usd=event.notional_usd,
        correlation_id=event.correlation_id,
        ts=event.ts,
        summary=event.summary,
        framework_ref=event.framework_ref,
        deep_link=event.deep_link,
        include_payload=include,
        raw_payload=event.raw_payload if include else {},
    )


__all__ = ["DispatchResult", "NotificationRouter"]
