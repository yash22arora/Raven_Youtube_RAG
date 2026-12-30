# Retrieval tools, in short

All in `raven.retrieval.tools`; time-anchored (no chunk ids reach a caller).

| Tool | Returns |
|---|---|
| `search(session, query, embed, k=8, video_ids=None, speaker=None, teaser_index=None, method=None)` | `SearchResult`: video id / title / channel, start, end, `url`, `timestamp_label`, speakers (name, attribution, role), topics, exact text. `speaker` keeps chunks where that person has MORE than half the speech seconds; only `verified` / `probable` names match; the search looks 20x deeper (k x 20 candidates) because the filter discards most. |
| `get_exchange(session, video_id, t)` | `ExchangeView` (asker, answerers, kind, question span, question and answer text, speaker-tagged) for the stored exchange covering `t`, or None. Whatever the stored labeler decided (host rules by default: guests who ask the host are not exchanges yet). |
| `get_context(session, video_id, start, end, pad=30)` | `ContextView`: header with speaker shares + `[Name] words` lines; unnamed voices are `[unknown]`. |
| `get_turns(session, video_id, speaker, start=None, end=None)` | `TurnText` per uninterrupted run of that person's caption lines. Unknown voices cannot be asked for. |

Rules: a voice is shown with a name only when its attribution is verified or probable; an
unnamed asker is `None`, never `SPEAKER_03`. `name_matches("badshah", "Badshah")` and
`("nikhil", "Nikhil Kamath")` are true; matching is by whole words.

`TeaserIndex.build(session)` (in `retrieval.search`) maps teaser chunks to their later originals
for `+dedupe`; the API builds it once per process.
