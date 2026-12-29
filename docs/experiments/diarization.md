# Diarization experiments

Each entry scores pyannote against a human reference (`bench/diarization/<video_id>.json`).
DER = (missed speech + false alarm + confusion) / reference speech, 0.25 s collar, best
label -> name mapping (rules in `src/raven/speakers/evaluate.py`).

## Exp 1: first episode, raw vs merged turns (20 Dec 2026)

**Setup**
- Episode: "How Much Should We Trust AI? | Elon Musk, Yuval Noah Harari & More | Stitch'd"
  (`CoolKWgGMiE`, 43.8 min). A compilation of 8 interviews plus an AI narrator: 10 voices,
  recorded in different rooms.
- Reference: I went through the whole episode and labelled 77 turns by person (42.1 min of speech).
- Hypothesis: `pyannote/speaker-diarization-community-1` on my Mac, about 8 min including the
  first model load. Turns exported from `diarizations`.

**Result**

| turns used | turns | DER | missed | false alarm | confusion |
|---|---|---|---|---|---|
| raw pyannote | 749 | 0.173 | 0.143 | 0.017 | 0.013 |
| merged, gaps <= 0.5 s | 549 | 0.150 | 0.119 | 0.017 | 0.014 |
| **merged, gaps <= 1.0 s** | 356 | **0.097** | 0.066 | 0.018 | 0.014 |
| merged, gaps <= 2.0 s | 277 | 0.062 | 0.028 | 0.019 | 0.015 |

Per person (merged at 1.0 s): coverage = share of their speech given to their label, purity =
share of the label that really is them.

| person | label | minutes | coverage | purity |
|---|---|---|---|---|
| Yuval Noah Harari | SPEAKER_04 | 8.2 | 0.95 | 0.99 |
| Nikhil Kamath | SPEAKER_06 | 6.9 | 0.88 | 0.94 |
| Aravind Srinivas | SPEAKER_05 | 6.2 | 0.93 | 0.97 |
| Nandan Nilekani | SPEAKER_08 | 4.3 | 0.89 | 0.96 |
| Yann LeCun | SPEAKER_00 | 4.3 | 0.98 | 0.99 |
| Elon Musk | SPEAKER_03 | 3.3 | 0.85 | 0.96 |
| Ajay Banga | SPEAKER_07 | 3.2 | 0.96 | 0.98 |
| A R Rehman | SPEAKER_09 | 2.3 | 0.84 | 0.88 |
| Dario Amodei | SPEAKER_02 | 1.6 | 1.00 | 0.98 |
| AI Narrator | SPEAKER_01 | 1.1 | 0.90 | 0.98 |

**What I read from it**
- **pyannote found exactly the 10 voices, and almost never mixes people up**: confusion is 1.4%
  whatever the smoothing. Every person maps to their own label, with purity 0.88-0.99.
- **Most of the raw error is pauses, not mistakes.** pyannote ends a turn at every breath; I
  labelled whole turns. Merging same-speaker turns separated by short silences (with no one
  else speaking in between) cuts missed speech from 14.3% to 6.6% at 1 s and 2.8% at 2 s, with
  false alarm barely moving (1.7% -> 1.9%).
- **Chosen: merge gaps up to 1.0 s, applied when turns are read** (raw turns stay stored). 2 s
  scores better here but this is one episode; 1 s is the safer default until more episodes are
  annotated, especially for quick back-and-forth exchanges.
- Nikhil's coverage (0.88) is lower than the guests': he speaks in many short turns (37 in the
  reference), the hardest case for both boundary tolerance and smoothing. A R Rehman's purity
  (0.88) is the lowest: some of Nikhil's lines in their conversation went to his label.
- The rank order of speaking times looked like a clean one-to-one match before scoring, but
  guessing labels from durations would have swapped Nandan Nilekani and Yann LeCun, and Elon Musk
  and Ajay Banga. Names have to come from the mapping, not from durations.

**Caveats:** one episode, one annotator, a compilation with very different recording rooms
(easier to tell voices apart than two people in one studio).

**Next:** name this episode's voices from the reference (verified), which also creates the first
voice profiles; annotate a second episode with two people in one room to test the harder case.

