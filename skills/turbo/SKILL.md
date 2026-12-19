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

Manage the `turbo-mode` plugin presets, `agy` CLI `agentMode` backup/restore,
and the isolated concurrency rule file (`rules/AGENTS.md`).

## Locating the Controller Script

The controller script lives at `scripts/turbo_ctl.py` inside this plugin's
install directory:

- **Windows PowerShell**: `"$env:USERPROFILE\.gemini\config\plugins\turbo-mode\scripts\turbo_ctl.py"`
- **macOS / Linux**: `"$HOME/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py"`

If the plugin was installed under a different folder name under
`~/.gemini/config/plugins/`, locate `scripts/turbo_ctl.py` inside that plugin
directory (`<plugin-dir>/scripts/turbo_ctl.py`).

**Python 3.8+ lookup**: on Windows, use `python` and fall back to `py -3` or
`python3` if `python` is unavailable or is the Microsoft Store stub. On
macOS / Linux, use `python3` and fall back to `python` if `python3` is
unavailable.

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
| `/turbo limit <N>` | `limit <N>` (active mode only; integer `1..1024`) |
| `/turbo-<preset> limit <N>` | `set <preset>`, then `limit <N>` (`eco\|fast\|max\|nuke`; integer `1..1024`) |
| `/turbo lang <en\|zh>` | `lang <en\|zh>` (also accepts aliases `zh-cn`/`zh_cn`/`cn`, `en-us`/`en_us`) |
| `/turbo-<preset> lang <en\|zh>` | `lang <en\|zh>`, then `set <preset>` |
| `/turbo sync` (or maintenance) | `sync` (regenerate/remove `rules/AGENTS.md` from `state.json`) |

- **Windows PowerShell example** (fall back to `py -3` or `python3` if needed):
  `python "$env:USERPROFILE\.gemini\config\plugins\turbo-mode\scripts\turbo_ctl.py" set fast`
- **macOS / Linux example** (fall back to `python` if needed):
  `python3 "$HOME/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py" set fast`

## Rules for Execution

1. Run **exactly** the matching `turbo_ctl.py` command above immediately — do
   not edit `settings.json`, `state.json`, or `rules/AGENTS.md` by hand.
   If `run_command` fails with `PermissionError` because the terminal sandbox
   blocks access to `~/.gemini/`, rerun that single `turbo_ctl.py` command
   with `BypassSandbox: true`.
2. `agentMode` in `~/.gemini/antigravity-cli/settings.json`
   (`%USERPROFILE%\.gemini\antigravity-cli\settings.json`) only affects `agy`
   CLI (not Desktop App or IDE), and `"auto"` falls back to `"default"` when
   unavailable (e.g. missing terminal sandbox or account eligibility).
3. If the user passes an invalid mode, language, or `limit` outside `1..1024`
   (or invokes `limit` while mode is `off`), show the valid forms
   (`/turbo <off|eco|fast|max|nuke>`, `/turbo limit <N>` with `1..1024` when
   active, `/turbo lang <en|zh>`, `/turbo status`) and run `status` if helpful.
4. Report the output concisely:
   - For `status` and `set <mode>`: current mode, subagent limit `N`, current
     `agy` CLI `agentMode`, and backed-up original `agentMode` (plus display
     language for `status`; for `off`, note if an external `agentMode` edit was
     preserved).
   - For `limit <N>` and `lang <en|zh>`: the updated limit or language printed
     by the script (`agentMode` is neither printed nor changed by these
     commands).
   - For `sync`: the rule-file sync result printed by the script.
   - **When switching to `nuke`**, prominently repeat the high-quota-consumption
     warning from the script output.
5. Never modify global `~/.gemini/AGENTS.md`, `~/.gemini/GEMINI.md`, or
   `~/.gemini/config/AGENTS.md`.
