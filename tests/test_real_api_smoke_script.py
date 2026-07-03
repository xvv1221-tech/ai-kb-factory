from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class RealApiSmokeScriptTest(unittest.TestCase):
    def test_script_runs_fake_provider_and_generates_validation_report(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            tmp_path = Path(temp_dir)
            source = tmp_path / "source_docs"
            source.mkdir()
            (source / "quality_issue.md").write_text(
                "# 质量资料\n\n产品 A 异响，原因是装配参数波动，措施是增加首件检验。",
                encoding="utf-8",
            )
            (source / "blocked_secret.txt").write_text(
                "客户机密文件，身份证号 110101199003074512，报价 50000 元。",
                encoding="utf-8",
            )
            workspace = tmp_path / "kb_workspace" / "real_api_smoke"

            completed = subprocess.run(
                [
                    str(REPO_ROOT / "scripts/run_v05a_real_api_smoke.sh"),
                    "--source-path",
                    str(source),
                    "--workspace",
                    str(workspace),
                    "--provider",
                    "fake",
                    "--max-files",
                    "2",
                    "--yes",
                ],
                cwd=REPO_ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertTrue((workspace / "reports/real_api_validation_report.md").is_file())

            metadata = read_jsonl(workspace / "metadata/file_metadata.jsonl")
            self.assertEqual(sum(1 for item in metadata if item.get("governance_status") == "skipped_sensitive"), 1)
            governed = [item for item in metadata if item.get("governance_status") == "governed"]
            self.assertEqual(len(governed), 1)

            llm_calls = read_jsonl(workspace / "logs/llm_calls.jsonl")
            governance_calls = [item for item in llm_calls if str(item.get("task_type", "")).startswith("govern_documents")]
            self.assertEqual(len(governance_calls), len(governed))

            manifest = json.loads((workspace / "indexes/vector_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["requested_embedding_mode"], "real")
            self.assertEqual(manifest["embedding_mode"], "mock")
            self.assertTrue(manifest["fallback_used"])

            report = (workspace / "reports/real_api_validation_report.md").read_text(encoding="utf-8")
            self.assertIn("Real API Validation Report", report)
            self.assertIn("embedding fallback_used: True", report)
            self.assertIn("stage_10_report", report)


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


if __name__ == "__main__":
    unittest.main()
