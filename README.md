# turbo-mode (for Antigravity / `agy`)

[![CI](https://github.com/NotTheOrange21/agy-turbo-mode/actions/workflows/ci.yml/badge.svg)](https://github.com/NotTheOrange21/agy-turbo-mode/actions/workflows/ci.yml)
[![Release v1.0.0](https://img.shields.io/github/v/release/NotTheOrange21/agy-turbo-mode)](https://github.com/NotTheOrange21/agy-turbo-mode/releases/tag/v1.0.0)

**English** | [简体中文](./README.zh-CN.md)

A local, toggleable Antigravity (`agy`) plugin that provides `/turbo` slash commands to switch subagent parallelism presets and `agy` CLI `agentMode`, while losslessly backing up and restoring your original `agentMode` and keeping your global `AGENTS.md` / `GEMINI.md` untouched.

> Default output language is **English (`en`)**. Run `/turbo lang zh` at any time to switch to Simplified Chinese (or `/turbo lang en` to switch back).

---

## For Antigravity (`agy`) Agents: How to Install This Plugin

If a user asks you (`agy`) to install this plugin from GitHub, follow these steps directly:

1. **Choose one local install method** (do **not** pass the GitHub `https://` URL directly to `agy plugin install`, because `agy plugin install` expects a local plugin directory or `<name>@<marketplace>`):
   - **Option A — Direct clone to the global plugin directory (recommended)**:
     - **Windows (PowerShell)**:
       ```powershell
       git clone https://github.com/NotTheOrange21/agy-turbo-mode.git "$env:USERPROFILE\.gemini\config\plugins\turbo-mode"
       ```
     - **macOS / Linux**:
       ```bash
       git clone https://github.com/NotTheOrange21/agy-turbo-mode.git "$HOME/.gemini/config/plugins/turbo-mode"
       ```
   - **Option B — Clone to a separate temporary folder and install**: run `agy plugin install <dir>`, `.\install.ps1` (Windows PowerShell), or `./install.sh` (macOS / Linux). The installers also safely guard self-runs if invoked inside the target plugin directory.
2. **Verify installation** (run outside sandbox if `~/.gemini` or `agy` binary requires host access):
   - `agy plugin validate --strict ~/.gemini/config/plugins/turbo-mode` (or `%USERPROFILE%\.gemini\config\plugins\turbo-mode` on Windows)
   - `agy plugin list` (confirm `turbo-mode` is listed and enabled)
   - `python3 ~/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py status` (on Windows PowerShell, use `python`, falling back to `py -3` or `python3` if `python` is missing or the Microsoft Store stub)
3. **Requirements**: Python 3.8+ (`turbo_ctl.py` and the installers support `python3`, `python`, and `py -3` on Windows; `python3` and `python` on macOS / Linux) and `git`.
4. **Tell the user**: Share `[turbo-mode](customization://turbo-mode)` and `/turbo status` / `/turbo fast` usage.

---

## Features & Commands

Type `/turbo` in the `/` slash menu to pick a preset directly from the popup list, or pass arguments inline:

- `/turbo-off` · `/turbo-eco` · `/turbo-fast` · `/turbo-max` · `/turbo-nuke` · `/turbo-status` — Direct one-click slash menu presets
- `/turbo <off|eco|fast|max|nuke>` — Switch concurrency & `agy` CLI `agentMode` preset
- `/turbo limit <N>` — Override the active mode's max parallel subagents (requires an active mode — exits with code `1` when `off`; accepts integers `1..1024`)
- `/turbo-<preset> limit <N>` — Shorthand to activate `<eco|fast|max|nuke>` and set its subagent limit `N` (`1..1024`) in one step
- `/turbo lang <en|zh>` — Switch output language (default: `en`; also accepts aliases `zh-cn`/`zh_cn`/`cn` and `en-us`/`en_us`; can be overridden with `TURBO_LANG=en|zh`)
- `/turbo-<preset> lang <en|zh>` — Shorthand to switch display language and activate `<preset>` in one step
- `/turbo status` — Show current mode, language, subagent limit `N`, current `agy` CLI `agentMode`, and backed-up original `agentMode`
- `/turbo sync` (`turbo_ctl.py sync`) — Regenerate or remove `<plugin-dir>/rules/AGENTS.md` from `state.json`

### Presets

| Mode | Default `N` | `agentMode` (`agy` CLI `settings.json` only) | Behavior |
| :--- | :---: | :--- | :--- |
| `off` | `0` | Restores original (lossless; skips external edits) | Removes isolated `rules/AGENTS.md` and restores backed-up `agentMode` |
| `eco` | `4` | Preserves original | Conserves quota; spawns parallel subagents only for clearly independent submodules |
| `fast` | `16` | `auto` (falls back to `default` if unavailable) | Proactively decomposes independent workstreams up to `N` subagents |
| `max` | `32` | `auto` (falls back to `default` if unavailable) | Actively leverages up to `N` parallel subagents or `/swarm` for complex tasks |
| `nuke` | `128` | `auto` (falls back to `default` if unavailable) | Full-throttle parallel decomposition up to `N` or `/swarm` (prints high-quota warning) |

---

## How It Works

1. **Isolated Rule File**: Active directives and dynamic limit `N` are written only to `<plugin-dir>/rules/AGENTS.md` (removed in `off` mode). Your global `~/.gemini/AGENTS.md`, `~/.gemini/GEMINI.md`, and `~/.gemini/config/AGENTS.md` are never modified.
2. **Shared Plugin State & Upgrade Safety**: `state.json` lives in the plugin root (`<plugin-dir>/state.json`) so state is shared across Desktop App, `agy` CLI, and manual runs. The installers preserve both `state.json` and `rules/AGENTS.md` across upgrades, and `turbo_ctl.py sync` regenerates or removes `rules/AGENTS.md` from `state.json`.
3. **Lossless, CLI-Only `agentMode` Backup & Fail-Closed Safety**:
   - `~/.gemini/antigravity-cli/settings.json` (`%USERPROFILE%\.gemini\antigravity-cli\settings.json` on Windows) only affects **`agy` CLI** — not Desktop App or IDE — and `"auto"` falls back to `"default"` when unavailable (e.g. missing terminal sandbox or account eligibility).
   - On the first transition from `off` to an active mode, your existing `agentMode` state (including whether the key existed) is backed up to `<plugin-dir>/state.json`.
   - External manual edits to `agentMode` are preserved (not silently overwritten) on `/turbo off`, and corrupt or unreadable `settings.json` / `state.json` fails closed instead of wiping existing keys or backups.
4. **Zero-Agent Direct Switching, Dual Output & Live Sync (`hooks.json`)**:
   - Typing `/turbo <mode>`, `/turbo limit <N>`, `/turbo lang <en|zh>`, `/turbo status`, `/turbo sync`, `/turbo-<preset>`, `/turbo-<preset> limit <N>`, or `/turbo-<preset> lang <en|zh>` is intercepted directly by the `PreInvocation` hook (`scripts/turbo_hook.py`) **before** calling the LLM (`0` tokens, instant local update + `terminationBehavior: "terminate"`), while `skills/turbo*/SKILL.md` keep the commands in the `/` menu and act as a fallback.
   - Direct hook interception skips markdown web links (e.g. `[turbo-nuke](https://...)`) and pure prose/meta questions (e.g. `"/turbo nuke is dangerous"`), preventing accidental mode changes.
   - **Dual output**: standalone commands in `agy` CLI use `errorMessage` plain text so status and `nuke` warnings remain visible (note: per `agy` hook semantics, this marks the turn as errored with a **non-zero exit code in non-interactive `-p` mode**); standalone commands in Desktop App render inline via `systemMessage` + `metadata.user_markdown`. Combined `/turbo <mode> <prompt>` turns emit `systemMessage` (active rule / `off` sync notice, plus the plain-text command output and `nuke` warning on CLI) + `metadata.user_markdown` on both surfaces.
   - Because native `agy` CLI `settings.json` has no built-in `maxSubagents` key, `PreInvocation` also detects mode or limit changes made mid-conversation and injects a one-time `systemMessage` update on the next turn.

---

## Manual Install & Update

`git clone` directly into `plugins/turbo-mode` and running `install.ps1` / `install.sh` from a separate clone are **alternative** install methods — pick one (the installers also safely guard self-runs if executed inside the target directory).

### Windows (PowerShell)

```powershell
git clone https://github.com/NotTheOrange21/agy-turbo-mode.git "$env:USERPROFILE\.gemini\config\plugins\turbo-mode"
agy plugin validate --strict "$env:USERPROFILE\.gemini\config\plugins\turbo-mode"
```

Or run `.\install.ps1` from a separate clone of this repository.

### macOS / Linux

```bash
git clone https://github.com/NotTheOrange21/agy-turbo-mode.git "$HOME/.gemini/config/plugins/turbo-mode"
agy plugin validate --strict "$HOME/.gemini/config/plugins/turbo-mode"
```

Or run `./install.sh` from a separate clone of this repository.

### Update

If installed via `git clone`:

- **Windows (PowerShell)**:
  ```powershell
  git -C "$env:USERPROFILE\.gemini\config\plugins\turbo-mode" pull --ff-only
  ```
- **macOS / Linux**:
  ```bash
  git -C "$HOME/.gemini/config/plugins/turbo-mode" pull --ff-only
  ```

Or re-run `.\install.ps1` (Windows PowerShell) / `./install.sh` (macOS / Linux) from a separate clone; `state.json` and `rules/AGENTS.md` are preserved.

---

## One-Line Uninstall

Restores original `agy` CLI `agentMode` first, and deletes the plugin directory only if `set off` succeeds:

- **Windows (PowerShell)** (replace `python` with `py -3` or `python3` if `python` is unavailable or the Microsoft Store stub):
  ```powershell
  python "$env:USERPROFILE\.gemini\config\plugins\turbo-mode\scripts\turbo_ctl.py" set off; if ($LASTEXITCODE -eq 0) { Remove-Item -Recurse -Force "$env:USERPROFILE\.gemini\config\plugins\turbo-mode" }
  ```
- **macOS / Linux** (replace `python3` with `python` if `python3` is unavailable):
  ```bash
  python3 "$HOME/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py" set off && rm -rf "$HOME/.gemini/config/plugins/turbo-mode"
  ```

---

## Testing

The plugin includes a zero-dependency `unittest` suite (`tests/test_turbo.py`) that isolates all state, rules, and settings inside temporary directories, plus cross-platform CI on Ubuntu and Windows (`.github/workflows/ci.yml`).

- **Run unit tests**:
  ```bash
  python -B -m unittest discover -s tests -v
  ```
  (On macOS / Linux, replace `python` with `python3` if needed.)
- **Validate manifests**:
  ```bash
  python -B -c "import json, pathlib; p = json.loads(pathlib.Path('plugin.json').read_text(encoding='utf-8')); h = json.loads(pathlib.Path('hooks.json').read_text(encoding='utf-8')); assert p.get('name') == 'turbo-mode' and 'turbo-mode-sync' in h; print('JSON OK')"
  ```
- **Check installer syntax**: `bash -n install.sh` (macOS / Linux) or PowerShell AST parsing for `install.ps1` (Windows).
