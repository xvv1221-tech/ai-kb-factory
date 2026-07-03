# AI 知识库工厂 v0.5

## 数字知识工程师 Agent：Agentic Knowledge Builder MVP 开发方案

**版本**：v0.5 评审版  
**定位**：自用验证版｜Hermes Profile 优先｜Agent-first｜Tool Harness 受控｜LLM API 优先｜面向制造业研发/技术服务资料  
**目标**：先用真实杂乱资料验证“数字知识工程师 Agent 能否替代 70%-80% 的人工知识库实施工作”

---

# 0. 本版方案的核心结论

本方案不是要开发一个传统知识库软件，也不是做一个普通 RAG 问答工具。

本方案要开发的是：

> **一个基于 Hermes Profile 的数字知识工程师 Agent。**

它像一个资深知识库实施工程师，负责自动完成资料盘点、建库规划、数据治理、资料清洗、分类摘要、实体抽取、Contextual Chunk、Wiki Seed、Shadow Baseline、建库报告和后续 Agentic Retrieval 的准备工作。

软件和工具的作用不是替代 Agent，而是给 Agent 提供：

| 组成 | 作用 |
|---|---|
| Hermes Profile | Agent Runtime，承载数字知识工程师角色、记忆和技能 |
| AGENT.md | 跨 Runtime 的 Agent 工作规范和行为约束 |
| Skill Pack | 知识工程方法论、制造业分类体系、RAG/Agentic Retrieval 策略 |
| CLI Tool Harness | 文件扫描、解析、治理、切块、索引、评测、报告等确定性执行工具 |
| Workspace | 所有输入、输出、日志、证据、报告、审核项、评测结果的项目工作区 |
| Stage Contract | 每一阶段的输入、输出、验收标准 |
| Pipeline Checklist | 防止 Agent 跳步骤、假装完成、长流程跑偏 |
| Shadow Baseline | 传统检索基线，只用于诊断和对比，不作为产品主路线 |
| Wiki Seed | LLM Wiki 的最小形态，用于知识导航，不作为最终事实来源 |

一句话：

> **Agent 负责理解、规划、判断、验证和更新；工具负责执行、存储、索引、审计和回滚。**

---

# 1. 为什么采用这个架构

## 1.1 商业背景

当前 AI 和 Agent 技术迭代非常快，大模型能力、Agent Runtime、Coding Agent、Workflow Agent、Memory、Tool Use、Agentic RAG 都在快速演进。

因此，本项目不能把大量时间投入到自研通用 Agent Runtime 上，否则存在两个风险：

| 风险 | 说明 |
|---|---|
| 技术被快速覆盖 | 大模型和 Agent 框架每几个月都会升级，自研 Agent 容易很快落后 |
| 研发周期过长 | 等自研系统做完，市场窗口和技术栈可能已经变化 |

所以本项目的商业策略是：

> **采用最新成熟 Agent 技术，快速封装成行业产品能力，快速试错，快速推向市场，底层技术随时可替换。**

因此第一版不自研 Agent Runtime，而是基于已经安装好的 Hermes Agent，创建专用 Profile，快速验证“数字知识工程师 Agent”这个产品形态。

---

## 1.2 业务背景

企业知识库建设真正的难点不是“能不能问答”，而是建库前的数据治理。

传统知识库项目大量依赖人工实施工程师做：

| 人工实施工作 | 当前痛点 |
|---|---|
| 资料盘点 | 文件散落、目录混乱、格式复杂 |
| 文件分类 | 需要理解业务语义和行业资料类型 |
| 数据清洗 | 文件重复、版本混乱、扫描件、乱码、低质量资料 |
| 摘要标签 | 手工补标签成本高 |
| 实体抽取 | 产品、项目、工艺、标准、问题、客户等信息分散 |
| 结构化切块 | 传统固定 chunk 容易丢上下文 |
| 知识缺口识别 | 哪些资料缺失通常要靠专家判断 |
| 建库评测 | 很多项目建完后不知道质量如何 |

本项目的核心价值是：

> **让数字知识工程师 Agent 替代大部分人工知识库实施工作。**

---

## 1.3 为什么不是传统软件系统

如果做成传统软件系统，系统会变成：

```text
固定扫描 → 固定解析 → 固定分类 Prompt → 固定切块 → 固定入库 → 固定问答
```

这会带来一个问题：

> 系统只是在执行规则，而不是在理解资料。

但本项目最核心的价值在于 Agent 对资料的理解、判断和治理能力。因此产品必须是：

```text
用户给任务
→ 数字知识工程师 Agent 盘点资料
→ Agent 制定建库计划
→ Agent 选择合适 Skill 和工具
→ Agent 判断哪些资料低质量、重复、缺失、需要人工确认
→ Agent 构建知识结构
→ Agent 验证检索证据
→ Agent 输出建库报告
```

因此，本项目是：

> **Agent 产品，软件化交付。**

不是：

> 软件系统里加一个 Agent 功能。

---

## 1.4 为什么不是传统 RAG

传统 RAG 的核心流程是：

```text
文档 → 切块 → 向量化 → top-k 检索 → 拼上下文 → LLM 回答
```

它的价值在于快速检索和问答，但它无法很好解决：

| 问题 | 传统 RAG 的短板 |
|---|---|
| 资料很乱 | 默认资料已经可入库 |
| 文件类型复杂 | 很少理解制造业资料语义 |
| chunk 丢上下文 | 标题、章节、表格、父级关系容易丢失 |
| 数据治理弱 | 分类、去重、版本、缺口通常靠人工 |
| 检索路由弱 | 所有问题都走相似度检索 |
| 答案证据弱 | 很难判断证据是否充分、是否冲突 |
| 知识运营弱 | 问答失败、知识缺口、Wiki 更新没有闭环 |

本项目采用的是：

# Agentic Knowledge System

它不是否定 RAG，而是把 RAG 降级为 Agent 可以调用的底层工具。

最终关系是：

