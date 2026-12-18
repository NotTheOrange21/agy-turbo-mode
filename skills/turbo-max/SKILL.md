---
name: turbo-max
description: >-
  Switch Turbo Mode to max (high concurrency, default limit 32 parallel
  subagents or /swarm, sets agentMode to auto).
---

# `/turbo-max`

Run `python "$env:USERPROFILE\.gemini\config\plugins\turbo-mode\scripts\turbo_ctl.py" set max` (Windows) or `python3 "$HOME/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py" set max` (macOS/Linux), retrying with `BypassSandbox: true` if `~/.gemini/` write is blocked by the sandbox.
