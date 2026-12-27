# Automatic naming experiments (step 2f+)

Rules N1-N3 are in `raven/speakers/naming.py`. The evaluation is `raven speakers eval-naming`.
For each exported episode (`speakers export-turns`), voice profiles are built from the OTHER
episodes' verified voices only, the episode is named as if no one had named it, and the result
is scored against its verified names by speaking time: right / wrong / unnamed. Bar: about 95%
right and no confident wrong names.

## Exp 1: voice only, the 3 annotated episodes (26 Dec 2026)

Run offline from Yash's export with `--no-llm`.

| episode | named right | wrong | unnamed |
|---|---|---|---|
| 5WOTYJKKits | 19% | 0% | 81% |
| CoolKWgGMiE | 17% | 0% | 83% |
| vPvnzWoK24Q | 16% | 0% | 84% |
| **all** | 17% | 0% | 83% |

- **Only Nikhil recurs across these episodes,** so voice can only name him. It does so every time,
  at cosine 0.92-0.95, and nothing else comes close: the highest cross-person similarity is 0.42
  (Badshah vs A R Rehman). Threshold 0.70 with a 0.15 margin has plenty of room.
- **Nobody is wrongly named by voice.** The other 83% of speaking time is one-off guests and
  narrators, which is the LLM's job (N2).
- **Caveat:** one recurring voice isn't a test of the threshold. Annotating a non-Nikhil show with
  a recurring host would make it one.

## Exp 2: voice + LLM (N1-N3), gpt-4.1-mini (26 Dec 2026)

Yash ran `raven speakers eval-naming`: 3 calls, $0.003 (`bench/results/20261226-201559_naming.md`).

| episode | named right | wrong | unnamed |
|---|---|---|---|
| 5WOTYJKKits (marriage compilation) | 53% | 0% | 47% |
| CoolKWgGMiE (AI compilation) | 51% | 0% | 49% |
| vPvnzWoK24Q (one-on-one) | **100%** | 0% | 0% |
| **all** | **77%** | **0%** | 23% |

Named by the LLM: Martin Escobari, Ranbir Kapoor (at exactly the 0.80 bar), KL Rahul, Elon Musk,
Yuval Noah Harari, Ajay Banga, Nikesh Arora, and two narrators. Nikhil was named by voice in all
three episodes.

**What I read from it**
- **No wrong names anywhere,** which is the property that matters (unknown beats wrong). The bar
  of no confident wrong names holds; the 95%-right target does not (77%).
- **The one-on-one is fully named:** host by voice, guest from the title.
- **The compilations are half named:** guests the title, description and chapters don't name
  stay unknown (Nirupa, Bhakti, Ghazal, Diipa, Badshah, Kumar Birla; LeCun, Dario, Aravind,
  Nilekani, Rehman). That is the grounding rule working, not a failure.
- **How compilations get named:** a Stitch'd compilation reuses clips from full WTF episodes,
  and each of those is a one-on-one that names its guest from the title (100% here). Once those
  episodes are ingested and their guests verified, the voice profiles name the compilation's
  clips (N1). Ingest order matters: full episodes before compilations.
- **Policy:** probable names do not feed voice profiles. Only verified names do (V1), so one
  wrong LLM guess can't spread by voice. A probable name becomes verified through the UI
  speaker check (or, later, a promotion rule we measure first).

## Exp 3: titles that name companies, not people (27 Dec 2026)

