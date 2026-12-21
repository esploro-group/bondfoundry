import json
import tempfile
import unittest
from pathlib import Path

from check_plugin import check_plugin


def _write_minimal_plugin(root: Path, description: str) -> None:
    (root / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    (root / ".claude-plugin/plugin.json").write_text(
        json.dumps(
            {
                "name": "bondfoundry",
                "description": "test",
                "homepage": "https://example.invalid",
                "license": "MIT",
                "author": {"name": "test"},
            }
        ),
        encoding="utf-8",
    )
    (root / ".claude-plugin/marketplace.json").write_text(
        json.dumps(
            {
                "name": "test",
                "owner": {"name": "test"},
                "plugins": [{"name": "bondfoundry", "source": "./"}],
            }
        ),
        encoding="utf-8",
    )
    (root / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "bondfoundry": {"command": "bondfoundry-mcp", "args": ["--mode", "desk"]}
                }
            }
        ),
        encoding="utf-8",
    )
    for skill in ("bond-quant-analyst", "credit-risk-analyst", "mnpi-compliance-reviewer"):
        d = root / "skills" / skill
        d.mkdir(parents=True, exist_ok=True)
        desc = description if skill == "credit-risk-analyst" else '"Valid description"'
        (d / "SKILL.md").write_text(
            f"---\nname: {skill}\ndescription: {desc}\n---\n\nBody\n", encoding="utf-8"
        )


class CheckPluginTests(unittest.TestCase):
    def test_rejects_unquoted_colon_in_yaml_frontmatter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_minimal_plugin(root, "Bad unquoted value: contains colon")
            errors, _, _ = check_plugin(root)
            self.assertTrue(any("invalid YAML frontmatter" in err for err in errors), errors)

    def test_accepts_quoted_colon_in_yaml_frontmatter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_minimal_plugin(root, '"Valid quoted value: contains colon"')
            errors, _, _ = check_plugin(root)
            self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
