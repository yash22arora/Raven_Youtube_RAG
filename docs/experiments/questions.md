# Question-turn experiments (step 2f)

Gold labels are in `bench/diarization/*.json`: `"question": true`, `"question_kind"` (qa /
follow_up / leading / challenge) and `"question_confidence": "low"` when unsure. There are 305
candidate turns (any turn followed by a different person) across the 3 Nikhil Kamath episodes,
and 126 of them are questions. The labels were read without seeing any detector's guesses,
and I re-read every `leading` turn. Yash reviewed 30 turns on 26 Dec (`bench/diarization/question_review.md`). He changed 8 of
my 30 labels: 4 question/not-a-question flips and 4 kind changes, 6 of the 8 involving
`leading` or `challenge`. After the fixes there are 124 questions. Those reviewed turns carry
`"question_reviewed": true` and a `question_note`.

## Exp 1: rules only, on the human turns (26 Dec 2026, prototype)

**Setup:** the detector runs on the reference turns, not pyannote's, so this measures the
question rules alone. Captions give the text (each caption line goes to the turn holding its
midpoint). A turn followed by someone else is a question if any of these hold:
- a `?` in its last two sentences;
- one of the last two sentences starts with a question word (English, or Hinglish: kya, kaise,
  kyun, kab, kahan, kaun, kitna, kis);
- a Hinglish question word appears anywhere in those sentences;
- it contains a prompt phrase ("tell me", "explain", "walk me through", "talk about", "batao").

The others must then talk for at least 3 s before the asker speaks again. Variant "+ hand-off"
also counts a turn of at most 20 s followed by at least 10 s from someone else (and at least
twice as long) as a question. Two things were fixed on the way: a short turn that reads like a
question is no longer swallowed as an interjection (R2 in `exchanges.py`; "Why?" and "Sorry?" were
vanishing), and the answer length now adds up every following run until the asker speaks again.

| episode | format | gold questions | text rules P / R / F1 | + hand-off P / R / F1 |
|---|---|---|---|---|
| CoolKWgGMiE | AI compilation | 27 | 0.79 / 0.56 / 0.65 | 0.76 / 0.81 / 0.79 |
| 5WOTYJKKits | marriage compilation, guests ask too | 41 | 0.83 / 0.49 / 0.62 | 0.61 / 0.66 / 0.64 |
| vPvnzWoK24Q | one-on-one | 58 | 0.77 / 0.74 / 0.75 | 0.70 / 0.90 / 0.79 |

**What I read from it**
- **The rules top out around F1 0.65-0.79.** What they miss is mostly prompts phrased as
  statements ("It says that you only met your wife...", "I've heard this from so many people")
  and question words that slid into the next turn's caption line. Adding more rules would fit
  these 3 episodes, not podcasts in general.
- **The hand-off rule is a good proposer** (recall 0.66-0.90) **but a poor judge**: in the
  compilation, guests' short remarks followed by someone else's story look like questions.
- **About 3-14% of caption lines straddle a speaker change** (5% CoolKWgGMiE, 14% 5WOTYJKKits,
  3% vPvnzWoK24Q, by human turns). Edge words land in the wrong person's line, e.g. Nikhil's
  "three or four times pre marriage" sits in Kumar Birla's line. The auto-captioned episodes
  mark speaker changes with `>>`; the manual one (vPvnzWoK24Q) has no markers.

**Next:** decide between rules only and rules that propose hand-offs plus an LLM that labels
each one (question?, kind, asker) from a speaker-tagged passage (`speakers.passages`). Then
measure that LLM on the same gold.

## Exp 2: rules baseline in code, after the `>>` split (26 Dec 2026)

**Changes since Exp 1:**
- **Captions are split at `>>`** (`ingest.clean` rule 5). The share of words in lines that span
  two speakers drops from 4.5% to 1.1% (CoolKWgGMiE) and from 12.2% to 6.0% (5WOTYJKKits).
  vPvnzWoK24Q has manual captions with no markers, so it stays at 2.7%.
- **Gold has Yash's corrections.**
- **The detector is now `speakers.questions`,** run by `raven speakers eval-questions` on the
  human turns.

