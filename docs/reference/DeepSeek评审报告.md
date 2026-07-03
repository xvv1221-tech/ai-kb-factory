# AI 知识库工厂 v0.4.1 评审报告

**评审对象**：`AI知识库工厂_数字知识工程师Agent_MVP开发方案_v0.4.1_含架构背景评审版`  
**评审日期**：2026-07-02  
**评审人**：小莫  

---

## 总体判断

v0.4.1 是一次激进的架构 pivot——从「软件系统」转向「Agent Profile」。方向有道理：利用现有 Hermes Runtime 快速验证，把核心资产沉淀在 Skill、工具和 Workspace 而非自研 Agent。但 10 个待审问题中，**3 个是硬伤，2 个需要严重警告**。

---

## 逐题评审

### 1. 基于 Hermes Profile 而不是自研 Agent Runtime，是否适合 7-14 天 MVP？

**判分**：⚠️ 可行，但范围必须拆分

**技术上可行**，但文档有一个内部矛盾：v0.4a 的 P0 Skill 清单里同时包含了建库闭环 Skill 和 Wiki/Agentic Retrieval 的 Skill。如果 v0.4a 真要做 Wiki + Agentic Retrieval，7-14 天不可能。如果 v0.4a 只做建库闭环（扫描→解析→分类→chunk→报告），14 天可行。

**Hermes 做 pipeline 的根本风险**：Hermes 是对话式 Agent，不是批处理 pipeline runner。10+ 步流程中，Agent 可能：
- 跳过某个步骤
- 调错工具
- 说「已完成」但实际没调工具（LLM 常见幻觉）
- 在长对话中丢失上下文

**建议**：
1. v0.4a 砍掉 Wiki 和 Agentic Retrieval 的 Skill，只做建库闭环
2. 先写一个 5 行 bash 脚本验证纯工具链路（`scan → parse → classify → chunk → report`）能跑通，再让 Agent 接管
3. 加 pipeline checklist + 工具输出验证 + 分段会话（见第 7 题）

---

### 2. Skill Pack + CLI Tool Harness + Workspace 是否足以形成可迁移护城河？

**判分**：✅ 方向对，但护城河不在「有」，在「有多好」

三件套的可迁移性没问题：Skill 是 markdown，工具是 Python 脚本，workspace 是文件夹。纯文件，不绑定任何 Runtime。

但文档把「Skill Pack」当成资产，在它被验证之前就过度包装了。真正的护城河不是「有 14 个 Skill」，而是：

| 真正的护城河 | 当前状态 |
|-------------|---------|
| 制造业分类体系（14 类一级分类 + few-shot 示例） | 有框架，未经验证 |
| 人工修正规则库（correction_rules） | 空的 |
| 评测集（15-20 道黄金题 + 真实失败案例） | 空的 |
| 行业术语表（产品名、工艺名、标准号的同义词映射） | 没提 |

护城河不是写出来的，是跑出来的。v0.4a 跑完第一批 30-50 个文件后，把修正记录、失败案例、评测结果写进 workspace——那才是护城河的起点。

---

### 3. 第一版就引入 LLM Wiki 和 Agentic Retrieval，会不会过重？

**判分**：❌ 过重，必须拆分

v0.4.1 的 P0 Skill 清单里同时有建库闭环 Skill 和 Wiki/Agentic Retrieval Skill，但 v0.4a 的交付物不应该包含这些：

| 应属 v0.4a（建库） | 应属 v0.4b（检索） |
|---------------------|---------------------|
| `kb-intake-skill` | `llm-wiki-generation-skill` |
| `manufacturing-classification-skill` | `agentic-query-planning-skill` |
| `document-governance-skill` | `knowledge-routing-skill` |
| `contextual-chunking-skill` | `evidence-verification-skill` |
| `build-report-skill` | |

如果 v0.4a 建库本身就跑不通，无法区分是建库的问题还是 Wiki/Retrieval 的问题。**先让建库闭环能稳定产出高质量 chunk 和 metadata，再往上盖 Wiki 和检索。**

---

### 4. RAG 层不做纯向量 baseline，直接做 Query Planning + Routing + Evidence Verification，是否可执行？

**判分**：❌ 高风险，必须加最小 baseline

文档说「不做纯传统 RAG baseline，会误导产品方向」。这个判断有两个问题：

**第一，baseline 不是为了展示产品方向，而是让你知道每一步改进的增量价值。** 如果直接做 Agentic Retrieval 但 Recall@5 只有 30%，你不知道是建库质量差（chunk 不好），还是检索架构差（routing 不对），还是两者都差。