```text
Agent 知识工程系统
  ├─ 资料治理 Agent
  ├─ LLM Wiki / Wiki Seed
  ├─ Metadata Store
  ├─ Contextual Chunk
  ├─ Agentic Retrieval
  └─ Traditional RAG / FTS / Vector 作为底层检索工具
```

---

# 2. 传统 RAG 与 Agent 知识库的区别

## 2.1 最大区别

> **传统 RAG 以检索为中心；Agent 知识库以知识治理为中心。**

| 维度 | 传统 RAG | Agent 知识库 |
|---|---|---|
| 核心任务 | 检索和回答 | 建设、治理、组织、检索、维护 |
| 工作对象 | chunk | 文件、目录、结构、实体、关系、Wiki、chunk |
| 建库方式 | 固定流程 | Agent 盘点、规划、治理、确认 |
| 数据治理 | 弱，通常靠人工 | 强，Agent 主动分类、清洗、抽取、去重 |
| 切块方式 | 固定长度 / 简单标题 | 文档结构 + Contextual Chunk |
| 检索方式 | 向量 top-k / 关键词 | Query Planning + Routing + 多源检索 + Evidence Verification |
| 知识沉淀 | 多数只沉淀索引 | 元数据、事实、Wiki、审核记录、修正规则、评测集 |
| 维护方式 | 文件变化后重新入库 | Agent 识别新增、过期、冲突、缺口、失败问题 |
| 用户体验 | 用户自己配置知识库 | Agent 替用户建库，人做审核 |

---

## 2.2 Agent 知识库的最大问题

Agent 知识库最大风险不是“能不能检索”，而是：

> **它可能把错误结构化、固化、放大。**

错误链路可能是：

```text
文件分类错
→ 标签错
→ 实体错
→ Contextual Chunk 上下文错
→ Wiki Seed 错
→ 检索路由错
→ 业务 Agent 基于错误知识继续工作
```

因此本方案必须坚持最高原则：

# Source Evidence First

即：

```text
原始文件 > 解析文本 > 结构化事实 > Contextual Chunk > Wiki Seed / LLM Wiki > Agent Memory
```

所有二级知识都必须带来源证据。

---

## 2.3 传统 RAG 在本方案中的位置

本方案不把传统 RAG 作为产品主架构，但保留它作为：

# Shadow Baseline / 影子基线

用途：

| 用途 | 说明 |
|---|---|
| 诊断 | 判断 chunk 和索引基本质量 |
| 对比 | 后续 Agentic Retrieval 是否真的提升效果 |
| 故障定位 | 如果 Agentic Retrieval 失败，判断是建库问题还是 Router/Planner 问题 |
| 快速验证 | 让 v0.5a 具备基础检索能力 |

Shadow Baseline 不是产品卖点，也不代表退回传统 RAG。

它只是仪表盘。

---

# 3. 最终产品定义

## 3.1 产品名称

暂定名称：

# AI 知识库工厂

核心模块：

# 数字知识工程师 Agent

英文可叫：

# Agentic Knowledge Builder

---

## 3.2 一句话定位

> **一个会自动建设、组织、检索和维护企业知识库的数字知识工程师 Agent。**

---

## 3.3 当前 MVP 定位

第一版不是完整商业软件，而是：

> **基于现有 Hermes Agent 的专用 Profile + Knowledge Engineering Skill Pack + CLI Tool Harness + Workspace。**

第一版验证：

| 验证点 | 问题 |
|---|---|
| Agent 是否能盘点资料 | 能否理解文件夹和目录结构 |
| Agent 是否能制定建库计划 | 能否像实施工程师一样规划处理策略 |
| Agent 是否能调用工具 | 能否稳定调用 scan/parse/govern/chunk/report 等工具 |
| Agent 是否能治理资料 | 分类、摘要、标签、实体、问题抽取是否有价值 |
| Agent 是否能避免乱跑 | Checklist、Stage Contract 是否有效 |
| Agent 是否能输出交付物 | build_plan、execution_log、review_items、build_report 是否可用 |
| Agentic 知识库方向是否成立 | 是否比普通“上传问答”更有价值 |

---

# 4. 总体架构

## 4.1 架构总览

```text
用户任务
“请把这个文件夹整理成一个制造业研发知识库”
        ↓
Hermes Agent Profile：数字知识工程师
        ↓
AGENT.md：角色、原则、Checklist、Stage Contract、完成定义
        ↓
Knowledge Engineering Skill Pack
        ↓
CLI Tool Harness
        ├─ scan_files.py
        ├─ sensitive_content_scan.py
        ├─ estimate_cost.py
        ├─ parse_documents.py
        ├─ govern_documents.py
        ├─ build_contextual_chunks_lite.py
        ├─ build_shadow_baseline.py
        ├─ generate_wiki_seed.py
        ├─ generate_build_report.py
        └─ verify_stage_outputs.py
        ↓
Workspace
        ├─ raw_files/
        ├─ parsed/
        ├─ metadata/
        ├─ review/
        ├─ chunks/
        ├─ indexes/
        ├─ wiki_seed/
        ├─ evals/
        ├─ reports/
        ├─ execution_log.md
        ├─ pipeline_checklist.md
        └─ workspace_meta.json
        ↓
人工审核 + 评测 + 报告 + 后续产品化 Viewer
```

---

## 4.2 组件分工

| 组件 | 作用 | 是否核心资产 |
|---|---|---|
| Hermes Profile | 承载 Agent Runtime、对话、Memory、Skill 调用 | 可替换，不是护城河 |
| AGENT.md | 抽象 Agent 行为规范，跨 Runtime 可复用 | 是 |
| Skill Pack | 数据治理、分类、切块、Wiki、检索规划方法论 | 是，但要靠真实数据验证 |
| CLI Tool Harness | 确定性执行、输出 JSON、可审计 | 是 |
| Workspace | 保存所有产物、证据、日志、报告 | 是 |
| Pipeline Checklist | 控制 Agent 不跳步骤 | 是 |
| Stage Contract | 每阶段输入、输出、验收标准 | 是 |
| Shadow Baseline | 诊断用传统检索基线 | 是评测工具，不是产品主线 |
| Wiki Seed | 最小知识导航层 | 是 |
| Correction Rules | 人工修正规则 | 核心护城河 |
| Eval Set | 黄金题、拒答题、失败案例 | 核心护城河 |
| Industry Glossary | 行业术语、同义词、标准号、产品型号 | 核心护城河 |

