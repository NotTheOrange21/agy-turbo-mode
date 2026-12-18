---
name: turbo-eco
description: >-
  Switch Turbo Mode to eco (quota-saver, default limit 4 parallel subagents,
  preserving original agentMode).
---

# `/turbo-eco`

Run `python "$env:USERPROFILE\.gemini\config\plugins\turbo-mode\scripts\turbo_ctl.py" set eco` (Windows) or `python3 "$HOME/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py" set eco` (macOS/Linux), retrying with `BypassSandbox: true` if `~/.gemini/` write is blocked by the sandbox.
