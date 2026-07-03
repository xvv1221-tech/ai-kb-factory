#!/usr/bin/env python3
"""Generate rule-based retrieval eval question candidates for human review."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.io_utils import read_jsonl, write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "generate_eval_question_candidates.py"
STAGE_ID = "stage_8_retrieval_eval"

STOP_TERMS = {
    "的",
    "和",
    "及",
    "与",
    "在",
    "为",
    "是",
    "需要",
    "进行",
    "包括",
    "相关",
    "资料",
    "文件",
    "项目",
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate retrieval eval question candidates without LLM calls.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--output", default="evals/golden_question_candidates.jsonl")
    parser.add_argument("--max-candidates", type=int, default=30)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    output_path = workspace_join(workspace, args.output)
    try:
        metadata = read_jsonl(workspace_join(workspace, "metadata/file_metadata.jsonl"))
        chunks = read_jsonl(workspace_join(workspace, "chunks/chunks.jsonl"))
        wiki_path = workspace_join(workspace, "wiki/index.md")
        wiki_text = wiki_path.read_text(encoding="utf-8") if wiki_path.exists() else ""
        candidates = generate_candidates(metadata=metadata, chunks=chunks, wiki_text=wiki_text, limit=args.max_candidates)
        warnings = []
        if not candidates:
            warnings.append("no candidates generated")
        if not metadata:
            warnings.append("metadata/file_metadata.jsonl is empty; candidates generated from chunks only")

        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=[
                    str(workspace_join(workspace, "metadata/file_metadata.jsonl")),
                    str(workspace_join(workspace, "chunks/chunks.jsonl")),
                    str(wiki_path),
                ],
                output_paths=[],
                metrics={"candidates": len(candidates), "dry_run": True},
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        write_jsonl(output_path, candidates)
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[
                str(workspace_join(workspace, "metadata/file_metadata.jsonl")),
                str(workspace_join(workspace, "chunks/chunks.jsonl")),
                str(wiki_path),
            ],
            output_paths=[str(output_path)],
            metrics={"candidates": len(candidates)},
            warnings=warnings,
        )
        safe_log_tool_result(workspace, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="failed",
            input_paths=[str(workspace)],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="GENERATE_EVAL_CANDIDATES_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def generate_candidates(
    *,
    metadata: list[dict[str, Any]],
    chunks: list[dict[str, Any]],
    wiki_text: str,
    limit: int,
) -> list[dict[str, Any]]:
    chunks_by_file: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for chunk in chunks:
        chunks_by_file[str(chunk.get("file_id") or "unknown")].append(chunk)

    metadata_by_file = {str(item.get("file_id")): item for item in metadata if item.get("file_id")}
    candidates = []
    for file_id, file_chunks in sorted(chunks_by_file.items()):
        text = "\n".join(chunk_text(chunk) for chunk in file_chunks)
        terms = top_terms(text, limit=6)
        tags = top_tags(file_chunks, metadata_by_file.get(file_id), limit=5)
        category = file_chunks[0].get("category") or metadata_by_file.get(file_id, {}).get("category_level1") or "资料"
        if len(terms) < 2 and len(tags) < 2:
            continue
        focus_terms = (tags + terms)[:4]
        question_type = infer_question_type(category, focus_terms)
        candidates.append(
            {
                "candidate_id": f"gqc_{len(candidates) + 1:03d}",
                "status": "pending_human_review",
                "question": render_question(question_type, focus_terms, category),
                "question_type": question_type,
                "candidate_source_files": [file_id],
                "expected_terms": focus_terms[:5],
                "expected_answer_hint": f"Candidate based on category={category} and top terms/tags.",
                "difficulty": "medium" if question_type in {"cross_doc_summary", "comparison"} else "easy",
                "must_retrieve": True,
                "evidence_chunk_ids": [str(chunk.get("chunk_id")) for chunk in file_chunks[:3] if chunk.get("chunk_id")],
                "generation_method": "rule_based_terms_tags",
            }
        )
        if len(candidates) >= limit:
            break

    if wiki_text and len(candidates) < limit:
        terms = top_terms(wiki_text, limit=6)
        if terms:
            candidates.append(
                {
                    "candidate_id": f"gqc_{len(candidates) + 1:03d}",
                    "status": "pending_human_review",
                    "question": f"知识库导航中哪些资料与 {'、'.join(terms[:3])} 相关？",
                    "question_type": "cross_doc_summary",
                    "candidate_source_files": [],
                    "expected_terms": terms[:5],
                    "expected_answer_hint": "Candidate based on wiki/index.md terms.",
                    "difficulty": "medium",
                    "must_retrieve": True,
                    "evidence_chunk_ids": [],
                    "generation_method": "rule_based_wiki_terms",
                }
            )
    return candidates[:limit]


def render_question(question_type: str, terms: list[str], category: Any) -> str:
    primary = "、".join(terms[:3]) if terms else str(category)
    if question_type == "entity_lookup":
        return f"哪些资料提到了 {primary}？"
    if question_type == "exact_lookup":
        return f"与 {primary} 相关的工具或平台能力是什么？"
    if question_type == "cause_trace":
        return f"{primary} 相关资料说明了哪些原因、过程或措施？"
    if question_type == "cross_doc_summary":
        return f"哪些资料共同涉及 {primary}？"
    return f"查找与 {primary} 相关的资料。"


def infer_question_type(category: Any, terms: list[str]) -> str:
    text = " ".join([str(category), *terms]).lower()
    if any(term in text for term in ["agent", "bot", "work", "工具", "平台", "slack", "discord"]):
        return "exact_lookup"
    if any(term in text for term in ["标准", "政策", "iso", "gb"]):
        return "document_lookup"
    if any(term in text for term in ["原因", "措施", "问题"]):
        return "cause_trace"
    if any(term in text for term in ["企业", "浙江", "项目"]):
        return "entity_lookup"
    return "document_lookup"


def top_tags(chunks: list[dict[str, Any]], metadata: dict[str, Any] | None, *, limit: int) -> list[str]:
    counter: Counter[str] = Counter()
    if metadata:
        counter.update(normalize_list(metadata.get("tags")))
        counter.update(normalize_list(metadata.get("entities")))
    for chunk in chunks:
        counter.update(normalize_list(chunk.get("tags")))
    return [term for term, _count in counter.most_common(limit)]


def top_terms(text: str, *, limit: int) -> list[str]:
    counter = Counter(token for token in tokenize(text) if token not in STOP_TERMS and len(token) >= 2)
    return [term for term, _count in counter.most_common(limit)]


def normalize_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    return [str(value).strip()]


def chunk_text(chunk: dict[str, Any]) -> str:
    return str(chunk.get("chunk_text") or chunk.get("text") or "")


def tokenize(text: str) -> list[str]:
    return [token for token in re.findall(r"[A-Za-z0-9_\u4e00-\u9fff]{2,}", text)]


if __name__ == "__main__":
    raise SystemExit(main())
