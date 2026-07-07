#!/usr/bin/env python3
"""Build contextual chunks from parsed pages."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.inventory_utils import inventory_by_file_id
from kb_harness.io_utils import read_jsonl, write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.text_utils import split_text
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "build_contextual_chunks.py"
STAGE_ID = "stage_7_chunk"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 500-character contextual chunks with 50-character overlap.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--chunk-size", type=int, default=800)
    parser.add_argument("--overlap", type=int, default=200)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    output_path = workspace_join(workspace, "chunks/chunks.jsonl")
    try:
        if not workspace.exists():
            raise FileNotFoundError(f"Workspace does not exist: {workspace}")
        chunks = build_chunks(workspace, chunk_size=args.chunk_size, overlap=args.overlap)
        warnings = []
        if not chunks:
            warnings.append("no chunks generated from parsed pages")

        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=[str(workspace_join(workspace, "parsed/pages"))],
                output_paths=[],
                metrics={"chunks": len(chunks), "dry_run": True},
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        write_jsonl(output_path, chunks)
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[str(workspace_join(workspace, "parsed/pages")), str(workspace_join(workspace, "metadata/file_metadata.jsonl"))],
            output_paths=[str(output_path)],
            metrics={"chunks": len(chunks), "chunk_size": args.chunk_size, "overlap": args.overlap},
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
            input_paths=[str(workspace_join(workspace, "parsed/pages"))],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="BUILD_CHUNKS_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def build_chunks(workspace: Path, *, chunk_size: int, overlap: int) -> list[dict[str, Any]]:
    metadata_by_file = {item.get("file_id"): item for item in read_jsonl(workspace_join(workspace, "metadata/file_metadata.jsonl"))}
    inventory = inventory_by_file_id(workspace)
    chunks: list[dict[str, Any]] = []
    for page_file in sorted(workspace_join(workspace, "parsed/pages").glob("*.jsonl")):
        for page in read_jsonl(page_file):
            text = str(page.get("text", ""))
            if not text.strip():
                continue
            file_id = str(page.get("file_id"))
            metadata = metadata_by_file.get(file_id, {})
            inventory_item = inventory.get(file_id, {})
            category = metadata.get("category") or "unknown"
            tags = metadata.get("tags") if isinstance(metadata.get("tags"), list) else []
            source_file = page.get("source_file") or inventory_item.get("source_path")
            page_no = page.get("page_no", page.get("sheet_name", 1))
            for index, part in enumerate(split_text(text, chunk_size=chunk_size, overlap=overlap), start=1):
                context_header = f"{category} | {inventory_item.get('relative_path') or Path(str(source_file)).name} | page {page_no}"
                chunk_text = str(part["text"])
                # Inject enriched metadata tags for searchability
                entities = metadata.get("entities", [])
                relations = metadata.get("relations", [])
                facts = metadata.get("facts", [])
                enrichment_parts = []
                _re = __import__('re')
                
                # 1. Entity type tags + patent tags
                patent_tags = []
                if isinstance(entities, list):
                    entity_lines = []
                    for ent in entities:
                        if isinstance(ent, dict):
                            ename = ent.get("name", "").strip()
                            etype = ent.get("type", "unknown").strip()
                            if ename and etype != "unknown":
                                entity_lines.append(f"[{etype}] {ename}")
                            if etype == "ENT_PATENT":
                                patent_tags.append(f"[PATENT]{ename}")
                    if entity_lines:
                        enrichment_parts.append("[ENTITIES]\n" + "\n".join(entity_lines[:10]))
                    if patent_tags:
                        enrichment_parts.append("[PATENTS]\n" + "\n".join(patent_tags[:5]))
                
                # 2. Relation tags
                if isinstance(relations, list):
                    rel_lines = []
                    for rel in relations:
                        if isinstance(rel, dict):
                            pred = rel.get("predicate", "")
                            subj = rel.get("subject", "")
                            obj = rel.get("object", "")
                            if pred and subj and obj:
                                rel_lines.append(f"[{pred}] {subj} → {obj}")
                    if rel_lines:
                        enrichment_parts.append("[RELATIONS]\n" + "\n".join(rel_lines[:8]))
                
                # 3. Fact snippets
                if isinstance(facts, list):
                    fact_lines = []
                    for fact in facts[:5]:
                        if isinstance(fact, dict):
                            stmt = fact.get("statement", fact.get("fact", ""))
                            if stmt and len(str(stmt)) > 10:
                                fact_lines.append(f"[FACT] {str(stmt)[:200]}")
                    if fact_lines:
                        enrichment_parts.append("[FACTS]\n" + "\n".join(fact_lines[:5]))
                
                # 4. Production capacity stats
                stat_matches = __import__('re').findall(r'(\d+)\s*(条|台套|台|个)', chunk_text)
                if stat_matches:
                    stat_tags = []
                    for m in stat_matches:
                        stat_tags.append(f"STAT-{m[0]}{m[1]}")
                    if stat_tags:
                        enrichment_parts.append("[STATS]\n" + "\n".join(stat_tags[:5]))
                
                # 5. Time tags (extract from text)
                time_matches = __import__('re').findall(r'(\d{4})[年\-](\d{1,2})?[月\-]?(\d{1,2})?日?', chunk_text)
                if time_matches:
                    time_tags = []
                    for m in time_matches[:3]:
                        y, mo, d = m[0], m[1] or "01", m[2] or "01"
                        time_tags.append(f"TIMETAG_{y}")
                    if time_tags:
                        enrichment_parts.append("[TIME]\n" + "\n".join(time_tags))
                
                # Category tag (Wiki navigation)
                if category and category != "unknown":
                    enrichment_parts.insert(0, f"[CATEGORY:{category}] {category}")
                
                # 6. Normalized value tags
                val_matches = __import__('re').findall(r'(≥|≤|>=|<=|>|<)?\s*(\d+(?:\.\d+)?)\s*(万|千|百)?\s*(MPa|kN|mm|N·m|N|°|℃|%|h|台套|台|条|次|个|亿|元|年|公里|万公里)?', chunk_text)
                if val_matches:
                    val_tags = []
                    for m in val_matches[:8]:
                        cond, num, mag, unit = m[0], m[1], m[2] or "", m[3] or ""
                        if not unit:
                            continue
                        val_tags.append(f"VAL_{unit}_{cond}{num}{mag}{unit}")
                    if val_tags:
                        enrichment_parts.append("[VALUES]\n" + "\n".join(val_tags[:6]))
                
                # 7. Compound fact tags for high-value patterns
                compound_tags = []
                compound_patterns = [
                    (r'\d+\s*家\s*主机厂', '主机厂数量'),
                    (r'\d+\s*万台套', '年产能'),
                    (r'\d+\s*亿\s*元', '投资额'),
                    (r'\d+\s*年.*?\d+\s*万公里', '质保期'),
                    (r'全球\s*第[一二三\d]', '全球排名'),
                ]
                for pat, label in compound_patterns:
                    m = __import__('re').search(pat, chunk_text)
                    if m:
                        surf = m.group(0).replace(' ', '').replace('\n', '')[:30]
                        compound_tags.append(f"COMPOUND_{surf}")
                        compound_tags.append(f"[FACT:{label}] {surf}")
                if compound_tags:
                    enrichment_parts.append("[COMPOUND]\n" + "\n".join(list(set(compound_tags))[:3]))
                
                # 8. Cross-group links
                xgroup_tags = []
                group_name = str(inventory_item.get("relative_path","")).split("/")[0] if inventory_item.get("relative_path") else ""
                if group_name:
                    # Inject group name as searchable tag
                    xgroup_tags.append(f"[XGROUP] {group_name}")
                if xgroup_tags:
                    enrichment_parts.append("[XGROUP]\n" + "\n".join(xgroup_tags[:3]))
                
                # 8. Customer relationship tags
                customer_tags = []
                for ent in entities:
                    if isinstance(ent, dict) and ent.get("type") in ("ENT_COMPANY",):
                        ename = ent.get("name", "")
                        if ename and any(kw in chunk_text for kw in ["吉利","蔚来","大众","一汽","上汽","广汽","比亚迪","奇瑞","小鹏","理想","零跑"]):
                            for kw in ["吉利","蔚来","大众","一汽","上汽","广汽","比亚迪","奇瑞","小鹏","理想","零跑"]:
                                if kw in chunk_text and kw != ename[:2]:
                                    customer_tags.append(f"[CUSTOMER] {ename} → 配套 {kw}")
                if customer_tags:
                    enrichment_parts.append("[CUSTOMERS]\n" + "\n".join(list(set(customer_tags))[:5]))
                
                if enrichment_parts:
                    chunk_text = chunk_text + "\n\n" + "\n\n".join(enrichment_parts)
                source_ref = f"{file_id}:page:{page_no}:chunk:{index}"
                chunks.append(
                    {
                        "chunk_id": stable_chunk_id(file_id, page_no, index, chunk_text),
                        "file_id": file_id,
                        "source_file": source_file,
                        "source_ref": source_ref,
                        "page_no": page_no,
                        "category": category,
                        "tags": tags,
                        "context_header": context_header,
                        "text": f"{context_header}\n{chunk_text}",
                        "chunk_text": chunk_text,
                        "char_start": part["char_start"],
                        "char_end": part["char_end"],
                        "created_at": utc_now(),
                    }
                )
    return chunks


def stable_chunk_id(file_id: str, page_no: Any, index: int, text: str) -> str:
    digest = hashlib.sha256(f"{file_id}|{page_no}|{index}|{text[:80]}".encode("utf-8")).hexdigest()[:16]
    return f"chunk_{digest}"


if __name__ == "__main__":
    raise SystemExit(main())
