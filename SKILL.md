---
name: superagent-ops
description: 部署、运维和排查 DSH Super Agent + 飞书/企业微信 + 需求编排器环境。适用于在 WSL2 中恢复 superagent profile、配置 dsh-im、运行需求采集、管理飞书知识库、检查 Super Agent outbox，以及按 Gateway 路线图做增量改造。
version: 2026-12-09
---

# superagent-ops

> 人类入口见 `README.md`，完整背景见 `HANDBOOK.md`，改造路线见 `docs/ROADMAP-SuperAgent-Gateway.md`。

## 何时使用

- 需要在 WSL2 恢复 `superagent` profile
- 飞书/企业微信机器人不响应或频繁重连
- 需求编排器没有采集/建话题/回推
- 需要检查 Super Agent 状态、outbox、任务
- 需要重新部署 systemd 服务或 timer
- 需要同步 S_Quanter Better Notes 到飞书知识库
- 要开始 Gateway 的 Playbook / Fast Task 增量改造

## 安全边界

1. 本仓库不含 Super Agent 源码、`node_modules`、凭据、日志、SQLite 状态库。
2. 不要从本仓库推断真实密钥；只使用 DSH 凭据服务中已经存在的引用。
3. 修改服务前先看 `systemctl status`，备份 `/home/agent/.dsh/integrations/` 和 `/home/agent/state/super-agent/`。
4. 外部群当前开放命令执行，邀请权限必须由管理员控制。
5. Fast Task 必须使用 worktree、allowed_paths、验收命令，禁止直接改 main。
6. 不要把 Panel Token、APP Secret、Bot Token、API Key 写入文件或提交 Git。

## 仓库地图

```text
README.md                 人类快速入口
HANDBOOK.md               完整架构、部署、运维、故障排查
config/dsh/               DSH profile 配置副本
config/orchestrator/      需求编排器配置
scripts/                  Python 脚本
systemd/                  systemd 单元
docs/better-notes/        S_Quanter 项目文档
docs/feishu-sync.json     本地文档 ↔ 飞书 Wiki 映射
docs/ROADMAP-SuperAgent-Gateway.md
```

## 运行环境

```text
WSL Ubuntu
systemd enabled
Node.js >= 22.19
pnpm
Python 3
DSH 0.2.2-rc.1
dsh-super-agent 0.18.2
@xmanrui/dsh-im 5.12.0
```

关键路径：

```text
DSH_HOME=/home/agent/.dsh
profile=/home/agent/.dsh/profiles/superagent
super-agent data=/home/agent/state/super-agent
orchestrator=/home/agent/src/S_Quanter/tools/requirements_orchestrator
```

## 恢复部署顺序

### 1. 检查基础环境

```bash
wsl.exe -d Ubuntu -- bash -lc "node -v && pnpm -v && python3 -V && dsh -V"
```

### 2. 安装 DSH 插件

```bash
wsl.exe -d Ubuntu -- bash -lc "dsh plugin --profile superagent add github:TianzeLuo/dsh-super-agent"
wsl.exe -d Ubuntu -- bash -lc "dsh plugin --profile superagent add -w @xmanrui/dsh-im"
```

### 3. 恢复 profile 配置

把 `config/dsh/cordis.patch.yml` 放到：

```text
/home/agent/.dsh/profiles/superagent/cordis.patch.yml
```

按目标机器修改：

- `webserver.port`
- `super-agent.dataDir`
- provider `baseURL`
- 模型名

验证：

```bash
wsl.exe -d Ubuntu -- bash -lc "dsh --profile superagent --dump-config >/tmp/superagent.yml"
```

### 4. 恢复 systemd