| episode | candidates | P | R | F1 | F1 (confident gold) |
|---|---|---|---|---|---|
| 5WOTYJKKits | 63 | 0.67 | 0.54 | 0.59 | 0.62 |
| CoolKWgGMiE | 54 | 0.75 | 0.69 | 0.72 | 0.74 |
| vPvnzWoK24Q | 121 | 0.75 | 0.74 | 0.74 | 0.77 |
| **all** | 238 | 0.73 | 0.66 | **0.69** | 0.72 |

- **Ceiling:** the candidate step reaches 110 of the 124 gold questions (recall 0.89). The other
  14 are answered for under 3 s or end more than 2 s from a candidate, so no labeler can get
  them. With a perfect labeler, F1 would be about 0.94.
- **Kind accuracy is low for rules (0.48) by construction:** rules call every question `qa`.
- **Leading vs challenge is the fuzziest call,** even between Yash and me. The primary metric
  stays question / not a question (plus asker); kind is secondary, and "claim vs open" (leading
  and challenge together, against qa and follow_up) is reported alongside it.
- **LLM cost estimate:** 238 calls at about 770 input tokens each, roughly $0.09 for all 3
  episodes with gpt-4.1-mini (about $0.03 an episode, or $30 for 1,000 episodes). Answers are
  cached, so re-runs are free.

## Exp 3: LLM labeler, gpt-4.1-mini, prompt v1 (26 Dec 2026)

Yash ran `raven speakers eval-questions --labeler llm`: 238 calls, 187k input and 4.6k output
tokens, about $0.08 (`bench/results/20261226-015854_questions_llm.md`). I re-scored offline
from his answer cache, and the numbers match exactly.

| labeler | P | R | F1 | F1 (confident gold) | kind acc | claim/open acc |
|---|---|---|---|---|---|---|
| rules (Exp 2) | 0.73 | 0.66 | 0.69 | 0.72 | 0.48 | 0.90 |
| LLM, prompt v1 | 0.71 | 0.87 | 0.78 | 0.76 | 0.65 | 0.82 |
| **LLM + long-turn guard** | **0.76** | **0.87** | **0.81** | **0.80** | 0.65 | 0.82 |

By episode, F1 (rules → LLM → LLM + guard):
- **5WOTYJKKits:** 0.59 → 0.68 → 0.70
- **CoolKWgGMiE:** 0.72 → 0.88 → 0.93
- **vPvnzWoK24Q:** 0.74 → 0.80 → 0.83

**What I read from it**
- **The pre-set gate (rules + 0.10 = 0.79) was missed by plain prompt v1** (0.78). Its gain is
  almost all recall (0.66 → 0.87, against a ceiling of 0.89).