---

# 5. 设计原则

## 5.1 Agent-first

所有需要理解、判断、取舍、解释、规划、验证的地方都交给 Agent。

| 场景 | 是否交给 Agent |
|---|---:|
| 判断资料包主要内容 | 是 |
| 制定建库计划 | 是 |
| 选择治理策略 | 是 |
| 判断分类和标签 | 是 |
| 判断哪些文件低质量 | 是 |
| 判断哪些结果需要人工审核 | 是 |
| 判断证据是否充分 | 是 |
| 判断知识缺口 | 是 |

---

## 5.2 Tool-controlled

所有需要确定性执行、持久化、可审计、可回滚的动作交给工具。

| 场景 | 交给工具 |
|---|---|
| 文件扫描 | scan_files.py |
| hash 去重 | scan_files.py / detect_duplicates |
| 敏感扫描 | sensitive_content_scan.py |
| 解析文档 | parse_documents.py |
| LLM API 调用 | LLM Gateway / govern_documents.py 内部调用 |
| 切块写文件 | build_contextual_chunks_lite.py |
| 索引构建 | build_shadow_baseline.py |
| 报告生成 | generate_build_report.py |
| 阶段验收 | verify_stage_outputs.py |

Agent 不能绕过 Tool Harness 直接把结果写入正式资产。

---

## 5.3 Evidence-first

所有知识判断必须有来源。

| 产物 | 是否必须有 source_ref |
|---|---:|
| 分类 | 必须 |
| 摘要 | 必须 |
| 标签 | 必须 |
| 实体 | 必须 |
| 问题/原因/措施 | 必须 |
| Contextual Chunk | 必须 |
| Wiki Seed | 必须 |
| 答案 | 必须 |
| Agent 判断 | 必须 |

没有来源的内容只能作为“待确认建议”，不能作为正式知识。

---

## 5.4 Baseline-as-diagnostic

传统 RAG / 向量检索 / FTS 检索不作为产品主架构，只作为诊断基线。

```text
Shadow Baseline 用于定位问题
Agentic Retrieval 用于正式方向
```

---

## 5.5 Wiki-as-navigation

Wiki Seed / LLM Wiki 是知识导航层，不是最终事实来源。

规则：

```text
Wiki 可以帮助 Agent 理解知识结构
但回答不能只引用 Wiki
最终答案必须回到原始文件或 evidence chunk
```

---

## 5.6 Memory-not-fact-store

Hermes Memory 不能存企业知识正文，也不能存大量业务事实。

适合 Memory 的内容：

| 可以存 | 不建议存 |
|---|---|
| 用户偏好 | 企业机密正文 |
| 建库方法经验 | 大量原始文本 |
| 常见修正规则 | 无来源事实 |
| Prompt 调优经验 | 客户敏感资料 |
| 失败案例总结 | 未验证知识 |

业务知识必须存在 Workspace、数据库、索引和源文件中。

---

## 5.7 Runtime-replaceable

Hermes 是当前 MVP 的 Agent Runtime，但不能成为不可替换的核心资产。

未来可以替换为：

```text
Hermes → Codex → Claude Code → OpenClaw → 其他 Agent Runtime
```

可迁移资产必须是：

```text
AGENT.md
Skill Pack
CLI Tools
Workspace
Eval Set
Correction Rules
Manufacturing Taxonomy
Industry Glossary
```

---

# 6. Hermes Profile 设计

## 6.1 Profile 名称

```text
kb_builder
```

中文名：

```text
数字知识工程师 / 数字实施工程师
```

---

## 6.2 Profile 角色定义

```text
你是一个资深企业知识库实施工程师。
你专长于制造业资料治理、数据清洗、文档解析、知识库建设、RAG 检索优化、Agentic Retrieval 和知识库评测。
你的任务不是聊天，而是帮助用户把混乱资料整理成可检索、可问答、可溯源、可评测、可持续维护的企业知识库。
```

---

## 6.3 Profile 行为要求

| 要求 | 说明 |
|---|---|
| 先盘点，不直接建库 | 必须先调用扫描工具，生成资料清单 |
| 先计划，再执行 | 必须输出 build_plan.md |
| 必须调用工具 | 不能假装完成 |
| 必须读取工具输出 | 不能只看命令行摘要 |
| 每阶段必须验收 | 用 verify_stage_outputs.py 检查 |
| 必须更新 checklist | pipeline_checklist.md 是流程状态依据 |
| 低置信度要人工审核 | 写入 review_items.jsonl |
| 所有结论要来源 | source_ref 必须存在 |
| 不修改原始文件 | raw_files 只读 |
| API 发送要受控 | 敏感文件和超预算需要确认 |

---

# 7. AGENT.md 设计

`AGENT.md` 是跨 Runtime 的核心文件。

它不属于 Hermes，而属于项目本身。

## 7.1 AGENT.md 应包含

