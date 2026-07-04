# AI 知识库工厂 v0.5b 技术 MVP 阶段验收报告

## 1. 阶段结论

v0.5b 技术 MVP 主闭环已成立。

系统已经完成从资料治理、检索、答案生成、引用评测、证据验证、安全门禁到 Demo 打包的完整链路。当前版本已经适合做内部 Demo，用于向内部人员、其他 AI / Codex 会话或实施团队说明“数字知识工程师 Agent 如何把一批真实资料变成可检索、可回答、可引用、可复核、可打包的知识库工作区”。

当前版本不适合直接对外 Demo，也不适合直接进入客户生产交付。外部 Demo 仍需要人工脱敏复核、clean demo workspace 复查、演示问题集确认和演示脚本确认。客户交付还缺少权限、部署、长期人工审核闭环、客户资料准入清单、最小 UI / Viewer 等交付侧能力。

当前不建议进入 Agentic Retrieval。下一步应是阶段验收、内部演示复盘、产品表达整理、外部 Demo 人工脱敏复核，而不是继续围绕 query routing、citation、weak support、demo safety 做小修小补，也不是继续堆功能。

## 2. 产品定位复述

AI 知识库工厂不是普通 RAG 项目，而是“数字知识工程师 Agent 驱动的 AI 知识库自动建设系统”。

它不是让用户自己理解分块、向量库、检索参数、引用规则和评测指标后再手工搭知识库，而是由数字知识工程师 Agent 和确定性工具链替用户完成建库前 70%-80% 的治理工作，包括资料盘点、成本预估、敏感扫描、解析、分类、摘要、标签、实体、事实抽取、chunk、索引、检索评测、答案评测、证据验证、安全门禁和交付报告。

RAG、FTS、Vector、RRF 是底层工具，不是产品本身。当前产品的核心资产是：

- taxonomy：资料分类与治理口径。
- correction rules：后续人工复核后的纠正规则。
- eval sets：golden / rejection / expanded question set。
- glossary：术语、实体、业务对象与展示控制。
- workspace：可审计、可复跑、可追溯的建库工作区。
- reports：建设报告、质量报告、成本报告、验证报告、Demo 报告。
- pipeline：Stage Contract、Tool Result、Pipeline Checklist、handoff。
- safety gates：敏感扫描、引用评测、Evidence Verifier、Demo Safety Gate。

因此，v0.5b 的价值不在“又接了一个向量库”或“又实现一个检索方式”，而在于已经形成一个可验收的知识工程闭环。

## 3. 技术架构验收

当前架构包含以下主要部分：

- Hermes Agent Profile / 数字知识工程师 Agent。
- CLI Tool Harness。
- Workspace。
- DeepSeek LLM Gateway。
- SiliconFlow Embedding。
- FTS5。
- Vector Retrieval。
- Hybrid RRF。
- Deterministic Query Routing。
- Answer Generator。
- Citation Eval。
- Evidence Verifier。
- Weak Support Calibration。
- Demo Safety Gate。
- Demo Packager。

Agent 和工具的边界已经基本清晰：

- Agent 负责规划、判断、复核、解释、阶段推进和交付说明。
- 工具负责扫描、解析、治理、索引、检索、评测、报告、打包。
- LLM 调用必须通过 Gateway，不能由 Agent 随意绕过工具链直接调用。
- workspace 输出必须可审计、可复跑、可追溯。
- 原始文件只读，真实 workspace 输出不进入 Git。
- 真实 key、real config、原始资料、日志、索引、cache 不进入 Git。

这个边界是当前 MVP 能成立的关键。它把“Agent 的判断能力”和“工具的确定性产出”分开，避免把知识库建设变成不可审计的自然语言操作。

## 4. v0.5a 到 v0.5b 里程碑总览

