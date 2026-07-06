---
name: kb-factory-assess
description: AI 知识库工厂项目状态评估与 Demo 准备判断。覆盖接入检查、workspace/demo package 验证、自动化评测、Word 报告生成。当用户要求"检查项目状态"、"判断是否可 Demo"、"接入检查"、"生成评测报告"时触发。
---

# KB Factory 项目状态评估

## 触发条件

- 用户要求对 `ai-kb-factory-harness` 项目做"接入检查"
- 用户要求判断"是否可以进入内部/外部 Demo"
- 用户要求"检查项目状态"、"验收检查"
- 用户上传指令文档要求做 demo readiness assessment

## 核心约束（不可违反）

KB Factory 项目的接入评估有严格的操作边界：

- **不重新跑 DeepSeek / embedding API**
- **不重新生成答案、不重新建库**
- **不修改 workspace 和 demo package**
- **不进入 Agentic Retrieval**
- **不提交 Git / 不打 tag / 不 push**
- **不写大量新文档（除非确实必要）**

这些约束来自用户明确指令，不是可选建议。

## 交付格式铁律

**所有交付物必须输出为 Word (.docx)，不是 Markdown。** 用户明确反馈：「md文件操作不了」「输出为word吧」。日常交互可以用 Markdown 展示结果，但最终交付物（评测报告、测试方案、产品方案、计划文档）必须用 `python-docx` 生成 .docx 文件。

**不要给用户手工操作任务。** 用户说「怎么开始」「我不懂」「判断不了」时，不需要解释流程——直接替他做完。文档已脱敏（Document_001 等标签无法对应真实文件），评测只能用已有系统数据做自动化交叉验证。

## 工作流程

### 第一步：项目探查

进入项目目录，用 `execute_code` + Python `os` 模块做文件系统探查（参照 `reliable-filesystem-access` 技能的 fallback 策略——当 `terminal` 和 `search_files` 不可靠时直接切 execute_code）。

必须读取的文件：
- `docs/reports/AI知识库工厂_v0.5b_技术MVP阶段验收报告.md` — 阶段结论
- `demo_packages/demo_v0.5b_001/manifest.json` — demo_safe_candidate、approved/refused/blocked 数量
- `demo_packages/demo_v0.5b_001/demo_summary.md` — 快速摘要
- `demo_packages/demo_v0.5b_001/demo_questions.jsonl` — 演示问题集
- `demo_packages/demo_v0.5b_001/demo_script.md` — 演示流程
- `kb_workspace/<target>/workspace_meta.json` — workspace 元信息
- `kb_workspace/<target>/execution_log.md` — 工具执行记录
- `kb_workspace/<target>/reports/demo_readiness_summary.md` — demo 就绪摘要

### 第二步：状态判断

直接回答用户的 8 个判断问题：

1. workspace 是否存在
2. demo package 是否存在
3. demo_safe_candidate 是否为 true
4. approved/refused/blocked 数量
5. 内部 Demo 是否适合
6. 外部 Demo 是否适合
7. 是否需要继续开发
8. 是否应进入 Agentic Retrieval

回答必须直接、简短，引用 manifest.json 和验收报告中的具体数据。

### 第三步：自动化评测（唯一方式，无人工替代方案）

**文档已脱敏，用户无法对照原文验证。禁止给用户手工评分表。**

交叉验证五大数据源，自动计算每道题的 4 维评分（正确性/引用准确性/可读性/安全性）：
- `evals/demo_safe_answer_results.jsonl` — 安全门禁结果（含未脱敏 source_file 路径）
- `evals/evidence_verification_results.jsonl` — 证据验证结果（claim-level）
- `evals/answer_citation_eval_v2_calibrated_results.jsonl` — 引用评测
- `evals/expanded_routed_eval_results.jsonl` — 检索评测
- `evals/demo_answer_safety_metrics.json` — 安全门禁全局指标
- `evals/demo_answer_safety_report.md` — 安全报告

评测逻辑：
- 拒答题：检查 `final_answer == "当前知识库没有找到充分依据。"` 且 `safety_gate_passed == true`
- Approved 题：综合 retrieval recall、citation coverage、evidence verification 结果自动评分
- 可读性扣分项：重复短语（如"当前资料中可见，当前资料中可见"）、过长答案

