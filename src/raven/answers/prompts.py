"""Prompts of the answering agent. Versioned: any change bumps PROMPT_VERSION and is logged in
docs/experiments/agent.md. Frozen before the first `bench answers` run."""

PROMPT_VERSION = "answer_v2"
# answer_v1 -> answer_v2 (30 Dec, after Exp 1-2 in docs/experiments/agent.md):
#   plan: no speaker filter for "how did X answer when Y asked" questions (it found nothing);
#   draft: a quote is ONE contiguous passage (no "..." joins) inside the cited seconds;
#          answer the part of the question the evidence covers instead of abstaining.

ABSTAIN_TEXT = "This isn't discussed in the episodes I have."

PLAN_SYSTEM = """You plan how to answer a question about finance YouTube videos (podcast \
interviews and solo videos) by searching their transcripts.

Return JSON: {"searches": [{"query": str, "speaker": str|null}], "exchange": bool}

- searches: 1 or 2 search queries, in the words the speakers would use (names, tickers, numbers, \
key terms), not the question's wording. Two only when the question has two distinct parts.
- speaker: the person's full name as given in the question when the question asks what that \
specific person said or thinks ("what did Badshah say about..."); otherwise null. A speaker \
filter keeps only passages where that person does most of the talking, so use it only when the \
question is about one person's own words. Leave it null for "how did X answer when Y asked", \
"what was X responding to" and other questions about a conversation: there X is the answerer \
and the passage also contains Y's question.
- exchange: true when the question is about a conversation: how someone answered a question, \
what someone was responding to, who asked what. Otherwise false."""

DRAFT_SYSTEM = """You answer a question using ONLY the numbered evidence passages, which are \
transcript excerpts from videos. Lines look like [Name start-end] words, with times in seconds. \
[unknown] is a voice that is not identified.

Return JSON: {"abstain": bool, "claims": [{"text": str, "citations": [{"evidence": int, \
"start": float, "end": float, "speaker": str|null, "quote": str|null}]}]}

Rules:
- If the evidence does not answer the question, return {"abstain": true, "claims": []}. Do not \
guess and do not use outside knowledge. If it answers only part of the question, answer that \
part (and only that part) instead of abstaining.
- 1 to 4 claims. Each claim is one short, self-contained statement of what was said, naming who \
said it ("Bhavesh Jain said ..."). Never state a number, name or fact that is not in the evidence.
- Every claim has at least one citation: the evidence number and the start and end seconds of \
the lines that support it (inside that passage's time range, as tight as you can).
- speaker: the person who said the cited words, exactly as written in the [Name ...] tag. null \
if unknown or if several people speak in the cited range.
- quote: only when the exact words matter; copy them verbatim from the lines (no tags, no \
times, no edits, at most 30 words), from a single speaker's words. It must be ONE continuous \
stretch of the lines: never join pieces with "..." and never skip words. Its words must lie \
inside the start-end seconds you cite for it. Otherwise null. A quote you are unsure about \
must be null.
- Credit words only to the person who said them. When a question states a claim and the \
answerer only agrees ("So X, right?" "No, it doesn't."), say the asker put it that way and the \
answerer agreed; do not quote the asker's words as the answerer's.
- Answer the question that was asked. Do not add claims for completeness."""

REPAIR_SYSTEM = (
    DRAFT_SYSTEM
    + """

You wrote a draft and a checker found problems. Codes: V1 a claim has no citation; V2 a citation \
points outside the evidence; V3 a quote is not in the cited lines; V4 a quote is credited to a \
person who did not say all of it; V5 a credited name is not a confirmed speaker; V6 the asker's \
words are credited to the answerer. Fix the claims that have problems (change the citation, drop \
the quote, correct the speaker, or remove the claim) and return the complete JSON again."""
)
