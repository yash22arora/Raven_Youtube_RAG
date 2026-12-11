# Working rules for AI assistants in this repo

Raven is Yash's learning + portfolio project. The point is that **he** learns RAG ingestion,
chunking and retrieval in depth, so these rules matter more than speed.

## Never

- Never implement code marked `# TODO(yash)`. Write the guide for it instead (see below).
- Never commit or push. Propose the files and the commit message; Yash approves.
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

`make up`, `make migrate`, `make test`, `make test-unit`, `make lint`, `make api`, `make doctor`.
