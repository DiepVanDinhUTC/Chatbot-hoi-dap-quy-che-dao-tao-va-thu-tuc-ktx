"""Build, query and compare hybrid retrieval snapshots (run from repository root)."""

import argparse
import json
import os
from pathlib import Path

from .evaluation import corpus_digest, evaluate
from .models import CrossEncoderReranker, SentenceEmbedding
from .pipeline import HybridRetriever
from .qdrant_store import QdrantStore
from .sparse import VietnameseTokenizer, validate_filters
from .runtime import configure_model_cache
from .transformation import ChatCompletionPlanner, QueryTransformer
from .transformed import TransformedRetriever

DATA = Path(__file__).resolve().parents[3] / "data"
LLM_CONFIG = Path(__file__).resolve().parents[3] / "config" / "query-llm.json"


def transformation_options(parser, default="off"):
    parser.add_argument("--query-transform", choices=["off", "rules", "llm"], default=default)
    parser.add_argument("--llm-config", type=Path, default=LLM_CONFIG,
                        help="Local JSON defaults; CLI options and environment take precedence")
    parser.add_argument("--llm-model", default=os.getenv("QUERY_LLM_MODEL"))
    parser.add_argument("--llm-base-url", default=os.getenv("QUERY_LLM_BASE_URL"))
    parser.add_argument("--llm-timeout", type=float)
    parser.add_argument("--strict-transform", action="store_true", help="Fail instead of fallback if LLM planning fails")


def make_transformer(args):
    planner = None
    if args.query_transform == "llm":
        settings = json.loads(args.llm_config.read_text(encoding="utf-8-sig")) if args.llm_config.exists() else {}
        if not isinstance(settings, dict) or set(settings) - {"model", "base_url", "timeout", "structured_output"}:
            raise ValueError("LLM configuration supports only model, base_url, timeout and structured_output")
        planner = ChatCompletionPlanner(args.llm_model or settings.get("model"),
            base_url=args.llm_base_url or settings.get("base_url", "http://localhost:11434/v1"),
            api_key=os.getenv("QUERY_LLM_API_KEY"),
            structured_output=settings.get("structured_output", False),
            timeout=args.llm_timeout if args.llm_timeout is not None else settings.get("timeout", 30))
    return QueryTransformer(planner, strict=args.strict_transform)


def make_embedder(store, device):
    config = json.loads(store.model_id)
    return SentenceEmbedding(config["model"], revision=config["revision"], device=device,
        max_tokens=config["max_tokens"], query_prefix=config["query_prefix"],
        passage_prefix=config["passage_prefix"], overflow=config.get("overflow", "error"),
        overlap_chars=config.get("overlap_chars", 80), preprocessing=config.get("preprocessing", "none"))


