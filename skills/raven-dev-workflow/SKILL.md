---
name: raven-dev-workflow
description: How to change Raven's code safely - the phase loop (interfaces + failing tests, plumbing, TODO(yash) parts, review), tests and lint, migrations, the device/repo sync, commits (only on Yash's approval, Yash as author), and keeping docs and these skills current. Use before writing or committing any Raven code.
---

# Raven dev workflow

## Before you change code

- Read `CLAUDE.md` (rules) and `docs/PLAN.md` (phase, decisions). The current phase's guide is
  `docs/guides/phase-N.md`.
- Pure logic = plain functions on dataclasses, no DB/network, unit-tested. YouTube, OpenAI,
  yt-dlp and pyannote always sit behind a Protocol and are faked in tests.

## Checks (all must pass before proposing a commit)

```bash
uv run pytest -q                 # needs Postgres up (raven_test db); unit only: -m "not integration"
uv run ruff check . && uv run ruff format --check .
```

## Migrations

New change = new file `migrations/versions/000N_<name>.py` (revision "000N", down_revision the
previous). Never edit an applied migration. Write the downgrade; tests run downgrade + upgrade.
Then `uv run alembic upgrade head` on the dev db, and update `raven-db-queries/references/schema.md`.

## Commits

- Only when Yash approves in that message. First list the files and the message.
- Author: `Yashvardhan Arora <72307157+yash22arora@users.noreply.github.com>`.
- Never commit `.env`, `data/`, `bench/results/*.json`, `docs/ideas/`.
- Branch per phase: `milestones/phase-N-<topic>` from an up-to-date `main`.

## Keep docs and skills current (same change, every time)

| You changed | Also update |
|---|---|
| a CLI command, option, default or its output | the skill that runs it (`SKILL.md`, `scripts/`, `references/commands.md`) |
| a migration / table / column | `raven-db-queries/references/schema.md`, queries in `q.sh` |
| a pipeline step or its order | the skill's Steps section and script |
| a design decision | `docs/PLAN.md` decisions table (and the Project copy `claude/raven-plan.md`) |
| an experiment result | `docs/experiments/*.md` (runs Yash ran; the Phase 3 retrieval / agent entries were run by Claude overnight and say so) |
| any pipeline stage, table, command or rule | `docs/ARCHITECTURE.md` flowchart and stage table |
| what's done / next / uncommitted | `docs/NEXT.md` (end of every session too) |

Details of the phase loop and response format: `references/phase-loop.md`.
