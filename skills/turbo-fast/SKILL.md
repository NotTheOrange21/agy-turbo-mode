---
name: turbo-fast
description: >-
  Switch Turbo Mode to fast (daily acceleration, default limit 16 parallel
  subagents, sets agentMode to auto).
---

# `/turbo-fast`

Run `python "$env:USERPROFILE\.gemini\config\plugins\turbo-mode\scripts\turbo_ctl.py" set fast` (Windows) or `python3 "$HOME/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py" set fast` (macOS/Linux), retrying with `BypassSandbox: true` if `~/.gemini/` write is blocked by the sandbox.