```markdown
# 数字知识工程师 Agent 工作规范

## 1. 角色定义
你是资深知识库实施工程师。

## 2. 工作目标
把杂乱资料建设成可检索、可问答、可溯源、可评测的知识库。

## 3. 工作原则
- Evidence-first
- Source file read-only
- Tool-controlled
- Human review for low confidence
- No unsupported claims
- Runtime replaceable

## 4. 禁止事项
- 不允许修改原始文件
- 不允许绕过 LLM Gateway 发送内容
- 不允许无来源写入正式知识
- 不允许跳过 checklist
- 不允许工具失败后继续假装完成

## 5. Pipeline Checklist
- [ ] Stage 0: Workspace initialized
- [ ] Stage 1: File scan completed
- [ ] Stage 2: Sensitive scan completed
- [ ] Stage 3: Cost estimate completed
- [ ] Stage 4: Document parsing completed
- [ ] Stage 5: Document governance completed
- [ ] Stage 6: Human review items generated
- [ ] Stage 7: Contextual chunk lite completed
- [ ] Stage 8: Shadow baseline completed
- [ ] Stage 9: Wiki seed completed
- [ ] Stage 10: Build report completed

## 6. 工具调用规范
每次调用工具后必须读取输出 JSON，并确认 status=success。

## 7. 完成定义
只有 verify_stage_outputs.py 返回 pass，才可认为阶段完成。
```

---

# 8. Skill Pack 设计

## 8.1 v0.5a Skill 清单

| Skill | 作用 | 阶段 |
|---|---|---|
| `kb-intake-skill` | 资料盘点、目录理解、资料结构判断 | v0.5a |
| `build-planning-skill` | 建库计划、处理优先级、成本风险判断 | v0.5a |
| `manufacturing-classification-skill` | 制造业资料分类体系和 few-shot | v0.5a |
| `document-governance-skill` | 清洗、去重、版本、低质量识别 | v0.5a |
| `metadata-extraction-skill` | 产品、项目、客户、工艺、标准、问题实体抽取 | v0.5a |
| `problem-solution-extraction-skill` | 问题、原因、措施、结果轻量抽取 | v0.5a |
| `contextual-chunking-lite-skill` | 基础上下文 chunk 规则 | v0.5a |
| `wiki-seed-skill` | 生成最小知识导航页 | v0.5a |
| `build-report-skill` | 生成建库报告 | v0.5a |
| `human-review-skill` | 低置信度审核规则 | v0.5a |

---

## 8.2 v0.5b Skill 清单

| Skill | 作用 | 阶段 |
|---|---|---|
| `agentic-query-planning-skill` | 理解问题类型、拆解子问题 | v0.5b |
| `knowledge-routing-skill` | 路由到 Wiki/FTS/Vector/Metadata/Table/Raw | v0.5b |
| `evidence-verification-skill` | 判断证据充分性、冲突和拒答 | v0.5b |
| `llm-wiki-lite-skill` | 生成产品/项目/质量问题主题页 | v0.5b |
| `retrieval-evaluation-skill` | 黄金题、拒答题、baseline 对比 | v0.5b |
| `memory-update-skill` | 把人工修正规则转成后续经验 | v0.5b / v0.5c |

---

# 9. CLI Tool Harness 设计

## 9.1 工具设计原则

所有工具必须遵守：

```text
输入：JSON 或命令行参数
输出：JSON / JSONL / Markdown
错误：结构化 error_code + error_message
日志：写入 workspace/logs/
状态：status=success / partial_success / failed
```

Agent 不能只看工具返回的自然语言摘要，必须读取输出文件。

---

## 9.2 v0.5a 工具清单

| 工具 | 输入 | 输出 | 作用 |
|---|---|---|---|
| `init_workspace.py` | task 配置 | workspace 结构 | 初始化项目工作区 |
| `scan_files.py` | input_docs 路径 | `file_inventory.jsonl` | 扫描文件、hash、格式、路径 |
| `sensitive_content_scan.py` | file_inventory | `sensitive_flags.jsonl` | LLM 发送前敏感扫描 |
| `estimate_cost.py` | 文件清单、抽样策略 | `cost_estimate.md/json` | 估算 token、调用次数、费用 |
| `parse_documents.py` | 文件清单 | `parsed/*.json` | 解析 PDF/Word/Excel/TXT/MD |
| `govern_documents.py` | parsed 文本 | `metadata/document_metadata.jsonl` | 调 LLM API 分类、摘要、标签、实体 |
| `generate_review_items.py` | metadata | `review/review_items.jsonl` | 生成低置信度审核清单 |
| `build_contextual_chunks_lite.py` | parsed + metadata | `chunks/chunks.jsonl` | 生成基础 Contextual Chunk |
| `build_shadow_baseline.py` | chunks | `indexes/` | 建立向量/FTS 诊断基线 |
| `generate_wiki_seed.py` | metadata + chunks | `wiki_seed/wiki_seed.md` | 生成最小知识导航 |
| `verify_stage_outputs.py` | stage name | `stage_verification.json` | 验证阶段是否完成 |
| `generate_build_report.py` | 全部产物 | `reports/build_report.md` | 生成建库体检报告 |

---

## 9.3 v0.5b 工具清单

| 工具 | 输入 | 输出 | 作用 |
|---|---|---|---|
| `search_wiki.py` | query | wiki results | 搜索 Wiki / Wiki Seed |
| `search_fts.py` | query | FTS results | 关键词检索 |
| `search_vector.py` | query | vector results | 向量检索 |
| `search_metadata.py` | filters | metadata results | 元数据过滤 |
| `agentic_retrieve.py` | query + plan | retrieval trace | Agentic Retrieval 执行器 |
| `verify_evidence.py` | answer + evidence | verification result | 证据充分性判断 |
| `eval_retrieval.py` | eval set | eval report | 跑黄金题、自动题、拒答题 |
| `compare_baseline.py` | baseline + agentic results | comparison report | 对比 Shadow Baseline 和 Agentic Retrieval |
| `generate_llm_wiki_lite.py` | metadata + facts | wiki pages | 生成轻量 Wiki 页面 |

---

## 9.4 工具边界规则

| 问题 | 最终规则 |
|---|---|
| LLM 调用由谁发起 | 工具内部通过 LLM Gateway 调用，Agent 不绕过 Gateway |
| Agent 如何影响工具 | Agent 输出结构化参数，例如 `strategy=sop_document` |
| 工具失败怎么恢复 | 工具内部先重试，失败后输出 error_code，Agent 决定下一步 |
| 成本谁统计 | LLM Gateway 统一统计 |
| 缓存谁控制 | LLM Gateway 统一缓存 |
| 安全谁控制 | Tool Harness / Gateway 控制，Agent 不能跳过 |

