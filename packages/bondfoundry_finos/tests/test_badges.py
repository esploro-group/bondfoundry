"""SVG badge tests: XML escaping and the coverage.json hand-off (#297)."""

from __future__ import annotations

import json
import xml.dom.minidom
from pathlib import Path

from bondfoundry_finos.badges import render_badge
from bondfoundry_finos.cli import main
from click.testing import CliRunner


def test_render_badge_escapes_xml_special_characters_without_changing_width() -> None:
    label = "R&D <core>"
    value = "<1% & >0%"
    plain_label = "X" * len(label)
    plain_value = "Y" * len(value)

    svg = render_badge(label, value)
    plain_svg = render_badge(plain_label, plain_value)

    doc = xml.dom.minidom.parseString(svg)
    plain_doc = xml.dom.minidom.parseString(plain_svg)

    root = doc.documentElement
    plain_root = plain_doc.documentElement
    assert root.getAttribute("width") == plain_root.getAttribute("width")

    texts = [
        "".join(child.data for child in node.childNodes)
        for node in doc.getElementsByTagName("text")
    ]
    assert texts == [label, value]


def _write_report(results_dir: Path) -> None:
    results_dir.mkdir(parents=True)
    report = {
        "results": [
            {
                "case_id": "case-1",
                "dimension": "governance",
                "passed": True,
                "score": 1.0,
                "framework_ref": {"risks_addressed": ["AIR-1"]},
            },
            {
                "case_id": "case-2",
                "dimension": "governance",
                "passed": False,
                "score": 0.0,
                "framework_ref": {"risks_addressed": ["AIR-2"]},
            },
        ]
    }
    (results_dir / "report.json").write_text(json.dumps(report), encoding="utf-8")


def test_coverage_writes_coverage_json_for_badges(tmp_path: Path) -> None:
    """#297: `coverage` must write the coverage.json that `badges` reads."""
    results_dir = tmp_path / "latest"
    _write_report(results_dir)
    runner = CliRunner()

    # One of two risks covered: below the default threshold, so the gate
    # fails — but coverage.json must still be written with the real rate.
    result = runner.invoke(main, ["coverage", "--results-dir", str(results_dir)])
    assert result.exit_code == 1, result.output

    coverage_path = results_dir / "coverage.json"
    assert coverage_path.exists()
    payload = json.loads(coverage_path.read_text(encoding="utf-8"))
    assert payload["overall_pass_rate"] == 0.5

    badges_dir = tmp_path / "badges"
    result = runner.invoke(
        main,
        ["badges", "--results-dir", str(results_dir), "--out", str(badges_dir)],
    )
    assert result.exit_code == 0, result.output
    svg = (badges_dir / "aigf-coverage.svg").read_text(encoding="utf-8")
    assert "50%" in svg
