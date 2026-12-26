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
