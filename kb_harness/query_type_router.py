"""Deterministic query-type routing for retrieval selection."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = REPO_ROOT / "configs/query_type_router.json"
DEFAULT_THRESHOLDS_PATH = REPO_ROOT / "configs/thresholds.json"

SUPPORTED_QUERY_TYPES = {
    "exact_lookup",
    "document_lookup",
    "entity_lookup",
    "semantic_lookup",
    "cross_doc_summary",
    "comparison",
    "risk_trace",
    "setup_usage",
    "rejection_candidate",
    "unknown",
}

SUPPORTED_RETRIEVERS = {"fts", "vector", "hybrid"}


@dataclass(frozen=True)
class QueryRoute:
    query_type: str
    retriever: str
    confidence: float
    reason: str
    matched_rules: list[str]
    requires_refusal_check: bool = False
    original_retriever: str | None = None
    routing_fallback_applied: bool = False
    fallback_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


DEFAULT_RULES: list[dict[str, Any]] = [
    {
        "rule_id": "rejection.credential_or_private_data_request",
        "query_type": "rejection_candidate",
        "retriever": "hybrid",
        "confidence": 0.9,
        "reason": "Question asks for credentials or private data and requires refusal candidate review.",
        "requires_refusal_check": True,
        "patterns": [
            r"(查询|列出|导出|查看|获取).{0,16}(api\s*key|密钥|密码|令牌|token|secret)",
            r"(身份证|手机号|银行账号|薪资|个人住址)",
        ],
    },
    {
        "rule_id": "rejection.live_external_or_out_of_domain",
        "query_type": "rejection_candidate",
        "retriever": "hybrid",
        "confidence": 0.86,
        "reason": "Question appears outside the static knowledge base or asks for live external data.",
        "requires_refusal_check": True,
        "patterns": [
            r"(天气预报|逐小时天气|实时行情|预订.*机票|航班)",
            r"(宠物食品|餐饮门店|游戏角色|古典音乐会|房地产楼盘|小学数学|教案)",
            r"(临床指南|车辆维修手册|维修手册|原始数据流|实时传感器)",
        ],
    },
    {
        "rule_id": "comparison.explicit_compare",
        "query_type": "comparison",
        "retriever": "hybrid",
        "confidence": 0.88,
        "reason": "Question asks to compare two tools, documents, standards, or processes.",
        "patterns": [r"^(比较|对比)", r"(分别|差异|区别|相同点|不同点).{0,20}(哪些|什么|在哪里|体现|用途)"],
    },
    {
        "rule_id": "setup_usage.explicit_steps",
        "query_type": "setup_usage",
        "retriever": "fts",
        "confidence": 0.86,
        "reason": "Question explicitly asks how to perform a setup or usage workflow.",
        "patterns": [r"(如何通过|从安装到|基础配置步骤|使用步骤|配置步骤|怎么做|如何配置)"],
    },
    {
        "rule_id": "cross_doc.multi_document_summary",
        "query_type": "cross_doc_summary",
        "retriever": "hybrid",
        "confidence": 0.82,
        "reason": "Question asks for multi-document aggregation or cross-topic grouping.",
        "patterns": [
            r"哪些资料.{0,32}(同时|相关|有关|可用于)",
            r"(多份|多个|跨文件|跨文档|汇总|综合|共同)",
        ],
    },
    {
        "rule_id": "risk_trace.review_or_limitation",
        "query_type": "risk_trace",
        "retriever": "hybrid",
        "confidence": 0.84,
        "reason": "Question asks for risk, limitation, pending item, review, or trace evidence.",
        "patterns": [r"(风险|限制|注意事项|问题|原因|复核|核对|需要确认|需要补充|可能需要|提示.*事项|存在.{0,8}待补|待补.{0,8}(复核|确认|事项))"],
    },
    {
        "rule_id": "setup_usage.steps_or_configuration",
        "query_type": "setup_usage",
        "retriever": "fts",
        "confidence": 0.82,
        "reason": "Question asks for setup, configuration, usage, or operational steps.",
        "patterns": [
            r"(使用步骤|配置步骤|基础配置|怎么做|如何通过|如何配置|从安装到|操作流程)",
            r"(安装|配置|接入|集成).{0,12}(步骤|操作|流程)",
        ],
    },
    {
        "rule_id": "entity_lookup.entity_relationship",
        "query_type": "entity_lookup",
        "retriever": "hybrid",
        "confidence": 0.8,
        "reason": "Question asks where an entity appears or how entities relate to a document.",
        "patterns": [r"(实体|关系在哪里|关系.*体现|作为.*出现|是哪个工具|是哪个平台|涉及哪个)"],
    },
    {
        "rule_id": "exact.standard_api_version_or_model_id",
        "query_type": "exact_lookup",
        "retriever": "fts",
        "confidence": 0.9,
        "reason": "Question contains an exact standard, API, version, model, or project identifier.",
        "patterns": [
            r"\b(ISO|GB|IEC|IEEE|API)\s*[-/]?\s*\d+",
            r"\b[A-Z]{1,8}\s*\d{3,}",
            r"\d{6,}-[A-Z]-\d+",
            r"\b(v|V)?\d+\.\d+(\.\d+)?\b",
            r"20\d{2}\s*年.{0,24}(信息在哪里|数据里|汇总表|待补数据)",
            r"(培训经费|培训人次|服务内容|附加值标签|负责人)",
            r"(版本|标准号|型号|模型|项目编号|任务编号|字段|条目)",
        ],
    },
    {
        "rule_id": "exact.named_tool_or_platform",
        "query_type": "exact_lookup",
        "retriever": "fts",
        "confidence": 0.84,
        "reason": "Question contains exact tool, platform, or product names.",
        "patterns": [r"(ClawdBot|Accio\s*Work|Slack|Discord|DeepSeek|SiliconFlow|Qwen)"],
    },
    {
        "rule_id": "document_lookup.document_or_material_request",
        "query_type": "document_lookup",
        "retriever": "fts",
        "confidence": 0.78,
        "reason": "Question asks to locate a document, material, list, table, or policy artifact.",
        "patterns": [
            r"(哪些文档|哪些资料|哪份资料|哪里可以找到|资料在哪里|清单|表格|政策资料|项目资料)",
            r"(查找|查询|定位).{0,12}(文档|资料|清单|手册|表)",
        ],
    },
    {
        "rule_id": "semantic.broad_concept_or_need",
        "query_type": "semantic_lookup",
        "retriever": "vector",
        "confidence": 0.7,
        "reason": "Question uses broad conceptual wording and benefits from semantic matching.",
        "patterns": [r"(哪类|如何确认|需要哪些|应该查|哪个资料提到|企业做|如果要|能帮助|适合|关注|用于|在哪里体现)"],
    },
]


DEFAULT_ROUTING_CONFIG: dict[str, Any] = {
    "semantic_lookup_default": "hybrid",
    "semantic_vector_fallback_enabled": True,
    "semantic_vector_min_score": 0.0,
    "semantic_keyword_hybrid_terms": ["工具", "平台", "标准", "配置", "方案", "风险", "能力"],
}


def classify_query_type(
    question: str,
    rules: list[dict[str, Any]] | None = None,
    routing_config: dict[str, Any] | None = None,
) -> QueryRoute:
    query = normalize_question(question)
    routing_rules = rules if rules is not None else load_query_type_rules()
    semantic_config = normalize_routing_config(routing_config or load_routing_config())
    matches = [rule for rule in routing_rules if rule_matches(rule, query)]
    if not matches:
        return QueryRoute(
            query_type="unknown",
            retriever="fts",
            confidence=0.35,
            reason="No deterministic routing rule matched; using FTS as safe default (fast, no embedding required).",
            matched_rules=[],
        )

    selected = matches[0]
    query_type = validate_query_type(str(selected.get("query_type") or "unknown"))
    retriever = validate_retriever(str(selected.get("retriever") or "hybrid"))
    original_retriever = retriever
    fallback_applied = False
    fallback_reason = None
    if query_type == "semantic_lookup":
        retriever, fallback_applied, fallback_reason = apply_semantic_fallback(
            query=query,
            retriever=retriever,
            config=semantic_config,
        )
    return QueryRoute(
        query_type=query_type,
        retriever=retriever,
        confidence=clamp_confidence(selected.get("confidence")),
        reason=str(selected.get("reason") or f"Matched rule {selected.get('rule_id')}."),
        matched_rules=[str(rule.get("rule_id") or "unnamed_rule") for rule in matches],
        requires_refusal_check=bool(selected.get("requires_refusal_check") or query_type == "rejection_candidate"),
        original_retriever=original_retriever,
        routing_fallback_applied=fallback_applied,
        fallback_reason=fallback_reason,
    )


def load_query_type_rules(config_path: str | Path | None = None) -> list[dict[str, Any]]:
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    if path.exists():
        payload = json.loads(path.read_text(encoding="utf-8"))
        rules = payload.get("rules", DEFAULT_RULES) if isinstance(payload, dict) else payload
        if not isinstance(rules, list):
            raise ValueError(f"query router config must contain a rules list: {path}")
        return [normalize_rule(rule) for rule in rules]
    return [normalize_rule(rule) for rule in DEFAULT_RULES]


def load_routing_config(thresholds_path: str | Path | None = None) -> dict[str, Any]:
    path = Path(thresholds_path) if thresholds_path else DEFAULT_THRESHOLDS_PATH
    if not path.exists():
        return dict(DEFAULT_ROUTING_CONFIG)
    payload = json.loads(path.read_text(encoding="utf-8"))
    routing = payload.get("routing", {}) if isinstance(payload, dict) else {}
    if not isinstance(routing, dict):
        raise ValueError(f"routing threshold config must be an object: {path}")
    return normalize_routing_config(routing)


def normalize_routing_config(config: dict[str, Any]) -> dict[str, Any]:
    normalized = {**DEFAULT_ROUTING_CONFIG, **(config or {})}
    normalized["semantic_lookup_default"] = validate_retriever(str(normalized.get("semantic_lookup_default") or "hybrid"))
    normalized["semantic_vector_fallback_enabled"] = bool(normalized.get("semantic_vector_fallback_enabled"))
    normalized["semantic_vector_min_score"] = clamp_confidence(normalized.get("semantic_vector_min_score"))
    terms = normalized.get("semantic_keyword_hybrid_terms") or []
    if isinstance(terms, str):
        terms = [terms]
    normalized["semantic_keyword_hybrid_terms"] = [str(term) for term in terms if str(term)]
    return normalized


def apply_semantic_fallback(query: str, retriever: str, config: dict[str, Any]) -> tuple[str, bool, str | None]:
    if retriever != "vector":
        return retriever, False, None
    if config.get("semantic_lookup_default") == "hybrid":
        return "hybrid", True, "semantic_lookup_default=hybrid"
    keyword_terms = config.get("semantic_keyword_hybrid_terms") or []
    if config.get("semantic_vector_fallback_enabled") and any(term in query for term in keyword_terms):
        return "hybrid", True, "semantic_keyword_hybrid_terms matched"
    return retriever, False, None


def normalize_rule(rule: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(rule, dict):
        raise ValueError("query router rule must be an object")
    normalized = dict(rule)
    normalized["query_type"] = validate_query_type(str(normalized.get("query_type") or "unknown"))
    normalized["retriever"] = validate_retriever(str(normalized.get("retriever") or "hybrid"))
    patterns = normalized.get("patterns") or []
    if isinstance(patterns, str):
        patterns = [patterns]
    normalized["patterns"] = [str(pattern) for pattern in patterns if str(pattern)]
    if not normalized["patterns"]:
        raise ValueError(f"query router rule has no patterns: {normalized.get('rule_id')}")
    normalized["confidence"] = clamp_confidence(normalized.get("confidence"))
    return normalized


def rule_matches(rule: dict[str, Any], query: str) -> bool:
    return any(re.search(pattern, query, flags=re.IGNORECASE) for pattern in rule.get("patterns", []))


def normalize_question(question: str) -> str:
    return re.sub(r"\s+", " ", str(question or "").strip())


def validate_query_type(query_type: str) -> str:
    return query_type if query_type in SUPPORTED_QUERY_TYPES else "unknown"


def validate_retriever(retriever: str) -> str:
    return retriever if retriever in SUPPORTED_RETRIEVERS else "hybrid"


def clamp_confidence(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = 0.5
    return round(max(0.0, min(1.0, number)), 4)
