"""LLM provider adapters.

The real adapter uses the OpenAI-compatible Chat Completions shape without
depending on an SDK, so provider selection remains configuration-driven.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from kb_harness.text_utils import simple_summary, top_terms


class ProviderError(RuntimeError):
    """Raised when a provider call fails."""


@dataclass
class ProviderResponse:
    content: str
    raw: dict[str, Any]
    output_token_estimate: int


class BaseLLMProvider:
    name = "base"

    def chat_json(self, *, model: str, messages: list[dict[str, str]], temperature: float, timeout_seconds: int, json_mode: bool = True, extra_body: dict[str, Any] | None = None) -> ProviderResponse:
        raise NotImplementedError


class FakeLLMProvider(BaseLLMProvider):
    name = "fake"

    def chat_json(self, *, model: str, messages: list[dict[str, str]], temperature: float, timeout_seconds: int, json_mode: bool = True, extra_body: dict[str, Any] | None = None) -> ProviderResponse:
        prompt = "\n".join(message.get("content", "") for message in messages)
        if "ANSWER_CONTEXT_JSON:" in prompt:
            result = _fake_answer_generation(_extract_answer_context(prompt))
            content = json.dumps(result, ensure_ascii=False)
            return ProviderResponse(content=content, raw={"provider": self.name, "model": model, "content": content}, output_token_estimate=max(1, len(content) // 2))
        payload = _extract_file_context(prompt)
        text = str(payload.get("text", prompt))
        file_name = str(payload.get("file_name", ""))
        category_level1, category_level2 = _guess_category(file_name, text)
        terms = top_terms([text], limit=8)
        confidence = 0.82 if category_level1 != "其他资料" else 0.48
        result = {
            "category_level1": category_level1,
            "category_level2": category_level2,
            "summary": simple_summary(text, max_chars=180),
            "tags": terms[:5],
            "entities": terms[:8],
            "confidence": confidence,
            "evidence": [{"page_no": payload.get("first_page_no", 1), "snippet": simple_summary(text, max_chars=120)}],
            "facts": [
                {
                    "statement": simple_summary(text, max_chars=120),
                    "confidence": confidence,
                    "source_ref": f"{payload.get('file_id', 'unknown')}:page:{payload.get('first_page_no', 1)}",
                }
            ],
            "relations": [{"target": category_level1, "relation_type": "classified_as", "confidence": confidence}],
            "glossary": [{"term": term, "definition": "Fake provider term candidate.", "confidence": 0.4} for term in terms[:4]],
            "high_value_extractions": _extract_issue_like_items(text, payload),
        }
        content = json.dumps(result, ensure_ascii=False)
        return ProviderResponse(content=content, raw={"provider": self.name, "model": model, "content": content}, output_token_estimate=max(1, len(content) // 2))


class OpenAICompatibleProvider(BaseLLMProvider):
    def __init__(self, *, name: str, base_url: str, api_key: str) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def chat_json(self, *, model: str, messages: list[dict[str, str]], temperature: float, timeout_seconds: int, json_mode: bool = True, extra_body: dict[str, Any] | None = None) -> ProviderResponse:
        url = f"{self.base_url}/chat/completions"
        body = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if extra_body:
            body.update(extra_body)
        request = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise ProviderError(f"HTTP {exc.code}: {detail}") from exc
        except Exception as exc:
            raise ProviderError(str(exc)) from exc
        content = raw.get("choices", [{}])[0].get("message", {}).get("content", "")
        usage = raw.get("usage", {})
        output_tokens = int(usage.get("completion_tokens") or max(1, len(content) // 2))
        return ProviderResponse(content=content, raw=raw, output_token_estimate=output_tokens)


def build_provider(*, provider_name: str, base_url: str | None, api_key: str | None) -> BaseLLMProvider:
    if provider_name == "fake":
        return FakeLLMProvider()
    if not base_url or not api_key:
        raise ProviderError(f"Provider {provider_name} requires base_url and api_key")
    return OpenAICompatibleProvider(name=provider_name, base_url=base_url, api_key=api_key)


def _extract_file_context(prompt: str) -> dict[str, Any]:
    start_marker = "FILE_CONTEXT_JSON:"
    end_marker = "END_FILE_CONTEXT_JSON"
    if start_marker not in prompt or end_marker not in prompt:
        return {"text": prompt}
    raw = prompt.split(start_marker, 1)[1].split(end_marker, 1)[0].strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"text": prompt}


def _extract_answer_context(prompt: str) -> dict[str, Any]:
    start_marker = "ANSWER_CONTEXT_JSON:"
    end_marker = "END_ANSWER_CONTEXT_JSON"
    if start_marker not in prompt or end_marker not in prompt:
        return {"question": prompt, "retrieved_chunks": []}
    raw = prompt.split(start_marker, 1)[1].split(end_marker, 1)[0].strip()
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {"question": prompt, "retrieved_chunks": []}
    except json.JSONDecodeError:
        return {"question": prompt, "retrieved_chunks": []}


def _fake_answer_generation(payload: dict[str, Any]) -> dict[str, Any]:
    chunks = payload.get("retrieved_chunks") if isinstance(payload.get("retrieved_chunks"), list) else []
    evidence_sufficient = bool(payload.get("evidence_sufficient")) and bool(chunks)
    if not evidence_sufficient:
        return {
            "answer": "当前知识库没有找到充分依据。",
            "citations": [],
            "refused": True,
            "refusal_reason": "insufficient_retrieved_evidence",
            "warnings": [],
        }

    citations = []
    answer_parts = []
    for chunk in chunks[:2]:
        if not isinstance(chunk, dict):
            continue
        chunk_id = str(chunk.get("chunk_id") or "")
        snippet = simple_summary(str(chunk.get("content") or chunk.get("content_snippet") or ""), max_chars=90)
        if not chunk_id or not snippet:
            continue
        answer_parts.append(f"{snippet} [{chunk_id}]")
        citations.append(
            {
                "source_file": str(chunk.get("source_file") or ""),
                "chunk_id": chunk_id,
                "page_no": chunk.get("page_no"),
                "quoted_snippet": snippet,
                "claim_supported": True,
            }
        )
    if not citations:
        return {
            "answer": "当前知识库没有找到充分依据。",
            "citations": [],
            "refused": True,
            "refusal_reason": "missing_citable_evidence",
            "warnings": [],
        }
    return {
        "answer": "根据已检索证据：" + "；".join(answer_parts),
        "citations": citations,
        "refused": False,
        "refusal_reason": "",
        "warnings": [],
    }


def _guess_category(file_name: str, text: str) -> tuple[str, str]:
    haystack = f"{file_name}\n{text}".lower()
    rules = [
        ("质量资料", "质量问题记录", ["质量", "缺陷", "返工", "不良", "检验", "问题", "qa", "qc"]),
        ("工艺资料", "作业指导", ["工艺", "流程", "作业指导", "sop", "procedure", "扭矩"]),
        ("研发项目资料", "研发项目记录", ["研发", "项目", "试制", "实验", "样机"]),
        ("会议纪要", "会议记录", ["会议", "纪要", "参会", "议题"]),
        ("产品资料", "产品说明", ["产品", "规格", "型号", "参数", "说明书"]),
        ("客户资料", "客户需求", ["客户", "合同", "报价", "需求"]),
        ("标准规范", "标准规范", ["标准", "规范", "gb/t", "iso"]),
    ]
    for level1, level2, keywords in rules:
        if any(keyword in haystack for keyword in keywords):
            return level1, level2
    return "其他资料", "未分类"


def _extract_issue_like_items(text: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    if not any(keyword in text for keyword in ["质量", "问题", "原因", "措施", "工艺", "研发", "会议"]):
        return []
    return [
        {
            "item_type": "problem_solution",
            "source_ref": f"{payload.get('file_id', 'unknown')}:page:{payload.get('first_page_no', 1)}",
            "problem": simple_summary(text, max_chars=80),
            "cause": "fake provider inferred candidate; requires review",
            "action": "manual_review",
            "confidence": 0.5,
        }
    ]
