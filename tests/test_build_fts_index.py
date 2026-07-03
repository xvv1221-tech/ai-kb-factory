from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class BuildFTSIndexTest(unittest.TestCase):
    def test_build_fts_index_writes_sqlite_and_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_fts_workspace(workspace)

            completed = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "tools/build_fts_index.py"),
                    "--workspace",
                    str(workspace),
                ],
                cwd=REPO_ROOT,
                text=True,
                capture_output=True,
                check=False,
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            tool_result = json.loads(completed.stdout)
            self.assertEqual(tool_result["status"], "success")
            manifest = read_json(workspace / "indexes/fts_manifest.json")
            self.assertEqual(manifest["chunk_count"], 2)
            self.assertEqual(manifest["indexed_count"], 2)
            self.assertEqual(manifest["failed_count"], 0)
            self.assertEqual(manifest["tokenizer"], "unicode61")
            self.assertTrue((workspace / "indexes/fts/fts.sqlite").is_file())


def make_fts_workspace(workspace: Path) -> None:
    (workspace / "chunks").mkdir(parents=True)
    (workspace / "logs").mkdir(parents=True)
    records = [
        {
            "chunk_id": "chunk_cn",
            "file_id": "file_cn",
            "source_ref": "file_cn:chunk:1",
            "source_file": "policy.md",
            "page_no": 1,
            "context_header": "政策资料 | policy.md",
            "category": "政策资料",
            "tags": ["标准化", "浙江省"],
            "text": "浙江省标准化试点材料需要培训记录和实施方案。",
            "chunk_text": "浙江省标准化试点材料需要培训记录和实施方案。",
        },
        {
            "chunk_id": "chunk_tool",
            "file_id": "file_tool",
            "source_ref": "file_tool:chunk:1",
            "source_file": "tool.md",
            "page_no": 1,
            "context_header": "工具资料 | tool.md",
            "category": "AI工具资料",
            "tags": ["Agent", "配置"],
            "text": "Agent tool setup guide with Slack token configuration.",
            "chunk_text": "Agent tool setup guide with Slack token configuration.",
        },
    ]
    write_jsonl(workspace / "chunks/chunks.jsonl", records)


def write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records), encoding="utf-8")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
