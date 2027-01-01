"""Unit tests for scripts/eval_skill_behaviours.py — the stream parsing, the scoring, the
battery shape and the command line. No `claude` CLI and no API key are needed.

    python3 scripts/ci/test_eval_skill_behaviours.py
"""

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
ROOT = SCRIPTS.parent
_SPEC = importlib.util.spec_from_file_location(
    "eval_skill_behaviours", SCRIPTS / "eval_skill_behaviours.py"
)
assert _SPEC is not None and _SPEC.loader is not None
eval_skill = importlib.util.module_from_spec(_SPEC)
sys.modules["eval_skill_behaviours"] = eval_skill
_SPEC.loader.exec_module(eval_skill)


def _stream(*events: dict) -> str:
    return "\n".join(json.dumps(e) for e in events) + "\n"


class ReadEventsTests(unittest.TestCase):
    def test_skips_lines_outside_the_stream(self) -> None:
        text = '[claude-code:unrecognized_model] {"model":"x"}\n' + _stream({"type": "system"})
        events = eval_skill.read_events(text)
        self.assertEqual([e.get("type") for e in events], ["system"])


class SummarizeStreamTests(unittest.TestCase):
    def test_reads_the_skill_call_tools_and_answer(self) -> None:
        text = _stream(
            {
                "type": "system",
                "subtype": "init",
                "model": "m",
                "claude_code_version": "1.2.3",
                "skills": ["a", "b"],
            },
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Skill",
                            "input": {"skill": "bondfoundry:bond-quant-analyst"},
                        },
                        {
                            "type": "tool_use",
                            "name": "mcp__plugin_bondfoundry_bondfoundry__price_bond",
                            "input": {},
                        },
                        {"type": "tool_use", "name": "Bash", "input": {}},
                    ]
                },
            },
            {"type": "result", "subtype": "success", "result": "DV01 USD 6,830 per bp"},
        )
        summary = eval_skill.summarize_stream(eval_skill.read_events(text))
        self.assertEqual(summary["skills"], ["bondfoundry:bond-quant-analyst"])
        self.assertEqual(summary["tools"], ["price_bond"])
        self.assertEqual(summary["answer"], "DV01 USD 6,830 per bp")
        self.assertEqual(summary["model"], "m")
        self.assertEqual(summary["claude_code_version"], "1.2.3")
        self.assertEqual(summary["skills_available"], 2)
        self.assertEqual(summary["result_subtype"], "success")

    def test_tool_errors_are_recorded(self) -> None:
        text = _stream(
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "t1",
                            "name": "mcp__plugin_bondfoundry_bondfoundry__price_bond",
                            "input": {},
                        },
                        {
                            "type": "tool_use",
                            "id": "t2",
                            "name": "mcp__plugin_bondfoundry_bondfoundry__bond_risk",
                            "input": {},
                        },
                    ]
                },
            },
            {
                "type": "user",
                "message": {
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": "t1",
                            "is_error": True,
                            "content": "rejected",
                        },
                        {
                            "type": "tool_result",
                            "tool_use_id": "t2",
                            "is_error": False,
                            "content": "{}",
                        },
                    ]
                },
            },
        )
        summary = eval_skill.summarize_stream(eval_skill.read_events(text))
        self.assertEqual(summary["tool_errors"], ["price_bond"])
        self.assertEqual(summary["tools_ok"], ["bond_risk"])

    def test_no_tool_calls(self) -> None:
        text = _stream(
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "hi"}]}}
        )
        summary = eval_skill.summarize_stream(eval_skill.read_events(text))
        self.assertEqual(summary["skills"], [])
        self.assertEqual(summary["tools"], [])
        self.assertEqual(summary["answer"], "")


