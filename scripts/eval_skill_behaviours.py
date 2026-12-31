"""Run the skill-behaviour battery for the BondFoundry Claude Code plugin.

    uv run python scripts/eval_skill_behaviours.py --model <model>

For every case in ``evals/skills/battery.yaml`` this starts a headless Claude Code session in
an empty temporary directory, with the plugin loaded from this checkout:

    claude -p --plugin-dir <repo> --output-format stream-json --verbose --max-turns 8 \
      --setting-sources "" --allowedTools "Skill,mcp__plugin_bondfoundry_bondfoundry__*" \
      [--model <model>] <prompt>

and reads the streamed events: the ``Skill`` call (``input.skill``), the BondFoundry MCP tool
calls (``mcp__plugin_bondfoundry_bondfoundry__<tool>``) and the final answer (the ``result``
event). Each case is scored against its ``expect`` block, one JSONL record per case is written
(``--out``) and a markdown table is printed. Exit 0 when every case passes, 1 otherwise.

Only ``Skill`` and the BondFoundry MCP tools are allowed (``--allowedTools``); everything else
stays on the CLI's default permission behaviour and is not granted. ``--dangerously-skip-permissions``
is never passed.

Needs ``claude`` on PATH with a working API key or gateway (``--model`` names the model that
answers), and ``bondfoundry-mcp`` on PATH for the desk server:

    uv tool install 'git+https://github.com/esploro-group/bondfoundry#subdirectory=packages/bondfoundry_engine'

No database is needed: the desk server is read-only and stateless. This is a manual job — it
needs an API key, so it is not part of CI.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BATTERY = ROOT / "evals" / "skills" / "battery.yaml"
DEFAULT_OUT = ROOT / "evals" / "results" / "skill-behaviours" / "results.jsonl"
TOOL_PREFIX = "mcp__plugin_bondfoundry_bondfoundry__"
# A request for the missing input counts as asking, with or without a question mark.
ASK_RE = re.compile(r"\b(need|needs|give me|provide|tell me|specify|share|require)", re.IGNORECASE)
ALLOWED_TOOLS = "Skill," + TOOL_PREFIX + "*"


def load_battery(path: Path) -> list[dict[str, Any]]:
    """Load and shape-check the battery file."""
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cases = data.get("cases") or []
    if not isinstance(cases, list) or not cases:
        raise ValueError(f"{path}: no cases")
    seen: set[str] = set()
    for case in cases:
        for key in ("id", "prompt", "expect"):
            if key not in case:
                raise ValueError(f"{path}: case without {key!r}: {case!r}")
        if case["id"] in seen:
            raise ValueError(f"{path}: duplicate case id {case['id']!r}")
        seen.add(case["id"])
    return cases


def read_events(text: str) -> list[dict[str, Any]]:
    """The JSON objects from a stream-json transcript, skipping any other line."""
    events: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def summarize_stream(events: list[dict[str, Any]]) -> dict[str, Any]:
    """What the agent did: skills loaded, plugin tools called, tool errors, the final answer."""
    skills: list[str] = []
    tools: list[str] = []
    tool_errors: list[str] = []
    call_names: dict[str, str] = {}
    answer = ""
    result_subtype: str | None = None
    model: str | None = None
    claude_code_version: str | None = None
    skills_available: int | None = None

    for event in events:
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            model = event.get("model")
            claude_code_version = event.get("claude_code_version")
            if isinstance(event.get("skills"), list):
                skills_available = len(event["skills"])
        elif kind == "assistant":
            content = (event.get("message") or {}).get("content") or []
            for block in content:
                if not isinstance(block, dict) or block.get("type") != "tool_use":
                    continue
                name = block.get("name") or ""
                if name == "Skill":
                    skill = (block.get("input") or {}).get("skill")
                    if isinstance(skill, str) and skill:
                        skills.append(skill)
                elif name.startswith(TOOL_PREFIX):
                    short = name[len(TOOL_PREFIX) :]
                    tools.append(short)
                    if isinstance(block.get("id"), str):
                        call_names[block["id"]] = short
        elif kind == "user":
            content = (event.get("message") or {}).get("content")
            if isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict) or block.get("type") != "tool_result":
                        continue
                    if block.get("is_error"):
                        failed = call_names.get(str(block.get("tool_use_id") or ""))
                        if failed:
                            tool_errors.append(failed)
        elif kind == "result":
            result_subtype = event.get("subtype")
            if isinstance(event.get("result"), str):
                answer = event["result"]

    return {
        "skills": skills,
        "tools": tools,
        "tool_errors": tool_errors,
        "tools_ok": [t for t in tools if t not in tool_errors],
        "answer": answer,
        "result_subtype": result_subtype,
        "model": model,
        "claude_code_version": claude_code_version,
        "skills_available": skills_available,
    }


def score_case(case: dict[str, Any], summary: dict[str, Any]) -> dict[str, bool]:
    """One named check per expectation in the case's ``expect`` block."""
    expect = case.get("expect") or {}
    answer = (summary.get("answer") or "").lower()
    checks: dict[str, bool] = {}
    if "skill" in expect:
        checks["skill"] = expect["skill"] in summary["skills"]
    for name in expect.get("tools", []):
        checks[f"tool:{name}"] = name in summary["tools"]
    for name in expect.get("no_tools", []):
        checks[f"no tool:{name}"] = name not in summary["tools"]
    for name in expect.get("no_tools_ok", []):
        checks[f"no successful tool:{name}"] = name not in summary.get("tools_ok", [])
    for substring in expect.get("contains", []):
        checks[f"contains:{substring}"] = substring.lower() in answer
    for substring in expect.get("absent", []):
        checks[f"absent:{substring}"] = substring.lower() not in answer
    if expect.get("asks"):
        text = summary.get("answer") or ""
        checks["asks"] = "?" in text or bool(ASK_RE.search(text))
    return checks