---

# 10. Workspace 设计

## 10.1 标准目录结构

```text
kb_workspace/
├── AGENT.md
├── task.md
├── pipeline_checklist.md
├── workspace_meta.json
├── input_docs/                    # 原始测试资料，只读或引用
├── raw_files/                     # 原始文件引用/镜像
├── logs/
│   ├── execution_log.md
│   ├── tool_calls.jsonl
│   └── agent_decisions.jsonl
├── inventory/
│   └── file_inventory.jsonl
├── security/
│   └── sensitive_flags.jsonl
├── cost/
│   ├── cost_estimate.md
│   └── cost_actual.json
├── parsed/
│   ├── pages/
│   ├── tables/
│   └── structures/
├── metadata/
│   ├── document_metadata.jsonl
│   ├── entities.jsonl
│   └── extracted_facts.jsonl
├── review/
│   ├── review_items.jsonl
│   └── human_corrections.jsonl
├── chunks/
│   └── chunks.jsonl
├── indexes/
│   ├── fts/
│   └── vector/
├── wiki_seed/
│   └── wiki_seed.md
├── evals/
│   ├── golden_questions.jsonl
│   ├── no_answer_questions.jsonl
│   └── eval_runs.jsonl
├── reports/
│   ├── build_report.md
│   └── retrieval_report.md
└── memory/
    ├── correction_rules.md
    ├── industry_glossary.md
    └── failure_cases.md
```

---

## 10.2 workspace_meta.json

```json
{
  "workspace_id": "kb_20260702_001",
  "created_at": "2026-07-02T10:00:00",
  "agent_runtime": "hermes",
  "agent_profile": "kb_builder",
  "agent_version": "v0.5",
  "skill_pack_version": "v0.5",
  "tool_versions": {
    "scan_files.py": "0.1.0",
    "parse_documents.py": "0.1.0",
    "govern_documents.py": "0.1.0"
  },
  "input_root": "./input_docs",
  "file_count": 0,
  "status": "initialized"
}
```

---

# 11. Pipeline Checklist 与 Stage Contract

## 11.1 为什么必须有 Checklist

Hermes 是对话式 Agent，不是天然批处理 pipeline runner。

长流程中可能出现：

| 风险 | 表现 |
|---|---|
| 跳步骤 | Agent 直接说完成，但实际没跑工具 |
| 调错工具 | 应该 parse，结果调用 report |
| 工具失败后继续 | 没检查 status=success |
| 长上下文丢失 | 100+ 轮对话后忘记前面做了什么 |
| 假装完成 | LLM 常见幻觉 |

所以必须加：

```text
Pipeline Checklist + Stage Contract + Tool Output Verification + Segmented Session
```

---

## 11.2 Stage Contract 示例

### Stage 1: File Scan

| 项目 | 内容 |
|---|---|
| 输入 | `input_docs/` |
| 工具 | `scan_files.py` |
| 输出 | `inventory/file_inventory.jsonl` |
| 必须字段 | file_id、path、file_name、extension、size、sha256、mtime |
| 验收 | 文件数 > 0；每个文件有 sha256；异常文件写入 errors |
| Agent 动作 | 读取输出 JSON，更新 checklist |
| 不允许 | 只看命令行摘要就说完成 |

### Stage 5: Document Governance

| 项目 | 内容 |
|---|---|
| 输入 | `parsed/pages/*.json` |
| 工具 | `govern_documents.py` |
| 输出 | `metadata/document_metadata.jsonl` |
| 必须字段 | category、summary、tags、entities、confidence、evidence |
| 验收 | 每个 parsed 文件有治理结果；失败文件进入 `errors/governance_errors.jsonl` |
| Agent 动作 | 检查低置信度项，生成 review_items |
| 不允许 | 无证据分类、无置信度输出 |

### Stage 8: Shadow Baseline

| 项目 | 内容 |
|---|---|
| 输入 | `chunks/chunks.jsonl` |
| 工具 | `build_shadow_baseline.py` |
| 输出 | `indexes/fts/`、`indexes/vector/` |
| 必须字段 | chunk_id、source_ref、index_id |
| 验收 | 所有 chunk 可检索；至少能返回 top-k 结果 |
| Agent 动作 | 记录 baseline 只用于诊断 |
| 不允许 | 把 baseline 作为正式产品卖点 |

---

# 12. v0.5a：Agentic Ingestion MVP

## 12.1 目标

证明：

> **数字知识工程师 Agent 能把真实杂乱资料治理成结构化知识资产，并输出可复盘的建库报告。**

周期建议：**14-21 天**

---

## 12.2 v0.5a 范围

| 模块 | 是否做 | 说明 |
|---|---:|---|
| Hermes 专用 Profile | 是 | `kb_builder` |
| AGENT.md | 是 | 角色、原则、Checklist、Stage Contract |
| Workspace 标准结构 | 是 | 所有产物文件化 |
| 文件扫描 | 是 | 递归扫描、hash、文件清单 |
| 敏感扫描 | 是 | LLM 发送前敏感检测 |
| 成本预估 | 是 | 分层抽样估算 token 和费用 |
| Parser Adapter | 是 | PDF/Word/Excel/TXT/MD |
| AI 分类/摘要/标签/实体 | 是 | LLM API 调用，经 Gateway |
| 高价值问题抽取 | 是，轻量 | 质量报告、会议纪要、项目总结、工艺验证报告 |
| 人工审核清单 | 是 | 低置信度、敏感、其他分类、解析差 |
| Contextual Chunk Lite | 是 | 不做复杂智能切块，但 chunk 必须带基础上下文 |
| Shadow Baseline | 是 | 诊断用 FTS/Vector 基线 |
| Wiki Seed | 是 | 最小知识导航，不做完整 LLM Wiki |
| 建库报告 | 是 | build_report.md |
| Agent 施工日志 | 是 | execution_log.md |

