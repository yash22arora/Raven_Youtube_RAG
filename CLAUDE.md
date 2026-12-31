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
`raven-setup`, `raven-ingest`, `raven-speakers`, `raven-chunk-benchmark`, `raven-retrieval`, `raven-db-queries`,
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


## Standing decision to re-check: question labeler (host rules vs LLM)

Exchanges are built with the **host rules** (`question_labeler = "host"`), decided by Yash on
26 Dec 2026. The **LLM labeler** is ready and better on coverage, but not yet on credibility:

| labeler (3 annotated episodes, pyannote turns) | asker right / wrong | correct recall | precision | cost |
|---|---|---|---|---|
| host | 87 / 2 | 0.70 | 0.64 | free |
| llm (gpt-4.1-mini, prompt v1 + Q5 guard) | 98 / 4 | 0.79 | 0.69 | ~$0.04 per episode uncached |

Switch rule: the LLM becomes the default only when its wrong askers are no higher than the host
rules' on the same gold, and the extra recall is worth its cost at the channel count we ingest
(LLM answers are cached, so a re-run costs only for changed prompts). **Re-run both and compare
(`speakers exchanges --labeler host|llm` + `bench exchanges`, log in
`docs/experiments/questions.md`) whenever any of these changes:**
- ~~the voice check of short questions lands~~ done 28 Dec (questions Exp 8): no rule adopted,
  re-check unchanged (host 87 / 2, LLM 99 / 4), host stays
- ~~X1 non-speech labels~~ done 28 Dec (questions Exp 9): host 87 / 2, LLM 98 / 4, host stays
- a new chunker or retrieval change in the benchmark (stored exchanges shape turns_v2 chunks)
- ~~new annotated shows (non-Nikhil formats)~~ Raj Shamani added 29 Dec (questions Exp 11): host
  29 / 0 on it (116 / 2 overall), host stays; the LLM re-run is deferred to after the MVP (Yash)
- the question prompt, `question_model`, candidate rules (Q1-Q6) or run rules (R2b, R7) change
- diarization or naming changes (model, merge gap, profiles)
Say the result in the reply even when nothing flips.