def parse_filters(args):
    if args.filters_file:
        filters = json.loads(args.filters_file.read_text(encoding="utf-8-sig"))
    elif args.filters is not None:
        filters = json.loads(args.filters)
    else:
        filters = {}
        for item in args.filter or []:
            if "=" not in item:
                raise ValueError("--filter expects key=value")
            key, value = item.split("=", 1)
            if key in filters:
                raise ValueError(f"Duplicate filter key: {key}")
            try:
                filters[key] = json.loads(value)
            except ValueError:
                filters[key] = value
    if not isinstance(filters, dict):
        raise ValueError("Filters must be a JSON object")
    return validate_filters(filters)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    location = parser.add_mutually_exclusive_group()
    location.add_argument("--qdrant-path", type=Path, default=DATA / "retrieval" / "qdrant")
    location.add_argument("--qdrant-url", help="Server URL; optional QDRANT_API_KEY env var")
    parser.add_argument("--device", help="cpu, cuda, ...; default auto")
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="Inspect query transformation without loading retrieval models")
    plan.add_argument("query")
    transformation_options(plan, default="rules")
    build = commands.add_parser("build")
    build.add_argument("--chunks-dir", type=Path, default=DATA / "chunks" / "structured")
    build.add_argument("--manifest", type=Path, required=True)
    build.add_argument("--model", default="BAAI/bge-m3")
    build.add_argument("--revision", help="Pin a model commit for reproducibility")
    build.add_argument("--query-prefix")
    build.add_argument("--passage-prefix")
    build.add_argument("--max-tokens", type=int)
    build.add_argument("--batch-size", type=int, default=16)
    build.add_argument("--overflow", choices=["error", "window"], default="window")
    for name in ("search", "evaluate"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--manifest", type=Path, nargs="+" if name == "evaluate" else None, required=True)
        cmd.add_argument("--tokenizer", choices=["underthesea", "regex"], default="underthesea")
        cmd.add_argument("--reranker", default="BAAI/bge-reranker-v2-m3")
        cmd.add_argument("--reranker-revision")
        cmd.add_argument("--reranker-max-tokens", type=int, default=1024)
        cmd.add_argument("--branch-k", type=int, default=30)
        cmd.add_argument("--fusion-k", type=int, default=30)
        cmd.add_argument("--top-k", type=int, default=6)
        cmd.add_argument("--output", type=Path)
        transformation_options(cmd)
        cmd.add_argument("--query-workers", type=int, default=4)
        cmd.add_argument("--recency-weight", type=float, default=0.002)
        if name == "search":
            cmd.add_argument("query")
            filtering = cmd.add_mutually_exclusive_group()
            filtering.add_argument("--filters", help='JSON exact scalar metadata filters')
            filtering.add_argument("--filters-file", type=Path, help="UTF-8 JSON file (avoids shell escaping)")
            filtering.add_argument("--filter", action="append", help="Repeat key=value; numbers/bools are typed")
        else:
            cmd.add_argument("--dataset", type=Path, required=True, help="JSONL parent-level relevance judgments")
    args = parser.parse_args()
    configure_model_cache()
    client = None
    try:
        if args.command == "plan":
            if args.query_transform == "off":
                raise ValueError("plan requires --query-transform rules or llm")
            print(json.dumps(make_transformer(args).transform(args.query), ensure_ascii=False, indent=2))
            return
        transformer = make_transformer(args) if args.command != "build" and args.query_transform != "off" else None

        def wrap(retriever):
            return TransformedRetriever(retriever, transformer, max_workers=args.query_workers,
                recency_weight=args.recency_weight) if transformer is not None else retriever

        from qdrant_client import QdrantClient
        client = QdrantClient(url=args.qdrant_url, api_key=os.getenv("QDRANT_API_KEY")) if args.qdrant_url else QdrantClient(path=str(args.qdrant_path))
        if args.command == "build":
            paths = sorted(args.chunks_dir.glob("*.chunks.json"))
            if not paths:
                raise ValueError("No *.chunks.json found; run ingestion/build_index.py first")
            bundles = [json.loads(p.read_text(encoding="utf-8")) for p in paths]
            embedder = SentenceEmbedding(args.model, revision=args.revision, device=args.device,
                batch_size=args.batch_size, max_tokens=args.max_tokens,
                query_prefix=args.query_prefix, passage_prefix=args.passage_prefix,
                overflow=args.overflow)
            store = QdrantStore.build(client, bundles, embedder, batch_size=args.batch_size)
            store.save(args.manifest)
            payload = {"manifest": str(args.manifest), "collection": store.collection,
                       "children": len(store.children), "dimension": store.dimension}
        else:
            query_filters = parse_filters(args) if args.command == "search" else None
            tokenizer = VietnameseTokenizer(args.tokenizer)
            reranker = CrossEncoderReranker(args.reranker, revision=args.reranker_revision,
                device=args.device, max_tokens=args.reranker_max_tokens)
            options = dict(branch_k=args.branch_k, fusion_k=args.fusion_k, top_k=args.top_k)
            if args.command == "search":
                store = QdrantStore.load(client, args.manifest)
                retriever = wrap(HybridRetriever(store, make_embedder(store, args.device), reranker, tokenizer))
                payload = retriever.search(args.query, filters=query_filters, **options)
            else:
                cases = [json.loads(line) for line in args.dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
                payload = []
                expected_corpus = None
                for path in args.manifest:
                    store = QdrantStore.load(client, path)
                    digest = corpus_digest(store)
                    if expected_corpus is not None and digest != expected_corpus:
                        raise ValueError("Embedding comparison requires identical corpus snapshots")
                    expected_corpus = digest
                    retriever = wrap(HybridRetriever(store, make_embedder(store, args.device), reranker, tokenizer))
                    report = evaluate(retriever, cases, **options)
                    report.update({"manifest": str(path), "tokenizer": args.tokenizer,
                        "reranker": args.reranker, "reranker_revision": args.reranker_revision,
                        "reranker_max_tokens": args.reranker_max_tokens})
                    report.update({"query_transform": args.query_transform,
                                   "llm_model": transformer.planner.model if args.query_transform == "llm" else None,
                                   "recency_weight": args.recency_weight if transformer is not None else 0})
                    payload.append(report)
                    # Release one embedding model before loading the next.
                    del retriever
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    except (ValueError, KeyError, OSError, ImportError, RuntimeError) as exc:
        parser.exit(1, f"ERROR: {exc}\n")
    finally:
        if client is not None:
            client.close()


if __name__ == "__main__":
    main()
