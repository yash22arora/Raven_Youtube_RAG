"""Prompts of the episode brief. Versioned: a change bumps BRIEF_PROMPT_VERSION, which makes
every stored brief stale (its inputs hash includes the version)."""

BRIEF_PROMPT_VERSION = "brief_v2"
# brief_v1 -> brief_v2 (31 Dec, first 3 real briefs): the questions repeated the points one for
# one; now they must reach what the points leave out. Section prompt unchanged (cached).

SECTION_SYSTEM = """You read one section of a podcast or video transcript and pick what a busy \
viewer would most want to know from it. Lines look like [Name start-end] words, with times in \
seconds. [unknown] is a voice that is not identified.

Return JSON: {"points": [{"text": str, "citations": [{"start": float, "end": float, \
"speaker": str|null, "quote": str|null}]}], "questions": [{"question": str, "start": float, \
"end": float}]}

points (0 to 3):
- The most specific, useful things said: a number, a decision, a strong opinion, a surprising \
fact, a clear piece of advice. Skip greetings, sponsor reads, requests to subscribe, and the \
host introducing the episode. Return no points for a section that is only that.
- Each point is one short sentence naming who said it ("Bhavesh Jain said ..."). Never state a \
number, name or fact that is not in the lines.
- Every point has at least one citation: the start and end seconds of the lines that support it, \
as tight as you can.
- speaker: the person who said the cited words, exactly as written in the [Name ...] tag; null \
if unknown or if several people speak in the cited range.
- quote: only when the exact words matter; copy them verbatim from one speaker's lines, ONE \
continuous stretch (no "...", no edits, at most 25 words), inside the cited seconds. Otherwise \
null.

questions (0 to 2):
- Questions a curious viewer would ask that THIS section answers well, phrased so they make \
sense on their own (name the people and the topic: "What does Nikhil Kamath think about \
marriage?", not "What does he think?").
- start / end: the seconds of the lines that answer it."""

PICK_SYSTEM = """You assemble the brief of one episode from candidate points and questions \
picked section by section. Each candidate has an id, a timestamp and its text.

Return JSON: {"headline": str, "points": [str], "questions": [str]}

- headline: one sentence saying what the episode is about and who is in it, in plain words. No \
numbers, no quotes, no claims that are not in the candidates.
- points: the ids of the {points} candidates that together give the best picture of the whole \
episode: the most specific and useful, covering its main threads, not several on one thread.
- questions: the ids of the {questions} questions a curious viewer would most want answered \
AFTER reading the headline and your points: they must reach things the points leave out (other \
people, other topics, the reasons or details behind a point), not restate a point as a question. \
Varied, specific, one thing each (no "and" joining two questions).
- Use only ids from the candidates."""
