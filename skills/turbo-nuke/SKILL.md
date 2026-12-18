---
name: turbo-nuke
description: >-
  Switch Turbo Mode to nuke (full throttle, default limit 128 parallel
  subagents or /swarm, sets agentMode to auto, prints high quota warning).
---

# `/turbo-nuke`

Run `python "$env:USERPROFILE\.gemini\config\plugins\turbo-mode\scripts\turbo_ctl.py" set nuke` (Windows) or `python3 "$HOME/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py" set nuke` (macOS/Linux), retrying with `BypassSandbox: true` if `~/.gemini/` write is blocked by the sandbox. Prominently repeat the high-quota-consumption warning from the output.
