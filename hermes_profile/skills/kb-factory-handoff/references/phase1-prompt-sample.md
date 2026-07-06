# Phase 1 API Wrap — 完整提示词样本

以下是在本会话中实际生成并交付的 Codex 提示词。

## 任务背景

用户要开始 v0.6 产品化，第一步是把 CLI 工具包装为 Python API。
在写提示词之前，Agent 先用 execute_code 探查了：
- tools/ 目录下 27 个工具的结构（是否有 main()、argparse 用法）
- kb_harness/ 目录下的共享工具库
- 代表性工具的代码片段（scan_files.py, parse_documents.py, govern_documents.py）
- pyproject.toml 的包配置

确认了所有工具遵循同一模式：argparse → main() → build_tool_result → print(json)。

## 提示词关键设计决策

1. **分四阶段**：1 个试点 → 8 个核心 → 9 个评测 → 9 个辅助
2. **两种方案给 Codex 选**：方案 A（改原文件加 run()）+ 方案 B（api.py 重写）
3. **推荐方案 A**：在每个工具文件加 `run(kwargs: dict)` 函数，api.py 做薄包装
4. **验收标准可执行**：CLI 和 API 输出逐字段对比
5. **约束清单明确**：不删 main()、不改 kb_harness/、不提交 git

## 提示词结构

1. 任务目标
2. 项目结构（ASCII tree）
3. 现有代码模式（贴代码片段）
4. 具体执行方案（方案 A vs B）
5. 执行顺序（四个阶段）
6. 每个工具的修改模式（函数签名模板）
7. 代码约束（❌/✅）
8. 验收标准（可执行测试）

## 用户收到的操作指南

写完提示词后，告诉用户：
- 文件路径
- 怎么用（「复制粘贴到 Codex，加一句...」）
- 分阶段执行（先试点，通过后再继续）
