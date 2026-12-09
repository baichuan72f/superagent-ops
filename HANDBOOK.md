# SuperAgent Ops Handbook

> 版本：2026-12-09  
> 适用范围：WSL2 内运行的 DSH `superagent` profile、飞书/企业微信接入、需求编排器、飞书知识库和后续 SuperAgent Gateway 改造。

## 1. 系统目标

把飞书/企业微信中的需求，变成可追踪、可执行、可回推的 DSH 任务：

```text
群消息
  → 需求台账
  → 飞书话题
  → Super Agent
  → 执行结果
  → 原话题回推
```

当前先保证链路稳定和可运维；单任务效率的下一阶段见 Gateway 路线图。

## 2. 架构总览

```text
飞书聊天群 / 企业微信群
        │
        ▼
dsh-im（@xmanrui/dsh-im 5.12.0）
        │
        ▼
requirements_orchestrator
  ├─ group-history.sqlite
  ├─ NASXIXI 语义分类
  ├─ 需求台账
  ├─ 飞书话题创建
  └─ super-agent emit
        │
        ▼
dsh-super-agent 0.18.2（Router / Worker）
        │
        ▼
outbox.jsonl
        │
        ▼
requirements_orchestrator outbox bridge
        │
        ▼
飞书话题结果卡片
```

### 运行进程

| 组件 | 位置 | 说明 |
|---|---|---|
| DSH Web | `127.0.0.1:3083` | `superagent` profile |
| superagent service | `systemd/superagent.service` | DSH 主进程 |
| requirements orchestrator | `systemd/requirements-orchestrator.timer` | 每分钟采集/派发/回推 |
| dsh-im-health | `systemd/dsh-im-health.timer` | 检查并重连飞书/企微 |
| Feishu/WeCom bot | DSH Host 内 | `@xmanrui/dsh-im` 管理 |

## 3. 版本与依赖

```text
Node.js     22.22.1
pnpm        10.34.9
Python      3.14.4（脚本运行环境）
DSH         0.2.2-rc.1
dsh-super-agent   0.18.2
@xmanrui/dsh-im   5.12.0
```

DSH 安装位置：

```text
/usr/local/bin/dsh
/home/agent/.dsh
```

模型：

```text
provider: nasxixi
model: deepseek-v4.1-flash
baseURL: https://api.nasxixi.cn
apiKeyEnv: NASXIXI_API_KEY
```

注意：早期编排器配置曾误写为 `api.nasixi.cn`，正确域名是 `api.nasxixi.cn`。

## 4. 关键路径

```text
DSH_HOME=/home/agent/.dsh
profile=/home/agent/.dsh/profiles/superagent
super-agent dataDir=/home/agent/state/super-agent
super-agent workspace=/home/agent/state/super-agent-workspace
orchestrator config=/home/agent/src/S_Quanter/tools/requirements_orchestrator/config.json
orchestrator state=/home/agent/src/S_Quanter/state/requirements-orchestrator
orchestrator ledger=/home/agent/src/S_Quanter/ledger/requirements
dsh-im history=/home/agent/.dsh/integrations/dsh-im/group-history.sqlite
Feishu channel=/home/agent/.dsh/integrations/dsh-feishu
WeCom channel=/home/agent/.dsh/integrations/dsh-wecom
备 份=/home/agent/backups
```

## 5. DSH Profile

### 5.1 安装核心插件

```bash
wsl.exe -d Ubuntu -- bash -lc "dsh plugin --profile superagent add github:TianzeLuo/dsh-super-agent"
wsl.exe -d Ubuntu -- bash -lc "dsh plugin --profile superagent add -w @xmanrui/dsh-im"
```

profile 依赖：

```text
dsh-super-agent      GitHub 版本
@xmanrui/dsh-im      飞书 + 企业微信
@liustack/modsearch
@openviking/dsh-memory-plugin
```

### 5.2 模型与权限

`config/dsh/cordis.patch.yml` 提供：

