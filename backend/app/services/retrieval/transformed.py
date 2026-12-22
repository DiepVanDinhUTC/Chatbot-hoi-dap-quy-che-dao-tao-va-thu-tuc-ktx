"""Parallel routed retrieval and deterministic, coverage-preserving context merge."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
import math
import time

from .pipeline import reciprocal_rank_fusion
from .sparse import validate_filters
from .transformation import INTENT_FILTERS


class TransformedRetriever:
    def __init__(self, retriever, transformer, *, max_workers=4, recency_weight=0.002):
        if type(max_workers) is not int or not 1 <= max_workers <= 4:
            raise ValueError("max_workers must be in 1..4")
        if not math.isfinite(recency_weight) or not 0 <= recency_weight <= 0.01:
            raise ValueError("recency_weight must be in 0..0.01")
        self.retriever, self.transformer = retriever, transformer
        self.max_workers, self.recency_weight = max_workers, recency_weight
        # Preserve the evaluation interface of HybridRetriever.
        for key in ("store", "embedder", "children", "parents"):
            setattr(self, key, getattr(retriever, key))

    def search(self, query, *, filters=None, branch_k=30, fusion_k=30, top_k=6, rrf_k=60):
        if not 0 < top_k <= fusion_k <= branch_k or not math.isfinite(rrf_k) or rrf_k <= 0:
            raise ValueError("Invalid retrieval limits or RRF constant")
        filters = dict(validate_filters(filters))
        started = time.perf_counter()
        plan = self.transformer.transform(query)
        planned_at = time.perf_counter()
        jobs = []
        for row in plan["subqueries"]:
            routed = dict(filters)
            doc_type = INTENT_FILTERS.get(row["intent"])
            if doc_type:
                if "doc_type" in routed and routed["doc_type"] != doc_type:
                    plan["warnings"].append("Explicit doc_type overrides a conflicting inferred intent.")
                else:
                    routed["doc_type"] = doc_type
            jobs.append({**row, "filters": routed,
                         "search_query": " ".join([row["question"], *row["expansions"]])})

        def retrieve(job):
            return self.retriever.search(job["search_query"], filters=job["filters"],
                branch_k=branch_k, fusion_k=fusion_k, top_k=fusion_k, rrf_k=rrf_k)

        with ThreadPoolExecutor(max_workers=min(self.max_workers, len(jobs))) as executor:
            branches = list(executor.map(retrieve, jobs))
        rankings = []
        current_year = date.today().year
        for index, branch in enumerate(branches):
            hits = branch["results"]
            def year(hit):
                metadata = hit["chunk"]["metadata"]
                value = metadata.get("effective_year")
                return value if type(value) is int and 1900 <= value <= current_year and metadata.get("status") != "đã thay thế" else None
            years = [year(hit) for hit in hits if year(hit) is not None]
            oldest, newest = min(years, default=0), max(years, default=0)
            ranked = []
            # Only reorder retrieved evidence; never discard older/unknown-year text.
            for rank, hit in enumerate(hits, 1):
                value = year(hit)
                bonus = self.recency_weight * (value - oldest) / (newest - oldest) if (
                    value is not None and newest > oldest and "effective_year" not in filters) else 0.0
                ranked.append({**hit, "selection_score": 1 / (rrf_k + rank) + bonus,
                               "subquery_indices": [index]})
            ranked.sort(key=lambda hit: (-hit["selection_score"], hit["id"]))
            rankings.append(ranked)
            jobs[index]["result_count"] = len(ranked)
            if not ranked:
                plan["warnings"].append(f"No evidence found for subquery {index}; do not infer an answer for this intent.")

        # Round-robin gives each intent a chance before adding more of the same intent.
        merged, selected = {}, []
        for rank in range(max(map(len, rankings), default=0)):
            for hits in rankings:
                if rank >= len(hits):
                    continue
                hit = hits[rank]
                if hit["id"] in merged:
                    merged[hit["id"]]["subquery_indices"].extend(hit["subquery_indices"])
                else:
                    merged[hit["id"]] = dict(hit)
                    selected.append(merged[hit["id"]])
        results = selected[:top_k]
        if top_k < len(jobs):
            plan["warnings"].append("top_k is smaller than the number of subqueries; some intents may lack context.")
        if any(hit["chunk"]["metadata"].get("status") != "còn hiệu lực" for hit in results):
            plan["warnings"].append("Some document statuses are unverified or replaced; recency is not proof of current legal validity.")
        timings = {key: sum(branch["timings"][key] for branch in branches)
                   for key in ("dense", "sparse", "fusion", "rerank")}
        timings.update({"transformation": planned_at - started, "total": time.perf_counter() - started})
        payload = {"query": query, "transformation": {**plan, "subqueries": jobs},
                   "results": results, "branches": branches, "timings": timings}
        for stage in ("dense", "sparse", "fused"):
            payload[stage] = reciprocal_rank_fusion(
                {f"subquery_{i}": branch[stage] for i, branch in enumerate(branches)}, fusion_k, rrf_k)
        return payload
