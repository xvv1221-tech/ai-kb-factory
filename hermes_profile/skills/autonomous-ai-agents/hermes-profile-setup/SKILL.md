---
name: hermes-profile-setup
description: >-
  Set up and troubleshoot Hermes profiles — model configuration, config inheritance,
  diagnostic commands, and common pitfalls. Triggered by profile creation, profile
  debugging, or when a profile behaves unexpectedly (wrong model, missing config).
trigger: >-
  User creates a new Hermes profile, asks why a profile is using the wrong model,
  or reports that a profile isn't working as expected.
category: autonomous-ai-agents
---

# Hermes Profile Setup & Troubleshooting

Set up and diagnose Hermes profiles — covering model configuration, config
inheritance behavior, and the most common pitfall that hits new profiles.

## Quick Diagnostic

When a profile behaves unexpectedly (wrong model, no model, wrong behavior):

```bash
# Check effective config for the profile
hermes config show --profile <profile_name>

# Specifically check the model section
hermes config show --profile <profile_name> | grep -A3 "Model"
```

A healthy profile shows:
```
◆ Model
  Model:        {'default': 'deepseek-v4-pro', 'provider': 'deepseek', 'base_url': '...'}
```

A broken profile shows:
```
◆ Model
  Model:        (empty)
```

## The #1 Pitfall: Profiles Don't Inherit Model Config

**Hermes profiles have isolated configs.** When you create a new profile (via
`hermes profile create` or manually), the profile's `config.yaml` starts minimal.
It does **not** automatically inherit `model.default`, `model.provider`, or
`model.base_url` from the global `~/.hermes/config.yaml`.

If the model section is empty, the profile has no LLM to use — it will either
fail silently or fall back to an unintended provider.

### Fix

Set all three model values for the profile:

```bash
hermes config set model.default deepseek-v4-pro --profile <profile_name>
hermes config set model.provider deepseek --profile <profile_name>
hermes config set model.base_url https://api.deepseek.com/v1 --profile <profile_name>
```

Then verify:
```bash
hermes config show --profile <profile_name> | grep -A3 "Model"
```

**Important**: config changes require a new session (`/reset` or restart the
profile's session). They do not take effect mid-conversation.

## Common Config Layout for a Profile

A minimal working profile `config.yaml` should have at minimum:

```yaml
model:
  default: deepseek-v4-pro
  provider: deepseek
  base_url: https://api.deepseek.com/v1
agent:
  reasoning_effort: xhigh   # optional
```

## Profile Directory Layout

```
~/.hermes/profiles/<name>/
├── config.yaml          # Profile-specific config (model MUST be set here)
├── .env                 # Profile-specific secrets
├── SOUL.md              # Agent persona and instructions
├── skills/              # Profile-specific skills
├── sessions/            # Profile-specific session store
├── memories/            # Profile-specific memory
└── state.db             # Profile state
```

## When Creating a New Profile

After `hermes profile create <name>`, immediately:

1. Set the model: `hermes config set model.default <model> --profile <name>` (and provider + base_url)
2. Write `SOUL.md` with the profile's persona and instructions
3. Add profile-specific skills under `skills/`
4. Verify with `hermes config show --profile <name>`
