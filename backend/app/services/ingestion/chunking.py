"""Lossless legal chunks: article parents, clause children and intact tables."""

import json
import re
from pathlib import Path

TABLE = re.compile(r"<table\b[^>]*>.*?</table\s*>", re.I | re.S)
CLAUSE = re.compile(r"^(?:###\s+)?(?:Khoản\s+(\d+)\b|([0-9]+)[.)]\s+)", re.I)


def _context(metadata: dict) -> str:
    return "\n".join(dict.fromkeys(str(metadata[key]) for key in
        ("doc_title", "document_section", "chapter", "article") if metadata.get(key)))


def chunk_sections(sections: list[dict], *, large_chunk_chars: int = 12000) -> dict:
    """Use section IDs as occurrence IDs, never article numbers as primary keys.

    Offsets are Python character offsets into the unchanged parent content.
    Pages are inherited from the section (a conservative citation range).
    Large clauses are reported, never split at an arbitrary character limit.
    """
    if large_chunk_chars <= 0:
        raise ValueError("large_chunk_chars must be positive")
    parents, children, warnings = [], [], []
    seen = set()
    for section in sections:
        section_id = section["section_id"]
        if section_id in seen:
            raise ValueError(f"Duplicate section_id: {section_id}")
        seen.add(section_id)
        content = section["content"]
        if not content.strip():
            continue
        metadata = {key: value for key, value in section.items() if key != "content"}
        metadata["page_precision"] = "section"
        parent_id = f"{section_id}:parent"
        parent = {"id": parent_id, "kind": "article" if section.get("article") else "section",
                  "content": content, "metadata": metadata, "child_ids": []}
        parents.append(parent)
        tables = list(TABLE.finditer(content))
        # Mask complete tables without changing offsets or line breaks. Their cells
        # can contain text that looks exactly like a clause or Markdown heading.
        masked = list(content)
        for table in tables:
            for pos in range(table.start(), table.end()):
                if masked[pos] != "\n":
                    masked[pos] = " "
        if len(re.findall(r"<table\b", content, re.I)) != len(tables):
            warnings.append({"parent_id": parent_id, "code": "incomplete_table",
                             "message": "Unclosed/nested table markup; retain the entire section for review."})
            # Do not risk splitting inside a malformed table.
            boundaries = []
            tables = []
        elif section.get("article"):
            boundaries = []
            offset = 0
            for line in "".join(masked).splitlines(keepends=True):
                match = CLAUSE.match(line)
                if match:
                    boundaries.append((offset, int(match[1] or match[2])))
                offset += len(line)
        else:
            boundaries = []

        def add_child(start: int, end: int, kind: str, number: int | None = None) -> None:
            text = content[start:end]
            if not text.strip():
                return
            child_id = f"{section_id}:child:{len(parent['child_ids']) + 1:04d}"
            child_metadata = {**metadata, "clause_number": number}
            child = {"id": child_id, "parent_id": parent_id, "kind": kind,
                     "content": text, "start_char": start, "end_char": end,
                     "metadata": child_metadata,
                     "embedding_text": "\n\n".join(part for part in (_context(metadata), text.strip()) if part)}
            children.append(child)
            parent["child_ids"].append(child_id)
            if len(child["embedding_text"]) > large_chunk_chars:
                warnings.append({"child_id": child_id, "code": "large_chunk",
                                 "characters": len(child["embedding_text"]),
                                 "message": "Kept intact; check the embedding model token limit before indexing."})

        if boundaries:
            # Keep the article's lead-in as well as all numbered clauses. Retrieval
            # always expands to the parent, so lead-in conditions cannot be lost.
            add_child(0, boundaries[0][0], "article_intro")
            previous = 0
            for i, (start, number) in enumerate(boundaries):
                if number <= previous:
                    warnings.append({"parent_id": parent_id, "code": "clause_sequence",
                                     "clause_number": number,
                                     "message": "Non-increasing clause number; check OCR hierarchy."})
                previous = number
                end = boundaries[i + 1][0] if i + 1 < len(boundaries) else len(content)
                add_child(start, end, "clause", number)
        else:
            add_child(0, len(content), "article" if section.get("article") else "section")
        # Auxiliary table records improve table discovery while retaining the
        # original cells, merged-cell attributes, and the same article parent.
        for table in tables:
            add_child(table.start(), table.end(), "table")
    return {"schema_version": 1, "parents": parents, "children": children, "warnings": warnings}


def write_chunks(bundle: dict, output_dir: str | Path, name: str) -> dict:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    chunks_file = output_dir / f"{name}.chunks.json"
    inputs_file = output_dir / f"{name}.embedding-inputs.jsonl"
    chunks_file.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with inputs_file.open("w", encoding="utf-8") as stream:
        for child in bundle["children"]:
            stream.write(json.dumps({"id": child["id"], "parent_id": child["parent_id"],
                                     "text": child["embedding_text"], "kind": child["kind"],
                                     "metadata": child["metadata"]}, ensure_ascii=False) + "\n")
    return {"chunks_file": str(chunks_file), "embedding_inputs_file": str(inputs_file),
            "parent_count": len(bundle["parents"]), "child_count": len(bundle["children"]),
            "table_count": sum(child["kind"] == "table" for child in bundle["children"])}