The trigger is Yash's new episode gml71dXrRO0, "The Battery Everyone Uses Is The One They'd
Never Build | EnerVenue x HiNa | WTF are Batteries?". The title names two companies, not their
representatives, and the system must find the people's actual names rather than trust the
title. N2 now gives the model more evidence:
- the **opening 3 minutes** as a speaker-tagged passage, where hosts introduce guests ("joining
  me is ... from EnerVenue");
- per voice, its **first two runs** (self-introductions) and its two longest;
- **what was said to it just before it spoke**, for its first five runs ("Jaap, how did
  EnerVenue start?").

The prompt now says titles often name companies, brands or shows, and asks for the person's own
name, never a company's (null if only the company is known). Grounding is now per voice and
word by word: every word of the name must appear in that voice's evidence (title, description,
chapters, opening, its own lines, what was said to it). Prompts grow from about 2k to 3.4k
words, still a fraction of a cent.

### Result on gml71dXrRO0 (Yash's run)

| label | name | how | confidence | check against the transcript |
|---|---|---|---|---|
| SPEAKER_02 | Henning Rath | LLM | 0.90 | right: "I'm the CEO of EnerVenue" (35:17); answers "Henning, would you like to try?" (10:04) |
| SPEAKER_03 | Tang Kun | LLM | 0.90 | right: "So my name is Kun Tang" (5:25), after "go next, Tang?" |
| SPEAKER_01 | Nikhil Kamath | voice | 0.94 | right |
| SPEAKER_00 | Narrator | LLM | 0.80 | doubtful: 13 s, its only line is "Thank you both, Tang and Henning, for doing this." (1:55), which sounds like Nikhil on another mic; cosine to his voice is only 0.13. Harmless: a role name, no claims hang on it |

Neither guest got a company name. "Rath" is said nowhere in the transcript; the surname comes
from the description ("Henning Rath, who runs EnerVenue"), tied by the CEO line.

### Result on the 3 annotated episodes (Yash's eval-naming): a regression

| episode | right | wrong | unnamed |
|---|---|---|---|
| 5WOTYJKKits | 35% | 10% | 55% |
| CoolKWgGMiE | 44% | 10% | 46% |
| vPvnzWoK24Q | 100% | 0% | 0% |
| **all** (was 77 / 0 / 23) | 71% | **5%** | 24% |

The two wrong names, from the cached answers:
- **5WOTYJKKits SPEAKER_03 "Bhakti Goenka"** (truth Bhakti Modi). The model gave the same name
  to two voices; word-by-word grounding passed it because "Bhakti" and "Goenka" each appear
  somewhere. The name itself appears nowhere.
- **CoolKWgGMiE SPEAKER_00 "Ajay Banga"** (truth Yann LeCun). A compilation. The voice holds the
  chapter "AI in the developing world", and Ajay Banga is in the description. Nothing in the
  transcript ties him to this voice. Elon Musk and Yuval Noah Harari were right on the same
  kind of evidence, so it is luck, not a signal.

Root cause: the description is shared by every voice, so "grounded in the evidence" never
distinguished which voice a listed guest is.

### Fix: phrase grounding + N4 voice links

- **Phrase grounding**: the name must appear as a phrase (either order: "Kun Tang" grounds
  "Tang Kun").
- **N4 voice link**: from the whole episode, never sent to the model, count capitalised words
  that tie a voice to a name:
  - it introduces itself ("my name is ...", "I'm ...");
  - a name said *to* it right before it speaks ("Henning, would you ...", "... go next,
    Tang?"; not "Henning's bet");
  - a chapter where it holds >= 30% of the speech has the word in its title.
  The voice must have strictly more hits for the name than any other voice. A tie or nothing
  means "to check": printed, scored as unnamed, never written. Exception: the one unnamed
  non-role voice with >= 10% of the speech needs no link (a one-on-one's title names it).

Re-scored from the cached model answers (same prompt, no new calls), and confirmed by Yash's
run (`bench/results/20261227-160756_naming.md`, identical):

| episode | right | wrong | unnamed | to check: right / wrong |
|---|---|---|---|---|
| 5WOTYJKKits | 35% | 0% | 65% | 0 / 0 |
| CoolKWgGMiE | 17% | 0% | 83% | 2 / 1 |
| vPvnzWoK24Q | 100% | 0% | 0% | 0 / 0 |
| **all** | 64% | **0%** | 36% | 2 / 1 |

gml71dXrRO0 keeps both guests (Tang by self-intro and hand-off, Henning by hand-off), and a
swap of the two fails the link check.

Trade-off: compilation guests drop to "to check" (Elon and Yuval included). That's intended:
their names should come from voice profiles once the full episodes are ingested (N1), or from
the UI speaker-check modal, not from a guess that was wrong one time in three here.

Risk to watch: the narrator's intro starts with the guest's name ("Nikesh Arora. Oh, boy..."),
so the narrator could be proposed as the guest. N3 lets only the surest voice take a name, but
it needs checking.
