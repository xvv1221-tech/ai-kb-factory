# 云端 OCR 集成（SiliconFlow PaddleOCR-VL-1.5）

## 选型结论

| 方案 | 速度 | 质量 | 成本 | 结果 |
|---|---|---|---|---|
| PaddleOCR 本地 CPU | 20s/页 | 15字/页 | 免费 | ❌ |
| CnOCR 本地 | 安装超时 | — | 免费 | ❌ |
| **SiliconFlow PaddleOCR-VL-1.5** | **2.4s/页** | **146字/页** | **免费** | ✅ |

## 工具

`tools/cloud_ocr.py` — 使用 SiliconFlow PaddleOCR-VL-1.5 云端 OCR。读取 `parsed/pages/` 中标记 `requires_vision` 的页面，调 API 识别，写回文本。

```bash
export SILICONFLOW_API_KEY=sk-xxx
python3 tools/cloud_ocr.py --workspace kb_workspace/<name>
python3 tools/cloud_ocr.py --workspace kb_workspace/<name> --max-pages 10  # 测试
```

## 实测数据（索密克 2394 文件）

- 需要 OCR：1407 页
- 成功：1111 页（79%），失败：296 页（API 500，可重试）
- 提取文字：1,162,248 字，平均 1046 字/页
- 耗时：~90 分钟，成本：¥0

## OCR 后必须做的事

1. 清除 `requires_vision` 标志：**pages 和 structures 都要改**（⚠️ structures-pages 同步陷阱）
2. 清除旧产出（metadata/、chunks/、indexes/、wiki/）
3. 重跑 Stage 5 治理（文件数会从 388 跳到 2106）
4. 重跑 Stage 7-10

详见 `references/structures-pages-sync-trap.md`。
