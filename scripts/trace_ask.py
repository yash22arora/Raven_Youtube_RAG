"""Trace one question through planning and retrieval (debugging aid, not part of the app).

    uv run python scripts/trace_ask.py "What are Nikhil Kamath's views on marriage?"

Prints the plan, then for each planned search: the dense and reranked candidates over ALL chunks
(not pre-filtered), each with the planned speaker's share of the chunk's speech and whether the
speaker rule would keep it, where the gold moments land, and what `search()` returns with and
without the speaker filter (since retrieval Exp 3 the filter searches the person's chunks first).
Uses the same caches as the app, so a question already asked costs nothing.
"""

import json
import sys

from sqlalchemy.orm import sessionmaker

from raven.answers.factory import build_agent
from raven.answers.prompts import PLAN_SYSTEM
from raven.config import get_settings
from raven.db import get_engine
from raven.retrieval import legs, tools
from raven.retrieval.search import CANDIDATES, combine, parse_method

GOLD = [
    ("5WOTYJKKits", 534.4, 590.7, "Badshah asks"),
    ("5WOTYJKKits", 1883.2, 1938.6, "Ranbir asks"),
]


def gold_tag(hit) -> str:
    for vid, s, e, label in GOLD:
        if hit.video_id == vid and hit.end > s and hit.start < e:
            return f"  <== GOLD ({label})"
    return ""


def main(question: str) -> None:
    session = sessionmaker(bind=get_engine())()
    settings = get_settings()
    agent, embed, model = build_agent(session)
    toolbox = agent.toolbox
    method = parse_method(settings.retrieval_method)
    print(f"method: {settings.retrieval_method}  candidates per leg: {CANDIDATES}")

    plan = model(PLAN_SYSTEM, f"Question: {question}")
    print("plan:", json.dumps(plan, indent=2))

    for s in plan.get("searches") or [{"query": question, "speaker": None}]:
        query, speaker = s.get("query"), s.get("speaker")
        print(f"\n=== search {query!r}  speaker={speaker!r}")
        vec = embed([query])[0]
        dense = legs.dense(session, vec, CANDIDATES)
        pool = combine(method, [], dense, 30, toolbox.teaser_index)
        reranked = toolbox.reranker(query, pool) if toolbox.reranker else pool
        contexts: dict = {}
        for name, hits in (("dense (before rerank)", dense), ("after dedupe + rerank", reranked)):
            print(f"--- {name}: {len(hits)} hits; showing the first 30")
            for i, h in enumerate(hits[:30], start=1):
                share = ""
                if speaker:
                    if h.video_id not in contexts:
                        contexts[h.video_id] = tools.load_context(session, h.video_id)
                    ctx = contexts[h.video_id]
                    people = ctx.people if ctx else {}
                    who = {n for n in people if tools.name_matches(speaker, n)}
                    sh = tools.speaker_share(ctx, h, who) if who else 0.0
                    keep = "KEEP" if who and tools.speaks_enough(ctx, h, who) else "drop"
                    share = f" {speaker} share {sh:.2f} {keep}"
                where = f"{h.video_id} {h.start:7.1f}-{h.end:7.1f} {h.score:.3f}"
                print(f"{i:>2} {where}{share}{gold_tag(h)}")
        print("--- what search() returns to the agent:")
        for r in toolbox.search(query, 8, None, speaker):
            print(f"   {r.video_id} {r.start:7.1f}-{r.end:7.1f}{gold_tag(r)}")
        if speaker:
            print("--- the same search without the speaker filter:")
            for r in toolbox.search(query, 8, None, None):
                print(f"   {r.video_id} {r.start:7.1f}-{r.end:7.1f}{gold_tag(r)}")
    session.close()


if __name__ == "__main__":
    main(" ".join(sys.argv[1:]) or "What are Nikhil Kamath's views on marriage?")
