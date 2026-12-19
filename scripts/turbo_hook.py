#!/usr/bin/env python3
"""PreInvocation lifecycle hook for the Antigravity turbo-mode plugin.

1. Zero-agent `/turbo ...` and `/turbo-<preset>` interception:
   When `invocationNum == 0` and `lastUserInput` invokes `/turbo` or
   `/turbo-<off|eco|fast|max|nuke|status>` (plain, namespaced, UI mention, or
   wrapped in `<USER_REQUEST>`/`<ADDITIONAL_METADATA>`), executes the action
   locally and terminates before calling the LLM (`terminationBehavior: "terminate"`).
   - Desktop App (`antigravity/`): renders via `systemMessage` + `metadata.user_markdown`.
   - CLI (`antigravity-cli/`): renders via `errorMessage` plain text so output
     and `nuke` high-quota warnings are always printed in the terminal.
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
PRESET_SUFFIX_PATTERN = r"(?:off|eco|fast|max|nuke|status)"
TURBO_CMD_RE = re.compile(
    rf"^\s*(?:"
    rf"/(?:turbo-mode[:@])?turbo(?:-(?P<sub1>{PRESET_SUFFIX_PATTERN}))?(?:@turbo-mode)?|"
    rf"@\[/?turbo(?:-(?P<sub2>{PRESET_SUFFIX_PATTERN}))?\]|"
    rf"\[/?turbo(?:-(?P<sub3>{PRESET_SUFFIX_PATTERN}))?\]\([^)]*\)"
    rf")(?:\s+(?P<rest>.*))?$",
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
    subcmd = match.group("sub1") or match.group("sub2") or match.group("sub3") or ""
    rest = (match.group("rest") or "").strip()
    if subcmd:
        return f"{subcmd.lower()} {rest}".strip()
    return rest


def run_turbo_command(raw_args: str) -> tuple[bool, str, str]:
    tokens = [t for t in raw_args.strip().split() if t]
    # If the user appended extra prompt instructions after `/turbo <mode> ...`,
    # apply the mode switch and let the turn proceed to the model.
    has_trailing_prompt = len(tokens) > 2 or (
        len(tokens) == 2 and tokens[0].lower() not in ("limit", "lang")
    )

    lang = turbo_ctl.get_lang()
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
            elif tokens[0].lower() == "lang" and len(tokens) >= 2:
                turbo_ctl.apply_lang(tokens[1])
            else:
                if lang == "zh":
                    print(
                        "无效的 `/turbo` 参数。用法:\n"
                        "  /turbo <off|eco|fast|max|nuke>\n"
                        "  /turbo-<off|eco|fast|max|nuke|status>\n"
                        "  /turbo limit <N>\n"
                        "  /turbo lang <en|zh>\n"
                        "  /turbo status"
                    )
                else:
                    print(
                        "Invalid `/turbo` arguments. Usage:\n"
                        "  /turbo <off|eco|fast|max|nuke>\n"
                        "  /turbo-<off|eco|fast|max|nuke|status>\n"
                        "  /turbo limit <N>\n"
                        "  /turbo lang <en|zh>\n"
                        "  /turbo status"
                    )
        except Exception as exc:
            print(f"[turbo-mode] Error executing command: {exc}")

    plain_output = buf.getvalue().strip() or "[turbo-mode] Done."
    if switched_nuke:
        if lang == "zh":
            md_output = (
                "> **⚠️ 高额度消耗警告 — `NUKE` 模式已激活 (`N = 128`)**\n"
                "> 当前已开启核爆拉满模式，Agent 将主动大规模拆解任务并拉满并行 Subagent / Swarm，请密切关注 `/usage` 配额。\n\n"
                f"```text\n{plain_output}\n```"
            )
        else:
            md_output = (
                "> **⚠️ HIGH QUOTA WARNING — `NUKE` Mode Activated (`N = 128`)**\n"
                "> Full-throttle parallelism is active. The agent will aggressively decompose tasks and fan out parallel subagents / `/swarm` workers. Monitor `/usage` closely.\n\n"
                f"```text\n{plain_output}\n```"
            )
    else:
        md_output = f"```text\n{plain_output}\n```"
    return (not has_trailing_prompt), plain_output, md_output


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

    artifact_dir = str(hook_input.get("artifactDirectoryPath") or "").strip()
    transcript_path = str(hook_input.get("transcriptPath") or "").strip()
    is_cli = "antigravity-cli" in f"{artifact_dir}\n{transcript_path}".lower()

    # 1. Intercept `/turbo ...` or `/turbo-<preset>` directly without invoking the LLM.
    last_user_input = str(hook_input.get("lastUserInput") or "")
    turbo_args = extract_turbo_args(last_user_input)
    if turbo_args is not None:
        should_terminate, plain_output, md_output = run_turbo_command(turbo_args)
        if should_terminate:
            if is_cli:
                return emit(
                    {
                        "injectSteps": [
                            {
                                "errorMessage": {
                                    "userMessage": plain_output,
                                }
                            }
                        ],
                        "terminationBehavior": "terminate",
                    }
                )
            return emit(
                {
                    "injectSteps": [
                        {
                            "systemMessage": {
                                "systemMessage": "",
                                "metadata": {
                                    "user_markdown": md_output,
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