| 阶段 | 里程碑 | 核心成果 | 状态 |
|---|---|---|---|
| v0.5a | v0.5a-gateway-mock.1 | Mock Gateway、CLI Harness、Stage Verification、基础闭环 | tag 已发现；validation summary 未发现 |
| v0.5a | v0.5a-real-llm-smoke.1 | DeepSeek 真实治理 20 文件跑通 | tag 已发现；validation summary 已发现 |
| v0.5a | v0.5a-hermes-run.1 | Hermes Agent 按 Stage Contract 编排全流程 | tag 已发现；validation summary 已发现 |
| v0.5a | v0.5a-real-embedding-smoke.1 | SiliconFlow real embedding，vector index 无 fallback | tag 已发现；validation summary 已发现 |
| v0.5a | v0.5a-retrieval-eval.1 | 正式 vector-only retrieval eval | tag 已发现；validation summary 已发现 |
| v0.5b | v0.5b-hybrid-retrieval.1 | FTS5、Vector、Hybrid RRF 三路检索与对比 | tag 已发现；validation summary 已发现 |
| v0.5b | v0.5b-retrieval-eval-expanded.1 | 34 golden + 12 rejection expanded eval | tag 已发现；validation summary 已发现 |
| v0.5b | v0.5b-query-routing.1 | Deterministic Query Routing 初版 | tag 已发现；validation summary 已发现 |
| v0.5b | v0.5b-query-routing.2 | semantic lookup hybrid fallback，routed 指标提升 | tag 已发现；validation summary 已发现 |
| v0.5b | v0.5b-answer-citation-eval.1 | Answer Generator + Citation Eval v1 | tag 已发现；validation summary 已发现 |
| v0.5b | v0.5b-evidence-verifier.1 | Rule-based Evidence Verifier，unsupported / missing / hallucination 风险归零 | tag 已发现；validation summary 已发现 |
| v0.5b | v0.5b-answer-citation-eval.2 | repaired answers 复评与 weak support 分析 | tag 已发现；validation summary 已发现 |
| v0.5b | v0.5b-weak-support-calibration.1 | high-risk weak support 清零，demo_safe_candidate=true | tag 已发现；validation summary 已发现 |
| v0.5b | v0.5b-demo-answer-safety.1 | Demo Safety Gate，内部 Demo safe | tag 已发现；validation summary 已发现 |
| v0.5b | v0.5b-demo-packager.1 | clean demo package 本地生成 | tag 未发现；validation summary 未发现；本地 package 已生成待冻结 |

## 5. 关键验证指标

### 5.1 Real LLM 治理

DeepSeek 真实治理已跑通。

- DeepSeek 真实治理：20/20 governed 成功。
- llm_failed = 0。
- skipped_sensitive = 0。
- Stage Verification failed = 0。
- pending review 有少量项：real LLM smoke 记录为 4，Hermes run 记录为 3。
- DeepSeek calls: 20。

这证明真实 LLM 治理链路可用：资料可以进入 Gateway，经预算、缓存、JSON repair、schema validation 和工具输出协议后，生成可审计的 metadata、review queue 和报告。

### 5.2 Real Embedding

SiliconFlow embedding 已跑通。

- Provider: SiliconFlow。
- Model: Qwen/Qwen3-VL-Embedding-8B。
- requested_embedding_mode: real。
- embedding_mode: real。
- fallback_used: false。
- vector_count = 71。
- dimension = 1024。
- embedded_chunk_count = 71。
- failed_chunk_count = 0。
- Stage 8 verification: passed。

这证明当前 harness 不再只是 mock embedding 流程，而是可以使用真实 OpenAI-compatible embedding provider 建立真实向量索引。

### 5.3 Retrieval Eval

Expanded eval set:

- golden questions: 34。
- rejection questions: 12。

v0.5b expanded 三路评测：

| Retriever | Recall@5 | MRR | Hit@1 | Source Hit | Rejection FP |
|---|---:|---:|---:|---:|---:|
| Vector | 0.9118 | 0.7240 | 0.5882 | 0.8235 | 0.0 |
| FTS | 1.0 | 0.9632 | 0.9412 | 1.0 | 0.0 |
| Hybrid RRF | 1.0 | 0.9363 | 0.8824 | 0.9706 | 0.0 |

Query Routing.2:

- Recall@5: 1.0。
- MRR: 0.9853。
- Hit@1: 0.9706。
- Hit@3: 1.0。
- Hit@5: 1.0。
- Source Hit: 1.0。
- Expected Term Hit: 0.8922。
- Rejection FP: 0.0。
- semantic_lookup MRR 从 0.6389 提升到 0.9167。
- semantic_lookup Hit@1 从 0.3333 提升到 0.8333。
- fallback 触发 6 次，均为 semantic_lookup_default=hybrid。

解释：

- FTS 对精确查询、标准号、文件定位、显式关键词非常强。
- Hybrid 适合跨文档、风险、对比类问题。
- Vector 对语义和实体类查询有价值，但在当前小规模真实 workspace 上不能盲目默认。
- Routed retrieval 应作为 v0.5b 默认检索入口。
- 不应盲目默认 Hybrid，也不应把所有问题都推给 Agentic Retrieval。

### 5.4 Answer + Citation Eval

Answer generation 真实验证结果：

- Final answer results: 46 条。
- golden: 34。
- rejection: 12。
- success: 34。
- refused: 12。
- failed: 0。
- Query embedding cache hit: 46。
- Query embedding cache miss: 0。
- DeepSeek successful external answer calls: 46。
- answer-generation 日志总外部尝试记录: 104。
- estimated cost: 0.428678 USD。

Citation eval v1:

