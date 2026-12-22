"""Dense + BM25 -> reciprocal rank fusion -> cross encoder -> cited children."""

import math
import time
from threading import Lock

from .sparse import BM25Index, validate_filters


def reciprocal_rank_fusion(rankings, limit=30, k=60):
    if limit <= 0 or not math.isfinite(k) or k <= 0:
        raise ValueError("RRF limit and k must be positive")
    fused = {}
    for name, hits in rankings.items():
        seen = set()
        for rank, hit in enumerate(hits, 1):
            child_id = hit["id"]
            if child_id in seen:
                continue
            seen.add(child_id)
            result = fused.setdefault(child_id, {"id": child_id, "rrf_score": 0.0, "ranks": {}})
            result["rrf_score"] += 1 / (k + rank)
            result["ranks"][name] = rank
    return sorted(fused.values(), key=lambda h: (-h["rrf_score"], h["id"]))[:limit]


class HybridRetriever:
    def __init__(self, store, embedder, reranker, tokenizer):
        if store.model_id != embedder.model_id:
            raise ValueError("Query embedding configuration differs from indexed configuration")
        self.store, self.embedder, self.reranker = store, embedder, reranker
        self.children = {c["id"]: c for c in store.children}
        self.parents = {p["id"]: p for p in store.parents}
        self.sparse = BM25Index(store.children, tokenizer)
        # Parallel subqueries share model instances; serialize GPU/model access.
        self._embedding_lock, self._reranker_lock = Lock(), Lock()

    def search(self, query, *, filters=None, branch_k=30, fusion_k=30, top_k=6, rrf_k=60):
        if not query.strip():
            raise ValueError("Query cannot be empty")
        if not 0 < top_k <= fusion_k <= branch_k:
            raise ValueError("Require 0 < top_k <= fusion_k <= branch_k")
        filters = validate_filters(filters)
        started = time.perf_counter()
        with self._embedding_lock:
            vectors = self.embedder.encode_queries([query])
        if len(vectors) != 1:
            raise ValueError("Expected one query vector")
        dense = self.store.search(vectors[0], branch_k, filters)
        dense_end = time.perf_counter()
        sparse = self.sparse.search(query, branch_k, filters)
        sparse_end = time.perf_counter()
        fused = reciprocal_rank_fusion({"dense": dense, "sparse": sparse}, fusion_k, rrf_k)
        fused_end = time.perf_counter()
        with self._reranker_lock:
            scores = list(self.reranker.score(query, [self.children[h["id"]]["embedding_text"] for h in fused])) if fused else []
        reranked_end = time.perf_counter()
        if len(scores) != len(fused) or any(not math.isfinite(float(s)) for s in scores):
            raise ValueError("Reranker must return one finite score per candidate")
        ranked = [{**hit, "rerank_score": float(score)} for hit, score in zip(fused, scores)]
        ranked.sort(key=lambda h: (-h["rerank_score"], -h["rrf_score"], h["id"]))
        contexts = []
        for hit in ranked[:top_k]:
            child = self.children[hit["id"]]
            contexts.append({**hit, "chunk": child, "parent": self.parents[child["parent_id"]]})
        # Parents retain legal context/citations; the bounded LLM input is child text.
        return {"query": query, "dense": dense, "sparse": sparse, "fused": fused,
                "results": contexts, "timings": {"dense": dense_end - started,
                    "sparse": sparse_end - dense_end, "fusion": fused_end - sparse_end,
                    "rerank": reranked_end - fused_end}}
