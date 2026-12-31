---
name: raven-retrieval
description: Search the corpus, ask the agent a question, run the retrieval and answer benchmarks, and serve the API (Phase 3). Use to find moments across videos, answer a question with cited timestamps, compare retrieval methods, measure answer quality and cost, or start the API / UI backend.
---

# Raven retrieval, agent and API (Phase 3)

## What exists

- `raven.retrieval`: legs (`bm25`, `dense`) over each video's preferred chunks, `fusion`
  (`rrf`, `weighted_rrf`, `fixed_split`), `dedupe` (teaser dedupe), `search` (method strings),
  `tools` (`search`, `get_exchange`, `get_context`, `get_turns`).
- `raven.answers`: the LangGraph agent (`agent.py`), prompts (`prompts.py`, versioned), the
  citation validator (`validate.py`, **`TODO(yash)`**) and the evidence builder (`evidence.py`).
- `raven.api`: `/ask`, `/ask/stream`, `/videos`, `/health` (contract: `docs/api.md`).
- Production retrieval = `retrieval_method` in `config.py` (`dense+dedupe+rerank`, from
  `docs/experiments/retrieval.md` Exp 1-2). Method strings: `dense`, `bm25`, `rrf`, `wrrf:<w>`
  (BM25 weight), `split:<n>` (n BM25 hits first), each optionally `+dedupe`.

## Ask a question

```bash
uv run raven ask "Does checking my CIBIL score lower it?"
uv run raven ask "What did Badshah say about relationships?" --speaker Badshah
uv run raven ask "..." --video YRCwfsryyLg --json        # full AskResponse
uv run raven ask "..." --validation on                    # off | on | auto (default auto)
```

`--speaker` (or a speaker the planner picks): both legs search only chunks tagged with that
person, keep those where they speak >= 30% or >= 15 s, then rerank (retrieval Exp 3).

Prints the answer, then `[n] Speaker (attribution) 08:42 <url>` lines. Costs about $0.001-0.002
(gpt-4.1-mini); answers are cached in `llm_cache`, so asking again is free. `auto` runs the
validator when it is implemented and reports `skipped` while it raises `NotImplementedError`.

## Traces: every question asked

Each `raven ask` and every API / UI question is stored in `traces` (id = `answer_id`).

```bash
uv run raven traces list                    # last 24 h: id, time, source, client, status, validation, cost, ms
uv run raven traces list --hours 168 --source api
uv run raven traces show <answer_id>        # plan, each step with ms (searches + hits, evidence read,
                                            # verdicts per claim, repair), citations, issues
uv run raven traces stats                   # questions, clients, outcomes, cost, p50 / p95 latency, issue codes
```

Start from `traces show` when an answer looks wrong in the UI: it says which step went wrong.
The client is a salted hash of the IP (`CLIENT_HASH_SALT`; set a real one when deployed).

## Debug one question

```bash
uv run python scripts/trace_ask.py "What are Nikhil Kamath's views on marriage?"
```

Prints the plan, each search's candidates before and after the reranker with the speaker's share
and keep / drop, and what `search()` returns with and without the speaker filter. Edit `GOLD` in
the script to mark the moments you expect. Uses the caches, so it is nearly free.

## Benchmarks

```bash
uv run raven bench retrieval                 # all methods x {plain, +dedupe}, both golden sets (~free)
uv run raven bench retrieval --method dense --method rrf+dedupe
uv run raven bench answers --validate off --label agent_exp2     # costs ~$0.2 uncached
uv run raven bench answers --validate on                           # needs the validator
uv run raven bench answers --limit 3 --max-cost 0.3               # a cheap smoke run
```

- `bench retrieval` writes `bench/results/<ts>_retrieval.md/.json`: hit@5, MRR, recall@5,
  coverage@800 with paired bootstrap CIs against `dense`, and a table of questions that flip.
  Log it in `docs/experiments/retrieval.md`. It embeds the questions and any chunk without a
  vector (cached).
- `bench answers` asks every golden question (49 podcast + 31 monologue) and the 10 in
  `bench/unanswerable_questions.jsonl`, and scores citation hit / precision, attribution, quote
  verbatim rate, abstention, an LLM judge (`judge_v1`, 0-2 correctness and faithfulness) and
  cost / latency. Writes `bench/results/<ts>_<label>.md/.json` and `judge_sample.md` (10 random
  judgements to spot-check). The MVP bar is printed in the table. `--max-cost` stops the run.
  Log it in `docs/experiments/agent.md` with its cost. A prompt change bumps `PROMPT_VERSION` in
  `raven/answers/prompts.py` and is logged; never edit golden answers to fit the agent.

## The API

```bash
uv run uvicorn raven.api.main:app --reload --port 8000
RAVEN_FAKE_AGENT=1 uv run uvicorn raven.api.main:app --port 8000   # fixed answer, no OpenAI
curl -N "localhost:8000/ask/stream?question=Does+checking+CIBIL+lower+it"
```

CORS allows `http://localhost:5173`. Shapes: `src/raven/api/schemas.py`; examples:
`docs/api-examples/`. Additive changes go in the changelog of `docs/api.md`.

## The validator (Yash)

`validate()` in `src/raven/answers/validate.py` is `TODO(yash)`; the guide is
`docs/guides/phase-3.md`; `uv run pytest -m todo_yash -q` runs his tests (they fail until it is
written). Written by Yash on 31 Dec (agent Exp 5). After the one repair, the agent drops claims that still
fail, except a claim failing only V3 (quote not word for word): it keeps the claim and citation
without the quote (`SALVAGE_CODES` in `answers/agent.py`). `bench answers` JSON rows carry
`validation_issues` (claim, code, detail) for every question.

## Costs and limits

Budget about $0.01 a question (the agent abstains past `answer_max_cost_usd`). Never call OpenAI
from tests (fakes only). More in `references/tools.md`.