**第二，Agentic Retrieval 的每个组件都可能独立失败。** Query Planning 可能拆错问题，Knowledge Router 可能选错数据源，Evidence Verifier 可能误判。没有 baseline，无法定位故障。

**建议**：v0.4a 跑一个纯向量 top-5 + 简单引用（1 天工作量），v0.4b 和这个 baseline 对比。这不是「误导产品方向」，是「工程常识」。

---

### 5. CLI 工具边界是否合理：哪些交给 Agent 判断，哪些必须由工具确定性执行？

**判分**：⚠️ 原则对，但三个边界情况没覆盖

| 边界情况 | 问题 | 建议 |
|---------|------|------|
| 分类任务 LLM 调用归属 | `govern_documents.py` 需要调 LLM 做分类。是工具内部调，还是 Agent 调了传给工具？ | 工具内部调（通过 Gateway），Agent 只触发和审核。Agent 直接调 LLM 会绕过缓存和成本控制。 |
| 切块策略传参 | 文档说「Agent 判断切块策略」，但工具怎么接收策略？ | 工具接受 `--strategy` 参数（如 `--strategy sop_document`），Agent 输出策略名，不用自然语言传策略。 |
| 工具失败恢复 | `parse_documents.py` 对某个 PDF 失败，谁负责重试/换解析器？ | 工具返回结构化错误（`error_code + failed_file_id`），Agent 判断恢复策略。**重试逻辑在工具内部**，Agent 只决定是否重试。 |

---

### 6. Workspace 文件结构是否足够支持后续产品化、Viewer 和客户交付？

**判分**：✅ 基本够，但缺两个关键能力

| 缺失 | 为什么重要 |
|------|-----------|
| **workspace diff/compare** | 同一批资料跑两次建库（换了 prompt），怎么对比差异？人工修正后重新建库，怎么知道哪些修正被覆盖了？ |
| **workspace packager** | 客户交付需要打包成可浏览的交付物（zip + 静态 HTML viewer），不是扔一个文件夹。 |

**建议**：在 workspace 根目录加 `workspace_meta.json`，记录建库时间、Agent 版本、Skill 版本、工具版本、文件 hash 清单。这是 diff 的基础。

---

### 7. 如何控制 Hermes Profile 的非确定性，避免 Agent 跑偏或工具调用混乱？

**判分**：❌ 这是 v0.4.1 最大的单一风险，文档应对严重不足

文档的控制手段（task.md、Skill 约束、工具规范）是必要的，但不够。以下场景在长 pipeline 中大概率发生：

| 风险场景 | 概率 | 当前应对 |
|---------|------|---------|
| Agent 跳过某个 pipeline 步骤 | 中 | 无。execution_log.md 是事后记录，不能阻止跳过。 |
| Agent 调错工具 | 中 | 无。 |
| Agent 说「已完成」但实际没调工具 | **高** | 无。LLM 经常「假装」执行。 |
| 长对话中 Agent 丢失上下文 | **高** | 无。100+ 轮对话后 Agent 可能忘记前面做了什么。 |

**建议加三个硬约束**：

1. **Pipeline checklist**：在 `task.md` 里放 checkbox 清单，Agent 每完成一步必须更新。如果下一步的前置步骤没打勾，Agent 不能继续。
2. **工具输出验证**：Agent 调用工具后，必须读取工具输出的 JSON 文件并确认 `status: success`，不能只看工具返回的文本摘要。
3. **分段会话**：不要在一个超长会话里跑完整条 pipeline。每完成一个大阶段（扫描→解析→治理→chunk），结束当前会话，下一个会话从 workspace 读取上一阶段的输出继续。避免上下文丢失，也便于调试。

---

### 8. 如果未来替换为 Codex / Claude Code / 其他 Agent Runtime，这套 Skill 和 Tool 是否足够可迁移？

**判分**：✅ 基本可迁移，但 Profile 层需要抽象

| 组件 | 可迁移性 | 说明 |
|------|---------|------|
| Skill（.md 文件） | ✅ 完全可迁移 | 纯文本，任何 Agent 都能加载 |
| CLI 工具（.py 脚本） | ✅ 完全可迁移 | 标准 Python，不依赖 Hermes |
| Workspace（文件夹） | ✅ 完全可迁移 | 纯文件结构 |
| Profile 配置（SOUL.md、角色设定） | ⚠️ 需要翻译 | 不同 Runtime 的 system prompt 格式不同 |
| Memory（规则、偏好） | ⚠️ 需要翻译 | `workspace/memory/` 里的文件可迁移，但 Hermes 内置 memory 不可迁移 |
| Gateway 配置 | ⚠️ 需要重写 | API key、限流、缓存逻辑和 Runtime 绑定 |

