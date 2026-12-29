"""Speaker-tagged passages: a stretch of transcript as an LLM should read it.

When a passage goes to an LLM (answering, claim extraction, deciding if a turn was a question),
it gets the words with who said them, not a speaker-free blob:

    Speakers: Nikesh Arora (main, 70%), Nikhil Kamath (20%), unknown (10%)
    [Nikhil Kamath] Why did you leave Google?
    [Nikesh Arora] It started in 2018 (Nikhil Kamath: Right.) and grew fast.

Rapid back-and-forth is not modelled turn by turn: short cross-talk ("Right.", "Hm.", "Haan")
stays inline in the main line, words kept, so the model sees who reacted without the passage
breaking into one-word lines. Words are never dropped: a one-word "No." can be the whole
stance, and "Twice" can be the correction. (Yash, 26 Dec: don't over-fit cross-talk; an LLM
makes sense of it given who is speaking and who is involved.)

Rules (the tests check each one):

  W1. Consecutive segments with the same speaker are one line: "[Name] text".
  W2. Cross-talk: a line of at most CROSSTALK_WORDS words and CROSSTALK_SECONDS seconds, between
      two lines of one other speaker, joins that speaker's line inline as "(Name: words)".
  W3. A segment without a speaker is "[unknown]"; no name is guessed.
  W4. The header lists every speaker with their share of the passage's seconds, most first;
      the first is the main speaker.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from raven.ingest.types import Segment

CROSSTALK_WORDS = 3
CROSSTALK_SECONDS = 1.5
UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Passage:
    lines: list[str]
    speakers: tuple[tuple[str, float], ...]  # (name, share of seconds), most first

    @property
    def main_speaker(self) -> str | None:
        return self.speakers[0][0] if self.speakers else None

    @property
    def header(self) -> str:
        if not self.speakers:
            return ""
        parts = [
            f"{name} ({'main, ' if i == 0 else ''}{round(share * 100)}%)"
            for i, (name, share) in enumerate(self.speakers)
        ]
        return "Speakers: " + ", ".join(parts)

    @property
    def text(self) -> str:
        return "\n".join([self.header, *self.lines]) if self.lines else ""


def _blocks(segments: Sequence[Segment], labels: Sequence[str | None]) -> list[list]:
    """[speaker, text, seconds] per run of one speaker (W1, W3)."""
    blocks: list[list] = []
    for s, label in zip(segments, labels, strict=True):
        name = label or UNKNOWN
        text = s.text.strip()
        if blocks and blocks[-1][0] == name:
            blocks[-1][1] = f"{blocks[-1][1]} {text}".strip()
            blocks[-1][2] += s.duration
        else:
            blocks.append([name, text, s.duration])
    return blocks


def _is_crosstalk(block: list) -> bool:
    return len(block[1].split()) <= CROSSTALK_WORDS and block[2] <= CROSSTALK_SECONDS


def render_passage(segments: Sequence[Segment], labels: Sequence[str | None]) -> Passage:
    """The passage as tagged lines plus who is involved (W1-W4). `labels`: one per segment."""
    blocks = _blocks(segments, labels)
    seconds: dict[str, float] = {}
    for name, _, secs in blocks:
        seconds[name] = seconds.get(name, 0.0) + secs
    lines: list[list] = []  # [speaker, text]
    i = 0
    while i < len(blocks):
        name, text, _ = blocks[i]
        nxt = blocks[i + 1] if i + 1 < len(blocks) else None
        after = blocks[i + 2] if i + 2 < len(blocks) else None
        # W2: speaker A, short B, A again -> one A line with (B: ...) inline
        while (
            nxt is not None
            and after is not None
            and after[0] == name
            and nxt[0] != name
            and _is_crosstalk(nxt)
        ):
            text = f"{text} ({nxt[0]}: {nxt[1]}) {after[1]}"
            i += 2
            nxt = blocks[i + 1] if i + 1 < len(blocks) else None
            after = blocks[i + 2] if i + 2 < len(blocks) else None
        lines.append([name, text])
        i += 1
    total = sum(seconds.values())
    order = sorted(seconds, key=lambda n: (-seconds[n], list(seconds).index(n)))
    speakers = tuple((n, round(seconds[n] / total, 2) if total else 0.0) for n in order)
    return Passage([f"[{n}] {t}" for n, t in lines], speakers)
