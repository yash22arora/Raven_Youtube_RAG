# Phase 1 guide: ingestion and chunking

This guide is for you, Yash. It explains what is already built, what is yours to write, and how
to run the whole thing on your Mac. The code you write is small (four files, about 100 lines in
total). Understanding *why* each piece exists is the real goal, so read the "why" parts even
when you are tempted to skip to the code.

Contents

1. What Phase 1 builds
2. Python you'll need here
3. Your four TODOs (in the order to do them)
4. Running it for real on your Mac
5. What to look at when you eyeball chunks
6. What comes next: the chunking benchmark

---

## 1. What Phase 1 builds

Raven answers questions from what creators *said* in videos. To search speech, we need the words
with exact timestamps, cut into pieces ("chunks") that are good to search. Phase 1 does that.

```
 YouTube Data API                 youtube-transcript-api
 (channel -> uploads)             (captions per video)
        |                                  |
        v                                  v
  channels, videos  ----------->  transcripts (raw segments, JSONB)
  (raven ingest discover)         (raven ingest transcripts)
                                           |
                                           |  clean_segments()      <- TODO (a)
                                           v
                                  cleaned segments
                                           |
                        +------------------+------------------+
                        |                  |                  |
                  time_window_v1       pause_v1         semantic_v1
                  TODO (b)             TODO (c)         TODO (d)
                        |                  |                  |
                        +------------------+------------------+
                                           v
                                  transcript_chunks
                         (text + exact start/end seconds + token count)
                         (raven ingest chunk, raven chunks show)
```

Key ideas:

- **A segment** is one caption line: `{"text": "...", "start": 12.3, "duration": 2.1}`. It is what
  YouTube gives us. A segment is only a few words, far too short to search on its own.
- **A chunk** is a group of consecutive segments. A chunk is what we embed and retrieve. Its
  start time is its first segment's start, its end is its last segment's end. Nothing is ever
  guessed, so a citation like "watch from 08:42" is exact.
- **Raw is kept separate from chunks.** The `transcripts` table holds exactly what YouTube sent.
  Chunks are derived and can be thrown away and rebuilt (`--rechunk`) with a better strategy,
  without asking YouTube again (slow, and it can get you blocked).
- **Three chunkers coexist** in the same table, told apart by the `chunker` column. That is how
  we will compare them at the end of Phase 1.

What is already built for you: the YouTube clients, the database pipeline, the CLI, the shared
`Segment`/`Chunk` types and `build_chunks`. What you write: the parts that decide **what text
ends up in each chunk**. That is the part that decides retrieval quality.

---

## 2. Python you'll need here

You know Swift, so each item has the Swift cousin.

### Frozen dataclasses

```python
from dataclasses import dataclass


@dataclass(frozen=True)
class Segment:
    text: str
    start: float
    duration: float


s = Segment("hello", 3.0, 2.0)
s2 = Segment(s.text, s.start, 1.5)  # you cannot change s.duration: build a new one
```

Like a Swift `struct` with only `let` properties. `frozen=True` means assigning to a field
raises an error. To "change" something you create a new value. `dataclasses.replace(s,
duration=1.5)` does that in one line (like copying a struct with one field changed).
`s.end` in our code is a computed property, same idea as Swift.

### Slicing: `segs[a:b+1]`

```python
segs = ["a", "b", "c", "d", "e"]
segs[1:4]  # ['b', 'c', 'd']   -> start included, end EXCLUDED
segs[2:3]  # ['c']
segs[:2]  # ['a', 'b']
segs[3:]  # ['d', 'e']
segs[-1]  # 'e'               -> negative index counts from the end
```

