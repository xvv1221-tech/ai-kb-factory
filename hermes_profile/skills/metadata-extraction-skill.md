# metadata-extraction-skill

## 作用
从文档中抽取结构化元数据：产品、项目、工艺、质量、标准、客户、供应商等实体。

## 阶段
v0.5a P0

## 输入
- 解析文本（parsed/pages/）
- 文件分类结果

## 抽取实体类型

| 实体类型 | 说明 | 示例 |
|---------|------|------|
| products | 产品名称/型号 | A产品、B-2000 |
| projects | 项目名称/编号 | A产品研发项目、2024技改项目 |
| customers | 客户名称 | XX公司 |
| processes | 工艺名称 | 涂层工艺、热处理 |
| equipment | 设备名称 | 涂装线、烘箱 |
| standards | 标准编号 | GB/T 1234-2023 |
| issues | 质量问题 | 涂层脱落、附着力不足 |
| materials | 物料/原材料 | 环氧树脂 |

## 输出
- file_metadata.jsonl（每文件一条，含 entities 字段）
- industry_glossary.jsonl（从实体中自动提取的术语表初版）

## 工具
- govern_documents.py (--task extract)

## 提示词要点
- 只抽取文档中明确出现的实体，不推断
- 标准编号保留完整格式（含年份）
- 同一实体多种写法时，优先保留完整名称
