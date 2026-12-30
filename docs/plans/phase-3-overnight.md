# Phase 3 overnight plan: agent A (backend)

Written 30 Dec 2026 by Claude (Opus) with Yash, for a Claude Code CLI agent working unattended
overnight on branch `milestones/phase-3-retrieval-agent`. **Goal for the morning:** everything in
Phase 3's MVP scope is built, tested, benchmarked and documented, except the citation validator's
body (`TODO(yash)`), which Yash writes. The agent graph, `bench answers` and the API already call
the validator; they run with validation `off` until he implements it, then he flips it on and
re-runs. A second agent (B, `docs/plans/phase-3-frontend.md`) builds the React UI in `web/` in
parallel, against the API contract you publish first (step 1).

## Ground rules (read before anything else)

1. Read, in this order: `CLAUDE.md`, `docs/NEXT.md` (top section), `docs/PLAN.md` ("Phase 3 plan"
   and "Attribution principles"), `docs/ARCHITECTURE.md`, `skills/raven-dev-workflow/SKILL.md`,
   `skills/raven-chunk-benchmark/SKILL.md`. Follow `CLAUDE.md` everywhere (it wins over this plan
   on conflict, except where this plan says Yash decided otherwise).
2. **Never implement `# TODO(yash)` code.** The citation validator body is Yash's. Everything
   around it is yours.
3. **Commits: none.** Do not commit, push, rebase or switch branches. Leave everything in the
   working tree; at the end, write the proposed commit groups (files + messages) in
   `docs/NEXT.md`. Yash commits in the morning.
4. **Don't touch `web/`** (agent B owns it) or `docs/plans/phase-3-frontend.md` except its
   "API contract" pointer. You own `docs/NEXT.md`; agent B writes its progress in its own plan.
5. **No YouTube, no pyannote, no ingestion.** Use the data already in Postgres. Don't run
   `ingest`, `diarize` or anything that downloads.
6. **OpenAI budget for the night: $5.00 total**, gpt-4.1-mini only (answers, reranker, judge)
   plus `text-embedding-3-small`. Everything goes through the existing caches (`embedding_cache`,
   `llm_cache` / `FileCachedJSON`), so re-runs are cheap. Keep a running total in
   `docs/experiments/agent.md` (each run's cost). If a run would push past $5, stop running and
   write what's left in `NEXT.md`. Never print `.env` values.
7. **Tests stay green** (`uv run pytest -q -m "not todo_yash"`, `uv run ruff check .`,
   `uv run ruff format --check .`) after every step. Yash's validator tests carry the
   `todo_yash` marker and are expected to fail until he implements it.
8. **Every benchmark run is logged** in `docs/experiments/` (setup, table, what it means, decision),
   in the plain first-person style of the existing logs. Reports go to `bench/results/` (not
   committed). Decide by the rules written below, not by eyeballing.
9. **Docs in the same change:** `docs/ARCHITECTURE.md` (move boxes to built), the skills (new
   commands and options; add a `raven-retrieval` skill for search / ask / bench answers),
   `docs/PLAN.md` (status rows), `docs/NEXT.md` (at the end).
10. Pure logic (fusion, dedupe, metrics, validator) = plain functions on dataclasses, no DB or
    network, unit-tested. LLM calls go behind the existing `JSONModel` protocol and are faked in
    tests (`CLAUDE.md`: never call OpenAI from tests).
11. If something in this plan turns out wrong on the real data, don't force it: log what you saw,
    pick the conservative option, and flag it in `NEXT.md` under "Decisions for Yash".

**Decisions already made by Yash (29 Dec):** reranker = OpenAI only (gpt-4.1-mini listwise, no
cross-encoder); fusion code by Claude, compared by experiment (RRF vs weighted RRF vs fixed
split); the citation validator by Yash from failing tests; API = FastAPI; UI = React (agent B);
budget ~$0.01 a question, lower is better. MVP scope: 3a, 3b, 3d, 3e (with the validator hook),
3f, 3g; 3c's full filters and 3h traces come after the MVP (a minimal `speaker` filter in
`search` is in scope, see step 5). Record these in `docs/PLAN.md` (replace "Still open").

