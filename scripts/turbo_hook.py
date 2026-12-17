#!/usr/bin/env python3
"""PreInvocation lifecycle hook for the Antigravity turbo-mode plugin.

Syncs mid-session changes to turbo-mode (mode or subagent limit N) into an
active conversation by injecting a debounced systemMessage on invocationNum == 0.
Always exits 0 with valid PreInvocationHookResult JSON (fail-open).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = PLUGIN_ROOT / "state.json"
RULES_FILE = PLUGIN_ROOT / "rules" / "AGENTS.md"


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


def main() -> int:
    try:
        raw_stdin = sys.stdin.read()
        hook_input = json.loads(raw_stdin) if raw_stdin.strip() else {}
        if not isinstance(hook_input, dict):
            return emit({})
    except Exception:
        return emit({})

    # Only run on the first model invocation of a user turn to keep latency near zero.
    if hook_input.get("invocationNum", 0) != 0:
        return emit({})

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

    # Mode or limit changed mid-conversation: update hook state and inject live update.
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
