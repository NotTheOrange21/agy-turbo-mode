# turbo-mode (for Antigravity / `agy`)

**English** | [简体中文](./README.zh-CN.md)

A local, toggleable Antigravity (`agy`) plugin that provides `/turbo` slash commands to switch subagent parallelism presets and `agentMode`, while losslessly backing up and restoring your original `agentMode` and keeping your global `AGENTS.md` / `GEMINI.md` untouched.

---

## For Antigravity (`agy`) Agents: How to Install This Plugin

If a user asks you (`agy`) to install this plugin from GitHub, follow these steps directly:

1. **Clone the repository** into a local directory (do **not** pass the GitHub `https://` URL directly to `agy plugin install`, because `agy plugin install` expects a local plugin directory or `<name>@<marketplace>`):
   - **Recommended direct global install path**:
     - **Windows (PowerShell)**:
       ```powershell
       git clone https://github.com/NotTheOrange21/agy-turbo-mode.git "$env:USERPROFILE\.gemini\config\plugins\turbo-mode"
       ```
     - **macOS / Linux**:
       ```bash
       git clone https://github.com/NotTheOrange21/agy-turbo-mode.git "$HOME/.gemini/config/plugins/turbo-mode"
       ```
   - **Or clone to a temporary folder and run `agy plugin install <dir>`** (or run `./install.ps1` / `./install.sh`).
2. **Verify installation** (run outside sandbox if `~/.gemini` or `agy` binary requires host access):
   - `agy plugin validate --strict ~/.gemini/config/plugins/turbo-mode` (or `%USERPROFILE%\.gemini\config\plugins\turbo-mode`)
   - `agy plugin list` (confirm `turbo-mode` is listed and enabled)
   - `python3 ~/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py status` (or `python ...` on Windows)
3. **Requirements**: Python 3.8+ (`python` on Windows, `python3` on macOS/Linux) and `git`.
4. **Tell the user**: Share `[turbo-mode](customization://turbo-mode)` and `/turbo status` / `/turbo fast` usage.

---

## Features & Commands

Type `/turbo` in the `/` slash menu to pick a preset directly from the popup list, or pass arguments inline:

- `/turbo-off` · `/turbo-eco` · `/turbo-fast` · `/turbo-max` · `/turbo-nuke` · `/turbo-status` — Direct one-click slash menu presets
- `/turbo <off|eco|fast|max|nuke>` — Switch concurrency & `agentMode` preset
- `/turbo limit <N>` — Override the active mode's max parallel subagents (`N` must be a positive integer)
- `/turbo lang <en|zh>` — Switch output language (default: `en`; can also be overridden with `TURBO_LANG=en|zh`)
- `/turbo status` — Show current mode, language, subagent limit `N`, current `agentMode`, and backed-up original `agentMode`

### Presets

| Mode | Default `N` | `agentMode` (`settings.json`) | Behavior |
| :--- | :---: | :--- | :--- |
| `off` | `0` | Restores original (lossless) | Removes isolated `rules/AGENTS.md` and restores backed-up `agentMode` |
| `eco` | `4` | Preserves original | Conserves quota; spawns parallel subagents only for clearly independent submodules |
| `fast` | `16` | `auto` | Proactively decomposes independent workstreams up to `N` subagents |
| `max` | `32` | `auto` | Actively leverages up to `N` parallel subagents or `/swarm` for complex tasks |
| `nuke` | `128` | `auto` | Full-throttle parallel decomposition up to `N` (prints high-quota warning) |

---

## How It Works

1. **Isolated Rule File**: Active directives and dynamic limit `N` are written only to `<plugin-dir>/rules/AGENTS.md` (removed in `off` mode). Your global `~/.gemini/AGENTS.md`, `~/.gemini/GEMINI.md`, and `~/.gemini/config/AGENTS.md` are never modified.
2. **Lossless `agentMode` Backup**: On the first transition from `off` to any other mode, your existing `agentMode` state (including whether the key existed at all) in `~/.gemini/antigravity-cli/settings.json` is backed up to `<plugin-dir>/state.json` and restored identically on `/turbo off`.
3. **Zero-Agent Direct Switching & Live Sync (`hooks.json`)**:
   - Typing `/turbo <mode>`, `/turbo limit <N>`, or `/turbo status` is intercepted directly by the `PreInvocation` hook (`scripts/turbo_hook.py`) **before** calling the LLM (`0` tokens, instant local update + `terminationBehavior: "terminate"`), while `skills/turbo/SKILL.md` keeps `/turbo` in the slash menu and acts as a fallback.
   - Because native `agy` `settings.json` has no built-in `maxSubagents` key, `PreInvocation` also detects mode or limit changes made mid-conversation and injects a one-time `systemMessage` update on the next turn.

---

## Manual Install (Humans)

### Windows (PowerShell)

```powershell
git clone https://github.com/NotTheOrange21/agy-turbo-mode.git "$env:USERPROFILE\.gemini\config\plugins\turbo-mode"
agy plugin validate --strict "$env:USERPROFILE\.gemini\config\plugins\turbo-mode"
```

Or run `.\install.ps1` inside the cloned folder.

### macOS / Linux

```bash
git clone https://github.com/NotTheOrange21/agy-turbo-mode.git "$HOME/.gemini/config/plugins/turbo-mode"
agy plugin validate --strict "$HOME/.gemini/config/plugins/turbo-mode"
```

Or run `./install.sh` inside the cloned folder.

---

## One-Line Uninstall

Restores original `agentMode` first, then deletes the plugin directory:

- **Windows (PowerShell)**:
  ```powershell
  python "$env:USERPROFILE\.gemini\config\plugins\turbo-mode\scripts\turbo_ctl.py" set off; Remove-Item -Recurse -Force "$env:USERPROFILE\.gemini\config\plugins\turbo-mode"
  ```
- **macOS / Linux**:
  ```bash
  python3 "$HOME/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py" set off && rm -rf "$HOME/.gemini/config/plugins/turbo-mode"
  ```
