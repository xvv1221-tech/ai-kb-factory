"""Workspace-scoped LLM Gateway with logging, budget guard, repair, validation, retries, and cache."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kb_harness.cost_tracker import BudgetExceededError, BudgetGuard, estimate_chat_cost, estimate_tokens
from kb_harness.io_utils import read_json, write_json
from kb_harness.json_repair_utils import JsonRepairError, SchemaValidationError, repair_json_text, validate_required_fields, validate_schema
from kb_harness.llm_providers import ProviderError, build_provider
from kb_harness.log_utils import append_jsonl, ensure_workspace_logs
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.tool_result import utc_now


class LLMGatewayError(RuntimeError):
    """Raised when the gateway cannot produce a valid response."""


@dataclass
class LLMGatewayConfig:
    mode: str = "mock"
    provider: str = "fake"
    model: str = "fake-kb-governor"
    base_url: str | None = None
    api_key: str | None = None
    temperature: float = 0.0
    timeout_seconds: int = 60
    max_retries: int = 2
    max_calls_per_run: int = 200
    max_tokens_per_run: int = 1_000_000
    budget_usd_limit: float | None = None
    prompt_version: str = "v0.5a-governance"
    cache_enabled: bool = True
    json_mode: bool = True


class LLMGateway:
    def __init__(self, workspace: str | Path, config: LLMGatewayConfig) -> None:
        self.workspace = resolve_workspace(workspace)
        self.config = config
        self.budget = BudgetGuard(max_calls=config.max_calls_per_run, max_tokens=config.max_tokens_per_run, max_cost_usd=config.budget_usd_limit)
        ensure_workspace_logs(self.workspace)
        provider_name = "fake" if config.mode == "mock" else config.provider
        self.provider = build_provider(provider_name=provider_name, base_url=config.base_url, api_key=config.api_key)

    @classmethod
    def from_workspace(
        cls,
        workspace: str | Path,
        *,
        mode: str,
        provider: str | None = None,
        model: str | None = None,
        max_calls: int | None = None,
        max_tokens: int | None = None,
    ) -> "LLMGateway":
        config = load_gateway_config(workspace, mode=mode, provider_override=provider)
        if model:
            config.model = model
        if max_calls is not None:
            config.max_calls_per_run = max_calls
        if max_tokens is not None:
            config.max_tokens_per_run = max_tokens
        return cls(workspace, config)

    def call_json(
        self,
        *,
        task_type: str,
        prompt_version: str,
        messages: list[dict[str, str]],
        required_fields: list[str],
        file_hash: str,
        input_payload: dict[str, Any],
        schema: dict[str, Any] | None = None,
        extra_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        prompt_text = "\n".join(message.get("content", "") for message in messages)
        input_hash = hashlib.sha256(json.dumps(input_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        cache_key = self.cache_key_v2(file_hash=file_hash, task_type=task_type, model=self.config.model, prompt_version=prompt_version, input_hash=input_hash, extra_body=extra_body) if hasattr(self, 'cache_key_v2') else cache_key = self.cache_key_v2(file_hash=file_hash, task_type=task_type, model=self.config.model, prompt_version=prompt_version, input_hash=input_hash, extra_body=extra_body) if hasattr(self, 'cache_key_v2') else self.cache_key(file_hash=file_hash, task_type=task_type, model=self.config.model, prompt_version=prompt_version, input_hash=input_hash)
        cached = self.load_cache(cache_key) if self.config.cache_enabled else None
        if cached is not None:
            self.log_call(
                provider=self.provider.name,
                model=self.config.model,
                task_type=task_type,
                prompt_version=prompt_version,
                input_tokens=estimate_tokens(prompt_text),
                output_tokens=estimate_tokens(json.dumps(cached, ensure_ascii=False)),
                cost=0.0,
                status="success",
                error_code=None,
                cache_hit=True,
                cache_key=cache_key,
                raw_output_path=None,
                repaired_json_path=None,
            )
            return cached

        input_tokens = estimate_tokens(prompt_text)
        output_tokens_estimate = 800
        estimated_tokens = input_tokens + output_tokens_estimate
        estimated_cost = estimate_chat_cost(input_tokens, output_tokens_estimate)
        try:
            self.budget.check(estimated_tokens=estimated_tokens, estimated_cost=estimated_cost)
        except BudgetExceededError as exc:
            self.log_call(
                provider=self.provider.name,
                model=self.config.model,
                task_type=task_type,
                prompt_version=prompt_version,
                input_tokens=input_tokens,
                output_tokens=0,
                cost=0.0,
                status="blocked",
                error_code="LLM_BUDGET_EXCEEDED",
                cache_hit=False,
                cache_key=cache_key,
                raw_output_path=None,
                repaired_json_path=None,
            )
            raise LLMGatewayError(str(exc)) from exc

        last_error: Exception | None = None
        for attempt in range(1, self.config.max_retries + 2):
            started_at = utc_now()
            raw_output_path = None
            repaired_json_path = None
            try:
                response = self.provider.chat_json(
                    model=self.config.model,
                    messages=messages,
                    temperature=self.config.temperature,
                    timeout_seconds=self.config.timeout_seconds,
                    json_mode=self.config.json_mode,
                    extra_body=extra_body or {},
                )
                raw_output_path, repaired_json_path, data = self.persist_outputs(cache_key, attempt, response.content)
                validate_required_fields(data, required_fields)
                if schema is not None:
                    validate_schema(data, schema)
                cost = estimate_chat_cost(input_tokens, response.output_token_estimate)
                self.budget.consume(estimated_tokens=input_tokens + response.output_token_estimate, estimated_cost=cost)
                self.save_cache(cache_key, data)
                self.log_call(
                    provider=self.provider.name,
                    model=self.config.model,
                    task_type=task_type,
                    prompt_version=prompt_version,
                    input_tokens=input_tokens,
                    output_tokens=response.output_token_estimate,
                    cost=cost,
                    status="success",
                    error_code=None,
                    cache_hit=False,
                    cache_key=cache_key,
                    raw_output_path=raw_output_path,
                    repaired_json_path=repaired_json_path,
                    started_at=started_at,
                )
                return data
            except (ProviderError, JsonRepairError, SchemaValidationError, LLMGatewayError) as exc:
                last_error = exc
                is_final = attempt >= self.config.max_retries + 1
                self.log_call(
                    provider=self.provider.name,
                    model=self.config.model,
                    task_type=task_type,
                    prompt_version=prompt_version,
                    input_tokens=input_tokens,
                    output_tokens=0,
                    cost=0.0,
                    status="failed" if is_final else "retrying",
                    error_code=type(exc).__name__,
                    cache_hit=False,
                    cache_key=cache_key,
                    raw_output_path=raw_output_path,
                    repaired_json_path=repaired_json_path,
                    started_at=started_at,
                    error_message=str(exc),
                )
        raise LLMGatewayError(str(last_error))

    def persist_outputs(self, cache_key: str, attempt: int, raw_content: str) -> tuple[str, str, dict[str, Any]]:
        raw_dir = workspace_join(self.workspace, "logs/llm_raw")
        raw_dir.mkdir(parents=True, exist_ok=True)
        raw_path = raw_dir / f"{cache_key}_attempt{attempt}_raw.txt"
        repaired_path = raw_dir / f"{cache_key}_attempt{attempt}_repaired.json"
        raw_path.write_text(raw_content, encoding="utf-8")
        data, repaired = repair_json_text(raw_content)
        if not isinstance(data, dict):
            raise JsonRepairError("expected JSON object")
        repaired_path.write_text(repaired + "\n", encoding="utf-8")
        return str(raw_path), str(repaired_path), data

    def cache_key(self, *, file_hash: str, task_type: str, model: str, prompt_version: str, input_hash: str) -> str:
        payload = f"{file_hash}|{task_type}|{model}|{prompt_version}|{input_hash}"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]

    def load_cache(self, cache_key: str) -> dict[str, Any] | None:
        path = workspace_join(self.workspace, f".cache/llm_gateway/{cache_key}.json")
        return read_json(path, default=None)

    def save_cache(self, cache_key: str, data: dict[str, Any]) -> None:
        write_json(workspace_join(self.workspace, f".cache/llm_gateway/{cache_key}.json"), data)

    def log_call(
        self,
        *,
        provider: str,
        model: str,
        task_type: str,
        prompt_version: str,
        input_tokens: int,
        output_tokens: int,
        cost: float,
        status: str,
        error_code: str | None,
        cache_hit: bool,
        cache_key: str,
        raw_output_path: str | None,
        repaired_json_path: str | None,
        started_at: str | None = None,
        error_message: str | None = None,
    ) -> None:
        record = {
            "provider": provider,
            "model": model,
            "task_type": task_type,
            "prompt_version": prompt_version,
            "input_token_estimate": input_tokens,
            "output_token_estimate": output_tokens,
            "cost_estimate": cost,
            "started_at": started_at or utc_now(),
            "ended_at": utc_now(),
            "status": status,
            "error_code": error_code,
            "cache_hit": cache_hit,
            "cache_key": cache_key,
            "raw_output_path": raw_output_path,
            "repaired_json_path": repaired_json_path,
            "error_message": error_message,
        }
        append_jsonl(workspace_join(self.workspace, "logs/llm_calls.jsonl"), record)


def load_gateway_config(workspace: str | Path, *, mode: str, provider_override: str | None = None) -> LLMGatewayConfig:
    env = load_env_files([Path.cwd() / ".env", Path(workspace) / ".env"])
    workspace_config = read_json(workspace_join(workspace, "configs/llm_config.json"), default=None)
    if workspace_config is None:
        workspace_config = read_json(workspace_join(workspace, "configs/llm_config.example.json"), default=None)
    if workspace_config is None:
        workspace_config = read_json(Path.cwd() / "configs/llm_config.json", default=None)
    if workspace_config is None:
        workspace_config = read_json(Path.cwd() / "configs/llm_config.example.json", default={}) or {}

    providers = workspace_config.get("providers", {}) if isinstance(workspace_config.get("providers"), dict) else {}
    defaults = workspace_config.get("defaults", {}) if isinstance(workspace_config.get("defaults"), dict) else {}
    gateway = workspace_config.get("gateway", {}) if isinstance(workspace_config.get("gateway"), dict) else {}
    provider_name = str(provider_override or defaults.get("provider") or gateway.get("provider") or "fake")
    provider_config = providers.get(provider_name, {}) if isinstance(providers.get(provider_name), dict) else {}
    api_key_env = str(provider_config.get("api_key_env") or gateway.get("api_key_env") or "OPENAI_API_KEY")
    api_key = env.get(api_key_env) or os.environ.get(api_key_env)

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
    if not model_value:
        model_value = "fake-kb-governor" if provider_name == "fake" else "gpt-4o-mini"

    return LLMGatewayConfig(
        mode=mode,
        provider=provider_name,
        model=str(model_value),
        base_url=provider_config.get("base_url") or gateway.get("base_url"),
        api_key=api_key,
        temperature=float(defaults.get("temperature", 0.0)),
        timeout_seconds=int(defaults.get("timeout_seconds", 60)),
        max_retries=int(defaults.get("max_retries", 2)),
        max_calls_per_run=int(defaults.get("max_calls_per_run", defaults.get("max_calls_per_workspace", 200))),
        max_tokens_per_run=int(defaults.get("max_tokens_per_run", defaults.get("max_estimated_tokens_per_run", 1_000_000))),
        budget_usd_limit=float(defaults["budget_usd_limit"]) if defaults.get("budget_usd_limit") is not None else None,
        prompt_version=str(defaults.get("prompt_version", "v0.5a-governance")),
        cache_enabled=bool(defaults.get("cache_enabled", True)),
        json_mode=bool(defaults.get("json_mode", provider_config.get("json_mode", True))),
    )


def load_env_files(paths: list[Path]) -> dict[str, str]:
    values: dict[str, str] = {}
    for path in paths:
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, value = stripped.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values
