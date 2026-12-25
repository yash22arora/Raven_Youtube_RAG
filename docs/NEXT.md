# Next steps: checkpoint for whoever picks this up

**Keep this file current.** Update it at the end of every working session and whenever a step
is finished, added or re-ordered (see `CLAUDE.md`). Newest state first; delete what's done.

_Last updated: 25 Dec 2026._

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

1. **Done 25 Dec: Exp 3** (`docs/experiments/chunking.md`): `turns_v1` beats `pause_v1` on podcasts
   (hit@5 0.93 vs 0.81, recall@5 0.74 vs 0.64, 27% fewer tokens; speaker purity 0.81 vs 0.58).
   **Decided:** `turns_v1` wherever a video has speaker turns, else `pause_v1` (agent: make
   this the default chunker choice in `ingest chunk`).
2. **Agent:** add speaker purity to the chunker benchmark (share of a retrieved chunk's seconds
   spoken by the person the question names; needs a `speaker` field on questions), so
   `attribution` is measured, not only time overlap. Exp 3 computed it by hand.
3. **Agent, step 2f:** question turns decided per turn by anyone (caption `?`, openers incl.
   Hinglish, short -> long), role-agnostic exchanges (asker = who spoke the question), kinds
   `qa / follow_up / leading`; reference JSON gets `"question": true` on asking turns; metrics:
   asker accuracy, leading-question recall. Exp 3 shows why: guest-asks-host questions become
   4 s question-only chunks in `turns_v1`. Rules: `docs/PLAN.md`, "Attribution principles".
4. **Yash:** pick and annotate 2-3 non-Nikhil shows of different formats (co-hosted podcast,
   panel, third-party clips channel, guest who repeats across shows). Needed before 2g.
5. **Agent, step 2g:** roles per voice: `channel_hosts` registry matched by voice profile,
   recurrence across a channel's episodes, behaviour; per-format weights in config; metric:
   role accuracy. Then voice matching for new episodes (threshold ~0.7-0.75, re-check it).
6. **Then Phase 3:** LangGraph retrieval agent with `search / get_exchange / get_context /
   get_turns`, BM25 vs dense vs hybrid benchmarked, speaker + topic filters.

## Open decisions

- Split exchanges at chapter boundaries in compilations (Stitch'd)? Check on real `--show`
  output first.
- Down-weight narrator chunks in retrieval? Exp 3: the 18-49 s intro wins for any question
  naming the guest. Revisit with speaker filters in Phase 3.
- Voice-match threshold: 0.7-0.75 from one repeat speaker; re-check with more.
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
