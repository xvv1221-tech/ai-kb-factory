# Execute Code Fallback Patterns

Expanded recipes for common filesystem tasks when `terminal`, `read_file`, and `search_files` are unavailable.

---

## Directory Tree with Sizes

```python
import os

def print_tree(path, max_depth=3, max_files_per_dir=30):
    """Print directory tree with file sizes, truncated at depth/file limits."""
    for root, dirs, files in os.walk(path):
        level = root.replace(path, "").count(os.sep)
        if level > max_depth:
            continue
        indent = "  " * level
        print(f"{indent}{os.path.basename(root)}/")
        subindent = "  " * (level + 1)
        for f in sorted(files)[:max_files_per_dir]:
            full = os.path.join(root, f)
            size = os.path.getsize(full)
            print(f"{subindent}{f} ({size} bytes)")

print_tree("/path/to/inspect")
```

## Batch File Read with Size Check

Useful for reading all key files in a project to produce an audit report:

```python
import os

def read_key_files(file_list, max_chars=8000):
    """Read multiple files, truncating each at max_chars."""
    results = {}
    for fp in file_list:
        if not os.path.exists(fp):
            results[fp] = f"MISSING (path does not exist)"
            continue
        size = os.path.getsize(fp)
        with open(fp, "r", encoding="utf-8") as f:
            content = f.read()
        if len(content) > max_chars:
            content = content[:max_chars] + f"\n... [TRUNCATED, {len(content)} total]"
        results[fp] = {"size": size, "content": content}
    return results

# Usage
files = [
    "/project/manifest.json",
    "/project/report.md",
    "/project/questions.jsonl",
]
data = read_key_files(files)
for path, info in data.items():
    print(f"\n=== {os.path.basename(path)} ({info['size']} bytes) ===")
    print(info["content"])
```

## JSONL Quick Inspection

Read first N lines of a JSONL file to understand its schema:

```python
import json

def preview_jsonl(path, n=10):
    """Read first N lines of a JSONL file."""
    with open(path, "r", encoding="utf-8") as f:
        for i, line in enumerate(f):
            if i >= n:
                break
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                print(json.dumps(obj, ensure_ascii=False, indent=2))
            except json.JSONDecodeError:
                print(f"[Line {i}: invalid JSON] {line[:200]}")
            print("---")
    print(f"Total lines previewed: {min(i+1, n)}")

preview_jsonl("/path/to/file.jsonl", n=5)
```

## Project Inventory Snapshot

Quick snapshot of project structure for audit/assessment:

```python
import os

def project_snapshot(root_path, key_dirs=None):
    """Print a structured snapshot of project directories."""
    if key_dirs is None:
        key_dirs = ["docs/", "src/", "tests/", "configs/", "evals/", "reports/"]
    
    print(f"Project root: {root_path}")
    print(f"Exists: {os.path.exists(root_path)}")
    print()

    # Top-level listing
    print("=== Top-level ===")
    for item in sorted(os.listdir(root_path)):
        full = os.path.join(root_path, item)
        suffix = "/" if os.path.isdir(full) else ""
        print(f"  {item}{suffix}")

    # Key directories
    for kd in key_dirs:
        full = os.path.join(root_path, kd)
        print(f"\n=== {kd} ===")
        if not os.path.exists(full):
            print("  [MISSING]")
            continue
        for item in sorted(os.listdir(full))[:20]:
            sub = os.path.join(full, item)
            size = os.path.getsize(sub) if os.path.isfile(sub) else 0
            suffix = "/" if os.path.isdir(sub) else f" ({size} bytes)"
            print(f"  {item}{suffix}")

project_snapshot("/path/to/project")
```

## File Existence Matrix

Check a list of expected files and report which exist vs. which are missing:

```python
import os

def check_files(expected_files):
    """Check existence of expected files, return matrix."""
    present = []
    missing = []
    for fp in expected_files:
        if os.path.exists(fp):
            present.append(fp)
        else:
            missing.append(fp)
    return present, missing

expected = [
    "/project/README.md",
    "/project/manifest.json",
    "/project/reports/report.md",
]

present, missing = check_files(expected)
print(f"Present ({len(present)}):")
for p in present:
    print(f"  ✅ {p}")
print(f"\nMissing ({len(missing)}):")
for m in missing:
    print(f"  ❌ {m}")
```
