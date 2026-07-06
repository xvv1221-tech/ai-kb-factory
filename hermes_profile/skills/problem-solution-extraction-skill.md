# problem-solution-extraction-skill

## 作用
从高价值文档中抽取问题、原因、措施、结果。优先处理：质量报告、8D 报告、会议纪要、项目总结、工艺验证报告。

## 阶段
v0.5a P0

## 输入
- 分类为"质量资料""会议纪要""研发项目资料""工艺资料"的文档解析文本
- 文件分类结果（用于判断是否需要抽取）

## 抽取字段

| 字段 | 说明 | 示例 |
|------|------|------|
| problem | 问题描述 | 涂层附着力不足，客户投诉 |
| root_cause | 根本原因 | 温度控制波动超出范围 |
| immediate_action | 临时措施 | 增加首件检验频率 |
| corrective_action | 长期整改措施 | 调整温控系统参数，增加监控 |
| verification_result | 验证结果 | 连续 30 天无异常 |
| unresolved_items | 未解决事项 | 温控系统升级需采购新设备 |

## 输出
- extracted_facts.jsonl（每条一个事实，含 source_file、page_no、confidence）

## 工具
- govern_documents.py (--task extract-facts)

## 提示词要点
- 只对质量/会议/研发/工艺类文档做抽取，不对其他类型文档强行抽取
- 如果文档没有明确的问题-原因-措施结构，不要编造
- 未解决事项是重要资产，不要遗漏
