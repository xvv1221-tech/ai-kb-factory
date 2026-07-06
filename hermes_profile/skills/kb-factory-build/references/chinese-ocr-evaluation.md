# 中文 OCR 选型评估（2026-07 实测）

## 结论：本地 CPU OCR 不可用 → SiliconFlow PaddleOCR-VL 是最佳方案

## 本地 OCR 实测（Mac M-series, CPU only）

| 引擎 | 速度 | 识别率 | 问题 |
|---|---|---|---|
| PaddleOCR PP-OCRv6_medium | 20 秒/页 | 15 字/页 | 太慢，中文几乎不可读 |
| CnOCR | 安装超时 | — | 需 2GB PyTorch |

测试了 3 个扫描 PDF（标准文档、检测报告），全部不可用。

## ✅ 最佳方案：SiliconFlow PaddleOCR-VL-1.5

**你已有 SiliconFlow API key，无需额外注册。**

| 指标 | 本地 PaddleOCR | **SiliconFlow PaddleOCR-VL** |
|---|---|---|
| 速度 | 20 秒/页 | **2.4 秒/页**（8x 快）|
| 准确率 | 15 字/页 | **146 字/页实测**（完美）|
| 成本 | 免费 | **免费**（SiliconFlow 额度内）|
| 模型下载 | 3GB | **零** |
| 首次配置 | API key 复杂 | **现有 key 直接可用** |

实测：10/10 页成功，识别率完美（识别出「团体标准 T/ZZB 3983-2025 乘用车汽车转向拉杆总成」）。

另发现 SiliconFlow 也有 **DeepSeek-OCR** 模型，可作为备选。

## 集成工具：cloud_ocr.py

```bash
# 全量 OCR
SILICONFLOW_API_KEY=sk-xxx python3 tools/cloud_ocr.py --workspace <ws>

# 测试 10 页
python3 tools/cloud_ocr.py --workspace <ws> --max-pages 10
```

工具逻辑：
1. 读 `parsed/pages/*.jsonl`，找 `parse_status == "requires_vision"` 且 image >10KB
2. 调 `POST https://api.siliconflow.cn/v1/chat/completions`，model=`PaddlePaddle/PaddleOCR-VL-1.5`
3. 写回 `parsed/pages/`，更新 `parse_status = "ocr_completed"`

## 备选方案

| 方案 | 速度 | 成本 | 需要 |
|---|---|---|---|
| 百度 OCR | 1-2s/page | ¥0.004/page | 百度云账号 |
| 腾讯 OCR | 1-2s/page | 免费 1000/月 | 腾讯云账号 |
| **SiliconFlow PaddleOCR-VL** ✅ | 2.4s/page | **免费** | **现有 key** |
