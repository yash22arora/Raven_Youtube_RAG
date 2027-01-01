# Next steps: checkpoint for whoever picks this up

> **Standing check:** exchanges use the host rules (116 right / 2 wrong askers on 4 episodes).
> The LLM labeler re-check is deferred to after the MVP; triggers are in `CLAUDE.md`.

**Keep this file current.** Update it at the end of every working session and whenever a step
is finished, added or re-ordered (see `CLAUDE.md`). Newest state first; delete what's done.

_Last updated: 1 Jan 2027._

## 1 Jan: L5 designed, limits decided, README flowchart

Yash decided the limits: per IP per day, 10 questions on existing videos and 1 new video; the
hosted site queues a job and the Mac picks it up when awake. Design (polling worker, progress,
no remote execution on the Mac) and the Langfuse decision (keep our traces; optional Langfuse
exporter after the demo is live) are in `docs/PLAN.md`. The README has a "How it works"
flowchart and why ingestion runs at home (YouTube blocks cloud IPs). **Next:** build L5 in the
order the plan lists (migration + `raven.jobs`, `raven worker`, API, UI stepper).

**Later on 1 Jan:** briefs Exp 3 logged (quotes back on 5 of 6 points; stray caption dots now
removed). L5 part 1 built: migration 0011 + `raven.jobs` + tests (758 pass). Next: `raven worker`
(the poll loop and the stages, wired to the existing pipeline steps), then the API and stepper.

**Then:** the four commits are in (briefs, traces, job queue, docs). L5 part 2 built: `raven
worker` and `raven jobs add / list / show` (783 tests pass). Not yet run on a real video: queue
one with `raven jobs add`, run `raven worker --once`, watch `raven jobs show`. Next: the API and
the UI stepper.

**Later:** Yash's first real job ran end to end in 12 min 49 s (diarization 76%, brief 18%;
`docs/experiments/ingest-jobs.md`). Limits raised: up to 4.5 h, any channel. Built: pyannote
progress for the stepper, and the add-a-video API (`/ingest`, contract in `docs/api.md`). 797
tests pass. Next: the UI.

**1 Jan, afternoon:** committed L5 parts 2 and 3 (`0c4c9c7`, `81387ea`). The web UI is being
built by another agent from `docs/handoff/web-add-a-video.md` (not committed). Built, not
committed: parallel brief calls (6 at a time) and the rate limits (`raven.limits`, 429 / 503,
`GET /limits`). 808 tests pass. Next: measure the brief on the next real job; then the deploy
shortlist (L3) and Yash's hosting decisions.

**Later, 1 Jan:** Run 2 logged (brief 29 s through the UI). Built the speaker check (naming unknown
voices from the UI, admin only, `ADMIN_TOKEN`): migration 0012, stored guesses, clips, `/admin`
endpoints, `unnamed_voices`; 820 tests pass. UI: handoff section 6 (web agent).

**Evening, 1 Jan:** strong suggestions become `probable` on their own; `/admin/review` to confirm
or reject; verifying a voice spreads to other videos (837 tests). UI: handoff 6b. Next: the demo
corpus shortlist, then hosting.

## 31 Dec, late: L2 traces built; brief quotes trimmed, not dropped

**Briefs (Exp 2 in `docs/experiments/briefs.md`):** `brief_v2` questions now cover what the
points don't. But the 30-word quote cap dropped nearly every quote in 5WOTYJKKits, so a long
quote is now cut to its leading whole sentences (`trim_quote`). To check (Exp 3):
`uv run raven brief build --video 5WOTYJKKits --video YRCwfsryyLg --video 5H0IvIbBVx8 --redo`,
then `raven brief show` and count the points that keep a quote.

**Traces (L2):** migration 0010, `raven.traces`, the agent's `last_trace` (each graph step with its
ms and what it decided), written by the API (also on errors) and `raven ask`;
`raven traces list / show / stats`. 708 tests pass. To check: `uv run alembic upgrade head`, one
`raven ask`, one question in the UI, then `raven traces list` and `raven traces show <id>`.

**Next:** L5 locally (add-a-video: `ingest_jobs`, `raven worker`, `POST /ingest` + SSE progress,
UI stepper), the brief on the episode page, then L3 (rate limits read `questions_since` /
`spend_since`) once the demo decisions are made: who may add videos, home worker vs paid hosted
ingestion, demo corpus, limits, hosting budget, domain.

## 31 Dec night: MVP launch started (branch `milestones/mvp-launch`)

