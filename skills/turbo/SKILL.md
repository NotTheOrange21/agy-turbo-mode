---
name: turbo
description: >-
  Switch Turbo Mode presets (/turbo off|eco|fast|max|nuke), override the
  maximum parallel subagent limit (/turbo limit N), switch display language
  (/turbo lang en|zh), or inspect status (/turbo status). Use whenever the
  user invokes /turbo or asks to change turbo mode, language, or subagent
  concurrency limits.
---

# Turbo Mode (`/turbo`)

Manage the `turbo-mode` plugin presets, `agentMode` backup/restore, and the
isolated concurrency rule file (`rules/AGENTS.md`).

## Locating the Controller Script

The controller script lives at `scripts/turbo_ctl.py` inside this plugin's
install directory:

- **Windows**: `%USERPROFILE%\.gemini\config\plugins\turbo-mode\scripts\turbo_ctl.py`
- **macOS / Linux**: `~/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py`

If the plugin was installed under a different folder name under
`~/.gemini/config/plugins/`, locate `scripts/turbo_ctl.py` inside that plugin
directory.

## Command Routing

Inspect the user's message following `/turbo` and run `turbo_ctl.py` directly
via `run_command`:

| User Input | Subcommand Arguments |
| :--- | :--- |
| `/turbo status` or `/turbo` | `status` |
| `/turbo off` | `set off` |
| `/turbo eco` | `set eco` |
| `/turbo fast` | `set fast` |
| `/turbo max` | `set max` |
| `/turbo nuke` | `set nuke` |
| `/turbo limit <N>` | `limit <N>` |
| `/turbo lang <en\|zh>` | `lang <en\|zh>` |

- **Windows PowerShell example**:
  `python "$env:USERPROFILE\.gemini\config\plugins\turbo-mode\scripts\turbo_ctl.py" set fast`
- **macOS / Linux example**:
  `python3 "$HOME/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py" set fast`

## Rules for Execution

1. Run **exactly** the matching `turbo_ctl.py` command above immediately — do
   not edit `settings.json`, `state.json`, or `rules/AGENTS.md` by hand.
   If `run_command` fails with `PermissionError` because the terminal sandbox
   blocks writes to `~/.gemini/`, rerun that single `turbo_ctl.py` command
   with `BypassSandbox: true`.
2. If the user passes an invalid mode, language, or non-positive integer for
   `limit`, show the valid forms (`/turbo <off|eco|fast|max|nuke>`,
   `/turbo limit <N>`, `/turbo lang <en|zh>`, `/turbo status`) and run `status`
   if helpful.
3. Report the exact output concisely:
   - Current mode and subagent limit `N`
   - Current `agentMode` and backed-up original `agentMode`
   - **When switching to `nuke`**, prominently repeat the high-quota-consumption
     warning from the script output.
4. Never modify global `~/.gemini/AGENTS.md`, `~/.gemini/GEMINI.md`, or
   `~/.gemini/config/AGENTS.md`.
