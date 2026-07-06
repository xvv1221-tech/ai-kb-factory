# AI KB Factory

**企业文档知识库自动化建设系统。** Hermes Agent 驱动，MRR 0.935，索密克 2394 文件实测算力。

不是 RAG demo——是完整的「扫描→解析→去重→治理→索引→Wiki→评测」Pipeline。

## 30 秒安装

```bash
# 1. 克隆
git clone https://github.com/xvv1221-tech/ai-kb-factory
cd ai-kb-factory

# 2. 一键安装
bash scripts/install.sh

# 3. 配置 API Key
# 编辑 .env，填入 DeepSeek 和 SiliconFlow key
```

## 使用方法

```bash
# 启动 Hermes，加载 kb_engineer profile
hermes profile use kb_engineer

# 然后对话：
"帮我把 /path/to/docs 建成知识库"
"搜索 ISO 56005 奖补政策"
"浙江制造标准有几个"
```

## 索密克实测数据

| 指标 | 数值 |
|---|---|
| 源文件 | 2,394 |
| 治理文件 | 1,197 |
| Chunks | 6,017 |
| FTS5 搜索速度 | <1ms |
| 500 题召回率 | 100% |
| TREC MRR | 0.935 |

## 核心特性

- **11 Stage Pipeline**：扫描→解析→去重→AI治理→索引→Wiki→评测
- **Ontology 语义层**：12 类实体 + 13 种关系，自动标注
- **中文 FTS5**：0.1ms 返回，数字+单位+特殊字符全适配
- **企业安全**：身份证阻断、敏感内容不入 LLM
- **云端 OCR**：SiliconFlow PaddleOCR-VL，免费额度

## 依赖

- Hermes Agent（https://hermes-agent.nousresearch.com/docs）
- DeepSeek API（文本治理）
- SiliconFlow API（Embedding + OCR）
- Python 3.10+

## 文档

- `kb-factory-handoff` skill：项目架构与接手指南
- `kb-factory-build` skill：建库全流程
- `kb-factory-query` skill：Agentic RAG 问答