PR #3 merged Phase 3. Plan: "MVP launch" in `docs/PLAN.md` (L1 briefs, L2 traces, L3 rate limits
+ live demo, L4 write-ups). **L1 built:** `raven.briefs` + `raven brief build / show`, migration
0009 (`episode_briefs`), `VideoDetail.brief` / `VideoSummary.has_brief` (API changelog), 11 tests
(698 pass). Not run on real episodes yet: `uv run alembic upgrade head`, then
`uv run raven brief build --video YRCwfsryyLg --video 5WOTYJKKits --video 5H0IvIbBVx8` and
`raven brief show --video ...` for a spot-check. Next: L2 traces.

## 31 Dec: validator in, Phase 3 MVP bars met

Yash wrote `validate()` (V1-V6; agent Exp 5). The agent now keeps a claim whose only problem is
an inexact quote, without the quote (agent Exp 6), and credits an uncredited quote to whoever
holds its lines; a copied "unknown" speaker tag means no credit (agent Exp 7). With validation
on: citation hit 0.925, quotes verbatim 1.000 (69), attribution 1.000 (39), unanswerable
abstention 1.000, false abstentions 4 of 80: equal to or better than validation off on every
metric. Open (post-MVP): the same 4 false abstentions (2 Arora, 2 solo videos lost to the
reranker), 2 citation misses on solo videos. Next: PR for Phase 3, then the plan for summaries +
suggested questions, a live demo, traces and the write-up.

## 30 Dec evening: speaker filter fixed (Claude, with Yash's runs)

"What are Nikhil Kamath's views on marriage?" abstained: `search(speaker=...)` filtered the top
50 of everyone's chunks after the reranker, with a "more than half" rule. Now both legs search
the person's tagged chunks first, keep >= 30% or >= 15 s, then rerank (retrieval Exp 3).
`bench answers` (agent Exp 4): citation hit 0.925, false abstentions 4, correctness 0.925,
attribution 39 / 40 (the miss is a V3 / V4 case for the validator). Debug aid:
`scripts/trace_ask.py`. Still uncommitted, with the overnight work.

## Morning handoff (30 Dec)

Agent A (backend) ran unattended overnight on `milestones/phase-3-retrieval-agent`. **Nothing is
committed** (everything is in the working tree). Checks at the end: `pytest -m "not todo_yash"`
644 passed, 1 skipped; `ruff check` and `ruff format --check` clean; `pytest -m todo_yash` 29
failed as intended (your validator tests, `NotImplementedError`). Baseline at the start was
575 passed.

### What is done, step by step