- webserver `127.0.0.1:3083`
- NASXIXI provider
- 默认模型 `deepseek-v4.1-flash`
- permission presets
- Super Agent `dataDir`
- OpenViking memory 配置

生产默认权限当前为 `danger-full-access`，仅在受控 WSL 内使用。

### 5.3 服务

```bash
wsl.exe -d Ubuntu -u root -- systemctl restart superagent.service
wsl.exe -d Ubuntu -u root -- systemctl status superagent.service --no-pager
```

查看启动 URL：

```bash
wsl.exe -d Ubuntu -u root -- bash -lc "grep -o 'http://[^ ]*' /home/agent/state/super-agent/service.log | tail -1"
```

## 6. 飞书接入

### 6.1 应用能力

飞书应用需要：

- 机器人能力
- 长连接事件接收
- `im.message.receive_v1`
- `im:message.group_msg`
- `im:message:readonly`
- `im:message:send_as_bot`
- `im:resource`
- `card.action.trigger`
- 云文档/知识库相关：`docx:document`、`drive:drive`、`wiki:wiki`

外部群还需要在版本管理中开启：

```text
对外共享 → 允许机器人被添加到外部群中使用
```

这需要企业/团队认证或个人实名认证。

### 6.2 当前群

```text
飞书聊天群：oc_e30685a23022e9f710560a5de6ae4122
飞书话题群：oc_9b72ef229a6c7840a2b63195f55ccd28
外部群：    oc_7d9abeaecf01cf81cbe9026b3f05999e
```

### 6.3 当前访问策略

飞书群：

```json
"group": {
  "mode": "open",
  "open": { "defaultCanExecuteCommands": true }
}
```

含义：群成员默认可聊天、可执行命令。邀请权限必须在飞书群设置中收紧。

企业微信群：

```json
"group": {
  "mode": "open",
  "open": { "defaultCanExecuteCommands": true }
}
```

`busyMessageMode: steer`，任务执行期间的补充消息会插队到当前任务。

## 7. 企业微信接入

- 通过 DSH 设置 → IM机器人 → 企业微信扫码创建
- 独立配置在 `~/.dsh/integrations/dsh-wecom`
- 工作区：`/home/agent/src/S_Quanter`
- 企业微信群同样默认开放命令
- 企业微信通道当前没有写入 `group-history.sqlite`，因此不能像飞书那样静默采集群消息
- 如果要企业微信群也做需求采集，需要额外 sidecar

## 8. 需求编排器

### 8.1 处理流程

```text
group-history.sqlite
  → 读取新消息
  → 跳过 / 命令
  → NASXIXI 语义分类
  → 写 ledger/requirements
  → 若 is_requirement：建话题或追加
  → super-agent emit
  → 读取 outbox
  → 回推话题
```

### 8.2 分类器

`config/orchestrator/config.json`：

```json
"classifier": {
  "mode": "auto",
  "base_url": "https://api.nasxixi.cn",
  "api_key_ref": "NASXIXI_API_KEY",
  "model": "deepseek-v4.1-flash",
  "timeout_sec": 8
}
```

- 模型失败自动回退关键词启发式
- `feature_key` 本地归一化，避免同一功能重复建话题

### 8.3 定时任务

```bash
systemctl list-timers requirements-orchestrator.timer
journalctl -u requirements-orchestrator.service -n 50 --no-pager
```

当前每分钟执行一次。

### 8.4 手动执行

```bash
wsl.exe -d Ubuntu -- bash -lc "python3 /home/agent/src/S_Quanter/tools/requirements_orchestrator/orchestrator.py --once"
wsl.exe -d Ubuntu -- bash -lc "python3 /home/agent/src/S_Quanter/tools/requirements_orchestrator/orchestrator.py --status"
```

## 9. Super Agent

### 9.1 数据与状态

```bash
node /home/agent/.dsh/profiles/superagent/node_modules/dsh-super-agent/bin/super-agent.mjs \
  status --project /home/agent/src/S_Quanter \
  --data-dir /home/agent/state/super-agent
```

### 9.2 结果回推

