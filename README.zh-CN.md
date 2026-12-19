# turbo-mode（适用于 Antigravity / `agy`）

[English](./README.md) | **简体中文**

一个本地可开关的 Antigravity（`agy`）插件，通过 `/turbo` 斜杠命令切换子 Agent 并发预设与 `agentMode`，自动备份并无损还原原始 `agentMode`，且绝不修改你的全局 `AGENTS.md` / `GEMINI.md`。

> 插件默认使用 **英文（`en`）** 输出，可随时执行 `/turbo lang zh` 切换为简体中文（或 `/turbo lang en` 切回英文）。

---

## 给 Antigravity（`agy`）Agent 的自动安装说明

如果用户让你从 GitHub 安装本插件，请按以下步骤操作：

1. **先 `git clone` 到本地目录**（不要直接把 `https://github.com/...` 传给 `agy plugin install`，因为该命令要求本地目录或 `<name>@<marketplace>`）：
   - **推荐直接安装到全局插件目录**：
     - **Windows (PowerShell)**：
       ```powershell
       git clone https://github.com/NotTheOrange21/agy-turbo-mode.git "$env:USERPROFILE\.gemini\config\plugins\turbo-mode"
       ```
     - **macOS / Linux**：
       ```bash
       git clone https://github.com/NotTheOrange21/agy-turbo-mode.git "$HOME/.gemini/config/plugins/turbo-mode"
       ```
   - **或者 clone 到临时目录后运行 `agy plugin install <dir>`**（或运行 `./install.ps1` / `./install.sh`）。
2. **验证安装**（若沙箱拦截 `~/.gemini` 或 `agy`，请在沙箱外执行）：
   - `agy plugin validate --strict ~/.gemini/config/plugins/turbo-mode`（Windows 用 `%USERPROFILE%\.gemini\config\plugins\turbo-mode`）
   - `agy plugin list`（确认 `turbo-mode` 已启用）
   - `python3 ~/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py status`（Windows 用 `python`）
3. **依赖**：Python 3.8+ 与 `git`。
4. **回复用户**：附上 `[turbo-mode](customization://turbo-mode)` 管理链接与 `/turbo` 用法。

---

## 功能与命令

在输入框输入 `/turbo` 即可在 `/` 补全菜单中直接点选预设，也可带参数调用：

- `/turbo-off` · `/turbo-eco` · `/turbo-fast` · `/turbo-max` · `/turbo-nuke` · `/turbo-status` — 菜单直选预设
- `/turbo <off|eco|fast|max|nuke>` — 切换并发预设与 `agentMode`
- `/turbo limit <N>` — 手动覆盖当前模式的最大并行 subagent 数量（`N` 为正整数）
- `/turbo lang <en|zh>` — 切换显示语言（默认 `en`，也可通过环境变量 `TURBO_LANG=en|zh` 覆盖）
- `/turbo status` — 查看当前模式、语言、上限 `N`、当前与备份的原始 `agentMode`

### 预设档位

| 模式 | 默认 `N` | `agentMode`（`settings.json`） | 行为 |
| :--- | :---: | :--- | :--- |
| `off` | `0` | 无损还原原始设置 | 移除独立 `rules/AGENTS.md` 并还原备份的 `agentMode` |
| `eco` | `4` | 保留原始设置 | 节省额度；仅在存在明显独立子模块时最多并行 `N` 个后台 subagent |
| `fast` | `16` | `auto` | 主动拆解独立工作流，最多并行 `N` 个后台 subagent |
| `max` | `32` | `auto` | 积极使用最多 `N` 个并行 subagent 或 `/swarm` 推进复杂任务 |
| `nuke` | `128` | `auto` | 全速拆解并拉满最多 `N` 个并行 subagent 或 `/swarm`（附高额度消耗警告） |

---

## 工作原理

1. **独立规则文件**：激活规则与上限 `N` 仅写入 `<plugin-dir>/rules/AGENTS.md`（`off` 时删除），绝不修改全局 `~/.gemini/AGENTS.md`、`~/.gemini/GEMINI.md` 或 `~/.gemini/config/AGENTS.md`。
2. **无损备份 `agentMode`**：首次从 `off` 切至其他模式时备份 `~/.gemini/antigravity-cli/settings.json` 中的 `agentMode`（包括该键原本是否存在），切回 `off` 时原样还原。
3. **零大模型直切与会话内实时同步（`hooks.json`）**：
   - `/turbo ...` 与 `/turbo-<preset>` 会在调用大模型前被 `PreInvocation` Hook（`scripts/turbo_hook.py`）直接拦截执行（`0` Token、`terminationBehavior: "terminate"`）；`skills/turbo*/SKILL.md` 负责 `/` 菜单展示与兜底。
   - 在 `agy` CLI 下通过 `errorMessage` 纯文本输出确保 `nuke` 警告与状态可见；在桌面端 App 下通过 `systemMessage` + `metadata.user_markdown` 行内渲染。
   - 由于 `agy` 原生 `settings.json` 无 `maxSubagents` 配置项，同一会话内切换模式/上限后，`PreInvocation` 会在下一条普通消息自动注入一次 `systemMessage` 同步新规则。

---

## 手动安装与更新

### Windows (PowerShell)

```powershell
git clone https://github.com/NotTheOrange21/agy-turbo-mode.git "$env:USERPROFILE\.gemini\config\plugins\turbo-mode"
agy plugin validate --strict "$env:USERPROFILE\.gemini\config\plugins\turbo-mode"
```

或在仓库目录内运行 `.\install.ps1`。

### macOS / Linux

```bash
git clone https://github.com/NotTheOrange21/agy-turbo-mode.git "$HOME/.gemini/config/plugins/turbo-mode"
agy plugin validate --strict "$HOME/.gemini/config/plugins/turbo-mode"
```

或在仓库目录内运行 `./install.sh`。

更新（若为 `git clone` 安装）：

```bash
git -C "$HOME/.gemini/config/plugins/turbo-mode" pull --ff-only
```

---

## 一键卸载

先还原原始 `agentMode`，再删除插件目录：

- **Windows (PowerShell)**：
  ```powershell
  python "$env:USERPROFILE\.gemini\config\plugins\turbo-mode\scripts\turbo_ctl.py" set off; Remove-Item -Recurse -Force "$env:USERPROFILE\.gemini\config\plugins\turbo-mode"
  ```
- **macOS / Linux**：
  ```bash
  python3 "$HOME/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py" set off && rm -rf "$HOME/.gemini/config/plugins/turbo-mode"
  ```