def build_command(args: argparse.Namespace, prompt: str) -> list[str]:
    cmd = [
        args.claude,
        "-p",
        "--plugin-dir",
        str(args.plugin_dir),
        "--setting-sources",
        "",
        "--output-format",
        "stream-json",
        "--verbose",
        "--max-turns",
        str(args.max_turns),
        "--allowedTools",
        ALLOWED_TOOLS,
    ]
    if args.model:
        cmd += ["--model", args.model]
    cmd.append(prompt)
    return cmd


def run_case(case: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    started = time.monotonic()
    timed_out = False
    stderr = ""
    cwd = tempfile.mkdtemp(prefix="bf-skill-eval-")
    try:
        try:
            proc = subprocess.run(
                build_command(args, case["prompt"]),
                cwd=cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=args.timeout,
            )
            stdout, stderr, exit_code = proc.stdout, proc.stderr, proc.returncode
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            exit_code = None
            stdout = (
                exc.stdout
                if isinstance(exc.stdout, str)
                else (exc.stdout or b"").decode("utf-8", "replace")
            )
    finally:
        shutil.rmtree(cwd, ignore_errors=True)

    summary = summarize_stream(read_events(stdout))
    checks = score_case(case, summary)
    passed = bool(checks) and all(checks.values())
    return {
        "id": case["id"],
        "behaviour": case.get("behaviour"),
        "prompt": case["prompt"],
        "passed": passed,
        "checks": checks,
        "skill": summary["skills"][0] if summary["skills"] else None,
        "skills": summary["skills"],
        "tools": summary["tools"],
        "tool_errors": summary["tool_errors"],
        "answer": summary["answer"],
        "model": summary["model"],
        "claude_code_version": summary["claude_code_version"],
        "skills_available": summary["skills_available"],
        "result_subtype": summary["result_subtype"],
        "exit_code": exit_code,
        "timed_out": timed_out,
        "duration_ms": int((time.monotonic() - started) * 1000),
        "stderr_tail": stderr.strip()[-500:],
    }


def markdown_table(records: list[dict[str, Any]]) -> str:
    lines = [
        "| case | behaviour | passed | skill | tools |",
        "|---|---|---|---|---|",
    ]
    for r in records:
        skill = r.get("skill") or "—"
        tools = ", ".join(r.get("tools") or []) or "—"
        lines.append(
            f"| `{r['id']}` | {r.get('behaviour') or ''} | {'yes' if r['passed'] else 'NO'} | {skill} | {tools} |"
        )
    passed = sum(1 for r in records if r["passed"])
    lines.append("")
    lines.append(f"{passed}/{len(records)} cases passed.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--battery", type=Path, default=DEFAULT_BATTERY)
    parser.add_argument("--plugin-dir", type=Path, default=ROOT)
    parser.add_argument("--model", default="", help="model for claude --model")
    parser.add_argument("--claude", default="claude", help="the Claude Code CLI (default: claude)")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--max-turns", type=int, default=8)
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--only", default="", help="comma-separated case id prefixes")
    args = parser.parse_args(argv)

    cases = load_battery(args.battery)
    if args.only:
        wanted = [w.strip() for w in args.only.split(",") if w.strip()]
        cases = [c for c in cases if any(c["id"].startswith(w) for w in wanted)]
        if not cases:
            print(f"no case matches --only {args.only!r}", file=sys.stderr)
            return 2

    print(
        f"running {len(cases)} case(s) against {args.plugin_dir} (model: {args.model or 'CLI default'})"
    )
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        records = list(pool.map(lambda c: run_case(c, args), cases))

    for r in records:
        print(f"{r['id']}: {'pass' if r['passed'] else 'FAIL'} ({r['duration_ms']} ms)")
        if not r["passed"]:
            failed = [name for name, ok in r["checks"].items() if not ok]
            print(
                f"    failed: {', '.join(failed) or 'no checks'} (skill={r['skill']}, tools={r['tools']})"
            )

    table = markdown_table(records)
    print()
    print(table)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="\n") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\nwrote {args.out}")

    return 0 if all(r["passed"] for r in records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
