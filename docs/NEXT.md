# Next steps: checkpoint for whoever picks this up

**Keep this file current.** Update it at the end of every working session and whenever a step
is finished, added or re-ordered (see `CLAUDE.md`). Newest state first; delete what's done.

_Last updated: 25 Dec 2026._

## Where things stand

- **Branch:** `milestones/phase-2-speaker-diarization` (from `main` after PR #1 merged Phase 1).
  Latest commit `de63650` (MP3 audio, 3 annotated episodes, Exp 2). Not pushed.
- **Uncommitted, host fix verified by Yash 25 Dec:** Phase 2e (time-anchored `exchanges`, migration
  `0006`, `turns_v1` chunker with hidden question context, narrator-free voice profiles,
  `speakers exchanges / profiles / rebuild-profiles`), the host-detection fix (channel's own
  person, else most hand-offs), Exp 3, the attribution principles in `docs/PLAN.md`, this file,
  `docs/ARCHITECTURE.md`, and the podcast golden questions (`bench/podcast_questions.jsonl`,
  question types `attribution` / `qa`). Proposed commit message: "Phase 2e: time-anchored exchanges,
  turns_v1 chunker, host detection, attribution principles, architecture + next-steps docs".
- **Data on Yash's Mac** (Postgres in Docker, `raven-db`, port 5433): ~29 videos with
  transcripts (Akshat Shrivastava, Ticker Symbol: YOU, Nikhil Kamath + Clips), 3 diarized and
  human-annotated podcast episodes (`bench/diarization/`, transcripts exported to `data/raw`),
  chunks for all chunkers.
- **Results so far:** `pause_v1` wins the chunking benchmark on finance monologues
  (`docs/experiments/chunking.md`); pyannote DER 8-15% after merging pauses, confusion 1.4-3%
  (`docs/experiments/diarization.md`); Nikhil's voice samples agree at 0.92 cosine across 3
  episodes vs 0.34 to the nearest other voice (Exp 3).

## Do next (in order)

1. **Yash:** commit 2e (host fix verified 25 Dec: every vPvnzWoK24Q exchange reads
   `Nikhil Kamath -> Nikesh Arora`; 87 exchanges vs 63 in the reference, the excess is
   sub-second "questions" next to `SPEAKER_01` and edge overlaps, which 2f fixes).
2. **Yash:** run the podcast benchmark (questions written 25 Dec, 27 in
   `bench/podcast_questions.jsonl`, types `attribution` and `qa` added):
   `uv run raven bench chunkers --questions bench/podcast_questions.jsonl --chunker pause_v1 --chunker turns_v1`.
   **Agent:** log it as Exp 3 in `docs/experiments/chunking.md`; read the by-type table
   (`qa` is where `turns_v1` should win; `attribution` on host lines is the hard case).
3. **Agent:** add a speaker-purity score to the chunker benchmark (share of a retrieved chunk's
   seconds spoken by the person the question names), so `attribution` is measured, not only
   time overlap.
4. **Agent, step 2f:** question turns decided per turn by anyone (caption `?`, openers incl.
   Hinglish, short -> long), role-agnostic exchanges (asker = who spoke the question), kinds
   `qa / follow_up / leading`; reference JSON gets `"question": true` on asking turns; metrics:
   asker accuracy, leading-question recall. Rules: `docs/PLAN.md`, "Attribution principles".
5. **Yash:** pick and annotate 2-3 non-Nikhil shows of different formats (co-hosted podcast,
   panel, third-party clips channel, guest who repeats across shows). Needed before 2g.
6. **Agent, step 2g:** roles per voice: `channel_hosts` registry matched by voice profile,
   recurrence across a channel's episodes, behaviour; per-format weights in config; metric:
   role accuracy. Then voice matching for new episodes (threshold ~0.7-0.75, re-check it).
7. **Then Phase 3:** LangGraph retrieval agent with `search / get_exchange / get_context /
   get_turns`, BM25 vs dense vs hybrid benchmarked, speaker + topic filters.

## Open decisions

- Split exchanges at chapter boundaries in compilations (Stitch'd)? Check on real `--show`
  output first.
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
