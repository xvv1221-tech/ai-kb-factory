# contextual-chunking-lite-skill

## 作用
生成带上下文的语义 chunk（Lite 版）。基于文档结构还原上下文路径，不做复杂语义切分。

## 阶段
v0.5a P0

## 算法（方案 A：固定长度 + 上下文增强）

1. 从 parsed/structures/ 读取文档结构（标题层级 H1→H2→H3）
2. 按 500 字符切块，50 字符重叠
3. 每个 chunk 附加 context_header：`文件名 > 章节路径 > 子章节`
4. 附加 metadata：分类、产品、项目、工艺、页码、来源文件

## 输入
- parsed/pages/ 解析文本
- parsed/structures/ 文档结构
- metadata/file_metadata.jsonl 分类和实体信息

## 输出
- chunks/chunks.jsonl，每行一个 chunk，含：
  - chunk_id
  - content（500 字以内）
  - context_header（文件路径 > 章节路径）
  - category_level1, category_level2
  - document_type
  - product, project, process（从 entity 字段取）
  - page_no
  - source_file_id, source_file_name

## 工具
- build_contextual_chunks.py

## 注意
- v0.5b 升级为语义切块（按标题层级、表格边界、段落边界切）
- 当前 Lite 版不做语义边界判断，只在句号处截断（不截断句子中间）
