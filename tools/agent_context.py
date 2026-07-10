#!/usr/bin/env python3
"""Agent Context Engine v3 — knowledge base as agent context, not passive search.

Architecture:
  Ontology.yaml  ──┐
  Wiki/index.md  ──┼──→ agent_context.py ──→ Unified 4-layer context
  KG.sqlite      ──┘

Layers:
  L0 ONBOARD    — domain model (entity types, relation types, work principles)
  L1 PROJECT    — current project state (governance, entities, categories)
  L1.5 QUALITY  — fact/opinion/judgment distribution
  L2 SESSION    — recent work log, next steps
  L3 RETRIEVAL  — Agentic RAG strategy (agent decides search path, not passive)

Usage:
    python3 tools/agent_context.py --workspace kb_workspace/hekou --inject
"""

from __future__ import annotations

import argparse, json, os, re, sqlite3, sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.io_utils import read_jsonl
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "agent_context.py"
STAGE_ID = "stage_context_inject"
ONTOLOGY_PATH = REPO_ROOT / "configs" / "seed_ontology.yaml"


def _load_ontology() -> dict:
    """Entity types + relation types from seed_ontology.yaml."""
    r = {"entity_types": [], "relation_types": []}
    if not ONTOLOGY_PATH.exists():
        return r
    text = ONTOLOGY_PATH.read_text()
    for m in re.finditer(r'-\s+id:\s+(\w+)', text):
        eid = m.group(1)
        nm = re.findall(rf'{eid}\s*\n\s+label:\s*"?([^"\n]+)"?', text)
        r["entity_types"].append({"id": eid, "label": nm[0] if nm else eid})
    rel_sec = text.find("relations:")
    if rel_sec > 0:
        for m in re.finditer(r'-\s+id:\s+(\w+)', text[rel_sec:]):
            r["relation_types"].append(m.group(1))
    return r


def _load_wiki(workspace: Path) -> dict:
    """Category distribution from wiki/index.md."""
    wiki = workspace_join(workspace, "wiki/index.md")
    if not wiki.exists():
        return {"categories": []}
    text = wiki.read_text()
    cats = re.findall(r'\|\s*(\S+)\s*\|\s*(\d+)\s*\|', text)
    return {"categories": [{"name": n, "count": int(c)} for n, c in cats[:8]]}


def _load_graph(workspace: Path) -> dict:
    """Top entities + type distribution from knowledge graph."""
    g = workspace_join(workspace, "indexes/knowledge_graph.sqlite")
    if not g.exists():
        return {"node_count": 0, "edge_count": 0, "top_entities": [], "type_dist": {}}
    c = sqlite3.connect(str(g)).cursor()
    c.execute("SELECT COUNT(*) FROM graph_nodes"); nc = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM graph_edges"); ec = c.fetchone()[0]
    c.execute("""SELECT n.name, n.type, COUNT(e.id) FROM graph_nodes n
                 LEFT JOIN graph_edges e ON n.entity_id=e.source_id OR n.entity_id=e.target_id
                 GROUP BY n.entity_id ORDER BY COUNT(e.id) DESC LIMIT 8""")
    top = [{"name": n[:35], "type": t, "rel": r} for n, t, r in c.fetchall()]
    c.execute("SELECT type, COUNT(*) FROM graph_nodes GROUP BY type ORDER BY COUNT(*) DESC LIMIT 8")
    td = dict(c.fetchall()); c.connection.close()
    return {"node_count": nc, "edge_count": ec, "top_entities": top, "type_dist": td}


def _load_workspace(workspace: Path) -> dict:
    """Governance stats + pending review."""
    meta = workspace_join(workspace, "metadata/file_metadata.jsonl")
    review = workspace_join(workspace, "review/review_items.jsonl")
    r = {"governed": 0, "total": 0, "project": "", "pending": 0, "blocked": 0}
    if meta.exists():
        recs = read_jsonl(meta)
        r["total"] = len(recs)
        gov = [x for x in recs if x.get("governance_status") == "governed"]
        r["governed"] = len(gov)
        if gov:
            src = gov[0].get("source_file", "")
            for p in src.replace("\\", "/").split("/"):
                if len(p) > 3 and not p.startswith("."):
                    r["project"] = p; break
    if review.exists():
        items = read_jsonl(review)
        r["pending"] = sum(1 for x in items if x.get("status") == "pending")
        r["blocked"] = sum(1 for x in items if x.get("status") == "blocked")
    return r


def _load_fact_types(workspace: Path) -> dict:
    """Fact type distribution from governance metadata."""
    meta = workspace_join(workspace, "metadata/file_metadata.jsonl")
    counts = Counter()
    if meta.exists():
        for r in read_jsonl(meta):
            for f in r.get("facts", []) if isinstance(r.get("facts"), list) else []:
                if isinstance(f, dict):
                    ft = f.get("fact_type", f.get("type", ""))
                    if ft: counts[ft] += 1
    return dict(counts)


