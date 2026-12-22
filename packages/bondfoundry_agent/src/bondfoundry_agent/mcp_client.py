"""Async MCP client with per-actor connection pooling.

The agent service never imports the engine package directly — everything
goes through MCP. Sessions are pooled by ``(url, actor_id, tenant_id)``;
the first request creates the session, subsequent calls reuse it.

Concurrency: each pool entry has an :class:`asyncio.Lock` that
serializes calls on its session. On error the session is invalidated
and recreated on the next call.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from typing import Any

from mcp.client.streamable_http import streamablehttp_client
from pydantic import AnyUrl

from mcp import ClientSession

log = logging.getLogger(__name__)


class _PooledSession:
    __slots__ = ("actor_id", "exit_stack", "lock", "session", "tenant_id", "url")

    def __init__(self, url: str, actor_id: str, tenant_id: str):
        self.url = url
        self.actor_id = actor_id
        self.tenant_id = tenant_id
        self.exit_stack: AsyncExitStack | None = None
        self.session: ClientSession | None = None
        self.lock = asyncio.Lock()


def engine_mcp_headers(actor_id: str, tenant_id: str) -> dict[str, str]:
    """Headers for a call to the governed engine MCP server.

    Identity travels in ``X-Actor-Id`` / ``X-Tenant-Id``. When
    ``BONDFOUNDRY_MCP_AUTH_TOKEN`` is set, the shared bearer token that
    authenticates this service to the engine is added as well.
    """
    headers = {"X-Actor-Id": actor_id, "X-Tenant-Id": tenant_id}
    token = os.environ.get("BONDFOUNDRY_MCP_AUTH_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


_pool: dict[tuple[str, str, str], _PooledSession] = {}
_pool_create_lock = asyncio.Lock()
_pool_alive = True


async def init_pool() -> None:
    global _pool_alive
    _pool_alive = True


async def close_pool() -> None:
    global _pool_alive
    _pool_alive = False
    for key in list(_pool.keys()):
        ps = _pool.pop(key, None)
        if ps and ps.exit_stack is not None:
            try:
                await ps.exit_stack.aclose()
            except Exception as exc:
                log.warning("error closing MCP session %s: %s", key, exc)


async def _get_or_create(url: str, actor_id: str, tenant_id: str) -> _PooledSession:
    key = (url, actor_id, tenant_id)
    ps = _pool.get(key)
    if ps is not None and ps.session is not None:
        return ps
    async with _pool_create_lock:
        ps = _pool.get(key)
        if ps is not None and ps.session is not None:
            return ps
        ps = _PooledSession(url, actor_id, tenant_id)
        stack = AsyncExitStack()
        try:
            read, write, _close = await stack.enter_async_context(
                streamablehttp_client(
                    url,
                    headers=engine_mcp_headers(actor_id, tenant_id),
                )
            )
            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
            ps.exit_stack = stack
            ps.session = session
            _pool[key] = ps
            log.debug("MCP session opened", extra={"actor": actor_id, "tenant": tenant_id})
            return ps
        except BaseException:
            try:
                await stack.aclose()
            except Exception:
                pass
            raise


async def _invalidate(ps: _PooledSession) -> None:
    key = (ps.url, ps.actor_id, ps.tenant_id)
    _pool.pop(key, None)
    if ps.exit_stack is not None:
        try:
            await ps.exit_stack.aclose()
        except Exception:
            pass
    ps.exit_stack = None
    ps.session = None


async def _with_session(
    url: str,
    actor_id: str,
    tenant_id: str,
    fn: Callable[[ClientSession], Awaitable[Any]],
) -> Any:
    ps = await _get_or_create(url, actor_id, tenant_id)
    async with ps.lock:
        try:
            assert ps.session is not None
            return await fn(ps.session)
        except Exception as exc:
            log.warning(
                "MCP call failed; reconnecting",
                extra={"actor": actor_id, "error": str(exc)},
            )
            await _invalidate(ps)
    ps = await _get_or_create(url, actor_id, tenant_id)
    async with ps.lock:
        assert ps.session is not None
        return await fn(ps.session)


async def _content_text(contents: Any) -> str:
    if hasattr(contents, "contents"):
        return "\n".join(c.text for c in contents.contents if hasattr(c, "text"))
    if isinstance(contents, list):
        return "\n".join(c.text if hasattr(c, "text") else str(c) for c in contents)
    return str(contents)


# --- Public API ----------------------------------------------------------


async def read_resource(url: str, uri: str, actor_id: str, tenant_id: str) -> Any:
    async def _do(session: ClientSession) -> Any:
        return await session.read_resource(AnyUrl(uri))

    result = await _with_session(url, actor_id, tenant_id, _do)
    text = await _content_text(result)
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return text


async def list_tools(url: str, actor_id: str, tenant_id: str) -> list[dict[str, Any]]:
    async def _do(session: ClientSession) -> Any:
        return await session.list_tools()

    result = await _with_session(url, actor_id, tenant_id, _do)
    return [
        {
            "name": t.name,
            "description": t.description or "",
            "input_schema": t.inputSchema or {},
        }
        for t in result.tools
    ]


async def list_resources(url: str, actor_id: str, tenant_id: str) -> dict[str, Any]:
    async def _do(session: ClientSession) -> Any:
        r = await session.list_resources()
        t = await session.list_resource_templates()
        return r, t

    r, t = await _with_session(url, actor_id, tenant_id, _do)
    return {
        "resources": [
            {"uri": str(x.uri), "name": x.name or "", "description": x.description or ""}
            for x in r.resources
        ],
        "templates": [
            {
                "uri_template": x.uriTemplate,
                "name": x.name or "",
                "description": x.description or "",
            }
            for x in t.resourceTemplates
        ],
    }


async def call_tool(
    url: str, tool_name: str, args: dict, actor_id: str, tenant_id: str
) -> dict[str, Any]:
    async def _do(session: ClientSession) -> Any:
        return await session.call_tool(tool_name, args)

    result = await _with_session(url, actor_id, tenant_id, _do)
    sc = getattr(result, "structuredContent", None)
    if isinstance(sc, dict):
        return sc
    if result.content:
        first = result.content[0]
        if hasattr(first, "text"):
            try:
                decoded = json.loads(first.text)
                return decoded if isinstance(decoded, dict) else {"result": decoded}
            except (json.JSONDecodeError, ValueError):
                return {"text": first.text}
    return {}


def pool_stats() -> dict[str, Any]:
    return {
        "alive": _pool_alive,
        "sessions": [
            {
                "url": k[0],
                "actor_id": k[1],
                "tenant_id": k[2],
                "open": v.session is not None,
            }
            for k, v in _pool.items()
        ],
    }