- **It has one systematic error.** Most of its 45 false positives are the end of a long answer
  (Nikesh's 60-100 s answers ending in "Right." or "...that's a different concept"), labelled
  `follow_up` or `leading` because Nikhil talks next.
- **The fix is a structural guard, not a prompt change** (Q5 in `speakers.questions`). A run
  longer than 45 s counts as a question only if its ending reads like one by the text rules.
  The 45 s is the existing 2e rule R6 (`MAX_QUESTION_SECONDS`), set before any gold existed.
  The result is flat for any cap from 20 to 60 s (F1 0.81-0.82). With the cap chosen on two
  episodes and tested on the third (leave-one-episode-out), F1 is 0.80.
- **The guard was added after seeing these results,** so 0.81 is an optimistic estimate. It has
  to be confirmed on the non-Nikhil shows before it counts.
- **The model's confidence is useless:** a mean of 0.94 on true positives and 0.92 on false
  positives, all at 0.8 or above. It is stored but not used for decisions.
- **Some "false positives" look like gold errors:** "But how is that possible?" (Nikhil to
  Rehman, 41:19), "You know someone?" (Nikhil to Escobari, 24:13), and the trailer's "What
  would be the right way for them to regulate AI?". Gold is about 87% reliable on hard turns
  (Yash's spot-check). Fixing it would move rules and LLM alike.
- **The compilation (5WOTYJKKits) is the weak spot,** at 0.70. Clip cuts create hand-offs that
  aren't conversation: one Nirupa clip "hands over" to 10 later guests. Ending exchanges and
  candidates at chapter boundaries is the next lever, and it applies to any compilation.

**Decision:** the LLM with the long-turn guard becomes the 2f labeler, and the text rules stay
as the free fallback. It's re-checked on the first non-Nikhil shows before anything is built
on its kinds.

## Exp 4: conversation cuts in compilations (26 Dec 2026, rules done, LLM re-run pending)

**Rule R7 (`exchanges.conversation_cuts`):** a chapter start is a hard stop when the people
change across it: someone speaks only before it and someone else only after it, at least 5 s
each. Exchanges and question candidates never cross a cut. Topic chapters in an interview
have the same people on both sides, so they are not cuts. Results:
- **5WOTYJKKits:** 16 chapters (from the description), 5 cuts.
- **vPvnzWoK24Q:** 22 chapters, 0 cuts, as it should be.
- **CoolKWgGMiE:** its chapters come from YouTube (yt-dlp) and only reached the export with
  the 26 Dec change, so it needs a re-export.

The rules scores don't change, since rules read only the turn. For the LLM, 14 prompts change
(the answer span shown is shorter), costing about $0.005.

**Result** (Yash re-exported and re-ran it: 19 new calls, $0.007,
`bench/results/20261226-022420_questions_llm.md`): overall F1 stays at 0.81. Kind accuracy
rises from 0.65 to 0.66, and claim/open accuracy from 0.82 to 0.83. 5WOTYJKKits goes from 0.70
to 0.69 (P 0.73, R 0.66, kind accuracy 0.67). CoolKWgGMiE's YouTube chapters cut its
candidates from 54 to 50, with F1 unchanged at 0.93.
- **Cuts don't move question F1 here.** The remaining errors in the compilation are genuinely
  ambiguous clipped dialogue, plus some gold noise. Cuts stay because they keep exchanges from
  chaining one clip's question to another clip's speaker, which is a structural fix the
  question scores don't measure.
- **Stored exchanges with the host rules plus cuts:** 178 across the 3 episodes on pyannote's
  turns, against 124 gold questions. The end-to-end comparison is `bench exchanges` (below).

## Exp 5: exchanges end to end on pyannote's turns, host vs LLM (26 Dec 2026)

Yash rebuilt the stored exchanges both ways and scored them with `raven bench exchanges`
(`bench/results/20261226-024103_exchanges.md`, `..._024843_exchanges.md`). The LLM run made 393
new calls ($0.125): the prompts differ from Exp 3 because these are pyannote's turns with names.

| labeler | exchanges | found P / R | asker right / wrong / unknown | asker acc | correct recall |
|---|---|---|---|---|---|
| host (2e rules + cuts) | 178 | 0.54 / 0.77 | 91 / 5 / 0 | 0.95 | 0.73 |
| llm (2f labels, anyone asks) | 207 | 0.52 / 0.87 | 95 / 12 / 1 | 0.88 | 0.77 |

Per episode, wrong askers (host → llm):
- **5WOTYJKKits:** 4 → 7
- **CoolKWgGMiE:** 0 → 1
- **vPvnzWoK24Q:** 1 → 4

The same comparison on the human turns (offline, from the cached labels): host 91 right / 4
wrong, LLM 103 right / 3 wrong. I also checked first-fit against best-overlap matching in the
scorer; it gives identical numbers, so the matching isn't the cause.

**What I read from it**
- **On human turns the LLM labeler is better,** with more right askers and fewer wrong ones. On
  pyannote's turns it finds more questions (recall 0.87 vs 0.77, 4 more right askers), but
  **wrong askers more than double (5 → 12)**.
- **The cause is diarization, not the labeler.** The LLM labeler takes the asker from pyannote's
  speaker for the question turn. The host rules never let a guest ask, so a diarization slip
  on a short question can't make a guest the asker. Short question turns are exactly where
  pyannote is weakest.
- **Unknown beats wrong (principle 4), so `question_labeler` stays `host` for now.** The LLM
  labeler becomes the default only once its wrong askers are no higher than the host rules'.
- **Precision is low for both (0.52-0.54).** pyannote yields 178-207 exchanges against 124 gold
  questions (136 for the LLM on human turns), because split turns create extra hand-offs.
- **Next:** list the 12 wrong askers (`bench exchanges --show`) and look at why each happened.
  A likely generic fix is to mark the asker `unknown` when the question run is short and
  pyannote's label for it is uncertain (overlaps another voice, or disagrees with the caption
  `>>` markers), rather than trusting the label.

### Exp 5 error review: the 12 wrong askers and 1 unknown, read one by one (26 Dec)

From `bench/results/20261226-120957_exchanges.md` (`bench exchanges --show`):

| cause | count | cases |
|---|---|---|
| **Scorer artifact.** An exchange with the right asker exists, but first-fit matched a neighbour that merely ended within 3 s | 4 | 5WOTYJKKits 15:09, 16:57, 29:16; vPvnzWoK24Q 1:07:50 |
| **Host question swallowed into the guest's run.** pyannote (or our smoothing) put Nikhil's short question inside the guest's turn, so the guest's run ends with the question and is labelled a question asked by the guest | 5 | 5WOTYJKKits 05:14 (Badshah); CoolKWgGMiE 20:02 (Nilekani, a 66 s run); vPvnzWoK24Q 28:49, 38:33, 43:22 (Nikesh) |
| **Wrong voice on a 1-2 s question** | 3 | 5WOTYJKKits 10:16 (Shantanu heard as Nikhil), 16:12 (Shantanu as Diipa), 20:49 (Nikhil as Diipa) |
| Unknown, by design (the unnamed extra voice) | 1 | vPvnzWoK24Q 26:02, SPEAKER_01 |

**Fixed now:** the scorer picks the exchange whose question span overlaps the gold question
most, then the nearest end. It no longer takes the first one in range. It applies to both
labelers; re-running `bench exchanges` costs nothing.

**What I'm aiming at (generic, not Nikhil-specific):**
- **Swallowed questions:** when the question sentence at the end of a run sits after a caption
  `>>` speaker change, or overlaps another voice in pyannote's raw (unsmoothed) turns, credit it
  to that voice if there is exactly one, else mark the asker unknown.
- **1-2 s questions:** use asker confidence by length. Below a minimum, the asker is unknown
  unless the voice is clean (no other voice overlapping, and the turn matches its profile).
  First I need to measure how many right askers come from turns that short.
- Both need pyannote's raw turns, so there's now `raven speakers export-turns`. It writes the
  turns, names, chapters and the LLM answer cache to `data/turns/` for offline analysis.

## Exp 6: asker errors on pyannote's turns, worked offline (26 Dec 2026)

**Re-score with the best-overlap scorer** (Yash, `bench/results/20261226-130956_exchanges.md`):

| labeler | asker right / wrong / unknown | correct recall |
|---|---|---|
| host | 91 / 5 / 0 | 0.73 |
| llm | 98 / 9 / 0 | 0.79 |

Three of the 12 wrong askers were scorer artifacts, so they were fixed by the scorer change.
`speakers export-turns` let me reproduce the LLM result exactly offline (98 / 9 / 0, 207
exchanges, from the `llm_cache` export), and I read the 9 one by one against pyannote's raw
turns and the captions.

| cause | cases | fix |
|---|---|---|
| **Overlapped speech starts a run.** A 0.1 s laugh from the listener inside the speaker's turn begins the listener's run, which then takes the end of the speaker's question | 5WOTYJKKits 05:05; CoolKWgGMiE 12:53 (and a Badshah run starting at 15:44 inside Diipa's turn) | **R2b:** a turn of 3 s or less lying entirely inside another speaker's turn starts no run |
| **A long monologue ending with a question it answers itself** ("Then what is the differentiation? The differentiation is solving the unknown problem.") | vPvnzWoK24Q 28:49 | **Q5 tightened:** for runs over 45 s only the last sentence counts |
| **Scorer:** a guest's 2 s reply right after Nikhil's question was counted as Nikhil's question with a wrong asker | vPvnzWoK24Q 38:33, 43:22 | the question spans must actually overlap |
| **Wrong voice on a 0.5-1 s question** | 5WOTYJKKits 10:16, 16:12, 20:49 | none cheap; see below |
| **pyannote gives 5 s of Nikhil to Nilekani** | CoolKWgGMiE 20:02 | none cheap |