Slices exclude the end, like Swift's `a..<b`. Our chunk ranges `(first, last)` are *inclusive*
(like Swift's `a...b`), so to get a chunk's segments you write `segs[first : last + 1]`.
Out-of-range slices do not crash: `segs[3:99]` is just `['d', 'e']`. Single indexes do crash
(`IndexError`), so be careful with `segs[i + 1]` at the end.

### `enumerate`, `zip`, `range`

```python
for i, seg in enumerate(segs):  # index + item (Swift: .enumerated())
    ...
for a, b in zip(segs, segs[1:]):  # neighbours: (a,b), (b,c), (c,d), ...
    gap = b.start - a.end
for i in range(len(segs) - 1):  # 0 .. len-2 (Swift: 0..<count-1)
    ...
```

`zip` stops at the shorter list, so `zip(segs, segs[1:])` never falls off the end.

### `next(...)` with a generator

```python
nums = [3, 8, 12, 20]
first_big = next((n for n in nums if n >= 10), None)  # 12   (None if there is none)
idx = next((i for i, n in enumerate(nums) if n >= 10), None)  # 2
```

`(n for n in nums if ...)` is a lazy list: it produces items one at a time. `next(it, default)`
pulls the first one, or returns `default` if there is none. Like Swift's
`nums.first(where: { $0 >= 10 })`, and `firstIndex(where:)` for the second form.

### Regular expressions: `re.sub` and `\b`

```python
import re

re.sub(r"\[[^\]]*\]", "", "hello [Music] world")  # 'hello  world'
re.sub(r"\bum\b", "", "um umbrella", flags=re.IGNORECASE)  # ' umbrella'
```

- `re.sub(pattern, replacement, text)` replaces every match.
- Use a raw string `r"..."` so backslashes reach the regex engine untouched.
- `\b` is a *word boundary*: the invisible line between a letter and a non-letter. `\bum\b`
  matches the word "um" but not the "um" inside "umbrella".
- `|` means "or": `r"\b(?:uh|um)\b"`. `(?:...)` groups without capturing.
- `[^\]]*` means "any number of characters that are not `]`".
- Swift has `Regex`, but there is no real equivalent as light as this; get used to it, it is
  everywhere in Python text work. Try patterns at https://regex101.com (choose "Python").
- A compiled pattern (`BRACKET_TAG = re.compile(...)` in `clean.py`) is reused with
  `BRACKET_TAG.sub("", text)`.

### `html.unescape`

```python
import html

html.unescape("s&amp;p 500, don&#39;t")  # "s&p 500, don't"
```

YouTube captions arrive HTML-escaped. This decodes them (Swift has no built-in for it).

### Splitting and joining text

```python
" ".join("so   uh  nvidia\n ka".split())  # 'so uh nvidia ka'
```

`text.split()` with no argument splits on any run of whitespace (spaces, tabs, newlines) and
drops empties. Joining that with one space collapses and strips in one go.

### numpy for vectors (used by the semantic chunker)

```python
import numpy as np

a = np.asarray([3.0, 4.0])  # list -> numpy array
np.linalg.norm(a)  # 5.0   (length of the vector)
np.dot(a, [1.0, 0.0])  # 3.0   (dot product)
np.percentile([0, 1, 2, 10], 90)  # 7.6   (see section 3d)
```

numpy does arithmetic on whole arrays at once: `a * 2`, `a / 5`, `a - b`. Think of it as
Swift's `simd` / Accelerate, but for any length.

---

## 3. Your four TODOs

Do them in this order: each one makes the next easier to test. Run **only** the file you are
working on, so you are not drowned in failures from the others.

General loop for every TODO:

1. Read the docstring at the top of the file. The rules there are the spec.
2. Read the tests for it. The tests are examples with answers.
3. Write a few lines, run the test file, read the failure, fix, repeat.
4. When the file is green, run `uv run pytest tests/unit/ingest -q` to see the shared
   invariants (`test_chunker_invariants.py`) pass for your chunker too.

---

### (a) `clean_text` and `clean_segments`   (file: `src/raven/ingest/clean.py`)

**What it does.** `clean_text` takes one caption line and removes noise. `clean_segments` applies
it to every segment, drops segments that became empty, and fixes overlapping times.

**Why it matters.** Garbage in, garbage out, and it hits search directly:

- `"s&amp;p 500"` never matches a query for `s&p 500`. Keyword search (the `text_search`
  column) is blind to it.
- `"[Music]"` and `"uh"` take up tokens in every embedding and pull vectors toward "nothing".
- Overlapping times are the sneaky one. Next point.

**The concept: rolling auto-captions overlap.** YouTube's auto-captions show two lines on screen.
Line 1 appears at 0.0 and stays visible for 4 s; line 2 appears at 2.5 while line 1 is still on
screen. Raw data therefore says "line 1 ends at 4.0" but "line 2 starts at 2.5". If a chunk
ended on line 1, its end time (4.0) would be *later* than the next chunk's start (2.5), and
timestamps would contradict each other. The fix: a segment ends no later than the next *kept*
segment begins. We never move starts, because starts are what we link to.

**Worked example.**

```
raw:   ("a", start 0.0, dur 10.0)   ("[Music]", 3.0, 2.0)   ("b", 6.0, 2.0)

step 1 clean text:   "a"            ""                      "b"
step 2 drop empties: ("a", 0.0, 10.0)                       ("b", 6.0, 2.0)
step 3 overlap:      "a" ends at 10.0 but next kept starts at 6.0
                     -> shrink a's duration to 6.0 - 0.0 = 6.0
result: ("a", 0.0, 6.0)  ("b", 6.0, 2.0)
```

Notice the order: the overlap is checked against `b` (the next one *kept*), not against the
dropped `[Music]`. Doing step 3 before step 2 gives a different, wrong answer.

**Edge cases.**

- Text becomes empty after cleaning: drop the whole segment.
- A real gap (a ends at 2.0, next starts at 10.0) must stay. Only shrink when the end is
  *after* the next start, never lengthen.
- Fillers are whole words only: `umbrella` and `humming` must survive. Case does not matter for
  matching, but the case of the remaining text is kept.
- The test expects `"Um, I think UHH yes"` -> `", I think yes"`. The comma stays, that is
  intended.
- Cleaning twice must equal cleaning once (idempotent). A good habit: if each step only removes
  things, you get this for free.
- The last segment has no "next": leave its duration alone.
- Hindi tags like `[संगीत]` must go too. `[^\]]*` is not limited to English letters, so the
  same pattern handles it.

**Tests.** `tests/unit/ingest/test_clean.py`

```
uv run pytest tests/unit/ingest/test_clean.py -q
uv run pytest tests/unit/ingest/test_clean.py -q -k overlap      # just the overlap tests
```

**Hints (not the solution).**

- `clean_text` is a short chain of four steps; the docstring gives the exact order. Each step is
  one line: `html.unescape`, `BRACKET_TAG.sub`, a regex `sub`, then `" ".join(text.split())`.
- Build the filler regex once at module level from `FILLER_WORDS`:
  `"|".join(FILLER_WORDS)` inside `\b(?:...)\b`, compiled with `re.IGNORECASE`.
- Careful with order: remove brackets *before* collapsing whitespace, or you leave double spaces.
- For `clean_segments`, first make a list of cleaned segments that are not empty (a loop or a
  list comprehension with `if`). Then walk neighbours with `zip(kept, kept[1:])` or by index.
- A new shorter segment is `Segment(s.text, s.start, new_duration)` (frozen, remember). The new
  duration is `min(s.duration, next.start - s.start)`.
- Think: can `next.start - s.start` ever be negative? Only if the input is unsorted. You may
  assume sorted input.

---

### (b) `TimeWindowChunker.window_end_index` and `groups`   (file: `chunking/time_window.py`)

**What it does.** Cuts the video into windows of 60 s that start every 45 s (so neighbours
share 15 s). It is the **baseline**: simple, predictable, ignores meaning.

**Why it matters.** Two reasons. First, it is the control group: the other two chunkers must
beat it on the benchmark to justify their extra complexity. Second, it shows the core trade-off
of all chunking. Too small and a chunk has no context ("so that's why it is risky": what is?).
Too big and one chunk holds three topics, the embedding becomes a blur, and a citation points
somewhere vague.

**The concept: overlap.** Imagine a creator makes an argument from 0:58 to 1:10. With hard
60 s windows it is cut at 1:00 and neither half is a full thought. With 15 s overlap, the second
window (0:45 to 1:45) contains the whole argument. Cost: about 33% more chunks (and more
embedding cost), plus near-duplicate results that later stages must handle.

**The concept: anchored to speech.** Windows start at a segment's start, never at an arbitrary
"0:45". If the creator is silent for two minutes, there is no empty window. Rule 2 in the
docstring: a segment belongs to a window if its **start** is inside `[anchor.start, anchor.start
+ window)`. A segment is never split, even if it runs past the window's edge.

**Worked example.** Window 20 s, overlap 5 s, so step = 15 s. Segment starts: 0, 5, 10, 15, 20,
25, 30, 35 (indexes 0 to 7).

```
anchor 0 (start 0):   window [0, 20)   -> starts 0,5,10,15       -> segments 0..3
                      holds the last segment (7)? no, continue
next anchor: first segment with start >= 0 + 15 = 15  -> segment 3
anchor 3 (start 15):  window [15, 35)  -> starts 15,20,25,30     -> segments 3..6
                      last (6) is after previous last (3): fine. holds segment 7? no
next anchor: first start >= 15 + 15 = 30  -> segment 6
anchor 6 (start 30):  window [30, 50)  -> starts 30, 35          -> segments 6..7
                      holds the final segment: stop

groups = [(0, 3), (3, 6), (6, 7)]
```

Neighbours share exactly one segment here (3, then 6): that is the overlap.

**Edge cases (each has a test).**

- Empty input -> `[]`. One segment -> one window.
- Long silence: segments at 0..20 s, then nothing until 100 s. The first window holds the
  first talk; the "first start >= 45" lookup lands on the segment at 100 s, so the next window
  starts at the next words, with no empty windows in between.
- "Window that adds nothing new": the step anchor can give a window whose last segment equals the
  current window's last. Then you would emit a near-duplicate. Rule 4 says: anchor the next
  window at `last + 1` instead. `test_a_window_that_would_add_nothing_new_is_replaced` shows it.
- Stop as soon as a window contains the final segment, or you loop forever or emit tail
  duplicates.
- A segment starting exactly at `anchor.start + window` is *outside* (half-open interval).

**Tests.** `tests/unit/ingest/test_time_window.py`

```
uv run pytest tests/unit/ingest/test_time_window.py -q
```

**Hints.**

- `window_end_index(segments, anchor)`: start from `anchor`, move right while the next
  segment's `start` is `< segments[anchor].start + self.window_seconds`. A `while` loop is the
  clearest. Return the last index that qualified. It always returns at least `anchor`.
- In `groups`, the shape is: set `anchor = 0`; loop: compute `end`; record `(anchor, end)`; if
  `end` is the last index, break; otherwise find the next anchor.
- Finding the next anchor is the "first segment whose start is >= X" lookup, which is the
  `next((i for i ... ), default)` pattern from section 2. Search from `anchor + 1` onwards.
- Then compare: would the window from that candidate end beyond `end`? If not, use `end + 1`.
  You can reuse `window_end_index` to check it.
- Use `self.step`, it is already a property.
- Floating-point: comparing `start >= anchor_start + step` is fine with these numbers, no
  epsilon needed.

---

### (c) `PauseChunker.is_soft_boundary`, `is_hard_break`, `groups`   (file: `chunking/pause.py`)

**What it does.** Packs segments into chunks of up to about 250 tokens, but ends each chunk where
a thought ends instead of in the middle of a sentence. It "hears" where thoughts end using
**pauses**.

**Why it matters.** Search quality depends on chunks holding *whole thoughts*. A chunk ending in
"...nvidia ka margin 70 percent hai lekin" is missing its "lekin" (but) half: the answer to "is
NVIDIA still a buy?" lives in the part that got cut. Classic RAG splits on full stops, but
auto-captions have **no punctuation at all**. People still signal sentence ends in speech: they
pause. So a pause stands in for a full stop. If captions do have punctuation (creator-made ones
often do), we use that too, including the Hindi `।` (danda).

**The concepts.**

- *Gap* after segment i: `segments[i+1].start - segments[i].end`. Time of silence between lines.
- *Soft boundary* after i: a good place to end a chunk (gap >= 1 s, or the text ends with
  `. ? ! ।`). The last segment counts as one.
- *Hard break* after i: a very long gap (>= 8 s). Usually an edit, a new topic or a sponsor cut.
  Never glue across it.
- *Overlap in segments*: the next chunk repeats the last segment (or few) of the previous one,
  so a thought split across the border still lives whole in one of them. Same idea as (b).
- *Token budget*: `max_tokens` is a ceiling, because embedding models and later LLM prompts have
  size limits, and long chunks dilute meaning.

**Worked example.** Rules from the tests: `max_tokens=10`, every segment has 2 words, a sentence
ends (`.`) after segments 2, 5, 8, 11, and there is no overlap.

```
start s = 0
  add seg 0 (2 tok), 1 (4), 2 (6), 3 (8), 4 (10)     -> 10 <= 10, still fits
  adding seg 5 would make 12 > 10                    -> overflow, we must stop here
  last soft boundary inside the chunk (0..4)? seg 2 (sentence end)
  -> end the chunk at 2:  (0, 2)
next chunk starts at 3 (no overlap)
  add 3,4,5 (6 tok), 6 (8), 7 (10); seg 8 would overflow
  last soft boundary inside the chunk, AFTER the previous chunk's last (2): seg 5
  -> (3, 5)
...
result: (0,2) (3,5) (6,8) (9,11)
```

The chunk ends at the sentence end (segment 2) instead of at the token limit (segment 4), so
no sentence is cut in half. When nothing is punctuated and there are no pauses, there is no
boundary to back off to, so you cut where the tokens run out: `(0,4) (5,9) (10,11)`.

**Edge cases (each has a test).**

- A hard break is a *stop*, not an overflow: end the chunk right there, no backing off to an
  earlier soft boundary, and no overlap into the next chunk.
- End of input: end the chunk at the last segment.
- One segment bigger than `max_tokens`: it becomes a chunk by itself, do not loop forever.
- Overlap must still make progress: the next start is at least `prev.first + 1`.
- Overlap is dropped when "overlap segments + the next new segment" would already exceed
  `max_tokens`.
- Backing off to a soft boundary only counts boundaries *after* the previous chunk's last
  segment. Otherwise a chunk adds nothing new (and you could loop forever).
- Boundaries: a gap of exactly `pause_seconds` counts (`>=`). Exactly `hard_gap_seconds` counts.
- The text check: `text.rstrip()` first, then `endswith(SENTENCE_END)`: `str.endswith` accepts a
  tuple, which is what `SENTENCE_END` is.

**Tests.** `tests/unit/ingest/test_pause.py`. Do the two small functions first, they are the
first tests in the file and they are tiny.

```
uv run pytest tests/unit/ingest/test_pause.py -q -k "boundary or hard"      # the two helpers
uv run pytest tests/unit/ingest/test_pause.py -q                            # everything
uv run pytest tests/unit/ingest/test_chunker_invariants.py -q               # shared invariants
```

**Hints.** Here is the loop's outline in pseudocode. The code is yours.

```
groups = []
start = 0
while start < len(segments):
    # 1. GROW: find `end` = the furthest segment we may include.
    tokens = 0
    end = start
    while there is a next segment to consider (index i):
        if the previous segment (i-1) was a hard break:  stop growing
        if tokens + tokens_of(segment i) > max_tokens and the chunk is not empty:  overflow, stop
        add it: tokens += ..., end = i
    #   (an oversized single segment: the chunk is empty, so it is allowed in alone)

    # 2. DECIDE where the chunk really ends.
    if we reached the end of input, or `end` is a hard break:
        final_end = end
    else:   # token overflow
        look backwards from `end` down to (prev_end + 1) for a soft boundary
        final_end = that index if found, else end

    groups.append((start, final_end))

    # 3. NEXT START (with overlap).
    if final_end is the last segment: break
    if final_end is a hard break: start = final_end + 1
    else:
        candidate = final_end - overlap_segments + 1
        candidate = max(candidate, previous_start + 1)
        if overlap segments + the next new segment don't fit in max_tokens: candidate = final_end + 1
        start = candidate
```

Tips:

- Write the two helpers first and make their tests pass. Then `groups`.
- Keep a variable for "the previous chunk's last index" so rule 5 is easy.
- Count tokens with `self.count_tokens(segments[i].text)`. Tests use `word_count` (words =
  tokens), so you can reason on paper. In production it is a real tokenizer.
- Compute and store each segment's token count once if you like; do not re-join text for every
  step. Note that `build_chunks` later joins text with a space, so the sum of per-segment counts
  is only an approximation of the real chunk token count. The tests are built so that it
  matches.
- When stuck, trace the three test examples above by hand with a pencil before touching code.
  This function is most easily written *after* you can run it in your head.

---

### (d) `SemanticChunker.context_texts`, `distances`, `groups`   (file: `chunking/semantic.py`)

**What it does.** Splits where the *meaning* changes. It turns each part of the transcript into a
vector (a list of 1536 numbers that capture meaning), compares neighbours, and cuts where two
neighbours are unusually different.

**Why it matters.** The pause chunker cannot hear a topic change when the creator says "...and
now let's talk about gold" without a breath. Semantic chunking can: the NVIDIA lines and the gold
lines have very different vectors. This is also the chunker that costs money (embedding every
segment), so the benchmark has to show it earns that.

**The concepts, in plain words.**

- **Embedding**: a function from text to a vector. Texts about the same thing end up pointing in
  similar directions. `text-embedding-3-small` produces 1536 numbers per text.
- **Cosine similarity**: how similar the *direction* of two vectors is: `dot(a, b) / (|a| * |b|)`.
  1 = same direction (same meaning), 0 = unrelated, -1 = opposite. Length does not matter,
  which is why `[3,4]` and `[6,8]` are "identical" here.
- **Cosine distance** = `1 - similarity`. 0 = same, bigger = more different. It is what we call
  a "jump" between neighbours.
- **Why a context window (buffer)**: one caption line like "haan toh yeh" means nothing alone.
  Embed line `i` together with `buffer` lines on each side, and neighbours' vectors become
  comparable.
- **Percentile threshold**: "how different is different" depends on the video and the model. So
  instead of a fixed number, use the **90th percentile** of all the jumps in *this* video: cut
  only at the top ~10% biggest jumps. `np.percentile([0, 1], 90)` is 0.9: the value 90% of the
  way from the smallest to the largest (it interpolates between data points).
- **One embedding call per video**: all context texts go to `embed` in a single list (the
  `OpenAIEmbedder` batches internally). It is far faster and cheaper than one call per line.

**Worked example.** `buffer=1`, segments `["a", "b", "c", "d"]`.

```
context_texts = ["a b", "a b c", "b c d", "c d"]     (neighbours clipped at the ends)
```

Say the embedder returns these tiny 2-D vectors for 4 segments:

```
v0 = [1, 0]   v1 = [1, 0]   v2 = [0, 1]   v3 = [0, 1]

distance(0) = 1 - cos(v0, v1) = 1 - 1 = 0        (same direction)
distance(1) = 1 - cos(v1, v2) = 1 - 0 = 1        (perpendicular)
distance(2) = 1 - cos(v2, v3) = 0

distances = [0, 1, 0]            (n - 1 numbers: one per neighbouring PAIR)
threshold = np.percentile([0, 1, 0], 90) = 0.8   (sorted [0,0,1]: 90% of the way -> 0.8)
break after i where distance(i) > 0.8  ->  i = 1
groups: (0, 1) and (2, 3)
```

`distance(i)` sits *between* segment i and i + 1, so a break at `i` means "chunk ends at `i`".
Off-by-one here is the classic bug.

**Edge cases (each has a test).**

- No segments -> `[]`. One segment -> `[(0, 0)]` and `embed` must **not** be called.
- All distances equal (one topic) -> no breaks, because the rule is strictly greater. That is also
  why `>` and not `>=`: with `>=`, "everything equals the threshold" would cut everywhere.
- A group over `max_tokens` is split greedily into consecutive pieces that each fit (a single
  oversized segment stays alone). No overlap in this chunker.
- A zero-length vector would divide by zero in the cosine. Real embeddings never are zero, so
  you can skip special handling, but know it is there.
- Do not cut in the middle of the "split to fit tokens" step by accident: do it per group, after
  the semantic breaks.

**Tests.** `tests/unit/ingest/test_semantic.py`. The tests use a fake embedder that returns exact
vectors per topic, so every expected answer can be worked out by hand and no OpenAI call
happens.

```
uv run pytest tests/unit/ingest/test_semantic.py -q -k "context or distances"    # two helpers
uv run pytest tests/unit/ingest/test_semantic.py -q
```

**Hints.**

- `context_texts`: for each `i`, slice `segments[max(0, i - buffer) : i + buffer + 1]`. Clipping
  the left at 0 matters (a negative start index would wrap around!). The right side does not need
  clipping, slices are forgiving.
- `distances`: `np.asarray(vectors, dtype=float)`, divide every row by its norm
  (`np.linalg.norm(m, axis=1, keepdims=True)`), then `1 - (a * b).sum(axis=1)` for neighbouring
  rows `m[:-1]` and `m[1:]`. Or write a plain Python loop with `zip(vectors, vectors[1:])` and
  `np.dot`. Either passes. Return a plain `list[float]`.
- `groups` shape: handle the 0 and 1 segment cases first (before calling `embed`). Then
  `vectors = self.embed(self.context_texts(segments))`, `ds = self.distances(vectors)`,
  `threshold = np.percentile(ds, self.breakpoint_percentile)`.
- Turn breaks into groups: collect `break_after = [i for i, d in enumerate(ds) if d > threshold]`,
  then walk it: each group runs from the previous break + 1 to this break; the last group runs to
  the final segment.
- For splitting an oversized group: a small loop adding segments while the running token count
  fits; start a new piece when the next would overflow.
- Floating-point: the "equal distances" test relies on all distances being exactly equal, and
  `d > threshold` with `threshold == d` is False, so it works. No epsilon.

---

## 4. Running it for real on your Mac

### 4.1 Get a YouTube Data API key (one time, about 5 minutes)

The Data API gives us channel info, upload lists and video durations. It does not give us
transcripts. (It only allows captions on your *own* videos.)

1. Go to https://console.cloud.google.com and sign in.
2. Top bar: project picker -> **New project** -> name it `raven` -> Create. Make sure it is
   selected.
3. Menu -> **APIs & Services** -> **Library** -> search "YouTube Data API v3" -> **Enable**.
4. **APIs & Services** -> **Credentials** -> **Create credentials** -> **API key**.
5. Click the new key -> **Edit**. Under *API restrictions* choose **Restrict key**, tick only
   *YouTube Data API v3*, Save. (If the key leaks, it can do nothing else.)
6. Put it in `.env` (this file is git-ignored; never commit it):

```
YOUTUBE_API_KEY=AIza...your key...
```

The free quota is 10,000 units/day. Everything we call costs 1 unit per request, so ten channels
are a tiny fraction of that.

### 4.2 Command sequence

```bash
make up          # start Postgres + pgvector in Docker (port 5433)
make migrate     # create the tables
make doctor      # database reachable, pgvector installed

# 1. Pick channels (use the @handle from the channel's URL)
uv run raven channels add @somefinancechannel @anotherchannel
uv run raven channels list

# 2. Find their latest videos (Shorts under 3 minutes are skipped)
uv run raven ingest discover --max-videos 30

# 3. Download captions. Run THIS FROM YOUR HOME CONNECTION. Start small.
uv run raven ingest transcripts --limit 10

# 4. Chunk with one strategy (needs cleaning from step (a) done first)
uv run raven ingest chunk --chunker time_window_v1

# 5. Look at the results
uv run raven ingest stats
uv run raven chunks show VIDEO_ID --chunker time_window_v1 --limit 10
```

`VIDEO_ID` is the part after `v=` in a YouTube URL. The `ingest stats` output prints per channel:
how many videos, how many transcripts are `pending/fetched/unavailable/failed`, and for each
chunker how many chunks, the average tokens per chunk and the average chunk length in seconds.

When all three chunkers work:

```bash
uv run raven ingest chunk --chunker pause_v1
uv run raven ingest chunk --chunker semantic_v1      # needs OPENAI_API_KEY in .env, costs a little
uv run raven chunks show VIDEO_ID --chunker pause_v1 --limit 10
uv run raven ingest chunk --chunker pause_v1 --rechunk   # after you change the code: redo only that one
```

Other handy commands:

```bash
uv run raven channels disable @somechannel      # stop fetching a channel, data is kept
uv run raven ingest transcripts --retry-failed  # try the 'failed' ones again
uv run raven ingest export-transcripts data/raw # one JSON per video; data/raw is git-ignored
```

The exported JSON has the same shape as `tests/fixtures/transcripts/synthetic_hinglish_nvda.json`,
so you can load it with `load_segments(...)` in a notebook or a scratch script and play with
your chunkers without the database.

### 4.3 Why transcripts must run from home, and what "blocked" means

YouTube does not offer an official transcript API for other people's videos. The library we use
(`youtube-transcript-api`) reads the same data the website's player uses. YouTube blocks most
cloud and datacenter IP addresses (AWS, GCP, Codespaces, many VPNs), because those are where
scrapers run. A home internet connection normally works.

When YouTube refuses us you will see this at the end of `ingest transcripts`:

```
YouTube is blocking requests from this IP address, so the run was stopped. ...
```

This is `TranscriptBlocked` in the code. The important design point: **a block is not the
video's fault.** If we marked videos as `failed` while being blocked, every video would be wrongly
marked. Instead the run stops immediately, the remaining videos stay `pending`, and you simply
run it again later (or from another network). Videos that were already fetched are safe, each
one is saved (committed) as soon as it is fetched.

Statuses you will see:

| status        | meaning                                                                    |
|---------------|----------------------------------------------------------------------------|
| `pending`     | not tried yet (or the run was blocked before it)                           |
| `fetched`     | transcript stored in `transcripts`                                         |
| `unavailable` | the video has no usable captions, or captions disabled / private / age-gated. Final. |
| `failed`      | something unexpected went wrong; look at the log, then `--retry-failed`    |

Be gentle: do not run 500 videos at once. A one second delay between videos is built in.

### 4.4 Which language do we keep?

For each video we pick the transcript in this order: **manual English -> auto English -> manual
Hindi -> auto Hindi**. No translation is used for now. Many Hinglish creators have only Hindi
auto-captions, and those come in **Devanagari script**, even for English words: "NVIDIA" may
appear as "एनवीडिया". That has two consequences to check with real samples:

- **Keyword search** (Phase 2) will not match `nvidia` against `एनवीडिया`. This is the biggest risk.
- **Embeddings** (`text-embedding-3-small` is multilingual) should cope better, but how much
  better is unmeasured.

Options if it hurts: YouTube's auto-translated English track, transliteration to Latin
script, or an LLM pass that rewrites only entity names. None of them has been tested yet. Pick
one with evidence from the benchmark, not by guessing.

---

## 5. What to look at when you eyeball chunks

Use `raven chunks show VIDEO_ID --chunker NAME --limit 20` on 3 to 5 different videos, in each
chunker. Keep short notes: they become your Phase 1 experiment log.

Checklist:

- [ ] **Chunks ending mid-thought.** Ends in "but", "because", "lekin", "toh"? A chunk like
      "...margins are great but" is a retrieval bug: the conclusion is in the next chunk.
- [ ] **Sponsor reads and intros.** "This video is sponsored by...", "like and subscribe". They
      show up in searches for random words ("demat", "account") and add noise. Note how much of
      the video they take. (Removing them is future work, but you should know the size of the
      problem.)
- [ ] **Chunks mixing two topics.** NVIDIA for 30 s, then gold for 30 s in the same chunk. Count
      how often each chunker does this. This is exactly what semantic chunking should fix.
- [ ] **Very short chunks.** One or two lines, a few tokens. Searches match them for the wrong
      reasons, and they carry no context. Look at `avg_tokens` in `ingest stats` and at the
      smallest ones.
- [ ] **Very long chunks.** Close to the token limit all the time means the budget is the real
      boundary and thoughts are being cut.
- [ ] **Near-duplicate chunks.** Overlap is on purpose, but if two neighbours are 90% the same
      text, ask whether the overlap is too big.
- [ ] **Hindi-script captions.** Devanagari text in a Hinglish channel's chunk. Does the
      filler-word cleaning do anything for it (no, `uh`/`um` are English)? Does it affect token
      counts (Hindi script costs more tokens per word)? Does a danda `।` appear?
- [ ] **Leftover noise.** Any `[Music]`, `&amp;`, doubled spaces, repeated words? Then
      `clean_text` is missing something: add it to your notes and a test.
- [ ] **Timestamps.** Click 3 of the printed links. Does the video really start at the words in the
      chunk? It should be within a second or two. If not, the overlap fix in `clean_segments`
      or the chunker is wrong.
- [ ] **Repeated lines.** Auto-captions sometimes repeat a phrase. Do the repeated words
      survive? That is a known limit of the raw data, not necessarily your bug.

---

## 6. What comes next: the chunking benchmark

At the end of Phase 1 we answer one question with numbers: **which chunker finds the right
passage best?** You do not build this yet. For reference, this is how it works:

1. Write 30 to 50 questions on videos you have ingested ("What does X say about NVIDIA
   valuation?"). For each, note the video and the timestamp where the answer really is. That is
   the *golden answer*.
2. For each chunker, embed its chunks and retrieve the top K for every question.
3. A chunk is a *hit* if its time range covers the golden timestamp.
4. Measure:
   - **Recall@K**: for what share of questions does a hit appear in the top K results?
   - **MRR** (mean reciprocal rank): the average of `1 / rank of the first hit`. A hit in
     position 1 scores 1, in position 2 scores 0.5, none scores 0. It rewards putting the right
     chunk near the top.
5. Compare `time_window_v1`, `pause_v1` and `semantic_v1` on the same questions, and also look at
   cost (number of chunks, embedding calls) and average chunk size.
6. Write the result in the experiment log and name a winner. It becomes the default chunker for
   Phase 2 (hybrid search with full-text + vectors).

Because all three chunkers write into the same table, tagged by `chunker`, the benchmark is just a
loop over `CHUNKER_NAMES`. No database surgery needed.

You will not get an "obviously best" answer from 40 questions, and that is fine. Writing down
what you saw and why you picked the winner is the part employers care about.

## 7. Chapters as chunk topics   (file: `src/raven/ingest/chapters.py`)

**What it does.** Reads the chapter list a creator puts in the video description, stores it per
video, and gives every chunk the title of the chapter(s) it falls in. `0:00 Intro`,
`12:30 Is NVIDIA a buy?` becomes the topic `"Is NVIDIA a buy?"` on every chunk from 12:30 on.

**Why it matters.** These are free, human-written topic labels with exact times. They will power
three things later: filters at retrieval time ("only chunks about NVIDIA"), a heading on answer
cards ("from the chapter *Is NVIDIA a buy?*"), and a quick way to eyeball whether a chunk is
about what you think. They can also mark sponsor segments ("Sponsor", "Ad"), which we need to
drop before Phase 2 goes live. No LLM and no YouTube call: the descriptions are already in the
database.

**Your TODOs** (the rules are at the top of the file, each with tests):

1. `parse_timestamp(text)`: rule T1.
2. `parse_chapters(description, duration_seconds)`: rules L1-L3 (which lines are chapter lines)
   and C1-C4 (which run of them is the chapter list, and when it is valid).
3. `topics_for_span(chapters, start, end)`: rules S1-S3.

Sonnet has done the rest: migration `0003` (`videos.chapters`, `transcript_chunks.topics`), the
`assign_chapters` pipeline step, new chunks getting topics, and `raven ingest chapters`.

### Python you'll need

- **`re.fullmatch(pattern, text)`** matches only if the WHOLE string fits. `re.match` checks the
  start only, so `re.match(r"\d+:\d\d", "1:30pm")` matches but `fullmatch` does not. Use
  `fullmatch` for T1.
- **Optional groups.** In `(?:(\d{1,2}):)?(\d+):([0-5]\d)` the hours part may be missing; its group
  is then `None`. `m.groups()` returns all groups as a tuple. `[0-5]\d` is "00 to 59".
  T1 has one catch: with hours, minutes must be two digits and under 60, but without hours,
  minutes can be anything. Two alternatives joined with `|`, or checking the groups afterwards,
  both work.
- **`re.findall(pattern, line)`** returns every match. That is how you count timestamps in a line
  (L1: exactly one). To find timestamp-looking tokens anywhere, `\d+(?::\d+){1,2}` with
  `(?<![\d:])` before and `(?![\d:])` after is safe: those are *lookarounds*, "not preceded by /
  not followed by a digit or colon", so `12:30` inside `112:305` isn't half-matched.
- **`str.strip(chars)` / `lstrip(chars)`** remove any of the given *characters* from the ends, in
  any order: `"- Intro -".strip("- ")` is `"Intro"`. Exactly what L2 and L3 need.
- **`str.splitlines()`** splits on any line ending (`\n`, `\r\n`), which descriptions mix.

### Worked example

```
Join my community: https://example.com

4:20 my favourite bit            <- one timestamp, at the start: a chapter line, but time != 0
                                    and the list hasn't started (C1): ignored
Timestamps                       <- not a chapter line: skipped
0:00 Intro                       <- time 0: the list starts here
1:45 - NVIDIA earnings           <- 105 > 0: keep, title "NVIDIA earnings" (" - " trimmed, L3)
Watch 9:00 for the chart         <- timestamp in the middle: not a chapter line (L1), skipped
12:30 | Is it a buy?             <- 750 > 105: keep
(20:00) Q&A                      <- bracketed (L2), 1200 > 750: keep
0:00 परिचय                       <- 0 is not > 1200: the list stops here (C2)
```

With `duration_seconds = 1500`:

```
starts  = [0, 105, 750, 1200]
ends    = [105, 750, 1200, 1500]          (next start; the last one ends at the duration, C3)
lengths = [105, 645, 450, 300]            (all >= 10 s and 4 >= 3 chapters, so valid, C4)
```

Then `topics_for_span(chapters, 740, 790)`: it overlaps "NVIDIA earnings" by 10 s (740 to 750)
and "Is it a buy?" by 40 s (750 to 790), so the answer is `["Is it a buy?", "NVIDIA earnings"]`,
most-overlapped first (S2). For `(748, 790)` the NVIDIA overlap is only 2 s < 3 s, so it's just
`["Is it a buy?"]` (S1).

### Edge cases (each has a test)

- `None` or empty description -> `[]`.
- A list that never starts at `0:00`, or has fewer than 3 chapters, or has any chapter under
  10 s (the last one included), or starts after the video ends -> `[]`, not a partial list.
  YouTube wouldn't show those chapters either.
- `1:00 - 2:00 Intro` has two timestamps -> not a chapter line.
- `1:00 -` has no title once the separators are trimmed -> not a chapter line.
- A chunk shorter than 3 s counts for a chapter it sits fully inside (S1's "or the whole chunk").
- Two chapters called "Q&A" -> the title appears once in a chunk's topics (S3).

**Tests.** `tests/unit/ingest/test_chapters.py` (pure functions, no database). Once they pass,
`tests/integration/test_chapters_pipeline.py` should pass too, because it runs your functions
through the real pipeline.

### Running it on your data

```bash
uv run alembic upgrade head                 # adds the two columns
uv run raven ingest chapters --show         # parses every description, tags every chunk
```

`--show` prints each video's chapters so you can check them against the video on YouTube.
Videos without a chapter list get no topics; an LLM topic label can fill that gap later.

### When the description has no chapters

Many videos show chapters on YouTube that are not in the description: YouTube makes them
automatically. They only exist on the watch page, so `src/raven/youtube/chapters.py` asks yt-dlp
to read that page (metadata only, no download) and takes `info["chapters"]`. The priority per
video is: the description's list, then YouTube's chapters, and later maybe LLM topics.

It costs one request per video and has the same IP-block risk as transcripts, so it follows the
same rule: a bot check or rate limit (`TranscriptBlocked`) stops the whole run, and there is a
delay between requests (`--delay`, 2 s by default). `raven ingest transcripts` does it right
after each transcript (`--no-chapters` turns it off); for videos you already have, run:

```bash
uv run alembic upgrade head                           # adds videos.chapters_source
uv run raven ingest chapters --fetch-missing --show   # from a home connection
```

`videos.chapters_source` remembers the answer: `description`, `youtube`, `none` (YouTube has
none either, never asked again) or NULL (not asked yet, or the request failed and will be
retried). The rules for turning yt-dlp's list into chapters (Y1-Y5) are in the module docstring
and tested in `tests/unit/youtube/test_chapter_source.py`.
