"""Verify agent_context.py v3 — Agentic RAG context engine."""
import json, os, subprocess, sys
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "tools" / "agent_context.py"
VENV = os.path.expanduser("~/.hermes/hermes-agent/venv/bin/python")
WS = "/Users/asus/Documents/ai-kb-factory-harness/kb_workspace/hekou"

p = f = 0
def ck(name, cond):
    global p, f
    if cond: p += 1; print(f" ✅ {name}")
    else: f += 1; print(f" ❌ {name}")

r = subprocess.run([VENV, str(TOOL), "--workspace", WS, "--format", "json"],
                   capture_output=True, text=True, timeout=10)
d = json.loads(r.stdout)
ck("has ontology", len(d["ontology"]["entity_types"]) >= 5)
ck("has relation_types", len(d["ontology"]["relation_types"]) >= 5)
ck("has wiki categories", len(d["wiki"]["categories"]) >= 3)
ck("graph nodes >= 1000", d["graph"]["node_count"] >= 1000)
ck("graph has top_entities", len(d["graph"]["top_entities"]) >= 5)
ck("workspace governed >= 300", d["workspace"]["governed"] >= 300)

r = subprocess.run([VENV, str(TOOL), "--workspace", WS, "--format", "markdown"],
                   capture_output=True, text=True, timeout=10)
md = r.stdout
ck("L0 入职培训", "入职培训" in md)
ck("L0 entity types", "ENT_COMPANY" in md)
ck("L0 relation types", "REL_MANUFACTURES" in md)
ck("L0 只读原则", "只读" in md and "不删" in md)
ck("L1 项目全貌", "项目全貌" in md)
ck("L1 核心实体", "核心实体" in md)
ck("L1 文档分布", "文档分布" in md)
ck("L1.5 事实分级", "事实分级" in md)
ck("L2 工作日志", "工作日志" in md)
ck("L3 Agentic RAG", "Agentic RAG" in md)
ck("L3 不是搜索工具", "不是搜索工具" in md)

r = subprocess.run([VENV, str(TOOL), "--workspace", WS, "--inject"],
                   capture_output=True, text=True, timeout=10)
ctx = os.path.join(WS, "agent_context.md")
ck("inject file exists", os.path.exists(ctx))
ck("inject has content", os.path.getsize(ctx) > 500)

import py_compile
try: py_compile.compile(str(TOOL), doraise=True); ck("syntax", True)
except: ck("syntax", False)

print(f"\n{p}/{p+f} passed" if f == 0 else f"\n{p} passed, {f} failed")
