# Pipeline Runner 模式参考

当用户不能编程、需要直接生成代码时，`pipeline_runner.py` 是首选方案：
不改任何现有工具，用 `subprocess.run` 调用 CLI 工具串成全自动流程。

## 核心模式

```python
def _run_tool(tool_script, args, workspace, timeout=600):
    """调用 CLI 工具，解析 JSON 输出。"""
    cmd = [sys.executable, str(TOOLS_DIR / tool_script)] + args
    result = subprocess.run(cmd, capture_output=True, text=True, 
                            timeout=timeout, cwd=str(PROJECT_ROOT))
    return json.loads(result.stdout.strip())
```

## 工具调用顺序（建库全流程）

```
workspace_init.py          → Stage 0
estimate_cost.py           → Stage 1
sensitive_content_scan.py  → Stage 1 (prescan mode)
scan_files.py              → Stage 2
parse_documents.py         → Stage 3
sensitive_content_scan.py  → Stage 3.5 (text mode)
govern_documents.py        → Stage 4 (LLM!)
detect_duplicates.py       → Stage 5
build_contextual_chunks.py → Stage 7
build_fts_index.py         → Stage 8
build_vector_index.py      → Stage 8
generate_wiki_seed.py      → Stage 9
generate_build_report.py   → Stage 10
verify_stage_outputs.py    → 每个 Stage 后调用
```

## LLM/Embedding 配置注入

`govern_documents.py` 和 `build_vector_index.py` 读取 `configs/llm_config.json` 和 `configs/embedding_config.json`。需要在调用前临时生成：

```python
def _write_llm_config(provider, api_key, model):
    example = json.load(open("configs/llm_config.example.json"))
    example["defaults"]["provider"] = provider
    if api_key:
        os.environ[example["providers"][provider]["api_key_env"]] = api_key
    json.dump(example, open("configs/llm_config.json", "w"))
```

## 错误处理策略

- 阻断级：workspace_init 失败、扫描零文件、LLM 治理失败、索引构建失败
- 警告级：敏感文件命中、解析失败（跳过该文件）、低置信度分类（标记 pending）
