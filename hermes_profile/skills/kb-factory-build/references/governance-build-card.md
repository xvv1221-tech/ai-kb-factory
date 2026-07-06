# 治理流程卡 — 进程管理 + 产出验证

## 背景进程管理

### 治理用 background 模式（必读）

>200 文件必须用 `terminal(background=true, notify_on_complete=true)`，execute_code 有 300s 硬上限。

### 死信通知识别（本次教训）

多次重试治理时，旧进程通知堆积。**判断标准**：
- `duration_seconds: 0.0` + `status: "failed"` → 死信（闪退），忽略
- `status: "running"` + LLM 调用数在增长 → 活进程

**只关注最新启动的进程。** 旧通知的 `proc_*` ID 不会重复。

### 治理无中间产出

`govern_documents.py` 在**全部文件处理完后**才一次性写入 metadata。唯一进度指标：`logs/llm_calls.jsonl` 的行数。

- 高峰期 ~38/min → 稳定后 ~9/min（DeepSeek 限速）
- 2000 文件 ≈ 3-4 小时

⚠️ 中途崩溃 → 所有 LLM 调用丢失，需重跑。但 LLM gateway 缓存会命中已处理文件，不重复计费。

## OCR 扫描件流程

### 完整操作序列

```bash
# 1. OCR
python3 tools/cloud_ocr.py --workspace <ws>

# 2. 同步 pages（OCR 已完成但需清除标志）
# parsed/pages/*.jsonl: requires_vision=False, parse_status='parsed'

# 3. ⚠️ 同步 structures（治理读这个判断 vision！）
# parsed/structures/*.json: 同上

# 4. 清理旧 vision 列表
rm <ws>/review/vision_review_items.jsonl

# 5. 重新治理
```

### OCR 陷阱（本次实录）

| 踩坑 | 后果 | 修复 |
|---|---|---|
| 只改 pages，没改 structures | 治理仍显示 1335 vision-skipped | 批量同步 structures |
| JSONL 多行写入（indent=2）| 418 文件损坏，治理闪退 | 批量转单行 `json.dumps() + '\n'` |
| OCR 页 parse_status 不匹配 | 无法被治理识别 | 统一 `parse_status='parsed'` |

### SiliconFlow PaddleOCR-VL 数据

- 模型: PaddlePaddle/PaddleOCR-VL-1.5
- 速度: 2.4s/页（比本地快 8 倍）
- 质量: 平均 1,046 字/页
- 成本: 免费（SiliconFlow 额度内）
- 注意: API key 会被 OCR 大量消耗（本次 1148 页耗尽了 key 的剩余额度）

## 嵌入向量配置

### 提供商实测

| Provider | 结果 |
|---|---|
| DeepSeek | ❌ **无 Embedding API**（HTTP 400, code 20015） |
| OpenAI | ❌ key 无效（需付费） |
| SiliconFlow (Qwen3-VL-Embedding-8B) | ✅ 4096 维, 14-15/s, 免费 |

### 配置同步陷阱

`build_vector_index.py` 读 workspace 内 configs/，非项目根。修改后必须同步：
```bash
cp configs/embedding_config.json <ws>/configs/embedding_config.json
```
