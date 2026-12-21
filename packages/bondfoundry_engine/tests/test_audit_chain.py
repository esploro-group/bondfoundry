"""Hash-chain construction + verification (Tier-3 AIR-DET-21)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from bondfoundry.audit.chain import (
    ZERO_HASH,
    canonical_row_json,
    compute_row_hash,
)


def _row(id: int, **kw) -> dict:
    base = {
        "id": id,
        "ts": datetime(2026, 5, 28, 10, 0, 0, tzinfo=UTC),
        "tenant_id": "demo",
        "actor_id": "human:demo-user",
        "actor_kind": "human",
        "portfolio_id": "demo:treasury",
        "tool": "price_bond",
        "tier": "T0",
        "event_type": "TOOL_INVOKE",
        "notional_usd": Decimal("0"),
        "request_payload": {"isin": "US10Y"},
        "result": None,
        "rule_text": None,
        "rule_source": None,
        "rationale": None,
        "correlation_id": "trace-1",
        "approval_id": None,
        "framework_ref": {"controls": ["AIR-DET-21"]},
    }
    base.update(kw)
    return base


def test_canonical_json_is_stable() -> None:
    row = _row(1)
    a = canonical_row_json(row)
    b = canonical_row_json(row)
    assert a == b
    reordered = dict(reversed(list(row.items())))
    assert canonical_row_json(reordered) == a


def test_compute_row_hash_deterministic() -> None:
    row = _row(1)
    h1 = compute_row_hash(ZERO_HASH, row)
    h2 = compute_row_hash(ZERO_HASH, row)
    assert h1 == h2
    assert len(h1) == 64


def test_field_change_changes_hash() -> None:
    base = _row(1)
    h_base = compute_row_hash(ZERO_HASH, base)
    tampered = dict(base, rule_text="injected")
    h_tampered = compute_row_hash(ZERO_HASH, tampered)
    assert h_base != h_tampered


def test_chain_links_prev_hash_into_next() -> None:
    row1 = _row(1)
    h1 = compute_row_hash(ZERO_HASH, row1)
    row2 = _row(2)
    h2 = compute_row_hash(h1, row2)
    h2_naive = compute_row_hash(ZERO_HASH, row2)
    assert h2 != h2_naive


def test_canonical_json_serializes_decimal_as_string() -> None:
    row = _row(1, notional_usd=Decimal("12345.6789"))
    j = canonical_row_json(row)
    assert '"12345.6789"' in j


def test_canonical_json_excludes_chain_columns() -> None:
    row = _row(1)
    j = canonical_row_json(row)
    assert "prev_hash" not in j
    assert "row_hash" not in j


def test_two_unrelated_tenants_have_different_chains() -> None:
    row_a = _row(1, tenant_id="tenant-a")
    row_b = _row(1, tenant_id="tenant-b")
    assert compute_row_hash(ZERO_HASH, row_a) != compute_row_hash(ZERO_HASH, row_b)


def test_reordering_keys_does_not_change_hash() -> None:
    row = _row(1)
    h_normal = compute_row_hash(ZERO_HASH, row)
    h_reordered = compute_row_hash(ZERO_HASH, dict(reversed(list(row.items()))))
    assert h_normal == h_reordered


def test_row_hash_matches_documented_construction() -> None:
    # Worked example for third-party verifiers (#149): the hashed bytes are
    # prev_hash + "|" + canonical_json(row), UTF-8. The expected values below
    # were derived from that formula alone, not from compute_row_hash.
    row = _row(1)
    assert canonical_row_json(row) == (
        '{"actor_id":"human:demo-user","actor_kind":"human","approval_id":null,'
        '"correlation_id":"trace-1","event_type":"TOOL_INVOKE",'
        '"framework_ref":{"controls":["AIR-DET-21"]},"id":1,"notional_usd":"0",'
        '"portfolio_id":"demo:treasury","rationale":null,'
        '"request_payload":{"isin":"US10Y"},"result":null,"rule_source":null,'
        '"rule_text":null,"tenant_id":"demo","tier":"T0","tool":"price_bond",'
        '"ts":"2026-05-28T10:00:00Z"}'
    )
    assert compute_row_hash(ZERO_HASH, row) == (
        "b4f02678034fc1edc19b59c42b1e5a8ff151159876bdd3538d3be72052333222"
    )


def test_policy_sha256_is_hashed_into_chain_when_present() -> None:
    row = _row(1, policy_sha256="a" * 64)
    assert '"policy_sha256":"' + ("a" * 64) + '"' in canonical_row_json(row)
    tampered = dict(row, policy_sha256="b" * 64)
    assert compute_row_hash(ZERO_HASH, row) != compute_row_hash(ZERO_HASH, tampered)
    assert compute_row_hash(ZERO_HASH, row) != compute_row_hash(ZERO_HASH, _row(1))
