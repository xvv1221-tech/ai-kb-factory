# build-report-skill

## 作用
生成建库报告、风险清单、改进建议。

## 阶段
v0.5a P0

## 输入

- file_inventory.json
- metadata/file_metadata.jsonl
- review/review_items.jsonl（含 pending/blocked 统计）
- review/correction_rules.jsonl
- review/taxonomy_accuracy.json
- retrieval/baseline_smoke_results.jsonl（v0.5a smoke test 结果）
- evals/baseline_metrics.json
- cost_records（API 成本数据）

## 输出
- reports/build_report.md，包含：

### 必需章节
1. **项目概况** — 来源、文件数、处理时间、workspace_meta
2. **资料分布** — 按格式、分类、目录统计
3. **解析质量** — 成功/失败/低质量/扫描件统计
4. **敏感扫描结果** — pre-scan + text-scan 命中统计、blocked 数量
5. **知识治理结果** — 分类准确率、摘要/标签/实体抽取情况
6. **重复和版本问题** — 精确重复、疑似版本统计
7. **人工审核状态** — approved/pending/blocked 各多少
8. **pending 风险** — 明确标注 pending review items 数量及影响
9. **知识缺口** — 缺少的资料类型、未覆盖的产品/项目/工艺
10. **Shadow Baseline Smoke Test** — 向量索引正常性、smoke query 结果
    - **注意**：v0.5a 不宣称 Recall@5/Precision@5 正式准确率
11. **API 成本明细** — 调用次数、token 消耗、费用合计 vs 预算
12. **优化建议** — 需要补资料、修正规则、改进解析工具

## 工具
- generate_build_report.py
