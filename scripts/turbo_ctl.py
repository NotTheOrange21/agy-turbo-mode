#!/usr/bin/env python3
"""Controller for the Antigravity turbo-mode plugin.

Manages preset modes (off, eco, fast, max, nuke), custom subagent concurrency
limits (1..1024), display language (en default, zh supported), lossless
backup/restore of `agentMode` in ~/.gemini/antigravity-cli/settings.json,
and the plugin-scoped independent rule file `rules/AGENTS.md`.
"""

from __future__ import annotations

import argparse
import copy
import errno
import json
import os
import re
import stat
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

if os.name == "nt":
    import msvcrt
else:
    import fcntl


class ConfigError(RuntimeError):
    """Raised when configuration or state JSON cannot be safely read or parsed."""


def _env_path(name: str, default: Path) -> Path:
    raw = os.environ.get(name, "").strip()
    return Path(raw).expanduser() if raw else default


PLUGIN_ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = _env_path("TURBO_STATE_PATH", PLUGIN_ROOT / "state.json")
RULES_DIR = _env_path("TURBO_RULES_DIR", PLUGIN_ROOT / "rules")
RULES_FILE = RULES_DIR / "AGENTS.md"

_RAW_SETTINGS_ENV = os.environ.get("TURBO_SETTINGS_PATH", "").strip()
_SETTINGS_PATH_ERROR: str | None = None
if _RAW_SETTINGS_ENV:
    SETTINGS_PATH = Path(_RAW_SETTINGS_ENV).expanduser()
else:
    try:
        SETTINGS_PATH = Path.home() / ".gemini" / "antigravity-cli" / "settings.json"
    except RuntimeError as exc:
        SETTINGS_PATH = Path()
        _SETTINGS_PATH_ERROR = str(exc)

MAX_LIMIT = 1024
LOCK_TIMEOUT_SEC = 5.0
LIMIT_RE = re.compile(r"[0-9]+")

SUPPORTED_LANGS: dict[str, str] = {
    "en": "English",
    "zh": "简体中文",
}
LANG_ALIASES: dict[str, str] = {
    "en": "en",
    "en-us": "en",
    "en_us": "en",
    "zh": "zh",
    "zh-cn": "zh",
    "zh_cn": "zh",
    "cn": "zh",
}
DEFAULT_LANG = "en"

