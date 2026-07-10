# AI 知识库工厂 - 架构整改实施任务书

> 用途：本文件可直接交给开发 Agent 执行。
>
> 评审基线：`main` / `b52cee9a15197dad32377a2bf4676cb04c97ca26`
>
> 编制日期：2026-07-10
>
> 当前判定：`BLOCK / REQUEST CHANGES`

## 1. 任务目标

在不推翻现有技术路线的前提下，完成 AI 知识工厂的架构收口，使其达到以下状态：

1. Hermes Agent 继续负责意图判断、任务规划、检索策略选择、失败恢复和答案组织。
2. CLI 工具继续承担扫描、解析、治理、索引、检索和验证等确定性执行任务。
3. 在 Agent 与 CLI 工具之间增加机器强制的执行控制面，统一 Stage 顺序、安全门禁、预算、运行状态、输入输出 lineage、幂等和失效传播。
4. 将 Ontology、Wiki、知识图谱、上下文快照和检索链真正接通，禁止仅生成文件但没有运行时消费者。
5. 修复当前安全、测试、安装、并发和文档漂移问题，使干净环境可安装、可测试、可从头到尾复现。

本轮目标是完成单机内部 Demo 和单客户商业试用所需的技术收口。多租户 SaaS、完整 Web 管理台、企业 SSO 和计费系统不属于本轮强制范围。

## 2. 不可破坏的架构原则

开发 Agent 必须遵守以下原则：

1. **不得移除 Agent 决策层。** 不得把 Hermes Agent 替换成固定规则问答或纯 Pipeline Runner。
2. **原始资料只读。** 不得修改、移动或删除源文件；任何清理动作只能生成候选清单或复制到 workspace 审核区。
3. **所有外部调用统一过网关。** LLM、Embedding、云 OCR、Vision 均不得直接调用供应商 API。
4. **知识库不写入 Agent Memory。** 知识资产保存在 workspace 和索引中，通过上下文快照和检索按需加载。
5. **所有正式结论必须可追溯。** 答案、事实、图谱关系和上下文内容都必须保留 `file_id`、`source_file`、`source_ref` 和证据。
6. **不硬编码本机路径、客户路径、模型密钥或真实 workspace。**
7. **不得通过放宽测试、删除断言或隐藏 warning 来制造通过。**
8. **不得覆盖用户当前未提交修改。** 开始工作前记录 `git status` 和 diff，按文件逐项合并。

## 3. 当前必须修复的问题

### 3.1 P0 阻断项

1. Git 历史中的 `batch_embed.py`、`batch_embed2.py`、`batch_embed3.py` 出现凭证样式字符串。
2. `tools/generate_answers.py` 将 `provider_override` 传给只接受 `provider` 的函数，核心答案生成链失败。
3. 单问题模式读取 `final_answer`，实际标准字段为 `answer`。
4. 本地 `extra_body` 改动没有同步修改 `BaseLLMProvider` 和 `FakeLLMProvider` 接口。
5. `auto_finish.py` 存在语法错误。
6. 干净快照测试存在功能失败，当前不能形成发布基线。
7. `PyYAML` 未声明为依赖，但治理工具强制导入 `yaml`。
8. 仓库没有 CI、密钥扫描、干净安装 smoke test 和依赖锁定。

### 3.2 架构闭环问题

1. `tools/agent_context.py` 只生成 `agent_context.md`，没有进入 Hermes 会话启动、项目切换或问答运行时。
2. `stage_context_inject`、`stage_problematic_extract` 和 triage Stage 未进入统一 Stage Contract。
3. 知识图谱只有构建工具，没有 Graph Retriever、查询 CLI 和答案链消费者。
4. Stage 顺序在 SOUL、Skill、Contract、工具 ID、测试和 smoke 脚本之间互相冲突。
5. Ontology YAML、治理 Prompt、Schema、Chunk 标签和文档各自维护一套实体/关系定义。
6. `fact/judgment/opinion` 与现有 `problem_solution/capability/...` 被错误地放在同一 `fact_type` 字段中。
7. Stage 验证只检查文件存在，不能证明本次运行真实完成。
8. 敏感扫描结果没有绑定当前 inventory、parsed 内容、文件哈希和规则版本。
9. 云 OCR 绕过统一 Gateway 和 safety 配置。
10. 并发治理共享预算器、缓存和日志文件，缺少原子预算预留、文件锁和确定性排序。