## Exp 2: three episodes, MP3 audio (25 Dec 2026)

**Setup**
- Two more episodes annotated by me, both fetched as the new 48 kbps mono MP3:
  - "Do You Need Marriage to Be Happy? | Ranbir Kapoor, KL Rahul & More | Stitch'd"
    (`5WOTYJKKits`, 33.9 min, 122 turns, 13 people incl. a narrator).
  - "From Ghaziabad to Silicon Valley: Nikhil Kamath x Nikesh Arora | People by WTF | Ep. 11"
    (`vPvnzWoK24Q`, 82.2 min, 146 turns): **two people in one studio**, the harder case.
- Same settings: `community-1`, merge gap 1.0 s, collar 0.25 s.
  Report: `bench/results/20261225-150546_diarization.md`.

**Result**

| episode | people | raw DER | merged DER | missed | false alarm | confusion |
|---|---|---|---|---|---|---|
| CoolKWgGMiE (Stitch'd, AI) | 10 | 0.173 | **0.097** | 0.066 | 0.018 | 0.014 |
| 5WOTYJKKits (Stitch'd, marriage) | 13 | 0.231 | **0.150** | 0.097 | 0.023 | 0.030 |
| vPvnzWoK24Q (2 people, one studio) | 3 | 0.173 | **0.083** | 0.055 | 0.010 | 0.018 |

Nikhil Kamath across the three (coverage / purity): 0.88 / 0.94, 0.82 / 0.87, 0.87 / 0.94.

**What I read from it**
- **The merge gap holds up on new episodes.** Merging pauses <= 1 s cuts DER by 8-9 points
  on every episode, and confusion stays low (1.4-3.0%). Missed speech is still the biggest part.
- **The two-person studio episode is the best one (8.3%)**, though I expected it to be the
  hardest: Nikesh Arora gets 0.94 coverage and 0.99 purity over 67 minutes. Two very different
  voices with long turns are easy; the compilations, with many short clips, are harder.
- **MP3 at 48 kbps works**: no drop compared with the FLAC episode. Disk: 12 MB for 34 min and
  30 MB for 82 min (about 21 MB/hour) vs 98 MB for 44 min as FLAC.
- **Nikhil is consistently the weakest main speaker** (coverage 0.82-0.88, purity 0.87-0.94):
  short questions and interjections, often overlapping the guest. That is exactly the part
  `turns_v1` and `exchanges` depend on (the question), so question detection must tolerate
  ~10-15% of his speech landing on the wrong label or none.
- **Very short speakers are lost.** In 5WOTYJKKits, two people with a few seconds each (Irfan
  Razack, Shantanu Deshpandey) got no label, and Badshah (0.8 min) is at 0.70 coverage /
  0.74 purity. Anything under ~1 minute is unreliable; fine for retrieval, worth knowing.
- **Narrator naming is inconsistent across files** ("AI Narrator" vs "Narrator"). The same
  name must mean the same voice, or voice profiles merge different voices or split one.

**Caveats:** three episodes, one annotator, all from Nikhil Kamath's channels.

**Next:** fix narrator names; check that Nikhil's three voice samples are close to each other
(voice matching across episodes); then exchanges and `turns_v1`.

## Exp 3: voice profiles across episodes, and the first real exchanges (25 Dec 2026)

**Voice profiles** (`raven speakers profiles`, after `rebuild-profiles` dropped the narrators):

| person | samples | mean cosine between own samples | nearest other person (cosine) |
|---|---|---|---|
| Nikhil Kamath | 3 | **0.92** | Badshah (0.34) |
| everyone else | 1 | - | 0.19-0.50 |

- **Nikhil's voice is very stable across three different episodes and setups** (0.92), and the
  closest *other* voice is far away (0.34; the closest pair of different people overall is 0.50,
  Kumar Birla / Ranbir Kapoor). So matching a new episode's labels to known people by cosine is
  realistic: a threshold around 0.7-0.75 sits well between "same person" and "different people".
  One person with 3 samples is thin evidence; the threshold gets re-checked as more people repeat.

**First real exchanges** (`speakers exchanges --show --video vPvnzWoK24Q`, pyannote turns):

- **Bug: the guest was picked as host.** Every exchange read `Nikesh Arora -> Nikhil Kamath`.
  The rule "host = most runs" works on my clean annotation, but pyannote cuts Nikesh's long
  answers at every 2-second "right, right" from Nikhil, so Nikesh ended up with the most runs.
- A "shortest median run" rule failed too, on CoolKWgGMiE: A R Rehman's voice is split into many
  1-2 s fragments there (median 1.7 s), so he looked like the host.
- **Fix:** the host is the channel's own person when they speak ("Nikhil Kamath" in the channel
  name), else whoever most often hands the floor over (their run is followed by someone talking
  at least 10 s and twice as long). On pyannote's CoolKWgGMiE turns this picks Nikhil
  (19 hand-offs vs 9 for the next); on all three annotations too.
- An extra unnamed label (SPEAKER_01) shows up among the answerers on vPvnzWoK24Q; it is likely a
  split-off part of a known voice. Voice matching should absorb it later.

**Next:** re-run `speakers exchanges` and re-chunk `turns_v1` with the fix; then podcast golden
questions and turns_v1 vs pause_v1.

## Exp 4: first non-Nikhil show, Raj Shamani (29 Dec 2026)

**Setup**
- "How Credit Scores Shape Your Financial Future | Bhavesh Jain | FO606 Raj Shamani"
  (`YRCwfsryyLg`, 59 min, two people in one studio, auto captions only, no chapters).
- Annotated blind by Yash in the annotation tool (126 turns), then reviewed against pyannote and
  the captions' `>>` marks: he confirmed 10 interjections by ear and moved 4 boundaries; 2 more
  fixes come from captions + pyannote (Raj's teaser question at 0:52, Bhavesh's "Thank you for
  having me" at 58:40). Final: 148 turns, `spans` for teaser / channel promo / intro / outro.
- **Convention change:** short interjections that carry an answer, a claim or a question are now
  their own turns ("Phone.", "So not change, just continue."); bare backchannels are not. The
  Nikhil references keep the old convention, so this file has more short turns than they do.
- Report: `bench/results/20261229-231434_diarization.md` (Yash's run).

**Result**

| episode | raw DER | merged DER | missed | false alarm | confusion |
|---|---|---|---|---|---|
| YRCwfsryyLg (Raj Shamani, 2 people) | 0.156 | **0.090** | 0.035 | 0.004 | 0.051 |

Bhavesh Jain 43.3 min, coverage / purity 0.956 / 0.969; Raj Shamani 14.3 min, 0.785 / 0.949.

**What I read from it**
- **In line with the Nikhil episodes** (merged DER 0.083-0.150), with the lowest missed speech so far.
- **Confusion (5.1%) is higher, and about 2.2 points of it is the split host:** pyannote put Raj's
  to-camera parts on their own label (SPEAKER_01, ~77 s). The one-to-one label -> person mapping
  counts that label as confusion although naming fixes it (naming Exp 5, `--same-person`).
  Without it, confusion is ~3% and Raj's coverage ~0.87, like Nikhil's (0.82-0.88).
- **The host's quick questions are the weak spot on both shows.** pyannote has no change within
  2 s of 61 of the reference's 139 speaker changes (83 within 1 s); most are Raj's short
  questions and interjections. Answers (the guest's long turns) are attributed well.
- **The captions' `>>` marks find almost all of those misses but are too noisy to act on alone**
  (offline, against this reference): 60 of the 61 misses have a `>>` within 2 s, but only 69 of
  the 224 `>>` marks away from a pyannote change are real changes (precision 0.31). A rule
  splitting at every `>>` would be wrong ~70% of the time; `>>` can only say where to look.
- **Caption mishears touch naming:** "Suraj" for "So Raj" (24:35), "Rajesh" for "Raj is" (40:54).
  The vocative signal (N4) misses those, and an LLM could propose "Suraj" as a person.

**Caveats:** one episode, one annotator; the 2 caption-based fixes are not confirmed by ear.

**Decision (Yash, 29 Dec): Phase 2 is closed for the MVP.** What users see is answer quality,
citation timestamps and who said a quoted claim; the remaining errors are mostly the host's
short questions. Post-MVP: `>>`-guided splits (with a second check), a name-based attribution
score next to DER, ad-read detection.