```bash
wsl.exe -d Ubuntu -u root -- cp systemd/superagent.service /etc/systemd/system/
wsl.exe -d Ubuntu -u root -- cp systemd/requirements-orchestrator.service /etc/systemd/system/
wsl.exe -d Ubuntu -u root -- cp systemd/requirements-orchestrator.timer /etc/systemd/system/
wsl.exe -d Ubuntu -u root -- cp systemd/dsh-im-health.service /etc/systemd/system/
wsl.exe -d Ubuntu -u root -- cp systemd/dsh-im-health.timer /etc/systemd/system/
wsl.exe -d Ubuntu -u root -- systemctl daemon-reload
wsl.exe -d Ubuntu -u root -- systemctl enable --now superagent.service requirements-orchestrator.timer dsh-im-health.timer
```

### 5. 恢复编排器

把脚本放到：

```text
/home/agent/src/S_Quanter/tools/requirements_orchestrator/orchestrator.py
/home/agent/src/S_Quanter/tools/dsh_im_health.py
```

把配置放到：

```text
/home/agent/src/S_Quanter/tools/requirements_orchestrator/config.json
```

修改目标环境中的：

- `intake_group_ids`
- `topic_group_id`
- `bot_config`
- `credentials`
- `super_agent.data_dir`

运行验证：

```bash
wsl.exe -d Ubuntu -- bash -lc "python3 /home/agent/src/S_Quanter/tools/requirements_orchestrator/orchestrator.py --discover"
wsl.exe -d Ubuntu -- bash -lc "python3 /home/agent/src/S_Quanter/tools/requirements_orchestrator/orchestrator.py --once --dry-run"
```

### 6. 验证飞书/企业微信

```bash
wsl.exe -d Ubuntu -u root -- systemctl start dsh-im-health.service
wsl.exe -d Ubuntu -- tail -20 /home/agent/src/S_Quanter/state/dsh-im-health/health.log
```

看面板最新 token：

```bash
wsl.exe -d Ubuntu -u root -- bash -lc "grep -o 'http://[^ ]*' /home/agent/state/super-agent/service.log | tail -1"
```

## 日常检查

```bash
wsl.exe -d Ubuntu -- systemctl list-timers 'requirements-orchestrator.timer' 'dsh-im-health.timer'
wsl.exe -d Ubuntu -- journalctl -u requirements-orchestrator.service -n 50 --no-pager
wsl.exe -d Ubuntu -- bash -lc "node /home/agent/.dsh/profiles/superagent/node_modules/dsh-super-agent/bin/super-agent.mjs status --project /home/agent/src/S_Quanter --data-dir /home/agent/state/super-agent"
```

编排器状态：

```bash
wsl.exe -d Ubuntu -- bash -lc "python3 /home/agent/src/S_Quanter/tools/requirements_orchestrator/orchestrator.py --status"
```

## 故障优先判断

| 现象 | 第一检查 |
|---|---|
| 飞书无响应 | `dsh-im-health` 日志、Feishu WS 状态、服务是否重启 |
| 企业微信无响应 | `dsh-im/wecom` 管理 RPC 状态、`bot.reconnect` |
| 面板 401 | 重新从 `service.log` 取 token URL |
| 模型 401/ENOTFOUND | `api.nasxixi.cn` 拼写、Key、DNS/代理 |
| 没建话题 | `intake_group_ids`、模型分类、`feature-topics.json` |
| 结果不回推 | `outbox.jsonl`、`super_agent_thread` 映射、`sent_outbox_ids` |
| 外部群不能加机器人 | 飞书应用「对外共享」是否发布 |
| 外部群不能加 Wiki 成员 | 飞书跨租户限制，改链接分享/单用户授权 |

## 变更原则

- 先 Shadow，再 Playbook，再 Fast Task，最后换入口
- 默认 `mode=legacy`
- 每次只改一条链路
- 保留一键回退
- 先写测试，再改运行配置
- 不直接修改 `dsh-super-agent` 源码
- 不在主分支上直接跑 Fast Task

## 推荐阅读

1. `README.md`
2. `HANDBOOK.md`
3. `docs/ROADMAP-SuperAgent-Gateway.md`
4. `docs/better-notes/00. 顶层...`