## 4. 目标架构

```text
用户
  -> Hermes Agent 决策层
       -> Context Assembler
       -> Retrieval Planner
       -> Execution Control Plane
            -> Pipeline Registry / DAG
            -> Policy Gateway
            -> Run State / Lineage / Idempotency
            -> CLI Tools
                 -> Versioned Workspace Artifacts

Retrieval Planner
  -> FTS Retriever
  -> Vector Retriever
  -> Graph Retriever
  -> Unified Evidence Result
  -> Answer Generator
  -> Evidence Verifier
```

执行控制面必须负责：

- Stage 顺序和前置条件；
- `run_id`、输入输出哈希和版本；
- 安全扫描有效性；
- 外部调用策略和预算；
- 重试、恢复、幂等和下游失效；
- 并发控制和原子写；
- 统一 Tool Result、日志和审计。

Agent 仍负责：

- 判断用户需求；
- 选择建库或问答路径；
- 选择检索器和拆解子问题；
- 判断证据是否充分；
- 决定重试、换策略、拒答或请求人工确认。

## 5. 实施工作包

## WP0 - 安全止血与发布基线

### 修改要求

1. 从当前代码和 Git 历史中移除凭证。
2. 增加 `.github/workflows/ci.yml`，至少包含：
   - clean install；
   - `pytest`；
   - `compileall`；
   - secret scan；
   - fake-provider 端到端 smoke。
3. 增加 pre-commit secret scanning，禁止 `sk-`、明文 token、真实 `.env` 和本机密钥进入提交。
4. 删除或迁移根目录临时脚本。确需保留的脚本必须放到 `scripts/experimental/`，使用参数和环境变量，不得硬编码绝对路径。
5. 修复 `auto_finish.py`；若无正式用途则从发布包移除。

### 人工边界

- 开发 Agent 可以删除代码中的凭证引用、增加扫描规则和准备历史清理方案。
- **吊销/轮换密钥、强制改写远程 Git 历史和 force push 必须由用户明确授权后执行。**

### 验收标准

- 仓库当前树不包含凭证样式字符串。
- secret scan 能在测试提交中阻断模拟密钥。
- CI 在干净环境可运行。

## WP1 - 建立唯一 Pipeline Registry

### 目标 Stage 顺序

| Stage | 名称 | 核心产物 |
|---|---|---|
| 0 | 初始化 | workspace、workspace_meta、配置快照 |
| 1 | 成本预估与预敏感扫描 | cost estimate、prescan hits |
| 2 | 全量扫描 | inventory、文件哈希 |
| 2.5 | Triage 与人工 Go/No-Go | triage report、approval state |
| 3 | 文档解析 | pages、tables、structures |
| 3.5 | 解析文本敏感扫描 | sensitive text hits、scan manifest |
| 4 | 去重与版本识别 | duplicate report、skip decisions |
| 5 | AI 治理 | metadata、facts、relations、review queue |
| 6 | 人工确认 | approval/rejection/correction records |
| 7 | Contextual Chunk | chunks、chunk manifest |
| 8 | 索引构建 | FTS、Vector、KG、index manifests |
| 9 | Wiki 与 Context Snapshot | wiki、context snapshot、agent_context |
| 10 | 评测与建库报告 | eval manifests、build report |
| 11 | Handoff | handoff summary、运行说明 |

### 修改要求

1. 新增唯一机器可读注册表，建议：
   - `configs/pipeline_registry.yaml`；或
   - `kb_harness/pipeline_registry.py`。
2. 注册表必须定义：
   - `stage_id`；
   - 顺序；
   - 前置 Stage；
   - requires/produces；
   - 执行工具；
   - blocking/non-blocking 条件；
   - 下游依赖；
   - schema version。
