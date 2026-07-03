"""Embedding adapter for mock and OpenAI-compatible embedding APIs."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from kb_harness.cost_tracker import estimate_tokens
from kb_harness.io_utils import read_json
from kb_harness.llm_gateway import load_env_files
from kb_harness.log_utils import append_jsonl, ensure_workspace_logs
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.tool_result import utc_now
from kb_harness.vector_utils import fake_embedding


class EmbeddingGateway:
    def __init__(
        self,
        workspace: str | Path,
        *,
        mode: str,
        provider: str | None = None,
        model: str | None = None,
        dimensions: int = 32,
    ) -> None:
        self.workspace = resolve_workspace(workspace)
        ensure_workspace_logs(self.workspace)
        config = load_embedding_config(self.workspace, provider_override=provider)
        self.requested_mode = mode
        self.mode = mode
        self.provider = config.get("provider", "fake")
        self.model = model or config.get("model", "fake-embedding")
        self.base_url = config.get("base_url")
        self.api_key = config.get("api_key")
        self.dimensions = dimensions
        self.fallback_used = False
        if self.mode == "real" and (not self.api_key or not self.base_url or self.provider == "fake"):
            self.mode = "mock"
            self.provider = "fake"
            self.model = "fake-embedding"
            self.fallback_used = True

    def embed(self, texts: list[str], *, task_type: str = "embedding") -> list[list[float]]:
        started_at = utc_now()
        input_tokens = sum(estimate_tokens(text) for text in texts)
        if self.mode == "mock":
            vectors = [fake_embedding(text, dimensions=self.dimensions) for text in texts]
            self.log_call(task_type=task_type, input_tokens=input_tokens, output_tokens=0, status="success", error_code=None, started_at=started_at)
            return vectors
        try:
            vectors = self._embed_real(texts)
            self.log_call(task_type=task_type, input_tokens=input_tokens, output_tokens=0, status="success", error_code=None, started_at=started_at)
            return vectors
        except Exception as exc:
            self.mode = "mock"
            self.provider = "fake"
            self.model = "fake-embedding"
            self.fallback_used = True
            vectors = [fake_embedding(text, dimensions=self.dimensions) for text in texts]
            self.log_call(task_type=task_type, input_tokens=input_tokens, output_tokens=0, status="failed_fallback_mock", error_code=type(exc).__name__, started_at=started_at, error_message=str(exc))
            return vectors

    def _embed_real(self, texts: list[str]) -> list[list[float]]:
        url = f"{str(self.base_url).rstrip('/')}/embeddings"
        body = {"model": self.model, "input": texts}
        request = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
        data = raw.get("data", [])
        vectors = [item.get("embedding", []) for item in data]
        if len(vectors) != len(texts):
            raise RuntimeError("embedding response length mismatch")
        return vectors

    def log_call(
        self,
        *,
        task_type: str,
        input_tokens: int,
        output_tokens: int,
        status: str,
        error_code: str | None,
        started_at: str,
        error_message: str | None = None,
    ) -> None:
        append_jsonl(
            workspace_join(self.workspace, "logs/llm_calls.jsonl"),
            {
                "provider": self.provider,
                "model": self.model,
                "task_type": task_type,
                "prompt_version": "embedding-v0.5a",
                "input_token_estimate": input_tokens,
                "output_token_estimate": output_tokens,
                "cost_estimate": 0.0,
                "started_at": started_at,
                "ended_at": utc_now(),
                "status": status,
                "error_code": error_code,
                "error_message": error_message,
                "embedding_mode": self.mode,
                "requested_embedding_mode": self.requested_mode,
            },
        )


def load_embedding_config(workspace: Path, provider_override: str | None = None) -> dict[str, Any]:
    env = load_env_files([Path.cwd() / ".env", workspace / ".env"])
    config = read_json(workspace_join(workspace, "configs/embedding_config.json"), default=None)
    if config is None:
        config = read_json(workspace_join(workspace, "configs/embedding_config.example.json"), default=None)
    if config is None:
        config = read_json(Path.cwd() / "configs/embedding_config.json", default=None)
    if config is None:
        config = read_json(Path.cwd() / "configs/embedding_config.example.json", default={}) or {}
    providers = config.get("providers", {}) if isinstance(config.get("providers"), dict) else {}
    defaults = config.get("defaults", {}) if isinstance(config.get("defaults"), dict) else {}
    gateway = config.get("gateway", {}) if isinstance(config.get("gateway"), dict) else {}
    provider = str(provider_override or defaults.get("provider") or gateway.get("provider") or "fake")
    provider_config = providers.get(provider, {}) if isinstance(providers.get(provider), dict) else {}
    api_key_env = str(provider_config.get("api_key_env") or gateway.get("api_key_env") or "EMBEDDING_API_KEY")
    model_value = (
        provider_config.get("model")
        or provider_config.get("default_model")
        or defaults.get("model")
        or defaults.get("default_model")
        if provider_override
        else defaults.get("model")
        or defaults.get("default_model")
        or provider_config.get("model")
        or provider_config.get("default_model")
    )
    return {
        "provider": provider,
        "model": model_value or "fake-embedding",
        "base_url": provider_config.get("base_url") or gateway.get("base_url"),
        "api_key": env.get(api_key_env) or os.environ.get(api_key_env),
    }
