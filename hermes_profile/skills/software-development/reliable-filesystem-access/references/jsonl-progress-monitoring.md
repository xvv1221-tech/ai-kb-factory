# JSONL Progress Monitoring Recipe

For cron-based monitoring jobs that need to check progress of long-running batch processes (governance, chunking, indexing) by reading log files.

## Pattern: Count Lines + Extract Timestamps + Calculate ETA

```python
import os, json
from datetime import datetime, timezone, timedelta

def monitor_jsonl_progress(llm_calls_path, target_count):
    """Read JSONL log, count lines, extract timestamps, calculate ETA."""
    # 1. Count lines (efficient — no JSON parsing needed for count)
    lines = []
    with open(llm_calls_path, "r") as f:
        for line in f:
            stripped = line.strip()
            if stripped:
                lines.append(stripped)

    count = len(lines)
    if count == 0:
        return {"count": 0, "error": "No valid lines"}

    # 2. Parse first and last entries for timestamps
    try:
        first = json.loads(lines[0])
        last = json.loads(lines[-1])
    except json.JSONDecodeError:
        return {"count": count, "error": "Cannot parse JSON"}

    first_time = datetime.fromisoformat(first['started_at'].replace('Z', '+00:00'))
    last_time = datetime.fromisoformat(last['started_at'].replace('Z', '+00:00'))
    # NOTE: govern_documents.py uses 'started_at', not 'ended_at'.
    # If 'ended_at' exists, use it for the last entry; otherwise fall back to 'started_at'.
    now = datetime.now(timezone.utc)

    # 3. Calculate rate and ETA
    elapsed = (last_time - first_time).total_seconds()
    rate_per_min = (count / elapsed * 60) if elapsed > 0 else 0

    remaining = target_count - count
    eta_minutes = (remaining / rate_per_min) if rate_per_min > 0 else None
    eta_time = (now + timedelta(minutes=eta_minutes)) if eta_minutes else None

    return {
        "count": count,
        "target": target_count,
        "pct": round(count / target_count * 100, 1),
        "elapsed_min": round(elapsed / 60, 1),
        "rate_per_min": round(rate_per_min, 1),
        "first_at": first.get("started_at"),
        "last_at": last.get("started_at"),
        "remaining": remaining,
        "eta_utc": eta_time.strftime("%H:%M") if eta_time else "N/A",
        "eta_min": round(eta_minutes) if eta_minutes else None,
    }
```

## Pattern: Check if Process is Still Running

```python
import subprocess

def find_process(pattern):
    """Check if a process matching pattern is running. Returns (pid, cmdline) or None.
    Uses ps aux + Python filtering — works when pgrep is unavailable (terminal broken).
    """
    result = subprocess.run(
        ["ps", "aux"],
        capture_output=True, text=True, timeout=5
    )
    for line in result.stdout.split("\n"):
        if pattern in line and "grep" not in line:
            parts = line.split()
            pid = parts[1]
            cmdline = " ".join(parts[10:])
            return (int(pid), cmdline)
    return None

# Alternative: pgrep (only if terminal works)
# subprocess.run(["pgrep", "-fl", pattern], capture_output=True, text=True)
```

## Combined: Full Monitoring Report

```python
import os, json, subprocess
from datetime import datetime, timezone, timedelta

BASE = "/path/to/workspace"
TARGET = 2081

# Count calls
llm_path = os.path.join(BASE, "logs", "llm_calls.jsonl")
lines = []
with open(llm_path, "r") as f:
    for line in f:
        if line.strip():
            lines.append(line.strip())

count = len(lines)
first = json.loads(lines[0])
last = json.loads(lines[-1])
first_t = datetime.fromisoformat(first['started_at'].replace('Z', '+00:00'))
# Use started_at for last — govern_documents.py logs started_at, not ended_at
last_t = datetime.fromisoformat(last['started_at'].replace('Z', '+00:00'))
now = datetime.now(timezone.utc)

elapsed_s = (last_t - first_t).total_seconds()
rate = count / elapsed_s * 60 if elapsed_s > 0 else 0
remaining = TARGET - count
eta_min = remaining / rate if rate > 0 else 0
eta_t = now + timedelta(minutes=eta_min)

# Check process (use ps aux — works without pgrep in execute_code)
proc = subprocess.run(["ps", "aux"], capture_output=True, text=True)
govern_running = any("govern" in l and "grep" not in l for l in proc.stdout.split("\n"))

# Count governed files
meta_path = os.path.join(BASE, "metadata", "file_metadata.jsonl")
meta_count = 0
if os.path.exists(meta_path):
    with open(meta_path, "r") as f:
        meta_count = sum(1 for l in f if l.strip())

status = "✅ 运行中" if govern_running else (
    "✅ 治理完成" if count >= TARGET else "❌ 异常终止"
)

print(f"📊 Stage 4 治理进度 [{now.strftime('%H:%M')} UTC]")
print(f"  LLM 调用: {count} / {TARGET} ({count/TARGET*100:.1f}%)")
print(f"  已治理文件: {meta_count} 条")
print(f"  速率: ~{rate:.1f} 次/分钟")
print(f"  预计完成: 约 {eta_t.strftime('%H:%M')} UTC")
print(f"  状态: {status}")
```

## Key Observations

- `read_file` on JSONL logs >~200KB will **time out** (420s). Always use `execute_code` for log files.
- `terminal wc -l` can return **empty output** (exit 0, no stdout) on some environments. Don't trust it for line counting.
- Line counting via `sum(1 for _ in f)` is O(n) but fast enough for files up to ~100K lines.
- Parse only first and last entries for timestamps — parsing all entries is unnecessary for rate calculation.
- Always strip blank lines; JSONL files often have trailing newlines that produce empty entries.
- `govern_documents.py` uses `started_at` for timestamps in `llm_calls.jsonl`, not `ended_at`. Use `started_at` for both first and last entries.

## Finding the Governance Target

The governance target (expected total LLM calls) comes from `reports/build_report.md`:

```
Governance modes: {'real_gateway': 1198, 'none': 908}
```

The `real_gateway` value is the target. If no `build_report.md` exists yet (first run), estimate as:

```python
# Count files needing LLM from duplicate report
import json

llm_files = set()
with open("review/duplicate_report.jsonl") as f:
    for line in f:
        obj = json.loads(line)
        if obj['level'] in ('L3', 'L4'):
            llm_files.add(obj['file_id'])

# Plus files not in dup report (unique files)
import os
inv = json.load(open("file_inventory.json"))
all_ids = {item['file_id'] for item in inv['items']}
dup_ids = set()
with open("review/duplicate_report.jsonl") as f:
    for line in f:
        dup_ids.add(json.loads(line)['file_id'])
not_in_dup = all_ids - dup_ids

target = len(llm_files) + len(not_in_dup)
print(f"Estimated governance target: {target}")
```