**Rules I measured and rejected** (strict scorer, cached labels, so no new calls):
- **A question shorter than X s → asker unknown.**
  - At 1.0 s: 95 right / 6 wrong / 4 unknown, against the base 97 / 8 / 0.
  - At 1.5 s: 90 / 6 / 9, which loses 7 right askers to save 2 wrong.
- **A caption `>>` in the run's last 6 s → asker unknown:** 83 / 5 / 17. Far too many right
  askers lost.
- Short questions are mostly right. The wrong-voice cases need voice evidence, which means
  checking the short clip against the voice profiles. That belongs with automatic naming
  (2f+), which builds the matching anyway.

**Effect of R2b without the LLM** (host and rules labelers, offline, strict scorer):
- host: 115 → 90 exchanges, wrong askers 5 → 4, right unchanged.
- rules: 124 → 108 exchanges, wrong askers 9 → 7, right 70 → 69.

Fewer extra exchanges and fewer wrong askers. R2b changes 141 of the LLM candidates' prompts,
so the LLM run needs about 141 new calls (about $0.05).

## Exp 7: after R2b and the stricter scorer, end to end (26 Dec 2026)

Yash re-ran both labelers (`bench/results/20261226-160746_exchanges.md`,
`..._163513_exchanges.md`). The LLM made 141 new calls, $0.048.

