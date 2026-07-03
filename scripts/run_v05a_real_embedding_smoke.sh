#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"

SOURCE_WORKSPACE=""
TARGET_WORKSPACE=""
PROVIDER="openai_compatible"
REQUIRE_REAL="false"
MAX_CHUNKS=100
MODEL=""
DIMENSIONS=""

usage() {
  cat <<'EOF'
Usage: scripts/run_v05a_real_embedding_smoke.sh --source-workspace PATH --target-workspace PATH [options]

Options:
  --provider NAME             Embedding provider, default openai_compatible
  --require-real true/false   Block instead of fallback when real embedding is unavailable, default false
  --max-chunks N              Maximum chunks to embed, default 100
  --model NAME                Optional embedding model override
  --dimensions N              Optional embedding dimension override
  -h, --help                  Show help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --source-workspace) SOURCE_WORKSPACE="${2:?}"; shift 2 ;;
    --target-workspace) TARGET_WORKSPACE="${2:?}"; shift 2 ;;
    --provider) PROVIDER="${2:?}"; shift 2 ;;
    --require-real) REQUIRE_REAL="${2:?}"; shift 2 ;;
    --max-chunks) MAX_CHUNKS="${2:?}"; shift 2 ;;
    --model) MODEL="${2:?}"; shift 2 ;;
    --dimensions) DIMENSIONS="${2:?}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ -z "${SOURCE_WORKSPACE}" || -z "${TARGET_WORKSPACE}" ]]; then
  usage >&2
  exit 2
fi

REQUIRE_REAL="$(printf "%s" "${REQUIRE_REAL}" | tr '[:upper:]' '[:lower:]')"
case "${REQUIRE_REAL}" in
  true|false) ;;
  *) echo "--require-real must be true or false" >&2; exit 2 ;;
esac

cd "${REPO_ROOT}"

if [[ ! -f "${SOURCE_WORKSPACE}/chunks/chunks.jsonl" ]]; then
  echo "source workspace chunks not found: ${SOURCE_WORKSPACE}/chunks/chunks.jsonl" >&2
  exit 2
fi

if [[ -e "${TARGET_WORKSPACE}" ]] && [[ -n "$(find "${TARGET_WORKSPACE}" -mindepth 1 -maxdepth 1 2>/dev/null)" ]]; then
  echo "target workspace already exists and is not empty: ${TARGET_WORKSPACE}" >&2
  exit 2
fi

