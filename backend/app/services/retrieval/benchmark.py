"""Reproducible local benchmark with resumable indexes and incremental reports."""

import argparse
from datetime import datetime, timezone
import gc
import importlib.metadata
import json
from pathlib import Path
import platform
import time
from types import SimpleNamespace

from .evaluation import corpus_digest, evaluate
from .models import CrossEncoderReranker, SentenceEmbedding
from .pipeline import HybridRetriever
from .qdrant_store import QdrantStore
from .sparse import VietnameseTokenizer
from .runtime import configure_model_cache

DATA = Path(__file__).resolve().parents[3] / "data"
MODELS = {
    "bge": ("BAAI/bge-m3", "5617a9f61b028005a4858fdac845db406aefb181"),
    "e5": ("intfloat/multilingual-e5-base", "d128750597153bb5987e10b1c3493a34e5a4502a"),
    "vietnamese": ("dangvantuan/vietnamese-embedding", "4ab46e46ba5902328ba0742e489e75f787932f2b"),
}
RERANKER = ("BAAI/bge-reranker-v2-m3", "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e")


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chunks-dir", type=Path, default=DATA / "chunks" / "structured")
    parser.add_argument("--dataset", type=Path, default=DATA / "evaluation" / "retrieval-dev.jsonl")
    parser.add_argument("--index-dir", type=Path, default=DATA / "retrieval")
    parser.add_argument("--output", type=Path, default=DATA / "evaluation" / "reports" / "comparison.json")
    parser.add_argument("--models", nargs="+", choices=list(MODELS), default=list(MODELS))
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--reranker-max-tokens", type=int, default=1024)
    args = parser.parse_args()
    configure_model_cache()
    import torch
    from qdrant_client import QdrantClient
    torch.set_num_threads(4)
    if args.device == "cuda" and not torch.cuda.is_available():
        parser.error("CUDA unavailable; install a matching PyTorch CUDA wheel or use --device cpu")
    paths = sorted(args.chunks_dir.glob("*.chunks.json"))
    bundles = [json.loads(p.read_text(encoding="utf-8")) for p in paths]
    if not bundles:
        parser.error("No chunk bundles found")
    cases = [json.loads(line) for line in args.dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    args.index_dir.mkdir(parents=True, exist_ok=True)
    client = QdrantClient(path=str(args.index_dir / "qdrant"))
    report = {"started_at": datetime.now(timezone.utc).isoformat(),
        "python": platform.python_version(), "device": args.device,
        "gpu": torch.cuda.get_device_name(0) if args.device == "cuda" else None,
        "packages": {name: importlib.metadata.version(name) for name in
                     ("torch", "transformers", "sentence-transformers", "qdrant-client", "underthesea", "pyvi")},
        "dataset": args.dataset.name, "reranker": dict(zip(("model", "revision"), RERANKER)),
        "reranker_max_tokens": args.reranker_max_tokens, "reranker_overflow": "window_max",
        "tokenizer": "underthesea", "reports": []}
    try:
        tokenizer = VietnameseTokenizer()
        reranker = None
        for alias in args.models:
            model, revision = MODELS[alias]
            print(f"LOAD embedding: {model}", flush=True)
            embedder = SentenceEmbedding(model, revision=revision, device=args.device,
                                         batch_size=args.batch_size, overflow="window")
            manifest = args.index_dir / f"{alias}.json"
            source = SimpleNamespace(parents=[p for b in bundles for p in b["parents"]],
                                     children=[c for b in bundles for c in b["children"]])
            started = time.perf_counter()
            if manifest.exists():
                store = QdrantStore.load(client, manifest)
                if store.model_id != embedder.model_id or corpus_digest(store) != corpus_digest(source):
                    raise ValueError(f"Existing {manifest} differs; choose another --index-dir")
                build_seconds = None
                print(f"RESUME {alias}: {len(store.children)} children", flush=True)
            else:
                store = QdrantStore.build(client, bundles, embedder, batch_size=args.batch_size)
                store.save(manifest)
                build_seconds = time.perf_counter() - started
                print(f"INDEXED {alias}: {len(store.children)} children in {build_seconds:.1f}s", flush=True)
            if reranker is None:
                print("LOAD reranker", flush=True)
                reranker = CrossEncoderReranker(RERANKER[0], revision=RERANKER[1],
                    device=args.device, batch_size=args.batch_size, max_tokens=args.reranker_max_tokens)
            retriever = HybridRetriever(store, embedder, reranker, tokenizer)
            # Warm up CUDA/model kernels without including cold-start latency in metrics.
            if cases:
                retriever.search(cases[0]["query"], filters=cases[0].get("filters"))
            print(f"EVALUATE {alias}: {len(cases)} queries", flush=True)
            measured = evaluate(retriever, cases, progress=lambda done, total, seconds:
                print(f"  {alias}: {done}/{total}, {seconds:.2f}s", flush=True))
            measured.update({"alias": alias, "build_seconds": build_seconds,
                             "child_count": len(store.children), "parent_count": len(store.parents)})
            report["reports"].append(measured)
            write_json(args.output, report)
            print(json.dumps({"alias": alias, "metrics": measured["metrics"],
                              "mean_query_seconds": measured["mean_query_seconds"]}), flush=True)
            # Real model sanity check: keep a query result with citations for review.
            write_json(args.index_dir / f"{alias}-example.json",
                       retriever.search(cases[0]["query"], filters=cases[0].get("filters")))
            del retriever, embedder
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
    finally:
        client.close()


if __name__ == "__main__":
    main()
