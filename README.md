# Raven

Ask an investment question and get an answer built only from the latest discussions of the finance YouTube creators you follow. Every claim links to the exact video and timestamp, and disagreements between creators are shown side by side instead of averaged into one opinion.

> Personal research tool. Not investment advice. Answers are limited to what the selected creators said.

## Status

Phase 0 (scaffold) done. See [docs/PLAN.md](docs/PLAN.md) for the roadmap and design decisions.

## Quickstart

Needs Docker Desktop and [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env      # fill in keys when a phase needs them
make install              # Python deps
make up                   # Postgres 17 + pgvector on localhost:5433
make migrate              # create the schema
make test                 # full test suite
make doctor               # sanity check
make api                  # http://localhost:8000/health
```

## Layout

```
src/raven/        application code (config, db, models, api, cli)
migrations/       Alembic migrations (source of truth for the schema)
tests/unit/       pure-Python tests, no DB
tests/integration real Postgres + pgvector tests (`make up` first)
tests/fixtures/   recorded / synthetic transcripts, so tests never call YouTube
docs/             plan, phase guides, experiment logs
```