## Step 0: baseline (15 min)

- `docker compose up -d --wait`, `uv sync`, `uv run alembic upgrade head`, `uv run raven doctor`.
- `uv run pytest -q` must be green before you change anything (576 tests at the last run). If it
  isn't, stop and write why in `NEXT.md`.
- Note the corpus: videos, which are diarized, chunk counts per chunker (`skills/raven-db-queries`).

## Step 1: the API contract first (so agent B can start), ~45 min

Write `docs/api.md` and `src/raven/api/schemas.py` (pydantic models) with exactly this shape
(extend only by adding optional fields; tell agent B in `docs/api.md`'s changelog):

```
POST /ask                {question, video_ids?: [str], speaker?: str}
  -> AskResponse {
       answer_id: str, question: str,
       status: "answered" | "abstained",
       answer: str,                      # markdown, citation markers like [1] [2]
       claims: [{id: int, text: str, citation_ids: [int]}],
       citations: [{
         id: int, video_id: str, video_title: str, channel: str,
         start: float, end: float, url: str, timestamp_label: str,   # "08:42"
         speaker: {name: str, attribution: "verified"|"probable"|"unknown", role: str|null} | null,
         quote: str | null,              # exact words, only when the claim quotes
         excerpt: str                    # the cited caption text, speaker-tagged lines
       }],
       validation: {status: "passed"|"repaired"|"skipped"|"failed", issues: [{claim_id, code, detail}]},
       usage: {model: str, input_tokens: int, output_tokens: int, cost_usd: float, latency_ms: int}
     }
GET  /ask/stream?question=...   (server-sent events)
  event: status   data: {stage: "planning"|"searching"|"reading"|"drafting"|"validating"|"done"}
  event: answer   data: {delta: str}        # only AFTER validation (never stream unvalidated text)
  event: citation data: Citation
  event: done     data: AskResponse
  event: error    data: {message: str}
GET  /videos            -> [{video_id, title, channel, published_at, duration, thumbnail_url,
                             diarized: bool, speakers: [{name, role, attribution}]}]
GET  /videos/{video_id} -> same + chapters: [{start, title}]
GET  /health            (exists)
```

- `thumbnail_url` = `https://i.ytimg.com/vi/{video_id}/hqdefault.jpg`; `url` via
  `citations.youtube_timestamp_url`; `timestamp_label` via `citations.format_timestamp`.
- Implement the endpoints now with a **fake agent** behind a dependency (`get_answerer`) that
  returns a fixed, realistic `AskResponse` built from a real annotated episode (e.g. the CIBIL
  myth exchange in `YRCwfsryyLg` at ~14:41–15:13). `/videos` reads the real DB. CORS for
  `http://localhost:5173`. API tests with `TestClient` (fake agent, real test DB where needed).
- Save a JSON example of each response in `docs/api-examples/` (agent B builds its mocks from them).
- When done, write `API CONTRACT READY` with the time at the top of `docs/api.md`. Agent B is
  waiting for that line.

## Step 2: 3a retrieval legs + combining experiment, ~2.5 h

New package `src/raven/retrieval/`:
- `legs.py`: `bm25(session, query, chunkers, k)` (Postgres full-text on `text_search`, `'simple'`
  config; build the tsquery as OR of the query's terms with a small English stopword list,
  ranked with `ts_rank_cd`; AND-ing all words of a natural question returns nothing),
  `dense(session, query_vec, chunkers, k)` (exact cosine, as `bench.runner.retrieve` does, see its
  docstring on HNSW + WHERE). Both return `list[Hit]` (chunk id, video, start, end, score, rank).
  The chunker per video comes from `chunking.preferred` (turns_v2 where diarized, else pause_v1),
  so one query searches the right chunks of every video.
- `fusion.py` (pure): `rrf(lists, k=60)`, `weighted_rrf(lists, weights, k=60)`,
  `fixed_split(bm25, dense, n_bm25, k)` (top n from BM25, the rest from dense, no duplicates,
  then dense order). Unit tests: hand-computed RRF scores, ties, duplicates across legs, empty
  legs, `fixed_split` with overlap.
- `dedupe.py` (pure): **teaser dedupe**. Within one video, a chunk whose text mostly recurs later
  (8-word shingles, normalised; recurring share >= a threshold you measure) gives way to the later
  chunk that contains it: drop the earlier hit if the later one is also in the candidates, else
  replace it. Measure the detector on `YRCwfsryyLg` (reference `spans`: teaser 0-136 s) and on
  `5H0IvIbBVx8` (teaser ~0-155 s, not annotated; report what it flags) before trusting it; report
  false positives on 3 Nikhil episodes (any chunk flagged outside a teaser is a false positive).
  Threshold rule: highest recall on the Raj teaser with zero false positives on the others.
- Benchmark: add `--retriever` to `bench chunkers` (or a new `bench retrieval` if cleaner; update
  the skill): `dense`, `bm25`, `rrf`, `wrrf:<w_bm25>` (try 0.3, 0.5), `split:<n>` (try n=1, 2),
  each with and without `+dedupe`. Both golden sets (`bench/podcast_questions.jsonl`, 49;
  `bench/chunking_questions.jsonl`, 31), k = 5, the chunker each video prefers. Metrics as today
  (hit@5, MRR, coverage@800) with paired bootstrap CIs against `dense` (the current baseline).
- **Decision rule:** adopt the simplest option whose MRR is not worse than the best by more than
  0.02 and whose CI against `dense` doesn't cross below zero; if nothing beats `dense` with a CI
  clear of zero, keep `dense` + dedupe and say so plainly. Per-question table for the questions
  that flip (which leg found them). Log as `docs/experiments/retrieval.md` Exp 1.
- Production config: `retrieval_method` in `config.py`, default = the winner.

## Step 3: 3b reranker (OpenAI listwise), ~1.5 h

- `src/raven/retrieval/rerank.py`: take the fused top 30 (start with 30, not 50: cost), show the
  model a numbered list (chapter title, speaker names, the chunk text trimmed to ~120 words) and
  the question; it returns the ids in order, JSON. Cached through `llm_cache` keyed by
  (prompt version, question, candidate ids). Fake model in tests: ordering, unknown or missing ids
  (fall back to the fused order for those), malformed JSON (fall back entirely).
- Benchmark fused vs fused + rerank on both sets; also cost per query and p50 / p95 latency
  (uncached run). **Decision rule:** keep the reranker only if MRR improves with a CI clear of
  zero, or by >= 0.03 with no loss on hit@5, and cost stays <= $0.002 a query. Log Exp 2.

## Step 4: 3d conversation tools, ~1.5 h

`src/raven/retrieval/tools.py`, all time-anchored, reading transcripts, merged named turns and
`exchanges` (never chunk ids):
- `search(query, k=8, video_ids=None, speaker=None)` -> hits with video, title, start, end, url,
  speakers (name + attribution state), topics, exact text. `speaker` keeps chunks where that
  person holds most of the chunk's speech (from the turns), not merely appears; only `verified`
  or `probable` names match.
- `get_exchange(video_id, t)` -> the exchange covering t (question span + asker, answer span +
  answerers, kind, the speaker-tagged text), or None.
- `get_context(video_id, start, end, pad=30)` -> speaker-tagged caption lines.
- `get_turns(video_id, speaker, start=None, end=None)`.
Integration tests on the annotated episodes: the Ranbir / Badshah reversed-role questions come
back with the right asker; the CIBIL-myth exchange in `YRCwfsryyLg` (asker Raj, answer Bhavesh);
an unknown voice is never returned with a name.

## Step 5: the validator scaffold (Yash's TODO) + guide, ~1 h

- `src/raven/answers/validate.py`: the dataclasses and signature below, the body
  `raise NotImplementedError  # TODO(yash)`, plus the `Evidence` builder (plumbing, yours): turns
  the tool results the agent saw into `Evidence` (segments labelled with names via
  `speakers.turns.label_segments`, attribution per speaker, exchanges in the span).

```python
@dataclass(frozen=True)
class Citation:  video_id: str; start: float; end: float; speaker: str | None = None; quote: str | None = None
@dataclass(frozen=True)
class Claim:     id: int; text: str; citations: list[Citation]
@dataclass(frozen=True)
class Evidence:  video_id: str; start: float; end: float
                 segments: list[Segment]; speakers: list[str | None]   # one name per segment
                 attribution: dict[str, str]                            # name -> verified/probable/unknown
                 exchanges: list[ExchangeView]                          # asker, answerers, kind, spans
@dataclass(frozen=True)
class Issue:     code: str; detail: str           # "V1".."V6"
@dataclass(frozen=True)
class ClaimVerdict: claim_id: int; ok: bool; issues: list[Issue]

def validate(claims: list[Claim], evidence: list[Evidence], tolerance: float = 2.0) -> list[ClaimVerdict]: ...
```

- Rules (Yash implements; write them in the docstring and the guide):
  V1 every claim has >= 1 citation. V2 every citation overlaps a retrieved evidence span in the
  same video, within `tolerance` s. V3 a quote's words appear in the cited caption text after
  normalising both (lowercase; drop punctuation, `>>` and `[music]`-style tags; collapse
  whitespace; join neighbouring lines). V4 the segments holding the quote are labelled with the
  credited speaker (attribution principle 1). V5 only `verified` / `probable` names may be
  credited ("unknown beats wrong"). V6 words in the asker's turn of a `leading` exchange can't be
  credited to the answerer (principle 3). Return every failing rule per claim, not the first.
- `tests/unit/answers/test_validate.py`, marked `@pytest.mark.todo_yash` (register the marker in
  `pyproject.toml`): at least these, using small fixtures cut from
  `bench/diarization/YRCwfsryyLg.json` + the matching caption lines copied into
  `tests/fixtures/answers/` (data/ is not committed): uncited claim -> V1; timestamp outside all
  evidence -> V2; inside the 2 s tolerance -> ok; quote differing only in punctuation or a
  `[music]` tag -> ok; one changed word -> V3; Bhavesh's words credited to Raj -> V4; quote over two
  lines of one speaker -> ok; quote across a speaker change -> V4; an unknown voice credited by
  name -> V5; Raj's leading claim ("So it doesn't affect my credit score at all, right?") credited
  to Bhavesh, who said "No, it doesn't" -> V6; several failures -> all codes listed.
- `docs/guides/phase-3.md`: for the validator, in the style of `phase-1.md` / `phase-2.md`: what
  it does, why it matters (grounded = guaranteed, not hoped), each rule in plain words, edge cases
  (numbers like "22.5 lakh crore" vs "crores", quotes crossing line breaks, captions without
  word times: map a quote to the segments it sits in, never to word times), the tests that cover
  each rule, hints without the solution, and how to run: `uv run pytest -m todo_yash -q`, then
  `bench answers --validate on`.

## Step 6: 3e the agent (LangGraph), ~2.5 h

- Add `langgraph` (and `sse-starlette` for step 8) with `uv add`; note versions in `NEXT.md`.
- `src/raven/answers/agent.py`: graph plan -> act (tool calls, max 6) -> draft -> validate ->
  (repair once) -> finalize | abstain.
  - plan: the model picks tools and filters ("what did X say" -> `search(speaker=X)`; "what was
    he responding to" -> `get_exchange`).
  - draft: structured JSON only: `claims[]` with `citations[]` (video, start, end, speaker?,
    quote?); quotes must be copied verbatim from the evidence or left out.
  - validate: calls `validate()`. Setting `answer_validation = "off" | "on" | "auto"` in config;
    `auto` = on, but if `validate()` raises `NotImplementedError`, mark
    `validation.status = "skipped"` and continue (so everything runs tonight).
  - repair: on failures, one retry with the issue codes and details; then drop the failing
    claims; if nothing is left, abstain ("This isn't discussed in the episodes I have").
  - abstain also when retrieval finds nothing relevant (let the model say so; don't force it).
  - cost guard: stop and abstain past $0.01 for one question.
- Prompts in `src/raven/answers/prompts.py`, versioned (`PROMPT_VERSION`), frozen before the
  first `bench answers` run; any change bumps the version and is logged.
- Unit tests with a fake model and fake tools: a full run, a repair run, abstention, the cost
  guard, `NotImplementedError` -> skipped.
- `raven ask "question" [--video ID] [--speaker NAME] [--json]` prints the answer with
  `[n] Speaker (attribution) 08:42 <url>` lines.

## Step 7: 3f `bench answers`, ~2 h + runs

- Questions: the 49 podcast + 31 monologue golden questions, plus **10 unanswerable** ones you
  write to `bench/unanswerable_questions.jsonl` (plausible for these channels, checked with
  `search` to be truly absent; flag them for Yash's review in `NEXT.md`).
- Metrics per question, aggregated with bootstrap CIs:
  - **citation hit**: some citation overlaps a gold range (±10 s);
  - **citation precision**: share of citations overlapping any gold range (±10 s);
  - **attribution accuracy** (questions with a `speaker`): quotes credited to the gold speaker;
  - **abstention**: correct "not discussed" on the unanswerable ones; false abstentions on the rest;
  - **judge**: an LLM judge (gpt-4.1-mini, frozen prompt, cached) scores correctness vs the
    reference answer (0/1/2) and faithfulness to the cited excerpts (0/1/2); save 10 random
    judgements to `bench/results/judge_sample.md` for Yash to spot-check;
  - cost, tokens, latency p50 / p95.
- **MVP bar** (agreed 29 Dec, measured here): citation hit >= 0.85; quotes 100% verbatim (by
  construction once the validator is on); attribution accuracy >= 0.95; abstention >= 0.8 on
  the unanswerable set.
- Runs: (1) baseline with `--validate off`; iterate on retrieval settings / prompts at most 4
  times, each logged with what changed and why, stopping early once the bar is met or the budget
  says stop. Don't tune on the judge alone, and don't edit golden answers to fit. (2) Leave the
  final config ready for Yash's `--validate on` run. Log as `docs/experiments/agent.md` Exp 1..n.

## Step 8: 3g interfaces, ~1.5 h

- Replace the fake answerer with the real agent behind `get_answerer` (keep the fake for tests
  and for `RAVEN_FAKE_AGENT=1`, which agent B can use).
- `GET /ask/stream`: SSE via `sse-starlette`, events exactly as in `docs/api.md`. Status events
  as the graph moves; the answer is sent only after validation.
- API tests: contract shape (validate the example JSONs against the pydantic models), stream
  event order, abstention, error event.
- `docs/api.md`: how to run (`uv run uvicorn raven.api.main:app --reload --port 8000`), env
  vars, and a changelog of any additive change since `API CONTRACT READY`.

## Step 9: morning handoff (last 30 min, whatever state you're in)

Top of `docs/NEXT.md`, a "Morning handoff (30 Dec)" section:
- what's done per step, with the headline numbers and links to the experiment entries;
- what's not done and why; anything that surprised you;
- **Yash's next steps**, exactly: implement `validate()` (guide: `docs/guides/phase-3.md`),
  `uv run pytest -m todo_yash -q` until green, then `uv run raven bench answers --validate on`
  and compare with the `off` baseline (the agent logs the comparison as the next Exp);
- "Decisions for Yash" (anything you chose conservatively, the unanswerable questions to review);
- the total OpenAI spend tonight;
- proposed commit groups (files + message each), in order, e.g.: API contract + fake agent;
  retrieval legs + fusion + dedupe + Exp 1; reranker + Exp 2; tools; validator scaffold + guide
  (TODO(yash)); agent + CLI; bench answers + Exps; SSE + docs/skills.

## Time and priority

If time runs short, this order matters most: step 1 (unblocks agent B) > 2 > 4 (the agent needs
the tools) > 5 > 6 > 7 > 8 > 3. A reranker that isn't measured is worse than no reranker; skip it
before skipping the validator scaffold or `bench answers`. Run the steps in numeric order
otherwise; step 3 can move after step 7 if the night is going slowly.