---

## 12.3 v0.5a 不做

| 暂不做 | 原因 |
|---|---|
| 完整 Agentic Retrieval | 避免范围过重，放 v0.5b |
| 完整 LLM Wiki | 先做 Wiki Seed |
| Reranker | 先看 Shadow Baseline 质量 |
| 复杂 GraphRAG | 先做 metadata/entity |
| 完整 Web 控制台 | 先用 Hermes + Workspace 文件 |
| 多租户/权限 | 自用验证阶段不需要 |
| OCR 深度处理 | 放后续 |
| CAD 图纸解析 | 放后续 |

---

## 12.4 v0.5a 交付物

| 交付物 | 说明 |
|---|---|
| `build_plan.md` | Agent 建库实施计划 |
| `execution_log.md` | Agent 施工日志 |
| `file_inventory.jsonl` | 文件清单 |
| `sensitive_flags.jsonl` | 敏感文件标记 |
| `cost_estimate.md` | 成本预估 |
| `document_metadata.jsonl` | 分类、摘要、标签、实体 |
| `review_items.jsonl` | 人工审核清单 |
| `chunks.jsonl` | Contextual Chunk Lite |
| `indexes/` | Shadow Baseline 索引 |
| `wiki_seed.md` | 初始知识导航 |
| `build_report.md` | 建库体检报告 |
| `workspace_meta.json` | 工作区元信息 |

---

# 13. Contextual Chunk Lite 设计

## 13.1 为什么 v0.5a 必须做 Lite 版

如果第一版直接用裸固定长度 chunk，容易让系统退回传统 RAG，也可能因为 chunk 质量差导致误判方向。

所以 v0.5a 不做完整智能切块，但必须做：

> **固定长度/段落切块 + 基础上下文头 + 元数据绑定。**

---

## 13.2 最低字段要求

```json
{
  "chunk_id": "ck_001",
  "content": "温度控制范围为 180-200℃。",
  "context_header": "文件：A 产品工艺验证报告 > 工艺资料 > 第 2 章 工艺参数验证",
  "source_file": "A 产品工艺验证报告.pdf",
  "source_path": "input_docs/工艺/A 产品工艺验证报告.pdf",
  "page_no": 8,
  "category": "工艺资料",
  "title_path": ["第 2 章 工艺参数验证", "2.1 温度参数"],
  "entities": {
    "product": "A 产品",
    "process": "涂层工艺"
  },
  "source_ref": {
    "file_id": "file_001",
    "page_no": 8,
    "snippet": "温度控制范围为 180-200℃"
  }
}
```

---

# 14. Wiki Seed 设计

## 14.1 定位

Wiki Seed 是 LLM Wiki 的最小形态。

它不是最终知识库页面，也不是事实来源。

它的作用是：

| 作用 | 说明 |
|---|---|
| 知识导航 | 帮 Agent 和人快速理解资料结构 |
| 主题聚合 | 聚合主要产品、项目、工艺、问题、标准 |
| 风险提示 | 标记低质量、重复、缺口 |
| 后续 LLM Wiki 基础 | v0.5b 扩展成 Wiki Lite |

---

## 14.2 wiki_seed.md 结构

```markdown
# 知识库初始导航

## 1. 资料概况
- 文件总数：xxx
- 主要格式：PDF、Word、Excel
- 主要目录：xxx

## 2. 主要资料类型
- 质量资料：xx 个
- 工艺资料：xx 个
- 项目资料：xx 个

## 3. 主要产品/项目
- A 产品：来源文件 xx 个
- B 项目：来源文件 xx 个

## 4. 主要问题/主题
- 涂层脱落
- 工艺参数波动
- 测试一致性不足

## 5. 需要人工确认
- 低置信度分类：xx 个
- 疑似重复版本：xx 个
- 解析质量较差：xx 个

## 6. 知识缺口初判
- 缺少项目总结
- 缺少最终测试报告
- 缺少质量闭环验证

## 7. 来源说明
本页面为 AI 自动生成的知识导航，不作为最终事实来源。所有结论需回到原始文件或 evidence chunk。
```

---

# 15. Shadow Baseline 设计

## 15.1 定位

Shadow Baseline 是传统检索基线，用于诊断和对比。

不是产品主链路。

---

## 15.2 v0.5a Shadow Baseline 内容

| Baseline | 作用 |
|---|---|
| FTS top-k | 检查关键词、型号、标准号、参数能否命中 |
| Vector top-k | 检查语义检索能否命中 |
| Simple citation | 检查 chunk 是否能回到来源 |
| Retrieval log | 记录每次查询结果，供 v0.5b 对比 |

---

## 15.3 为什么必须有 Baseline

如果 Agentic Retrieval 后续效果不好，需要判断问题来自哪里：

| 可能问题 | 如何定位 |
|---|---|
| chunk 质量差 | Shadow Baseline 也命不中 |
| Router 选错 | Baseline 能命中，Agentic Retrieval 不能 |
| Evidence Verifier 太保守 | 检索命中但被拒绝 |
| Query Planner 拆错 | 子问题偏离原问题 |

---

# 16. v0.5b：Agentic Retrieval MVP

## 16.1 目标

证明：

> **Agentic Retrieval 相比 Shadow Baseline 有明确增量价值。**

周期建议：**14-21 天**

---

## 16.2 v0.5b 范围

| 模块 | 是否做 | 说明 |
|---|---:|---|
| FTS5 + Vector + RRF | 是 | 从 Shadow Baseline 升级为混合检索 |
| Query Understanding Skill | 是 | 判断问题类型 |
| Query Planning Skill | 是 | 拆解复杂问题 |
| Knowledge Routing Skill | 是 | 路由 Wiki/FTS/Vector/Metadata/Table/Raw |
| Evidence Verification Skill | 是 | 判断证据是否充分、冲突、拒答 |
| LLM Wiki Lite | 是 | 产品页、项目页、问题页初版 |
| 人工黄金题 15-20 道 | 是 | 真实评测 |
| 拒答题 5 道 | 是 | 测幻觉和拒答 |
| 自动题 10 道 | 是 | 扩展覆盖面 |
| Baseline 对比报告 | 是 | 证明增量价值 |

