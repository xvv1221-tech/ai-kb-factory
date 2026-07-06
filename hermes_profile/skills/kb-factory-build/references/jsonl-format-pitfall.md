# JSONL 格式陷阱

## 致命错误：多行 JSON ≠ JSONL

`parsed/pages/` 下的文件是 `.jsonl` 格式（每行一个 JSON 对象）。修复损坏文件时如果用了 `json.dump(data, fh, indent=2)`（多行美化），会导致 `read_jsonl()` 解析失败，报错：

```
json.decoder.JSONDecodeError: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)
```

因为 `read_jsonl` 逐行读取，第二行是 `  "file_id": ...`（缩进的 JSON 片段），不是完整的 JSON 对象。

## 修复

```python
# ❌ 错误：多行 JSON
with open(path, 'w') as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

# ✅ 正确：单行 JSONL
with open(path, 'w') as f:
    f.write(json.dumps(data, ensure_ascii=False) + '\n')
```

## 批量修复

```python
import json, os

for f in os.listdir(pages_dir):
    path = os.path.join(pages_dir, f)
    with open(path, 'r') as fh:
        content = fh.read()
    data = json.loads(content)  # 先尝试整体解析
    # 重新写为单行
    with open(path, 'w') as fh:
        fh.write(json.dumps(data, ensure_ascii=False) + '\n')
```

## 排查方法

治理工具报 JSON 错误时的排查顺序：
1. 先看 traceback——是否在 `read_jsonl` → `json.loads(line)` 位置
2. 是 → 检查 `parsed/pages/*.jsonl` 是否有换行
3. 有换行 → 批量转单行（见上）
4. 不是 → 检查 `parsed/structures/*.json` 和 review 下的 JSONL 文件
5. 还找不到 → 检查 workspace configs（llm_config.json、taxonomy.yaml）
