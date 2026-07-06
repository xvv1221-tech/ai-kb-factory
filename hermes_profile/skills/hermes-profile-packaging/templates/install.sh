#!/bin/bash
# install.sh — Install Hermes profile from Git repo to ~/.hermes/
# Customize: SYNC_SKILLS, PROFILE_NAME, WORKSPACE_NAME to match sync.sh.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
HOME_DIR="${HOME}"

# ── Customize (must match sync.sh) ──
PROFILE_NAME="dip"
SYNC_SKILLS=("skill-one" "skill-two")
PROFILE_SKILLS=()
WORKSPACE_NAME="my-project"
# ─────────────────────────────────────

HERMES_SKILLS="${HOME_DIR}/.hermes/skills/productivity"
HERMES_PROFILE="${HOME_DIR}/.hermes/profiles/${PROFILE_NAME}"
WORKSPACE_DIR="${HOME_DIR}/workspace/${WORKSPACE_NAME}"

[ ! -d "${HOME_DIR}/.hermes" ] && echo "ERROR: Hermes not installed (~/.hermes missing)" && exit 1

echo "=== Installing ${PROFILE_NAME} profile ==="

echo "[1/6] Skills..."
mkdir -p "${HERMES_SKILLS}"
for skill_dir in "${REPO_DIR}/skills/"*/; do
    skill_name=$(basename "${skill_dir}")
    DST="${HERMES_SKILLS}/${skill_name}"
    mkdir -p "${DST}"
    [ -f "${skill_dir}/SKILL.md" ] && cp "${skill_dir}/SKILL.md" "${DST}/SKILL.md"
    [ -d "${skill_dir}/references" ] && [ "$(ls -A "${skill_dir}/references" 2>/dev/null)" ] && mkdir -p "${DST}/references" && cp -r "${skill_dir}/references/"* "${DST}/references/"
    echo "  OK ${skill_name}"
done

echo "[2/6] Config..."
mkdir -p "${HERMES_PROFILE}"
[ -f "${REPO_DIR}/profile/config.yaml" ] && cp "${REPO_DIR}/profile/config.yaml" "${HERMES_PROFILE}/config.yaml"

echo "[3/6] AGENTS.md..."
[ -f "${REPO_DIR}/profile/AGENTS.md" ] && mkdir -p "${WORKSPACE_DIR}" && cp "${REPO_DIR}/profile/AGENTS.md" "${WORKSPACE_DIR}/AGENTS.md"

echo "[4/6] SOUL.md..."
[ -f "${REPO_DIR}/profile/SOUL.md" ] && mkdir -p "${WORKSPACE_DIR}" && cp "${REPO_DIR}/profile/SOUL.md" "${WORKSPACE_DIR}/SOUL.md"

echo "[5/6] Knowledge..."
[ -d "${REPO_DIR}/knowledge" ] && [ "$(ls -A "${REPO_DIR}/knowledge" 2>/dev/null)" ] && mkdir -p "${WORKSPACE_DIR}/knowledge" && cp -r "${REPO_DIR}/knowledge/"* "${WORKSPACE_DIR}/knowledge/"

echo "[6/6] Scripts..."
[ -d "${REPO_DIR}/scripts" ] && [ "$(ls -A "${REPO_DIR}/scripts" 2>/dev/null)" ] && mkdir -p "${WORKSPACE_DIR}" && cp -r "${REPO_DIR}/scripts/"* "${WORKSPACE_DIR}/"

echo "=== Done. Start with: hermes --profile ${PROFILE_NAME} ==="
