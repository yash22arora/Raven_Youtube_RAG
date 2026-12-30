# Phase 3 guide: the citation validator

This guide is for you, Yash. Phase 3 builds a retrieval agent that answers a question and cites
where each claim comes from. Everything is built except one function, the citation validator,
which is yours: `validate()` in `src/raven/answers/validate.py` (look for `TODO(yash)`). It is
the part that makes "grounded" a guarantee instead of a hope, so it is the part worth writing
yourself.

Contents

1. What the validator does
2. Why it matters
3. The data it works on
4. The six rules, in plain words
5. Edge cases
6. The tests and what each one covers
7. Hints (not the solution)
8. How to run it

---

## 1. What the validator does

The agent drafts its answer as **claims**. Each claim has one or more **citations**: a video, a
start and end second, optionally the person the words are credited to, and optionally an exact
quote.

```python
Claim(
    id=2,
    text="Bhavesh Jain called it a myth",
    citations=[
        Citation(
            video_id="YRCwfsryyLg",
            start=896.8,
            end=904.8,
            speaker="Bhavesh Jain",
            quote="It's very similar to you saying that I am checking my weight ...",
        )
    ],
)
```

`validate(claims, evidence)` checks every claim against the **evidence**: the stretches of
transcript the agent actually read, with each caption line labelled with who said it. It returns
one verdict per claim: `ok`, plus a list of issues (`V1` ... `V6`). The agent uses the verdict
to repair the draft once, then drops the claims that still fail.

It is plain Python on dataclasses: no database, no network, no LLM. That is why it can be
tested exactly.

## 2. Why it matters

An LLM happily writes a quote that is almost right, cites a minute that does not contain it, or
puts a host's question in a guest's mouth. In a project whose whole point is "who said what,
when", each of those is a credibility failure. A prompt that says "quote exactly" lowers the
rate; only a check removes it. After `validate`, every quote shown to a user is verbatim, from
the minute cited, from the person credited.

## 3. The data it works on

```python
Citation(video_id, start, end, speaker=None, quote=None)
Claim(id, text, citations)
Evidence(video_id, start, end,
         segments,      # caption lines in [start, end]: Segment(text, start, duration)
         speakers,      # one name per segment; None = an unnamed voice (or silence)
         attribution,   # name -> "verified" | "probable" | "unknown"
         exchanges)     # ExchangeView(asker, answerers, kind, question_start, question_end, ...)
Issue(code, detail)   ClaimVerdict(claim_id, ok, issues)
```

`speakers[i]` belongs to `segments[i]`. It comes from the diarized turns, never from a guess, and
an unnamed voice is `None`, never a label like `SPEAKER_03` (`answers/evidence.py` builds all of
this; you do not touch it). Several `Evidence` objects can cover the same video (the agent made
several tool calls); a citation can be backed by any of them.

## 4. The six rules, in plain words

A claim fails when any rule below holds for it. **Return every failing rule**, not the first;
the repair step shows all of them to the model.

- **V1, no citation.** A claim with an empty `citations` list. Nothing else to check.
- **V2, cites something that was not retrieved.** A citation must overlap one of the evidence
  spans of the same video. `tolerance` (2 s) is slack on each side of the span, because a model
  rounds its timestamps. Other video, or far outside the span: V2.
- **V3, the quote is not in the captions.** Normalise both the quote and the cited caption text
  (lowercase; remove punctuation, `>>` and `[music]`-style tags; collapse whitespace; join the
  neighbouring caption lines into one text), then the quote must be a contiguous run of words in
  it. One changed word fails. The cited caption text is the evidence segments that overlap the
  citation's span.
- **V4, the quote is credited to the wrong person.** If a citation has both a quote and a
  speaker, the evidence segments holding the quote must all be labelled with that speaker. A
  quote that crosses a change of speaker has no single owner, so it fails whoever it is credited
  to. (Attribution principle 1: words are credited from the diarized turn they sit in.)
