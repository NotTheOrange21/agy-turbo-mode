# turbo-mode（适用于 Antigravity / `agy`）

[![CI](https://github.com/NotTheOrange21/agy-turbo-mode/actions/workflows/ci.yml/badge.svg)](https://github.com/NotTheOrange21/agy-turbo-mode/actions/workflows/ci.yml)
[![Release v1.0.0](https://img.shields.io/github/v/release/NotTheOrange21/agy-turbo-mode)](https://github.com/NotTheOrange21/agy-turbo-mode/releases/tag/v1.0.0)

[English](./README.md) | **简体中文**

一个本地可开关的 Antigravity（`agy`）插件，通过 `/turbo` 斜杠命令切换子 Agent 并发预设与 `agy` CLI `agentMode`，自动备份并无损还原原始 `agentMode`，且绝不修改你的全局 `AGENTS.md` / `GEMINI.md`。

> 插件默认使用 **英文（`en`）** 输出，可随时执行 `/turbo lang zh` 切换为简体中文（或 `/turbo lang en` 切回英文）。

---

## 给 Antigravity（`agy`）Agent 的自动安装说明

如果用户让你从 GitHub 安装本插件，请按以下步骤操作：

1. **选择一种本地安装方式**（不要直接把 `https://github.com/...` 传给 `agy plugin install`，因为该命令要求本地目录或 `<name>@<marketplace>`）：
   - **方式 A — 直接 `git clone` 到全局插件目录（推荐）**：
     - **Windows (PowerShell)**：
       ```powershell
       git clone https://github.com/NotTheOrange21/agy-turbo-mode.git "$env:USERPROFILE\.gemini\config\plugins\turbo-mode"
       ```
     - **macOS / Linux**：
       ```bash
       git clone https://github.com/NotTheOrange21/agy-turbo-mode.git "$HOME/.gemini/config/plugins/turbo-mode"
       ```
   - **方式 B — 先 clone 到独立的临时目录再安装**：运行 `agy plugin install <dir>`、`.\install.ps1`（Windows PowerShell）或 `./install.sh`（macOS / Linux）。安装脚本也会安全防护在目标插件目录内直接执行的情况。
2. **验证安装**（若沙箱拦截 `~/.gemini` 或 `agy`，请在沙箱外执行）：
   - `agy plugin validate --strict ~/.gemini/config/plugins/turbo-mode`（Windows 用 `%USERPROFILE%\.gemini\config\plugins\turbo-mode`）
   - `agy plugin list`（确认 `turbo-mode` 已启用）
   - `python3 ~/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py status`（Windows PowerShell 用 `python`；若不可用或指向 Microsoft Store 占位程序，改用 `py -3` 或 `python3`）
3. **依赖**：Python 3.8+（`turbo_ctl.py` 与安装脚本在 Windows 上支持 `python3`、`python`、`py -3`，在 macOS / Linux 上支持 `python3`、`python`）与 `git`。
4. **回复用户**：附上 `[turbo-mode](customization://turbo-mode)` 管理链接与 `/turbo status` / `/turbo fast` 用法。

---

## 功能与命令

在输入框输入 `/turbo` 即可在 `/` 补全菜单中直接点选预设，也可带参数调用：

- `/turbo-off` · `/turbo-eco` · `/turbo-fast` · `/turbo-max` · `/turbo-nuke` · `/turbo-status` — 菜单直选预设
- `/turbo <off|eco|fast|max|nuke>` — 切换并发预设与 `agy` CLI `agentMode`
- `/turbo limit <N>` — 手动覆盖当前模式的最大并行 subagent 数量（需处于激活模式，`off` 状态下会以退出码 `1` 失败；接受整数 `1..1024`）
- `/turbo-<preset> limit <N>` — 快捷组合：一次激活 `<eco|fast|max|nuke>` 并设置其 subagent 上限 `N`（`1..1024`）
- `/turbo lang <en|zh>` — 切换显示语言（默认 `en`；也接受别名 `zh-cn`/`zh_cn`/`cn` 和 `en-us`/`en_us`；可通过环境变量 `TURBO_LANG=en|zh` 覆盖）
- `/turbo-<preset> lang <en|zh>` — 快捷组合：一次切换显示语言并激活 `<preset>`
- `/turbo status` — 查看当前模式、语言、上限 `N`、当前 `agy` CLI `agentMode` 与备份的原始 `agentMode`
- `/turbo sync`（`turbo_ctl.py sync`）— 根据 `state.json` 重新生成或移除 `<plugin-dir>/rules/AGENTS.md`

### 预设档位

| 模式 | 默认 `N` | `agentMode`（仅 `agy` CLI `settings.json`） | 行为 |
| :--- | :---: | :--- | :--- |
| `off` | `0` | 无损还原原始设置（保留外部手动修改） | 移除独立 `rules/AGENTS.md` 并还原备份的 `agentMode` |
| `eco` | `4` | 保留原始设置 | 节省额度；仅在存在明显独立子模块时最多并行 `N` 个后台 subagent |
| `fast` | `16` | `auto`（不可用时回退为 `default`） | 主动拆解独立工作流，最多并行 `N` 个后台 subagent |
| `max` | `32` | `auto`（不可用时回退为 `default`） | 积极使用最多 `N` 个并行 subagent 或 `/swarm` 推进复杂任务 |
| `nuke` | `128` | `auto`（不可用时回退为 `default`） | 全速拆解并拉满最多 `N` 个并行 subagent 或 `/swarm`（附高额度消耗警告） |

---

## 工作原理

1. **独立规则文件**：激活规则与上限 `N` 仅写入 `<plugin-dir>/rules/AGENTS.md`（`off` 时删除），绝不修改全局 `~/.gemini/AGENTS.md`、`~/.gemini/GEMINI.md` 或 `~/.gemini/config/AGENTS.md`。
2. **共享状态与升级保留**：`state.json` 存放在插件根目录（`<plugin-dir>/state.json`），在桌面端 App、`agy` CLI 与手动调用之间共享。安装脚本升级时会保留 `state.json` 与 `rules/AGENTS.md`；执行 `turbo_ctl.py sync` 也可根据 `state.json` 重新生成或移除 `rules/AGENTS.md`。
3. **仅作用于 CLI 的无损 `agentMode` 备份与故障闭合保护**：
   - `~/.gemini/antigravity-cli/settings.json`（Windows 为 `%USERPROFILE%\.gemini\antigravity-cli\settings.json`）仅影响 **`agy` CLI**（不影响桌面端 App 或 IDE），且 `"auto"` 在不可用时（例如缺少终端沙箱或账号资格）会回退为 `"default"`。
   - 首次从 `off` 切至激活模式时，会将当前 `agentMode` 状态（包括该键原本是否存在）备份到 `<plugin-dir>/state.json`。
   - `/turbo off` 会保留外部手动修改的 `agentMode`（不会静默覆盖）；若 `settings.json` / `state.json` 损坏或不可读，脚本会直接故障闭合报错退出，而不是清空原有配置或备份。
4. **零大模型直切、双端输出与会话内实时同步（`hooks.json`）**：
   - `/turbo <mode>`、`/turbo limit <N>`、`/turbo lang <en|zh>`、`/turbo status`、`/turbo sync`、`/turbo-<preset>`、`/turbo-<preset> limit <N>` 与 `/turbo-<preset> lang <en|zh>` 会在调用大模型前被 `PreInvocation` Hook（`scripts/turbo_hook.py`）直接拦截执行（`0` Token、即时本地更新 + `terminationBehavior: "terminate"`）；`skills/turbo*/SKILL.md` 负责 `/` 菜单展示与兜底。
   - 直接拦截会跳过 Markdown 网页链接（如 `[turbo-nuke](https://...)`）以及纯叙述/元问题（如 `"/turbo nuke is dangerous"`），避免误触发模式切换。
   - **双端输出**：在 `agy` CLI 下，独立命令通过 `errorMessage` 纯文本输出，确保状态与 `nuke` 警告可见（注意：按 `agy` Hook 语义，这会在**非交互 `-p` 模式下将本轮标记为错误并返回非零退出码**）；在桌面端 App 下，独立命令通过 `systemMessage` + `metadata.user_markdown` 行内渲染。组合式 `/turbo <mode> <prompt>` 轮次在两端统一通过 `systemMessage`（激活规则 / `off` 同步提示，且在 CLI 下同时包含纯文本命令输出与 `nuke` 警告）+ `metadata.user_markdown` 输出。
   - 由于 `agy` CLI 原生 `settings.json` 无 `maxSubagents` 配置项，同一会话内切换模式/上限后，`PreInvocation` 会在下一条普通消息自动注入一次 `systemMessage` 同步新规则。

---

## 手动安装与更新

直接 `git clone` 到 `plugins/turbo-mode` 与从独立克隆目录运行 `install.ps1` / `install.sh` 是**二选一**的安装方式，无需重复执行（即使在目标目录内误执行，安装脚本也已做好安全防护）。

### Windows (PowerShell)

```powershell
git clone https://github.com/NotTheOrange21/agy-turbo-mode.git "$env:USERPROFILE\.gemini\config\plugins\turbo-mode"
agy plugin validate --strict "$env:USERPROFILE\.gemini\config\plugins\turbo-mode"
```

或者从本仓库的独立克隆目录运行 `.\install.ps1`。

### macOS / Linux

```bash
git clone https://github.com/NotTheOrange21/agy-turbo-mode.git "$HOME/.gemini/config/plugins/turbo-mode"
agy plugin validate --strict "$HOME/.gemini/config/plugins/turbo-mode"
```

或者从本仓库的独立克隆目录运行 `./install.sh`。

### 更新

若通过 `git clone` 安装：

- **Windows (PowerShell)**：
  ```powershell
  git -C "$env:USERPROFILE\.gemini\config\plugins\turbo-mode" pull --ff-only
  ```
- **macOS / Linux**：
  ```bash
  git -C "$HOME/.gemini/config/plugins/turbo-mode" pull --ff-only
  ```

或者从本仓库的独立克隆目录重新运行 `.\install.ps1`（Windows PowerShell）/ `./install.sh`（macOS / Linux），会保留 `state.json` 与 `rules/AGENTS.md`。

---

## 一键卸载

先还原原始 `agy` CLI `agentMode`，仅在 `set off` 成功后删除插件目录：

- **Windows (PowerShell)**（若 `python` 不可用或指向 Microsoft Store 占位程序，请替换为 `py -3` 或 `python3`）：
  ```powershell
  python "$env:USERPROFILE\.gemini\config\plugins\turbo-mode\scripts\turbo_ctl.py" set off; if ($LASTEXITCODE -eq 0) { Remove-Item -Recurse -Force "$env:USERPROFILE\.gemini\config\plugins\turbo-mode" }
  ```
- **macOS / Linux**（若 `python3` 不可用，请替换为 `python`）：
  ```bash
  python3 "$HOME/.gemini/config/plugins/turbo-mode/scripts/turbo_ctl.py" set off && rm -rf "$HOME/.gemini/config/plugins/turbo-mode"
  ```

---

## 测试与校验

插件内置零依赖的 `unittest` 测试套件（`tests/test_turbo.py`），所有状态、规则和设置文件均隔离在临时目录中，不会触碰本机 `~/.gemini`；同时通过 `.github/workflows/ci.yml` 在 Ubuntu 与 Windows 上自动运行 CI。

- **运行单元测试**：
  ```bash
  python -B -m unittest discover -s tests -v
  ```
  （macOS / Linux 上如无 `python`，请替换为 `python3`。）
- **校验清单文件**：
  ```bash
  python -B -c "import json, pathlib; p = json.loads(pathlib.Path('plugin.json').read_text(encoding='utf-8')); h = json.loads(pathlib.Path('hooks.json').read_text(encoding='utf-8')); assert p.get('name') == 'turbo-mode' and 'turbo-mode-sync' in h; print('JSON OK')"
  ```
- **检查安装脚本语法**：`bash -n install.sh`（macOS / Linux）或在 Windows PowerShell 中对 `install.ps1` 执行 AST 解析检查。