- Answer Success Rate: 1.0。
- Citation Presence Rate: 0.9706。
- Citation Source Hit Rate: 0.9412。
- Citation Coverage Rate: 0.9706。
- Refusal Accuracy: 1.0。
- Over-refusal Rate: 0.0。
- Unsupported Claim Count: 2。
- Missing Citation Count: 1。
- Hallucination Risk Count: 4。

v1 证明答案生成和引用评测能力可用，但不代表安全可演示。因为当时仍存在 unsupported claim、missing citation 和 hallucination risk。

### 5.5 Evidence Verifier

Evidence Verifier 真实 workspace 结果：

- Total claims: 52。
- Supported claims: 30。
- Weakly supported claims: 22。
- Unsupported before/after: 2 -> 0。
- Missing citation before/after: 1 -> 0。
- Hallucination risk before/after: 4 -> 0。
- Citation coverage: 0.9706 -> 1.0。
- Citation source hit: 0.9412 -> 0.9706。
- Refusal Accuracy: 1.0。
- Over-refusal: 0.0 -> 0.0294。
- Answer Success Rate: 1.0 -> 0.9706。

Evidence Verifier 证明有效：它可以把 unsupported claim、missing citation 和 hallucination risk 降到 0。代价是系统变得稍微更保守，over-refusal 小幅上升，answer success 小幅下降。这是安全换准确率的合理代价。

### 5.6 Weak Support Calibration

Weak support calibration 结果：

- high-risk weak support: 1 -> 0。
- demo_safe_candidate=true。
- blockers=[]。
- Unsupported Claim Count=0。
- Missing Citation Count=0。
- Hallucination Risk Count=0。
- Refusal Accuracy=1.0。
- Over-refusal=0.0294。

校准后 weak support 分布：

- claim_too_broad: 11。
- valid_but_rule_too_strict: 6。
- citation_too_short: 4。
- needs_more_context: 1。

校准后风险分布：

- medium: 16。
- low: 6。
- high: 0。

这说明 Demo-safe 阻断项已清零，但 medium weak support 仍需后续观察。它不阻断内部 Demo，但应进入后续人工复核和产品表达边界说明。

### 5.7 Demo Safety Gate

Demo Safety Gate 结果：

- demo_safe_candidate=true。
- approved/refused/blocked: 33 / 13 / 0。
- Citation Coverage: 1.0。
- Refusal Accuracy: 1.0。
- Unsupported/Missing/Hallucination: 0 / 0 / 0。
- Internal Demo: safe。
- External Demo: not yet safe。

解释：

- 当前内部 Demo 可以进行。
- 外部 Demo 仍需要人工脱敏和演示脚本确认。
- 当前结论是“内部可演示”，不是“外部可直接发给客户”。

### 5.8 Demo Packager

Demo Packager 本地输出：

- demo package path: `demo_packages/demo_v0.5b_001`。
- package 已脱敏。
- demo questions: 9。
  - exact_lookup: 3。
  - document_lookup: 2。
  - cross_doc_summary: 2。
  - rejection: 2。
- demo-safe answers: 46。
  - approved: 33。
  - refused: 13。
  - blocked: 0。
- Internal Demo: safe。
- External Demo: not yet safe。

注意：截至本报告生成时，`v0.5b-demo-packager.1` tag 未发现，`docs/validation/v0.5b-demo-packager.1.md` 也未发现。本地 package 已生成，但尚未冻结为 Git 里程碑。

## 6. 当前成果到底证明了什么

已经证明：

1. 真实资料可以被扫描、解析、治理。
2. DeepSeek 可用于文本治理和答案生成。
3. SiliconFlow 可用于真实 embedding。
4. FTS5 + Vector + RRF 可工作。
5. Query Routing 比盲目 Hybrid 更合理。
6. 答案可以带引用。
7. 引用可以被规则评测。
8. unsupported claim / missing citation / hallucination risk 可以被 Evidence Verifier 降低。
9. Demo Safety Gate 可以阻断风险答案。
10. 可以生成内部 Demo 包。

没有证明：

1. 不是生产可用。
2. 不是客户交付可用。
3. 不是外部 Demo 完全安全。
4. 不是 Agentic Retrieval 已完成。
5. 没有验证大规模企业资料。
6. 没有验证复杂扫描件、CAD、图片、音视频。
7. 没有验证多用户、权限、部署、UI。
8. 没有验证人工审核闭环长期回灌。

## 7. 为什么现在应该停下

继续做以下事情边际收益已经降低：

- query-routing.3。
- citation 小修。
- weak support 继续微调。
- demo packager 小修。
- external demo review 自动化过度开发。
- Agentic Retrieval。

原因：

- 当前主闭环已经能证明技术 MVP 成立。
- 内部 Demo 已经可用。
- 继续修会变成技术内耗。
- 每一个指标小修都会引入新的局部判断、测试边界和解释成本。
- 下一步价值不在继续堆代码，而在验收、演示、复盘、商业验证。
- 如果没有真实内部 Demo 反馈，继续优化指标很可能是在优化测试集，而不是优化产品。

