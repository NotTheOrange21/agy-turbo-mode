#!/usr/bin/env python3
"""PreInvocation lifecycle hook for the Antigravity turbo-mode plugin.

1. Zero-agent `/turbo ...` interception:
   When `invocationNum == 0` and `lastUserInput` is a `/turbo` command
   (plain `/turbo ...`, namespaced `/turbo-mode:turbo ...`, UI mention
   `@[/turbo] ...`, or wrapped in `<USER_REQUEST>`/`<ADDITIONAL_METADATA>`),
   executes the requested turbo_ctl action locally and terminates before
   calling the LLM (`terminationBehavior: "terminate"`), rendering the result
   via `metadata.user_markdown`.
2. Mid-session live sync:
   On normal turns (`invocationNum == 0`), checks if `mode` or `limit` changed
   since the last turn in this `conversationId` and injects a debounced
   `systemMessage` so mid-conversation changes apply immediately.

Always exits 0 with valid PreInvocationHookResult JSON (fail-open).
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = SCRIPT_DIR.parent
STATE_PATH = PLUGIN_ROOT / "state.json"
RULES_FILE = PLUGIN_ROOT / "rules" / "AGENTS.md"

if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import turbo_ctl  # noqa: E402

METADATA_BLOCK_RE = re.compile(
    r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", re.IGNORECASE | re.DOTALL
)
SKILL_BLOCK_RE = re.compile(r"<SKILL>.*?</SKILL>", re.IGNORECASE | re.DOTALL)
USER_REQUEST_RE = re.compile(
    r"^\s*<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>\s*$", re.IGNORECASE | re.DOTALL
)
TURBO_CMD_RE = re.compile(
    r"^\s*(?:/(?:turbo-mode[:@])?turbo(?:@turbo-mode)?|@\[/?turbo\]|\[/?turbo\]\([^)]*\))(?:\s+(.*))?$",
    re.IGNORECASE | re.DOTALL,
)


def emit(payload: dict[str, Any]) -> int:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))
    sys.stdout.flush()
    return 0


def read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def extract_turbo_args(last_user_input: str) -> str | None:
    cleaned = METADATA_BLOCK_RE.sub("", last_user_input)
    cleaned = SKILL_BLOCK_RE.sub("", cleaned).strip()
    req_match = USER_REQUEST_RE.match(cleaned)
    if req_match:
        cleaned = req_match.group(1).strip()
    match = TURBO_CMD_RE.match(cleaned)
    if not match:
        return None
    return (match.group(1) or "").strip()


def run_turbo_command(raw_args: str) -> tuple[bool, str]:
    tokens = [t for t in raw_args.strip().split() if t]
    # If the user appended extra prompt instructions after `/turbo <mode> ...`,
    # apply the mode switch and let the turn proceed to the model.
    has_trailing_prompt = len(tokens) > 2 or (
        len(tokens) == 2 and tokens[0].lower() != "limit"
    )

    buf = io.StringIO()
    switched_nuke = False
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            if not tokens or tokens[0].lower() == "status":
                turbo_ctl.show_status()
            elif tokens[0].lower() in turbo_ctl.PRESETS:
                mode_arg = tokens[0].lower()
                switched_nuke = mode_arg == "nuke"
                turbo_ctl.apply_mode(mode_arg)
            elif tokens[0].lower() == "limit" and len(tokens) >= 2:
                turbo_ctl.apply_limit(tokens[1])
            else:
                print(
                    "Invalid `/turbo` arguments. Usage:\n"
                    "- `/turbo <off|eco|fast|max|nuke>`\n"
                    "- `/turbo limit <N>`\n"
                    "- `/turbo status`"
                )
        except Exception as exc:
            print(f"[turbo-mode] Error executing command: {exc}")

    output = buf.getvalue().strip()
    if switched_nuke:
        md = (
            "> **⚠️ 高额度消耗警告 — `NUKE` 模式已激活 (`N = 128`)**\n"
            "> 当前已开启核爆拉满模式，Agent 将主动大规模拆解任务并拉满并行 Subagent / Swarm，请密切关注 `/usage` 配额。\n\n"
            f"```text\n{output}\n```"
        )
    else:
        md = f"```text\n{output}\n```" if output else "[turbo-mode] Done."
    return (not has_trailing_prompt), md


def main() -> int:
    try:
        raw_stdin = sys.stdin.read()
        hook_input = json.loads(raw_stdin) if raw_stdin.strip() else {}
        if not isinstance(hook_input, dict):
            return emit({})
    except Exception:
        return emit({})

    # Only run on the first model invocation of a user turn.
    if hook_input.get("invocationNum", 0) != 0:
        return emit({})

    # 1. Intercept `/turbo ...` directly without invoking the LLM.
    last_user_input = str(hook_input.get("lastUserInput") or "")
    turbo_args = extract_turbo_args(last_user_input)
    if turbo_args is not None:
        should_terminate, rendered = run_turbo_command(turbo_args)
        if should_terminate:
            return emit(
                {
                    "injectSteps": [
                        {
                            "systemMessage": {
                                "systemMessage": "",
                                "metadata": {
                                    "user_markdown": rendered,
                                },
                            }
                        }
                    ],
                    "terminationBehavior": "terminate",
                }
            )
        # User combined `/turbo <mode>` with an immediate task prompt: fall through
        # to mid-session sync so the updated rule is injected right away.

    # 2. Normal turn: sync mid-session mode/limit changes if needed.
    conv_id = str(hook_input.get("conversationId") or "default")
    artifact_dir = str(hook_input.get("artifactDirectoryPath") or "").strip()
    if artifact_dir:
        hook_state_path = Path(artifact_dir) / "scratch" / ".turbo_hook_state.json"
    else:
        hook_state_path = PLUGIN_ROOT / ".hook_state.json"

    state = read_json(STATE_PATH)
    mode = str(state.get("mode") or "off")
    limit = int(state.get("limit") or 0) if isinstance(state.get("limit"), int) else 0
    current = {"mode": mode, "limit": limit}

    all_hook_states = read_json(hook_state_path)
    prev = all_hook_states.get(conv_id)

    # First turn seen in this conversation: record baseline without duplicating rules/AGENTS.md.
    if not isinstance(prev, dict):
        all_hook_states[conv_id] = current
        try:
            write_json_atomic(hook_state_path, all_hook_states)
        except OSError:
            pass
        return emit({})

    if prev.get("mode") == mode and prev.get("limit") == limit:
        return emit({})

    all_hook_states[conv_id] = current
    try:
        write_json_atomic(hook_state_path, all_hook_states)
    except OSError:
        pass

    if mode == "off":
        msg = (
            "[turbo-mode update] Turbo Mode has been switched to OFF. "
            "Discontinue any prior Turbo Mode parallel subagent directives and follow standard rules."
        )
    else:
        rule_text = ""
        if RULES_FILE.exists():
            try:
                rule_text = RULES_FILE.read_text(encoding="utf-8").strip()
            except OSError:
                rule_text = ""
        if not rule_text:
            rule_text = (
                f"Active Turbo Mode: `{mode}` | Max parallel subagents (N): `{limit}`."
            )
        msg = f"[turbo-mode mid-session update]\n\n{rule_text}"

    return emit(
        {
            "injectSteps": [
                {
                    "systemMessage": {
                        "systemMessage": msg,
                    }
                }
            ],
            "terminationBehavior": "",
        }
    )


if __name__ == "__main__":
    raise SystemExit(main())
