---
name: hermes-profile-packaging
description: >
  Package a Hermes profile (skills, config, knowledge, scripts, SOUL, memories)
  for cross-machine migration via GitHub. Covers the sync.sh → Git → install.sh
  pattern, template scripts, and common pitfalls.
triggers:
  - User wants to move a Hermes profile to another computer
  - User asks to upload profile config to GitHub
  - User needs to clone and install a profile from GitHub
  - "帮我把配置上传到github"
  - "另一台电脑装这个profile"
---

# Hermes Profile Packaging & Migration

Package a complete Hermes profile for cross-machine distribution via GitHub.

## Pattern: sync.sh → GitHub → install.sh

```
Source Machine                  GitHub                    Target Machine
─────────────                  ──────                    ──────────────
sync.sh collects       →    git push    →    git clone
from ~/.hermes/             private repo       then ./install.sh
+ workspace                                     restores to ~/.hermes/
```

## Source Machine: Package

### Step 1: Build the repo structure

Create a directory with this layout:

```
<profile-name>-profile/
├── README.md
├── .gitignore
├── sync.sh               # Collects from local disk
├── install.sh            # Installs on target
├── skills/               # SKILL.md stubs (agent-written)
├── profile/              # config.yaml, AGENTS.md, SOUL.md
├── knowledge/            # policies/ + cases/
├── scripts/              # build_xlsx.py, helpers
└── memories/             # Profile-specific memories
```

### Step 2: Write SKILL.md stubs

The agent writes core SKILL.md files with essential rules and structure.
These serve as documentation and fallback — `sync.sh` will overwrite them
with the full disk versions when run.

### Step 3: Run sync.sh

`sync.sh` copies from the live Hermes installation:
- `~/.hermes/skills/productivity/<skill>/*` → `skills/<skill>/`
- `~/.hermes/profiles/<name>/config.yaml` → `profile/config.yaml`
- `~/.hermes/profiles/<name>/AGENTS.md` → `profile/AGENTS.md`
- `~/.hermes/profiles/<name>/SOUL.md` → `profile/SOUL.md`
- Workspace knowledge/ and scripts/

The agent cannot read reference files directly — `sync.sh` is the bridge.

### Step 4: Push to GitHub

```bash
git init && git add -A && git commit -m "profile config"
gh repo create <name>-profile --private --source=. --push
```

⚠️ **Always private** — `config.yaml` may contain API endpoints.

## Target Machine: Install

```bash
git clone https://github.com/<user>/<profile-name>-profile.git
cd <profile-name>-profile
chmod +x install.sh && ./install.sh
```

`install.sh` is idempotent — safe to re-run.

## Script Templates

See `templates/sync.sh` and `templates/install.sh` for ready-to-use scripts.
Customize the `SYNC_SKILLS`, `PROFILE_NAME`, and `WORKSPACE_NAME` variables.

## Common Pitfalls

| Pitfall | Fix |
|---------|-----|
| config.yaml has secrets | Review before push. .gitignore `.env` files. |
| Terminal stdout invisible | Trust exit codes (`0` = success). Verify via `gh api`. |
| gh repo create auth fail | `gh auth status` → `gh auth login` if needed. |
| sync.sh overwrites agent stubs | Intentional — disk versions are authoritative. |
| Target missing ~/.hermes | install.sh checks and exits with clear error. |
| SOUL.md/AGENTS.md missing | Optional. sync.sh tries multiple candidate paths. |
