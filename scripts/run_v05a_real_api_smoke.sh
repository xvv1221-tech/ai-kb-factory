#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"

SOURCE_PATH=""
WORKSPACE=""
MAX_FILES=20
PROVIDER="deepseek"
MODEL=""
EMBEDDING_PROVIDER=""
EMBEDDING_MODEL=""
MAX_LLM_CALLS=20
MAX_TOKEN_BUDGET=200000
COST_THRESHOLD_USD=""
YES=0

usage() {
  cat <<'EOF'
Usage: scripts/run_v05a_real_api_smoke.sh --source-path PATH --workspace PATH [options]

Options:
  --max-files N              Maximum files to scan, default 20
  --provider NAME            LLM provider, default deepseek; use fake for offline tests
  --model NAME               Optional LLM model override
  --embedding-provider NAME  Optional embedding provider override
  --embedding-model NAME     Optional embedding model override
  --max-llm-calls N          Governance budget guard, default 20
  --max-token-budget N       Governance token budget guard, default 200000
  --cost-threshold-usd N     Pause if medium estimated cost exceeds this threshold
  --yes                      Auto-confirm cost threshold prompt
  -h, --help                 Show help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --source-path) SOURCE_PATH="${2:?}"; shift 2 ;;
    --workspace) WORKSPACE="${2:?}"; shift 2 ;;
    --max-files) MAX_FILES="${2:?}"; shift 2 ;;
    --provider) PROVIDER="${2:?}"; shift 2 ;;
    --model) MODEL="${2:?}"; shift 2 ;;
    --embedding-provider) EMBEDDING_PROVIDER="${2:?}"; shift 2 ;;
    --embedding-model) EMBEDDING_MODEL="${2:?}"; shift 2 ;;
    --max-llm-calls) MAX_LLM_CALLS="${2:?}"; shift 2 ;;
    --max-token-budget) MAX_TOKEN_BUDGET="${2:?}"; shift 2 ;;
    --cost-threshold-usd) COST_THRESHOLD_USD="${2:?}"; shift 2 ;;
    --yes) YES=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ -z "${SOURCE_PATH}" || -z "${WORKSPACE}" ]]; then
  usage >&2
  exit 2
fi

if [[ "${PROVIDER}" == "fake" && -z "${EMBEDDING_PROVIDER}" ]]; then
  EMBEDDING_PROVIDER="fake"
fi

cd "${REPO_ROOT}"

if [[ ! -d "${SOURCE_PATH}" ]]; then
  echo "source path does not exist or is not a directory: ${SOURCE_PATH}" >&2
  exit 2
fi

