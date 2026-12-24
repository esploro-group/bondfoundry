"""Per-tenant notification channel registry.

Webhook URLs are encrypted at rest (Fernet) with
``BONDFOUNDRY_NOTIFICATIONS_KEY``, or the file
``BONDFOUNDRY_NOTIFICATIONS_KEY_FILE`` names. The dispatcher decrypts in memory only at send time; the URL
never lands in logs or audit rows.

The dispatcher is configurable per tenant + channel type so adopters
can route HITL events to one channel and prompt-injection alerts to
another.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from enum import Enum

from bondfoundry_authlib.secret_files import read_secret
from cryptography.fernet import Fernet

from .events import NotificationKind


class ChannelType(str, Enum):
    SLACK = "slack"
    TEAMS = "teams"


@dataclass(frozen=True)
class ChannelConfig:
    tenant_id: str
    channel_type: ChannelType
    webhook_url: str
    event_types: frozenset[NotificationKind] = field(default_factory=frozenset)
    include_payload: bool = False


def _get_key() -> bytes:
    raw = read_secret("BONDFOUNDRY_NOTIFICATIONS_KEY")
    if not raw:
        raise RuntimeError(
            "BONDFOUNDRY_NOTIFICATIONS_KEY (or BONDFOUNDRY_NOTIFICATIONS_KEY_FILE) is "
            "required (32 random bytes, base64). Generate one with: openssl rand -base64 32"
        )
    try:
        decoded = base64.urlsafe_b64decode(raw)
    except Exception as exc:
        raise RuntimeError("BONDFOUNDRY_NOTIFICATIONS_KEY is not valid base64") from exc
    if len(decoded) != 32:
        raise RuntimeError("BONDFOUNDRY_NOTIFICATIONS_KEY must decode to exactly 32 bytes")
    return base64.urlsafe_b64encode(decoded)


class EncryptedChannelStore:
    """In-memory channel store backed by Fernet-encrypted URLs.

    The production deployment writes the ciphertext into a Postgres
    table; this class is the read/decrypt side and the test seam.
    """

    def __init__(self) -> None:
        self._fernet = Fernet(_get_key())
        self._channels: dict[tuple[str, ChannelType], bytes] = {}
        self._configs: dict[tuple[str, ChannelType], ChannelConfig] = {}

    def upsert(self, config: ChannelConfig) -> None:
        key = (config.tenant_id, config.channel_type)
        self._channels[key] = self._fernet.encrypt(config.webhook_url.encode("utf-8"))
        self._configs[key] = ChannelConfig(
            tenant_id=config.tenant_id,
            channel_type=config.channel_type,
            webhook_url="<encrypted>",  # store with masked URL
            event_types=config.event_types,
            include_payload=config.include_payload,
        )

    def resolve(
        self, tenant_id: str, channel_type: ChannelType
    ) -> tuple[ChannelConfig, str] | None:
        key = (tenant_id, channel_type)
        cfg = self._configs.get(key)
        ciphertext = self._channels.get(key)
        if cfg is None or ciphertext is None:
            return None
        plaintext = self._fernet.decrypt(ciphertext).decode("utf-8")
        return cfg, plaintext

    def channels_for(self, tenant_id: str) -> list[ChannelType]:
        return [ct for (tid, ct) in self._channels if tid == tenant_id]


__all__ = ["ChannelConfig", "ChannelType", "EncryptedChannelStore"]
