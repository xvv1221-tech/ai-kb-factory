---
name: reliable-filesystem-access
description: Fallback strategies for filesystem operations when standard Hermes tools (terminal, read_file, search_files) fail silently or return empty output. Covers using execute_code with Python stdlib as universal fallback, diagnosing tool failures, and choosing the right approach per tool class.
---

# Reliable Filesystem Access in Hermes

## When to Use

Load this skill when:
- `terminal` commands return empty output (exit code 0 but no stdout)
- `search_files` fails with "requires ripgrep" or returns 0 results when files clearly exist
- `read_file` returns 0 bytes for files known to have content, or gets deduplicated ("File unchanged since last read")
- You need to explore directory trees, read multiple files, or cross-reference content reliably

## Core Principle

**`execute_code` with Python stdlib is the universal filesystem fallback.** It runs in-process with full filesystem access and bypasses all tool-level issues (missing binaries, dedup logic, empty-output bugs). Use it when any other filesystem tool fails.

## Fallback by Tool Class

### 1. Terminal → execute_code

When `terminal` returns empty output even for basic commands (`echo "hello"`, `pwd`, `ls`):

```python
import os

# List directory
for item in sorted(os.listdir("/path/to/dir")):
    print(item)

# Walk tree
for root, dirs, files in os.walk("/path/to/dir"):
    print(root)

# Check existence
print(os.path.exists("/path/to/check"))

# Get file size
print(os.path.getsize("/path/to/file"))
```

### 2. search_files → execute_code

When `search_files` fails because `ripgrep` is not installed, or returns empty results:

```python
import os

# Find files by glob (replaces search_files target='files')
for root, dirs, files in os.walk("/path"):
    for f in files:
        if f.endswith(".jsonl"):
            print(os.path.join(root, f))

# Search inside files (replaces search_files target='content')
import re
for root, dirs, files in os.walk("/path"):
    for f in files:
        if f.endswith(".md"):
            with open(os.path.join(root, f)) as fh:
                for i, line in enumerate(fh, 1):
                    if re.search(r"pattern", line):
                        print(f"{f}:{i}: {line.strip()}")
```

### 3. read_file → execute_code

When `read_file` returns 0 bytes, gets deduplicated, or **times out** (420s default on files >~200KB):

```python
# Read entire file (replaces read_file)
with open("/path/to/file", "r", encoding="utf-8") as f:
    content = f.read()

# Read with truncation for large files
MAX_CHARS = 8000
with open("/path/to/file", "r", encoding="utf-8") as f:
    content = f.read()
if len(content) > MAX_CHARS:
    print(content[:MAX_CHARS])
    print(f"\n... [TRUNCATED, total {len(content)} chars]")
else:
    print(content)

# Read with line numbers (replaces read_file offset/limit)
with open("/path/to/file", "r", encoding="utf-8") as f:
    lines = f.readlines()
for i, line in enumerate(lines[start:end], start=start):
    print(f"{i}|{line}", end="")
```

## Diagnosis Flow

Before reaching for execute_code, run this diagnosis to understand what's failing:

```python
import os

# 1. Can we see the filesystem at all?
print("CWD:", os.getcwd())
print("HOME:", os.path.expanduser("~"))

# 2. Does the target path exist?
target = "/path/to/check"
print(f"EXISTS: {os.path.exists(target)}")

# 3. Can we list it?
if os.path.exists(target):
    print("CONTENTS:", os.listdir(target)[:20])
```

If the diagnosis succeeds but `terminal`/`read_file`/`search_files` still fail, the tools are broken — proceed with `execute_code` for all filesystem operations.

## PDF Extraction

PDFs are a special case — they can fail across ALL tools simultaneously:

| Tool | Why it can fail |
|------|----------------|
| `read_file` | Returns 0 bytes for PDFs on VM filesystem mismatch; timeout on large files |
| `terminal` (PyMuPDF/pdftotext) | VM can't access macOS filesystem paths; stdout broken |
| `browser` (Chrome PDF viewer) | Renders in isolated plugin process — DOM, accessibility tree, and JS all blocked |
| `browser_console` (PDF.js API) | Chrome uses native plugin, not PDF.js — no `PDFViewerApplication` or `pdfjsLib` |

**Escalation ladder for PDFs** (try each rung ONCE, then move on):

1. `read_file` — fastest, works for text-based PDFs when filesystem is accessible
2. Browser → online converter (pdftotext.com, smallpdf.com) — upload and extract
3. `execute_code` with PyMuPDF via hermes_tools `terminal()` — if filesystem access works
4. **Multimodal vision** (if available) — navigate to `file://` PDF, model reads rendered pages visually. Preferred when user has configured a vision-capable model (e.g., Qwen-VL, GPT-4V). This is the FASTEST path for image-heavy/scanned PDFs.
5. **Escalate to user** — ask to paste key pages as text

**Timebox rule: 3 attempts max.** If you've tried 3 distinct approaches and none worked, STOP. Immediately escalate to the user — don't burn 10+ rounds on extraction. The user would rather paste text than wait through a debugging odyssey.

See `references/pdf-extraction-strategies.md` for detailed recipes per approach.

## Pitfalls

- `execute_code` has a 5-minute timeout and 50-tool-call limit per script. For large directory trees, batch operations or use generators.
- `read_file` deduplication ("File unchanged since last read") is a feature, not a bug — it means you already read the file in this conversation. Use `execute_code` only when you genuinely need to re-read.
- `read_file` **timeout** (420s) on files >~200KB: the tool blocks until timeout with no partial output. For any file likely over 100KB, preemptively use `execute_code` instead. JSONL log files from long-running processes routinely exceed this threshold.
- `search_files` requiring `ripgrep` can be fixed with `brew install ripgrep`, but this requires a working `terminal`. If terminal is also broken, fall back to `execute_code`.
- The `terminal` empty-output issue is likely environment-specific. Don't assume it will persist across sessions. Always test with `echo "hello"` first to verify.
- **PDF dead-end loop**: The most expensive mistake is retrying the same class of approach (e.g., 5 different JS hacks against Chrome's PDF plugin). After one approach from a class fails, move to the next rung, don't iterate within the same rung.

## References

- `references/execute-code-patterns.md` — Expanded code recipes for common filesystem tasks
- `references/jsonl-progress-monitoring.md` — JSONL line counting, timestamp extraction, rate/ETA calculation, and process liveness checks for cron-based monitoring jobs
- `references/pdf-extraction-strategies.md` — Detailed PDF extraction recipes: read_file, online converters, PyMuPDF, multimodal vision, and user escalation templates