| labeler | exchanges | found P / R | asker right / wrong / unknown | asker acc | correct recall |
|---|---|---|---|---|---|
| host, before (Exp 5) | 178 | 0.54 / 0.77 | 91 / 5 / 0 | 0.95 | 0.73 |
| **host** | 145 | 0.61 / 0.72 | 87 / 2 / 0 | **0.98** | 0.70 |
| llm, before (Exp 5) | 207 | 0.52 / 0.86 | 98 / 9 / 0 | 0.92 | 0.79 |
| **llm** | 159 | **0.65 / 0.84** | **99** / 4 / 1 | 0.95 | **0.80** |

**What I read from it**
- **R2b and the strict scorer helped both labelers:** a third fewer extra exchanges, and wrong
  askers cut by more than half (host 5 → 2, LLM 9 → 4).
- **The LLM labeler links 12 more questions to the right asker** (99 vs 87, correct recall 0.80
  vs 0.70). It also has the better precision (0.65 vs 0.61) and the best recall on the
  compilation (0.78 vs 0.54).
- **But it still has 2 more wrong askers than the host rules (4 vs 2).** The bar set in Exp 5
  was that the LLM becomes the default only when its wrong askers are no higher than the host
  rules', and that bar isn't met. I'm not moving it.
- **What's left is mostly the wrong voice on 1 s questions.** The plan is a voice-profile check
  of short guest-asked questions in 2f+ (automatic naming), which builds the profile matching
  anyway.
- **What a wrong asker costs:** answers are always credited to the diarized speaker of the answer
  turn, so a wrong asker mislabels who asked a question, never whose claim an answer is.

## Exp 8: how much does a short clip say about its speaker? (28 Dec 2026)

**Why:** the wrong askers left after Exp 7 are 0.5-1 s questions given to the wrong voice
(5WOTYJKKits 10:16, 16:12, 20:49). The plan was to check such a clip against the voices.
Speaker-embedding models are known to be weak on clips this short, so we measure before any
rule uses it.

**How:** `speakers embed-clips` (Mac) embeds each clip with the diarization pipeline's own
speaker-embedding model (`pipeline._embedding`), so clip vectors live in the same space as the
per-label voice embeddings stored per video. The clip is compared with every label of its video:
closest label, cosine, margin over the runner-up. Analysis is offline on the exports.

`data/clips/spans.json` (961 clips, 3 annotated episodes):
- **gold** (124): every human-annotated question turn; truth = the annotated speaker;
- **control** (630): clips of 0.5 / 1 / 1.5 / 2 / 3 / 5 s from the middle of long (>= 8 s)
  human turns, up to 10 turns per speaker per episode: accuracy against clip length;
