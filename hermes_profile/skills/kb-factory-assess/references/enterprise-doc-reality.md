# 企业文档建库经验（索密克 2394 文件实录）

## 项目概况

- **源目录**：汽车零部件制造企业项目资料（浙江制造、检测报告、专利、标准、政策申报）
- **文件总数**：2394（197 个目录）
- **格式分布**：.png 729, .pdf 671, .jpg 488, .docx 155, .doc 96, .pptx 29, .xlsx 27, 其他 ~200

## 各阶段实际数据

| 阶段 | 输入 | 输出 | 关键数据 |
|---|---|---|---|
| 扫描 | 2394 文件 | 2106 支持 + 288 不支持 | 不支持：.png/.jpg/.zip/.db/.dwg 等 |
| 解析 | 2106 文件 | 2099 成功 + 685 失败 | 失败原因：.doc 格式、加密PDF、纯扫描件无文本 |
| 敏感扫描 | 2099 文件 | 9451 命中 | 5595 blocked（身份证号），18 文件被阻断 |
| AI 治理 | 2081 可用 | 453 已治理 | 1628 文件需 OCR（跳过），0 LLM 失败 |
| 分类结果 | 453 文件 | 8 个类别 | 项目资料 240, 产品资料 120, 标准规范 81, 客户资料 6 |

## 核心经验

### 1. 可治理比例远低于文件总数

- 2394 文件 → 453 治理 = **19% 可治理率**
- 原因链：288 不支持格式 → 685 解析失败 → 18 敏感阻断 → 1628 需 OCR
- **预估公式**：企业文档实际可治理数 ≈ 文件总数 × 20-25%

### 2. 身份证号是最常见的阻断敏感信息

9451 个敏感命中中，5595 个（59%）是身份证号阻断。企业项目资料（专利证书、申报材料、人员信息）普遍含身份证号。

### 3. DeepSeek 治理限速远超预期

- 初始速率：~38 次/分钟
- 稳定速率：~9 次/分钟
- **2000 文件预计 3-4 小时**，不是 30-60 分钟
- 必须使用 background 模式 + notify_on_complete

### 4. Embedding 提供商实测

| 提供商 | 模型 | 结果 | 向量维度 | 备注 |
|---|---|---|---|---|
| DeepSeek | deepseek-embedding | ❌ HTTP 400 | — | 无可用 Embedding API |
| OpenAI | text-embedding-3-small | ❌ HTTP 401 | — | 需有效付费 key（本 session 的 key 无效） |
| **SiliconFlow** | **Qwen/Qwen3-VL-Embedding-8B** | **✅ 成功** | **4096** | 14-15 次/秒，20 分钟完成 16995 chunks |

SiliconFlow 是当前唯一验证可行的 Embedding 提供商。API key 格式：`sk-xxx`。端点：`https://api.siliconflow.cn/v1/embeddings`。

### 5. EmbeddingGateway 不批处理

`EmbeddingGateway.embed()` 把全部文本一次性发给 API。16995 条文本导致 payload 过大 → HTTP 400。必须绕过 gateway 手动分批（32 条/批，详见 `pipeline-execution-pitfalls.md`）。

### 5. 建库前环境检查清单

```bash
# 必须用 venv Python
~/.hermes/hermes-agent/venv/bin/python --version

# 必须装 PyMuPDF（否则全部 PDF 解析失败）
~/.hermes/hermes-agent/venv/bin/python -c "import fitz; print('OK')"

# 确认 API keys
echo $DEEPSEEK_API_KEY | head -c 8
echo $SILICONFLOW_API_KEY | head -c 8
```

### 6. FTS5 中文搜索修复

`build_fts_match_query()` 的 CJK ngram 处理导致中文搜索返回 0 结果。FTS5 直接 `MATCH '悬架'` 正常（1922 条），但经过 ngram → quote → FTS 链路后失效。修复：中文查询原样加引号传入 FTS5，跳过 ngram 处理。详见 `pipeline-execution-pitfalls.md`。

修复后 `search_fts.py` 正常：「悬架」3 结果、「浙江制造」3 结果、「检测报告」3 结果。

### 7. embedding_config.json 同步陷阱

`build_vector_index.py` 读 workspace 内的 configs/，不是项目根目录。修改配置后必须 `cp` 到 workspace。

## 成本对照表

| 项目 | cost_estimate 预估 | 实际 |
|---|---|---|
| LLM 调用 | 2106 次 | 490 次（453 治理 + 37 其他） |
| Token 量 | 26 亿 | 远低于预估（大部分文件未治理） |
| 治理成本 | ~$0.42 | ~$0.10 |
| 向量嵌入 | SiliconFlow Qwen Embedding 8B | ~$0（免费额度内） |
| **总计** | — | **~$0.15** |
