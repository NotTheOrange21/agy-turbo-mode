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
     (Trade-off: per hooks.md, `errorMessage` marks the turn as errored with a
     non-zero exit code in non-interactive `agy -p` mode.)
2. Mid-session live sync:
   On normal turns (`invocationNum == 0`), checks if `mode` or `limit` changed
   since the last turn in this `conversationId` (or if `rules/AGENTS.md` is
   missing while active) and injects a debounced `systemMessage` so changes
   apply immediately.

Always exits 0 with valid PreInvocationHookResult JSON (fail-open).
"""

from __future__ import annotations

import errno
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = SCRIPT_DIR.parent
DEFAULT_LIMITS = {"off": 0, "eco": 4, "fast": 16, "max": 32, "nuke": 128}
VALID_MODES = frozenset(DEFAULT_LIMITS.keys())
MAX_HOOK_STATE_ENTRIES = 200
_READ_ERROR = object()

ALLOWED_MENTION_SCHEMES = frozenset({"file", "customization", "skill"})
PRESET_SUFFIX_PATTERN = r"(?:off|eco|fast|max|nuke|status)"
TURBO_CMD_RE = re.compile(
    rf"^\s*(?:"
    rf"/(?:turbo-mode[:@])?turbo(?:-(?P<sub1>{PRESET_SUFFIX_PATTERN}))?(?:@turbo-mode)?|"
    rf"@\[/?turbo(?:-(?P<sub2>{PRESET_SUFFIX_PATTERN}))?\](?:\((?P<url2>[^)]*)\))?|"
    rf"\[/?turbo(?:-(?P<sub3>{PRESET_SUFFIX_PATTERN}))?\]\((?P<url3>[^)]*)\)"
    rf")(?:\s+(?P<rest>.*))?$",
    re.IGNORECASE | re.DOTALL,
)

# Single-line prose/meta words that indicate the user is asking *about* `/turbo <mode>`
# rather than giving an imperative task after switching modes.
_PROSE_LEAD_WORDS = frozenset(
    {
        "is", "are", "was", "were", "be", "been", "am",
        "can", "could", "will", "would", "should", "may", "might", "must",
        "does", "did", "has", "have", "had",
        "seems", "looks", "feels", "means", "burns", "uses", "consumes",
        "destroys", "ruins", "wastes", "drains", "triggers", "switches",
        "explains", "describes", "shows", "tells", "helps",
        "costs", "makes", "takes", "works", "gives", "keeps", "sets", "breaks",
        "vs", "versus", "or", "and", "not", "than", "like",
        "mode", "preset", "command", "option", "setting", "flag",
        "why", "how", "what", "when", "where", "which", "who", "if", "whether",
        "about", "without", "from", "to", "in", "on", "of", "at", "by", "as",
        "too", "very", "really", "also", "actually", "usually", "always", "never",
        "only", "still", "already",
    }
)
_PROSE_META_PHRASES_RE = re.compile(
    r"^(?:explain|describe|tell\s+me)\s+(?:the\s+difference|what|why|how|whether)\b",
    re.IGNORECASE,
)
_URL_IN_TEXT_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_SENTENCE_QUESTION_RE = re.compile(r"[?？](?:\s|$)")
_PROSE_LEAD_ZH = (
    "是什么", "怎么", "如何", "为什么", "好吗", "吗", "呢", "模式", "预设",
    "命令", "和", "与", "还是", "或者", "太", "很", "会", "能", "可以", "消耗",
    "风险", "警告",
)
_PROSE_LEAD_PUNCT = frozenset(":;,.?!？！，：—–-()[])'\"”’")
_KNOWN_SUBCMDS = VALID_MODES | frozenset({"status", "limit", "lang", "sync"})
_URL_SCHEME_RE = re.compile(r"^([a-z][a-z0-9+.-]*):", re.IGNORECASE)


def _state_path() -> Path:
    raw = os.environ.get("TURBO_STATE_PATH", "").strip()
    return Path(raw).expanduser() if raw else PLUGIN_ROOT / "state.json"


def _rules_file() -> Path:
    raw = os.environ.get("TURBO_RULES_DIR", "").strip()
    rules_dir = Path(raw).expanduser() if raw else PLUGIN_ROOT / "rules"
    return rules_dir / "AGENTS.md"


def _is_transient_win_perm_error(exc: OSError) -> bool:
    if os.name != "nt":
        return False
    winerror = getattr(exc, "winerror", None)
    return winerror in (5, 32) or exc.errno == errno.EACCES


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Unsupported JSON constant: {token}")


def emit(payload: dict[str, Any]) -> int:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8", errors="replace")
    buf = getattr(sys.stdout, "buffer", None)
    if buf is not None:
        buf.write(data)
        buf.flush()
    else:
        sys.stdout.write(json.dumps(payload, ensure_ascii=True))
        sys.stdout.flush()
    return 0


def _read_json_obj(path: Path) -> Any:
    """Return dict if valid JSON object, None if missing/empty, _READ_ERROR on error/corrupt."""
    raw_bytes: bytes | None = None
    for attempt in range(6):
        try:
            raw_bytes = path.read_bytes()
            break
        except FileNotFoundError:
            return None
        except PermissionError as exc:
            if _is_transient_win_perm_error(exc) and attempt < 5:
                time.sleep(0.015 * (2 ** attempt))
                continue
            return _READ_ERROR
        except OSError:
            return _READ_ERROR
    if raw_bytes is None:
        return _READ_ERROR

    try:
        raw = raw_bytes.decode("utf-8-sig").strip()
    except UnicodeDecodeError:
        return _READ_ERROR

    if not raw:
        return None

    try:
        parsed = json.loads(raw, parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, ValueError):
        return _READ_ERROR

    if not isinstance(parsed, dict):
        return _READ_ERROR
    return parsed


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    target = path.resolve() if path.is_symlink() else path
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=str(target.parent),
            prefix=f".{target.name.lstrip('.')}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_name = tmp.name
            tmp.write(json.dumps(data, ensure_ascii=False, allow_nan=False))
            tmp.flush()
            os.fsync(tmp.fileno())
        for attempt in range(4):
            try:
                os.replace(tmp_name, target)
                tmp_name = None
                break
            except PermissionError as exc:
                if os.name == "nt" and getattr(exc, "winerror", None) in (5, 32) and attempt < 3:
                    time.sleep(0.02 * (2 ** attempt))
                    continue
                raise
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def _strip_outer_tag_blocks(text: str, tag: str, require_nl_for_trailing: bool = False) -> str:
    """Strip leading/trailing <tag>...</tag> blocks in O(N) without regex backtracking."""
    open_tag = f"<{tag.lower()}>"
    close_tag = f"</{tag.lower()}>"
    cur = text.strip()

    while True:
        lower = cur.lower()
        if lower.startswith(open_tag):
            end = lower.find(close_tag, len(open_tag))
            if end != -1:
                cur = cur[end + len(close_tag):].strip()
                continue
        if lower.endswith(close_tag):
            close_pos = len(cur) - len(close_tag)
            start = lower.rfind(open_tag, 0, close_pos)
            if start != -1:
                # Ensure no stray closing tag sits inside the matched span.
                inner_close = lower.find(close_tag, start + len(open_tag), close_pos)
                if inner_close == -1:
                    if not require_nl_for_trailing or start == 0 or cur[:start].rstrip(" \t").endswith("\n"):
                        cur = cur[:start].strip()
                        continue
        break
    return cur


def _unwrap_user_request(text: str) -> str:
    lower = text.lower()
    open_tag = "<user_request>"
    close_tag = "</user_request>"
    if lower.startswith(open_tag) and lower.endswith(close_tag):
        close_pos = len(text) - len(close_tag)
        if lower.find(close_tag, len(open_tag), close_pos) != -1:
            return text
        return text[len(open_tag):close_pos].strip()
    return text


def _is_allowed_link_url(url: str) -> bool:
    stripped = url.strip()
    if stripped.startswith("//"):
        return False
    m = _URL_SCHEME_RE.match(stripped)
    if not m:
        return True
    return m.group(1).lower() in ALLOWED_MENTION_SCHEMES


def extract_turbo_args(last_user_input: str) -> tuple[str, str, bool] | None:
    """Return (subcmd, rest, from_bare_link) if input invokes /turbo, else None."""
    cleaned = last_user_input.strip()
    for _ in range(3):
        prev = cleaned
        cleaned = _strip_outer_tag_blocks(cleaned, "ADDITIONAL_METADATA", require_nl_for_trailing=True)
        cleaned = _strip_outer_tag_blocks(cleaned, "SKILL", require_nl_for_trailing=True)
        unwrapped = _unwrap_user_request(cleaned)
        if unwrapped != cleaned:
            cleaned = unwrapped
            cleaned = _strip_outer_tag_blocks(cleaned, "ADDITIONAL_METADATA", require_nl_for_trailing=True)
            cleaned = _strip_outer_tag_blocks(cleaned, "SKILL", require_nl_for_trailing=True)
        if cleaned == prev:
            break

    match = TURBO_CMD_RE.match(cleaned)
    if not match:
        return None

    url2 = match.group("url2")
    if url2 is not None and not _is_allowed_link_url(url2):
        return None
    url3 = match.group("url3")
    if url3 is not None and not _is_allowed_link_url(url3):
        return None

    subcmd = (match.group("sub1") or match.group("sub2") or match.group("sub3") or "").lower()
    rest = (match.group("rest") or "").strip()
    return subcmd, rest, (url3 is not None)


def _looks_like_prose(trailing: str) -> bool:
    t = trailing.strip()
    if not t:
        return False
    if t[0] in _PROSE_LEAD_PUNCT:
        return True
    without_urls = _URL_IN_TEXT_RE.sub("", t)
    if _SENTENCE_QUESTION_RE.search(without_urls):
        return True
    if _PROSE_META_PHRASES_RE.match(t):
        return True
    first = t.split(None, 1)[0].strip(".,:;!?()[]{}\"'“”‘’").lower()
    if first in _PROSE_LEAD_WORDS:
        return True
    for zh_word in _PROSE_LEAD_ZH:
        if t.startswith(zh_word):
            return True
    return False


def _fenced_block(text: str, lang_tag: str = "text") -> str:
    longest = 0
    cur = 0
    for ch in text:
        if ch == "`":
            cur += 1
            if cur > longest:
                longest = cur
        else:
            cur = 0
    fence = "`" * max(3, longest + 1)
    return f"{fence}{lang_tag}\n{text}\n{fence}"


def _is_cli_surface(artifact_dir: str, transcript_path: str) -> bool:
    for raw in (artifact_dir, transcript_path):
        if not raw:
            continue
        parts = {p.lower() for p in re.split(r"[/\\]+", raw) if p}
        if "antigravity-cli" in parts:
            return True
    return False


def _hook_state_path(artifact_dir: str) -> Path:
    if artifact_dir:
        return Path(artifact_dir) / "scratch" / ".turbo_hook_state.json"
    plugin_data = os.environ.get("PLUGIN_DATA", "").strip()
    if plugin_data:
        return Path(plugin_data) / ".hook_state.json"
    return PLUGIN_ROOT / ".hook_state.json"


def _prune_hook_states(data: dict[str, Any], max_entries: int = MAX_HOOK_STATE_ENTRIES) -> dict[str, Any]:
    if len(data) <= max_entries:
        return data
    keys = list(data.keys())[-max_entries:]
    return {k: data[k] for k in keys}


def _read_state_snapshot() -> tuple[str, int] | None:
    """Return (mode, limit) or None if state.json is corrupt/unreadable."""
    raw = _read_json_obj(_state_path())
    if raw is _READ_ERROR:
        return None
    if raw is None:
        return "off", 0
    raw_mode = raw.get("mode")
    mode = raw_mode if isinstance(raw_mode, str) and raw_mode in VALID_MODES else "off"
    raw_limit = raw.get("limit")
    if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or raw_limit < 0:
        limit = 0
    else:
        limit = raw_limit
    if mode == "off":
        limit = 0
    elif limit <= 0:
        limit = DEFAULT_LIMITS[mode]
    return mode, limit


def _load_turbo_ctl() -> Any:
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    import turbo_ctl  # noqa: E402
    return turbo_ctl


def _usage_text(lang: str) -> str:
    if lang == "zh":
        return (
            "无效的 `/turbo` 参数。用法:\n"
            "  /turbo <off|eco|fast|max|nuke>\n"
            "  /turbo-<off|eco|fast|max|nuke|status>\n"
            "  /turbo limit <N>\n"
            "  /turbo lang <en|zh>\n"
            "  /turbo sync\n"
            "  /turbo status"
        )
    return (
        "Invalid `/turbo` arguments. Usage:\n"
        "  /turbo <off|eco|fast|max|nuke>\n"
        "  /turbo-<off|eco|fast|max|nuke|status>\n"
        "  /turbo limit <N>\n"
        "  /turbo lang <en|zh>\n"
        "  /turbo sync\n"
        "  /turbo status"
    )


def _format_nuke_md(lang: str, limit: int, plain_output: str) -> str:
    block = _fenced_block(plain_output)
    if lang == "zh":
        return (
            f"> **⚠️ 高额度消耗警告 — `NUKE` 模式已激活 (`N = {limit}`)**\n"
            "> 当前已开启核爆拉满模式，Agent 将主动大规模拆解任务并拉满并行 Subagent / Swarm，请密切关注 `/usage` 配额。\n\n"
            f"{block}"
        )
    return (
        f"> **⚠️ HIGH QUOTA WARNING — `NUKE` Mode Activated (`N = {limit}`)**\n"
        "> Full-throttle parallelism is active. The agent will aggressively decompose tasks and fan out parallel subagents / `/swarm` workers. Monitor `/usage` closely.\n\n"
        f"{block}"
    )


def run_turbo_command(
    subcmd: str,
    rest: str,
    from_bare_link: bool = False,
) -> tuple[bool, bool, str, str] | None:
    """Execute a parsed /turbo command.

    Returns None if the message looks like prose/meta commentary rather than a
    command invocation (so it passes untouched to the LLM).
    Otherwise returns (should_terminate, succeeded, plain_output, md_output).
    """
    import contextlib
    import io

    # Detect explicit newline separator between command header and trailing task prompt.
    lines = rest.split("\n", 1)
    first_line = lines[0].strip()
    extra_lines = lines[1].strip() if len(lines) > 1 else ""
    line_tokens = [t for t in first_line.split() if t]

    if subcmd:
        tokens = [subcmd] + line_tokens
    else:
        tokens = line_tokens

    # For bare markdown links (e.g. `[turbo](README.md) describes the plugin`),
    # only intercept when the link target text + args form a clear command.
    if from_bare_link:
        if not subcmd and line_tokens:
            if line_tokens[0].lower() not in _KNOWN_SUBCMDS:
                return None
        elif subcmd and line_tokens:
            lt0 = line_tokens[0].lower()
            if subcmd == "status" or lt0 not in ("limit", "lang"):
                return None

    has_trailing_prompt = bool(extra_lines)
    cmd_tokens = list(tokens)

    # Check single-line trailing text when there is no newline separator.
    if not has_trailing_prompt and tokens:
        t0 = tokens[0].lower()
        if subcmd and subcmd == "status" and len(tokens) > 1:
            if _looks_like_prose(" ".join(tokens[1:])):
                return None
            # Conflict like `/turbo-status fast` or `/turbo-status limit 8`
            cmd_tokens = ["__invalid__"]
        elif subcmd in VALID_MODES and len(tokens) >= 2:
            t1 = tokens[1].lower()
            if t1 == "limit":
                if len(tokens) == 3 and subcmd != "off":
                    cmd_tokens = [subcmd, "limit", tokens[2]]
                elif len(tokens) > 3 and subcmd != "off":
                    if _looks_like_prose(" ".join(tokens[3:])):
                        return None
                    cmd_tokens = [subcmd, "limit", tokens[2]]
                    has_trailing_prompt = True
                else:
                    cmd_tokens = ["__invalid__"]
            elif t1 == "lang":
                if len(tokens) == 3:
                    cmd_tokens = [subcmd, "lang", tokens[2]]
                elif len(tokens) > 3:
                    if _looks_like_prose(" ".join(tokens[3:])):
                        return None
                    cmd_tokens = [subcmd, "lang", tokens[2]]
                    has_trailing_prompt = True
                else:
                    cmd_tokens = ["__invalid__"]
            elif t1 in VALID_MODES or t1 == "status":
                cmd_tokens = ["__invalid__"]
            else:
                if _looks_like_prose(" ".join(tokens[1:])):
                    return None
                cmd_tokens = [subcmd]
                has_trailing_prompt = True
        elif not subcmd:
            if t0 in VALID_MODES or t0 in ("status", "sync"):
                if len(tokens) > 1:
                    if _looks_like_prose(" ".join(tokens[1:])):
                        return None
                    cmd_tokens = [t0]
                    has_trailing_prompt = True
            elif t0 in ("limit", "lang"):
                if len(tokens) > 2:
                    if _looks_like_prose(" ".join(tokens[2:])):
                        return None
                    cmd_tokens = [t0, tokens[1]]
                    has_trailing_prompt = True
            elif _looks_like_prose(" ".join(tokens)):
                return None
    elif has_trailing_prompt and subcmd in VALID_MODES and len(line_tokens) >= 1:
        # e.g. `/turbo-eco limit 8\nrefactor module`
        t1 = line_tokens[0].lower()
        if t1 in ("limit", "lang"):
            if len(line_tokens) == 2:
                cmd_tokens = [subcmd, t1, line_tokens[1]]
            else:
                cmd_tokens = ["__invalid__"]
                has_trailing_prompt = False
        elif t1 in VALID_MODES or t1 == "status":
            cmd_tokens = ["__invalid__"]
            has_trailing_prompt = False
        else:
            cmd_tokens = [subcmd]
    elif has_trailing_prompt and not subcmd and line_tokens:
        t0 = line_tokens[0].lower()
        if t0 in VALID_MODES or t0 in ("status", "sync"):
            if len(line_tokens) == 1:
                cmd_tokens = [t0]
            elif _looks_like_prose(" ".join(line_tokens[1:])):
                return None
            else:
                cmd_tokens = [t0]
        elif t0 in ("limit", "lang"):
            if len(line_tokens) == 2:
                cmd_tokens = [t0, line_tokens[1]]
            elif len(line_tokens) == 1:
                cmd_tokens = ["__invalid__"]
                has_trailing_prompt = False
            elif _looks_like_prose(" ".join(line_tokens[2:])):
                return None
            else:
                cmd_tokens = [t0, line_tokens[1]]
        elif t0 not in _KNOWN_SUBCMDS:
            return None

    lang = "en"
    nuke_limit = 128
    switched_nuke = False
    rc = 1
    buf = io.StringIO()
    turbo_ctl: Any = None

    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            turbo_ctl = _load_turbo_ctl()
            nuke_limit = int(turbo_ctl.PRESETS["nuke"]["default_limit"])
            try:
                lang = turbo_ctl.get_lang()
            except Exception:
                lang = turbo_ctl.parse_lang(os.environ.get("TURBO_LANG", "")) or "en"

            if not cmd_tokens or cmd_tokens[0].lower() == "status":
                rc = turbo_ctl.show_status()
            elif cmd_tokens[0].lower() == "sync":
                rc = turbo_ctl.sync_active_rule()
            elif (
                len(cmd_tokens) == 3
                and cmd_tokens[0].lower() in VALID_MODES
                and cmd_tokens[1].lower() == "limit"
            ):
                mode_arg = cmd_tokens[0].lower()
                rc = turbo_ctl.apply_mode(mode_arg, limit_override=cmd_tokens[2])
                if rc == 0 and mode_arg == "nuke":
                    switched_nuke = True
                    try:
                        nuke_limit = int(turbo_ctl.load_state()["limit"])
                    except Exception:
                        pass
            elif (
                len(cmd_tokens) == 3
                and cmd_tokens[0].lower() in VALID_MODES
                and cmd_tokens[1].lower() == "lang"
            ):
                mode_arg = cmd_tokens[0].lower()
                rc = turbo_ctl.apply_mode(mode_arg, lang_override=cmd_tokens[2])
                if rc == 0:
                    try:
                        lang = turbo_ctl.get_lang()
                    except Exception:
                        pass
                    switched_nuke = mode_arg == "nuke"
            elif cmd_tokens[0].lower() in VALID_MODES:
                mode_arg = cmd_tokens[0].lower()
                rc = turbo_ctl.apply_mode(mode_arg)
                switched_nuke = rc == 0 and mode_arg == "nuke"
            elif cmd_tokens[0].lower() == "limit" and len(cmd_tokens) >= 2:
                rc = turbo_ctl.apply_limit(cmd_tokens[1])
            elif cmd_tokens[0].lower() == "lang" and len(cmd_tokens) >= 2:
                rc = turbo_ctl.apply_lang(cmd_tokens[1])
                if rc == 0:
                    try:
                        lang = turbo_ctl.get_lang()
                    except Exception:
                        pass
            else:
                print(_usage_text(lang))
                rc = 2
        except Exception as exc:
            if turbo_ctl is not None and isinstance(exc, turbo_ctl.ConfigError):
                if lang == "zh":
                    print(f"[turbo-mode] 配置错误：{exc}（未修改任何文件）。")
                else:
                    print(f"[turbo-mode] Configuration error: {exc} (no files were modified).")
            else:
                print(f"[turbo-mode] Error executing command: {exc}")
            rc = 1

    plain_output = buf.getvalue().strip() or "[turbo-mode] Done."
    if switched_nuke:
        md_output = _format_nuke_md(lang, nuke_limit, plain_output)
    else:
        md_output = _fenced_block(plain_output)
    return (not has_trailing_prompt), (rc == 0), plain_output, md_output


def _build_active_rule_text(mode: str, limit: int) -> str | None:
    """Read rules/AGENTS.md safely; return None on transient/corrupt read error."""
    rules_file = _rules_file()
    if not rules_file.exists():
        # Rule file missing (e.g. post-upgrade): render fallback directive without crashing.
        try:
            turbo_ctl = _load_turbo_ctl()
            return turbo_ctl.render_rule_markdown(mode, limit).strip()
        except Exception:
            return f"Active Turbo Mode: `{mode}` | Max parallel subagents (N): `{limit}`."
    raw_bytes: bytes | None = None
    for attempt in range(6):
        try:
            raw_bytes = rules_file.read_bytes()
            break
        except FileNotFoundError:
            return f"Active Turbo Mode: `{mode}` | Max parallel subagents (N): `{limit}`."
        except PermissionError as exc:
            if _is_transient_win_perm_error(exc) and attempt < 5:
                time.sleep(0.015 * (2 ** attempt))
                continue
            return None
        except OSError:
            return None
    if raw_bytes is None:
        return None
    try:
        text = raw_bytes.decode("utf-8-sig").strip()
    except UnicodeDecodeError:
        return None
    if not text:
        return f"Active Turbo Mode: `{mode}` | Max parallel subagents (N): `{limit}`."
    return text


def _build_sync_message(mode: str, limit: int) -> str | None:
    if mode == "off":
        return (
            "[turbo-mode update] Turbo Mode has been switched to OFF. "
            "Discontinue any prior Turbo Mode parallel subagent directives and follow standard rules."
        )
    rule_text = _build_active_rule_text(mode, limit)
    if rule_text is None:
        return None
    return f"[turbo-mode mid-session update]\n\n{rule_text}"


def main() -> int:
    try:
        buf = getattr(sys.stdin, "buffer", None)
        if buf is not None:
            raw_stdin = buf.read().decode("utf-8-sig", errors="replace").strip()
        else:
            raw_stdin = sys.stdin.read().strip()
        if not raw_stdin:
            return emit({})
        hook_input = json.loads(raw_stdin, parse_constant=_reject_json_constant)
        if not isinstance(hook_input, dict):
            return emit({})
    except Exception:
        return emit({})

    # Fast-exit on follow-up model invocations in the same user turn (stdlib only).
    inv = hook_input.get("invocationNum", 0)
    if isinstance(inv, bool) or not isinstance(inv, int) or inv != 0:
        return emit({})

    raw_artifact = hook_input.get("artifactDirectoryPath")
    artifact_dir = raw_artifact.strip() if isinstance(raw_artifact, str) else ""
    raw_transcript = hook_input.get("transcriptPath")
    transcript_path = raw_transcript.strip() if isinstance(raw_transcript, str) else ""
    raw_conv = hook_input.get("conversationId")
    has_conv_id = isinstance(raw_conv, str) and bool(raw_conv.strip())
    conv_id = raw_conv.strip() if has_conv_id else "default"
    raw_user = hook_input.get("lastUserInput")
    last_user_input = raw_user if isinstance(raw_user, str) else ""

    is_cli = _is_cli_surface(artifact_dir, transcript_path)
    parsed_cmd = extract_turbo_args(last_user_input) if last_user_input else None

    combined_md: str | None = None
    combined_plain: str | None = None
    combined_switched = False
    before_state: tuple[str, int] | None = None

    # 1. Intercept `/turbo ...` or `/turbo-<preset>` directly without invoking the LLM.
    if parsed_cmd is not None:
        before_state = _read_state_snapshot()
        cmd_result = run_turbo_command(parsed_cmd[0], parsed_cmd[1], parsed_cmd[2])
        if cmd_result is not None:
            should_terminate, succeeded, plain_output, md_output = cmd_result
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
            # Combined command + task prompt: preserve output / NUKE warning and sync immediately.
            combined_md = md_output
            combined_plain = plain_output
            after_state = _read_state_snapshot()
            combined_switched = succeeded and (
                after_state is not None and after_state != before_state
            )

    # Without artifactDirectoryPath, conversationId, or a combined /turbo command,
    # avoid polluting fallback .hook_state.json.
    if not artifact_dir and not has_conv_id and combined_md is None:
        return emit({})

    # 2. Normal turn (or combined `/turbo <mode> <prompt>`): sync state changes if needed.
    cur_state = _read_state_snapshot()
    if cur_state is None:
        # state.json is corrupt or unreadable: never assume "off" or mutate hook state.
        if combined_md is not None:
            return emit(
                {
                    "injectSteps": [
                        {
                            "systemMessage": {
                                "systemMessage": combined_plain if (is_cli and combined_plain) else "",
                                "metadata": {"user_markdown": combined_md},
                            }
                        }
                    ],
                    "terminationBehavior": "",
                }
            )
        return emit({})

    mode, limit = cur_state
    current = {"mode": mode, "limit": limit}
    hook_state_path = _hook_state_path(artifact_dir)

    raw_all = _read_json_obj(hook_state_path)
    hook_state_unreadable = raw_all is _READ_ERROR
    all_hook_states = dict(raw_all) if isinstance(raw_all, dict) else {}
    prev = all_hook_states.get(conv_id)

    missing_rule = mode != "off" and not _rules_file().exists()
    state_changed = isinstance(prev, dict) and (
        prev.get("mode") != mode or prev.get("limit") != limit
    )

    if combined_md is not None:
        sync_msg = ""
        if combined_switched or state_changed or missing_rule:
            built = _build_sync_message(mode, limit)
            if built is not None:
                sync_msg = built
        if is_cli and combined_plain:
            sync_msg = f"{combined_plain}\n\n{sync_msg}".strip()
        if not hook_state_unreadable:
            all_hook_states.pop(conv_id, None)
            all_hook_states[conv_id] = current
            all_hook_states = _prune_hook_states(all_hook_states)
            try:
                _write_json_atomic(hook_state_path, all_hook_states)
            except OSError:
                pass
        sys_step: dict[str, Any] = {
            "systemMessage": sync_msg,
            "metadata": {"user_markdown": combined_md},
        }
        return emit(
            {
                "injectSteps": [{"systemMessage": sys_step}],
                "terminationBehavior": "",
            }
        )

    if hook_state_unreadable:
        # Never overwrite an unreadable/corrupt hook state file (especially shared PLUGIN_DATA).
        return emit({})

    # First turn seen in this conversation: record baseline; only inject if rule file is missing.
    if not isinstance(prev, dict):
        sync_msg = _build_sync_message(mode, limit) if missing_rule else ""
        if missing_rule and sync_msg is None:
            return emit({})
        all_hook_states.pop(conv_id, None)
        all_hook_states[conv_id] = current
        all_hook_states = _prune_hook_states(all_hook_states)
        try:
            _write_json_atomic(hook_state_path, all_hook_states)
        except OSError:
            pass
        if sync_msg:
            return emit(
                {
                    "injectSteps": [{"systemMessage": {"systemMessage": sync_msg}}],
                    "terminationBehavior": "",
                }
            )
        return emit({})

    if not state_changed and not missing_rule:
        return emit({})

    msg = _build_sync_message(mode, limit)
    if msg is None:
        # Transient/corrupt read on rules/AGENTS.md: don't advance debounce state.
        return emit({})

    all_hook_states.pop(conv_id, None)
    all_hook_states[conv_id] = current
    all_hook_states = _prune_hook_states(all_hook_states)
    persisted = True
    try:
        _write_json_atomic(hook_state_path, all_hook_states)
    except OSError:
        persisted = False

    if not persisted:
        msg += "\n\n(Note: failed to persist hook sync state; this notice may repeat.)"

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
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        try:
            emit({})
        except Exception:
            pass
        raise SystemExit(0)
