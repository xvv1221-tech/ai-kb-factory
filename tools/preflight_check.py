#!/usr/bin/env python3
"""Pre-flight check: verify environment before building a knowledge base."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

CHECKS = []

def check(name: str):
    """Decorator to register a check function."""
    def decorator(fn):
        CHECKS.append((name, fn))
        return fn
    return decorator


@check("Python version")
def check_python():
    v = sys.version_info
    if v.major < 3 or (v.major == 3 and v.minor < 11):
        return False, f"Python 3.11+ required, got {v.major}.{v.minor}"
    return True, f"Python {v.major}.{v.minor}.{v.micro}"


@check("PyMuPDF (PDF parsing)")
def check_pymupdf():
    try:
        import fitz
        return True, f"PyMuPDF {fitz.version[0]}"
    except ImportError:
        return False, "PyMuPDF not installed. Run: pip install pymupdf>=1.24"


@check("python-docx")
def check_docx():
    try:
        import docx
        return True, "OK"
    except ImportError:
        return False, "python-docx not installed. Run: pip install python-docx>=1.1"


@check("openpyxl (Excel)")
def check_openpyxl():
    try:
        import openpyxl
        return True, "OK"
    except ImportError:
        return False, "openpyxl not installed. Run: pip install openpyxl>=3.1"


@check("LLM config")
def check_llm_config():
    cfg_path = REPO_ROOT / "configs" / "llm_config.json"
    if not cfg_path.exists():
        return False, f"Missing: {cfg_path}"
    try:
        cfg = json.loads(cfg_path.read_text())
        provider = cfg.get("defaults", {}).get("provider", "unknown")
        api_key_env = cfg.get("providers", {}).get(provider, {}).get("api_key_env", "")
        has_key = bool(os.environ.get(api_key_env))
        return has_key, f"provider={provider}, key={'set' if has_key else 'MISSING'} (env: {api_key_env})"
    except Exception as e:
        return False, f"Invalid JSON: {e}"


@check("Embedding config")
def check_embedding_config():
    cfg_path = REPO_ROOT / "configs" / "embedding_config.json"
    if not cfg_path.exists():
        return False, f"Missing: {cfg_path}"
    try:
        cfg = json.loads(cfg_path.read_text())
        provider = cfg.get("defaults", {}).get("provider", "unknown")
        model = cfg.get("defaults", {}).get("model", "unknown")
        api_key_env = cfg.get("providers", {}).get(provider, {}).get("api_key_env", "")
        has_key = bool(os.environ.get(api_key_env))
        # Also check workspace .env
        ws_env = os.environ.get(api_key_env)
        return bool(ws_env), f"provider={provider}, model={model}, key={'set' if has_key else 'MISSING'}"
    except Exception as e:
        return False, f"Invalid JSON: {e}"


@check("Source directory")
def check_source(args_source: str | None = None):
    """Check if source path is provided and exists."""
    source = args_source
    if not source:
        return None, "No --source-path provided (skip)"
    p = Path(source)
    if not p.exists():
        return False, f"Not found: {source}"
    # Count files
    count = sum(1 for _ in p.rglob("*") if _.is_file())
    return True, f"Exists, ~{count} files"


@check("Disk space")
def check_disk():
    import shutil
    usage = shutil.disk_usage(REPO_ROOT)
    free_gb = usage.free / (1024**3)
    if free_gb < 5:
        return False, f"Only {free_gb:.1f} GB free (need 5+ GB for large builds)"
    return True, f"{free_gb:.1f} GB free"


@check("FTS5 support")
def check_fts5():
    import sqlite3
    try:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE VIRTUAL TABLE test USING fts5(content)")
        conn.close()
        return True, "OK"
    except Exception as e:
        return False, f"FTS5 not available: {e}"


def main():
    parser = argparse.ArgumentParser(description="Pre-flight check for AI KB Factory builds.")
    parser.add_argument("--source-path", help="Source directory to check")
    args = parser.parse_args()

    passed = 0
    failed = 0
    skipped = 0

    print("=" * 60)
    print("AI KB Factory — Pre-flight Check")
    print("=" * 60)

    for name, fn in CHECKS:
        try:
            if fn.__code__.co_varnames[:1] == ("args_source",):
                result = fn(args.source_path)
            else:
                result = fn()
        except Exception as e:
            result = (False, str(e))

        if result is None:
            print(f"  ⏭  {name}: skipped")
            skipped += 1
        elif result[0]:
            print(f"  ✅ {name}: {result[1]}")
            passed += 1
        else:
            print(f"  ❌ {name}: {result[1]}")
            failed += 1

    print()
    print(f"Results: {passed} passed, {failed} failed, {skipped} skipped")

    if failed > 0:
        print("\nFix the failed checks above before building.")
        sys.exit(1)
    else:
        print("\nAll checks passed. Ready to build.")
        sys.exit(0)


if __name__ == "__main__":
    main()
