from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.govern_documents import classify_fact_type, governance_record_from_llm, make_facts

REPO_ROOT = Path(__file__).resolve().parents[1]


class V05ARealGatewayMockedTest(unittest.TestCase):
    def test_governance_record_normalizes_common_deepseek_shapes(self) -> None:
        item = {
            "file_id": "file_demo",
            "source_path": "/tmp/demo.md",
            "relative_path": "demo.md",
        }
        pages = [{"page_no": 3, "source_file": "/tmp/demo.md"}]
        data = {
            "category_level1": "项目资料",
            "category_level2": "智能体部署方案",
            "summary": "介绍智能体部署方案。",
            "tags": "智能体、部署, DeepSeek",
            "entities": [{"name": "DeepSeek", "type": "模型"}, {"entity": "Accio Work", "type": "产品"}],
            "confidence": "95%",
            "evidence": "文档说明了安装、配置和集成步骤。",
            "issues": {"statement": "需要补充安全配置说明", "confidence": "0.8"},
        }

        record = governance_record_from_llm(item, pages, data, mode="real_gateway")

        self.assertEqual(record["tags"], ["智能体", "部署", "DeepSeek"])
        self.assertEqual(record["entities"], ["DeepSeek", "Accio Work"])
        self.assertEqual(record["confidence"], 0.95)
        self.assertEqual(record["evidence"][0]["page_no"], 3)
        self.assertIn("安装", record["evidence"][0]["snippet"])
        self.assertEqual(record["facts"][0]["statement"], "介绍智能体部署方案。")
        self.assertEqual(record["high_value_extractions"][0]["statement"], "需要补充安全配置说明")

    def test_make_facts_emits_generic_fact_schema(self) -> None:
        governed = {
            "source_file": "/tmp/quality.md",
            "category_level1": "质量资料",
            "category_level2": "8D 复盘",
            "confidence": 0.82,
            "governance_mode": "real_gateway",
            "evidence": [{"page_no": 1, "snippet": "异响原因是装配参数波动，措施是增加首件检验。"}],
            "facts": [
                {
                    "statement": "产品 A 异响，原因是装配参数波动，措施是增加首件检验。",
                    "confidence": "0.8",
                }
            ],
        }

        facts = make_facts("file_quality", governed)

        self.assertEqual(len(facts), 1)
        fact = facts[0]
        self.assertEqual(fact["fact_type"], "problem_solution")
        self.assertFalse(fact["not_problem_solution"])
        self.assertEqual(fact["source_file"], "/tmp/quality.md")
        self.assertIn("fact", fact)
        self.assertTrue(fact["evidence"])

    def test_make_facts_drops_evidence_free_candidates(self) -> None:
        governed = {
            "source_file": "/tmp/tool.md",
            "category_level1": "产品资料",
            "category_level2": "工具说明",
            "confidence": 0.7,
            "governance_mode": "real_gateway",
            "evidence": [],
            "facts": [{"statement": "工具支持多平台集成。"}],
        }

        self.assertEqual(make_facts("file_tool", governed), [])

    def test_fact_typing_prefers_capability_over_safe_security_wording(self) -> None:
        governed = {"category_level1": "产品资料", "category_level2": "工具说明", "source_file": "/tmp/tool.md"}
        fact = {"statement": "平台提供安全认证能力，支持统一登录和权限管理。"}

        self.assertEqual(classify_fact_type(fact, governed, fact["statement"]), "capability")

    def test_fact_typing_marks_explicit_data_leak_as_risk(self) -> None:
        governed = {"category_level1": "产品资料", "category_level2": "部署说明", "source_file": "/tmp/tool.md"}
        fact = {"statement": "如果密钥明文写入配置，可能导致数据泄露。"}

        self.assertEqual(classify_fact_type(fact, governed, fact["statement"]), "risk")

    def test_fact_typing_does_not_force_problem_solution(self) -> None:
        governed = {"category_level1": "产品资料", "category_level2": "介绍", "source_file": "/tmp/tool.md"}
        fact = {"statement": "该文档介绍智能体产品的核心能力和适用场景。"}

        self.assertEqual(classify_fact_type(fact, governed, fact["statement"]), "capability")

    def test_fake_gateway_full_flow_and_stage_verification(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            tmp_path = Path(temp_dir)
            source = tmp_path / "source_docs"
            source.mkdir()
            (source / "quality_issue.md").write_text(
                "# 质量资料\n\n产品 A 出现异响，原因是装配工艺参数不稳定，措施是增加首件检验。",
                encoding="utf-8",
            )
            (source / "unknown_notes.txt").write_text("零散备忘录，没有明确分类。", encoding="utf-8")
            (source / "blocked_secret.txt").write_text(
                "客户机密文件，身份证号 110101199003074512，报价 50000 元。",
                encoding="utf-8",
            )
            workspace = tmp_path / "kb_workspace" / "demo"

            commands = [
                ["workspace_init.py", "--workspace", str(workspace), "--project-name", "demo", "--source-path", str(source), "--agent-profile-id", "kb_engineer"],
                ["scan_files.py", "--workspace", str(workspace), "--source-path", str(source)],
                ["estimate_cost.py", "--workspace", str(workspace)],
                ["sensitive_content_scan.py", "--workspace", str(workspace), "--mode", "prescan"],
                ["parse_documents.py", "--workspace", str(workspace)],
                ["sensitive_content_scan.py", "--workspace", str(workspace), "--mode", "parsed_text"],
                ["govern_documents.py", "--workspace", str(workspace), "--mode", "real", "--provider", "fake", "--task", "all"],
                ["detect_duplicates.py", "--workspace", str(workspace)],
                ["build_contextual_chunks.py", "--workspace", str(workspace)],
                ["build_vector_index.py", "--workspace", str(workspace), "--mode", "real", "--provider", "fake"],
                ["search_baseline.py", "--workspace", str(workspace)],
                ["generate_wiki_seed.py", "--workspace", str(workspace)],
                ["generate_build_report.py", "--workspace", str(workspace)],
            ]
            for command in commands:
                completed, result = run_tool(command)
                self.assertEqual(completed.returncode, 0, f"{command}: {completed.stdout}\n{completed.stderr}")
                self.assertIn(result["status"], {"success", "success_with_warnings"})

            stage_ids = [
                "stage_0_init",
                "stage_1_cost_sensitive_prescan",
                "stage_2_scan",
                "stage_3_parse",
                "stage_3_5_sensitive_text_scan",
                "stage_4_governance",
                "stage_5_duplicate",
                "stage_6_review_queue",
                "stage_7_chunk",
                "stage_8_baseline",
                "stage_9_wiki",
                "stage_10_report",
            ]
            for stage_id in stage_ids:
                completed, result = run_tool(["verify_stage_outputs.py", "--workspace", str(workspace), "--stage-id", stage_id])
                self.assertEqual(completed.returncode, 0, f"{stage_id}: {completed.stdout}\n{completed.stderr}")
                self.assertIn(result["verification"]["verification_status"], {"passed", "passed_with_warnings"})

            metadata = read_jsonl(workspace / "metadata/file_metadata.jsonl")
            blocked = [item for item in metadata if item["governance_status"] == "skipped_sensitive"]
            governed = [item for item in metadata if item["governance_status"] == "governed"]
            self.assertEqual(len(blocked), 1)
            self.assertGreaterEqual(len(governed), 1)

            llm_calls = read_jsonl(workspace / "logs/llm_calls.jsonl")
            governance_calls = [item for item in llm_calls if str(item.get("task_type", "")).startswith("govern_documents")]
            self.assertEqual(len(governance_calls), len(governed))
            self.assertTrue(all(item["provider"] == "fake" for item in governance_calls))

            review_items = read_jsonl(workspace / "review/review_items.jsonl")
            self.assertTrue(review_items)
            self.assertTrue(all("status" in item for item in review_items))

            report = (workspace / "reports/build_report.md").read_text(encoding="utf-8")
            self.assertIn("Governance modes", report)
            self.assertIn("LLM/embedding calls logged", report)
            self.assertIn("Embedding mode", report)
            self.assertIn("Pending review items", report)
            self.assertIn("Blocked sensitive hits", report)
            self.assertIn("Low-risk keyword hits", report)

            facts = read_jsonl(workspace / "metadata/extracted_facts.jsonl")
            self.assertTrue(facts)
            self.assertTrue(
                all(
                    {"fact_id", "file_id", "source_file", "fact_type", "subject", "fact", "evidence", "confidence", "not_problem_solution"}.issubset(item)
                    for item in facts
                )
            )


def run_tool(command: list[str]) -> tuple[subprocess.CompletedProcess[str], dict]:
    completed = subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools" / command[0]), *command[1:]],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    return completed, json.loads(completed.stdout)


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


if __name__ == "__main__":
    unittest.main()
