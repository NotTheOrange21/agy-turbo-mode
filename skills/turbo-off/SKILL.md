---
name: turbo-off
description: >-
  Disable Turbo Mode, remove the isolated concurrency rule file, and
  losslessly restore the original agy CLI agentMode (unless edited externally).
---

# `/turbo-off`

Run `python "$env:USERPROFILE\.gemini\config\plugins\turbo-mode\scripts\turbo_ctl.py" set off` (Windows PowerShell; fall back to `py -3` or `python3` if `python` is unavailable or the Microsoft Store stub) or `python3 "$HOME/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py" set off` (macOS/Linux; fall back to `python` if `python3` is unavailable). If the plugin is installed under a different folder name under `~/.gemini/config/plugins/`, locate `scripts/turbo_ctl.py` inside that plugin directory (`<plugin-dir>/scripts/turbo_ctl.py`). Retry with `BypassSandbox: true` if `~/.gemini/` access is blocked by the sandbox. Report the script output concisely (disabled mode, rule-file status, and restored or preserved `agy` CLI `agentMode`, noting if an external edit was kept).
