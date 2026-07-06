#!/bin/bash
# sync.sh — Collect Hermes profile files into a Git repo for distribution
# Customize: SYNC_SKILLS, PROFILE_NAME, WORKSPACE_NAME below.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
HOME_DIR="${HOME}"

# ── Customize ──
PROFILE_NAME="dip"
SYNC_SKILLS=("skill-one" "skill-two")
PROFILE_SKILLS=()
WORKSPACE_NAME="my-project"
# ──────────────

HERMES_SKILLS="${HOME_DIR}/.hermes/skills/productivity"
HERMES_PROFILE="${HOME_DIR}/.hermes/profiles/${PROFILE_NAME}"
WORKSPACE_DIR="${HOME_DIR}/workspace/${WORKSPACE_NAME}"

echo "=== Syncing ${PROFILE_NAME} ==="

echo "[1/7] Skills..."
mkdir -p "${REPO_DIR}/skills"
for skill in "${SYNC_SKILLS[@]}"; do
    SRC="${HERMES_SKILLS}/${skill}"; DST="${REPO_DIR}/skills/${skill}"
    [ -d "${SRC}" ] && mkdir -p "${DST}" && [ -f "${SRC}/SKILL.md" ] && cp "${SRC}/SKILL.md" "${DST}/SKILL.md"
    [ -d "${SRC}/references" ] && mkdir -p "${DST}/references" && cp -r "${SRC}/references/"* "${DST}/references/" 2>/dev/null || true
done
for skill in "${PROFILE_SKILLS[@]}"; do
    SRC="${HERMES_PROFILE}/skills/productivity/${skill}"; DST="${REPO_DIR}/skills/${skill}"
    [ -d "${SRC}" ] && mkdir -p "${DST}" && [ -f "${SRC}/SKILL.md" ] && cp "${SRC}/SKILL.md" "${DST}/SKILL.md"
    [ -d "${SRC}/references" ] && mkdir -p "${DST}/references" && cp -r "${SRC}/references/"* "${DST}/references/" 2>/dev/null || true
done

echo "[2/7] Config..."
mkdir -p "${REPO_DIR}/profile"
[ -f "${HERMES_PROFILE}/config.yaml" ] && cp "${HERMES_PROFILE}/config.yaml" "${REPO_DIR}/profile/config.yaml"

echo "[3/7] AGENTS.md..."
for c in "${WORKSPACE_DIR}/AGENTS.md" "${HERMES_PROFILE}/AGENTS.md"; do
    [ -f "$c" ] && cp "$c" "${REPO_DIR}/profile/AGENTS.md" && break
done

echo "[4/7] SOUL.md..."
[ -f "${WORKSPACE_DIR}/SOUL.md" ] && cp "${WORKSPACE_DIR}/SOUL.md" "${REPO_DIR}/profile/SOUL.md"

echo "[5/7] Memories..."
[ -d "${HERMES_PROFILE}/memories" ] && mkdir -p "${REPO_DIR}/memories" && cp -r "${HERMES_PROFILE}/memories/"* "${REPO_DIR}/memories/" 2>/dev/null || true

echo "[6/7] Knowledge..."
[ -d "${WORKSPACE_DIR}/knowledge" ] && mkdir -p "${REPO_DIR}/knowledge" && cp -r "${WORKSPACE_DIR}/knowledge/"* "${REPO_DIR}/knowledge/"

echo "[7/7] Scripts..."
[ -d "${WORKSPACE_DIR}" ] && mkdir -p "${REPO_DIR}/scripts" && find "${WORKSPACE_DIR}" -maxdepth 2 \( -name "*.py" -o -name "*.sh" \) -not -path "*/output/*" -exec cp {} "${REPO_DIR}/scripts/" \; 2>/dev/null || true

echo "=== Done: git add -A && git commit && git push ==="
