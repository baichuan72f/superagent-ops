# SuperAgent Gateway 路线图

> 目标：在不修改 `dsh-super-agent` 源码、不中断现有飞书/企业微信链路的前提下，为单任务执行增加 Playbook、Fast Task 和策略路由能力，最终按指标无缝切换入口。

## 1. 边界

### 做

- 在现有 `requirements_orchestrator` 前面增加独立的 SuperAgent Gateway
- 保留现有 `super-agent emit` / `outbox` 链路作为 legacy fallback
- 增量增加固定流程 Playbook
- 增量增加 TaskSpec + 外部执行器
- 增加路由决策、trace、指标和灰度开关
- 所有新能力默认关闭，可一键回退

### 不做

- 不修改 `dsh-super-agent` 源码
- 不修改 DSH Task Runtime
- 不一次性替换当前入口
- 不让 Fast Task 直接改主分支
- 不把未经确认的任务类型自动切到新路径

## 2. 目标架构

```text
飞书 / 企业微信
  → dsh-im
  → requirements_orchestrator
  → SuperAgent Gateway
      ├─ Playbook Runner
      ├─ Fast Task
      └─ Legacy Adapter（现有 super-agent emit）
  → Result Publisher（飞书话题 / 企业微信 / outbox）
```

## 3. 分阶段路线

### Phase 0：基线、Trace 与 Shadow

**目标**：先知道时间花在哪里，不改变任何行为。

交付：

- 记录当前任务从入群到回执、到完成、到回推的耗时
- 记录模型调用次数、工具调用次数、步数、token
- Shadow Gateway 只生成路由建议，不执行
- 输出 `state/superagent-gateway/shadow.jsonl`

验收：

- 现有飞书/企业微信链路零变化
- 20 个真实任务有完整 trace
- 可以按任务类型统计 p50 / p95

回退：

- 关闭 Shadow 采集即可，无外部影响

---

### Phase 1：Gateway 骨架 + 低风险 Playbook

**目标**：固定流程不再进入通用 Agent。

首批 Playbook：

```text
repo.status
repo.diff
feishu.wiki_member_add
feishu.docs_sync
git.create_branch
```

交付：

- 独立 `tools/superagent_gateway/`
- `mode=legacy` 默认配置
- Playbook 注册表、参数校验、执行日志
- 失败自动回退 legacy
- 结果发布器统一格式

验收：

- 5 个 Playbook 可重复执行
- 失败时能明确回退 legacy
- 不产生重复话题、重复回复
- 单次 Playbook 执行 p95 < 30 秒

回退：

- `mode=legacy`

---

### Phase 2：TaskSpec + Fast Task

**目标**：明确代码任务从“开放式 Agent”降到“一次编译 + 有界执行”。

交付：

- TaskSpec schema
- 需求 → TaskSpec 编译器（一次模型调用）
- git worktree 隔离执行
- 验收命令执行器
- 失败分类与最多一次修复
- 结果卡片：分支、diff、测试、耗时

约束：

```text
max_steps: 8
max_seconds: 180
max_repairs: 1
allowed_paths 白名单
禁止直接改 main
```

验收：

- 简单任务完成时间 p50 < 2 分钟
- 失败任务 100% 可回退 legacy
- 验收失败不会标记成功
- 不污染主工作区

回退：

- 关闭 `fast_task.enabled`

---

### Phase 3：Policy Router

**目标**：用低成本级联路由替代人工指定路径。

```text
Level 0：确定性规则
Level 1：轻量分类器（TF-IDF / 线性模型）
Level 2：LLM 低置信兜底
Level 3：legacy / ask 安全回落
```

交付：

- 路由特征与标签规范
- Shadow 数据训练集
- Policy Router 服务
- 置信度阈值
- 路由 trace 与人工纠错入口

验收：

- 80% 请求不调用大模型路由
- 路由自身 p95 < 100ms
- 低置信请求全部回落 legacy/ask
- 路由错误可回放、可修正

回退：

- `router.mode=legacy` 或固定规则

---

### Phase 4：灰度切换与入口替换

**目标**：按群、按任务类型逐步切换，而不是一刀切。

交付：

- 每个群的路由配置
- Playbook / Fast / Legacy 灰度比例
- 一键回退开关
- 结果一致性对比
- 运维看板：成功率、回退率、耗时

验收：

- 一个群先切 Playbook
- 一个群再切 Fast
- 失败率不高于 legacy
- 用户无感，不重复回复

回退：

- 任意群恢复 `legacy`

---

### Phase 5：经验复用与学习型决策

**目标**：成功流程沉淀，决策从规则走向学习。

交付：

- Skill / Playbook 自动沉淀
- 成功/失败案例库
- 上下文 bandit 探索
- Decision Transformer / 价值模型评估
- JEPA / 世界模型研究跟踪

验收：

- 高频任务 Playbook 覆盖率持续提升
- 路由 LLM 调用比例下降
- 单任务 p95 持续下降

## 4. 核心数据结构

### TaskSpec

```json
{
  "version": 1,
  "goal": "...",
  "workspace": "/home/agent/src/S_Quanter",
  "task_type": "code_repair",
  "allowed_paths": ["..."],
  "steps": [],
  "acceptance": [],
  "budget": {
    "max_steps": 8,
    "max_seconds": 180,
    "max_repairs": 1
  },
  "risk": "low"
}
```

### RouteDecision

```json
{
  "route": "playbook|fast|legacy|ask",
  "confidence": 0.82,
  "playbook_id": "feishu.wiki_member_add",
  "reason": "...",
  "fallback": "legacy"
}
```

### Trace

```text
requirement_id
route
confidence
model_calls
tool_calls
steps
wall_ms
fallback
outcome
```

## 5. 指标

```text
进群 → 回执 p50 / p95
进群 → 任务开始 p50 / p95
任务完成 p50 / p95
任务成功率
模型调用次数
工具调用次数
平均步数
重试率
legacy 回退率
人工介入率
路由准确率
路由成本 / 千次
```

目标：

```text
固定流程：10～30 秒
明确代码任务：1～3 分钟
80% 请求不调用大模型路由
所有失败可回退 legacy
```

## 6. 风险与对策

| 风险 | 对策 |
|---|---|
| 路由误判 | 置信度阈值 + legacy 回落 |
| Fast Task 改坏代码 | worktree + allowed_paths + 测试 + 不自动合并 |
| 重复回复 | requirement_id 幂等键 + 单一发布源 |
| 新链路不稳定 | 影子模式 + 按群灰度 |
| 模型成本上升 | 规则优先、轻量分类器、LLM 仅兜底 |
| 回退不彻底 | 单开关 `mode=legacy` |

## 7. 第一个可执行切片

```text
Phase 0 + Phase 1
```

具体动作：

1. 新建 `tools/superagent_gateway/`
2. 默认 `mode=legacy`
3. 实现 Shadow trace
4. 实现 3 个 Playbook
5. 失败自动回退
6. 跑 20 个真实任务对比

这个切片不改现有入口，不修改 `dsh-super-agent`，验证通过后再进入 Phase 2。
