# DeerFlow 集成与单任务效率改造计划

> 更新时间：2026-12-09  
> 目标：在不修改 `dsh-super-agent` 源码、不中断现有飞书/企业微信链路的前提下，引入 DeerFlow 作为 S_Quanter 的执行后端，并逐步提升单任务完成效率。

## 1. 当前进度

### 已完成

- Docker Desktop 已启用 Ubuntu WSL 集成
- WSL 内存已从 6.8GB 调整到约 12GB
- WSL 内 `docker` / `docker compose` 可用
- DeerFlow 已克隆到：

```text
/home/agent/src/deer-flow
```

- 已创建 DeerFlow `config.yaml`
- 已配置 NASXIXI 模型：

```text
provider: nasxixi
model: deepseek-v4.1-flash
base_url: https://api.nasxixi.cn/v1
```

- 已配置 S_Quanter 挂载：

```text
/home/agent/src/S_Quanter → /mnt/S_Quanter
```

- 已创建 Docker override：

```text
docker/docker-compose.squanter.yaml
```

- 现有 DSH 服务未改动：

```text
superagent.service            active
requirements-orchestrator.timer active
dsh-im-health.timer           active
```

### 当前阻塞

DeerFlow Docker 构建失败：

```text
gateway builder: apt-get update
deb.debian.org bookworm-updates → 502 Bad Gateway
```

原因：Docker build 走 Docker Desktop 的系统代理，当前 Clash 对 `deb.debian.org` 的分流/节点不稳定。

需要处理：

1. 给 `deb.debian.org`、`security.debian.org` 增加 DIRECT 或稳定代理规则
2. 或在 Docker build 中设置 `APT_MIRROR`
3. 或临时关闭 Docker build 代理

当前 DeerFlow 还没有运行容器。

## 2. 关键架构决定

### 不使用 DeerFlow 自带 Feishu channel

继续使用现有 `dsh-im` 作为唯一 IM 入口。

```text
飞书 / 企业微信
  → dsh-im
  → requirements_orchestrator
  → DeerFlow API 适配层
  → DeerFlow Gateway
  → 结果回推 dsh-im
```

原因：

- 同一个飞书机器人不能同时由两套长连接系统消费
- 现有 dsh-im 已有会话、权限、话题、外部群配置
- DeerFlow 只作为执行后端，不接管 IM

### 不修改 dsh-super-agent 源码

- 保留当前 Super Agent 作为 legacy fallback
- 新增外部适配层
- 通过配置和 API 接入
- 可随时回退

## 3. 分阶段计划

### Phase 0：DeerFlow Docker 基线

目标：让 DeerFlow 在本地 Docker 正常启动。

任务：

- 修复 Docker build 的 apt 代理/镜像问题
- 构建 gateway / frontend 镜像
- 启动 nginx / gateway / frontend / redis
- 验证 `http://127.0.0.1:2026`
- 验证 DeerFlow 能调用 NASXIXI 模型
- 验证容器能看到 `/mnt/S_Quanter`

验收：

- `docker compose ps` 全部健康
- DeerFlow 首页可打开
- 模型问答成功
- 容器内可读 S_Quanter

回退：

- `docker compose down`
- 不影响现有 DSH

---

### Phase 1：DeerFlow 与 S_Quanter 工作区

目标：让 DeerFlow 真正能维护 S_Quanter。

任务：

- 确认 `/mnt/S_Quanter` 在 gateway 容器内可见
- 配置 DeerFlow 工作区/线程默认目录
- 验证读文件、改文件、运行命令
- 增加只读/写权限边界

验收：

- DeerFlow 能读取 `README.md`、`AGENTS.md`
- 能在隔离分支/worktree 中修改代码
- 不直接改主分支

---

### Phase 2：dsh-im ↔ DeerFlow 适配层

目标：保留现有 IM，把执行转给 DeerFlow。

新增组件：

```text
tools/deerflow_bridge/
  bridge.py
  route.py
  result_parser.py
  config.json
```

流程：

```text
dsh-im 需求
  → requirements_orchestrator
  → deerflow_bridge
  → DeerFlow Gateway API
  → 轮询/回调结果
  → 飞书话题卡片
```

需要确认：

- DeerFlow API 的任务创建、运行状态、结果读取接口
- 会话/线程映射
- 幂等键
- 失败回退到 Super Agent

验收：

- 一个真实飞书需求能进入 DeerFlow
- 结果能回到原飞书话题
- 失败时能回退 Super Agent
- 不产生重复回复

---

### Phase 3：Shadow 与对比评估

目标：不切换入口，先比较两套执行后端。

任务：

- 新需求同时记录：
  - 当前 Super Agent 路径
  - DeerFlow 路径的预估/影子结果
- 采集：
  - 完成时间
  - 步数
  - 模型调用次数
  - 工具调用次数
  - 成功率
  - 人工介入次数
- 用 20 个真实 S_Quanter 任务做基线

验收：

- 有可比较的 p50 / p95
- 明确 DeerFlow 更适合哪些任务
- 明确失败边界

---

### Phase 4：灰度切换

目标：按群/任务类型逐步切换。

策略：

```text
外部群：先切低风险 Playbook / 查询任务
内部话题群：先切代码修复任务
复杂任务：继续 Super Agent
```

开关：

```json
{
  "execution_backend": "legacy|deerflow|shadow"
}
```

回退：

- 单开关恢复 legacy
- 保留 Super Agent 服务

---

### Phase 5：Playbook、TaskSpec 与经验复用

目标：不把所有任务都交给通用 Agent。

顺序：

```text
固定流程 → Playbook
明确代码任务 → TaskSpec + Fast Worker
模糊任务 → DeerFlow / Super Agent
```

沉淀：

- 成功任务进入 Skill / Playbook 库
- 失败任务记录失败分类
- 重复任务直接复用执行脚本

---

### Phase 6：决策模型

先做级联路由：

```text
规则
→ 轻量分类器
→ LLM 低置信兜底
→ legacy/ask 安全回落
```

后期再评估：

- 上下文 bandit
- Decision Transformer
- JEPA / 世界模型

不把 JEPA 作为第一版前置条件。

## 4. 当前优先动作

1. 修复 Docker build 的 Debian apt 代理/镜像
2. 完成 DeerFlow Docker 启动
3. 验证 NASXIXI 模型和 `/mnt/S_Quanter`
4. 写 `deerflow_bridge` 最小适配器
5. 选 3 个低风险任务做飞书端到端验证

## 5. 风险

| 风险 | 对策 |
|---|---|
| Docker build 网络失败 | 修复 Clash 规则或使用 APT_MIRROR |
| 飞书机器人双连接冲突 | 不使用 DeerFlow 自带 Feishu channel |
| DeerFlow 直接改主分支 | 强制 worktree/分支，禁止自动合并 |
| 结果重复回复 | requirement_id 幂等键、单一发布源 |
| 新系统不稳定 | shadow + legacy fallback |
| 资源不足 | WSL 12GB，必要时提高 Docker 限制 |
| 成本上升 | 规则优先、轻量路由、模型分层 |

## 6. 回退方案

```bash
# 停止 DeerFlow
docker compose -p deer-flow-dev \
  -f docker/docker-compose-dev.yaml \
  -f docker/docker-compose.squanter.yaml down

# 恢复 IM 入口
# 保持 requirements_orchestrator 的 super-agent emit 路径不变
```

当前阶段，任何 DeerFlow 故障都不应影响现有飞书/企业微信链路。
