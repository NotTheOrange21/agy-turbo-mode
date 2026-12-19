#!/usr/bin/env python3
"""Controller for the Antigravity turbo-mode plugin.

Manages preset modes (off, eco, fast, max, nuke), custom subagent concurrency
limits, display language (en default, zh supported), lossless backup/restore
of `agentMode` in ~/.gemini/antigravity-cli/settings.json, and the
plugin-scoped independent rule file `rules/AGENTS.md`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = PLUGIN_ROOT / "state.json"
RULES_DIR = PLUGIN_ROOT / "rules"
RULES_FILE = RULES_DIR / "AGENTS.md"
SETTINGS_PATH = Path.home() / ".gemini" / "antigravity-cli" / "settings.json"

SUPPORTED_LANGS: dict[str, str] = {
    "en": "English",
    "zh": "简体中文",
}
DEFAULT_LANG = "en"

PRESETS: dict[str, dict[str, Any]] = {
    "off": {
        "default_limit": 0,
        "agent_mode": None,  # restore original
        "label": {
            "en": "OFF (Disabled)",
            "zh": "OFF (已关闭)",
        },
        "summary": {
            "en": "Removes the isolated concurrency rule file and restores the original agentMode.",
            "zh": "禁用独立并发规则文件，并将 agentMode 恢复为开启前的原始设置。",
        },
    },
    "eco": {
        "default_limit": 4,
        "agent_mode": "preserve",  # keep/restore original agentMode
        "label": {
            "en": "ECO (Quota-Saver)",
            "zh": "ECO (省额度)",
        },
        "summary": {
            "en": "Preserves original agentMode; spawns up to N parallel background subagents only for clearly independent submodules.",
            "zh": "保留原始 agentMode 不变；仅在任务存在明显独立子模块时，才最多并行启动 N 个后台 subagent。",
        },
    },
    "fast": {
        "default_limit": 16,
        "agent_mode": "auto",
        "label": {
            "en": "FAST (Daily Acceleration)",
            "zh": "FAST (日常加速)",
        },
        "summary": {
            "en": "Switches agentMode to auto; proactively decomposes independent workstreams with up to N parallel background subagents.",
            "zh": "将 agentMode 切换为 auto；主动拆解独立工作流，最多并行启动 N 个后台 subagent 以加快进度。",
        },
    },
    "max": {
        "default_limit": 32,
        "agent_mode": "auto",
        "label": {
            "en": "MAX (High Concurrency)",
            "zh": "MAX (高并发)",
        },
        "summary": {
            "en": "Switches agentMode to auto; actively leverages up to N parallel background subagents or /swarm for multi-file and complex tasks.",
            "zh": "将 agentMode 切换为 auto；在保证质量的前提下，积极利用最多 N 个并行后台 subagent 或 /swarm 推进多文件与复杂任务。",
        },
    },
    "nuke": {
        "default_limit": 128,
        "agent_mode": "auto",
        "label": {
            "en": "NUKE (Full Throttle)",
            "zh": "NUKE (核爆拉满)",
        },
        "summary": {
            "en": "Switches agentMode to auto; aggressively decomposes tasks without waiting to be asked and fans out up to N parallel subagents or /swarm workers.",
            "zh": "将 agentMode 切换为 auto；无须等待明确要求，只要有益就尽可能彻底拆解任务，拉满最多 N 个并行后台 subagent 或 /swarm 全速推进。",
        },
    },
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp_path.write_text(content, encoding="utf-8")
    os.replace(tmp_path, path)


def read_json_file(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return dict(default)
    try:
        raw = path.read_text(encoding="utf-8-sig").strip()
        if not raw:
            return dict(default)
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except (OSError, json.JSONDecodeError):
        pass
    return dict(default)


def write_json_file(path: Path, data: dict[str, Any]) -> None:
    atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def default_state() -> dict[str, Any]:
    return {
        "mode": "off",
        "limit": 0,
        "lang": DEFAULT_LANG,
        "originalAgentModeBackup": {
            "backedUp": False,
            "existed": False,
            "value": None,
        },
        "nativeSubagentConfigSupported": False,
        "nativeEnforcementNote": (
            "agy settings.json supports agentMode but has no native subagent "
            "concurrency key; limit N is enforced via rules/AGENTS.md and PreInvocation hook."
        ),
        "updatedAt": utc_now_iso(),
    }


def normalize_lang(raw: Any) -> str:
    if isinstance(raw, str):
        val = raw.strip().lower()
        if val in ("zh", "zh-cn", "zh_cn", "cn"):
            return "zh"
        if val in ("en", "en-us", "en_us"):
            return "en"
    return DEFAULT_LANG


def get_lang(state: dict[str, Any] | None = None) -> str:
    env_lang = os.environ.get("TURBO_LANG", "").strip()
    if env_lang:
        return normalize_lang(env_lang)
    st = state if state is not None else load_state()
    return normalize_lang(st.get("lang"))


def preset_label(mode: str, lang: str) -> str:
    labels = PRESETS[mode]["label"]
    return labels.get(lang, labels[DEFAULT_LANG])


def load_state() -> dict[str, Any]:
    state = read_json_file(STATE_PATH, default_state())
    if state.get("mode") not in PRESETS:
        state["mode"] = "off"
    if not isinstance(state.get("limit"), int) or state["limit"] < 0:
        state["limit"] = 0
    state["lang"] = normalize_lang(state.get("lang"))
    backup = state.get("originalAgentModeBackup")
    if not isinstance(backup, dict):
        state["originalAgentModeBackup"] = {
            "backedUp": False,
            "existed": False,
            "value": None,
        }
    return state


def save_state(state: dict[str, Any]) -> None:
    state["updatedAt"] = utc_now_iso()
    write_json_file(STATE_PATH, state)


def load_settings() -> dict[str, Any]:
    return read_json_file(SETTINGS_PATH, {})


def save_settings(settings: dict[str, Any]) -> None:
    write_json_file(SETTINGS_PATH, settings)


def format_agent_mode(existed: bool, value: Any) -> str:
    if not existed:
        return "(unset / default)"
    if value == "":
        return '"" (default)'
    return repr(value) if not isinstance(value, str) else f'"{value}"'


def render_rule_markdown(mode: str, limit: int) -> str:
    label = preset_label(mode, "en")
    if mode == "eco":
        directive = (
            f"- **Execution Strategy (Eco / Quota-Saver)**: Conserve model and quota usage.\n"
            f"- **Subagent Concurrency**: Do **NOT** spawn background subagents for simple, sequential, or tightly coupled tasks. "
            f"Only spawn parallel background subagents (`invoke_subagent` / `run_workflow`) when the task contains clearly independent submodules.\n"
            f"- **Strict Parallel Cap**: Never run more than **{limit}** parallel background subagents at the same time."
        )
    elif mode == "fast":
        directive = (
            f"- **Execution Strategy (Fast / Daily Acceleration)**: Proactively decompose independent workstreams (research, editing disjoint modules, verification) to accelerate completion.\n"
            f"- **Subagent Concurrency**: Actively launch parallel background subagents (`invoke_subagent` / `run_workflow`) for independent pieces.\n"
            f"- **Strict Parallel Cap**: Run up to **{limit}** parallel background subagents concurrently (never exceed **{limit}**)."
        )
    elif mode == "max":
        directive = (
            f"- **Execution Strategy (Max / High Concurrency)**: While preserving code quality, correctness, and clean ownership boundaries, aggressively parallelize multi-file and complex tasks.\n"
            f"- **Subagent & Swarm Concurrency**: Actively leverage up to **{limit}** parallel background subagents (`invoke_subagent` / `run_workflow`) or `/swarm` workers for independent files, modules, and verification.\n"
            f"- **Strict Parallel Cap**: Keep active parallel background subagents / swarm workers within **{limit}**."
        )
    elif mode == "nuke":
        directive = (
            f"- **Execution Strategy (Nuke / Full-Throttle Parallelism)**: Without waiting for explicit user prompting, thoroughly decompose any task whenever parallelization is beneficial.\n"
            f"- **Subagent & Swarm Concurrency**: Maximize throughput by fanning out up to **{limit}** parallel background subagents (`invoke_subagent` / `run_workflow`) or `/swarm` workers across independent modules, investigations, edits, and checks.\n"
            f"- **Strict Parallel Cap**: Maximum concurrent subagents / workers allowed is **{limit}**."
        )
    else:
        return ""

    return (
        "# Turbo Mode — Active Concurrency Policy\n\n"
        "> Managed automatically by the `turbo-mode` plugin (`rules/AGENTS.md`). "
        "Do not edit manually; use `/turbo` to change modes or limits.\n\n"
        f"- **Active Mode**: `{mode}` ({label})\n"
        f"- **Max Parallel Subagents (`N`)**: `{limit}`\n"
        f"- **Enforcement**: Soft-constrained via this isolated rule file and `PreInvocation` state sync "
        f"(native `agy` `settings.json` has no built-in subagent concurrency limit key).\n\n"
        "## Directives\n\n"
        f"{directive}\n"
    )


def sync_rule_file(mode: str, limit: int) -> None:
    if mode == "off":
        if RULES_FILE.exists():
            RULES_FILE.unlink()
        if RULES_DIR.exists():
            try:
                if not any(RULES_DIR.iterdir()):
                    RULES_DIR.rmdir()
            except OSError:
                pass
        return

    content = render_rule_markdown(mode, limit)
    atomic_write_text(RULES_FILE, content)


def restore_agent_mode_if_needed(settings: dict[str, Any], backup: dict[str, Any]) -> None:
    if not backup.get("backedUp"):
        return
    need_write = False
    if backup.get("existed"):
        if settings.get("agentMode") != backup.get("value") or "agentMode" not in settings:
            settings["agentMode"] = backup.get("value")
            need_write = True
    else:
        if "agentMode" in settings:
            settings.pop("agentMode", None)
            need_write = True
    if need_write:
        save_settings(settings)


def apply_lang(lang_raw: str) -> int:
    key = lang_raw.strip().lower()
    if key not in ("en", "en-us", "en_us", "zh", "zh-cn", "zh_cn", "cn"):
        print(
            f"[turbo-mode] Error: unknown language '{lang_raw}'. Valid languages: en, zh.",
            file=sys.stderr,
        )
        return 2
    target = normalize_lang(key)
    state = load_state()
    prev = state["lang"]
    state["lang"] = target
    save_state(state)
    if target == "zh":
        print(f"[turbo-mode] 显示语言已切换: {prev} -> {target} ({SUPPORTED_LANGS[target]})")
    else:
        print(f"[turbo-mode] Display language switched: {prev} -> {target} ({SUPPORTED_LANGS[target]})")
    return 0


def apply_mode(target_mode: str) -> int:
    state = load_state()
    lang = get_lang(state)
    if target_mode not in PRESETS:
        if lang == "zh":
            print(f"[turbo-mode] 错误：未知模式 '{target_mode}'。可选模式: off, eco, fast, max, nuke。", file=sys.stderr)
        else:
            print(f"[turbo-mode] Error: unknown mode '{target_mode}'. Valid modes: off, eco, fast, max, nuke.", file=sys.stderr)
        return 2

    prev_mode = state["mode"]
    settings = load_settings()
    backup = state["originalAgentModeBackup"]

    # Back up original agentMode ONLY on the first transition from off -> non-off.
    if prev_mode == "off" and target_mode != "off" and not backup.get("backedUp"):
        existed = "agentMode" in settings
        backup = {
            "backedUp": True,
            "existed": existed,
            "value": settings.get("agentMode") if existed else None,
        }
        state["originalAgentModeBackup"] = backup

    if target_mode == "off":
        restore_agent_mode_if_needed(settings, backup)
        restored_desc = format_agent_mode(
            bool(backup.get("existed")),
            backup.get("value"),
        )
        state["mode"] = "off"
        state["limit"] = 0
        state["originalAgentModeBackup"] = {
            "backedUp": False,
            "existed": False,
            "value": None,
        }
        save_state(state)
        sync_rule_file("off", 0)

        if lang == "zh":
            print(f"[turbo-mode] 模式已切换: {prev_mode} -> off")
            print(f"[turbo-mode] 独立规则文件已移除: {RULES_FILE}")
            print(f"[turbo-mode] agentMode 已还原为: {restored_desc}")
        else:
            print(f"[turbo-mode] Mode switched: {prev_mode} -> off")
            print(f"[turbo-mode] Rule file removed: {RULES_FILE}")
            print(f"[turbo-mode] agentMode restored to: {restored_desc}")
        return 0

    preset = PRESETS[target_mode]
    limit = int(preset["default_limit"])

    if preset["agent_mode"] == "preserve":
        # eco keeps original agentMode (restore from backup only if settings.json differs)
        restore_agent_mode_if_needed(settings, backup)
        effective_agent_mode = format_agent_mode("agentMode" in settings, settings.get("agentMode"))
    else:
        if settings.get("agentMode") != preset["agent_mode"]:
            settings["agentMode"] = preset["agent_mode"]
            save_settings(settings)
        effective_agent_mode = format_agent_mode(True, preset["agent_mode"])

    state["mode"] = target_mode
    state["limit"] = limit
    save_state(state)
    sync_rule_file(target_mode, limit)

    label = preset_label(target_mode, lang)
    orig_desc = format_agent_mode(bool(backup.get("existed")), backup.get("value"))

    if target_mode == "nuke":
        print("=" * 72)
        if lang == "zh":
            print("[高额度消耗警告] TURBO MODE: NUKE 已激活 (上限 = 128)")
            print("当前已开启核爆拉满模式，Agent 将主动大规模拆解任务并拉满并行 Subagent / Swarm，")
            print("这会显著加速模型额度与 AI Credits 消耗！请密切关注 /usage 配额。")
        else:
            print("[HIGH QUOTA WARNING] TURBO MODE: NUKE ACTIVATED (Limit = 128)")
            print("Full-throttle parallelism is active. The agent will aggressively decompose tasks")
            print("and fan out parallel subagents / swarm workers. Monitor /usage closely.")
        print("=" * 72)

    if lang == "zh":
        print(f"[turbo-mode] 模式已切换: {prev_mode} -> {target_mode} ({label})")
        print(f"[turbo-mode] 最大并行 subagent (N): {limit}")
        print(f"[turbo-mode] 当前 agentMode: {effective_agent_mode}")
        print(f"[turbo-mode] 备份的原始 agentMode: {orig_desc}")
        print(f"[turbo-mode] 独立规则文件已更新: {RULES_FILE}")
    else:
        print(f"[turbo-mode] Mode switched: {prev_mode} -> {target_mode} ({label})")
        print(f"[turbo-mode] Max parallel subagents (N): {limit}")
        print(f"[turbo-mode] Current agentMode: {effective_agent_mode}")
        print(f"[turbo-mode] Backed-up original agentMode: {orig_desc}")
        print(f"[turbo-mode] Independent rule file updated: {RULES_FILE}")
    return 0


def apply_limit(limit_raw: str) -> int:
    state = load_state()
    lang = get_lang(state)
    try:
        limit = int(limit_raw)
    except ValueError:
        if lang == "zh":
            print(f"[turbo-mode] 错误：limit '{limit_raw}' 必须是正整数。", file=sys.stderr)
        else:
            print(f"[turbo-mode] Error: limit '{limit_raw}' must be a positive integer.", file=sys.stderr)
        return 2

    if limit <= 0:
        if lang == "zh":
            print(f"[turbo-mode] 错误：limit '{limit}' 必须是大于 0 的正整数。", file=sys.stderr)
        else:
            print(f"[turbo-mode] Error: limit '{limit}' must be a positive integer (> 0).", file=sys.stderr)
        return 2

    mode = state["mode"]
    if mode == "off":
        if lang == "zh":
            print("[turbo-mode] 当前模式为 'off'。请先启用预设（如 `/turbo eco|fast|max|nuke`）再设置 `/turbo limit <N>`。")
        else:
            print("[turbo-mode] Current mode is 'off'. Please enable a preset first (e.g. `/turbo eco|fast|max|nuke`) before setting `/turbo limit <N>`.")
        return 1

    old_limit = state["limit"]
    state["limit"] = limit
    save_state(state)
    sync_rule_file(mode, limit)

    if lang == "zh":
        print(f"[turbo-mode] 已更新 '{mode}' 模式的并行上限: {old_limit} -> {limit}")
        print(f"[turbo-mode] 独立规则文件已更新: {RULES_FILE}")
    else:
        print(f"[turbo-mode] Parallel subagent limit updated for '{mode}': {old_limit} -> {limit}")
        print(f"[turbo-mode] Independent rule file updated: {RULES_FILE}")
    return 0


def show_status() -> int:
    state = load_state()
    lang = get_lang(state)
    settings = load_settings()
    mode = state["mode"]
    limit = state["limit"]
    backup = state["originalAgentModeBackup"]

    current_agent_mode = format_agent_mode("agentMode" in settings, settings.get("agentMode"))
    if backup.get("backedUp"):
        orig_agent_mode = format_agent_mode(bool(backup.get("existed")), backup.get("value"))
    else:
        suffix = "（未修改；当前为 off）" if lang == "zh" else " (not modified; turbo is off)"
        orig_agent_mode = f"{current_agent_mode}{suffix}"

    rule_active = RULES_FILE.exists()
    label = preset_label(mode, lang)
    if lang == "zh":
        print("[turbo-mode] 状态")
        print(f"  - 模式: {mode} ({label})")
        print(f"  - 语言: {lang} ({SUPPORTED_LANGS[lang]})")
        print(f"  - 最大并行 subagent (N): {limit if mode != 'off' else 'N/A (off)'}")
        print(f"  - 当前 agentMode (settings.json): {current_agent_mode}")
        print(f"  - 备份的原始 agentMode: {orig_agent_mode}")
        print(f"  - 独立规则文件: {'已激活 -> ' + str(RULES_FILE) if rule_active else '已移除（未激活）'}")
        print("  - 原生 agy 并发上限配置: 不支持（通过独立 rules/AGENTS.md + PreInvocation hook 软约束）")
        print(f"  - 状态文件: {STATE_PATH}")
    else:
        print("[turbo-mode] Status")
        print(f"  - Mode: {mode} ({label})")
        print(f"  - Language: {lang} ({SUPPORTED_LANGS[lang]})")
        print(f"  - Max parallel subagents (N): {limit if mode != 'off' else 'N/A (off)'}")
        print(f"  - Current agentMode (settings.json): {current_agent_mode}")
        print(f"  - Backed-up original agentMode: {orig_agent_mode}")
        print(f"  - Independent rule file: {'ACTIVE -> ' + str(RULES_FILE) if rule_active else 'REMOVED (inactive)'}")
        print("  - Native agy subagent limit setting: Not supported (enforced via isolated rules/AGENTS.md + PreInvocation hook)")
        print(f"  - State file: {STATE_PATH}")
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    parser = argparse.ArgumentParser(prog="turbo_ctl.py", description="Antigravity turbo-mode controller")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_set = sub.add_parser("set", help="Switch preset mode")
    p_set.add_argument("mode", choices=list(PRESETS.keys()))

    p_limit = sub.add_parser("limit", help="Set max parallel subagent limit N")
    p_limit.add_argument("n", help="Positive integer N")

    p_lang = sub.add_parser("lang", help="Set display language (en or zh)")
    p_lang.add_argument("lang", choices=["en", "zh", "zh-cn", "zh_cn", "cn", "en-us", "en_us"])

    sub.add_parser("status", help="Show current turbo-mode status")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "set":
            return apply_mode(args.mode)
        if args.cmd == "limit":
            return apply_limit(args.n)
        if args.cmd == "lang":
            return apply_lang(args.lang)
        if args.cmd == "status":
            return show_status()
    except PermissionError as exc:
        print(
            f"[turbo-mode] PermissionError writing config ({exc}). "
            "If running inside terminal sandbox, retry outside the sandbox (BypassSandbox: true).",
            file=sys.stderr,
        )
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