Super Agent 写：

```text
/home/agent/state/super-agent/outbox.jsonl
```

编排器读取 `outbox --channel im`，按 `threadId` 找对应话题并回推。

### 9.3 当前限制

- Router + Worker 两段模型
- 通用 Worker 上下文和工具较重
- 单个任务可能 20–40 步
- 长任务期间 DSH 面板/健康检查可能超时
- 需要 Gateway 做 Playbook / Fast Task / 路由分层

## 10. 飞书知识库

知识库：

```text
https://ycnfi1vdyzrs.feishu.cn/wiki/space/7716826296948378574
```

顶层节点：

```text
S_Quanter 项目
https://ycnfi1vdyzrs.feishu.cn/wiki/XnXrw0m68iVlJ1kmF1wcBvqEnBd
```

本地文档：

```text
/home/agent/src/S_Quanter/docs/
```

映射：

```text
docs/feishu-sync.json
```

注意：

- 飞书 Wiki 的 `openchat` 成员类型不支持跨租户外部群
- 外部群只能通过链接分享或逐个外部用户授权
- 知识库是本地 Markdown 的结构化快照，不是自动双向同步

## 11. 运维与故障排查

### 11.1 服务状态

```bash
wsl.exe -d Ubuntu -u root -- systemctl status superagent.service --no-pager
wsl.exe -d Ubuntu -- systemctl list-timers 'dsh-im-health.timer' 'requirements-orchestrator.timer'
```

### 11.2 连接健康

```bash
wsl.exe -d Ubuntu -u root -- systemctl start dsh-im-health.service
tail -20 /home/agent/src/S_Quanter/state/dsh-im-health/health.log
```

健康检查会通过 DSH 管理 RPC 重连离线的飞书/企业微信 bot。

### 11.3 常见问题

| 现象 | 处理 |
|---|---|
| 飞书 WS timeout | 等自动重连；必要时重启 service；检查代理/DNS |
| 企业微信离线 | 调用 `bot.reconnect`；检查企微后台/网络 |
| 面板 401 | 重新取 service.log 最新 token URL |
| 模型 401/ENOTFOUND | 检查 base_url、key、DNS/代理 |
| 话题重复 | 检查 `feature_key` 与 feature-topics.json |
| 外部群不能加机器人 | 开启对外共享并发布版本 |
| 知识库外部群不能加成员 | 飞书限制，改链接分享/单个用户 |

### 11.4 备份

```bash
/home/agent/backups/superagent-pre-github-*
/home/agent/backups/superagent-pre-im/
```

重要运行数据：

```text
/home/agent/.dsh/integrations/
/home/agent/state/super-agent/
/home/agent/src/S_Quanter/ledger/requirements/
```

## 12. 安全

- 当前飞书群和企业微信群默认允许命令执行
- 外部群邀请权限必须只给管理员
- 不要把 API Key、App Secret、Panel Token 提交到 Git
- 不要把 `.credentials.yaml`、`.env`、日志、SQLite 状态库放入仓库
- 知识库外部版只放外部可见内容
- Fast Task 必须使用 worktree、allowed_paths、测试和禁止自动合并

## 13. 改进路线图

详细路线：

```text
docs/ROADMAP-SuperAgent-Gateway.md
```

核心方向：

```text
不改 dsh-super-agent 源码
在现有框架前增加 SuperAgent Gateway
Phase 0  Shadow + Trace
Phase 1  Playbook
Phase 2  TaskSpec + Fast Task + Verifier
Phase 3  Policy Router（规则 + 轻量分类器 + LLM 兜底）
Phase 4  按群灰度切换
Phase 5  Skill 复用与学习型决策
```

## 14. 本地 Git 与后续 GitHub

当前没有 GitHub 推送凭据，仓库保持本地 Git。

首次提交前检查：

```bash
git status
git diff --cached
grep -RIn "sk-\|APP_SECRET\|BOT_TOKEN\|token=" . --exclude-dir=.git
```

确认后再添加远端并推送。
