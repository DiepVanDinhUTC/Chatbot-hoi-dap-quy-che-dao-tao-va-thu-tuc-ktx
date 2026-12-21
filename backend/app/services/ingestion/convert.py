"""Chuyển PaddleOCR JSON, PDF (kể cả scan) và DOCX sang Markdown."""

import argparse
import json
from pathlib import Path
from typing import Any

if __package__:
    from .cleaning import clean_blocks
    from .metadata import enrich_metadata, sections_from_markdown
    from .markdown_exporter import blocks_to_markdown
    from .parser import clean_block_content, parse_paddleocr_json
else:
    from cleaning import clean_blocks
    from metadata import enrich_metadata, sections_from_markdown
    from markdown_exporter import blocks_to_markdown
    from parser import clean_block_content, parse_paddleocr_json

DATA_DIR = Path(__file__).resolve().parents[3] / "data"
SUPPORTED_SUFFIXES = {".json", ".pdf", ".docx"}


def parse_with_docling(path: Path, force_ocr: bool = False) -> tuple[dict, list[dict]]:
    """Dùng layout/table model cho PDF, OCR vi/en và DOCX backend của Docling."""
    try:
        from docling.datamodel.base_models import ConversionStatus, InputFormat
        from docling.document_converter import DocumentConverter, PdfFormatOption
        from docling_core.types.doc import TableItem, TextItem
    except ImportError as exc:
        raise RuntimeError(
            "PDF/DOCX requires Docling. Run: "
            "python -m pip install -r backend/requirements-ingestion.txt"
        ) from exc

    format_options = {}
    if path.suffix.lower() == ".pdf":
        try:
            import easyocr  # noqa: F401 - kiểm tra engine trước khi tải model PDF
        except ImportError as exc:
            raise RuntimeError(
                "Vietnamese PDF OCR requires EasyOCR. Run: "
                "python -m pip install -r backend/requirements-ingestion.txt"
            ) from exc
        from docling.datamodel.pipeline_options import EasyOcrOptions, PdfPipelineOptions, TableFormerMode

        options = PdfPipelineOptions()
        options.do_ocr = True
        options.do_table_structure = True
        options.table_structure_options.do_cell_matching = True
        options.table_structure_options.mode = TableFormerMode.ACCURATE
        options.ocr_options = EasyOcrOptions(
            lang=["vi", "en"], use_gpu=False, force_full_page_ocr=force_ocr,
        )
        format_options[InputFormat.PDF] = PdfFormatOption(pipeline_options=options)

    converter = DocumentConverter(
        allowed_formats=[InputFormat.PDF, InputFormat.DOCX], format_options=format_options,
    )
    result = converter.convert(path)
    if result.status != ConversionStatus.SUCCESS:
        raise RuntimeError(f"Docling conversion failed or was incomplete: {result.status}; {result.errors}")
    document = result.document
    metadata: dict[str, Any] = {
        "source_file": path.name, "doc_title": None,
        "doc_number": None, "issued_date": None,
        "page_count": len(document.pages), "warnings": [],
    }
    blocks = []
    for item, _ in document.iterate_items():
        label = item.label.value
        if isinstance(item, TableItem):
            content = item.export_to_html(doc=document, add_caption=False)
            label = "table"
        elif isinstance(item, TextItem):
            content = item.text
            marker = getattr(item, "marker", "")
            if marker and not content.startswith(marker):
                content = f"{marker} {content}"
        else:
            continue
        if not content.strip():
            continue
        provenance = item.prov[0] if item.prov else None
        blocks.append({
            "page": provenance.page_no if provenance else 1,
            "label": label,
            "content": clean_block_content(content, label),
            "bbox": list(provenance.bbox.as_tuple()) if provenance else [],
        })
        if label == "title" and not metadata["doc_title"]:
            metadata["doc_title"] = content
    blocks, removed = clean_blocks(blocks)
    metadata["cleaning"] = {"removed_count": len(removed), "removed_blocks": removed}
    return metadata, blocks


def convert_document(
    path: str | Path, output_dir: str | Path, force_ocr: bool = False,
    document_facts: dict | None = None,
) -> dict:
    path = Path(path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Input document does not exist: {path}")
    if path.suffix.lower() not in SUPPORTED_SUFFIXES:
        raise ValueError(f"Unsupported document format: {path.suffix}")
    if path.suffix.lower() == ".json":
        metadata, blocks = parse_paddleocr_json(path)
        engine = "paddleocr-json"
    else:
        metadata, blocks = parse_with_docling(path, force_ocr=force_ocr)
        engine = "docling"
    if not blocks:
        raise ValueError(f"No text or tables were extracted from {path.name}.")

    document_facts = dict(document_facts or {})
    section_types = document_facts.pop("section_types", {})
    metadata = enrich_metadata(metadata, document_facts)
    markdown = blocks_to_markdown(blocks, metadata.get("warnings"), metadata.get("page_count", 0))
    sections = sections_from_markdown(path.stem, markdown, metadata, section_types)
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"{path.stem}.md"
    report = {
        **metadata, "engine": engine, "block_count": len(blocks),
        "table_count": sum(block["label"] == "table" for block in blocks),
        "markdown_file": output.name,
        "schema_version": 3, "sections_file": f"{path.stem}.sections.json",
        "section_count": len(sections),
    }
    output.write_text(markdown, encoding="utf-8")
    output.with_suffix(".metadata.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    output.with_suffix(".sections.json").write_text(
        json.dumps(sections, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="*", type=Path, help="JSON/PDF/DOCX files or directories")
    parser.add_argument("--output-dir", type=Path, default=DATA_DIR / "markdown")
    parser.add_argument("--force-ocr", action="store_true", help="OCR full PDF pages, including existing text")
    parser.add_argument("--catalog", type=Path, default=DATA_DIR / "document_catalog.json",
                        help="Verified metadata by input filename; unknown facts remain null")
    args = parser.parse_args()
    if args.catalog.is_file():
        catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
        if not isinstance(catalog, dict) or any(not isinstance(v, dict) for v in catalog.values()):
            parser.error("Catalog must map input filenames to metadata objects")
    elif args.catalog != DATA_DIR / "document_catalog.json":
        parser.error(f"Catalog does not exist: {args.catalog}")
    else:
        catalog = {}
    roots = args.inputs or [DATA_DIR / "chunks" / "parsed_json", DATA_DIR / "raw"]
    files = []
    for root in roots:
        if root.is_dir():
            files.extend(sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES))
        elif root.is_file():
            files.append(root)
        elif args.inputs:
            parser.error(f"Input does not exist: {root}")
    files = list(dict.fromkeys(p.resolve() for p in files))
    if not files:
        parser.error("No JSON/PDF/DOCX documents found.")
    names = [p.stem.casefold() for p in files]
    if len(names) != len(set(names)):
        parser.error("Input filenames have the same stem; convert them separately to different output directories.")

    failed = False
    for path in files:
        try:
            report = convert_document(path, args.output_dir, force_ocr=args.force_ocr,
                                      document_facts=catalog.get(path.name))
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"ERROR {path.name}: {exc}")
            failed = True
            continue
        print(f"OK {path.name}: {report['block_count']} blocks, {report['table_count']} tables -> {report['markdown_file']}")
        for warning in report["warnings"]:
            print(f"WARNING page {warning['page']}: {warning['message']}")
        for warning in report["metadata_warnings"]:
            print(f"METADATA {path.name}: {warning}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
