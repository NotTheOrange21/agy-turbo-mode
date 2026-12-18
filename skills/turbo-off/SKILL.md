---
name: turbo-off
description: >-
  Disable Turbo Mode, remove the isolated concurrency rule file, and
  losslessly restore the original agentMode.
---

# `/turbo-off`

Run `python "$env:USERPROFILE\.gemini\config\plugins\turbo-mode\scripts\turbo_ctl.py" set off` (Windows) or `python3 "$HOME/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py" set off` (macOS/Linux), retrying with `BypassSandbox: true` if `~/.gemini/` write is blocked by the sandbox.