**建议**：把 Profile 的核心约束（角色设定、工作原则、Pipeline checklist）写成 `workspace/AGENT.md`，和 Skill 一样纯文本。换 Runtime 时只需要改 Runtime 的加载方式，不改内容。

---

### 9. v0.4a / v0.4b / v0.4c 的开发阶段是否合理，是否能更快做 Demo？

**判分**：⚠️ 偏乐观，建议调整

| 阶段 | 文档周期 | 建议周期 | 理由 |
|------|---------|---------|------|
| v0.4a | 7-14 天 | **14-21 天** | 7 个 Skill + 6 个 CLI 工具 + 调试 + 真实数据跑通。7 天只够写代码，不够调试。 |
| v0.4b | 7-14 天 | **14-21 天** | Agentic Retrieval 的 4 个组件（Query Planning、Routing、Evidence、Wiki）都需要独立调试。 |
| v0.4c | 7 天 | 7 天 | 评测和 Demo 打磨，时间合理。 |
| **总计** | 21-35 天 | **35-49 天** | |

**能不能更快做 Demo？** 可以。砍掉 v0.4a 的 Wiki 和 Agentic Retrieval Skill，v0.4a 只做建库闭环（14 天），然后立刻录一个 Demo：展示 Agent 从杂乱文件夹自动产出结构化元数据 + chunk + 建库报告。这个 Demo 不需要检索和问答，**建库本身就是最有说服力的展示。**

---

### 10. LLM API 模式下的敏感资料保护和成本控制是否足够？

**判分**：⚠️ 基本够用，但缺两道关键防线

**敏感资料保护的盲区**：文件内容可能包含敏感信息，但文件名和文本预览（前 500 字）里没有。比如一份 50 页的 PDF，前 3 页不敏感，第 30 页有客户报价单。LLM 分类时只发了前 500 字预览，后续摘要/抽取时可能发送更多内容。

**建议**：加 `sensitive_content_scan.py` 工具，在发送 LLM 前对全文跑正则匹配（手机号、身份证号、金额、客户名称关键词），命中后标记为「需人工确认」。

**成本控制的盲区**：Agent 可能在非预期路径上反复调用 LLM（比如在「思考」阶段自己调了好几次），这些调用不走 Gateway 的缓存和限流。

**建议**：在 Hermes Profile 层面设**会话级 LLM 调用上限**（如单次建库任务最多 200 次 LLM 调用），超过上限自动暂停并要求人工确认。这是防止 Agent 跑飞的最后一道防线。

---

## 10 题判分总览

| # | 问题 | 判分 | 一句话 |
|---|------|------|--------|
| 1 | Hermes Profile 7-14 天 MVP | ⚠️ 可行但需拆分 | v0.4a 只做建库闭环，14 天可行 |
| 2 | Skill Pack 护城河 | ✅ 方向对 | 护城河不在「有」，在跑过真实数据后的「有多好」 |
| 3 | Wiki + Agentic Retrieval 过重 | ❌ 过重 | 必须拆到 v0.4b，v0.4a 只做建库 |
| 4 | 不做 baseline | ❌ 高风险 | 加 1 天纯向量 baseline，否则无法定位故障 |
| 5 | CLI 工具边界 | ⚠️ 缺边界定义 | 补三个边界规则（LLM 调用归属、策略传参、失败恢复） |
| 6 | Workspace 结构 | ✅ 基本够 | 补 workspace diff 和 packager |
| 7 | Hermes 非确定性 | ❌ **最大风险** | 必须加 pipeline checklist + 工具输出验证 + 分段会话 |
| 8 | 可迁移性 | ✅ 基本可迁移 | Profile 层需抽象为 AGENT.md |
| 9 | 开发阶段 | ⚠️ 偏乐观 | v0.4a 建议 14-21 天，总计 35-49 天 |
| 10 | 安全和成本 | ⚠️ 缺两道防线 | 补全文敏感扫描 + 会话级 LLM 调用上限 |

---

## 优先级排序

**三个必须立即修的问题**（不修则 v0.4a 大概率跑不完）：

1. **第 7 — Hermes 非确定性**（Pipeline checklist + 工具输出验证 + 分段会话）
2. **第 3 — 范围过重**（v0.4a 砍掉 Wiki 和 Agentic Retrieval 的所有 Skill）
3. **第 4 — 缺 baseline**（加 1 天纯向量检索作为对比基线）

**两个强烈建议修的问题**：

4. **第 5 — CLI 工具边界**（三个边界规则定义）
5. **第 10 — 安全和成本**（全文敏感扫描 + 会话级调用上限）

**两个可以后续迭代的问题**：

6. **第 6 — Workspace diff/packager**
7. **第 8 — Profile 层抽象为 AGENT.md**