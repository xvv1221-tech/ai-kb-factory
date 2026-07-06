# OCR 后重建完整序列

## 触发条件

OCR 完成后必须重建治理→chunk→索引→Wiki→报告全链路。不能只重跑治理。

## 序列

```bash
WS=kb_workspace/<name>
VENV=~/.hermes/hermes-agent/venv/bin/python

# 1. OCR（如果还没跑）
$VENV tools/cloud_ocr.py --workspace $WS

# 2. 清除 vision 标志（⚠️ 必须同步 pages + structures！）
$VENV -c "
import json, os
ws = '$WS'
# 从 pages 找出 OCR 完成的 file_ids
pages = {}
for f in os.listdir(f'{ws}/parsed/pages'):
    try:
        with open(f'{ws}/parsed/pages/{f}') as fh: d = json.load(fh)
        if d.get('parse_status') == 'ocr_completed':
            pages[d['file_id']] = f
    except: pass

# 更新 pages
for fid, fname in pages.items():
    with open(f'{ws}/parsed/pages/{fname}') as fh: d = json.load(fh)
    d['requires_vision'] = False; d['parse_status'] = 'parsed'
    with open(f'{ws}/parsed/pages/{fname}', 'w') as fh:
        fh.write(json.dumps(d, ensure_ascii=False) + '\n')

# 同步 structures（⚠️ 关键！治理读的是 structures）
for f in os.listdir(f'{ws}/parsed/structures'):
    try:
        with open(f'{ws}/parsed/structures/{f}') as fh: d = json.load(fh)
        if d['file_id'] in pages:
            d['requires_vision'] = False; d['parse_status'] = 'parsed'
            with open(f'{ws}/parsed/structures/{f}', 'w') as fh:
                fh.write(json.dumps(d, ensure_ascii=False) + '\n')
    except: pass

# 删除旧的 vision_review_items（治理会重新生成）
import os as _os
vp = f'{ws}/review/vision_review_items.jsonl'
if _os.path.exists(vp): _os.remove(vp)
print(f'Cleared vision flags for {len(pages)} files')
"

# 3. 清理旧产出
rm -f $WS/metadata/*.jsonl $WS/chunks/chunks.jsonl $WS/indexes/fts/fts.sqlite
rm -rf $WS/indexes/vector/

# 4. 重跑治理（DeepSeek 限速 ~9/min，耐心等）
DEEPSEEK_API_KEY=xxx $VENV tools/govern_documents.py --workspace $WS --mode real --task all --max-llm-calls 3000

# 5. 重跑后续
$VENV tools/build_contextual_chunks.py --workspace $WS
$VENV tools/build_fts_index.py --workspace $WS
# 向量嵌入（SiliconFlow，注意不要耗尽免费额度）
$VENV tools/build_vector_index.py --workspace $WS --mode real --provider siliconflow
$VENV tools/generate_wiki_seed.py --workspace $WS
$VENV tools/generate_build_report.py --workspace $WS
```

## 常见陷阱

### 1. 只改了 pages 没改 structures
治理读 `parsed/structures/*.json` 的 `requires_vision` 标志判断是否跳过。改了 pages 但没改 structures → 治理还是跳过 → 白等 1.5 小时。

### 2. JSONL 多行陷阱
修复 pages 文件时用 `json.dump(indent=2)` → 多行 JSON → `read_jsonl` 解析失败。必须用 `json.dumps() + '\n'`。

### 3. 旧元数据干扰
重跑治理前必须删除旧 `metadata/` 下的文件。否则 `read_jsonl` 读到旧 + 新混合数据，或旧文件残留导致判断错误。

### 4. DeepSeek 限速
治理 2000 文件大约 90 分钟。不要中途检查——元数据在最后一次性写入，中间没有任何产出。

### 5. SiliconFlow key 耗尽
OCR 1148 页 + 向量嵌入 8000 chunks 可能耗尽免费额度。症状：HTTP 403 Forbidden。对策：换 key 或用 mock 向量（FTS 仍可用）。
