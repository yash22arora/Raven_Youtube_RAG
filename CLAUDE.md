# Working rules for AI assistants in this repo

Raven is Yash's learning + portfolio project. The point is that **he** learns RAG ingestion,
chunking and retrieval in depth, so these rules matter more than speed.

## Never

- Never implement code marked `# TODO(yash)` unless Yash asks you to. Write the guide for it instead (see below).
- Never commit or push without Yash's approval in that message. Propose the files and the commit
  message first; commit with Yash as author
  (`Yashvardhan Arora <72307157+yash22arora@users.noreply.github.com>`).
- Never edit an existing migration. Add a new one.
- Never call YouTube or OpenAI from tests. Put them behind an interface and use fakes or the
  recorded fixtures in `tests/fixtures/`.
- Never weaken or delete a failing test to make it pass. If a test looks wrong, say so.

## Phase loop

1. Opus writes the interfaces + failing tests and marks the learning-critical parts `# TODO(yash)`.
2. Sonnet writes the plumbing and `docs/guides/phase-N.md`. For each `TODO(yash)`:
   what it does, why it matters for retrieval quality, the concept in plain words,
   edge cases, the tests that cover it, and hints without the full solution.
3. Yash implements the TODOs; `make test` goes green.
4. Opus reviews.

## Conventions

- Python 3.12, `uv`, `ruff` (line length 100). Type hints everywhere.
- Timestamps are seconds as `float`, start-inclusive. Never lose them while cleaning or chunking.
- Pure logic (cleaning, chunking, fusion, ranking) is plain functions on dataclasses with no
  DB or network calls, so it is unit-testable.
- Postgres is the only datastore: pgvector for vectors, built-in full-text search for keywords.

## Commands

`docker compose up -d --wait` (Postgres), `uv sync` (`--extra diarize` for Phase 2),
`uv run alembic upgrade head`, `uv run pytest -q`, `uv run ruff check . && uv run ruff format --check .`,
`uv run raven doctor`. Everything else is in the skills below.

## Skills: runbooks for repeatable tasks (keep them current)

`skills/` (linked as `.claude/skills` so Claude Code loads them) holds one folder per repeatable process (`SKILL.md` + `scripts/` + `references/`):
`raven-setup`, `raven-ingest`, `raven-speakers`, `raven-chunk-benchmark`, `raven-db-queries`,
`raven-dev-workflow`. Use them instead of re-deriving commands.

**Always update them in the same change** whenever a CLI command, option, default or output, a
pipeline step or its order, a table/column (migration), or a workflow rule changes, and add a
new skill when a new repeatable process appears. `raven-dev-workflow` has the checklist of what
to update for each kind of change. A change is not done until its skill is current.

## Living docs: architecture flowchart and next steps (keep them current)

- `docs/ARCHITECTURE.md`: one Mermaid flowchart of the whole pipeline, ingestion to retrieval and
  post-retrieval (built = solid, next = blue, planned = dashed), plus a stage/code/output table.
  Update it in the same change whenever a stage, table, command or rule is added or modified,
  and move boxes from planned to built as work lands.
- `docs/NEXT.md`: the handoff checkpoint (where things stand, what's uncommitted, ordered next
  steps, open decisions). Update it at the end of every session and whenever a step is done,
  added or re-ordered, so another agent can resume from it alone.

