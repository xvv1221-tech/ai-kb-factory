# Pipeline 执行陷阱（suomike 2394 文件建库实录）

## 工具调用陷阱

### sensitive_content_scan.py 的 mode 参数

**错误**：`--mode text`
**正确**：`--mode parsed_text`（预扫描用 `--mode prescan`）

### PDF 解析需要 PyMuPDF

必须在 Hermes venv 中安装：`pip install pymupdf>=1.24`

### 必须用 venv Python

```bash
~/.hermes/hermes-agent/venv/bin/python tools/govern_documents.py ...
```

### 文件清单的 status 字段

`file_inventory.json` 中文件状态是 `status: "supported"`，不是 `supported: true/false`。

## 大规模建库调整

- 治理 2000+ 文件需 `--max-llm-calls 3000`，用 terminal background 模式（execute_code 有 300s 上限）
- DeepSeek 限速：初始 ~38/min → 稳定 ~9/min。2000 文件 ≈ 3-4 小时
- 实际治理数 ≈ 总文件数 × 20-25%（大量扫描件/图片跳过）

## Pipeline 顺序（✅ v0.6 已修正）

v0.5b: Stage 4 治理 → Stage 5 去重（错误）
v0.6: Stage 4 去重 → Stage 5 治理

`detect_duplicates.py` 输出 L1-L4 分级标记，`govern_documents.py` 读取后自动跳过 L1（sha256重复）和 L2（同名同大小版本）。

## Embedding 提供商实测

| 提供商 | 结果 | 备注 |
|---|---|---|
| DeepSeek | ❌ HTTP 400 | 无 Embedding API |
| OpenAI | ❌ HTTP 401 | 需有效 key |
| **SiliconFlow** | ✅ | Qwen3-VL-Embedding-8B, 4096维, 14-15/s |

Gateway 已支持自动分批（`batch_size=32`）。

## search_routed.py 挂死 + 查询路由修复（✅ v0.6）

**症状**：任何查询都超时 >60s。

**根因**：`load_vector_index()` 无条件加载 1.5GB 向量文件（272 秒）。中文查询被 `query_type_router.py` 默认路由到 `hybrid`（需嵌入），然后卡死。

**修复**：
1. `search_routed.py`：向量索引懒加载，仅 hybrid/vector 查询时才读
2. `query_type_router.py`：默认回退 hybrid → fts
3. 两者配合后：中文查询 0.1s 返回 3 条结果

## FTS5 中文搜索

`build_fts_match_query()` 的 CJK ngram 破坏了查询。已修复为中文直传 FTS5。

## API Key 三个坑

1. 变量名：`api_key_env` 须与环境变量一致
2. 位置：同时写入 `workspace/.env` 和项目根 `.env`
3. `load_env_files` 读 `Path.cwd()/.env`，cwd 在不同上下文不同

## generate_answers.py（✅ v0.6）

新增 `--question "xxx"` 支持即兴问答。

## cost_estimate.py（✅ v0.6）

新增 post-parse 调整：基于 `parsed/pages/` 实际文本文件数修正预估。

## preflight_check.py（✅ v0.6 新增）

建库前自动检查：Python、PyMuPDF、docx、openpyxl、LLM/Embedding config、磁盘、FTS5。
```bash
python3 tools/preflight_check.py --source-path "<目录>"
```

## JSONL 格式陷阱

`read_jsonl()` 要求每行一个完整 JSON。**绝对不要**用 `json.dump(data, fh, indent=2)` 写入——多行 JSON 会被逐行解析，每行都是无效 JSON。

```python
# ❌ 错误
json.dump(data, fh, ensure_ascii=False, indent=2)

# ✅ 正确
fh.write(json.dumps(data, ensure_ascii=False) + '\n')
```

修复已损坏的多行文件：
```python
data = json.loads(content)  # 先整体解析
fh.write(json.dumps(data, ensure_ascii=False) + '\n')  # 重写为单行
```

## 后台进程死信通知

`terminal(background=true)` 的进程失败或被杀后，系统会延迟推送通知。这类通知的特征：
- `duration_seconds: 0.0` 或 `1.0`，秒级闪退
- 多次出现的相同错误信息（同一个 bug 反复触发）
- run_id 时间戳早于当前运行的进程

处理方式：只关注最新启动且仍在运行的进程，忽略旧死信。