3. `stage_contracts.json`、SOUL Checklist、Build Skill 和文档中的 Stage 表必须从注册表生成或在 CI 中校验一致。
4. 统一工具中的 `STAGE_ID`，删除历史别名或集中维护兼容映射。
5. 去重必须在治理之前完成；治理没有本次有效去重结果时必须阻断。

### 验收标准

- 全仓不存在两套不同 Stage 顺序。
- 新 workspace 未执行 Stage 时，Stage 10/11 验证必须失败。
- 修改 inventory 后，Stage 4 以后产物自动标记为 stale。

## WP2 - 修复 Stage State、Lineage 和验证器

### 修改要求

1. 每次运行生成 `run_id`，建议格式：`run_<UTC timestamp>_<random>`。
2. Tool Result 增加：
   - `run_id`；
   - `pipeline_version`；
   - `schema_version`；
   - `input_artifacts` 及 SHA-256；
   - `output_artifacts` 及 SHA-256；
   - `rules_version`；
   - provider/model/prompt version；
   - record counts；
   - started/ended time。
3. Stage verifier 必须检查：
   - 最新 run 是否成功；
   - 前置 Stage 是否属于同一有效 build lineage；
   - 输入输出哈希是否匹配；
   - JSONL 非空要求和必要记录数；
   - blocking error 是否存在；
   - 上游更新是否导致当前产物 stale。
4. 为 workspace 增加 `manifests/build_manifest.json`，记录当前有效 build。
5. 所有派生产物支持失效传播，不允许旧索引配新 metadata。

### 验收标准

- 空模板不能通过高 Stage 验证。
- 修改 parsed page 后，治理、Chunk、索引、Wiki、Context、Report 均被识别为 stale。
- Report 能列出完整 lineage。

## WP3 - 接通 Agent Context 运行时

### 层级定义

| 层级 | 内容 | 生命周期 |
|---|---|---|
| L0 Domain | Ontology、领域原则、实体关系模型 | Ontology 版本变化时刷新 |
| L1 Project | 项目名、治理进度、分类分布、核心实体、审核状态 | 有效 build 变化时刷新 |
| L2 Session | 最近成功操作、失败、待办、人工审核状态 | 每次运行后刷新 |
| L3 Retrieval | 检索策略、工具能力、引用和拒答规则 | Profile/Skill 版本变化时刷新 |

不要再使用 L1.5 形成第五套命名。事实可信度统计归入 L1 Project 或 L2 Session。

### 修改要求

1. 使用 `yaml.safe_load` 正式解析 Ontology，禁止使用正则扫描 YAML。
2. 项目名从 `workspace_meta.json` 读取，禁止从绝对路径猜测。
3. L2 从最新 Tool Result、handoff、review queue 和错误日志生成，不能只写时间戳。
4. 生成：
   - `context/context_snapshot.json`；
   - `context/agent_context.md`；
   - `context/context_manifest.json`。
5. Context manifest 必须记录 Ontology、Wiki、KG、metadata、review 和 build manifest 的哈希。
6. 将 Context 加载接入以下时机：
   - Hermes 会话启动；
   - 用户切换 workspace；
   - Stage 9 完成；
   - Agent 判断当前 context stale。
7. 在 Hermes Profile/Skill 中写清实际加载命令和失败回退，不允许只在生成文本中宣称“每次会话加载”。
8. `test_agent_context.py` 改为真实 pytest/unittest，用临时 workspace 和 fake artifacts，不得访问 `kb_workspace/hekou` 或真实 Hermes venv。

### 验收标准

- 新会话能够证明 Context 被实际加载，而不是仅存在文件。
- Context 中项目名、治理数量、核心实体和最近运行与 workspace 一致。
- 上游产物变化后旧 Context 被拒绝加载或自动刷新。

## WP4 - Ontology 和 Schema 单一事实源

### 修改要求

1. `configs/seed_ontology.yaml` 作为实体类型、关系类型、domain/range 和约束的唯一来源。
2. 自动生成或校验：
   - 治理 Prompt 中的实体/关系清单；
   - LLM JSON Schema；
   - 图谱构建约束；
   - Chunk 标签；
   - Agent Context 摘要；
   - 架构文档中的数量。
