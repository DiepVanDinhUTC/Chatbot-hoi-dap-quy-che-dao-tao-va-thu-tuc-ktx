"""Binary parent-level relevance metrics, deduplicated before measuring."""

import hashlib
import json
import math
import time


def metrics(parent_ids, relevant, k):
    if not relevant or k <= 0:
        raise ValueError("Need nonempty relevance judgments and positive k")
    ranked = list(dict.fromkeys(parent_ids))[:k]
    gains = [int(p in relevant) for p in ranked]
    dcg = sum(g / math.log2(rank + 2) for rank, g in enumerate(gains))
    ideal = sum(1 / math.log2(rank + 2) for rank in range(min(k, len(relevant))))
    return {"recall": sum(gains) / len(relevant),
            "mrr": next((1 / (i + 1) for i, g in enumerate(gains) if g), 0.0),
            "ndcg": dcg / ideal}


def corpus_digest(store):
    records = {"children": sorted(store.children, key=lambda c: c["id"]),
               "parents": sorted(store.parents, key=lambda p: p["id"])}
    return hashlib.sha256(json.dumps(records, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def evaluate(retriever, cases, *, branch_k=30, fusion_k=30, top_k=6, progress=None):
    if not cases:
        raise ValueError("Evaluation dataset cannot be empty")
    known = set(retriever.parents)
    for case in cases:
        relevant = set(case["relevant_parent_ids"])
        if not relevant or not relevant <= known:
            raise ValueError("Every evaluation case needs known relevant parent IDs")
    stages = {stage: [] for stage in ("dense", "sparse", "fused", "reranked")}
    rows = []
    for case in cases:
        started = time.perf_counter()
        result = retriever.search(case["query"], filters=case.get("filters"),
                                  branch_k=branch_k, fusion_k=fusion_k, top_k=top_k)
        elapsed = time.perf_counter() - started
        row = {"query": case["query"], "seconds": elapsed, "metrics": {},
               "timings": result["timings"], "parent_rankings": {},
               "relevant_parent_ids": case["relevant_parent_ids"]}
        if "transformation" in result:
            row["transformation"] = result["transformation"]
        for stage in stages:
            hits = result["results"] if stage == "reranked" else result[stage]
            parents = [retriever.children[h["id"]]["parent_id"] for h in hits]
            values = metrics(parents, set(case["relevant_parent_ids"]), top_k)
            row["metrics"][stage] = values
            row["parent_rankings"][stage] = list(dict.fromkeys(parents))
            stages[stage].append(values)
        rows.append(row)
        if progress is not None:
            progress(len(rows), len(cases), elapsed)
    return {"model_id": retriever.embedder.model_id, "query_count": len(cases),
            "corpus_sha256": corpus_digest(retriever.store),
            "metric_unit": "distinct parents within retrieved child candidates",
            "k": top_k, "branch_k": branch_k, "fusion_k": fusion_k,
            "mean_query_seconds": sum(r["seconds"] for r in rows) / len(rows),
            "mean_stage_seconds": {stage: sum(r["timings"][stage] for r in rows) / len(rows)
                                   for stage in ("dense", "sparse", "fusion", "rerank")},
            "metrics": {stage: {key: sum(v[key] for v in values) / len(values)
                                  for key in ("recall", "mrr", "ndcg")}
                        for stage, values in stages.items()}, "queries": rows}