| Step | Result |
|---|---|
| 1 API contract | `docs/api.md` ("API CONTRACT READY 00:38"), `src/raven/api/{schemas,fake,deps,main}.py`, JSON examples in `docs/api-examples/`. `/ask`, `/ask/stream` (SSE), `/videos`, `/videos/{id}`, CORS for :5173, fake agent via `RAVEN_FAKE_AGENT=1`. Contract tests validate the examples against the pydantic models. |
| 2 Retrieval legs (3a) | `raven.retrieval` (BM25 + dense legs, RRF, weighted RRF, fixed split, teaser dedupe), `raven bench retrieval`. **Exp 1** (`docs/experiments/retrieval.md`): dense hit@5 0.887 / MRR 0.749; BM25 alone 0.512 / 0.380; RRF 0.825 / 0.663; wrrf:0.3 0.850 / 0.744; split:1 0.900 / 0.538. Nothing beats dense with a CI clear of zero. Dedupe at threshold 0.2 (Raj teaser 3 of 3 chunks, zero false positives) lifts MRR +0.008 [0.000, +0.023]. |
| 3 Reranker (3b) | `retrieval/rerank.py` (gpt-4.1-mini listwise, top 30). **Exp 2**: MRR 0.749 -> 0.850 (+0.100 [+0.025, +0.178]), hit@5 0.887 -> 0.900, $0.00167 a query at 90 words (0.874 / $0.00204 at 120 words: over the cost limit). Podcasts gain, 3 monologue questions lose their hit. Adopted: `retrieval_method = dense+dedupe+rerank`. |
| 4 Tools (3d) | `retrieval/tools.py`: `search(speaker=)`, `get_exchange`, `get_context`, `get_turns`; integration tests on a fixture cut from `YRCwfsryyLg` (asker Raj, answer Bhavesh; an unnamed voice never gets a name). |
| 5 Validator scaffold | `answers/validate.py` (dataclasses, `validate()` raises `NotImplementedError  # TODO(yash)`), `answers/evidence.py` (the plumbing), 29 `todo_yash` tests (`tests/unit/answers/`), `docs/guides/phase-3.md`. Marker registered in `pyproject.toml`. |
| 6 Agent (3e) | `answers/agent.py` (LangGraph 1.3.6: plan, act <= 6 tool calls, draft, validate, repair once, abstain), prompts `answer_v2`, `answers/factory.py`, `raven ask`. Cost guard $0.01. 17 unit tests with a fake model and fake tools. |
| 7 `bench answers` (3f) | `raven bench answers`, 10 unanswerable questions, LLM judge `judge_v1`. **Exp 1-3** (`docs/experiments/agent.md`): Exp 3 (validation off): citation hit **0.863** (bar 0.85), attribution **1.000** (39 quotes), abstention on unanswerable **1.000** (bar 0.8), quotes verbatim 0.731 (the validator's job), false abstentions 6 of 80, judge correctness 0.869 / faithfulness 0.919, about $0.003 a question. |
| 8 Interfaces (3g) | The API now runs the real agent (`AgentAnswerer`); the fake stays for tests and `RAVEN_FAKE_AGENT=1`. SSE order tested, error event tested. Checked by hand against a running uvicorn (cached question). |

### Not done / not finished, and why

- **The validator body** (by design). The agent runs with `answer_validation = auto`: `skipped`
  until you write it.
- **`bench answers --validate on`** and the repair path with the real validator: needs the
  validator. The repair loop is tested with a fake `validate`.
- Quotes verbatim 0.73: not tuned further on purpose (I stopped after 3 runs once the other bars
  were met; see Exp 3).
- 3c's full filters (role, topic, channel, date) and 3h traces: after the MVP, as planned.
- The speaker-check UI modal needed a write path: built (`/admin/...`, 1 Jan 2027) and wired
  in `web/` (admin mode at `/admin`, "Who is this?" on the episode page).
- `skills/raven-retrieval` is new; `raven-chunk-benchmark` points to it. I did not add a
  `scripts/` wrapper for it (the commands are one-liners in `SKILL.md`).

### Surprises

- **The stored exchanges are host-labeled, so guest-asks-host questions are invisible.** In
  `5WOTYJKKits` all 42 stored exchanges have asker Nikhil Kamath, including the Ranbir / Badshah
  questions (534-590 s, 1883-1938 s) where the guest asks Nikhil. `get_exchange` returns what is
  stored, so those come back with the wrong asker (the tool test uses a synthetic stored row).
  This is the standing LLM-labeler re-check (CLAUDE.md); `speakers exchanges --labeler llm` is the
  fix and costs about $0.04 an episode (cached). I did not touch the stored exchanges.
- **994 preferred chunks had no embedding** (858 turns_v2, 136 pause_v1); `bench retrieval`
  embeds missing ones (about 340 new texts, under a cent). Without it the podcast numbers read 0.
- **The real diarization labels Raj's leading question as Bhavesh** ("So it doesn't affect my
  credit score at all, right?" at 914-917 s under pyannote). `raven ask` on the CIBIL question
  quoted a passage crossing that line and credited all of it to Bhavesh: V4 and V6 would both
  catch it. The test fixture uses the human reference turns.
- Quotes in the agent's answers are often not word for word: 31% of 143 quotes in Exp 3 (13 glue
  pieces with "...", 19 come from outside the cited seconds).
- The reranker is the biggest retrieval gain (+0.10 MRR); BM25 as I built it (OR of non-stopwords)
  adds noise on paraphrased questions.
