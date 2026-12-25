# Next steps: checkpoint for whoever picks this up

**Keep this file current.** Update it at the end of every working session and whenever a step
is finished, added or re-ordered (see `CLAUDE.md`). Newest state first; delete what's done.

_Last updated: 25 Dec 2026 (evening)._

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

1. **Agent, step 2f:** question turns decided per turn by anyone (caption `?`, openers incl.
   Hinglish, short -> long), role-agnostic exchanges (asker = who spoke the question), kinds
   `qa / follow_up / leading`; metrics: asker accuracy, leading-question recall. First: agent
   pre-marks `"question": true` in the 3 reference JSONs (`bench/diarization/*.json`) and Yash
   reviews. Why: Exp 3's guest-asks-host questions become 4 s question-only chunks in
   `turns_v1`. Rules: `docs/PLAN.md`, "Attribution principles".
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
