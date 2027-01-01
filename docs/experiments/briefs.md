# Episode brief experiments

Briefs (`raven.briefs`, MVP launch L1): a headline, 6 cited points and 5 suggested questions per
episode, built at ingestion. Every point passes the citation validator; every suggested question
is answered once by the agent and dropped if it abstains.

## Exp 1: first real briefs, `brief_v1` (31 Dec 2026, Yash's run)

**Setup:** three episodes: `5WOTYJKKits` (Stitch'd compilation, 13 people, 34 min),
`YRCwfsryyLg` (Raj Shamani x Bhavesh Jain, 59 min), `5H0IvIbBVx8` (Raj Shamani x Santo Ficili,
82 min). gpt-4.1-mini, pre-answering on.

| episode | sections read | points drafted | valid | salvaged (quote removed) | dropped | questions kept | cost |
|---|---|---|---|---|---|---|---|
| 5WOTYJKKits | 13 / 13 | 36 | 17 | 17 | 2 | 5 / 5 | $0.033 |
| YRCwfsryyLg | 7 / 7 | 21 | 15 | 6 | 0 | 5 / 5 | $0.034 |
| 5H0IvIbBVx8 | 12 / 12 | 36 | 19 | 17 | 0 | 5 / 5 | $0.051 |

Total $0.117, about $0.04 an episode.

**What I read from it (Yash's `brief show` of 5WOTYJKKits):**
- **The points are right and well spread:** 6 people over the 34 minutes, each credited to the
  right person, two of them Nikhil's own answers that retrieval used to miss (retrieval Exp 3).
- **Quotes are too long:** two quotes run 60-70 words (the prompt asks for at most 25), and caption
  artefacts like ". two, three" show. They are verbatim, so the validator passes them; they just
  read badly on a card.
- **The suggested questions repeat the points one for one** (Nirupa, KL Rahul, Nikhil, Ghazal,
  Nikhil): the viewer already has those answers. Some join two questions with "and".
- **Half the drafted quotes are inexact** (34 of 72 salvaged): the section prompt's "copy exactly"
  is ignored as often as in answers (agent Exp 6). Salvage keeps the points, so coverage is fine.

**Change (`brief_v2`):** the pick prompt asks for questions that reach what the points leave out
(other people, topics, the reasons behind a point), one thing each; quotes over 30 words are
dropped from a point (its citation stays). The section prompt is unchanged, so a rebuild re-pays
only the pick and the pre-answers. Exp 2 = the same three episodes rebuilt.

## Exp 2: `brief_v2` rebuild (31 Dec 2026, Yash's run, `--redo`)

**Setup:** the same three episodes; section calls came from the LLM cache (section prompt
unchanged), so only the pick and the pre-answers were paid.

| episode | points | questions kept | valid | salvaged | drafted | cost |
|---|---|---|---|---|---|---|
| 5WOTYJKKits | 6 | 4 / 5 (1 dropped: agent abstained) | 30 | 5 | 36 | $0.0085 |
| YRCwfsryyLg | 6 | 5 / 5 | 18 | 3 | 21 | $0.0173 |
| 5H0IvIbBVx8 | 6 | 5 / 5 | 34 | 2 | 36 | $0.0156 |

Total $0.041 for the three.

**What I read from it (`brief show` of 5WOTYJKKits):**
- **The questions now complement the points:** they ask about Bhakti Modi, Ghazal / Varun,
  Martin Escobari and Nikhil / Kiran, people and topics the 6 points don't cover. One question
  each, no "and". The pre-answer step did its job once: a question the agent couldn't answer from
  the video was dropped rather than shown.
- **Far fewer salvages** (5 / 3 / 2, was 17 / 6 / 17), but for the wrong reason: most quotes were
  over 30 words, so the cap removed them *before* the validator saw them. The validator had
  nothing inexact left to catch.
- **So the 5WOTYJKKits points carry no quotes at all.** A card without the speaker's own words is
  weaker evidence; the cap was too blunt.

**Change (code only, prompt unchanged so still `brief_v2`):** a quote over 30 words is now cut to
its leading whole sentences that fit (`trim_quote`). A leading stretch of a verbatim quote is
itself verbatim, so it still passes V3; a mid-sentence cut never happens. If even the first
sentence is over 30 words (or the caption has no punctuation), the quote is dropped as before.
Exp 3 = rebuild with `--redo` (section calls cached again, so cost is the pick and pre-answers
only) and count how many points keep a quote.

## Exp 3: long quotes trimmed, not dropped (1 Jan 2027, Yash's run, `--redo`)

**Setup:** same three episodes, same prompts (`brief_v2`). Only the code changed: a quote over 30
words is cut to its leading whole sentences (`trim_quote`). Section calls and pre-answers came
from the cache.

| episode | points | questions kept | valid | salvaged | drafted | cost |
|---|---|---|---|---|---|---|
| 5WOTYJKKits | 6 | 4 / 5 | 25 | 9 | 36 | $0.0053 |
| YRCwfsryyLg | 6 | 5 / 5 | 15 | 6 | 21 | $0.0046 |
| 5H0IvIbBVx8 | 6 | 5 / 5 | 26 | 10 | 36 | $0.0039 |

Total $0.014 (Exp 2: $0.041; this time the pre-answers were cached too).

**What I read from it (`brief show` of 5WOTYJKKits):**
- **Quotes are back: 5 of the 6 points carry one** (Exp 2: none), each under 30 words and
  validated against the speaker's own lines.
- **Salvages went up again** (9 / 6 / 10, Exp 2: 5 / 3 / 2). That is the trimmed quotes now
  reaching the validator: the inexact ones are caught and removed, the point kept. Every quote
  shown is still verbatim.
- **Same headline, points and questions** otherwise; the pick saw the same candidates.
- **Small blemishes:** a stray caption dot (`kids, . two, three`); one quote ends on a weak fragment
  (`I cannot. I'm not able to.`) because auto-caption sentence ends are rough; one ends with "...",
  which the model added (the words before it are verbatim; it reads as "cut here", so I left it).

**Change:** stray punctuation-only tokens are removed from a quote (`tidy_quote`), before the
trim, so they don't count as sentence ends either. Words are untouched and the validator ignores
punctuation, so quotes stay verbatim. Briefs are good enough for the MVP; next is showing them on
the episode page.

## Change (1 Jan 2027, not measured yet): parallel calls

The first real add-a-video job spent 2 min 20 s on its brief (`docs/experiments/ingest-jobs.md`),
all of it waiting on LLM calls made one after another. Now the section calls go out 6 at a time
(`brief_parallel`), in waves, and the suggested questions are pre-answered 6 at a time, each with
its own agent and database session. The cost guard is checked between waves, so a brief can
overshoot `brief_max_cost_usd` by at most one wave of calls. The brief itself is the same: results
are put back in section order (a test builds one brief both ways and compares). To measure: the
brief stage's time on the next real job, or `raven brief build --video ID --redo --no-preanswer`
on an episode whose section prompts aren't cached.
