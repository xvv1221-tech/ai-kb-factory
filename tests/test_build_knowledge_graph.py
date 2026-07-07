"""Verify build_knowledge_graph.py produces a valid graph database."""
import subprocess, json, sqlite3, os, tempfile, pytest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "tools" / "build_knowledge_graph.py"
VENV = os.path.expanduser("~/.hermes/hermes-agent/venv/bin/python")
WS = "/Users/asus/Documents/ai-kb-factory-harness/kb_workspace/suomike_002"


def test_tool_succeeds():
    r = subprocess.run([VENV, str(TOOL), "--workspace", WS],
                       capture_output=True, text=True, timeout=30,
                       cwd=Path(__file__).resolve().parents[1])
    out = json.loads(r.stdout)
    assert out["status"] == "success", f"Status: {out['status']}"
    assert out["metrics"]["total_nodes"] >= 3000
    assert out["metrics"]["total_edges"] >= 700
    assert out["error_code"] is None


def test_db_exists_and_readable():
    db = f"{WS}/indexes/knowledge_graph.sqlite"
    assert os.path.exists(db)
    conn = sqlite3.connect(db)
    c = conn.cursor()
    for t in ["graph_nodes", "graph_edges", "graph_node_docs"]:
        c.execute(f"SELECT COUNT(*) FROM {t}")
        assert c.fetchone()[0] >= 0
    conn.close()


def test_graph_has_core_entity():
    db = f"{WS}/indexes/knowledge_graph.sqlite"
    conn = sqlite3.connect(db)
    c = conn.cursor()
    c.execute("SELECT entity_id FROM graph_nodes WHERE name='索密克' ORDER BY doc_count DESC LIMIT 1")
    row = c.fetchone()
    assert row, "索密克 missing"
    sid = row[0]
    c.execute("SELECT COUNT(*) FROM graph_edges WHERE source_id=? OR target_id=?", (sid, sid))
    assert c.fetchone()[0] >= 50
    conn.close()


def test_two_hop_traversal():
    db = f"{WS}/indexes/knowledge_graph.sqlite"
    conn = sqlite3.connect(db)
    c = conn.cursor()
    c.execute("""
        SELECT COUNT(*) FROM (
            SELECT s.entity_id FROM graph_nodes s
            JOIN graph_edges e1 ON s.entity_id = e1.source_id AND e1.predicate = 'REL_HAS_SPEC'
            JOIN graph_nodes p ON e1.target_id = p.entity_id AND p.type = 'ENT_PRODUCT'
            JOIN graph_edges e2 ON p.entity_id = e2.source_id
            JOIN graph_nodes m ON e2.target_id = m.entity_id AND m.type = 'ENT_MATERIAL'
            LIMIT 1
        )
    """)
    assert c.fetchone()[0] > 0
    conn.close()


def test_tool_result_schema():
    r = subprocess.run([VENV, str(TOOL), "--workspace", WS],
                       capture_output=True, text=True, timeout=30,
                       cwd=Path(__file__).resolve().parents[1])
    out = json.loads(r.stdout)
    for key in ["tool_name", "run_id", "stage_id", "status", "metrics", "output_paths"]:
        assert key in out, f"missing: {key}"
