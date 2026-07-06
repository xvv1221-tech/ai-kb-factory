# 治理进程管理速查

## 死信判断

| 信号 | 含义 |
|---|---|
| `duration_seconds: 0.0` + `status: failed` | 闪退死信，忽略 |
| `status: running` + `logs/llm_calls.jsonl` 行数在增长 | 活进程 |
| `exit_code: 1` + `error_code: GOVERN_DOCUMENTS_FAILED` | 治理阶段报错，查 logs |
| `exit_code: -15` | 被手动 kill |

**多条死信堆积时：** `process(action='list')` 获取所有 PID，最新 + 增长中的是活的，其余全忽略。

## 进度监控

```bash
# 唯一可靠的进度指标 — wc -l 可能返回空输出，优先用 Python 计数
python3 -c "
with open('kb_workspace/<name>/logs/llm_calls.jsonl') as f:
    print(sum(1 for l in f if l.strip()))
"

# 预期总调用 ≈ 治理文件数（从 build_report.md 的 Governance modes 获取）
# 高峰期 ~38/min（含缓存命中 — 重跑时）
# 稳定期 ~6-7/min（纯 API 调用，无缓存）
# DeepSeek 限速是主要瓶颈，非网络延迟
```

| 文件数 | 预计耗时（首次/无缓存） | 预计耗时（重跑/有缓存） |
|---|---|---|
| 50 | ~7 min | ~2 min |
| 200 | ~30 min | ~5 min |
| 500 | ~75 min | ~13 min |
| 1200 | ~3 小时 | ~30 min |
| 2000+ | ~5 小时 | ~50 min |

> ⚠️ 首次治理纯 API 调用速率约 6-7/min，不是 9/min。之前的 90min 估算是缓存命中的重跑场景。首次治理请按 6/min 规划。

## Cron 监控输出格式

治理运行期间，cron 每 2 分钟推送进度。标准输出格式：

```
📊 索密克知识库治理进度
━━━━━━━━
LLM调用: 95/1198 (7.9%)
速率: ~6.8次/分钟
预计剩余: ~163分钟
元数据: ❌ 未生成
```

目标数从上一轮 `build_report.md` 的 `Governance modes: {'real_gateway': <N>, ...}` 获取。

## 去重报告解析（duplicate_report.jsonl）

`review/duplicate_report.jsonl` 每行是一个**被去重的文件**（不是唯一文件），同一原始文件可被多个重复文件引用。统计唯一文件必须按 `file_id` 去重：

```python
from collections import Counter
import json

level_counter = Counter()
unique_by_level = {'L1': set(), 'L2': set(), 'L3': set(), 'L4': set()}

with open('review/duplicate_report.jsonl') as f:
    for line in f:
        obj = json.loads(line)
        level = obj['level']
        file_id = obj['file_id']
        level_counter[level] += 1
        unique_by_level[level].add(file_id)

print(f"L1 (hash dup, skip LLM):   {len(unique_by_level['L1'])} 文件")
print(f"L2 (version dup, skip LLM): {len(unique_by_level['L2'])} 文件")
print(f"L3 (suspected version → LLM): {len(unique_by_level['L3'])} 文件")
print(f"L4 (unique → LLM):           {len(unique_by_level['L4'])} 文件")
print(f"Total lines (NOT unique):    {sum(level_counter.values())}")
```

**注意：** 未出现在 duplicate_report 中的文件同样是 L4 级别（独特文件，需送 LLM）。完整治理文件数 = L3 unique + L4 unique + 未出现在报告中的文件。

## JSONL 陷阱

治理读 pages 用 `read_jsonl`——**每行必须是一个完整 JSON，不能多行**。

```python
# ✅ 正确
fh.write(json.dumps(data, ensure_ascii=False) + '\n')

# ❌ 错误 — 报错 "Extra data: line 2 column 1"
json.dump(data, fh, ensure_ascii=False, indent=2)
```

## Structures 同步

修改 `parsed/pages/*.jsonl` 后，**必须同步修改 `parsed/structures/*.json`**。治理通过 structures 判断 vision 状态，不是 pages。

## 治理无中间产出

元数据文件（`metadata/file_metadata.jsonl`）在治理**全部完成后**才写入。中途崩溃 → 丢失所有已完成工作。但重跑时 LLM gateway 缓存会命中，不重复计费。

## 崩溃恢复

1. 直接重跑 `govern_documents.py`（相同参数）
2. LLM Gateway 有 sha256 缓存 → 已治理文件从缓存读，**不重复计费**
3. 只有未缓存的新文件走真实 API
4. 重跑耗时和首次接近（瓶颈是 DeepSeek 限速，不是缓存）

## Ontology Prompt 生效前提 ⚠️

修改 `govern_documents.py` 的 system prompt 后，**必须清缓存重跑治理**。否则 LLM Gateway 返回旧缓存，新 prompt 不生效。

**判断缓存命中：** 治理 <30s 完成 = 全缓存命中（prompt 未生效）。正常 1184 文件约 96 分钟。

**清缓存 + 重跑步骤：**
```bash
# 1. 删除 LLM 缓存
rm -rf <workspace>/.cache/llm_gateway/

# 2. 删除旧元数据
rm -f <workspace>/metadata/file_metadata.jsonl

# 3. 提高 token 预算（Ontology prompt 比原版长）
$VENV tools/govern_documents.py --workspace <ws> --mode real --task all \
    --max-llm-calls 3000 --max-token-budget 6000000000
```

## 预算超标 `LLM_BUDGET_EXCEEDED` ⚠️

**症状：** llm_calls 中 status="blocked"、error_code="LLM_BUDGET_EXCEEDED"。元数据中大量 `llm_failed`。

**原因：** prompt 变长后每个文件消耗更多 token，`--max-token-budget` 默认值（30亿）不够。索密克 1198 文件需要 60 亿。

**修法：** 翻倍预算重跑。已处理文件走缓存不重复计费。索密克从 571 governed/627 failed → 1184 governed/14 failed。

## SiliconFlow key 耗尽

OCR 大量调用后可能触发 403：`HTTP Error 403: Forbidden`。

- 免费额度约 1000-2000 次
- OCR 1148 页 ≈ 1148 次
- 向量嵌入 8000 chunks / 32 batch ≈ 250 次
- 超限后换 key 或用 mock 向量（FTS 不受影响）
