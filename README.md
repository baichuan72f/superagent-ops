# SuperAgent Ops

面向人的 DSH + Super Agent + 飞书/企业微信运维仓库。

> AI 入口：`SKILL.md`  
> 完整手册：`HANDBOOK.md`  
> 改造路线：`docs/ROADMAP-SuperAgent-Gateway.md`

## 这是什么

这套环境负责把飞书/企业微信里的需求，变成可追踪、可执行、可回推的 DSH 任务：

```text
群消息
  → 需求台账
  → 飞书话题
  → Super Agent
  → 结果回推
```

同时保存了：

- DSH `superagent` profile 的可提交配置
- 需求编排器与健康检查脚本
- systemd 服务定义
- S_Quanter Better Notes 文档
- 飞书知识库映射
- 单任务效率改造路线图

## 当前能力

| 能力 | 状态 |
|---|---|
| 飞书聊天群 → 需求台账 | ✅ |
| 语义分类（NASXIXI） | ✅ |
| 自动创建飞书话题 | ✅ |
| Super Agent 自动派发 | ✅ |
| outbox 结果回推 | ✅ |
| 企业微信接入 | ✅ |
| 飞书知识库 + Better Notes | ✅ |
| Playbook / Fast Task | 规划中 |

## 快速开始

### 1. 看状态

```bash
wsl.exe -d Ubuntu -- systemctl status superagent.service --no-pager
wsl.exe -d Ubuntu -- systemctl list-timers 'requirements-orchestrator.timer' 'dsh-im-health.timer'
```

### 2. 打开面板

```bash
wsl.exe -d Ubuntu -u root -- bash -lc "grep -o 'http://[^ ]*' /home/agent/state/super-agent/service.log | tail -1"
```

### 3. 手动跑一轮需求采集

```bash
wsl.exe -d Ubuntu -- bash -lc "python3 /home/agent/src/S_Quanter/tools/requirements_orchestrator/orchestrator.py --once"
```

### 4. 看编排器状态

```bash
wsl.exe -d Ubuntu -- bash -lc "python3 /home/agent/src/S_Quanter/tools/requirements_orchestrator/orchestrator.py --status"
```

### 5. 看 Super Agent 状态

```bash
wsl.exe -d Ubuntu -- bash -lc "node /home/agent/.dsh/profiles/superagent/node_modules/dsh-super-agent/bin/super-agent.mjs status --project /home/agent/src/S_Quanter --data-dir /home/agent/state/super-agent"
```

## 目录

```text
config/                 可提交的配置副本
  dsh/                  DSH profile 配置
  orchestrator/         需求编排器配置
scripts/                Python 脚本
systemd/                systemd 单元
docs/
  better-notes/         S_Quanter 项目文档
  feishu-sync.json      本地文档 ↔ 飞书 Wiki 映射
  ROADMAP-SuperAgent-Gateway.md
  TRANSFORMATION-PLAN.md    DeerFlow 集成与单任务效率改造计划
HANDBOOK.md             完整手册
SKILL.md                AI 技能/部署手册
```

## 安全边界

本仓库不包含：

- Super Agent 源码
- `node_modules`
- `.credentials.yaml`
- App Secret / Bot Token / API Key
- DSH 日志、会话、SQLite 状态库
- 飞书面板登录 Token

当前飞书/企业微信群默认开放命令执行，邀请权限必须由管理员控制。

## 本地 Git 与 GitHub

当前仓库已初始化为本地 Git。推送前先确认：

```bash
git status
grep -RIn "sk-\|APP_SECRET\|BOT_TOKEN\|token=" . --exclude-dir=.git
```

有 GitHub 凭据后再添加远端：

```bash
git remote add origin <repo-url>
git push -u origin main
```

## 后续方向

不改 `dsh-super-agent` 源码，在现有入口前增加 SuperAgent Gateway：

```text
Shadow
→ Playbook
→ TaskSpec + Fast Task
→ Policy Router
→ 按群灰度
→ 替换入口
```

详见 `docs/ROADMAP-SuperAgent-Gateway.md`。
