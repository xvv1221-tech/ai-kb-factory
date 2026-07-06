# JSONL 格式陷阱：多行 JSON 导致 read_jsonl 崩溃

## 症状

`govern_documents.py` 瞬间失败（`duration_seconds: 0.0`），报错：
```
json.decoder.JSONDecodeError: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)
```

所有 JSON/JSONL 文件单独验证都正确，但工具就是报 JSON 解析错误。

## 根因

`read_jsonl()` 按**行**读取，每行必须是一个完整的 JSON 对象。但修复损坏文件时用了 `json.dump(data, fh, indent=2)`，写出的是**多行 pretty-printed JSON**：

```json
{
  "file_id": "xxx",
  "text": "yyy"
}
```

`read_jsonl()` 读第一行 `{` → 不是有效 JSON → 崩溃。

## 正确格式

JSONL 文件每条记录必须是**单行**：

```python
# ✅ 正确
fh.write(json.dumps(data, ensure_ascii=False) + '\n')

# ❌ 错误
json.dump(data, fh, ensure_ascii=False, indent=2)
```

## 修复

批量将多行 JSON 转为单行：

```python
for f in os.listdir(pages_dir):
    content = f.read_text()
    if '\n' in content.strip():
        data = json.loads(content)
        f.write_text(json.dumps(data, ensure_ascii=False) + '\n')
```

## 索密克实录

418 个 corrupted JSON 文件被修复（原始 parse 阶段写坏的），1529 个多行文件被转为单行。共 5 次治理失败后才定位到根因——因为每个文件单独验证都正确，只有 read_jsonl 的逐行读取逻辑暴露了问题。