- **exchange** (207): every question span of the host and LLM labelers' exchanges (rebuilt
  offline from the exports), to test a rule end to end with the `bench exchanges` scorer.

**Decision rule to test, fixed in advance:** for an exchange whose question is at most 3 s, if
the clip's closest label is not the asker's with a margin >= 0.10, the asker becomes the clip's
label when its cosine >= 0.5, else `unknown`. Adopt only if wrong askers fall without losing
right ones (unknown beats wrong, principle 4); then re-run the standing host-vs-LLM re-check.

### Result (Yash's run: 940 clips embedded, 21 too short; analysed offline by Claude)

**Clean speech: short clips identify the speaker well.** Control clips from the middle of long
single-speaker turns, closest label's name vs the true speaker:

| clip | accuracy | median cosine | margin >= 0.10: kept / accuracy |
|---|---|---|---|
| 0.5 s | 0.84 | 0.41 | 74% / 0.99 |
| 1.0 s | 0.93 | 0.60 | 92% / 1.00 |
| 1.5 s | 0.98 | 0.67 | 96% / 1.00 |
| 2.0 s | 0.99 | 0.72 | 99% / 0.99 |
| 3.0 s | 1.00 | 0.78 | 100% / 1.00 |
| 5.0 s | 1.00 | 0.85 | 100% / 1.00 |

The 5 s clips at 100% confirm the clip vectors and the stored per-label embeddings share one
space.

**Real questions: not when they're short.** The annotated question turns themselves:

| question length | n | accuracy |
|---|---|---|
| under 1 s | 5 | 0.00 |
| 1-2 s | 26 | 0.58 |
| 2-3 s | 15 | 0.93 |
| 3 s or more | 77 | 0.99 |

Of the 16 wrong short ones, 11 are heard as the neighbouring or overlapping speaker: quick
questions are spoken over the other person's tail or interrupt it, so the clip is mostly the
other voice. Most have a low cosine (median about 0.3) and margin, but not all: Ranbir is heard
for Nikhil at cosine 0.54 / margin 0.25 (5WOTYJKKits 29:16).

**End to end, the rule fixed in advance does nothing.** Offline, the exchanges reproduce Exp 7
exactly (host 87 / 2 / 0, LLM 99 / 4 / 1 right / wrong / unknown). With the rule (question <= 3
s, margin >= 0.10, cosine >= 0.5): identical. Variants (any question length, margin 0.20,
cosine 0.6): identical; the rule touches 3-6 exchanges, none of them scored. The remaining wrong
askers are 1 s questions inside or right after another speaker (clip evidence near zero: 0.8 s
at 16:12, cosine 0.17, margin 0.01) or spans that really are mostly the other voice.

**Decision: no voice-check rule for askers.** It costs a Mac step per episode and changes
nothing measured. The clip tool stays: clean clips of 1.5 s+ are reliable, which is what the UI
speaker check (play a clip, confirm a voice) and per-clip voice votes in naming need.

**Standing re-check (host vs LLM labeler), triggered by this step:** unchanged, host 87 / 2 / 0
(correct recall 0.70) vs LLM 99 / 4 / 1 (0.80). The LLM still has more wrong askers (4 vs 2), so
**host stays the default** (unknown beats wrong). Chunker side, from chunking Exp 4: turns_v1 on
LLM-labelled exchanges scored 0.778 hit@5 vs 0.815 on host-labelled ones (27 questions, within
noise), so the chunker gives no reason to switch either. Next trigger: non-Nikhil shows.

## Exp 9: non-speech labels (X1, 28 Dec 2026)

**Problem:** pyannote sometimes makes a "voice" out of overlapping speech, music or a stray mic.
vPvnzWoK24Q's SPEAKER_01: 164 fragments, 49 s, matches nobody (cosine 0.05-0.18). It became an
asker (21:03, 26:06), a naming candidate and a chunk speaker.

**First idea, rejected on the data:** "a label with no turn of 2 s or more". SPEAKER_01 has a
3.3 s turn, and real compilation guests have short longest turns (Kumar Birla 4.6 s, Elon Musk
5.3 s, A R Rehman 6.5 s), so no longest-turn threshold separates them.