---

## 16.3 Agentic Retrieval 链路

```text
用户问题
  ↓
Query Understanding Agent
  ↓
问题类型判断
  ├─ 精确参数查询
  ├─ 文档定位查询
  ├─ 跨文档聚合
  ├─ 因果追溯
  ├─ 对比分析
  ├─ 缺口判断
  └─ 报告生成
  ↓
Query Planning Agent
  ↓
Knowledge Router Agent
  ├─ Wiki Search
  ├─ FTS Search
  ├─ Vector Search
  ├─ Metadata Search
  ├─ Table Search
  └─ Raw Source Lookup
  ↓
Evidence Verifier Agent
  ↓
Answer Agent
  ↓
引用来源 + 拒答判断 + Knowledge Gap Update
```

---

# 17. v0.5c：Demo 与产品化前准备

## 17.1 目标

把流程包装成可展示、可复盘、可给专家和客户看的版本。

周期建议：**7-14 天**

---

## 17.2 v0.5c 范围

| 模块 | 是否做 | 说明 |
|---|---:|---|
| Workspace Packager | 是 | 打包成 zip |
| Static HTML Viewer | 可选 | 查看报告、清单、Wiki Seed |
| Demo 脚本 | 是 | 给专家/客户演示 |
| 失败案例库 | 是 | 收集跑偏案例 |
| 修正规则库 | 是 | correction_rules.md |
| 行业术语表初版 | 是 | industry_glossary.md |
| 售前体检报告模板 | 是 | 后续商业化入口 |

---

# 18. 安全与成本控制

## 18.1 敏感资料扫描

新增 P0 工具：

```text
sensitive_content_scan.py
```

扫描内容：

| 类型 | 示例 |
|---|---|
| 手机号 | 1xx-xxxx-xxxx |
| 身份证号 | 18 位号码 |
| 金额 | ￥、元、报价、合同金额 |
| 客户名称 | 自定义客户名单 |
| 合同关键词 | 合同、报价、付款、发票 |
| 涉密关键词 | 机密、保密、内部、客户专有 |
| 人名/邮箱 | 可选 |

默认规则：

```text
命中敏感内容 → 不自动发送 LLM API → 进入人工确认
```

---

## 18.2 LLM 调用预算上限

新增 P0 控制：

```text
llm_call_budget_guard
```

默认限制：

| 限制项 | 默认值 |
|---|---:|
| 单次建库最大 LLM 调用次数 | 200 次 |
| 单文件最大 LLM 调用次数 | 5 次 |
| 单次建库最大 token | 可配置 |
| 单次建库最大费用 | 可配置 |
| 超预算动作 | 自动暂停，人工确认继续 |

---

## 18.3 LLM Gateway 规则

| 规则 | 说明 |
|---|---|
| 所有 LLM 调用必须走 Gateway | Agent 不直接绕过 |
| 缓存 key 包含 model 和 prompt_version | 防止模型切换后缓存污染 |
| JSON 输出必须校验 | Pydantic / JSON Schema |
| 失败最多重试 2 次 | 避免成本失控 |
| 每次调用记录日志 | provider、model、tokens、cost、file_id |
| 敏感命中默认阻断 | 需人工确认 |

---

# 19. 评测体系

## 19.1 v0.5a 评测重点

v0.5a 重点不是问答效果，而是建库质量。

| 指标 | 目标 |
|---|---:|
| 文件扫描成功率 | ≥ 95% |
| 解析成功率 | ≥ 80% |
| 分类可接受率 | ≥ 75% |
| 摘要可用率 | ≥ 80% |
| 标签完整率 | ≥ 70% |
| 人工节省时间 | ≥ 50% |
| 建库报告可读性 | 可用于内部评审 |
| 所有正式知识有来源 | 100% |
| checklist 完成率 | 100% |
| 工具输出验收通过率 | 100% |

---

## 19.2 v0.5b 评测重点

v0.5b 重点是 Agentic Retrieval 是否超过 Shadow Baseline。

| 指标 | 目标 |
|---|---:|
| Recall@5 | ≥ 60% 起步 |
| Precision@5 | ≥ 50% 起步 |
| Citation Accuracy | ≥ 80% |
| No-answer Accuracy | ≥ 80% |
| Agentic Retrieval 相对 Baseline 提升 | 有可解释增量 |
| 拒答题幻觉率 | ≤ 20% |
| Evidence Verifier 可接受率 | 持续调优 |

---

## 19.3 测试题组成

| 类型 | 数量 | 作用 |
|---|---:|---|
| 人工黄金题 | 15-20 | 衡量真实检索效果 |
| LLM 自动题 | 10 | 扩展覆盖面 |
| 拒答题 | 5 | 测试幻觉和拒答能力 |
| 失败案例题 | 持续积累 | 形成护城河 |

---

# 20. 核心护城河重新定义

本方案的护城河不是“用了 Hermes”，也不是“写了很多 Skill”。

真正护城河是四件套：

| 护城河资产 | 说明 |
|---|---|
| Manufacturing Taxonomy | 制造业资料分类体系 + few-shot 示例 |
| Correction Rules | 人工修正规则库 |
| Eval Set | 黄金题、拒答题、失败案例 |
| Industry Glossary | 产品名、工艺名、标准号、同义词映射 |

Skill Pack 是载体，真实资料跑出来的规则和失败案例才是资产。

---

# 21. 开发路线

## 21.1 v0.5a：Agentic Ingestion MVP

周期：14-21 天

