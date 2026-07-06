# Structures vs Pages 同步陷阱

## 症状

OCR 完成后，治理仍然跳过已 OCR 的文件，`files_skipped_requires_vision` 数字不变。

## 根因

治理（`govern_documents.py`）通过 **`parsed/structures/*.json`** 判断文件是否需要 OCR（检查 `requires_vision` 字段），**不是** `parsed/pages/*.jsonl`。

当 OCR 工具更新 pages 文件后，structures 文件中的 `requires_vision` 标志仍然是旧的 `true`。

## 修复

OCR 完成后，必须同步更新 structures：

```python
# 1. 找出所有 OCR 完成的 file_ids（从 pages/ 读取）
ocr_done_ids = set()
for f in os.listdir(pages_dir):
    data = json.loads(f.read_text())
    if data.get("requires_vision") == False and len(data.get("text", "")) > 50:
        ocr_done_ids.add(data.get("file_id"))

# 2. 更新对应的 structures
for f in os.listdir(struct_dir):
    data = json.loads(f.read_text())
    if data.get("file_id") in ocr_done_ids:
        data["requires_vision"] = False
        data["parse_status"] = "parsed"
        f.write_text(json.dumps(data, ensure_ascii=False) + '\n')
```

## 索密克实录

- Pages 已更新：1377 个 file_id 有 OCR 文本
- Structures 未更新：治理仍显示 1335 vision-skipped
- 修好后：governed 从 388 跳到 2106（5.4×）