- **V5, a name that may not be shown.** A credited name must be `verified` or `probable` in
  `Evidence.attribution`. `unknown`, or a name the evidence has never heard of, fails. ("Unknown
  beats wrong", principle 4.)
- **V6, the asker's words credited to the answerer.** In an exchange of kind `leading`, the asker
  states a claim and the answerer only agrees ("So it doesn't affect my credit score at all,
  right?" "No, it doesn't."). Words inside that exchange's question span must not be credited to
  an answerer; the answerer "agreed with the framing" (principle 3). This is the rule that
  needs `Evidence.exchanges`, and it can fire even when the diarization labels the words as the
  answerer's (it did, on this very episode: pyannote put Raj's leading question under Bhavesh).

## 5. Edge cases

- **Quotes crossing line breaks.** A quote often spans two or three caption lines, and a line
  can end mid-sentence. Join the lines before looking for the quote; do not search line by
  line.
- **Normalise both sides the same way.** Whatever you do to the quote, do to the captions. The
  `>>` marker (a speaker change in auto-captions) and `[music]` / `[applause]` tags should not
  stop a match, and neither should "Don't" vs "Dont" if you strip punctuation consistently.
- **Numbers.** "22.5 lakh crore" in the captions and "22.5 lakh crores" in a quote differ by
  one letter: that is a changed word, V3 should fail it. Do not add fuzzy matching to be
  forgiving; a looser check is the whole risk this function exists to remove. If you want
  numbers handled ("22.5" vs "22 point 5"), do it as a separate, tested normalisation step.
- **No word times.** The captions have segment times only. Map a quote to the *segments it sits
  in* (to check V4 and V6), never to word times. The segments holding a quote are the ones whose
  text overlaps the matched run of words.
- **The same words twice.** A phrase can occur in two places in the evidence. If the quote
  occurs in more than one place, think about which occurrence the citation's span points at.
  Search within the cited span first.
- **Empty or missing parts.** `quote=None` means nothing to check for V3, V4 and V6; a citation
  with a speaker but no quote still goes through V5. An empty evidence list means every citation
  fails V2.
- **`tolerance`.** It widens the span on both sides for V2. Decide whether it should also widen
  the caption text V3 searches (a model that rounds its end time up should not be punished); the
  tests are written so either choice passes.

## 6. The tests and what each one covers

`tests/unit/answers/test_validate.py` (marked `todo_yash`), using evidence cut from the real
CIBIL-myth exchange of `YRCwfsryyLg` (`tests/unit/answers/conftest.py` explains who says what,
second by second):

| Test | Rule |
|---|---|
| uncited claim | V1 |
| timestamp outside all evidence; another video; inside / outside `tolerance` | V2 |
| quote differing only in punctuation, case, spacing, `[music]`, `>>`; one changed word; quote not in the cited span | V3 |
| Bhavesh's words credited to Raj; quote over two lines of one speaker; quote across a speaker change; no speaker credited | V4 |
| an unknown voice credited by name; a name nobody heard of; a `probable` name is fine | V5 |
| Raj's leading question credited to Bhavesh; Bhavesh's own "No, it doesn't"; credited to Raj; a plain Q&A exchange | V6 |
| several failures give every code; each claim judged alone; verdicts in claim order | all |

## 7. Hints (not the solution)

- Start with V1 and V2: they need no text handling, and they get most tests moving.
- Write `normalize(text) -> str` as its own small function with its own tests. V3 is then
  `normalize(quote) in normalize(joined caption text)`, but compare whole words (`" " + q + " "`)
  so "his" does not match inside "this".
- For V4 and V6 you need to know *which segments* hold the quote. One way: join the evidence
  segments of the cited span into one string while remembering, for every segment, the character
  range it occupies; find the quote; the segments whose range overlaps the match are the
  holders. Normalising per segment first, then joining with single spaces, keeps the ranges
  honest.
- Think about what to do when normalising changes length (removing punctuation). Normalising
  *each segment* before joining avoids mapping offsets back.
- V6 compares the citation span with `exchange.question_start` / `question_end` of exchanges of
  kind `"leading"`, and `exchange.answerers` with `citation.speaker`.
- Collect issues in a list per claim and return them all; resist `return` on the first failure.
- Keep `validate` a function over plain data. If you reach for the database or the network,
  something is wrong.

## 8. How to run it

```bash
uv run pytest -m todo_yash -q      # your tests; they fail with NotImplementedError until you start
uv run pytest -q -m "not todo_yash" # everything else, which must stay green
```

When the validator tests pass, switch the agent's validation on and re-run the answer
benchmark: `uv run raven bench answers --validate on` (config `answer_validation` = `on` or
`auto`, which uses the validator as soon as it stops raising `NotImplementedError`). Compare it
with the `--validate off` baseline logged in `docs/experiments/agent.md`; the agent logs the
comparison as the next experiment.