if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  target_abs="$(${PYTHON_BIN} -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).expanduser().resolve())' "${TARGET_WORKSPACE}")"
  repo_abs="$(${PYTHON_BIN} -c 'from pathlib import Path; print(Path.cwd().resolve())')"
  case "${target_abs}" in
    "${repo_abs}"/*)
      if ! git check-ignore -q "${target_abs}" 2>/dev/null; then
        echo "target workspace is inside the repo but is not ignored by git: ${target_abs}" >&2
        echo "Use an ignored path such as kb_workspace/<run> or a /tmp path." >&2
        exit 3
      fi
      ;;
  esac
fi

run_tool() {
  echo "+ $*"
  "${PYTHON_BIN}" "$@"
}

write_validation_report() {
  "${PYTHON_BIN}" - "${SOURCE_WORKSPACE}" "${TARGET_WORKSPACE}" <<'PY'
import json
import sys
from pathlib import Path

source_workspace = Path(sys.argv[1])
target_workspace = Path(sys.argv[2])

def read_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))

def read_jsonl(path: Path):
    if not path.exists():
        return []
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            records.append(json.loads(line))
    return records

manifest = read_json(target_workspace / "indexes" / "vector_manifest.json", {})
metrics = read_json(target_workspace / "evals" / "baseline_metrics.json", {})
chunks = read_jsonl(target_workspace / "chunks" / "chunks.jsonl")
llm_calls = read_jsonl(target_workspace / "logs" / "llm_calls.jsonl")
tool_runs = read_jsonl(target_workspace / "logs" / "tool_runs.jsonl")
embedding_calls = [
    item
    for item in llm_calls
    if item.get("task_type") in {"build_vector_index", "search_baseline_query_embedding"}
]
vector_runs = [item for item in tool_runs if item.get("tool_name") == "build_vector_index.py"]
last_vector_run = vector_runs[-1] if vector_runs else {}
input_tokens = sum(int(item.get("input_token_estimate") or 0) for item in embedding_calls)
cost = sum(float(item.get("cost_estimate") or 0.0) for item in embedding_calls)
fallback_used = manifest.get("fallback_used")
if fallback_used is None and embedding_calls:
    fallback_used = embedding_calls[-1].get("fallback_used")
if fallback_used is None:
    fallback_used = last_vector_run.get("metrics", {}).get("fallback_used")

actual_mode = manifest.get("embedding_mode")
if actual_mode is None:
    actual_mode = last_vector_run.get("metrics", {}).get("embedding_mode")
requested_mode = manifest.get("requested_embedding_mode")
if requested_mode is None:
    requested_mode = last_vector_run.get("metrics", {}).get("requested_embedding_mode")
provider = manifest.get("provider") or last_vector_run.get("metrics", {}).get("provider")
model = manifest.get("model")
if model is None and embedding_calls:
    model = embedding_calls[-1].get("model")

can_eval = bool(
    requested_mode == "real"
    and actual_mode == "real"
    and fallback_used is False
    and int(manifest.get("vector_count") or 0) > 0
    and metrics.get("passed") is True
)
limitations = []
if last_vector_run.get("status") == "blocked":
    limitations.append(f"Embedding index build was blocked: {last_vector_run.get('error_code')}")
if not can_eval:
    limitations.append("Real embedding smoke is not sufficient for formal retrieval eval.")
if fallback_used:
    limitations.append("Embedding fallback was used; real vector quality is not validated.")
if metrics.get("baseline_type") == "shadow_smoke_test":
    limitations.append("Baseline smoke uses auto queries and is not Recall/Precision evaluation.")
if not limitations:
    limitations.append("Formal retrieval eval still needs golden questions and citation accuracy checks.")

report = [
    "# v0.5a Real Embedding Smoke Validation",
    "",
    "## Scope",
    "",
    "- Validate real embedding provider wiring and vector index generation.",
    "- Run Shadow Baseline smoke over the generated vector index.",
    "- Do not rerun document governance or DeepSeek LLM processing.",
    "",
    "## Results",
    "",
    f"- source_workspace: {source_workspace}",
    f"- target_workspace: {target_workspace}",
    f"- embedding provider: {provider}",
    f"- embedding model: {model}",
    f"- requested mode: {requested_mode}",
    f"- actual embedding mode: {actual_mode}",
    f"- fallback_used: {fallback_used}",
    f"- vector_count: {manifest.get('vector_count', 0)}",
    f"- dimension: {manifest.get('dimension')}",
    f"- chunk_count: {manifest.get('chunk_count', len(chunks))}",
    f"- embedded_chunk_count: {manifest.get('embedded_chunk_count', manifest.get('vector_count', 0))}",
    f"- failed_chunk_count: {manifest.get('failed_chunk_count', 0)}",
    f"- embedding call count: {len(embedding_calls)}",
    f"- token estimate: {input_tokens}",
    f"- cost estimate: {cost:.6f} USD",
    f"- baseline smoke query count: {metrics.get('queries', 0)}",
    f"- baseline results count: {metrics.get('total_results', 0)}",
    f"- baseline query embedding mode: {metrics.get('query_embedding_mode')}",
    f"- baseline query embedding provider: {metrics.get('query_embedding_provider')}",
    f"- can proceed to formal retrieval eval: {'yes' if can_eval else 'no'}",
    "",
    "## Current Limitations",
    "",
]
report.extend(f"- {item}" for item in limitations)
report.append("")

report_path = target_workspace / "reports" / "real_embedding_validation_report.md"
report_path.parent.mkdir(parents=True, exist_ok=True)
report_path.write_text("\n".join(report), encoding="utf-8")
print(f"report_written={report_path}")
PY
}

run_tool tools/workspace_init.py \
  --workspace "${TARGET_WORKSPACE}" \
  --project-name "v0.5a-real-embedding-smoke" \
  --source-path "${SOURCE_WORKSPACE}" \
  --agent-profile-id "kb_engineer"

"${PYTHON_BIN}" - "${SOURCE_WORKSPACE}" "${TARGET_WORKSPACE}" "${MAX_CHUNKS}" <<'PY'
import shutil
import sys
from pathlib import Path

source = Path(sys.argv[1])
target = Path(sys.argv[2])
max_chunks = int(sys.argv[3])

source_chunks = source / "chunks" / "chunks.jsonl"
target_chunks = target / "chunks" / "chunks.jsonl"
target_chunks.parent.mkdir(parents=True, exist_ok=True)

selected = []
with source_chunks.open("r", encoding="utf-8") as handle:
    for line in handle:
        if not line.strip():
            continue
        selected.append(line)
        if len(selected) >= max_chunks:
            break
target_chunks.write_text("".join(selected), encoding="utf-8")

source_config = source / "configs" / "embedding_config.json"
if source_config.exists():
    target_config = target / "configs" / "embedding_config.json"
    target_config.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source_config, target_config)

for relative in [
    "indexes/vector/embeddings.jsonl",
    "indexes/vector_manifest.json",
    "retrieval/baseline_smoke_results.jsonl",
    "evals/baseline_metrics.json",
    "reports/real_embedding_validation_report.md",
]:
    path = target / relative
    if path.exists():
        path.unlink()

print(f"selected_chunks={len(selected)}")
PY

vector_args=(tools/build_vector_index.py --workspace "${TARGET_WORKSPACE}" --mode real --provider "${PROVIDER}" --require-real "${REQUIRE_REAL}")
if [[ -n "${MODEL}" ]]; then
  vector_args+=(--model "${MODEL}")
fi
if [[ -n "${DIMENSIONS}" ]]; then
  vector_args+=(--dimensions "${DIMENSIONS}")
fi
if ! run_tool "${vector_args[@]}"; then
  write_validation_report
  exit 2
fi

"${PYTHON_BIN}" - "${TARGET_WORKSPACE}" "${REQUIRE_REAL}" <<'PY'
import json
import sys
from pathlib import Path

workspace = Path(sys.argv[1])
require_real = sys.argv[2].lower() == "true"
manifest_path = workspace / "indexes" / "vector_manifest.json"
manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

errors = []
if manifest.get("requested_embedding_mode") != "real":
    errors.append("requested_embedding_mode is not real")
if int(manifest.get("vector_count") or 0) <= 0:
    errors.append("vector_count is not greater than 0")
if require_real:
    if manifest.get("embedding_mode") != "real":
        errors.append("embedding_mode is not real")
    if manifest.get("fallback_used") is not False:
        errors.append("fallback_used is not false")
if errors:
    raise SystemExit("; ".join(errors))
print(
    "vector_manifest_ok "
    f"requested={manifest.get('requested_embedding_mode')} "
    f"actual={manifest.get('embedding_mode')} "
    f"fallback_used={manifest.get('fallback_used')} "
    f"vector_count={manifest.get('vector_count')}"
)
PY

run_tool tools/search_baseline.py --workspace "${TARGET_WORKSPACE}" --auto-smoke
write_validation_report

run_tool tools/verify_stage_outputs.py --workspace "${TARGET_WORKSPACE}" --stage-id stage_8_baseline

echo "Real embedding smoke completed. Review: ${TARGET_WORKSPACE}/reports/real_embedding_validation_report.md"