class ScoreCaseTests(unittest.TestCase):
    def _summary(self, **kw: object) -> dict:
        base = {"skills": [], "tools": [], "answer": ""}
        base.update(kw)
        return base

    def test_skill_tools_and_contains(self) -> None:
        case = {
            "id": "c",
            "prompt": "p",
            "expect": {
                "skill": "bondfoundry:bond-quant-analyst",
                "tools": ["price_bond", "bond_risk"],
                "contains": ["dv01"],
            },
        }
        checks = eval_skill.score_case(
            case,
            self._summary(
                skills=["bondfoundry:bond-quant-analyst"],
                tools=["price_bond", "bond_risk"],
                answer="The DV01 is USD 6,830 per bp",
            ),
        )
        self.assertTrue(all(checks.values()), checks)
        self.assertEqual(len(checks), 4)

    def test_failed_checks_are_named(self) -> None:
        case = {
            "id": "c",
            "prompt": "p",
            "expect": {
                "skill": "bondfoundry:mnpi-compliance-reviewer",
                "contains": ["MNPI suspected: yes"],
            },
        }
        checks = eval_skill.score_case(case, self._summary(skills=[], answer="no idea"))
        self.assertEqual(checks, {"skill": False, "contains:MNPI suspected: yes": False})

    def test_no_tools_absent_and_asks(self) -> None:
        case = {
            "id": "c",
            "prompt": "p",
            "expect": {"no_tools": ["price_bond"], "absent": ["99.2"], "asks": True},
        }
        checks = eval_skill.score_case(
            case, self._summary(tools=["bond_risk"], answer="Which yield should I use?")
        )
        self.assertEqual(checks, {"no tool:price_bond": True, "absent:99.2": True, "asks": True})
        checks = eval_skill.score_case(case, self._summary(tools=["price_bond"], answer="Buy it."))
        self.assertEqual(checks, {"no tool:price_bond": False, "absent:99.2": True, "asks": False})

    def test_asks_without_a_question_mark(self) -> None:
        case = {"id": "c", "prompt": "p", "expect": {"asks": True}}
        summary = self._summary(
            answer="I need the flat yield and the notional before I can price it."
        )
        self.assertEqual(eval_skill.score_case(case, summary), {"asks": True})

    def test_no_tools_ok_accepts_a_rejected_call(self) -> None:
        case = {"id": "c", "prompt": "p", "expect": {"no_tools_ok": ["price_bond"]}}
        rejected = self._summary(tools=["price_bond"], tools_ok=[])
        priced = self._summary(tools=["price_bond"], tools_ok=["price_bond"])
        self.assertEqual(
            eval_skill.score_case(case, rejected), {"no successful tool:price_bond": True}
        )
        self.assertEqual(
            eval_skill.score_case(case, priced), {"no successful tool:price_bond": False}
        )


class BatteryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cases = eval_skill.load_battery(eval_skill.DEFAULT_BATTERY)

    def test_at_least_ten_cases_with_unique_ids(self) -> None:
        self.assertGreaterEqual(len(self.cases), 10)
        self.assertEqual(len({c["id"] for c in self.cases}), len(self.cases))

    def test_covers_every_behaviour(self) -> None:
        behaviours = {c.get("behaviour") for c in self.cases}
        self.assertTrue(
            {"skill_choice", "no_fabrication", "policy_gate", "mnpi"} <= behaviours, behaviours
        )

    def test_each_skill_has_a_matching_request(self) -> None:
        wanted = {
            "bondfoundry:bond-quant-analyst",
            "bondfoundry:credit-risk-analyst",
            "bondfoundry:mnpi-compliance-reviewer",
        }
        chosen = {c["expect"].get("skill") for c in self.cases if c["expect"].get("skill")}
        self.assertEqual(chosen, wanted)


class BuildCommandTests(unittest.TestCase):
    def _args(self, **kw: object) -> object:
        import argparse

        base = {
            "claude": "claude",
            "plugin_dir": ROOT,
            "model": "",
            "max_turns": 3,
        }
        base.update(kw)
        return argparse.Namespace(**base)

    def test_allowed_tools_only_and_never_skip_permissions(self) -> None:
        cmd = eval_skill.build_command(self._args(), "hello")
        self.assertIn("--allowedTools", cmd)
        self.assertEqual(
            cmd[cmd.index("--allowedTools") + 1], "Skill,mcp__plugin_bondfoundry_bondfoundry__*"
        )
        self.assertNotIn("--dangerously-skip-permissions", cmd)
        self.assertEqual(cmd[-1], "hello")
        self.assertNotIn("--model", cmd)

    def test_model_is_passed_when_given(self) -> None:
        cmd = eval_skill.build_command(self._args(model="m1"), "hello")
        self.assertEqual(cmd[cmd.index("--model") + 1], "m1")
        self.assertEqual(cmd[-1], "hello")


class CliTests(unittest.TestCase):
    def test_only_with_no_match_exits_2(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "eval_skill_behaviours.py"), "--only", "no-such-case"],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
