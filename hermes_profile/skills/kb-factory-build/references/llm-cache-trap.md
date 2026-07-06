# LLM 缓存陷阱

## 问题

`govern_documents.py` 的 LLM Gateway 按 `(file_hash, task_type, model, prompt_version)` 缓存响应。修改治理 prompt 后，缓存 key 不变 → 旧缓存命中 → 新 prompt 从未送进 LLM。

## 症状

- 治理 <30 秒完成
- metrics（files_governed, files_skipped_*）与上次完全一致
- `logs/llm_calls.jsonl` 行数不增长（或只增长极少量）

## 修复

```bash
# 1. 清缓存
rm -rf kb_workspace/<ws>/.cache/llm_gateway/

# 2. 清旧元数据（否则 governance 认为已治理完成）
rm -f kb_workspace/<ws>/metadata/file_metadata.jsonl

# 3. 重跑
$VENV tools/govern_documents.py --workspace <ws> --mode real --task all --max-llm-calls 3000
```

## 索密克实录

- 第一次治理（无 Ontology prompt）：388 文件，~40 分钟
- 第二次治理（加 Ontology prompt，未清缓存）：**9 秒完成，1198 文件全缓存命中，prompt 未生效**
- 第三次治理（清 1359 条缓存 + 清元数据）：1198 文件真实调用，~2 小时

教训：**改 prompt 必清缓存。治理 <1 分钟 = 红旗。**
