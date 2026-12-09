# SuperAgent Ops

本仓库记录我们基于 DSH + Super Agent + 飞书/企业微信搭建的需求编排与执行环境。

## 重要边界

本仓库**不包含**：

- `dsh-super-agent` 源码
- `@xmanrui/dsh-im` 源码
- `node_modules`
- DSH 会话、日志、状态库、附件
- 任何 APP Secret、Bot Token、API Key、登录 Token

只保存：

- 我们自己的 profile 配置
- 需求编排器与健康检查脚本
- systemd 服务定义
- Better Notes 项目文档
- 飞书知识库映射
- 架构手册和改进路线图

## 目录

```text
config/
  dsh/                 DSH superagent profile 配置副本
  orchestrator/        requirements orchestrator 配置
scripts/
  requirements_orchestrator.py
  test_requirements_orchestrator.py
  dsh_im_health.py
systemd/               systemd service / timer 定义
docs/
  better-notes/        S_Quanter Better Notes 文档
  feishu-sync.json     本地文档 ↔ 飞书 Wiki 映射
  ROADMAP-SuperAgent-Gateway.md
HANDBOOK.md            完整手册
```

## 快速索引

- 系统架构、部署、运维、安全：见 [HANDBOOK.md](HANDBOOK.md)
- 后续改造路线：见 [docs/ROADMAP-SuperAgent-Gateway.md](docs/ROADMAP-SuperAgent-Gateway.md)
- S_Quanter 项目文档：见 [docs/better-notes/](docs/better-notes/)

## 当前状态

- WSL Ubuntu + systemd 运行 `superagent` profile
- DSH Web：`127.0.0.1:3083`
- 飞书机器人：`量化进步社`
- 企业微信机器人：已接入
- 需求编排器：每分钟采集、语义分类、建话题、派发 Super Agent
- 飞书知识库：`Smallquant自进化手册`
- 单任务效率改造：准备进入 SuperAgent Gateway Phase 0 + Phase 1

## 本地 Git

当前没有 GitHub 推送凭据，仓库先保持本地 Git。后续推送前先检查：

```bash
git remote -v
git status
```

并再次确认没有提交 `.credentials.yaml`、`.env`、Token、日志和数据库。