- I started one `bench answers` run twice by mistake (a background launch that looked dead);
  the two raced on `llm_cache` and one failed with a duplicate key. Harmless; the surviving run is
  Exp 1. Also: a run cut off by a timeout (Exp 3's first pass) lost its cost record.

### Yash's next steps (exactly)

1. Implement `validate()` in `src/raven/answers/validate.py` (guide: `docs/guides/phase-3.md`).
2. `uv run pytest -m todo_yash -q` until green.
3. `uv run raven bench answers --validate on --label agent_exp4_on` and compare with Exp 3 (the
   `off` baseline); log it as the next entry in `docs/experiments/agent.md` (ask Claude to log).
4. Try `uv run raven ask "..."` and `uvicorn raven.api.main:app --reload --port 8000`
   (`RAVEN_FAKE_AGENT=1` for no OpenAI); spot-check `bench/results/judge_sample.md`.

### Decisions for Yash

- **Review `bench/unanswerable_questions.jsonl`** (10 questions: Dogecoin, Ethereum, NPS, SEBI,
  Ratan Tata, gold ETFs, ELSS / 80C, Byju's, US student loans, Disney). I checked each key term
  has 0 chunk matches and that `search` returns unrelated passages, but they are mine. Exp 3
  abstained on all 10.
- **Reranker at 90 words** (cost limit) rather than 120 (better, $0.00204): `rerank_words`.
  Monologue hit@5 dropped 1.000 -> 0.903 with it. `RETRIEVAL_METHOD=dense+dedupe` switches it off.
- **Teaser threshold 0.2** (`dedupe_threshold`); it only ever fires in the first minutes of an
  episode in this corpus.
- **Evidence padding 15 s** around each hit (`evidence_pad_seconds`), and the agent reads the top 4
  hits; both from Exp 2.
- **`answer_validation = auto`** is the default so everything runs before the validator exists. Set
  `on` once it does.
- The `/ask/stream` sends the answer as one `answer` event (no token streaming), as the contract
  says, so the UI shows a stage indicator, then the answer.
- Exchanges for guest-asks-host: see Surprises; re-run the labeler check when you want it.

### OpenAI spend tonight

About **$1.12** of the $5.00 cap (an estimate from the per-run costs; table in
`docs/experiments/agent.md`): reranker experiments $0.46, answer benchmarks $0.64, small stuff
$0.02. No YouTube calls, no ingest, no audio.

### Proposed commit groups (in order; author Yash; nothing was committed)

Do not commit `bench/results/`, `data/`, `docs/ideas/`, `web/` (agent B) or `.claude/`.

1. **API contract + fake agent + SSE:** `src/raven/api/{schemas,fake,deps,main}.py`,
   `docs/api.md`, `docs/api-examples/*`, `tests/unit/api/*`, `tests/integration/test_api.py`,
   `pyproject.toml`, `uv.lock` (sse-starlette, langgraph, `todo_yash` marker).
   "Add the Phase 3 API contract, SSE stream and a fake agent"
2. **Retrieval legs, fusion, dedupe, `bench retrieval`:** `src/raven/retrieval/{__init__,types,legs,fusion,dedupe,search}.py`,
   `src/raven/bench/{retrieval,stats}.py`, `src/raven/config.py`, `src/raven/cli.py` (all CLI
   changes: `ask` and `bench answers` import their modules lazily, so this commit stays importable),
   `tests/unit/retrieval/{__init__,test_fusion,test_dedupe,test_legs}.py`,
   `tests/integration/test_retrieval_legs.py`. "Add BM25 and dense retrieval legs, RRF fusion and teaser dedupe"
3. **Reranker + retrieval experiments:** `src/raven/retrieval/rerank.py`,
   `tests/unit/retrieval/test_rerank.py`, `docs/experiments/retrieval.md` (Exp 1 and 2).
   "Add the LLM reranker; log retrieval experiments 1 and 2"
4. **Conversation tools:** `src/raven/retrieval/tools.py`, `tests/integration/test_retrieval_tools.py`,
   `tests/factories.py`, `tests/fixtures/answers/yrc_cibil.json`. "Add search, get_exchange, get_context and get_turns tools"
5. **Validator scaffold + guide (TODO(yash)):** `src/raven/answers/{__init__,validate,evidence}.py`,
   `tests/unit/answers/{__init__,conftest,test_validate,test_evidence}.py`, `docs/guides/phase-3.md`.
   "Scaffold the citation validator and its tests for Yash"
6. **Agent + `raven ask`:** `src/raven/answers/{agent,prompts,factory}.py`, `tests/unit/answers/test_agent.py`.
   "Add the LangGraph answering agent"
7. **`bench answers` + experiments:** `src/raven/bench/answers.py`, `tests/unit/bench/test_answers.py`,
   `bench/unanswerable_questions.jsonl`, `docs/experiments/agent.md`. "Add bench answers; log agent experiments 1-3"
8. **Docs and skills:** `docs/ARCHITECTURE.md`, `docs/PLAN.md`, `docs/NEXT.md`, `CLAUDE.md`,
   `skills/README.md`, `skills/raven-retrieval/`, `skills/raven-chunk-benchmark/SKILL.md`.
   "Document Phase 3: architecture, plan, skills, handoff"

Each commit passes `pytest -m "not todo_yash"` in this order, except that commit 1's `deps.py`
imports the agent factory lazily (only when `/ask` runs without the fake flag).

## 30 Dec 2026: Phase 3 started (branch `milestones/phase-3-retrieval-agent`)

PR #2 merged Phase 2. Overnight plans for two Claude Code agents: `docs/plans/phase-3-overnight.md`
(agent A, backend: API contract, retrieval, reranker, tools, validator scaffold, agent, bench
answers, SSE) and `docs/plans/phase-3-frontend.md` (agent B, React UI in `web/`). The citation
validator's body is Yash's (`TODO(yash)`).

## 29 Dec 2026: Phase 2 closed for the MVP

- **Branch** `milestones/phase-2-speaker-diarization` is ready for a PR into `main`; Phase 3
  starts on a new branch after the merge.
- **Annotated:** 4 episodes on 2 channels (Nikhil Kamath x3, Raj Shamani x1:
  `bench/diarization/YRCwfsryyLg.json`, with `spans` and 62 unreviewed draft question labels).
- **Results:** merged DER 0.090-0.150; host-rule exchanges 116 right / 2 wrong askers; roles
  36 / 0 on 6 episodes; naming handles a host split over two labels (Exp 5).
- **Post-MVP leftovers:** listed under "Phase 2 closed for the MVP" in `docs/PLAN.md`.

**Do next (Phase 3, plan in `docs/PLAN.md`):**
1. 3a: retrieval legs + the combining experiment (RRF vs weighted RRF vs Yash's fixed split) +
   teaser dedupe, on the 49 podcast + 31 monologue questions.
2. 3b: hosted reranker (gpt-4.1-mini listwise vs a hosted cross-encoder API).
3. Still open with Yash: who writes the validator / agent core; UI stack (proposed FastAPI + htmx).

_Older notes below are history; where they disagree with this section, this section wins._

## Where things stand

- **Branch:** `milestones/phase-2-speaker-diarization` (from `main` after PR #1 merged Phase 1).
  Latest commit `a9d4f01` (Phase 2e: exchanges, `turns_v1`, host detection, attribution
  principles, podcast golden questions, ARCHITECTURE + NEXT docs). Not pushed.
- **Data on Yash's Mac** (Postgres in Docker, `raven-db`, port 5433): ~29 videos with
  transcripts (Akshat Shrivastava, Ticker Symbol: YOU, Nikhil Kamath + Clips), 3 diarized and
  human-annotated podcast episodes (`bench/diarization/`, transcripts exported to `data/raw`),
  chunks for all chunkers.
- **Results so far:** `pause_v1` wins the chunking benchmark on finance monologues
  (`docs/experiments/chunking.md`); pyannote DER 8-15% after merging pauses, confusion 1.4-3%
  (`docs/experiments/diarization.md`); Nikhil's voice samples agree at 0.92 cosine across 3
  episodes vs 0.34 to the nearest other voice (Exp 3).

## Do next (in order)

_Done 25 Dec:_ Exp 3 (`turns_v1` beats `pause_v1` on podcasts; pipeline speaker purity 0.852 vs
0.761); speaker purity in `bench chunkers` (`speaker` on 19 podcast questions); `ingest chunk`
defaults to `auto` (turns_v1 where diarized, else pause_v1); diarizing creates turns_v1 chunks;
`chunking.preferred.preferred_chunks_query()` is what retrieval will read (Phase 3).

1. **Step 2f, in progress.** Gold labels are done and Yash's spot-check is applied (124
   questions). Captions are split at `>>`. `speakers.questions` finds candidate hand-offs and
   labels them with rules or an LLM; `raven speakers eval-questions` scores them. Rules
   baseline: F1 0.69; the candidate step caps recall at 0.89.
   - **Done 26 Dec, Exp 3:** LLM F1 0.78, missing the 0.79 gate; with the long-turn guard
     (Q5) F1 0.81 (0.80 leave-one-out), against 0.69 for rules. Adopted, to be re-checked on
     non-Nikhil shows. About $0.08 for 3 episodes.
   - **Yash:** re-chunk after the `>>` split: `uv run raven ingest chunk --rechunk`, then
     `uv run raven ingest chunk --chunker pause_v1 --rechunk`.
   - **Done 26 Dec:** conversation cuts (exchanges R7). Re-run: F1 unchanged at 0.81, still
     kept for exchange integrity. Questions Exp 4.
   - **Done 26 Dec:** exchanges built from the question labels (`speakers.questions` Q6). The asker
     is whoever spoke the question; the labeler comes from `speakers exchanges --labeler
     host|rules|llm` (default `question_labeler` = host, so diarize and naming stay free and
     offline); LLM answers are cached in `llm_cache` (migration 0007); `exchanges.source` and
     `confidence` are stored. Added `raven bench exchanges`, which scores the stored exchanges
     end to end against gold, with asker right / wrong / unknown.
   - **Done 26 Dec, questions Exp 5** (end to end on pyannote's turns): LLM recall 0.87 vs 0.77,
     but wrong askers 12 vs 5 (host). Diarization slips on short question turns become wrong
     askers once guests can ask. `question_labeler` stays `host`.
   - **Done 26 Dec, Exp 5-6:** 3 of the 12 wrong askers were scorer artifacts (fixed); offline
     review of the other 9 with `export-turns`. Fixed: overlapped speech (R2b), the long-turn
     guard reads only the last sentence (Q5), and the scorer needs real overlap. Rejected (cost too
     many right askers): short question → unknown, caption `>>` → unknown. Wrong voices on 1 s
     questions wait for voice-profile checks in 2f+.
   - **Done 26 Dec, Exp 7:** host 87 right / 2 wrong (correct recall 0.70); LLM 99 / 4 (0.80),
     with better precision too. By the Exp 5 bar (wrong <= host) the LLM is not the default yet.
     **Decided (Yash, 26 Dec): keep host until the voice check.** STANDING: re-run host vs LLM
     at every trigger in `CLAUDE.md` ("Standing decision to re-check") and report it.
   - **Done 26 Dec:** `turns_v1` binds questions from the stored exchanges, whoever asked (T3',
     matched by time). `speakers exchanges` now rebuilds turns_v1 chunks after building.
   - **Agent, next: automatic naming v1 (2f+).** Plan:
     N1 voice: a label whose embedding matches one person's profile (cosine >= threshold, clear
     margin over the next person) gets that name, `probable`, method `voice`.
     N2 metadata: the remaining labels get names proposed from the title / description /
     chapter titles / intro, matched to the unnamed label that speaks most (an LLM when
     several), method `llm`.
     N3 never overwrite `verified`; unsure -> stays unknown and is flagged (UI speaker check).
     Measured leave-one-episode-out on the 3 annotated episodes: profiles from the other two,
     name the third, score by speaking time (right / wrong / unnamed). Bar: about 95% right,
     0 confident wrong. Then the voice check of short questions (Mac-only: embed the clip).
     **Done 26 Dec, naming Exp 1-2:** leave-one-out 77% of speaking time named right, **0% wrong**,
     23% unnamed (one-on-one 100%; compilations ~52%, as unnamed guests aren't in their
     metadata). `raven speakers auto-name [--apply]` writes `probable` names for unknown voices
     only, never over verified ones, and they never feed voice profiles.
     **Yash:** `uv run raven speakers auto-name` (dry run; then `--apply` on the videos you want).
     Ingest the full WTF episodes behind the Stitch'd compilations first: their guests get
     named from the title, and once verified, the voice profiles name the compilation clips.
     **27 Dec, naming for company-titled episodes** (naming Exp 3): the model now sees the opening
     3 minutes, each voice's first lines and what was said to it; it asks for the person's
     own name, never a company's; grounding is per voice, word by word.
     **27 Dec, result:** gml71dXrRO0 named right (Henning Rath, Tang Kun, Nikhil by voice).
     But eval-naming regressed to 71% right / **5% wrong** ("Bhakti Goenka": a first name
     and another guest's surname; Ajay Banga for Yann LeCun in a compilation, backed only by
     the description). Fixed: names grounded as a phrase, and **N4 voice links** (a
     self-intro, a name said *to* the voice just before it speaks, or a chapter it holds;
     strictly more than any other voice; or the one guest left). Unlinked names print as
     "TO CHECK" and are not written. Re-scored from the cached answers: 64% right, 0% wrong,
     3 to check (2 right, 1 wrong). See naming Exp 3.
     Confirmed by Yash's eval-naming run (27 Dec, identical).
     **27 Dec, naming Exp 4:** Vinod Khosla episode right (applied). 5-person panel
     -HkBwSazZsM: all 4 guests held "to check"; Varun and Umang right by the transcript,
     Tanmay / Aprameya need ears. Fixed: voice-named labels no longer tie a link; self-intro
     regex case bug. Yash by ear: SPEAKER_04 Tanmay Bhat, SPEAKER_02 Aprameya (all 4 model
     guesses right). New `speakers set-name --video ID LABEL=NAME ...` names voices by ear
     (verified, feeds voice profiles). **Yash:** set-name the panel.
   - **28 Dec, next: chunking Exp 4** (turns_v1 slipped from hit@5 0.926 to 0.815 after Exp 3).
     `ingest chunk --turns-questions host` rebuilds turns_v1 with the old host rule for an A/B.
     A/B done: identical hit/recall, so not T3' vs host rule, not the `>>` split; 3 marginal
     flips on 27 questions, plus a guest question inheriting the previous host question as
     context. Test C (LLM labeler) = baseline, 0.778: no fix. Cause found: tiny question-only
     chunks (hubs, hollow hits, wrong context), multiplying with every new episode. **Built
     `turns_v2`** (T7: chunks under 40 tokens join a neighbour). **Yash:** `ingest chunk
     --chunker turns_v2`, bench pause_v1 / turns_v1 / turns_v2; if turns_v2 wins, it becomes
     DIARIZED_CHUNKER (and what diarize / naming / exchanges rebuild).
     **Result (28 Dec):** three-way tie on hit@5 (0.815), bootstrap CIs all span zero; the
     27-question set can't separate chunkers. turns_v2 drops the hollow Badshah hit (1 -> 37)
     and removes wrong contexts and hub chunks at equal purity. **Proposed:** turns_v2 as the
     diarized default; grow the podcast set (new episodes, qa answer-start ranges); BM25 leg
     and `get_exchange` in Phase 3 for one-line facts and reversed-role questions.
     **Decided 28 Dec: turns_v2 is the diarized default.** Next: podcast question set v2
     (drafted from the new episodes, Yash checks the gold ranges).
     **Drafted 28 Dec:** `bench/podcast_questions_v2_draft.jsonl`, 22 questions over gml71dXrRO0 (7),
     O7O204wD82s (7), -HkBwSazZsM (8); 6 number, 5 qa (one guest-asks-guest), 3 each
     explanation / fact / attribution, 2 opinion. Gold starts at the answer. **Yash:** check the
     ranges, then bench it alone (`--questions bench/podcast_questions_v2_draft.jsonl`) and merge.
     **Done 28 Dec (chunking Exp 5):** 22 questions, ranges fixed by Yash, merged (49 total). All
     three tie on hit@5 (0.818); turns_v2 beats turns_v1 on MRR (+0.048, CI clear of 0). qa misses
     are a context gap (topic only in the setup or the chapter title). **Proposed Exp 6:**
     embed the chapter title with each chunk.
     **Built 28 Dec (Exp 6):** `bench chunkers --chunker turns_v2@topics` (index time) and
     `--chunker turns_v2@chapter0.2` (query time). **Yash:** run both next to turns_v2 and pause_v1.
     **Result:** no winner (CIs span 0). @topics finds the IT-services answer (- -> 1) but sinks
     specific facts under broad chapters; @chapter fusion can't pick a chunk within a chapter.
     Neither adopted. Phase 3 plan: plain + topic dense + BM25 legs, RRF, then a reranker.
   - **28 Dec, voice check step 1 (questions Exp 8): measure first.** `speakers embed-clips`
     embeds short clips with the diarization model's own embedding. `data/clips/spans.json`:
     124 gold questions, 630 control clips (0.5-5 s), 207 exchange question spans. **Yash:**
     `uv run raven speakers embed-clips --spans data/clips/spans.json --out data/clips/vectors.json`.
     **Done (Exp 8):** clean clips are reliable (1 s 93%, 1.5 s 98%); real short questions are not
     (1-2 s 58%, under 1 s 0/5; mostly the neighbouring voice). The pre-set rule changes no scored
     asker, so it isn't adopted. Standing re-check: host 87/2/0 vs LLM 99/4/1, host stays.
     Next: crosstalk rule, then 2g roles; non-Nikhil shows (Yash) for the next re-check.
   - **28 Dec, X1 non-speech labels built (questions Exp 9):** a label averaging under 0.5 s a
     turn is credited with nothing (unless verified). Flags 3 labels across 6 episodes, all
     non-people. Re-check (Yash's runs): host 87/2/0 precision 0.64, LLM 98/4/0 precision 0.69;
     host stays. All 6 videos rebuilt on host. Next: 2g roles.
   - **28 Dec, 2g roles v1 built (questions Exp 10):** 36 right / 0 wrong / 2 unknown on 6
     episodes by behaviour alone. Migration 0008. **Yash:** `uv run alembic upgrade head`,
     `uv run raven speakers hosts --channel <Nikhil's channel> --add "Nikhil Kamath"`,
     `uv run raven speakers roles`, `uv run raven speakers show`. Then Phase 2 needs only the
     non-Nikhil re-check (annotate 2-3 other shows); 2h faces after Phase 3.
   - **28 Dec (night): Phase 3 plan drafted** in `docs/PLAN.md` ("Phase 3 plan"): 3a retrieval
     legs (BM25, dense, @topics, RRF) -> 3b reranker -> 3c search with filters -> 3d time-anchored
     conversation tools -> 3e LangGraph agent with a citation / attribution validator -> 3f answer
     evals -> 3g CLI / API / minimal UI -> 3h traces. **Yash:** review it and settle its 4 open
     decisions; meanwhile ingest the non-Nikhil episodes (runbook in the 28 Dec chat).
   - **28 Dec, first non-Nikhil episode (Raj Shamani, YRCwfsryyLg; naming Exp 5):** pyannote
     split Raj into two labels (to camera vs to guest). Built N5 (a voice match may name two
     labels), `set-name --same-person`, roles G4b. Voice alone can't merge labels (two panelists
     reach 0.62, the split Raj 0.69).
     **Check of YRCwfsryyLg after naming (offline, from the export):** names and roles right
     (Raj host on both labels, Bhavesh guest, no non-speech label). Auto captions (336 `>>`
     markers), no chapters. Host rules: 32 exchanges, all asked by Raj; text rules: 25 (6 by
     Bhavesh). Two new problems, both generic:
     (1) **cold-open teaser**: 0:00-2:15 is clips from later in the talk (8 of its passages
     recur at 3:43-31:11), so retrieval would find each moment twice, once cut and re-edited;
     proposed T8: mark a pre-intro passage whose text recurs later as a teaser and keep it out
     of retrieval and exchanges;
     (2) **missed speaker change in a quick cut**: pyannote gives 27.3-37.6 s to Raj, but
     Bhavesh answers from 31.7 s (the caption has a `>>` there); likewise "Thank you for having
     me on your show" (58:40) is credited to Raj. Proposed: measure how often a `>>` falls well
     inside one pyannote turn on the annotated episodes before any rule.
     **Second Raj episode, 5H0IvIbBVx8 (Santo Ficili):** names right, Raj on one label this
     time (N5 not exercised), SPEAKER_00 non-speech (23 s). Teaser again, 0:00-2:35 (14 of its
     passages recur at 6:50-31:46), so T8 holds on 2 of 2 Raj episodes. `>>` inside one
     pyannote turn (>1.5 s from both edges): 215 of 890 here, 126 of 336 on YRCwfsryyLg; many
     are backchannels ("Mhm"), some are real missed changes (1:45-1:48 swaps who asks and who
     answers), so `>>` alone is too noisy for a rule without an annotated reference. Also seen:
     the subscribe plea and a sponsor read (2:36-3:45) are indexed as Raj's speech.
     Then, in order: voice check of short questions -> standing host-vs-LLM re-check ->
     crosstalk rule -> 2g roles -> Phase 3 agent. **Proposed:** an org link (quoted line + description) for unpunctuated
     captions.
     **Agent, next:** the voice check of short questions (embed a 1-2 s question clip on the Mac,
     compare it with the asker's and the others' profiles; unknown if it doesn't match), then
     the standing host-vs-LLM labeler re-check.
2. **Agent, automatic naming v1** (`docs/PLAN.md` step 2f+): voice match + name from the
   title / description / intro, unknown when unsure, measured leave-one-out on the 3 episodes.
3. **Yash:** 2-3 non-Nikhil shows of different formats (co-hosted podcast, panel, third-party
   clips channel, guest who repeats across shows): run auto-naming, then correct its labels
   rather than labelling from scratch. Needed before 2g.
4. **Agent, step 2g:** roles per voice: `channel_hosts` registry matched by voice profile,
   recurrence across a channel's episodes, behaviour; per-format weights in config; metric:
   role accuracy.
5. **Then Phase 3:** LangGraph retrieval agent with `search / get_exchange / get_context /
   get_turns`, BM25 vs dense vs hybrid benchmarked, speaker + topic filters, minimal UI
   (incl. the speaker-check modal).

## Open decisions

- Split exchanges at chapter boundaries in compilations (Stitch'd)? Check on real `--show`
  output first.
- Down-weight narrator chunks in retrieval? Exp 3: the 18-49 s intro wins for any question
  naming the guest. Revisit with speaker filters in Phase 3.
- Voice-match threshold: 0.7-0.75 from one repeat speaker; re-check with more.
- Caption lines that span two speakers: the `>>` split is done (26 Dec). Left: manual captions
  with no markers, and word timings from YouTube's json3 auto captions for exact splits.
- UI (Phase 3/6): speaker-check modal with a 5-10 s clip for flagged voices; spec in
  `docs/PLAN.md`, "UI notes".
- Parked: LLM topics for videos without chapters; LLM name guesses; faces (2h); sponsor removal.

## How to work here

- Read `CLAUDE.md`, `docs/PLAN.md`, `docs/ARCHITECTURE.md`, then the relevant `skills/` runbook.
- YouTube, OpenAI and Hugging Face are only reachable from Yash's Mac: agents write code and tests,
  Yash runs the real commands and pastes the output; agents analyse and log it.
- Commit or push only when Yash approves in that message; author
  `Yashvardhan Arora <72307157+yash22arora@users.noreply.github.com>`.
- Same change, every time: update the matching skill, `docs/ARCHITECTURE.md` and this file.
- Replies to Yash: short, formatted: What changed / Findings / Commit status / Commit readiness /
  Next steps for you.
