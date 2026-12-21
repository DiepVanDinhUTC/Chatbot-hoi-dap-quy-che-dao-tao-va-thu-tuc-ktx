"""Build structure-aware chunks from stage-1 sections; optionally embed/index them."""

import argparse
import importlib
import json
from pathlib import Path

if __package__:
    from .chunking import chunk_sections, write_chunks
    from .indexing import ParentChildIndex
else:
    from chunking import chunk_sections, write_chunks
    from indexing import ParentChildIndex

DATA_DIR = Path(__file__).resolve().parents[3] / "data"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="*", type=Path, help="*.sections.json files or directories")
    parser.add_argument("--output-dir", type=Path, default=DATA_DIR / "chunks" / "structured")
    parser.add_argument("--large-chunk-chars", type=int, default=12000)
    parser.add_argument("--embedder", help="Configured Python callable module:function, taking list[str]")
    parser.add_argument("--model-id", help="Exact embedding model revision and input configuration")
    parser.add_argument("--batch-size", type=int, default=32)
    args = parser.parse_args()
    if bool(args.embedder) != bool(args.model_id):
        parser.error("--embedder and --model-id must be supplied together")
    if args.batch_size <= 0 or args.large_chunk_chars <= 0:
        parser.error("Batch size and large chunk threshold must be positive")
    files = []
    for root in args.inputs or [DATA_DIR / "markdown"]:
        if root.is_dir():
            files.extend(sorted(root.rglob("*.sections.json")))
        elif root.is_file() and root.name.endswith(".sections.json"):
            files.append(root)
        else:
            parser.error(f"Expected a sections file or directory: {root}")
    files = list(dict.fromkeys(path.resolve() for path in files))
    if not files:
        parser.error("No sections files found; run convert.py first")
    names = [path.name.removesuffix(".sections.json") for path in files]
    if len(set(name.casefold() for name in names)) != len(names):
        parser.error("Duplicate input names; use separate output directories")
    bundles = []
    try:
        # Prepare all inputs before replacing any outputs.
        for path in files:
            sections = json.loads(path.read_text(encoding="utf-8"))
            bundle = chunk_sections(sections, large_chunk_chars=args.large_chunk_chars)
            report_path = path.with_name(path.name.replace(".sections.json", ".metadata.json"))
            report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else {}
            bundle["source_warnings"] = report.get("warnings", [])
            bundle["metadata_warnings"] = report.get("metadata_warnings", [])
            bundles.append(bundle)
        all_ids = [parent["id"] for bundle in bundles for parent in bundle["parents"]]
        if len(all_ids) != len(set(all_ids)):
            raise ValueError("Duplicate section IDs across documents")
        index = None
        if args.embedder:
            module, function = args.embedder.split(":", 1)
            embed = getattr(importlib.import_module(module), function)
            index = ParentChildIndex.build(bundles, embed, args.model_id, args.batch_size)
        for name, bundle in zip(names, bundles):
            result = write_chunks(bundle, args.output_dir, name)
            print(f"OK {name}: {result['parent_count']} parents, {result['child_count']} children, "
                  f"{result['table_count']} tables -> {result['chunks_file']}")
            for warning in bundle["warnings"] + bundle["source_warnings"]:
                print(f"WARNING {name}: {json.dumps(warning, ensure_ascii=False)}")
        if index is not None:
            index.save(args.output_dir / "vector-index.json")
            print(f"Indexed {len(index.children)} children, dimension={index.dimension}, model={index.model_id}")
        else:
            print("Embedding inputs ready. No vectors generated: supply --embedder and --model-id to index.")
    except (OSError, ValueError, KeyError, TypeError, ImportError, AttributeError, RuntimeError) as exc:
        parser.exit(1, f"ERROR: {exc}\n")


if __name__ == "__main__":
    main()
