"""Embedding adapter for mock and OpenAI-compatible embedding APIs."""

from __future__ import annotations

import json
import os
import time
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


class RealEmbeddingRequiredError(RuntimeError):
    """Raised when real embedding was required but unavailable or failed."""


class EmbeddingGateway:
    def __init__(
        self,
        workspace: str | Path,
        *,
        mode: str,
        provider: str | None = None,
        model: str | None = None,
        dimensions: int | None = None,
        require_real: bool = False,
    ) -> None:
        self.workspace = resolve_workspace(workspace)
        ensure_workspace_logs(self.workspace)
        config = load_embedding_config(self.workspace, provider_override=provider)
        self.requested_mode = mode
        self.mode = mode
        self.config_type = str(config.get("type") or "fake")
        self.provider = config.get("provider", "fake")
        self.model = model or config.get("model", "fake-embedding")
        self.base_url = config.get("base_url")
        self.api_key = config.get("api_key")
        self.api_key_env = config.get("api_key_env")
        self.dimensions = dimensions if dimensions is not None else config.get("dimension") or 32
        self.request_dimensions = dimensions if dimensions is not None else config.get("dimension")
        self.timeout_seconds = float(config.get("timeout_seconds") or 60)
        self.max_retries = int(config.get("max_retries") or 0)
        self.fallback_to_mock = bool(config.get("fallback_to_mock", True))
        self.require_real = bool(require_real or config.get("require_real_embedding", False))
        self.fallback_used = False
        if self.mode == "real" and (not self.api_key or not self.base_url or self.provider == "fake"):
            reason = f"real embedding mode requested but config incomplete: provider={self.provider}, base_url={self.base_url}, api_key_set={bool(self.api_key)}, model={self.model}"
            if self.require_real or not self.fallback_to_mock:
                raise RealEmbeddingRequiredError(reason)
            self._use_mock_fallback()

    def embed(self, texts: list[str], *, task_type: str = "embedding", batch_size: int = 32) -> list[list[float]]:
        """Embed texts with automatic batching. Falls back to mock on failure unless require_real is set."""
        started_at = utc_now()
        input_tokens = sum(estimate_tokens(text) for text in texts)
        
        if self.mode == "mock":
            vectors = [fake_embedding(text, dimensions=self.dimensions) for text in texts]
            self.log_call(task_type=task_type, input_tokens=input_tokens, output_tokens=0, status="success", error_code=None, started_at=started_at)
            return vectors
        
        # Batch process to avoid payload size limits
        all_vectors = []
        batch_errors = 0
        for i in range(0, len(texts), batch_size):
            batch = texts[i:i+batch_size]
            try:
                batch_vectors = self._embed_real(batch)
                all_vectors.extend(batch_vectors)
            except Exception as exc:
                batch_errors += 1
                if self.require_real or not self.fallback_to_mock:
                    self.log_call(
                        task_type=task_type, input_tokens=input_tokens, output_tokens=0,
                        status="failed", error_code=type(exc).__name__,
                        started_at=started_at, error_message=str(exc),
                    )
                    raise RealEmbeddingRequiredError(str(exc)) from exc
                # Fallback: use mock vectors for this batch
                batch_vectors = [fake_embedding(text, dimensions=self.dimensions) for text in batch]
                all_vectors.extend(batch_vectors)
        
        if batch_errors > 0:
            self._use_mock_fallback()
            status = "failed_fallback_mock"
        else:
            status = "success"
        
        self.log_call(task_type=task_type, input_tokens=input_tokens, output_tokens=0, status=status, error_code=None, started_at=started_at)
        return all_vectors

    def _embed_real(self, texts: list[str]) -> list[list[float]]:
        url = f"{str(self.base_url).rstrip('/')}/embeddings"
        body = {"model": self.model, "input": texts}
        if self.request_dimensions:
            body["dimensions"] = self.request_dimensions
        request = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                    raw = json.loads(response.read().decode("utf-8"))
                    break
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"Embedding API error: HTTP {exc.code} from {self.base_url} (provider={self.provider}, model={self.model}). Response: {detail[:300]}") from exc
            except Exception as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    raise
                time.sleep(min(2**attempt, 5))
        else:
            raise RuntimeError(str(last_error) if last_error else "embedding request failed")
        data = raw.get("data", [])
        vectors = [item.get("embedding", []) for item in data]
        if len(vectors) != len(texts):
            raise RuntimeError("embedding response length mismatch")
        if any(not isinstance(vector, list) or not vector for vector in vectors):
            raise RuntimeError("embedding response contains empty vectors")
        return vectors

    def _use_mock_fallback(self) -> None:
        self.mode = "mock"
        self.provider = "fake"
        self.model = "fake-embedding"
        self.fallback_used = True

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
                "fallback_used": self.fallback_used,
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
    dimension_value = (
        provider_config.get("dimension")
        or provider_config.get("dimensions")
        or defaults.get("dimension")
        or defaults.get("dimensions")
    )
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
        "type": provider_config.get("type") or gateway.get("type") or "fake",
        "model": model_value or "fake-embedding",
        "base_url": provider_config.get("base_url") or gateway.get("base_url"),
        "api_key_env": api_key_env,
        "api_key": env.get(api_key_env) or os.environ.get(api_key_env),
        "dimension": int(dimension_value) if dimension_value not in {None, ""} else None,
        "timeout_seconds": provider_config.get("timeout_seconds") or defaults.get("timeout_seconds") or defaults.get("timeout") or 60,
        "max_retries": provider_config.get("max_retries") or defaults.get("max_retries") or 0,
        "fallback_to_mock": _as_bool(provider_config.get("fallback_to_mock", defaults.get("fallback_to_mock", True)), default=True),
        "require_real_embedding": _as_bool(
            provider_config.get("require_real_embedding", defaults.get("require_real_embedding", False)),
            default=False,
        ),
    }


def _as_bool(value: Any, *, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    normalized = str(value).strip().lower()
    if normalized in {"1", "true", "yes", "y", "on"}:
        return True
    if normalized in {"0", "false", "no", "n", "off"}:
        return False
    return default
