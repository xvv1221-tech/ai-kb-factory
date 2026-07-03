#!/usr/bin/env python3
"""Parse supported source documents into pages, tables, and structures."""

from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.inventory_utils import inventory_files
from kb_harness.io_utils import read_text_with_fallback, write_json, write_jsonl
from kb_harness.log_utils import log_error_record, safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "parse_documents.py"
STAGE_ID = "stage_3_parse"
VISION_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tiff", ".tif"}
DRAWING_HINTS = ("图纸", "drawing", "cad", "blueprint", "工程图")


def main() -> int:
    parser = argparse.ArgumentParser(description="Parse supported documents listed in file_inventory.json.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    output_paths = [
        str(workspace_join(workspace, "parsed/pages")),
        str(workspace_join(workspace, "parsed/tables")),
        str(workspace_join(workspace, "parsed/structures")),
    ]

    try:
        if not workspace.exists():
            raise FileNotFoundError(f"Workspace does not exist: {workspace}")
        files = inventory_files(workspace, supported_only=True)
        parsed, failures = parse_batch(files)
        warnings = []
        if failures:
            warnings.append(f"{len(failures)} files failed to parse and were logged")
        if not files:
            warnings.append("no supported files found in inventory")

        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=[str(workspace_join(workspace, "file_inventory.json"))],
                output_paths=[],
                metrics={
                    "files_seen": len(files),
                    "files_parsed": len(parsed),
                    "files_failed": len(failures),
                    "dry_run": True,
                },
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        for parsed_file in parsed:
            file_id = parsed_file["file_id"]
            write_jsonl(workspace_join(workspace, f"parsed/pages/{file_id}.jsonl"), parsed_file["pages"])
            write_jsonl(workspace_join(workspace, f"parsed/tables/{file_id}.jsonl"), parsed_file["tables"])
            write_json(workspace_join(workspace, f"parsed/structures/{file_id}.json"), parsed_file["structure"])
        for failure in failures:
            log_error_record(workspace, {"tool_name": TOOL_NAME, "stage_id": STAGE_ID, **failure})

        status = "success"
        if warnings:
            status = "success_with_warnings"
        if files and not parsed:
            status = "failed"
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status=status,
            input_paths=[str(workspace_join(workspace, "file_inventory.json"))],
            output_paths=output_paths,
            metrics={
                "files_seen": len(files),
                "files_parsed": len(parsed),
                "files_failed": len(failures),
                "pages_written": sum(len(item["pages"]) for item in parsed),
                "tables_written": sum(len(item["tables"]) for item in parsed),
            },
            warnings=warnings,
            errors=[{"message": "all supported files failed to parse"}] if status == "failed" else [],
            error_code="PARSE_ALL_FILES_FAILED" if status == "failed" else None,
        )
        safe_log_tool_result(workspace, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if status == "failed" else 0
    except Exception as exc:
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="failed",
            input_paths=[str(workspace_join(workspace, "file_inventory.json"))],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="PARSE_DOCUMENTS_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def parse_batch(files: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    parsed: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for item in files:
        try:
            parsed.append(parse_one(item))
        except Exception as exc:
            failures.append(
                {
                    "error_code": "FILE_PARSE_FAILED",
                    "file_id": item.get("file_id"),
                    "source_file": item.get("source_path"),
                    "message": str(exc),
                }
            )
    return parsed, failures


def parse_one(item: dict[str, Any]) -> dict[str, Any]:
    extension = str(item.get("extension", "")).lower()
    path = Path(str(item.get("source_path")))
    if extension in {".txt", ".md"}:
        pages, tables, parser = parse_text_file(path, item)
    elif extension == ".docx":
        pages, tables, parser = parse_docx(path, item)
    elif extension == ".xlsx":
        pages, tables, parser = parse_xlsx(path, item)
    elif extension == ".pdf":
        pages, tables, parser = parse_pdf(path, item)
    elif extension == ".pptx":
        pages, tables, parser = parse_pptx(path, item)
    elif extension in VISION_EXTENSIONS:
        pages, tables, parser = parse_image_placeholder(path, item)
    else:
        raise ValueError(f"unsupported extension: {extension}")
    quality = assess_parse_quality(item, pages)
    for page in pages:
        page["requires_vision"] = quality["requires_vision"]
        page["vision_reason"] = quality["vision_reason"]
        page["parse_quality_score"] = quality["parse_quality_score"]
    structure = {
        "file_id": item.get("file_id"),
        "source_file": item.get("source_path"),
        "relative_path": item.get("relative_path"),
        "parser": parser,
        "parse_status": "parsed",
        "pages_count": len(pages),
        "tables_count": len(tables),
        "requires_vision": quality["requires_vision"],
        "vision_reason": quality["vision_reason"],
        "parse_quality_score": quality["parse_quality_score"],
        "parsed_at": utc_now(),
    }
    if quality["requires_vision"]:
        structure["parse_status"] = "requires_vision"
    return {"file_id": item["file_id"], "pages": pages, "tables": tables, "structure": structure}


def base_record(item: dict[str, Any], *, parser: str, parse_status: str = "parsed") -> dict[str, Any]:
    return {
        "file_id": item.get("file_id"),
        "source_file": item.get("source_path"),
        "relative_path": item.get("relative_path"),
        "parser": parser,
        "parse_status": parse_status,
    }


def parse_text_file(path: Path, item: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    text, encoding = read_text_with_fallback(path)
    record = {
        **base_record(item, parser=f"text:{encoding}"),
        "page_no": 1,
        "text": text,
    }
    return [record], [], f"text:{encoding}"


def parse_docx(path: Path, item: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    try:
        from docx import Document  # type: ignore

        doc = Document(str(path))
        paragraphs = [paragraph.text for paragraph in doc.paragraphs if paragraph.text.strip()]
        tables = []
        for table_index, table in enumerate(doc.tables, start=1):
            rows = [[cell.text for cell in row.cells] for row in table.rows]
            tables.append({**base_record(item, parser="python-docx"), "table_index": table_index, "rows": rows})
        text = "\n".join(paragraphs)
        return [{**base_record(item, parser="python-docx"), "page_no": 1, "text": text}], tables, "python-docx"
    except Exception:
        text = extract_docx_text_with_zip(path)
        return [{**base_record(item, parser="docx-zip-fallback"), "page_no": 1, "text": text}], [], "docx-zip-fallback"


def parse_xlsx(path: Path, item: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    try:
        import openpyxl  # type: ignore
    except Exception as exc:
        raise RuntimeError("openpyxl is required to parse xlsx files") from exc
    workbook = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    pages: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    for sheet in workbook.worksheets:
        rows = []
        text_lines = []
        for row in sheet.iter_rows(values_only=True):
            values = ["" if value is None else str(value) for value in row]
            if any(values):
                rows.append(values)
                text_lines.append(" | ".join(values))
        pages.append({**base_record(item, parser="openpyxl"), "sheet_name": sheet.title, "page_no": sheet.title, "text": "\n".join(text_lines)})
        tables.append({**base_record(item, parser="openpyxl"), "sheet_name": sheet.title, "rows": rows})
    workbook.close()
    return pages, tables, "openpyxl"


def parse_pdf(path: Path, item: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    try:
        import fitz  # type: ignore
    except Exception as exc:
        raise RuntimeError("PyMuPDF is required to parse pdf files") from exc
    pages: list[dict[str, Any]] = []
    with fitz.open(str(path)) as document:
        for index, page in enumerate(document, start=1):
            pages.append({**base_record(item, parser="pymupdf"), "page_no": index, "text": page.get_text("text")})
    return pages, [], "pymupdf"


def parse_pptx(path: Path, item: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    try:
        from pptx import Presentation  # type: ignore

        prs = Presentation(str(path))
        pages = []
        for index, slide in enumerate(prs.slides, start=1):
            texts = []
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text:
                    texts.append(shape.text)
            pages.append({**base_record(item, parser="python-pptx"), "page_no": index, "text": "\n".join(texts)})
        return pages, [], "python-pptx"
    except Exception:
        text = extract_pptx_text_with_zip(path)
        return [{**base_record(item, parser="pptx-zip-fallback"), "page_no": 1, "text": text}], [], "pptx-zip-fallback"


def parse_image_placeholder(path: Path, item: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    record = {
        **base_record(item, parser="vision-placeholder", parse_status="requires_vision"),
        "page_no": 1,
        "text": "",
        "image_path": str(path),
    }
    return [record], [], "vision-placeholder"


def assess_parse_quality(item: dict[str, Any], pages: list[dict[str, Any]]) -> dict[str, Any]:
    extension = str(item.get("extension", "")).lower()
    file_name = str(item.get("file_name") or item.get("relative_path") or "").lower()
    text = "\n".join(str(page.get("text", "")) for page in pages).strip()
    reasons: list[str] = []
    if extension in VISION_EXTENSIONS:
        reasons.append("image file requires vision/OCR review")
    if any(hint in file_name for hint in DRAWING_HINTS):
        reasons.append("filename suggests drawing or blueprint")
    if extension == ".pdf" and len(text) < 30:
        reasons.append("PDF parsed text is empty or too short; possible scanned document")
    if not text and extension not in VISION_EXTENSIONS:
        reasons.append("OCR is not enabled and parsed text is empty")
    score = min(1.0, round(0.5 + len(text) / 600, 4)) if text else 0.0
    if score < 0.2 and extension in {".pdf", ".pptx"}:
        reasons.append("parse quality score below threshold")
    # Preserve text files and Office tables with short but valid content.
    requires_vision = bool(reasons)
    return {
        "requires_vision": requires_vision,
        "vision_reason": "; ".join(dict.fromkeys(reasons)),
        "parse_quality_score": score,
    }


def extract_docx_text_with_zip(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml")
    return extract_text_from_xml(xml)


def extract_pptx_text_with_zip(path: Path) -> str:
    texts: list[str] = []
    with zipfile.ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            if name.startswith("ppt/slides/slide") and name.endswith(".xml"):
                texts.append(extract_text_from_xml(archive.read(name)))
    return "\n\n".join(texts)


def extract_text_from_xml(xml_bytes: bytes) -> str:
    root = ElementTree.fromstring(xml_bytes)
    texts = []
    for node in root.iter():
        if node.tag.endswith("}t") and node.text:
            texts.append(node.text)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(texts)).strip()


if __name__ == "__main__":
    raise SystemExit(main())
