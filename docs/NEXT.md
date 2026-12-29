# Next steps: checkpoint for whoever picks this up

> **Standing check:** exchanges use the host rules (116 right / 2 wrong askers on 4 episodes).
> The LLM labeler re-check is deferred to after the MVP; triggers are in `CLAUDE.md`.

**Keep this file current.** Update it at the end of every working session and whenever a step
is finished, added or re-ordered (see `CLAUDE.md`). Newest state first; delete what's done.

_Last updated: 29 Dec 2026._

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
