"""Evaluate a real configured LLM and compare retrieval against the same baseline."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import time
from types import SimpleNamespace

from .benchmark import RERANKER, write_json
from .cli import LLM_CONFIG, make_embedder, make_transformer
from .evaluation import evaluate
from .models import CrossEncoderReranker
from .pipeline import HybridRetriever
from .qdrant_store import QdrantStore
from .runtime import configure_model_cache
from .sparse import VietnameseTokenizer
from .transformation import SYSTEM_PROMPT
from .transformed import TransformedRetriever

DATA = Path(__file__).resolve().parents[3] / "data"


def plan_checks(case, plan):
    rows = plan["subqueries"]
    expected = set(case.get("expected_intents", []))
    numbers = case.get("shared_numbers", [])
    return {"intent_match": {row["intent"] for row in rows} == expected if expected else None,
        "decomposition_match": (case.get("min_subqueries", 1) <= len(rows) <= case.get("max_subqueries", 4))
            if "min_subqueries" in case or "max_subqueries" in case else None,
        "shared_conditions_preserved": all(set(numbers) <= set(re.findall(r"\d+", row["question"])) for row in rows)
            if numbers else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llm-config", type=Path, default=LLM_CONFIG)
    parser.add_argument("--dataset", type=Path, default=DATA / "evaluation/query-transform-dev.jsonl")
    parser.add_argument("--manifest", type=Path, default=DATA / "retrieval/e5.json")
    parser.add_argument("--output", type=Path, default=DATA / "evaluation/reports/query-transformation.json")
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--plans-only", action="store_true")
    args = parser.parse_args()
    transformer = make_transformer(SimpleNamespace(query_transform="llm", llm_config=args.llm_config,
        llm_model=None, llm_base_url=None, llm_timeout=None, strict_transform=True))
    raw = args.dataset.read_bytes()
    cases = [json.loads(line) for line in raw.decode("utf-8-sig").splitlines() if line.strip()]
    if not cases:
        parser.error("Evaluation dataset cannot be empty")
    report = {"started_at": datetime.now(timezone.utc).isoformat(), "model": transformer.planner.model,
        "base_url": transformer.planner.base_url, "timeout": transformer.planner.timeout,
        "prompt_sha256": hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
        "dataset": args.dataset.name, "dataset_sha256": hashlib.sha256(raw).hexdigest(),
        "planning": [], "notes": ["Development set; labels are not independently reviewed.",
            "Automated checks do not establish semantic equivalence or answer accuracy."]}
    installation = DATA / "retrieval/llm/installation.json"
    if installation.exists():
        report["installation"] = json.loads(installation.read_text(encoding="utf-8"))
    for i, case in enumerate(cases, 1):
        started = time.perf_counter()
        row = {"id": case.get("id", str(i)), "query": case["query"]}
        try:
            plan = transformer.transform(case["query"])
            row.update({"success": True, "plan": plan, "checks": plan_checks(case, plan)})
        except ValueError as exc:
            row.update({"success": False, "error_type": type(exc.__cause__ or exc).__name__})
        row["seconds"] = time.perf_counter() - started
        report["planning"].append(row)
        print(f"PLAN {i}/{len(cases)}: {row['success']}, {row['seconds']:.2f}s", flush=True)
        write_json(args.output, report)
    passed = [row for row in report["planning"] if row["success"]]
    report["planning_summary"] = {"count": len(cases), "valid_plans": len(passed),
        "valid_plan_rate": len(passed) / len(cases),
        "mean_seconds": sum(row["seconds"] for row in report["planning"]) / len(cases)}
    for check in ("intent_match", "decomposition_match", "shared_conditions_preserved"):
        eligible = [row for row in passed if row["checks"][check] is not None]
        report["planning_summary"][check + "_rate"] = (
            sum(row["checks"][check] for row in eligible) / len(eligible) if eligible else None)
        report["planning_summary"][check + "_count"] = len(eligible)
    write_json(args.output, report)
    if args.plans_only:
        print(json.dumps(report["planning_summary"], ensure_ascii=False, indent=2))
        return

    configure_model_cache()
    import torch
    from qdrant_client import QdrantClient
    torch.set_num_threads(4)
    cached = {row["query"]: row["plan"] for row in passed}
    # Keep only pairs with valid LLM plans and relevance labels, and disclose
    # excluded failures. Cached plans avoid paying for a second LLM inference.
    pairs = [case for case in cases if case.get("relevant_parent_ids") and case["query"] in cached]
    report["retrieval_pair_count"] = len(pairs)
    report["retrieval_excluded_plan_failures"] = [case["query"] for case in cases
        if case.get("relevant_parent_ids") and case["query"] not in cached]
    if not pairs:
        raise ValueError("No labeled cases with valid LLM plans")
    report["notes"].append("Paired retrieval timings use cached real LLM plans; LLM planning latency is reported separately.")
    client = QdrantClient(path=str(DATA / "retrieval/qdrant"))
    try:
        store = QdrantStore.load(client, args.manifest)
        print("Loading embedding and reranker", flush=True)
        embedder = make_embedder(store, args.device)
        reranker = CrossEncoderReranker(RERANKER[0], revision=RERANKER[1],
            device=args.device, batch_size=4, max_tokens=1024)
        baseline = HybridRetriever(store, embedder, reranker, VietnameseTokenizer())
        baseline.search(pairs[0]["query"])
        for mode in ("off", "llm"):
            if mode == "llm":
                def replay(query):
                    # QueryTransformer supplies abbreviation-normalized text.
                    from .transformation import expand_abbreviations
                    plan = next(value for key, value in cached.items() if expand_abbreviations(key.strip()) == query)
                    return {key: plan[key] for key in ("rewritten_query", "subqueries")}
                from .transformation import QueryTransformer
                retriever = TransformedRetriever(baseline, QueryTransformer(replay, strict=True))
            else:
                retriever = baseline
            report["retrieval_" + mode] = evaluate(retriever, pairs,
                progress=lambda done, total, seconds: print(f"{mode}: {done}/{total}, {seconds:.2f}s", flush=True))
            write_json(args.output, report)
        report["gpu"] = torch.cuda.get_device_name(0) if args.device == "cuda" else None
        report["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_json(args.output, report)
        print(json.dumps({"planning": report["planning_summary"],
            "retrieval_off": report["retrieval_off"]["metrics"]["reranked"],
            "retrieval_llm": report["retrieval_llm"]["metrics"]["reranked"]}, indent=2))
    finally:
        client.close()


if __name__ == "__main__":
    main()