3. 删除治理 Prompt 中重复硬编码的实体和关系类型。
4. 为 Ontology 增加 schema validator，检查 ID 唯一性、domain/range 引用和版本字段。
5. 区分两个维度：
   - `fact_type`：事实的业务用途，例如 `problem_solution`、`capability`、`risk`；
   - `epistemic_type`：可信度性质，只允许 `fact`、`judgment`、`opinion`。
6. 更新 `schemas/extracted_facts.schema.json`、治理 Prompt、metadata、chunks、Wiki、KG、检索和答案验证器。
7. 答案规则：
   - `fact` 可在证据充分时直接引用；
   - `judgment` 必须标注为判断/倾向；
   - `opinion` 不得作为唯一事实依据。

### 验收标准

- Ontology 实体/关系数量由代码读取并与文档一致。
- 新旧事实分类不再互相覆盖。
- opinion-only 证据不能通过正式事实答案验证。

## WP5 - Graph Retriever 真正接入问答链

### 修改要求

1. 新增 `tools/search_graph.py` 或等价 Graph Retriever。
2. 支持有边界的一跳和两跳查询，必须限制最大节点数、边数、深度和超时。
3. Graph 结果统一输出：
   - `rank`；
   - `score`；
   - `entity_id`；
   - `source_file`；
   - `source_ref`；
   - `relation_path`；
   - `evidence_snippet`；
   - `confidence`。
4. 将 `graph` 加入 query router 和 retrieval planner。
5. 增加 Graph + FTS/Vector 融合策略。不同检索器不得共用未经校准的绝对 score 阈值。
6. `generate_answers.py` 和 `verify_answer_evidence.py` 必须能消费 Graph Evidence。
7. 关系没有源文件和证据时不得进入正式答案。
8. 修复图构建的非确定性：实体多类型时使用明确优先级，不得使用 `list(set)[0]`。
9. 对丢弃关系、未知实体和关系类型统计 warnings，不得静默忽略。

### 验收标准

- 至少具备实体一跳、两跳、无结果、循环图和证据缺失测试。
- 一条跨文档关系问题可以通过路由进入 Graph Retriever，并输出可验证引用。
- 若 Graph 未接入，README 和架构图必须明确标注为实验性离线产物。

## WP6 - 统一 Policy Gateway 和敏感门禁

### 修改要求

1. 所有 LLM、Embedding、OCR、Vision 请求统一经过 Gateway。
2. Safety 配置必须由代码执行，不得只存在于 JSON：
   - `require_sensitive_scan`；
   - `allow_direct_llm_calls`；
   - `allow_vision_api_calls`；
   - provider/model allowlist；
   - per-run budget；
   - max concurrency。
3. 敏感扫描 manifest 必须绑定：
   - inventory hash；
   - file SHA-256；
   - parsed content hash；
   - scan rules version；
   - run_id；
   - scan mode；
   - completed_at。
4. 上游文件或规则变化后旧扫描立即失效。
5. `cloud_ocr.py` 不得直接使用 `urllib.request` 调供应商 API；迁移到 OCR Gateway。
6. 失败和重试请求也必须计入 calls 和成本估算。
7. 预算使用原子 `reserve -> execute -> settle` 模型，禁止并发 worker 同时通过 check 后超额调用。
8. `extra_body` 改为 provider capability，并使用 allowlist 合并；禁止覆盖 `model`、`messages`、`temperature`、鉴权和 policy 字段。

### 验收标准

- 没有本次有效 sensitive scan 时，任何真实外部调用均被阻断。
- 修改一个文件后旧 scan 不能授权治理。
- OCR、Embedding、LLM 调用都出现在统一审计日志中。
- 并发压力测试不会突破 max calls/token/cost。

## WP7 - 并发、原子写和运行隔离

### 修改要求

1. 每次运行使用独立目录：`runs/<run_id>/`。
2. 固定查询结果文件改为 per-run 或 per-query 文件，禁止多个请求覆盖同一个 `routed_results.jsonl`。
3. JSON/JSONL 写入采用临时文件、flush、fsync、atomic rename。
4. append 日志使用文件锁、进程安全队列或单写者。
5. 每个 worker 使用线程安全 Gateway，或独立 Provider Session + 共享原子预算器。
6. 并发结果最终按 `file_id`、`chunk_id` 或稳定序号排序，保证重复运行产物一致。
7. Query embedding cache 不得使用 read-all + overwrite 的无锁模式。
8. 增加相同 workspace 并发、不同 workspace 并发、中途失败恢复和重复执行测试。

