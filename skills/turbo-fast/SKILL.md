---
name: turbo-fast
description: >-
  Switch Turbo Mode to fast (daily acceleration, default limit 16 parallel
  subagents, sets agy CLI agentMode to auto when available).
---

# `/turbo-fast`

Run `python "$env:USERPROFILE\.gemini\config\plugins\turbo-mode\scripts\turbo_ctl.py" set fast` (Windows PowerShell; fall back to `py -3` or `python3` if `python` is unavailable or the Microsoft Store stub) or `python3 "$HOME/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py" set fast` (macOS/Linux; fall back to `python` if `python3` is unavailable). If the plugin is installed under a different folder name under `~/.gemini/config/plugins/`, locate `scripts/turbo_ctl.py` inside that plugin directory (`<plugin-dir>/scripts/turbo_ctl.py`). Retry with `BypassSandbox: true` if `~/.gemini/` access is blocked by the sandbox. Report the script output concisely (active mode, limit `N`, current `agy` CLI `agentMode`, and backed-up original `agentMode`; `agentMode` affects `agy` CLI only and `"auto"` falls back to `"default"` if unavailable).
