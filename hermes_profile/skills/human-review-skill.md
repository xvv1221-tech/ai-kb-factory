# human-review-skill

## 作用
生成人工审核项和修正记录。处理低置信度分类、标签、实体、敏感内容命中、重复/版本冲突。

## 阶段
v0.5a P0

## 敏感扫描（两级）

### Stage 1 预扫描
- 检查文件名、文件路径、目录名、扩展名、抽样预览内容
- 输出：review/sensitive_prescan_hits.jsonl

### Stage 3.5 全文扫描
- 对 parsed/pages/ 的解析文本做全文正则匹配
- 输出：review/sensitive_text_hits.jsonl
- 命中阻断级敏感内容（severity=blocked）的文件不得进入 Stage 4

## 审核规则

| 规则 | 处理 |
|------|------|
| confidence ≥ 0.85 | 批量确认（status=approved），允许抽查 |
| 0.65 ≤ confidence < 0.85 | 普通审核队列（status=pending） |
| confidence < 0.65 | 重点审核队列（status=pending，severity=high） |
| 分类为"其他资料" | 必须人工确认（status=pending） |
| 敏感内容命中（severity=warning） | 敏感审核队列（status=pending） |
| 敏感内容命中（severity=blocked） | 阻塞（status=blocked），不发送 LLM API |
| 重复/版本关系不确定 | 人工确认（status=pending） |

## 审核状态

| status | 含义 | 是否阻塞 |
|--------|------|---------|
| pending | 待人工审核 | 否（v0.5a 不阻塞继续建库） |
| approved | 已确认，AI 结果正确 | 否 |
| modified | 已修正，人工覆盖 | 否 |
| rejected | 已驳回 | 否（不进入知识库，但保留记录） |
| skipped | 已跳过 | 否 |
| blocked | 阻断，不得处理或入库 | **是**（阻塞对应文件） |

## 输出
- review/review_items.jsonl（含 item_id、file_id、review_type、field、ai_value、confidence、status、severity）
- review/correction_rules.jsonl（人工修正记录：原值 + 修正值 + 修正原因）
- build_report.md 中必须标记 pending 风险数量