def format_unified(workspace: Path) -> str:
    """Build Agentic RAG context with collaboration + quality layers."""
    ont = _load_ontology()
    wiki = _load_wiki(workspace)
    graph = _load_graph(workspace)
    ws = _load_workspace(workspace)
    ft = _load_fact_types(workspace)

    L = []

    # ── L0: ONBOARD ──
    L.append("## 🏢 入职培训 — 领域模型")
    L.append("你是本项目知识工程师，主动决策而非被动搜索。")
    ents = ", ".join(f"`{e['id']}`" for e in ont["entity_types"][:8]) if ont["entity_types"] else "待定义"
    rels = ", ".join(f"`{r}`" for r in ont["relation_types"][:8]) if ont["relation_types"] else "待定义"
    L.append(f"**实体**: {ents}")
    L.append(f"**关系**: {rels}")
    L.append("**原则**: 只读·不删·triage·证据优先·事实分级")
    L.append("")

    # ── L1: PROJECT ──
    L.append("## 📂 项目全貌 — 当前状态")
    L.append(f"- 项目: **{ws['project'] or '未知'}** | 治理: {ws['governed']}/{ws['total']} 文件")
    L.append(f"- 图谱: {graph['node_count']} 节点 / {graph['edge_count']} 边")
    if graph["top_entities"]:
        L.append("- 核心实体:")
        for e in graph["top_entities"][:5]:
            L.append(f"  - [{e['type']}] {e['name']} ({e['rel']}条关系)")
    if wiki["categories"]:
        cats = ", ".join(f"{c['name']}({c['count']})" for c in wiki["categories"][:5])
        L.append(f"- 文档分布: {cats}")
    if ws["pending"] > 0:
        L.append(f"\n⚠️ 待审核: {ws['pending']} 条 (blocked: {ws['blocked']})")
    L.append("")

    # ── L1.5: QUALITY ──
    L.append("## 👥 协作与质量 — 事实分级")
    total_f = sum(ft.values())
    if total_f > 0:
        facts_n = ft.get("fact", ft.get("fact_statement", 0))
        L.append(f"- 🔵 事实: {facts_n} 条 ({facts_n*100//total_f}%) — 可引用")
        L.append(f"- 🟡 判断: {ft.get('judgment',0)} 条 — 需标注倾向")
        L.append(f"- ⚪ 观点: {ft.get('opinion',0)} 条 — 仅供参考")
    else:
        L.append("- 事实分级: 治理未启用 fact_type 标注，所有事实视为待验证")
    L.append("")

    # ── L2: SESSION ──
    L.append(f"## 📝 工作日志 — {datetime.now(timezone.utc).isoformat()[:19]}Z")

    # ── L3: RETRIEVAL ──
    L.append("")
    L.append("## 🔍 检索策略 — Agentic RAG（非传统被动搜索）")
    L.append("- 你不是搜索工具 — 你是主动决策的 Agent")
    L.append("- 判断需求→选路径→评估→不够换策略（FTS→图谱→实体标签）")
    L.append("- 每个主张必须带 source_file 引用")
    L.append("- 不确定标注「证据较弱」，知识库外说「未找到充分依据」")
    L.append("- 所有结果基于知识库内容，不引入外部知识")
    L.append("")
    L.append("---")
    L.append("L0-L2 每次对话加载。具体文件通过 kb_search (FTS) 或图谱查询。")

    return "\n".join(L)


def main() -> int:
    p = argparse.ArgumentParser(description="Agentic RAG context engine.")
    p.add_argument("--workspace", required=True)
    p.add_argument("--format", choices=["json","markdown"], default="markdown")
    p.add_argument("--inject", action="store_true")
    args = p.parse_args()
    st = utc_now()
    ws = resolve_workspace(args.workspace)

    try:
        ont = _load_ontology()
        wiki = _load_wiki(ws)
        graph = _load_graph(ws)
        wsp = _load_workspace(ws)
        ft = _load_fact_types(ws)

        if args.format == "json":
            out = json.dumps({"ontology":ont,"wiki":wiki,"graph":graph,"workspace":wsp,"fact_types":ft},
                             ensure_ascii=False, indent=2)
        else:
            out = format_unified(ws)

        if args.inject:
            ip = workspace_join(ws, "agent_context.md")
            ip.write_text(out)
            print(f"✅ {ip}")
        else:
            print(out)

        r = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=st, status="success",
            input_paths=[str(workspace_join(ws, "metadata/file_metadata.jsonl"))],
            output_paths=[str(workspace_join(ws, "agent_context.md"))] if args.inject else [],
            metrics={"governed": wsp["governed"], "entities": graph["node_count"], "pending": wsp["pending"]},
        )
        safe_log_tool_result(ws, r)
        return 0
    except Exception as exc:
        r = build_tool_result(tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=st,
                              status="failed", errors=[{"message": str(exc)}], error_code="CONTEXT_FAILED")
        safe_log_tool_result(ws, r)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