PRESETS: dict[str, dict[str, Any]] = {
    "off": {
        "default_limit": 0,
        "agent_mode": None,  # restore original if turbo modified it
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


def _lock_path() -> Path:
    return STATE_PATH.parent / ".turbo.lock"


@contextmanager
def file_lock(timeout: float = LOCK_TIMEOUT_SEC, shared: bool = False) -> Iterator[None]:
    """Cross-platform advisory lock guarding multi-file state transitions."""
    lock_file = _lock_path()
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock_file, "a+b")
    locked = False
    deadline = time.monotonic() + max(0.0, timeout)
    try:
        while True:
            try:
                if os.name == "nt":
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    lock_op = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
                    fcntl.flock(fh.fileno(), lock_op | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out acquiring lock: {lock_file}")
                time.sleep(0.02)
        yield
    finally:
        if locked:
            try:
                if os.name == "nt":
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        fh.close()


def _strict_eq(a: Any, b: Any) -> bool:
    return type(a) is type(b) and a == b


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Unsupported JSON constant: {token}")


def _is_transient_win_perm_error(exc: OSError) -> bool:
    if os.name != "nt":
        return False
    winerror = getattr(exc, "winerror", None)
    return winerror in (5, 32) or exc.errno == errno.EACCES


def atomic_write_bytes(path: Path, data: bytes) -> None:
    target = path.resolve() if path.is_symlink() else path
    target.parent.mkdir(parents=True, exist_ok=True)

    orig_mode: int | None = None
    try:
        st = target.stat()
        if stat.S_ISDIR(st.st_mode):
            raise ConfigError(f"Expected file path, found directory: {target}")
        orig_mode = stat.S_IMODE(st.st_mode)
    except FileNotFoundError:
        orig_mode = None

    tmp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=str(target.parent),
            prefix=f".{target.name.lstrip('.')}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_name = tmp.name
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())

        if os.name != "nt" and orig_mode is not None:
            try:
                os.chmod(tmp_name, orig_mode)
            except OSError:
                pass

        for attempt in range(6):
            try:
                os.replace(tmp_name, target)
                tmp_name = None
                break
            except PermissionError as exc:
                if _is_transient_win_perm_error(exc) and attempt < 5:
                    time.sleep(0.02 * (2 ** attempt))
                    continue
                raise
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def atomic_write_text(path: Path, content: str) -> None:
    atomic_write_bytes(path, content.replace("\r\n", "\n").encode("utf-8"))


def read_json_file(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    """Read a JSON object file, failing closed on corruption or read errors."""
    raw_bytes: bytes | None = None
    for attempt in range(6):
        try:
            raw_bytes = path.read_bytes()
            break
        except FileNotFoundError:
            return copy.deepcopy(default)
        except PermissionError as exc:
            if _is_transient_win_perm_error(exc) and attempt < 5:
                time.sleep(0.015 * (2 ** attempt))
                continue
            raise ConfigError(f"{type(exc).__name__} reading '{path}': {exc}") from exc
        except OSError as exc:
            raise ConfigError(f"{type(exc).__name__} reading '{path}': {exc}") from exc
    assert raw_bytes is not None

    try:
        raw = raw_bytes.decode("utf-8-sig").strip()
    except UnicodeDecodeError as exc:
        raise ConfigError(f"Invalid UTF-8 encoding in '{path}': {exc}") from exc

    if not raw:
        return copy.deepcopy(default)

    try:
        parsed = json.loads(raw, parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ConfigError(f"Invalid JSON in '{path}': {exc}") from exc

    if not isinstance(parsed, dict):
        raise ConfigError(
            f"Expected a JSON object in '{path}', got {type(parsed).__name__}."
        )
    return parsed


def write_json_file(path: Path, data: dict[str, Any]) -> None:
    atomic_write_text(
        path,
        json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
    )


def _empty_backup() -> dict[str, Any]:
    return {
        "backedUp": False,
        "existed": False,
        "value": None,
        "modifiedAgentMode": False,
        "lastWrittenAgentMode": None,
    }


def default_state() -> dict[str, Any]:
    return {
        "mode": "off",
        "limit": 0,
        "lang": DEFAULT_LANG,
        "originalAgentModeBackup": _empty_backup(),
        "nativeSubagentConfigSupported": False,
        "nativeEnforcementNote": (
            "agy CLI settings.json supports agentMode but has no native subagent "
            "concurrency key; limit N is enforced via rules/AGENTS.md and PreInvocation hook."
        ),
        "updatedAt": utc_now_iso(),
    }


def parse_lang(raw: Any) -> str | None:
    if isinstance(raw, str):
        return LANG_ALIASES.get(raw.strip().lower())
    return None


def normalize_lang(raw: Any) -> str:
    return parse_lang(raw) or DEFAULT_LANG


def get_lang(state: dict[str, Any] | None = None) -> str:
    env_lang = os.environ.get("TURBO_LANG", "").strip()
    if env_lang:
        parsed_env = parse_lang(env_lang)
        if parsed_env is not None:
            return parsed_env
    st = state if state is not None else load_state()
    return normalize_lang(st.get("lang"))


def _safe_lang() -> str:
    try:
        return get_lang()
    except Exception:
        env_lang = os.environ.get("TURBO_LANG", "").strip()
        return parse_lang(env_lang) or DEFAULT_LANG


def preset_label(mode: str, lang: str) -> str:
    labels = PRESETS[mode]["label"]
    return labels.get(lang, labels[DEFAULT_LANG])


def normalize_state(raw_state: dict[str, Any]) -> dict[str, Any]:
    state = copy.deepcopy(raw_state)
    raw_mode = state.get("mode")
    if not isinstance(raw_mode, str) or raw_mode not in PRESETS:
        state["mode"] = "off"

    raw_limit = state.get("limit")
    if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or raw_limit < 0:
        state["limit"] = 0
    if state["mode"] == "off":
        state["limit"] = 0
    elif state["limit"] <= 0:
        state["limit"] = int(PRESETS[state["mode"]]["default_limit"])

    state["lang"] = normalize_lang(state.get("lang"))

    raw_backup = state.get("originalAgentModeBackup")
    if not isinstance(raw_backup, dict):
        backup = _empty_backup()
    else:
        backed_up = raw_backup.get("backedUp")
        existed = raw_backup.get("existed")
        if (
            backed_up is True
            and isinstance(existed, bool)
            and (not existed or "value" in raw_backup)
        ):
            mod_raw = raw_backup.get("modifiedAgentMode")
            if isinstance(mod_raw, bool):
                modified = mod_raw
                last_written = (
                    copy.deepcopy(raw_backup.get("lastWrittenAgentMode"))
                    if modified
                    else None
                )
            else:
                # Legacy state.json compatibility (before modifiedAgentMode existed)
                if state["mode"] in ("fast", "max", "nuke"):
                    modified = True
                    last_written = "auto"
                else:
                    modified = False
                    last_written = None
            backup = {
                "backedUp": True,
                "existed": existed,
                "value": copy.deepcopy(raw_backup.get("value")) if existed else None,
                "modifiedAgentMode": modified,
                "lastWrittenAgentMode": last_written,
            }
        else:
            backup = _empty_backup()

    state["originalAgentModeBackup"] = backup
    state.setdefault("nativeSubagentConfigSupported", False)
    state.setdefault(
        "nativeEnforcementNote",
        default_state()["nativeEnforcementNote"],
    )
    return state


def load_state() -> dict[str, Any]:
    raw_state = read_json_file(STATE_PATH, default_state())
    return normalize_state(raw_state)


def save_state(state: dict[str, Any]) -> None:
    state["updatedAt"] = utc_now_iso()
    write_json_file(STATE_PATH, state)


def load_settings() -> dict[str, Any]:
    if _SETTINGS_PATH_ERROR and SETTINGS_PATH == Path():
        raise ConfigError(f"Cannot resolve settings path: {_SETTINGS_PATH_ERROR}")
    return read_json_file(SETTINGS_PATH, {})


def save_settings(settings: dict[str, Any]) -> None:
    if _SETTINGS_PATH_ERROR and SETTINGS_PATH == Path():
        raise ConfigError(f"Cannot resolve settings path: {_SETTINGS_PATH_ERROR}")
    write_json_file(SETTINGS_PATH, settings)


def _snapshot_file(path: Path) -> tuple[bool, bytes | None] | None:
    """Return (True, bytes) if readable, (False, None) if missing, or None if unreadable."""
    target = path.resolve() if path.is_symlink() else path
    for attempt in range(6):
        try:
            return True, target.read_bytes()
        except FileNotFoundError:
            return False, None
        except PermissionError as exc:
            if _is_transient_win_perm_error(exc) and attempt < 5:
                time.sleep(0.015 * (2 ** attempt))
                continue
            return None
        except OSError:
            return None
    return None


def _restore_file_snapshot(path: Path, snapshot: tuple[bool, bytes | None] | None) -> None:
    if snapshot is None:
        return
    existed, raw_bytes = snapshot
    target = path.resolve() if path.is_symlink() else path
    try:
        if not existed:
            try:
                target.unlink()
            except FileNotFoundError:
                pass
        elif raw_bytes is not None:
            atomic_write_bytes(target, raw_bytes)
    except OSError:
        pass


def format_agent_mode(existed: bool, value: Any) -> str:
    if not existed:
        return "(unset / default)"
    if value == "":
        return '"" (default)'
    if isinstance(value, str):
        return f'"{value}"'
    return json.dumps(value, ensure_ascii=False)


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
        raise ValueError(f"Cannot render rule markdown for mode '{mode}'")

    return (
        "# Turbo Mode — Active Concurrency Policy\n\n"
        "> Managed automatically by the `turbo-mode` plugin (`rules/AGENTS.md`). "
        "Do not edit manually; use `/turbo` to change modes or limits.\n\n"
        f"- **Active Mode**: `{mode}` ({label})\n"
        f"- **Max Parallel Subagents (`N`)**: `{limit}`\n"
        f"- **Enforcement**: Soft-constrained via this isolated rule file and `PreInvocation` state sync "
        f"(native `agy` CLI `settings.json` has no built-in subagent concurrency limit key).\n\n"
        "## Directives\n\n"
        f"{directive}\n"
    )


def _rule_file_present() -> bool:
    return RULES_FILE.exists() or RULES_FILE.is_symlink()


def sync_rule_file(mode: str, limit: int) -> bool:
    """Create/update or remove rules/AGENTS.md. Returns whether a file existed and was removed for 'off'."""
    if mode == "off":
        existed = _rule_file_present()
        if existed:
            try:
                RULES_FILE.unlink()
            except FileNotFoundError:
                existed = False
        if RULES_DIR.exists():
            try:
                RULES_DIR.rmdir()
            except OSError:
                pass
        return existed

    content = render_rule_markdown(mode, limit)
    atomic_write_text(RULES_FILE, content)
    return True


def _restore_agent_mode_plan(
    settings: dict[str, Any],
    backup: dict[str, Any],
) -> tuple[str, bool, dict[str, Any] | None]:
    """Restore original agentMode only if turbo modified it and no external edit occurred.

    Returns (status, wrote_settings, updated_settings).
    Status is one of: 'no_backup', 'unchanged_not_modified', 'external_change',
    'already_original', 'restored'.
    """
    if not backup.get("backedUp"):
        return "no_backup", False, None
    if not backup.get("modifiedAgentMode"):
        return "unchanged_not_modified", False, None

    cur_existed = "agentMode" in settings
    cur_val = settings.get("agentMode")
    last_written = backup.get("lastWrittenAgentMode")

    if not cur_existed or not _strict_eq(cur_val, last_written):
        return "external_change", False, None

    updated = copy.deepcopy(settings)
    if backup.get("existed"):
        orig_val = backup.get("value")
        if cur_existed and _strict_eq(cur_val, orig_val):
            return "already_original", False, None
        updated["agentMode"] = copy.deepcopy(orig_val)
        return "restored", True, updated

    updated.pop("agentMode", None)
    return "restored", True, updated


def _print_external_change_warning(
    lang: str,
    cur_desc: str,
    orig_desc: str,
) -> None:
    if lang == "zh":
        print(
            f"[turbo-mode] 警告：检测到 agentMode 在外部已被修改为 {cur_desc}，"
            f"已保留当前外部设置（未回滚为原始备份 {orig_desc}）。"
        )
    else:
        print(
            f"[turbo-mode] Warning: agentMode was modified externally to {cur_desc}; "
            f"preserving the external value instead of reverting to backup {orig_desc}."
        )


def apply_lang(lang_raw: str) -> int:
    target = parse_lang(lang_raw)
    if target is None:
        lang = _safe_lang()
        if lang == "zh":
            print(
                f"[turbo-mode] 错误：未知语言 '{lang_raw}'。可选语言: en, zh。",
                file=sys.stderr,
            )
        else:
            print(
                f"[turbo-mode] Error: unknown language '{lang_raw}'. Valid languages: en, zh.",
                file=sys.stderr,
            )
        return 2

    with file_lock():
        state = load_state()
        prev = state["lang"]
        state["lang"] = target
        save_state(state)

    if target == "zh":
        print(f"[turbo-mode] 显示语言已切换: {prev} -> {target} ({SUPPORTED_LANGS[target]})")
    else:
        print(f"[turbo-mode] Display language switched: {prev} -> {target} ({SUPPORTED_LANGS[target]})")

    env_lang = os.environ.get("TURBO_LANG", "").strip()
    parsed_env = parse_lang(env_lang)
    if parsed_env is not None and parsed_env != target:
        if target == "zh":
            print(
                f"[turbo-mode] 提示：当前环境变量 TURBO_LANG={env_lang} 优先级更高，"
                "取消设置后已保存的语言才会生效。"
            )
        else:
            print(
                f"[turbo-mode] Note: environment variable TURBO_LANG={env_lang} currently overrides "
                "the saved language until unset."
            )
    return 0


def _parse_limit(limit_raw: Any) -> int | None:
    """Validate and return limit integer (1..MAX_LIMIT), or print localized error to stderr."""
    if isinstance(limit_raw, int) and not isinstance(limit_raw, bool):
        limit = limit_raw
        if 1 <= limit <= MAX_LIMIT:
            return limit
        lang = _safe_lang()
        if lang == "zh":
            print(
                f"[turbo-mode] 错误：limit '{limit_raw}' 必须在 1..{MAX_LIMIT} 之间。",
                file=sys.stderr,
            )
        else:
            print(
                f"[turbo-mode] Error: limit '{limit_raw}' must be between 1 and {MAX_LIMIT}.",
                file=sys.stderr,
            )
        return None

    raw = limit_raw.strip() if isinstance(limit_raw, str) else ""
    if not LIMIT_RE.fullmatch(raw):
        lang = _safe_lang()
        if lang == "zh":
            print(
                f"[turbo-mode] 错误：limit '{limit_raw}' 必须是 1..{MAX_LIMIT} 的正整数。",
                file=sys.stderr,
            )
        else:
            print(
                f"[turbo-mode] Error: limit '{limit_raw}' must be a positive integer (1..{MAX_LIMIT}).",
                file=sys.stderr,
            )
        return None

    stripped = raw.lstrip("0")
    if not stripped:
        lang = _safe_lang()
        if lang == "zh":
            print(
                f"[turbo-mode] 错误：limit '{limit_raw}' 必须是大于 0 的正整数 (1..{MAX_LIMIT})。",
                file=sys.stderr,
            )
        else:
            print(
                f"[turbo-mode] Error: limit '{limit_raw}' must be a positive integer (> 0, max {MAX_LIMIT}).",
                file=sys.stderr,
            )
        return None

    if len(stripped) > len(str(MAX_LIMIT)):
        limit = MAX_LIMIT + 1
    else:
        limit = int(stripped)

    if limit <= 0 or limit > MAX_LIMIT:
        lang = _safe_lang()
        if lang == "zh":
            print(
                f"[turbo-mode] 错误：limit '{limit_raw}' 必须在 1..{MAX_LIMIT} 之间。",
                file=sys.stderr,
            )
        else:
            print(
                f"[turbo-mode] Error: limit '{limit_raw}' must be between 1 and {MAX_LIMIT}.",
                file=sys.stderr,
            )
        return None
    return limit


def apply_mode(
    target_mode: str,
    limit_override: str | int | None = None,
    lang_override: str | None = None,
) -> int:
    target_mode = target_mode.strip().lower() if isinstance(target_mode, str) else ""
    if target_mode not in PRESETS:
        lang = _safe_lang()
        if lang == "zh":
            print(
                f"[turbo-mode] 错误：未知模式 '{target_mode}'。可选模式: off, eco, fast, max, nuke。",
                file=sys.stderr,
            )
        else:
            print(
                f"[turbo-mode] Error: unknown mode '{target_mode}'. Valid modes: off, eco, fast, max, nuke.",
                file=sys.stderr,
            )
        return 2

    target_lang: str | None = None
    if lang_override is not None:
        target_lang = parse_lang(lang_override)
        if target_lang is None:
            lang = _safe_lang()
            if lang == "zh":
                print(
                    f"[turbo-mode] 错误：未知语言 '{lang_override}'。可选语言: en, zh。",
                    file=sys.stderr,
                )
            else:
                print(
                    f"[turbo-mode] Error: unknown language '{lang_override}'. Valid languages: en, zh.",
                    file=sys.stderr,
                )
            return 2

    parsed_limit_override: int | None = None
    if limit_override is not None:
        if target_mode == "off":
            lang = target_lang or _safe_lang()
            if lang == "zh":
                print(
                    "[turbo-mode] 错误：'off' 模式不支持同时设置 limit。",
                    file=sys.stderr,
                )
            else:
                print(
                    "[turbo-mode] Error: cannot set limit while switching to 'off'.",
                    file=sys.stderr,
                )
            return 2
        parsed_limit_override = _parse_limit(limit_override)
        if parsed_limit_override is None:
            return 2

    with file_lock():
        state = load_state()
        prev_lang = state["lang"]
        if target_lang is not None:
            state["lang"] = target_lang
        lang = get_lang(state)
        prev_mode = state["mode"]
        prev_state_snap = _snapshot_file(STATE_PATH)
        prev_settings_snap = _snapshot_file(SETTINGS_PATH) if not _SETTINGS_PATH_ERROR else None
        prev_rule_snap = _snapshot_file(RULES_FILE)

        settings = load_settings()
        backup = copy.deepcopy(state["originalAgentModeBackup"])
        cur_existed = "agentMode" in settings
        cur_val = settings.get("agentMode")
        cur_desc = format_agent_mode(cur_existed, cur_val)
        orig_desc = format_agent_mode(bool(backup.get("existed")), backup.get("value"))

        if target_mode == "off":
            rule_existed = _rule_file_present()
            if (
                prev_mode == "off"
                and not backup.get("backedUp")
                and not rule_existed
                and target_lang is None
            ):
                if RULES_DIR.exists():
                    try:
                        RULES_DIR.rmdir()
                    except OSError:
                        pass
                if lang == "zh":
                    print("[turbo-mode] 当前已处于 off 模式（无变更）。")
                    print(f"[turbo-mode] 独立规则文件: 不存在 ({RULES_FILE})")
                    print(f"[turbo-mode] agentMode 保持不变: {cur_desc}")
                else:
                    print("[turbo-mode] Mode is already off (no changes made).")
                    print(f"[turbo-mode] Rule file: not present ({RULES_FILE})")
                    print(f"[turbo-mode] agentMode unchanged: {cur_desc}")
                return 0

            restore_status, wrote_settings, updated_settings = _restore_agent_mode_plan(
                settings, backup
            )
            # Order for off: restore settings.json -> remove rules/AGENTS.md -> clear state.json last.
            if wrote_settings and updated_settings is not None:
                save_settings(updated_settings)
            try:
                rule_removed = sync_rule_file("off", 0)
            except BaseException:
                if wrote_settings:
                    _restore_file_snapshot(SETTINGS_PATH, prev_settings_snap)
                raise

            state["mode"] = "off"
            state["limit"] = 0
            state["originalAgentModeBackup"] = _empty_backup()
            try:
                save_state(state)
            except BaseException:
                _restore_file_snapshot(RULES_FILE, prev_rule_snap)
                if wrote_settings:
                    _restore_file_snapshot(SETTINGS_PATH, prev_settings_snap)
                _restore_file_snapshot(STATE_PATH, prev_state_snap)
                raise

            if target_lang is not None:
                if target_lang == "zh":
                    print(f"[turbo-mode] 显示语言已切换: {prev_lang} -> {target_lang} ({SUPPORTED_LANGS[target_lang]})")
                else:
                    print(f"[turbo-mode] Display language switched: {prev_lang} -> {target_lang} ({SUPPORTED_LANGS[target_lang]})")

            if restore_status == "external_change":
                _print_external_change_warning(lang, cur_desc, orig_desc)

            if lang == "zh":
                print(f"[turbo-mode] 模式已切换: {prev_mode} -> off")
                if rule_removed:
                    print(f"[turbo-mode] 独立规则文件已移除: {RULES_FILE}")
                else:
                    print(f"[turbo-mode] 独立规则文件: 不存在 ({RULES_FILE})")
                if restore_status == "restored":
                    print(f"[turbo-mode] agentMode 已还原为: {orig_desc}")
                elif restore_status == "already_original":
                    print(f"[turbo-mode] agentMode 已是原始值: {orig_desc}")
                elif restore_status == "external_change":
                    print(f"[turbo-mode] agentMode 已保留当前外部值: {cur_desc}")
                elif restore_status == "unchanged_not_modified":
                    print(f"[turbo-mode] agentMode 未被修改，保持为: {cur_desc}")
                else:
                    print(f"[turbo-mode] agentMode 未变更（无备份记录）: {cur_desc}")
            else:
                print(f"[turbo-mode] Mode switched: {prev_mode} -> off")
                if rule_removed:
                    print(f"[turbo-mode] Rule file removed: {RULES_FILE}")
                else:
                    print(f"[turbo-mode] Rule file: not present ({RULES_FILE})")
                if restore_status == "restored":
                    print(f"[turbo-mode] agentMode restored to: {orig_desc}")
                elif restore_status == "already_original":
                    print(f"[turbo-mode] agentMode already matched original: {orig_desc}")
                elif restore_status == "external_change":
                    print(f"[turbo-mode] agentMode preserved external value: {cur_desc}")
                elif restore_status == "unchanged_not_modified":
                    print(f"[turbo-mode] agentMode unchanged (was not modified): {cur_desc}")
                else:
                    print(f"[turbo-mode] agentMode unchanged (no backup recorded): {cur_desc}")
            return 0

        preset = PRESETS[target_mode]
        limit = (
            parsed_limit_override
            if parsed_limit_override is not None
            else int(preset["default_limit"])
        )
        restore_status = "none"
        wrote_settings = False

        if preset["agent_mode"] == "preserve":
            # eco preserves original agentMode; restore only if turbo previously wrote it
            # and no external modification occurred.
            if not backup.get("backedUp"):
                backup = {
                    "backedUp": True,
                    "existed": cur_existed,
                    "value": copy.deepcopy(cur_val) if cur_existed else None,
                    "modifiedAgentMode": False,
                    "lastWrittenAgentMode": None,
                }
                effective_agent_mode = cur_desc
            else:
                restore_status, wrote_settings, updated_settings = _restore_agent_mode_plan(
                    settings, backup
                )
                if restore_status == "external_change":
                    # Preserve user's external edit and update backup to it.
                    old_orig_desc = orig_desc
                    backup = {
                        "backedUp": True,
                        "existed": cur_existed,
                        "value": copy.deepcopy(cur_val) if cur_existed else None,
                        "modifiedAgentMode": False,
                        "lastWrittenAgentMode": None,
                    }
                    orig_desc = old_orig_desc
                    effective_agent_mode = cur_desc
                elif wrote_settings and updated_settings is not None:
                    save_settings(updated_settings)
                    backup["modifiedAgentMode"] = False
                    backup["lastWrittenAgentMode"] = None
                    effective_agent_mode = format_agent_mode(
                        "agentMode" in updated_settings,
                        updated_settings.get("agentMode"),
                    )
                else:
                    if restore_status == "already_original":
                        backup["modifiedAgentMode"] = False
                        backup["lastWrittenAgentMode"] = None
                    effective_agent_mode = cur_desc

            try:
                sync_rule_file(target_mode, limit)
            except BaseException:
                if wrote_settings:
                    _restore_file_snapshot(SETTINGS_PATH, prev_settings_snap)
                raise

            state["mode"] = target_mode
            state["limit"] = limit
            state["originalAgentModeBackup"] = backup
            try:
                save_state(state)
            except BaseException:
                _restore_file_snapshot(RULES_FILE, prev_rule_snap)
                if wrote_settings:
                    _restore_file_snapshot(SETTINGS_PATH, prev_settings_snap)
                _restore_file_snapshot(STATE_PATH, prev_state_snap)
                raise

            if restore_status == "external_change":
                _print_external_change_warning(lang, cur_desc, orig_desc)
        else:
            desired_mode = preset["agent_mode"]
            if not backup.get("backedUp") or not backup.get("modifiedAgentMode"):
                backup = {
                    "backedUp": True,
                    "existed": cur_existed,
                    "value": copy.deepcopy(cur_val) if cur_existed else None,
                    "modifiedAgentMode": False,
                    "lastWrittenAgentMode": None,
                }

            need_settings_write = (not cur_existed) or (not _strict_eq(cur_val, desired_mode))
            if need_settings_write:
                backup["modifiedAgentMode"] = True
                backup["lastWrittenAgentMode"] = desired_mode

            # Order for non-off enable:
            # 1. Persist backup in state.json BEFORE mutating settings.json
            pending_state = copy.deepcopy(state)
            pending_state["originalAgentModeBackup"] = copy.deepcopy(backup)
            save_state(pending_state)

            # 2. Write settings.json if needed
            if need_settings_write:
                updated_settings = copy.deepcopy(settings)
                updated_settings["agentMode"] = desired_mode
                try:
                    save_settings(updated_settings)
                    wrote_settings = True
                except BaseException:
                    _restore_file_snapshot(STATE_PATH, prev_state_snap)
                    raise

            # 3. Write rules/AGENTS.md
            try:
                sync_rule_file(target_mode, limit)
            except BaseException:
                if wrote_settings:
                    _restore_file_snapshot(SETTINGS_PATH, prev_settings_snap)
                _restore_file_snapshot(STATE_PATH, prev_state_snap)
                raise

            # 4. Finalize mode & limit in state.json
            state["mode"] = target_mode
            state["limit"] = limit
            state["originalAgentModeBackup"] = backup
            try:
                save_state(state)
            except BaseException:
                _restore_file_snapshot(RULES_FILE, prev_rule_snap)
                if wrote_settings:
                    _restore_file_snapshot(SETTINGS_PATH, prev_settings_snap)
                _restore_file_snapshot(STATE_PATH, prev_state_snap)
                raise

            effective_agent_mode = format_agent_mode(True, desired_mode)

        label = preset_label(target_mode, lang)
        orig_desc = format_agent_mode(bool(backup.get("existed")), backup.get("value"))

    if target_lang is not None:
        if target_lang == "zh":
            print(f"[turbo-mode] 显示语言已切换: {prev_lang} -> {target_lang} ({SUPPORTED_LANGS[target_lang]})")
        else:
            print(f"[turbo-mode] Display language switched: {prev_lang} -> {target_lang} ({SUPPORTED_LANGS[target_lang]})")

    if target_mode == "nuke":
        print("=" * 72)
        if lang == "zh":
            print(f"[高额度消耗警告] TURBO MODE: NUKE 已激活 (上限 = {limit})")
            print("当前已开启核爆拉满模式，Agent 将主动大规模拆解任务并拉满并行 Subagent / Swarm，")
            print("这会显著加速模型额度与 AI Credits 消耗！请密切关注 /usage 配额。")
        else:
            print(f"[HIGH QUOTA WARNING] TURBO MODE: NUKE ACTIVATED (Limit = {limit})")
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
    limit = _parse_limit(limit_raw)
    if limit is None:
        return 2

    with file_lock():
        state = load_state()
        lang = get_lang(state)
        mode = state["mode"]
        if mode == "off":
            if lang == "zh":
                print(
                    "[turbo-mode] 当前模式为 'off'。请先启用预设（如 `/turbo eco|fast|max|nuke`）再设置 `/turbo limit <N>`。",
                    file=sys.stderr,
                )
            else:
                print(
                    "[turbo-mode] Current mode is 'off'. Please enable a preset first (e.g. `/turbo eco|fast|max|nuke`) before setting `/turbo limit <N>`.",
                    file=sys.stderr,
                )
            return 1

        old_limit = state["limit"]
        prev_rule_snap = _snapshot_file(RULES_FILE)
        # Order: write rules/AGENTS.md BEFORE state.json so readers never see new limit + old rule.
        sync_rule_file(mode, limit)
        state["limit"] = limit
        try:
            save_state(state)
        except BaseException:
            _restore_file_snapshot(RULES_FILE, prev_rule_snap)
            raise

    if lang == "zh":
        print(f"[turbo-mode] 已更新 '{mode}' 模式的并行上限: {old_limit} -> {limit}")
        print(f"[turbo-mode] 独立规则文件已更新: {RULES_FILE}")
    else:
        print(f"[turbo-mode] Parallel subagent limit updated for '{mode}': {old_limit} -> {limit}")
        print(f"[turbo-mode] Independent rule file updated: {RULES_FILE}")
    return 0


def sync_active_rule() -> int:
    """Regenerate or remove rules/AGENTS.md from persisted state.json."""
    with file_lock():
        state = load_state()
        lang = get_lang(state)
        mode = state["mode"]
        limit = state["limit"]
        rule_removed = sync_rule_file(mode, limit)

    if mode == "off":
        if lang == "zh":
            detail = f"已移除 -> {RULES_FILE}" if rule_removed else f"不存在 ({RULES_FILE})"
            print(f"[turbo-mode] 规则已同步 (mode=off): {detail}")
        else:
            detail = f"removed -> {RULES_FILE}" if rule_removed else f"not present ({RULES_FILE})"
            print(f"[turbo-mode] Rule synced (mode=off): {detail}")
    else:
        if lang == "zh":
            print(f"[turbo-mode] 规则已同步 (mode={mode}, limit={limit}): {RULES_FILE}")
        else:
            print(f"[turbo-mode] Rule synced (mode={mode}, limit={limit}): {RULES_FILE}")
    return 0


def show_status() -> int:
    with file_lock():
        state = load_state()
        lang = get_lang(state)
        settings = load_settings()
        rule_active = _rule_file_present()

    mode = state["mode"]
    limit = state["limit"]
    backup = state["originalAgentModeBackup"]

    current_agent_mode = format_agent_mode("agentMode" in settings, settings.get("agentMode"))
    if backup.get("backedUp"):
        orig_agent_mode = format_agent_mode(bool(backup.get("existed")), backup.get("value"))
        if mode == "off":
            orig_agent_mode += (
                "（残留备份；可运行 /turbo off 处理）"
                if lang == "zh"
                else " (pending backup; run /turbo off to resolve)"
            )
    elif mode == "off":
        suffix = "（未修改；当前为 off）" if lang == "zh" else " (not modified; turbo is off)"
        orig_agent_mode = f"{current_agent_mode}{suffix}"
    else:
        orig_agent_mode = "（未记录备份）" if lang == "zh" else "(no backup recorded)"

    label = preset_label(mode, lang)
    if lang == "zh":
        if mode != "off" and not rule_active:
            rule_desc = f"缺失（请运行 turbo_ctl.py sync 恢复） -> {RULES_FILE}"
        elif mode == "off" and rule_active:
            rule_desc = f"残留（请运行 turbo_ctl.py sync 清理） -> {RULES_FILE}"
        elif rule_active:
            rule_desc = f"已激活 -> {RULES_FILE}"
        else:
            rule_desc = "已移除（未激活）"
        print("[turbo-mode] 状态")
        print(f"  - 模式: {mode} ({label})")
        print(f"  - 语言: {lang} ({SUPPORTED_LANGS[lang]})")
        print(f"  - 最大并行 subagent (N): {limit if mode != 'off' else 'N/A (off)'}")
        print(f"  - 当前 agentMode (settings.json, 仅 CLI): {current_agent_mode}")
        print(f"  - 备份的原始 agentMode: {orig_agent_mode}")
        print(f"  - 独立规则文件: {rule_desc}")
        print("  - 原生 agy CLI 并发上限配置: 不支持（通过独立 rules/AGENTS.md + PreInvocation hook 软约束）")
        print(f"  - 状态文件: {STATE_PATH}")
    else:
        if mode != "off" and not rule_active:
            rule_desc = f"MISSING (run turbo_ctl.py sync to restore) -> {RULES_FILE}"
        elif mode == "off" and rule_active:
            rule_desc = f"STALE (run turbo_ctl.py sync to remove) -> {RULES_FILE}"
        elif rule_active:
            rule_desc = f"ACTIVE -> {RULES_FILE}"
        else:
            rule_desc = "REMOVED (inactive)"
        print("[turbo-mode] Status")
        print(f"  - Mode: {mode} ({label})")
        print(f"  - Language: {lang} ({SUPPORTED_LANGS[lang]})")
        print(f"  - Max parallel subagents (N): {limit if mode != 'off' else 'N/A (off)'}")
        print(f"  - Current agentMode (settings.json, CLI only): {current_agent_mode}")
        print(f"  - Backed-up original agentMode: {orig_agent_mode}")
        print(f"  - Independent rule file: {rule_desc}")
        print("  - Native agy CLI subagent limit setting: Not supported (enforced via isolated rules/AGENTS.md + PreInvocation hook)")
        print(f"  - State file: {STATE_PATH}")
    return 0


def _lower_strip(value: str) -> str:
    return value.strip().lower()


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    parser = argparse.ArgumentParser(prog="turbo_ctl.py", description="Antigravity turbo-mode controller")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_set = sub.add_parser("set", help="Switch preset mode")
    p_set.add_argument("mode", type=_lower_strip, choices=list(PRESETS.keys()))

    p_limit = sub.add_parser("limit", help=f"Set max parallel subagent limit N (1..{MAX_LIMIT})")
    p_limit.add_argument("n", help=f"Positive integer N (1..{MAX_LIMIT})")

    p_lang = sub.add_parser("lang", help="Set display language (en or zh)")
    p_lang.add_argument("lang", type=_lower_strip, choices=sorted(LANG_ALIASES.keys()))

    sub.add_parser("status", help="Show current turbo-mode status")
    sub.add_parser("sync", help="Regenerate or remove rules/AGENTS.md from state.json")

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
        if args.cmd == "sync":
            return sync_active_rule()
    except PermissionError as exc:
        lang = _safe_lang()
        if lang == "zh":
            print(
                f"[turbo-mode] 权限错误（{exc}）。可能是终端沙箱拦截了文件访问，"
                "或文件被只读属性/其他进程占用（Windows 文件锁）。若处于沙箱内，请使用 BypassSandbox: true 重试。",
                file=sys.stderr,
            )
        else:
            print(
                f"[turbo-mode] PermissionError ({exc}). This may be caused by terminal sandbox "
                "restrictions, read-only permissions, or a Windows file-sharing lock. "
                "If running inside the terminal sandbox, retry outside it (BypassSandbox: true).",
                file=sys.stderr,
            )
        return 1
    except ConfigError as exc:
        lang = _safe_lang()
        if isinstance(exc.__cause__, PermissionError):
            if lang == "zh":
                print(
                    f"[turbo-mode] 权限错误（{exc}）。若处于沙箱内，请使用 BypassSandbox: true 重试；"
                    "否则请检查文件权限或是否被其他进程占用。",
                    file=sys.stderr,
                )
            else:
                print(
                    f"[turbo-mode] PermissionError ({exc}). If running inside the terminal sandbox, "
                    "retry outside it (BypassSandbox: true); otherwise check file ACLs or locking.",
                    file=sys.stderr,
                )
        else:
            if lang == "zh":
                print(f"[turbo-mode] 配置错误：{exc}（未修改任何文件）。", file=sys.stderr)
            else:
                print(f"[turbo-mode] Configuration error: {exc} (no files were modified).", file=sys.stderr)
        return 1
    except (TimeoutError, OSError) as exc:
        lang = _safe_lang()
        if lang == "zh":
            print(f"[turbo-mode] I/O 错误：{exc}", file=sys.stderr)
        else:
            print(f"[turbo-mode] I/O error: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
