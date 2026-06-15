"""Request-scoped, in-memory ranking only. Nothing is persisted."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from slack_knowledge_agent.models import SearchHit

_TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def rank_search_hits(query: str, hits: list[SearchHit], top_k: int) -> list[SearchHit]:
    """
    Rerank search hits for the current request using BM25 when available,
    otherwise fall back to simple term overlap scoring.
    """
    if not hits or not query.strip():
        return hits[:top_k]

    documents = [
        f"{h.channel} {h.author} {h.text}".strip()
        for h in hits
    ]

    try:
        from rank_bm25 import BM25Okapi

        tokenized_docs = [_tokenize(doc) for doc in documents]
        tokenized_query = _tokenize(query)
        if not tokenized_query:
            return hits[:top_k]
        bm25 = BM25Okapi(tokenized_docs)
        scores = bm25.get_scores(tokenized_query)
        ranked = sorted(
            zip(hits, scores, strict=True),
            key=lambda pair: pair[1],
            reverse=True,
        )
        return [hit for hit, _ in ranked[:top_k]]
    except ImportError:
        return _overlap_rank(query, hits, top_k)


def _overlap_rank(query: str, hits: list[SearchHit], top_k: int) -> list[SearchHit]:
    query_terms = set(_tokenize(query))
    if not query_terms:
        return hits[:top_k]

    def score(hit: SearchHit) -> int:
        doc_terms = set(_tokenize(f"{hit.channel} {hit.author} {hit.text}"))
        return len(query_terms & doc_terms)

    return sorted(hits, key=score, reverse=True)[:top_k]