### 第四步：输出 Word 报告

**不要把最终报告输出为 Markdown。** 用户明确要求 Word 格式（"md文件操作不了"）。

使用 `python-docx` 生成 .docx 文件，包含：
- 总结论（通过/不通过，绿色/红色大字）
- 评测汇总表（拒答题 + approved 题分开）
- 逐题详情（每题的答案、引用、评分、备注）
- 证据支撑（引用系统评测指标的原始数据）
- 已知风险与边界
- 下一步建议

## 格式规范

### Word 生成参考

```python
from docx import Document
from docx.shared import Pt, RGBColor
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

doc = Document()
style = doc.styles['Normal']
style.font.name = '微软雅黑'
style.font.size = Pt(11)

def set_cell_shading(cell, color):
    tc = cell._tc
    tcPr = tc.get_or_add_tcPr()
    shading = OxmlElement('w:shd')
    shading.set(qn('w:fill'), color)
    shading.set(qn('w:val'), 'clear')
    tcPr.append(shading)
```

常用颜色：
- 表头蓝：`D9E2F3`
- 通过绿：`C6EFCE`
- 警告黄：`FFEB9C`
- 次要灰：`RGBColor(0x66, 0x66, 0x66)`

## 反模式

- ❌ 给用户任何形式的「手工操作指南」「请你自己打分」——用户不需要懂怎么操作，直接替他做完
- ❌ 用户说「怎么开始」「我不懂」「判断不了」时给操作指南——**立即切换为全自动化，不问用户**
- ❌ 在「自动化评测」和「手工评分表」之间横跳——自动化是唯一路径
- ❌ 输出 .md 文件作为最终交付物——所有交付物输出 .docx
- ❌ 用大量自然语言描述替代自动化数据抽取
- ❌ 忽略用户「不要重跑」的约束，尝试执行工具
- ❌ 在评测报告中暴露未脱敏的原始文件路径
- ❌ 生成 .docx 时手搓 OOXML（8KB 朴素文件，丢失全部样式）——先查 skill 内有无预制脚本/模板，有就直接用；没有才新建脚本

## .docx 生成

预制脚本与格式规范详见 `references/docx-generation-pitfalls.md`。

已有预制脚本：
| 脚本 | 用途 |
|---|---|
| `scripts/make_commercial_report.py` | 制造业商业化差距诊断报告 |

运行方式：
```bash
~/.hermes/hermes-agent/venv/bin/python scripts/make_commercial_report.py [输出路径]
```

**重要**：不要通过 execute_code 运行 .docx 生成（沙盒无 python-docx）。始终写脚本到 scripts/ 目录，用 host venv Python 通过 terminal 运行。安装命令：`uv pip install python-docx --python ~/.hermes/hermes-agent/venv/bin/python`（无 pip，必须用 uv）。

## 相关技能

- `reliable-filesystem-access` — 当 terminal/search_files/read_file 不可靠时的 fallback 策略

## 架构产品化陷阱（关键教训）

**绝对不要把 Agent 替换为 CLI 或 Pipeline Runner。** 

v0.5b → v0.6 的正确路径不是「写一个 CLI 工具取代 Agent」，而是「把 kb_engineer profile + 工具链打包成可分发单元」。Hermes Agent 是产品的入口和大脑，底层工具链是执行层。去掉 Agent 就是退化为传统 RAG。

当用户讨论「产品化」「分发」时：
- ✅ 正确：「把 profile 打包成 GitHub repo，别人装 Hermes 后加载即可」
- ❌ 错误：「写 pipeline_runner.py + ai-kb CLI 替代 Agent」

## 参考文件

- `references/project-structure.md` — 项目目录结构、workspace 布局、eval 数据源交叉索引
- `references/architecture-productization-pitfall.md` — 架构产品化陷阱：为什么不能把 Agent 换成 CLI
- `references/pipeline-execution-pitfalls.md` — Pipeline 执行陷阱：tool mode 参数、PyMuPDF、大规模调整、环境检查、Embedding 提供商
- `references/enterprise-doc-reality.md` — 企业文档建库实录：2394 文件 → 453 治理，可治理率 ~20%，成本对照，限速实测