**What separates them: the average raw turn.** All 38 voices of the 6 exported episodes:

| | average turn | overlap with others | longest turn |
|---|---|---|---|
| not a person (3): vPvnzWoK24Q SPEAKER_01 (crosstalk), O7O204wD82s SPEAKER_02 (intro music, no words), gml71dXrRO0 "Narrator" (13 s, probably Nikhil on another mic) | 0.25-0.37 s | 0.10-0.23 | 0.9-3.3 s |
| real people (35) | 0.88 s (Badshah) to 10.2 s | 0.00-0.14 | 4.6 s and up |

**Rule X1:** a label whose raw turns average under 0.5 s is non-speech, unless it is a verified
person. Its turns are dropped where turns are READ (exchanges, chunk speakers, turns_v2 chunks,
naming evidence; raw turns stay stored). Its words stay in the transcript and chunks, credited to
nobody. Slivers are not reassigned to the voice they overlap: that is the 1 s guess Exp 8 showed
voice can't make. `speakers show` marks it `non-speech`; `export-turns` lists it.

**Effect, offline (3 annotated episodes, strict scorer):**
- host labeler: 145 -> 138 exchanges, asker right / wrong / unknown 87 / 2 / 0 unchanged,
  precision 0.61 -> 0.64 (7 junk exchanges gone).
- LLM labeler: 17 prompts change (the dropped label no longer appears in passages), so its offline
  numbers are incomplete; it needs a real run (17 calls, about a cent).

**Confirmed on Yash's runs (28 Dec):** `speakers show` marks exactly the 3 voices non-speech
(vPvnzWoK24Q SPEAKER_01, gml71dXrRO0 SPEAKER_00 "Narrator" probable, O7O204wD82s SPEAKER_02);
no named person is touched.

**Standing re-check (X1 changes the runs), `bench exchanges`, strict scorer:**

| labeler | exchanges | asker right / wrong / unknown | correct recall | precision | cost |
|---|---|---|---|---|---|
| host, before X1 | 145 | 87 / 2 / 0 | 0.70 | 0.61 | free |
| **host, X1** | 138 | 87 / 2 / 0 | 0.70 | **0.64** | free |
| llm, before X1 | 159 | 99 / 4 / 1 | 0.80 | 0.65 | |
| **llm, X1** | 147 | 98 / 4 / 0 | 0.79 | **0.69** | 17 calls, $0.006 |

X1 removes junk exchanges for both labelers (7 and 12) and the one unknown asker, without
losing a right asker for host (llm loses 1, 99 -> 98). **Host stays the default:** the LLM still
has 4 wrong askers against 2. All 6 videos are back on host (503 exchanges, 656 turns_v2 chunks
rebuilt, 1,859 chunks re-tagged; report `20261228-111845_exchanges.md`).


**Risks:** 3 non-person examples; a co-host who only says "right" / "yes" could average under 0.5
s and lose those words (acceptable: they carry no claims; unknown beats wrong). Re-check the
threshold on the non-Nikhil shows.

## Exp 10: roles per voice (2g v1, 28 Dec 2026)

**Signals measured on the 6 exported episodes** (smoothed speech turns, X1 applied). A hand-off:
a run answered by another voice for at least 10 s and twice as long (R4).

| episode | host's share of hand-offs | runner-up | ratio |
|---|---|---|---|
| -HkBwSazZsM (5-person panel) | Nikhil 0.41 | Varun Mayya 0.19 | 2.2 |
| 5WOTYJKKits (compilation) | Nikhil 0.59 | Badshah 0.19 | 3.1 |
| CoolKWgGMiE (compilation) | Nikhil 0.62 | Nilekani 0.12 | 5.2 |
| gml71dXrRO0 (two guests) | Nikhil 0.62 | Henning Rath 0.23 | 2.7 |
| O7O204wD82s (one-on-one) | Nikhil 0.89 | Vinod Khosla 0.11 | 8.1 |
| vPvnzWoK24Q (one-on-one) | Nikhil 0.85 | Nikesh Arora 0.12 | 7.1 |