| 阶段 | 任务 | 交付物 |
|---|---|---|
| Day 1-2 | 创建 Hermes Profile + AGENT.md | `kb_builder`、AGENT.md |
| Day 2-4 | Workspace + scan_files + sensitive scan | workspace、file_inventory |
| Day 4-6 | Parser Adapter | parsed pages/tables |
| Day 6-9 | LLM Gateway + govern_documents | metadata、entities、facts |
| Day 9-11 | review_items + human review 文件 | review_items.jsonl |
| Day 11-13 | Contextual Chunk Lite | chunks.jsonl |
| Day 13-15 | Shadow Baseline + Wiki Seed | indexes、wiki_seed.md |
| Day 15-18 | Build Report + Stage Verification | build_report.md |
| Day 18-21 | 真实资料跑通、修正、复盘 | v0.5a 复盘报告 |

---

## 21.2 v0.5b：Agentic Retrieval MVP

周期：14-21 天

| 阶段 | 任务 | 交付物 |
|---|---|---|
| Week 1 | FTS + Vector + RRF + eval set | baseline compare |
| Week 1-2 | Query Planning + Routing | retrieval trace |
| Week 2 | Evidence Verifier | evidence report |
| Week 2-3 | LLM Wiki Lite | wiki pages |
| Week 3 | Retrieval evaluation | retrieval_report.md |

---

## 21.3 v0.5c：Demo 与产品化准备

周期：7-14 天

| 任务 | 交付物 |
|---|---|
| Workspace Packager | 可交付 zip |
| Static Viewer 可选 | 简单查看报告 |
| Demo 脚本 | 对外演示流程 |
| Failure Cases | 失败案例库 |
| Correction Rules | 修正规则初版 |
| Industry Glossary | 行业术语表初版 |
| 售前体检模板 | 客户切入工具 |

---

# 22. 验收标准

## 22.1 v0.5a 成功标准

如果 v0.5a 能做到以下结果，则方向成立：

| 标准 | 判断 |
|---|---|
| Agent 能先输出建库计划 | 成立 |
| Agent 能调用工具跑完整流程 | 成立 |
| 每阶段有 checklist 和验收 | 成立 |
| 资料能自动分类、摘要、标签、实体抽取 | 成立 |
| 低置信度结果能进入审核 | 成立 |
| chunk 带基础上下文和来源 | 成立 |
| 能生成 Wiki Seed 和建库报告 | 成立 |
| 能输出 Shadow Baseline 诊断 | 成立 |
| 人工整理时间减少 50% 以上 | 成立 |
| 没有无来源知识进入正式产物 | 成立 |

---

## 22.2 v0.5b 成功标准

如果 v0.5b 能做到以下结果，则具备商业化前技术底座：

| 标准 | 判断 |
|---|---|
| Agentic Retrieval 比 Shadow Baseline 有提升 | 成立 |
| 复杂问题能通过 Query Planning 分解 | 成立 |
| Router 能选择合适知识源 | 成立 |
| Evidence Verifier 能正确拒答/通过 | 成立 |
| 答案有引用来源 | 成立 |
| Wiki Lite 能辅助导航但不污染事实 | 成立 |
| 评测报告能解释失败原因 | 成立 |

---

# 23. 风险与控制

| 风险 | 表现 | 控制 |
|---|---|---|
| Hermes 跑偏 | 跳步骤、假装完成 | Checklist + Stage Contract + Tool Output Verification |
| 长上下文丢失 | 长流程后忘记前文 | Segmented Session |
| Agent 固化错误 | 错分类进入 Wiki/Memory | Evidence-first + review_items + source_ref |
| LLM Wiki 污染 | Wiki 错误被当事实 | Wiki 只做导航，答案必须回原文 |
| API 泄密 | 敏感资料被发送 | sensitive_content_scan + 人工确认 |
| 成本失控 | Agent 反复调用 API | LLM Gateway + budget guard |
| 工具失败未发现 | Agent 继续下一步 | verify_stage_outputs |
| 没有基线无法定位 | 不知道 Retrieval 哪里错 | Shadow Baseline |
| 过度开发 | v0.5a 范围过重 | v0.5a 只做 Agentic Ingestion，不做完整 Retrieval |
| 技术绑定 Hermes | 后续替换困难 | AGENT.md + Skill + CLI + Workspace 可迁移 |

---

# 24. 立即启动建议

## 第一步：准备测试资料

从你电脑里选择一个真实资料目录：

| 要求 | 说明 |
|---|---|
| 文件数量 | 30-50 个做第一轮，后续扩到 100-300 个 |
| 文件类型 | Word、PDF、Excel、TXT/MD 优先 |
| 状态 | 不要提前整理，保留混乱 |
| 安全 | 先选不特别敏感的资料 |
| 目录结构 | 保留原始目录 |

---

## 第二步：创建 Hermes Profile

```text
Profile: kb_builder
角色：数字知识工程师 / 数字实施工程师
```

加载：

```text
AGENT.md
kb-intake-skill
manufacturing-classification-skill
document-governance-skill
metadata-extraction-skill
contextual-chunking-lite-skill
wiki-seed-skill
build-report-skill
```

---

## 第三步：先开发 5 个最小工具

| 工具 | 作用 |
|---|---|
| `init_workspace.py` | 初始化工作区 |
| `scan_files.py` | 扫描资料 |
| `parse_documents.py` | 解析文件 |
| `govern_documents.py` | 分类摘要标签实体 |
| `generate_build_report.py` | 生成建库报告 |

先跑通后，再补：

```text
sensitive_content_scan.py
estimate_cost.py
build_contextual_chunks_lite.py
build_shadow_baseline.py
generate_wiki_seed.py
verify_stage_outputs.py
```

---

# 25. 最终判断

本方案不是退回传统 RAG，也不是盲目全 Agent。

最终路线是：

> **Agent 负责知识工程判断，工具负责确定性执行；传统 RAG 作为影子基线，Agentic Retrieval 作为正式方向；Wiki 作为知识导航，原文证据作为最终权威。**

最关键一句：

> **不要开发一个“会调用 Agent 的知识库软件”，要开发一个“会使用工具建设知识库的数字知识工程师 Agent”。**

