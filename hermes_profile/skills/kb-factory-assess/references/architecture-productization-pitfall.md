# 架构产品化陷阱：不要用 CLI 替代 Agent

## 发生了什么

v0.6 讨论中，Agent 错误地理解了产品化方向，写了 `pipeline_runner.py` + `ai-kb` CLI 来替代 Hermes Agent 的编排工作。

用户立即纠正："不对啊，我原先设计的整体架构是Hermes作为那个入口和分析层，知识库作为底层，然后让Hermes来根据指令来调动搜索，和分析出推送结果。采用的是agentic rag技术。"

## 正确的架构

```
用户 → Hermes Agent (kb_engineer profile) → 27 个工具
         │
         ├─ 建库模式：Agent 按 Pipeline Checklist 推进 Stage
         └─ 问答模式（Agentic RAG）：
              Agent 分析问题 → 分解子查询 → 多轮检索 → 评估 → 合成 → 验证 → 返回
```

## 错误的做法（已删除）

❌ `kb_harness/pipeline_runner.py` — 规则引擎替代 Agent 编排
❌ `bin/ai_kb_cli.py` — CLI 替代 Hermes 入口
❌ `pyproject.toml` 中 `[project.scripts] ai-kb` 入口

这些文件在 2026-07-04 已被删除并回滚。

## 正确的产品化路径

| 错误 | 正确 |
|---|---|
| 写 CLI 工具替代 Agent | 打包 kb_engineer profile 为可分发单元 |
| 内置规则引擎推进流程 | Agent 继续用 SOUL.md + Skills 推进 |
| argparse 做用户界面 | Hermes 本身就是界面 |
| pip install 后 `ai-kb build` | 装 Hermes → 加载 profile → 对话建库 |

## v0.6 正确的事

1. 完善 SOUL.md（已做：加入 Agentic RAG 章节）
2. 补全 Skills（已做：agentic-retrieval-skill.md）
3. Profile 打包 + 安装指南（待做）
4. GitHub README（待做）

## 核心原则

**Agent 是产品，不是负担。** 用户不需要看到 Stage Contract、Pipeline Checklist、execution_log。用户只需要对话。Agent 在背后调度一切。