### 验收标准

- 同一 workspace 两个并发查询不丢结果、不覆盖结果。
- 两次相同输入构建得到相同排序和 artifact hash。
- 进程中断后可以安全重试，不产生半行 JSONL 或损坏 manifest。

## WP8 - 修复问答主链

### 修改要求

1. 统一 `generate_answer_bundle()` 的 provider 参数命名。
2. 标准答案字段统一为 `answer`，禁止同时维护 `answer/final_answer`。
3. `--question` 和批量问题使用同一核心实现。
4. Agentic Retrieval Skill 不得使用跨检索器通用的 `score > 0.7` 判断充分性。
5. 为 FTS、Vector、RRF、Graph 分别定义 rank/score interpretation，或使用验证器基于证据覆盖判断。
6. 查询结果文件使用 run/query ID，不得覆盖固定路径。
7. 保持强制引用、弱证据标识和知识库外拒答规则。

### 验收标准

- 单问题、批量问题、拒答、弱证据和 Graph Evidence 均有测试。
- Fake Provider 和真实 Provider 使用同一接口契约。
- `generate_answers -> verify_answer_evidence` 端到端通过。

## WP9 - Triage 与问题文件审核区

### 修改要求

1. `extract_problematic.py` 删除硬编码 `SOURCE_PATH`，从 `workspace_meta.json` 或显式参数读取源目录。
2. 工具只允许复制到审核区，不得移动或删除原始文件。
3. 不得每次无条件 `rmtree` 当前审核结果；改为 per-run 目录或归档旧结果。
4. manifest 记录原路径、SHA-256、候选动作、原因和人工决策状态。
5. `delete_after_review` 只能表示建议，不得自动执行。
6. Triage 使用 Stage 2 inventory，不直接以二进制方式读取 Office/PDF 进行文本质量判断。

### 验收标准

- 对任意源目录都可运行，没有本机路径依赖。
- 测试确认源目录内容、mtime 和哈希完全不变。
- 重复运行不会删除之前的人工审核记录。

## WP10 - 安装、配置和测试可复现

### 修改要求

1. 统一 README 和 pyproject 的 Python 版本要求，建议固定为 `>=3.11`。
2. 在正式依赖中声明 PyYAML 和所有核心运行依赖。
3. OCR 相关依赖按 `ocr` extra 声明；文档解析依赖按 `documents` extra 声明。
4. `scripts/install.sh` 必须：
   - 安装正确 extras；
   - 从 example 创建缺失配置；
   - 不覆盖已有密钥配置；
   - 对已存在 Profile 执行安全升级，而不是直接跳过；
   - 运行 preflight 和 smoke。
5. 所有测试使用 tempfile 和 fake provider，不得访问真实客户 workspace、真实 venv 或真实 API。
6. 将 `test_agent_context.py` 改为标准测试类或 pytest 函数，失败时必须非零退出。
7. 修复硬编码真实 workspace 的图谱测试。
8. 增加 clean venv install test。

### 验收标准

- 新机器执行安装脚本后 preflight 通过，或只因缺少用户密钥明确阻断。
- `pip install -e '.[dev,documents]'` 后核心模块全部可导入。
- 测试不产生真实 workspace 修改。

## WP11 - 文档、架构图和评测证据治理

### 修改要求

1. 将架构图移入 `docs/architecture/` 并纳入 Git。
2. `CODE_REVIEW.md`、README、架构图、SOUL 和 Skill 使用相同版本号和 Stage 数量。
3. 工具、测试和 Skill 数量由脚本自动统计，不得手写长期常量。
4. 评测输出增加 `eval_manifest.json`：
   - Git commit；
   - corpus ID/hash；
   - workspace build run_id；
   - question dataset hash 和题数；
   - retriever/version；
   - model/provider；
   - top_k；
   - 指标计算脚本版本；
   - generated_at。
