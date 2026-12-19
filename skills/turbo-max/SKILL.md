---
name: turbo-max
description: >-
  Switch Turbo Mode to max (high concurrency, default limit 32 parallel
  subagents or /swarm, sets agy CLI agentMode to auto when available).
---

# `/turbo-max`

Run `python "$env:USERPROFILE\.gemini\config\plugins\turbo-mode\scripts\turbo_ctl.py" set max` (Windows PowerShell; fall back to `py -3` or `python3` if `python` is unavailable or the Microsoft Store stub) or `python3 "$HOME/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py" set max` (macOS/Linux; fall back to `python` if `python3` is unavailable). If the plugin is installed under a different folder name under `~/.gemini/config/plugins/`, locate `scripts/turbo_ctl.py` inside that plugin directory (`<plugin-dir>/scripts/turbo_ctl.py`). Retry with `BypassSandbox: true` if `~/.gemini/` access is blocked by the sandbox. Report the script output concisely (active mode, limit `N`, current `agy` CLI `agentMode`, and backed-up original `agentMode`; `agentMode` affects `agy` CLI only and `"auto"` falls back to `"default"` if unavailable).
