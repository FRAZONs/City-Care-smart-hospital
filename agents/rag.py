"""RAG over the synthetic hospital knowledge base with source citations.
Local keyword retriever by default; the same interface can be pointed at Azure AI Search (SEARCH_ENDPOINT/SEARCH_INDEX)."""
import re, time
from common import telemetry
from data.seed import KB

_tok = lambda s: set(re.findall(r"[a-z]{3,}", s.lower()))


def retrieve(query: str, k: int = 3) -> list[dict]:
    t0 = time.time(); q = _tok(query)
    scored = sorted(((len(q & _tok(d["text"] + " " + d["source"])), d) for d in KB), key=lambda x: -x[0])
    hits = [{"id": d["id"], "source": d["source"], "text": d["text"]} for s, d in scored[:k] if s > 0]
    with telemetry.span("rag.retrieve", index="hospital-kb", k=k, hits=len(hits), latency_ms=round((time.time() - t0) * 1000, 1)):
        pass
    if not hits:
        telemetry.counter("sh.rag.empty")
    return hits