5. 如果仓库不包含 500 题数据集和可复现脚本，不得在主 README 宣称“500 题 100%”。
6. 架构图中只展示已经有运行时消费者的能力；未接通能力标为 Experimental。

### 验收标准

- 架构图、审核文档和代码不存在层数、实体数、关系数、Stage 数冲突。
- 所有公开指标可通过 manifest 定位到数据集和运行记录。

## 6. 建议实施顺序

### 第一批：P0，先恢复可信基线

1. WP0 安全止血。
2. WP8 修复答案主链。
3. WP10 修复依赖、测试和安装。
4. 修复本地 `extra_body` Provider 契约。
5. 所有测试和 compileall 恢复通过。

### 第二批：P1，完成架构收口

1. WP1 Pipeline Registry。
2. WP2 State/Lineage/Verifier。
3. WP4 Ontology 和 Schema。
4. WP6 Policy Gateway。
5. WP3 Agent Context 运行时。
6. WP5 Graph Retriever。

### 第三批：P1.5，稳定工程运行

1. WP7 并发、原子写和运行隔离。
2. WP9 Triage 审核区。
3. WP11 文档与评测证据。

### 第四批：P2，产品化扩展

以下内容必须在上述工作完成后再开始：

- API 服务层；
- 后台任务队列；
- 用户与 RBAC；
- 多租户隔离；
- 运营监控和反馈闭环；
- Web 管理台；
- 私有化部署包。

## 7. 总体验收门禁

开发 Agent 必须提供以下证据，不得只报告“已修改”：

### 7.1 安全门禁

- Git 当前树 secret scan 通过。
- 所有真实外部调用经过统一 Gateway。
- 旧 sensitive scan 不能授权新内容。
- 源目录哈希在完整构建前后不变。

### 7.2 架构门禁

- Pipeline 顺序只有一套机器事实源。
- Context 在 Hermes 运行时真实加载。
- Graph Retriever 接入路由、答案和证据验证，或明确降级为 Experimental。
- Ontology 和事实 Schema 无重复定义。

### 7.3 状态门禁

- Stage 结果绑定 run_id 和输入输出哈希。
- 未运行 Stage 不能通过验证。
- 上游修改会使下游产物 stale。
- 重复运行具备幂等性。

### 7.4 测试门禁

至少执行：

```bash
python3 -m pytest -q
python3 -m compileall -q kb_harness tools scripts
python3 -m unittest discover -s tests -v
```

另需执行：

1. 干净虚拟环境安装测试；
2. Fake Provider 从 Stage 0 到 Stage 11 的完整 smoke；
3. 单问题问答和批量问答测试；
4. Graph 一跳/两跳证据测试；
5. 敏感扫描失效测试；
6. 同 workspace 并发测试；
7. 进程中断恢复测试；
8. 原始资料只读测试。

所有失败必须修复；如果受沙箱或外部服务限制无法验证，必须列入 `Not-tested`，不能宣称完成。

## 8. 开发 Agent 最终交付格式

开发完成后必须提交一份实现报告，至少包含：

1. 修改摘要。
2. 新增、修改、删除文件清单。
3. Pipeline 最终 Stage 表。
4. Schema 迁移说明。
5. 兼容性和数据迁移说明。
6. 安全修复说明，禁止包含真实密钥。
7. 测试命令和完整结果摘要。
8. 未验证项和剩余风险。
9. Git commit 和分支信息。
10. 对照本任务书逐项标记：完成、部分完成、未完成。

## 9. 完成判定

以下条件全部满足后，才允许将架构状态从 `BLOCK` 改为 `READY FOR INTERNAL TRIAL`：

- P0 阻断项全部关闭；
- 干净安装、测试、compileall、fake E2E 全部通过；
- Stage、Context、Ontology、Graph、Policy Gateway 和 Lineage 已真实接通；
- 架构图与代码一致；
- 没有凭证、本机路径、真实客户 workspace 测试依赖；
- 源资料只读边界有自动化测试；
- 所有公开性能指标可复现。

达到内部试用后，再根据实际交付模式决定是否建设 API、任务队列、RBAC、多租户和管理台。

