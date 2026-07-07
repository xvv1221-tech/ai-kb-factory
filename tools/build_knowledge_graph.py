#!/usr/bin/env python3
"""Build persistent knowledge graph from governance metadata.

Stores entities as nodes and relations as edges in SQLite adjacency tables.
Scales to millions of entities with indexed lookups. No Neo4j dependency.

Output:
    indexes/knowledge_graph.sqlite
        - graph_nodes: entity_id, name, type, doc_count
        - graph_edges: source_id, target_id, predicate, source_file
        - graph_node_docs: entity_id, source_file (for reverse lookup)
        - graph_node_aliases: entity_id, alias (for dedup)
"""

from __future__ import annotations

import argparse, json, hashlib, sqlite3, sys
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.io_utils import read_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "build_knowledge_graph.py"
STAGE_ID = "stage_kg_build"


def entity_hash(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()[:16]


def normalize_graph_name(name: str, etype: str = "") -> str:
    """Normalize entity name for graph dedup."""
    n = name.strip()
    if etype == "ENT_STANDARD":
        return n.upper().replace(" ", "")
    if etype == "ENT_PATENT":
        return n.upper().replace(" ", "")
    if etype == "ENT_COMPANY":
        for suffix in ["有限公司","股份","有限责任","（","）","(",")"]:
            n = n.replace(suffix, "")
        return n.strip()
    return n


def build_graph(workspace: Path) -> dict[str, Any]:
    metadata_path = workspace_join(workspace, "metadata/file_metadata.jsonl")
    if not metadata_path.exists():
        return {"metrics": {}, "warnings": ["No metadata"]}
    
    records = read_jsonl(metadata_path)
    governed = [r for r in records if r.get("governance_status") == "governed"]
    
    db_path = workspace_join(workspace, "indexes/knowledge_graph.sqlite")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    
    # Schema
    conn.executescript("""
        CREATE TABLE graph_nodes (
            entity_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            type TEXT NOT NULL DEFAULT 'unknown',
            doc_count INTEGER DEFAULT 0
        );
        CREATE INDEX idx_nodes_type ON graph_nodes(type);
        CREATE INDEX idx_nodes_name ON graph_nodes(name);
        
        CREATE TABLE graph_edges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id TEXT NOT NULL REFERENCES graph_nodes(entity_id),
            target_id TEXT NOT NULL REFERENCES graph_nodes(entity_id),
            predicate TEXT NOT NULL,
            source_file TEXT,
            confidence REAL DEFAULT 0.5
        );
        CREATE INDEX idx_edges_source ON graph_edges(source_id);
        CREATE INDEX idx_edges_target ON graph_edges(target_id);
        CREATE INDEX idx_edges_predicate ON graph_edges(predicate);
        
        CREATE TABLE graph_node_docs (
            entity_id TEXT NOT NULL REFERENCES graph_nodes(entity_id),
            source_file TEXT NOT NULL,
            PRIMARY KEY (entity_id, source_file)
        );
        CREATE INDEX idx_node_docs_file ON graph_node_docs(source_file);
        
        CREATE TABLE graph_node_aliases (
            entity_id TEXT NOT NULL REFERENCES graph_nodes(entity_id),
            alias TEXT NOT NULL,
            PRIMARY KEY (entity_id, alias)
        );
    """)
    
    # Collect entities and relations
    node_names: dict[str, set[str]] = defaultdict(set)  # name → {types}
    node_docs: dict[str, set[str]] = defaultdict(set)    # name → {source_files}
    node_aliases: dict[str, set[str]] = defaultdict(set)  # canonical → {aliases}
    edges: list[tuple] = []
    
    for rec in governed:
        src = rec.get("source_file", "")
        fid = rec.get("file_id", "")
        
        # Entities
        for ent in rec.get("entities", []):
            if not isinstance(ent, dict):
                continue
            raw_name = ent.get("name", "")
            if not isinstance(raw_name, str):
                raw_name = str(raw_name)
            ename = raw_name.strip()
            if not ename:
                continue
            etype = str(ent.get("type", "unknown"))
            canonical = normalize_graph_name(ename, etype)
            node_names[canonical].add(etype)
            node_docs[canonical].add(src)
            if ename != canonical:
                node_aliases[canonical].add(ename)
        
        # Relations
        for rel in rec.get("relations", []):
            if not isinstance(rel, dict):
                continue
            subj = rel.get("subject", "")
            obj = rel.get("object", "")
            pred = rel.get("predicate", "")
            if not isinstance(subj, str): subj = str(subj)
            if not isinstance(obj, str): obj = str(obj)
            if not isinstance(pred, str): pred = str(pred)
            conf = rel.get("confidence", 0.5)
            if not isinstance(conf, (int, float)): conf = 0.5
            subj = subj.strip(); obj = obj.strip(); pred = pred.strip()
            if not subj or not obj or not pred:
                continue
            subj_canon = normalize_graph_name(subj)
            obj_canon = normalize_graph_name(obj)
            edges.append((subj_canon, obj_canon, pred, src, conf))
    
    # Insert nodes
    total_nodes = 0
    for name, types in node_names.items():
        eid = entity_hash(name)
        primary_type = list(types)[0] if types else "unknown"
        doc_count = len(node_docs.get(name, set()))
        conn.execute(
            "INSERT OR REPLACE INTO graph_nodes(entity_id, name, type, doc_count) VALUES(?,?,?,?)",
            (eid, name, primary_type, doc_count)
        )
        for alias in node_aliases.get(name, set()):
            conn.execute(
                "INSERT OR IGNORE INTO graph_node_aliases(entity_id, alias) VALUES(?,?)",
                (eid, alias)
            )
        for doc in node_docs.get(name, set()):
            conn.execute(
                "INSERT OR IGNORE INTO graph_node_docs(entity_id, source_file) VALUES(?,?)",
                (eid, doc)
            )
            conn.execute(
                "INSERT OR IGNORE INTO graph_node_docs(entity_id, source_file) VALUES(?,?)",
                (eid, doc)
            )
        total_nodes += 1
    
    # Insert edges
    total_edges = 0
    name_to_id = {n: entity_hash(n) for n in node_names}
    for subj, obj, pred, src, conf in edges:
        sid = name_to_id.get(subj)
        tid = name_to_id.get(obj)
        if sid and tid:
            conn.execute(
                "INSERT INTO graph_edges(source_id, target_id, predicate, source_file, confidence) VALUES(?,?,?,?,?)",
                (sid, tid, pred, src, conf)
            )
            total_edges += 1
    
    conn.commit()
    conn.close()
    
    return {
        "metrics": {
            "governed_files": len(governed),
            "total_nodes": total_nodes,
            "total_edges": total_edges,
            "relation_types": len(set(e[2] for e in edges)),
            "db_size_kb": db_path.stat().st_size // 1024,
        },
        "warnings": [],
        "errors": [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build knowledge graph from governance metadata.")
    parser.add_argument("--workspace", required=True)
    args = parser.parse_args()
    
    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    
    try:
        result = build_graph(workspace)
        output = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="success",
            input_paths=[str(workspace_join(workspace, "metadata/file_metadata.jsonl"))],
            output_paths=[str(workspace_join(workspace, "indexes/knowledge_graph.sqlite"))],
            metrics=result["metrics"],
        )
        safe_log_tool_result(workspace, output)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        output = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="failed", errors=[{"message": str(exc)}], error_code="KG_BUILD_FAILED",
        )
        safe_log_tool_result(workspace, output)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
