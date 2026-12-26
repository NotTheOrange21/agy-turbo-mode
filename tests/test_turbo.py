#!/usr/bin/env python3
"""Zero-dependency unittest suite for agy-turbo-mode.

Every test isolates runtime files inside a TemporaryDirectory via
TURBO_STATE_PATH, TURBO_RULES_DIR, TURBO_SETTINGS_PATH, and PLUGIN_DATA so
the user's real ~/.gemini directory and repository root are never touched.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
CTL_SCRIPT = SCRIPTS_DIR / "turbo_ctl.py"
HOOK_SCRIPT = SCRIPTS_DIR / "turbo_hook.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import turbo_ctl  # noqa: E402
import turbo_hook  # noqa: E402


def _make_isolated_env(
    root: Path,
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    env = os.environ.copy()
    env["TURBO_STATE_PATH"] = str(root / "state.json")
    env["TURBO_RULES_DIR"] = str(root / "rules")
    env["TURBO_SETTINGS_PATH"] = str(root / "settings.json")
    env["PLUGIN_DATA"] = str(root / "plugin_data")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("TURBO_LANG", None)
    if extra:
        env.update(extra)
    return env


class IsolatedTurboTestCase(unittest.TestCase):
    """Base test case providing an isolated temp directory and helper methods."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="agy-turbo-test-")
        self.root = Path(self._tmpdir.name)
        self.state_path = self.root / "state.json"
        self.rules_dir = self.root / "rules"
        self.rules_file = self.rules_dir / "AGENTS.md"
        self.settings_path = self.root / "settings.json"
        self.plugin_data = self.root / "plugin_data"
        self.desktop_artifact = self.root / "antigravity" / "brain" / "conv-1"
        self.cli_artifact = self.root / "antigravity-cli" / "brain" / "conv-1"

        self._env_patch = mock.patch.dict(
            os.environ,
            {
                "TURBO_STATE_PATH": str(self.state_path),
                "TURBO_RULES_DIR": str(self.rules_dir),
                "TURBO_SETTINGS_PATH": str(self.settings_path),
                "PLUGIN_DATA": str(self.plugin_data),
            },
            clear=False,
        )
        self._env_patch.start()
        self._orig_turbo_lang = os.environ.pop("TURBO_LANG", None)

        self._ctl_patches = [
            mock.patch.object(turbo_ctl, "STATE_PATH", self.state_path),
            mock.patch.object(turbo_ctl, "RULES_DIR", self.rules_dir),
            mock.patch.object(turbo_ctl, "RULES_FILE", self.rules_file),
            mock.patch.object(turbo_ctl, "SETTINGS_PATH", self.settings_path),
            mock.patch.object(turbo_ctl, "_SETTINGS_PATH_ERROR", None),
        ]
        for patcher in self._ctl_patches:
            patcher.start()

    def tearDown(self) -> None:
        for patcher in reversed(self._ctl_patches):
            patcher.stop()
        if self._orig_turbo_lang is not None:
            os.environ["TURBO_LANG"] = self._orig_turbo_lang
        else:
            os.environ.pop("TURBO_LANG", None)
        self._env_patch.stop()
        self._tmpdir.cleanup()

    def run_ctl_cli(
        self,
        *args: str,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", str(CTL_SCRIPT), *args],
            env=_make_isolated_env(self.root, extra_env),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
        )

    def run_ctl_inproc(
        self,
        argv: list[str],
    ) -> tuple[int, str, str]:
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            rc = turbo_ctl.main(argv)
        return rc, out_buf.getvalue(), err_buf.getvalue()

    def run_hook(
        self,
        payload: dict[str, Any] | str,
        extra_env: dict[str, str] | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        proc = subprocess.run(
            [sys.executable, "-B", str(HOOK_SCRIPT)],
            input=raw,
            env=_make_isolated_env(self.root, extra_env),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, f"Hook exited non-zero: stderr={proc.stderr!r}")
        parsed = json.loads(proc.stdout)
        self.assertIsInstance(parsed, dict)
        return proc, parsed

    def read_json(self, path: Path) -> dict[str, Any]:
        return json.loads(path.read_text(encoding="utf-8"))

    def write_json(self, path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


class TestTurboCtl(IsolatedTurboTestCase):
    def test_all_presets_default_limits_and_agent_mode(self) -> None:
        self.write_json(self.settings_path, {"agentMode": "plan", "theme": "dark"})

        expected = [
            ("eco", 4, "plan"),
            ("fast", 16, "auto"),
            ("max", 32, "auto"),
            ("nuke", 128, "auto"),
        ]
        for mode, limit, expected_agent_mode in expected:
            with self.subTest(mode=mode):
                proc = self.run_ctl_cli("set", mode)
                self.assertEqual(proc.returncode, 0, proc.stderr)

                state = self.read_json(self.state_path)
                self.assertEqual(state["mode"], mode)
                self.assertEqual(state["limit"], limit)

                settings = self.read_json(self.settings_path)
                self.assertEqual(settings["agentMode"], expected_agent_mode)
                self.assertEqual(settings["theme"], "dark")

                self.assertTrue(self.rules_file.is_file())
                rule_text = self.rules_file.read_text(encoding="utf-8")
                self.assertIn(f"**Active Mode**: `{mode}`", rule_text)
                self.assertIn(f"**Max Parallel Subagents (`N`)**: `{limit}`", rule_text)

                if mode == "nuke":
                    self.assertIn("HIGH QUOTA WARNING", proc.stdout)

        proc = self.run_ctl_cli("set", "off")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        state = self.read_json(self.state_path)
        self.assertEqual(state["mode"], "off")
        self.assertEqual(state["limit"], 0)
        self.assertFalse(state["originalAgentModeBackup"]["backedUp"])
        self.assertFalse(self.rules_file.exists())
        self.assertFalse(self.rules_dir.exists())

        settings = self.read_json(self.settings_path)
        self.assertEqual(settings["agentMode"], "plan")
        self.assertEqual(settings["theme"], "dark")

    def test_off_idempotent_when_already_off(self) -> None:
        proc = self.run_ctl_cli("set", "off")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("already off", proc.stdout)
        self.assertFalse(self.state_path.exists())
        self.assertFalse(self.settings_path.exists())

    def test_mode_case_insensitive_and_whitespace(self) -> None:
        rc, out, err = self.run_ctl_inproc(["set", "  FAST  "])
        self.assertEqual(rc, 0, err)
        self.assertIn("fast", out)
        self.assertEqual(self.read_json(self.state_path)["mode"], "fast")

    def test_custom_limit_valid_and_boundary_values(self) -> None:
        self.assertEqual(self.run_ctl_cli("set", "eco").returncode, 0)

        for raw, expected in [("1", 1), ("007", 7), ("64", 64), ("1024", 1024)]:
            with self.subTest(limit=raw):
                proc = self.run_ctl_cli("limit", raw)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                state = self.read_json(self.state_path)
                self.assertEqual(state["mode"], "eco")
                self.assertEqual(state["limit"], expected)
                self.assertIn(
                    f"`{expected}`",
                    self.rules_file.read_text(encoding="utf-8"),
                )

    def test_custom_limit_invalid_values(self) -> None:
        self.assertEqual(self.run_ctl_cli("set", "fast").returncode, 0)

        for bad in ["0", "000", "-5", "1025", "99999999999999", "abc", "3.5", ""]:
            with self.subTest(bad=bad):
                proc = self.run_ctl_cli("limit", bad)
                self.assertEqual(proc.returncode, 2, f"Expected exit 2 for {bad!r}, got {proc.returncode}")
                self.assertEqual(self.read_json(self.state_path)["limit"], 16)

        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf):
            self.assertIsNone(turbo_ctl._parse_limit(True))
            self.assertIsNone(turbo_ctl._parse_limit(0))
            self.assertIsNone(turbo_ctl._parse_limit(turbo_ctl.MAX_LIMIT + 1))

    def test_limit_while_off_fails_closed(self) -> None:
        proc = self.run_ctl_cli("limit", "8")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("off", proc.stderr.lower())
        self.assertFalse(self.rules_file.exists())
        self.assertFalse(self.state_path.exists())

    def test_apply_mode_off_rejects_limit_override(self) -> None:
        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf):
            rc = turbo_ctl.apply_mode("off", limit_override=8)
        self.assertEqual(rc, 2)
        self.assertIn("off", err_buf.getvalue().lower())

    def test_apply_mode_with_limit_and_lang_override(self) -> None:
        out_buf = io.StringIO()
        with contextlib.redirect_stdout(out_buf):
            rc = turbo_ctl.apply_mode("nuke", limit_override="64", lang_override="zh")
        self.assertEqual(rc, 0)
        self.assertIn("高额度消耗警告", out_buf.getvalue())
        state = self.read_json(self.state_path)
        self.assertEqual(state["mode"], "nuke")
        self.assertEqual(state["limit"], 64)
        self.assertEqual(state["lang"], "zh")

    def test_lossless_backup_restore_when_key_absent(self) -> None:
        self.write_json(self.settings_path, {"otherKey": [1, 2, 3]})

        self.assertEqual(self.run_ctl_cli("set", "fast").returncode, 0)
        state = self.read_json(self.state_path)
        self.assertTrue(state["originalAgentModeBackup"]["backedUp"])
        self.assertFalse(state["originalAgentModeBackup"]["existed"])
        self.assertTrue(state["originalAgentModeBackup"]["modifiedAgentMode"])
        self.assertEqual(self.read_json(self.settings_path)["agentMode"], "auto")

        self.assertEqual(self.run_ctl_cli("set", "off").returncode, 0)
        settings = self.read_json(self.settings_path)
        self.assertNotIn("agentMode", settings)
        self.assertEqual(settings["otherKey"], [1, 2, 3])

    def test_lossless_backup_restore_preserves_empty_string_and_already_auto(self) -> None:
        # Case 1: empty string agentMode
        self.write_json(self.settings_path, {"agentMode": ""})
        self.assertEqual(self.run_ctl_cli("set", "max").returncode, 0)
        self.assertEqual(self.read_json(self.settings_path)["agentMode"], "auto")
        self.assertEqual(self.run_ctl_cli("set", "off").returncode, 0)
        settings = self.read_json(self.settings_path)
        self.assertIn("agentMode", settings)
        self.assertEqual(settings["agentMode"], "")

        # Case 2: already "auto" -> modifiedAgentMode is False, off keeps "auto"
        self.write_json(self.settings_path, {"agentMode": "auto"})
        self.assertEqual(self.run_ctl_cli("set", "fast").returncode, 0)
        backup = self.read_json(self.state_path)["originalAgentModeBackup"]
        self.assertFalse(backup["modifiedAgentMode"])
        self.assertEqual(self.run_ctl_cli("set", "off").returncode, 0)
        self.assertEqual(self.read_json(self.settings_path)["agentMode"], "auto")

    def test_eco_restores_turbo_written_agent_mode(self) -> None:
        self.write_json(self.settings_path, {"agentMode": "default"})
        self.assertEqual(self.run_ctl_cli("set", "fast").returncode, 0)
        self.assertEqual(self.read_json(self.settings_path)["agentMode"], "auto")

        self.assertEqual(self.run_ctl_cli("set", "eco").returncode, 0)
        self.assertEqual(self.read_json(self.settings_path)["agentMode"], "default")
        backup = self.read_json(self.state_path)["originalAgentModeBackup"]
        self.assertFalse(backup["modifiedAgentMode"])
        self.assertEqual(backup["value"], "default")

    def test_external_edit_preserved_on_off_and_eco(self) -> None:
        self.write_json(self.settings_path, {"agentMode": "plan"})
        self.assertEqual(self.run_ctl_cli("set", "fast").returncode, 0)

        # User manually changes agentMode externally
        self.write_json(self.settings_path, {"agentMode": "manual"})
        proc = self.run_ctl_cli("set", "off")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("modified externally", proc.stdout)
        self.assertEqual(self.read_json(self.settings_path)["agentMode"], "manual")

        # Same check when switching fast -> eco after external edit
        self.assertEqual(self.run_ctl_cli("set", "fast").returncode, 0)
        self.write_json(self.settings_path, {"agentMode": True})
        proc = self.run_ctl_cli("set", "eco")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("modified externally", proc.stdout)
        self.assertIs(self.read_json(self.settings_path)["agentMode"], True)
        backup = self.read_json(self.state_path)["originalAgentModeBackup"]
        self.assertIs(backup["value"], True)
        self.assertFalse(backup["modifiedAgentMode"])

    def test_strict_type_equality_for_backup(self) -> None:
        # Boolean True must not compare equal to integer 1
        settings = {"agentMode": 1}
        backup = {
            "backedUp": True,
            "existed": True,
            "value": "plan",
            "modifiedAgentMode": True,
            "lastWrittenAgentMode": True,
        }
        status, wrote, updated = turbo_ctl._restore_agent_mode_plan(settings, backup)
        self.assertEqual(status, "external_change")
        self.assertFalse(wrote)
        self.assertIsNone(updated)

    def test_corrupt_json_fails_closed(self) -> None:
        raw_corrupt = "{broken json"
        self.settings_path.write_text(raw_corrupt, encoding="utf-8")
        proc = self.run_ctl_cli("set", "fast")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.settings_path.read_text(encoding="utf-8"), raw_corrupt)
        self.assertFalse(self.state_path.exists())

        # Non-object JSON in state.json
        self.state_path.write_text("[1, 2, 3]", encoding="utf-8")
        proc = self.run_ctl_cli("status")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.state_path.read_text(encoding="utf-8"), "[1, 2, 3]")

        # NaN constant rejected
        self.state_path.write_text('{"mode": "off", "bad": NaN}', encoding="utf-8")
        proc = self.run_ctl_cli("status")
        self.assertEqual(proc.returncode, 1)

    def test_utf8_bom_and_empty_settings_supported(self) -> None:
        self.settings_path.write_bytes(b"\xef\xbb\xbf" + b'{"agentMode": "plan"}')
        self.assertEqual(self.run_ctl_cli("set", "fast").returncode, 0)
        self.assertEqual(self.read_json(self.settings_path)["agentMode"], "auto")
        self.assertEqual(self.run_ctl_cli("set", "off").returncode, 0)
        self.assertEqual(self.read_json(self.settings_path)["agentMode"], "plan")

        self.settings_path.write_text("   \n", encoding="utf-8")
        self.assertEqual(self.run_ctl_cli("status").returncode, 0)

    def test_lang_en_zh_aliases_and_env_override(self) -> None:
        # Default is English
        status_en = self.run_ctl_cli("status")
        self.assertEqual(status_en.returncode, 0, status_en.stderr)
        self.assertIn("Status", status_en.stdout)
        self.assertIn("English", status_en.stdout)

        # Switch via alias to zh
        proc = self.run_ctl_cli("lang", "zh-cn")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.read_json(self.state_path)["lang"], "zh")
        self.assertIn("简体中文", proc.stdout)

        status_zh = self.run_ctl_cli("status")
        self.assertIn("状态", status_zh.stdout)
        self.assertIn("简体中文", status_zh.stdout)

        # Switch back with env override warning
        proc_env = self.run_ctl_cli("lang", "en-us", extra_env={"TURBO_LANG": "zh"})
        self.assertEqual(proc_env.returncode, 0, proc_env.stderr)
        self.assertEqual(self.read_json(self.state_path)["lang"], "en")
        self.assertIn("TURBO_LANG=zh", proc_env.stdout)

        # Invalid language
        bad = self.run_ctl_cli("lang", "fr")
        self.assertEqual(bad.returncode, 2)

    def test_sync_restores_missing_and_cleans_stale_rule(self) -> None:
        self.assertEqual(self.run_ctl_cli("set", "fast").returncode, 0)
        self.rules_file.unlink()
        status_missing = self.run_ctl_cli("status")
        self.assertIn("MISSING", status_missing.stdout)

        sync_proc = self.run_ctl_cli("sync")
        self.assertEqual(sync_proc.returncode, 0, sync_proc.stderr)
        self.assertTrue(self.rules_file.is_file())

        self.assertEqual(self.run_ctl_cli("set", "off").returncode, 0)
        self.rules_dir.mkdir(parents=True, exist_ok=True)
        self.rules_file.write_text("stale", encoding="utf-8")
        self.assertIn("STALE", self.run_ctl_cli("status").stdout)
        self.assertEqual(self.run_ctl_cli("sync").returncode, 0)
        self.assertFalse(self.rules_file.exists())

    def test_normalize_state_legacy_and_malformed_fields(self) -> None:
        legacy = turbo_ctl.normalize_state(
            {
                "mode": "max",
                "limit": -10,
                "lang": "unknown",
                "originalAgentModeBackup": {"backedUp": True, "existed": True, "value": "plan"},
            }
        )
        self.assertEqual(legacy["mode"], "max")
        self.assertEqual(legacy["limit"], 32)
        self.assertEqual(legacy["lang"], "en")
        self.assertTrue(legacy["originalAgentModeBackup"]["modifiedAgentMode"])
        self.assertEqual(legacy["originalAgentModeBackup"]["lastWrittenAgentMode"], "auto")

        bad = turbo_ctl.normalize_state(
            {
                "mode": "bogus",
                "limit": True,
                "originalAgentModeBackup": {"backedUp": True, "existed": True},
            }
        )
        self.assertEqual(bad["mode"], "off")
        self.assertEqual(bad["limit"], 0)
        self.assertFalse(bad["originalAgentModeBackup"]["backedUp"])

    def test_atomic_write_and_directory_guard(self) -> None:
        target = self.root / "atomic.txt"
        turbo_ctl.atomic_write_text(target, "line1\r\nline2\r\n")
        self.assertEqual(target.read_bytes(), b"line1\nline2\n")
        leftovers = [p for p in self.root.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

        dir_target = self.root / "a_dir"
        dir_target.mkdir()
        with self.assertRaises(turbo_ctl.ConfigError):
            turbo_ctl.atomic_write_bytes(dir_target, b"data")

    def test_file_lock_excludes_concurrent_writer_and_threads_stay_consistent(self) -> None:
        # Hold lock in main thread and verify a second acquirer times out cleanly.
        with turbo_ctl.file_lock(timeout=1.0):
            errors: list[BaseException] = []

            def contender() -> None:
                try:
                    with turbo_ctl.file_lock(timeout=0.15):
                        pass
                except BaseException as exc:
                    errors.append(exc)

            t = threading.Thread(target=contender)
            t.start()
            t.join(timeout=5.0)
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], TimeoutError)

        # Concurrent updates through apply_limit must preserve valid JSON & synced rule.
        self.assertEqual(self.run_ctl_inproc(["set", "fast"])[0], 0)
        thread_errors: list[BaseException] = []

        def worker(val: int) -> None:
            try:
                rc = turbo_ctl.apply_limit(str(val))
                if rc != 0:
                    raise AssertionError(f"apply_limit({val}) returned {rc}")
            except BaseException as exc:
                thread_errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(1, 17)]
        with contextlib.redirect_stdout(io.StringIO()):
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10.0)

        self.assertEqual(thread_errors, [])
        state = self.read_json(self.state_path)
        self.assertIn(state["limit"], range(1, 17))
        rule_text = self.rules_file.read_text(encoding="utf-8")
        self.assertIn(f"**Max Parallel Subagents (`N`)**: `{state['limit']}`", rule_text)
        leftovers = [p for p in self.root.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_rollback_on_save_failure(self) -> None:
        self.assertEqual(self.run_ctl_inproc(["set", "eco"])[0], 0)
        orig_rule = self.rules_file.read_text(encoding="utf-8")
        with mock.patch.object(turbo_ctl, "save_state", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                turbo_ctl.apply_limit("24")
        self.assertEqual(self.rules_file.read_text(encoding="utf-8"), orig_rule)
        self.assertEqual(self.read_json(self.state_path)["limit"], 4)

        self.assertEqual(self.run_ctl_inproc(["set", "off"])[0], 0)
        orig_state = self.state_path.read_text(encoding="utf-8")
        with mock.patch.object(turbo_ctl, "save_settings", side_effect=OSError("readonly")):
            with self.assertRaises(OSError):
                turbo_ctl.apply_mode("fast")
        self.assertEqual(self.state_path.read_text(encoding="utf-8"), orig_state)


class TestTurboHook(IsolatedTurboTestCase):
    def _payload(
        self,
        text: str,
        *,
        cli: bool = False,
        conv_id: str = "conv-1",
        invocation_num: int = 0,
        transcript_path: str | None = None,
    ) -> dict[str, Any]:
        artifact_dir = str(self.cli_artifact if cli else self.desktop_artifact)
        payload: dict[str, Any] = {
            "invocationNum": invocation_num,
            "conversationId": conv_id,
            "artifactDirectoryPath": artifact_dir,
            "lastUserInput": text,
        }
        if transcript_path is not None:
            payload["transcriptPath"] = transcript_path
        return payload

    def test_desktop_vs_cli_payload_rendering(self) -> None:
        # Desktop standalone command -> systemMessage + metadata.user_markdown
        _, desktop_res = self.run_hook(self._payload("/turbo fast", cli=False))
        self.assertEqual(desktop_res["terminationBehavior"], "terminate")
        step = desktop_res["injectSteps"][0]
        self.assertIn("systemMessage", step)
        self.assertNotIn("errorMessage", step)
        self.assertIn("fast", step["systemMessage"]["metadata"]["user_markdown"])
        self.assertEqual(self.read_json(self.state_path)["mode"], "fast")

        # CLI standalone command -> errorMessage plain text
        _, cli_res = self.run_hook(self._payload("/turbo status", cli=True))
        self.assertEqual(cli_res["terminationBehavior"], "terminate")
        cli_step = cli_res["injectSteps"][0]
        self.assertIn("errorMessage", cli_step)
        self.assertNotIn("systemMessage", cli_step)
        self.assertIn("fast", cli_step["errorMessage"]["userMessage"])

        # CLI detected via Windows-style transcriptPath even without antigravity-cli artifactDir
        _, win_cli_res = self.run_hook(
            self._payload(
                "/turbo nuke",
                cli=False,
                transcript_path=r"C:\Users\dev\.gemini\antigravity-cli\brain\c1\transcript.jsonl",
            )
        )
        self.assertEqual(win_cli_res["terminationBehavior"], "terminate")
        win_msg = win_cli_res["injectSteps"][0]["errorMessage"]["userMessage"]
        self.assertIn("HIGH QUOTA WARNING", win_msg)

        # Desktop nuke emits markdown warning blockquote
        _, desktop_nuke = self.run_hook(self._payload("/turbo-nuke", cli=False))
        md = desktop_nuke["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]
        self.assertIn("HIGH QUOTA WARNING", md)
        self.assertIn("`NUKE`", md)

    def test_turbo_and_preset_shorthand_commands(self) -> None:
        cases = [
            ("/turbo-eco", "eco", 4),
            ("/turbo-fast", "fast", 16),
            ("/turbo-max", "max", 32),
            ("/turbo-nuke", "nuke", 128),
            ("/turbo-eco limit 9", "eco", 9),
            ("/turbo-fast lang zh", "fast", 16),
            ("/turbo limit 20", "fast", 20),
            ("/turbo-mode:turbo max", "max", 32),
            ("/turbo@turbo-mode eco", "eco", 4),
            ("@[turbo-fast](skill://turbo-fast)", "fast", 16),
            ("[turbo-max](file:///tmp/turbo)", "max", 32),
            ("<USER_REQUEST>\n/turbo-eco\n</USER_REQUEST>\n<ADDITIONAL_METADATA>meta</ADDITIONAL_METADATA>", "eco", 4),
            ("<SKILL>skill</SKILL>\n<USER_REQUEST>/turbo fast</USER_REQUEST>", "fast", 16),
            ("/turbo-off", "off", 0),
        ]
        for text, expected_mode, expected_limit in cases:
            with self.subTest(text=text):
                _, res = self.run_hook(self._payload(text, cli=False))
                self.assertEqual(res["terminationBehavior"], "terminate")
                state = self.read_json(self.state_path)
                self.assertEqual(state["mode"], expected_mode)
                self.assertEqual(state["limit"], expected_limit)

        # Status & sync shorthand
        _, st_res = self.run_hook(self._payload("/turbo-status", cli=False))
        self.assertEqual(st_res["terminationBehavior"], "terminate")
        self.assertEqual(self.run_hook(self._payload("/turbo sync", cli=False))[1]["terminationBehavior"], "terminate")

    def test_combined_command_and_task_prompt(self) -> None:
        _, res = self.run_hook(self._payload("/turbo-eco limit 6\nrefactor the parser", cli=True))
        self.assertEqual(res["terminationBehavior"], "")
        sys_msg = res["injectSteps"][0]["systemMessage"]
        self.assertIn("Max parallel subagents (N): 6", sys_msg["systemMessage"])
        self.assertIn("[turbo-mode mid-session update]", sys_msg["systemMessage"])
        self.assertIn("6", sys_msg["metadata"]["user_markdown"])
        self.assertEqual(self.read_json(self.state_path)["mode"], "eco")
        self.assertEqual(self.read_json(self.state_path)["limit"], 6)

    def test_prose_and_web_links_are_not_intercepted(self) -> None:
        self.assertEqual(self.run_ctl_cli("set", "eco").returncode, 0)
        prose_inputs = [
            "/turbo nuke is dangerous",
            "/turbo fast vs eco",
            "/turbo-nuke burns quota?",
            "/turbo-nuke limit 64 is too high",
            "/turbo-nuke limit 64 burns quota?",
            "/turbo-fast lang zh is confusing",
            "/turbo fast mode",
            "/turbo-eco 是什么",
            "/turbo-status 模式",
            "/turbo fast 怎么用",
            "/turbo explain the difference between fast and max",
            "[turbo-nuke](https://example.com/docs)",
            "@[turbo-max](http://example.com/x)",
            "[turbo-fast](//example.com/x)",
            "[turbo](README.md) describes the plugin",
            "please run /turbo fast later",
        ]
        for text in prose_inputs:
            with self.subTest(text=text):
                _, res = self.run_hook(self._payload(text, cli=False))
                self.assertEqual(res, {})
                self.assertEqual(self.read_json(self.state_path)["mode"], "eco")

    def test_invalid_args_terminate_with_message_without_state_mutation(self) -> None:
        invalid_inputs = [
            "/turbo bogus",
            "/turbo-status fast",
            "/turbo-off limit 5",
            "/turbo-fast eco",
            "/turbo limit 0",
            "/turbo limit 9999",
            "/turbo limit abc",
            "/turbo limit 8",  # off mode -> fail closed
            "/turbo lang fr",
        ]
        for text in invalid_inputs:
            with self.subTest(text=text):
                _, res = self.run_hook(self._payload(text, cli=True))
                self.assertEqual(res["terminationBehavior"], "terminate")
                msg = res["injectSteps"][0]["errorMessage"]["userMessage"]
                self.assertTrue(len(msg) > 0)
                if self.state_path.exists():
                    self.assertEqual(self.read_json(self.state_path)["mode"], "off")

    def test_fail_open_on_bad_stdin_and_followup_invocations(self) -> None:
        for bad_raw in ["", "not json", "[1, 2, 3]", '{"invocationNum": NaN}']:
            with self.subTest(bad_raw=bad_raw):
                _, res = self.run_hook(bad_raw)
                self.assertEqual(res, {})

        for inv in [1, 2, True, "0"]:
            with self.subTest(inv=inv):
                _, res = self.run_hook(self._payload("/turbo fast", invocation_num=inv))
                self.assertEqual(res, {})
        self.assertFalse(self.state_path.exists())

    def test_mid_session_live_sync_and_debounce(self) -> None:
        # Turn 1: baseline recorded, no injection
        _, first = self.run_hook(self._payload("hello world", conv_id="c-sync"))
        self.assertEqual(first, {})

        # External change to max
        self.assertEqual(self.run_ctl_cli("set", "max").returncode, 0)
        _, second = self.run_hook(self._payload("continue", conv_id="c-sync"))
        self.assertIn("[turbo-mode mid-session update]", second["injectSteps"][0]["systemMessage"]["systemMessage"])
        self.assertIn("`max`", second["injectSteps"][0]["systemMessage"]["systemMessage"])

        # Subsequent turn debounced
        _, third = self.run_hook(self._payload("next step", conv_id="c-sync"))
        self.assertEqual(third, {})

        # Missing rule file triggers fallback injection
        self.rules_file.unlink()
        _, missing = self.run_hook(self._payload("check rule", conv_id="c-sync"))
        self.assertIn("`max`", missing["injectSteps"][0]["systemMessage"]["systemMessage"])

        # Switching to off sends OFF notice
        self.assertEqual(self.run_ctl_cli("set", "off").returncode, 0)
        _, off_msg = self.run_hook(self._payload("wrap up", conv_id="c-sync"))
        self.assertIn("switched to OFF", off_msg["injectSteps"][0]["systemMessage"]["systemMessage"])

    def test_corrupt_state_and_hook_state_fail_open(self) -> None:
        self.state_path.write_text("{corrupt", encoding="utf-8")
        _, res = self.run_hook(self._payload("hello", conv_id="c-err"))
        self.assertEqual(res, {})

        # Valid state.json, corrupt .turbo_hook_state.json -> must not overwrite
        self.state_path.unlink()
        self.assertEqual(self.run_ctl_cli("set", "eco").returncode, 0)
        hook_state_file = self.desktop_artifact / "scratch" / ".turbo_hook_state.json"
        hook_state_file.parent.mkdir(parents=True, exist_ok=True)
        hook_state_file.write_text("{bad", encoding="utf-8")
        _, res2 = self.run_hook(self._payload("hello", conv_id="c-err"))
        self.assertEqual(res2, {})
        self.assertEqual(hook_state_file.read_text(encoding="utf-8"), "{bad")

    def test_extract_turbo_args_edge_cases_and_prune(self) -> None:
        # Nested closing tag inside <USER_REQUEST> must not unwrap
        nested = "<USER_REQUEST>/turbo fast</USER_REQUEST> extra </USER_REQUEST>"
        self.assertIsNone(turbo_hook.extract_turbo_args(nested))

        # Trailing <ADDITIONAL_METADATA> without preceding newline is kept
        inline_meta = "/turbo fast <ADDITIONAL_METADATA>x</ADDITIONAL_METADATA>"
        parsed = turbo_hook.extract_turbo_args(inline_meta)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertIn("<ADDITIONAL_METADATA>", parsed[1])

        # Hook state pruning keeps most recent entries
        big = {f"c-{i}": {"mode": "eco", "limit": 4} for i in range(250)}
        pruned = turbo_hook._prune_hook_states(big)
        self.assertEqual(len(pruned), turbo_hook.MAX_HOOK_STATE_ENTRIES)
        self.assertNotIn("c-0", pruned)
        self.assertIn("c-249", pruned)

    def test_install_ps1_extended_length_prefix_regex(self) -> None:
        install_ps1 = REPO_ROOT / "install.ps1"
        text = install_ps1.read_text(encoding="utf-8")
        # Extract the exact single-quoted regex used to strip Windows \\?\ and \??\ prefixes.
        marker = "if ($target -match '"
        start = text.find(marker)
        self.assertNotEqual(start, -1, "Extended-length prefix regex not found in install.ps1")
        start += len(marker)
        end = text.find("')", start)
        self.assertNotEqual(end, -1, "Closing quote for regex not found in install.ps1")
        pattern = text[start:end]

        import re

        for raw, expected in [
            (r"\\?\C:\Users\dev\.gemini\config\plugins\turbo-mode", r"C:\Users\dev\.gemini\config\plugins\turbo-mode"),
            (r"\??\C:\Users\dev\.gemini\config\plugins\turbo-mode", r"C:\Users\dev\.gemini\config\plugins\turbo-mode"),
        ]:
            with self.subTest(raw=raw):
                m = re.match(pattern, raw)
                self.assertIsNotNone(m, f"Pattern {pattern!r} failed to match {raw!r}")
                assert m is not None
                self.assertEqual(m.group(2), expected)


if __name__ == "__main__":
    unittest.main()