因此，当前建议停止围绕 routing、citation、weak support、demo safety 的小修小补，把 v0.5b 作为技术 MVP 阶段验收点来处理。

## 8. 当前不建议进入 Agentic Retrieval 的原因

Agentic Retrieval 会引入新的复杂度：

- Query Planning 错误。
- Knowledge Router 错误。
- 多步检索错误。
- Evidence Verifier 复杂化。
- 调试成本上升。
- 幻觉链路变长。

当前更重要的是：

- 先把现有 deterministic routed retrieval 讲清楚。
- 先用内部 Demo 验证产品表达。
- 先做外部 Demo 人工复核。
- 先决定是否进入客户试点。

在没有完成内部演示复盘和外部脱敏复核前，Agentic Retrieval 会把问题从“产品是否成立”转移成“复杂智能体链路怎么调”，这会稀释当前已经形成的 MVP 验收价值。

## 9. 内部 Demo 建议

建议内部 Demo 流程：

1. 介绍产品定位：数字知识工程师 Agent 驱动的 AI 知识库自动建设系统。
2. 展示资料盘点/建库报告：说明资料如何进入 workspace，如何形成可审计输出。
3. 展示 AI 治理结果：分类、摘要、标签、实体、事实、review queue。
4. 展示 Wiki Seed / 知识导航：说明不是最终知识门户，而是导航种子。
5. 展示 routed retrieval：解释 FTS、Vector、Hybrid 和 deterministic routing 的边界。
6. 展示有引用答案：每个关键结论必须能追溯到引用。
7. 展示拒答问题：说明系统不会对知识库外问题硬答。
8. 展示 Evidence Verifier / Demo Safety Gate：说明如何把 unsupported、missing citation、hallucination risk 阻断。
9. 展示 Demo Packager：说明内部 Demo 包如何只包含脱敏摘要、问题、答案、指标和报告，不包含 raw chunks、logs、indexes、configs。
10. 说明当前边界：内部可演示，外部需人工脱敏复核，生产交付未达到。

## 10. 外部 Demo 前置条件

外部 Demo 还需要：

- 人工脱敏复核。
- clean demo workspace。
- 外部演示问题集确认。
- 演示脚本确认。
- 不展示真实路径、客户名、报价、合同、付款、内部日志。
- 不展示 raw source、raw chunks、vector index、cache、real config。
- 不承诺生产可用。
- 不承诺完全自动化替代人工。
- 明确这是技术 MVP。
- 明确当前可展示的是流程能力、治理框架、引用安全和 Demo-safe output gate，不是客户生产系统。

## 11. 下一阶段路线建议

### 路线 A：验收与内部演示路线，推荐

- 冻结 v0.5b。
- 输出验收报告。
- 内部 Demo 复盘。
- 整理产品表达。
- 决定是否进入外部 Demo Review。

这是当前最推荐路线。它能最大化利用现有成果，把技术闭环转化为可讲清楚、可复盘、可决策的阶段成果。

### 路线 B：外部 Demo 准备路线

- external-demo-review.1。
- demo-packager.2。
- 外部演示脚本。
- 人工脱敏复核。
- 专家/客户预演。

这条路线适合在内部 Demo 通过后启动。重点不是再加功能，而是让演示材料、问题、答案、路径、报告都符合外部展示边界。

### 路线 C：客户试点路线

- v0.6-human-review-loop.1。
- correction rules 回灌。
- customer intake checklist。
- workspace packager。
- 部署说明。
- 最小 UI / Viewer。

这条路线适合在确认有真实试点对象后启动。它关注交付闭环，而不是继续扩大算法复杂度。

### 不推荐路线：立即 Agentic Retrieval

不推荐立即进入 Agentic Retrieval。原因是当前 deterministic routed retrieval + answer safety gate 已经能支撑内部 Demo，继续引入多步 Agentic Retrieval 会增加错误链路、调试成本和解释难度。应该先完成验收、内部演示和外部脱敏复核，再判断是否有必要进入 v0.5c / v0.6 的 agentic retrieval。

## 12. 阶段验收结论

- v0.5b 技术 MVP：通过阶段验收。
- 内部 Demo：可进行。
- 外部 Demo：需人工脱敏复核后进行。
- 客户交付：暂未达到。
- Agentic Retrieval：暂缓。
- 下一步：验收报告 + 内部 Demo 复盘 + 外部 Demo Review。

本阶段建议到此停止继续功能开发，把当前成果作为 v0.5b 技术 MVP 的验收基线。后续工作应围绕演示、复盘、脱敏复核和试点边界展开，而不是继续在已成立的技术闭环内做局部指标优化。