if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  workspace_abs="$(${PYTHON_BIN} -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).expanduser().resolve())' "${WORKSPACE}")"
  repo_abs="$(${PYTHON_BIN} -c 'from pathlib import Path; print(Path.cwd().resolve())')"
  case "${workspace_abs}" in
    "${repo_abs}"/*)
      if ! git check-ignore -q "${workspace_abs}" 2>/dev/null; then
        echo "workspace is inside the repo but is not ignored by git: ${workspace_abs}" >&2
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

run_tool tools/workspace_init.py \
  --workspace "${WORKSPACE}" \
  --project-name "v0.5a-real-api-smoke" \
  --source-path "${SOURCE_PATH}" \
  --agent-profile-id "kb_engineer"

"${PYTHON_BIN}" - "${WORKSPACE}" "${PROVIDER}" <<'PY'
import sys
from kb_harness.llm_gateway import LLMGatewayError, load_gateway_config

workspace, provider = sys.argv[1], sys.argv[2]
config = load_gateway_config(workspace, mode="real", provider_override=provider)
if config.provider != "fake" and (not config.api_key or not config.base_url):
    raise SystemExit(
        f"Missing real LLM API configuration for provider={config.provider}. "
        f"Set the provider api_key_env in .env and confirm configs/llm_config.json."
    )
print(f"LLM provider ready: provider={config.provider}, model={config.model}, json_mode={config.json_mode}")
PY

run_tool tools/scan_files.py --workspace "${WORKSPACE}" --source-path "${SOURCE_PATH}" --max-files "${MAX_FILES}"
run_tool tools/estimate_cost.py --workspace "${WORKSPACE}"

if [[ -z "${COST_THRESHOLD_USD}" ]]; then
  COST_THRESHOLD_USD="$("${PYTHON_BIN}" - <<'PY'
import json
from pathlib import Path
path = Path("configs/thresholds.json")
data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
print(data.get("real_api_smoke_cost_usd_threshold", 5.0))
PY
)"
fi

cost_check="$("${PYTHON_BIN}" - "${WORKSPACE}" "${COST_THRESHOLD_USD}" <<'PY'
import json, sys
from pathlib import Path
workspace, threshold = Path(sys.argv[1]), float(sys.argv[2])
path = workspace / "cost_estimate.json"
data = json.loads(path.read_text(encoding="utf-8"))
cost = float(data.get("cost_tiers_usd", {}).get("medium", {}).get("total", 0))
print(f"{'1' if cost > threshold else '0'} {cost}")
PY
)"
cost_over="${cost_check%% *}"
estimated_cost="${cost_check#* }"
if [[ "${cost_over}" == "1" && "${YES}" != "1" ]]; then
  echo "Estimated medium cost ${estimated_cost} USD exceeds threshold ${COST_THRESHOLD_USD} USD." >&2
  if [[ -t 0 ]]; then
    read -r -p "Continue real API smoke? [y/N] " answer
    [[ "${answer}" == "y" || "${answer}" == "Y" ]] || exit 4
  else
    echo "Non-interactive shell cannot confirm cost threshold; rerun with --yes after review." >&2
    exit 4
  fi
fi

run_tool tools/sensitive_content_scan.py --workspace "${WORKSPACE}" --mode prescan
run_tool tools/parse_documents.py --workspace "${WORKSPACE}"
run_tool tools/sensitive_content_scan.py --workspace "${WORKSPACE}" --mode parsed_text

govern_args=(tools/govern_documents.py --workspace "${WORKSPACE}" --mode real --provider "${PROVIDER}" --task all --max-llm-calls "${MAX_LLM_CALLS}" --max-token-budget "${MAX_TOKEN_BUDGET}")
if [[ -n "${MODEL}" ]]; then
  govern_args+=(--model "${MODEL}")
fi
run_tool "${govern_args[@]}"

run_tool tools/detect_duplicates.py --workspace "${WORKSPACE}"
run_tool tools/build_contextual_chunks.py --workspace "${WORKSPACE}"

vector_args=(tools/build_vector_index.py --workspace "${WORKSPACE}" --mode real)
if [[ -n "${EMBEDDING_PROVIDER}" ]]; then
  vector_args+=(--provider "${EMBEDDING_PROVIDER}")
fi
if [[ -n "${EMBEDDING_MODEL}" ]]; then
  vector_args+=(--model "${EMBEDDING_MODEL}")
fi
run_tool "${vector_args[@]}"

run_tool tools/search_baseline.py --workspace "${WORKSPACE}" --auto-smoke
run_tool tools/generate_wiki_seed.py --workspace "${WORKSPACE}"
run_tool tools/generate_build_report.py --workspace "${WORKSPACE}"

stages=(
  stage_0_init
  stage_1_cost_sensitive_prescan
  stage_2_scan
  stage_3_parse
  stage_3_5_sensitive_text_scan
  stage_4_governance
  stage_5_duplicate
  stage_6_review_queue
  stage_7_chunk
  stage_8_baseline
  stage_9_wiki
  stage_10_report
)
for stage_id in "${stages[@]}"; do
  run_tool tools/verify_stage_outputs.py --workspace "${WORKSPACE}" --stage-id "${stage_id}"
done

# Refresh the validation report after verification logs are present.
run_tool tools/generate_build_report.py --workspace "${WORKSPACE}"

echo "Real API smoke completed. Review: ${WORKSPACE}/reports/real_api_validation_report.md"
