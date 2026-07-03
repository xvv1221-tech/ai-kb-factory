from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class RealEmbeddingSmokeScriptTest(unittest.TestCase):
    def test_script_allows_mock_fallback_and_writes_report(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            tmp_path = Path(temp_dir)
            source = make_source_workspace(tmp_path, chunk_count=2)
            target = tmp_path / "kb_workspace" / "embedding_smoke_fallback"

            completed = run_script(
                source,
                target,
                provider="fake",
                require_real=False,
                max_chunks=2,
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            manifest = read_json(target / "indexes/vector_manifest.json")
            self.assertEqual(manifest["requested_embedding_mode"], "real")
            self.assertEqual(manifest["embedding_mode"], "mock")
            self.assertTrue(manifest["fallback_used"])
            self.assertGreater(manifest["vector_count"], 0)

            report = (target / "reports/real_embedding_validation_report.md").read_text(encoding="utf-8")
            self.assertIn("Real Embedding Smoke Validation", report)
            self.assertIn("fallback_used: True", report)
            self.assertIn("can proceed to formal retrieval eval: no", report)

            tool_runs = read_jsonl(target / "logs/tool_runs.jsonl")
            verify_runs = [
                item
                for item in tool_runs
                if item.get("tool_name") == "verify_stage_outputs.py" and item.get("stage_id") == "stage_8_baseline"
            ]
            self.assertTrue(verify_runs)
            self.assertIn(verify_runs[-1]["verification"]["verification_status"], {"passed", "passed_with_warnings"})

    def test_require_real_blocks_mock_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            tmp_path = Path(temp_dir)
            source = make_source_workspace(tmp_path, chunk_count=1)
            target = tmp_path / "kb_workspace" / "embedding_smoke_blocked"

            completed = run_script(
                source,
                target,
                provider="fake",
                require_real=True,
                max_chunks=1,
            )

            self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            tool_runs = read_jsonl(target / "logs/tool_runs.jsonl")
            blocked_runs = [
                item
                for item in tool_runs
                if item.get("tool_name") == "build_vector_index.py" and item.get("status") == "blocked"
            ]
            self.assertTrue(blocked_runs)
            self.assertEqual(blocked_runs[-1]["error_code"], "REAL_EMBEDDING_REQUIRED")
            report = (target / "reports/real_embedding_validation_report.md").read_text(encoding="utf-8")
            self.assertIn("fallback_used: False", report)
            self.assertIn("Embedding index build was blocked", report)
            self.assertIn("can proceed to formal retrieval eval: no", report)

    def test_local_openai_compatible_provider_runs_in_real_mode(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            tmp_path = Path(temp_dir)
            server = ThreadingHTTPServer(("127.0.0.1", 0), LocalEmbeddingHandler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                port = server.server_address[1]
                source = make_source_workspace(
                    tmp_path,
                    chunk_count=2,
                    embedding_config={
                        "providers": {
                            "openai_compatible": {
                                "type": "openai_compatible",
                                "base_url": f"http://127.0.0.1:{port}/v1",
                                "api_key_env": "TEST_EMBEDDING_API_KEY",
                                "model": "local-test-embedding",
                                "dimension": 4,
                                "timeout_seconds": 5,
                                "max_retries": 0,
                                "fallback_to_mock": False,
                            }
                        },
                        "defaults": {
                            "provider": "openai_compatible",
                            "model": "local-test-embedding",
                            "dimension": 4,
                            "fallback_to_mock": False,
                            "require_real_embedding": True,
                        },
                    },
                )
                target = tmp_path / "kb_workspace" / "embedding_smoke_real"
                env = {**os.environ, "TEST_EMBEDDING_API_KEY": "test-key"}

                completed = run_script(
                    source,
                    target,
                    provider="openai_compatible",
                    require_real=True,
                    max_chunks=2,
                    env=env,
                )
            finally:
                server.shutdown()
                thread.join(timeout=5)
                server.server_close()

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            manifest = read_json(target / "indexes/vector_manifest.json")
            self.assertEqual(manifest["requested_embedding_mode"], "real")
            self.assertEqual(manifest["embedding_mode"], "real")
            self.assertFalse(manifest["fallback_used"])
            self.assertEqual(manifest["vector_count"], 2)
            self.assertEqual(manifest["dimension"], 4)

            report = (target / "reports/real_embedding_validation_report.md").read_text(encoding="utf-8")
            self.assertIn("fallback_used: False", report)
            self.assertIn("baseline query embedding mode: real", report)
            self.assertIn("can proceed to formal retrieval eval: yes", report)

            llm_calls = read_jsonl(target / "logs/llm_calls.jsonl")
            query_embedding_calls = [
                item for item in llm_calls if item.get("task_type") == "search_baseline_query_embedding"
            ]
            self.assertEqual(len(query_embedding_calls), 1)
            self.assertEqual(query_embedding_calls[0]["provider"], "openai_compatible")


class LocalEmbeddingHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 - stdlib handler API
        if not self.path.endswith("/embeddings"):
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        inputs = body.get("input", [])
        if isinstance(inputs, str):
            inputs = [inputs]
        dimensions = int(body.get("dimensions") or 4)
        data = [
            {"index": index, "embedding": [round((index + 1) / (slot + 2), 6) for slot in range(dimensions)]}
            for index, _text in enumerate(inputs)
        ]
        payload = json.dumps({"object": "list", "data": data, "model": body.get("model")}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - stdlib signature
        return


def make_source_workspace(
    root: Path,
    *,
    chunk_count: int,
    embedding_config: dict | None = None,
) -> Path:
    source = root / "source_workspace"
    chunks_dir = source / "chunks"
    chunks_dir.mkdir(parents=True)
    records = [
        {
            "chunk_id": f"chunk_{index:03d}",
            "file_id": f"file_{index:03d}",
            "source_ref": f"sample_{index}.md#chunk",
            "source_file": f"sample_{index}.md",
            "page_no": 1,
            "text": f"AI 工具配置步骤和使用说明 {index}，包含能力、限制和风险提示。",
            "chunk_text": f"AI 工具配置步骤和使用说明 {index}，包含能力、限制和风险提示。",
        }
        for index in range(chunk_count)
    ]
    (chunks_dir / "chunks.jsonl").write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8",
    )
    if embedding_config is not None:
        config_path = source / "configs" / "embedding_config.json"
        config_path.parent.mkdir(parents=True)
        config_path.write_text(json.dumps(embedding_config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return source


def run_script(
    source: Path,
    target: Path,
    *,
    provider: str,
    require_real: bool,
    max_chunks: int,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            str(REPO_ROOT / "scripts/run_v05a_real_embedding_smoke.sh"),
            "--source-workspace",
            str(source),
            "--target-workspace",
            str(target),
            "--provider",
            provider,
            "--require-real",
            "true" if require_real else "false",
            "--max-chunks",
            str(max_chunks),
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
        env=env,
    )


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


if __name__ == "__main__":
    unittest.main()
