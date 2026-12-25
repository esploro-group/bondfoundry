"""Tests for BondFoundry's SEC 15c3-5 / carveout market-access integration."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml
from bondfoundry_finos.cli import main
from bondfoundry_finos.market_access import (
    CARVEOUT_INSTALL_HINT,
    derive_facts,
    evaluate_market_access,
    merge_facts,
)
from bondfoundry_policy.config import load_policy_config
from click.testing import CliRunner

REPO_ROOT = Path(__file__).resolve().parents[3]
POLICY_YAML = REPO_ROOT / "config" / "policy.yaml"
FIRM_YAML = Path(__file__).resolve().parent / "fixtures" / "firm.yaml"


def test_derive_facts_from_policy_yaml_has_expected_controls_and_no_bd_keys() -> None:
    cfg = load_policy_config(POLICY_YAML)
    facts = derive_facts(cfg)

    assert facts == {
        "controls.credit_capital_thresholds": True,
        "controls.pre_order_regulatory_checks": True,
    }
    assert not any(k.startswith("bd.") for k in facts)
    assert "controls.restricted_securities_block" not in facts


def test_derive_facts_with_fix_sessions_adds_fix_controls_only() -> None:
    cfg = load_policy_config(POLICY_YAML)
    sessions = [
        {
            "sender_comp_id": "DESK",
            "target_comp_id": "BF",
            "tenant_id": "demo",
            "portfolio_id": "rates",
            "fix_actor_id": "engine:fix:DESK",
        }
    ]
    facts = derive_facts(cfg, sessions)

    assert facts == {
        "controls.credit_capital_thresholds": True,
        "controls.pre_order_regulatory_checks": True,
        "controls.erroneous_order_parameters": True,
        "controls.access_restricted_to_authorized": True,
    }
    assert not any(k.startswith("bd.") for k in facts)
    assert "controls.restricted_securities_block" not in facts


def test_derive_facts_with_none_policy_returns_empty() -> None:
    assert derive_facts(None) == {}


def test_merge_facts_lets_firm_override() -> None:
    derived = {"controls.pre_order_regulatory_checks": True}
    firm = {
        "bd.has_market_access": True,
        "controls.pre_order_regulatory_checks": False,
    }
    merged = merge_facts(derived, firm)
    assert merged["bd.has_market_access"] is True
    assert merged["controls.pre_order_regulatory_checks"] is False


def test_evaluate_market_access_without_carveout_gives_install_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "carveout", None)
    with pytest.raises(RuntimeError, match="carveout is not installed"):
        evaluate_market_access({"bd.has_market_access": True})


def test_cli_market_access_without_carveout_exits_cleanly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setitem(sys.modules, "carveout", None)
    runner = CliRunner()
    result = runner.invoke(
        main,
        ["market-access", "--firm-facts", str(FIRM_YAML), "--out", str(tmp_path)],
    )
    assert result.exit_code != 0
    assert CARVEOUT_INSTALL_HINT.splitlines()[0] in result.output


def test_carveout_decision_not_compliant_when_facts_missing(tmp_path: Path) -> None:
    pytest.importorskip("carveout")
    runner = CliRunner()
    result = runner.invoke(
        main,
        [
            "market-access",
            "--firm-facts",
            str(FIRM_YAML),
            "--policy",
            str(POLICY_YAML),
            "--out",
            str(tmp_path),
        ],
    )
    assert result.exit_code == 0, result.output

    facts_out = tmp_path / "market-access-facts.yaml"
    decision_out = tmp_path / "market-access-decision.json"
    assert facts_out.is_file()
    assert decision_out.is_file()

    facts = yaml.safe_load(facts_out.read_text(encoding="utf-8"))
    assert facts["bd.has_market_access"] is True
    assert facts["controls.credit_capital_thresholds"] is True
    assert "controls.restricted_securities_block" not in facts

    record = json.loads(decision_out.read_text(encoding="utf-8"))
    assert record["decision_id"]
    assert record["verdict"] != "compliant"


def test_evidence_pack_includes_market_access_when_firm_facts_given(tmp_path: Path) -> None:
    pytest.importorskip("carveout")
    runner = CliRunner()
    result = runner.invoke(
        main,
        [
            "evidence-pack",
            "--period",
            "7d",
            "--out",
            str(tmp_path),
            "--firm-facts",
            str(FIRM_YAML),
        ],
    )
    assert result.exit_code == 0, result.output

    pack_dirs = [p for p in tmp_path.iterdir() if p.is_dir()]
    assert len(pack_dirs) == 1
    pack_dir = pack_dirs[0]
    assert (pack_dir / "market-access-facts.yaml").is_file()
    assert (pack_dir / "market-access-decision.json").is_file()

    manifest = json.loads((pack_dir / "manifest.json").read_text(encoding="utf-8"))
    assert "market-access-facts.yaml" in manifest["files"]
    assert "market-access-decision.json" in manifest["files"]