Speaking share is useless for the host (Nikhil holds 15-30%; Vinod Khosla 83%, Nikesh 84%).
Narrators can't be told from short guests by behaviour (the panel's played clip: 2% of the
speech, 3 hand-offs, like Badshah), so role voices come from their names only.

**Rules G1-G6** (`raven.speakers.roles`): non-speech -> none; a role name -> role_voice; the
`channel_hosts` registry -> host / co-host; else the hand-off leader with share >= 0.35 and
>= 2x the runner-up -> host; other voices with >= 3% of the speech -> guest once there is a host;
everything else unknown (a show with no clear host gets no roles rather than guessed ones).

**Result (gold: Nikhil host, narrators role_voice, the panel's video clip and X1 labels none,
everyone else guest):** behaviour alone 36 right / 0 wrong / 2 unknown (99.2% of speaking time
right); with Nikhil in the registry, the same. The 2 unknown: the panel's video clip (2% of the
speech: correct to leave) and Badshah (2.99% of the speech, just under 3%).

**Caveats, stated plainly:**
- The thresholds (0.35, 2x, 3%) were set after looking at these 6 episodes. The panel's 2.2x is
  close to the 2x line.
- All 6 are Nikhil Kamath's shows: one host, no co-host. Co-hosts come only from the registry
  until a co-hosted show is annotated; recurrence across a channel's episodes is deferred until
  channels have enough diarized episodes.
- Both belong to the non-Nikhil re-check.

**Stored:** `video_speakers.role / role_confidence / role_signal` (migration 0008) and the
`channel_hosts` registry. Roles refresh with diarize, set-name, `name`, `auto-name --apply`
and `speakers exchanges`; `speakers roles` recomputes them on demand. The exchanges' host (R4,
`video_host`) now prefers a registry host.

**Confirmed on Yash's database (28 Dec),** with Nikhil Kamath in the registry: `videos=6
voices=38: guest 24, host 6, none 3, role_voice 3, unknown 2`, voice for voice as offline. Nikhil
is host by `registry` everywhere, including the two episodes where his name is only probable (by
voice). The 2 unknown: Badshah (2.99% of the speech) and the panel's played clip.

## Exp 11: exchanges on the first non-Nikhil show (29 Dec 2026)

**Setup:** the Raj Shamani reference (`YRCwfsryyLg`, diarization Exp 4) carries 62 question
labels drafted by me (60 Raj, 2 Bhavesh; 18 follow_up, 18 challenge, 14 qa, 12 leading; 13 low
confidence, 3 in the teaser). **Not reviewed by Yash** (he chose to skip the 17-item review in
`bench/diarization/question_review.md`). Host labeler only; Yash's run:
`bench/results/20261229-231509_exchanges.md`.

**Result (host rules)**

| episode | gold | exchanges | found P / R | asker right / wrong / unknown |
|---|---|---|---|---|
| 5WOTYJKKits | 41 | 42 | 0.52 / 0.54 | 20 / 2 / 0 |
| CoolKWgGMiE | 26 | 32 | 0.66 / 0.81 | 21 / 0 / 0 |
| **YRCwfsryyLg** | 62 | 32 | **0.91 / 0.47** | **29 / 0 / 0** |
| vPvnzWoK24Q | 57 | 64 | 0.72 / 0.81 | 46 / 0 / 0 |
| all | 186 | 170 | 0.69 / 0.63 | 116 / 2 / 0 |

**What I read from it**
- **No wrong askers on the new show:** every exchange the host rules build has Raj as the asker,
  and he is (29 / 29). The credibility side holds on a second channel.
- **Recall is low (0.47):** the 33 missed gold questions are spread over all kinds (11
  follow_up, 8 leading, 7 qa, 7 challenge) and are shorter (median 4.2 s vs 7.0 s found); this
  host asks in quick bursts, which the host rules (and pyannote, Exp 4) under-split. A missed
  exchange costs chunk context (the question isn't carried with its answer), not a wrong name.
- The gold here is unreviewed and the convention is finer than the Nikhil files (interjections),
  so the recall is a floor, not a comparison.

**Decision (Yash, 29 Dec):** host rules stay; the LLM labeler re-run for this trigger and the
label review are deferred to after the MVP (`CLAUDE.md`, "Standing decision to re-check").
