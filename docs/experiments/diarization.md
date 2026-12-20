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
