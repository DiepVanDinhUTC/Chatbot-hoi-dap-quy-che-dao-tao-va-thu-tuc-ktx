"""Explicit document facts and section metadata for retrieval filters."""

import re
from datetime import date
from urllib.parse import urlparse

DOC_TYPES = {"quy chế đào tạo", "nội quy KTX"}
STATUSES = {"còn hiệu lực", "đã thay thế", "chưa xác minh"}
FIELDS = ("doc_type", "effective_year", "status", "source_url", "chapter", "article")


def enrich_metadata(metadata: dict, facts: dict | None = None) -> dict:
    facts = facts or {}
    allowed = {"doc_type", "effective_year", "effective_date", "status", "status_verified_at",
               "source_url", "issued_date", "doc_title", "doc_number", "evidence", "replaced_by"}
    if set(facts) - allowed:
        raise ValueError(f"Unknown metadata fields: {sorted(set(facts) - allowed)}")
    result = {**metadata, **facts}
    result.setdefault("doc_type", None)
    result.setdefault("status", "chưa xác minh")
    for key in ("source_url", "effective_date", "effective_year", "status_verified_at", "replaced_by"):
        result.setdefault(key, None)
    if result["doc_type"] is not None and result["doc_type"] not in DOC_TYPES:
        raise ValueError("doc_type must be quy chế đào tạo or nội quy KTX (or null for mixed/unknown documents)")
    if result["status"] not in STATUSES:
        raise ValueError("Invalid document status")
    for key in ("issued_date", "effective_date", "status_verified_at"):
        if result.get(key):
            date.fromisoformat(result[key])
    effective_date = result["effective_date"]
    if effective_date:
        year = date.fromisoformat(effective_date).year
        if result["effective_year"] is not None and result["effective_year"] != year:
            raise ValueError("effective_year conflicts with effective_date")
        result["effective_year"] = year
    year = result["effective_year"]
    if year is not None and (type(year) is not int or not 1900 <= year <= 2200):
        raise ValueError("effective_year must be an integer year")
    if result["source_url"]:
        url = urlparse(result["source_url"])
        if url.scheme not in {"http", "https"} or not url.netloc:
            raise ValueError("source_url must be an absolute HTTP(S) URL")
    if result["status"] != "chưa xác minh" and not (result["status_verified_at"] and result.get("evidence")):
        raise ValueError("Verified status requires status_verified_at and evidence")
    result["issued_year"] = int(result["issued_date"][:4]) if result.get("issued_date") else None
    result["chapter"] = result["article"] = None
    result["metadata_warnings"] = [f"Missing or unverified: {key}" for key in
        ("doc_type", "effective_year", "source_url") if result[key] is None]
    if result["status"] == "chưa xác minh":
        result["metadata_warnings"].append("Current legal status has not been verified")
    return result


def sections_from_markdown(
    doc_id: str, markdown: str, metadata: dict, section_types: dict | None = None,
) -> list[dict]:
    """Follow the exported hierarchy; retain preambles, tables and page provenance."""
    sections = []
    chapter = article = article_number = None
    scope = None
    document_section = None
    section_types = section_types or {}
    if not isinstance(section_types, dict) or any(value not in DOC_TYPES for value in section_types.values()):
        raise ValueError("Invalid section doc_type")
    page = 1
    current = None
    in_table = False
    inherited = {key: metadata.get(key) for key in (
        *FIELDS, "doc_number", "doc_title", "issued_date", "issued_year", "effective_date",
        "status_verified_at", "source_file", "evidence", "replaced_by")}
    for line in markdown.splitlines():
        marker = re.fullmatch(r"<!-- page: (\d+) -->", line)
        if marker:
            page = int(marker[1])
            continue
        if not line.strip():
            if current is not None:
                current["content"] += "\n"
            continue
        if line.startswith("<!-- WARNING"):
            continue
        # A table can contain arbitrary literal Markdown-looking lines.
        heading = None if in_table else re.match(r"^(#{1,2}) (.+)$", line)
        if heading:
            title = heading[2]
            if re.match(r"(?:Phần|Phụ lục)\b", title, re.I):
                document_section = title
            if re.match(r"Chương\s+(?:[IVXLCDM]+|\d+)\b", title, re.I):
                chapter, article, article_number = title, None, None
            elif match := re.match(r"Điều\s+(\d+)\b", title, re.I):
                article, article_number = title, int(match[1])
            elif (chapter and article is None
                  and re.fullmatch(r"Chương\s+(?:[IVXLCDM]+|\d+)", chapter, re.I)
                  and not re.match(r"(?:Phần|Phụ lục)\b", title, re.I)):
                # OCR can split the chapter number and its title into two blocks.
                chapter = f"{chapter} {title}"
            else:
                chapter = article = article_number = None
                scope = title
            current = None
        if current is None:
            current = {**inherited, "section_id": f"{doc_id}_S{len(sections) + 1:04d}",
                       "doc_id": doc_id, "chapter": chapter, "article": article,
                       "article_number": article_number, "scope": scope,
                       "document_section": document_section, "pages": [], "content": ""}
            if document_section in section_types:
                current["doc_type"] = section_types[document_section]
                current["classification_evidence"] = document_section
            sections.append(current)
        if page not in current["pages"]:
            current["pages"].append(page)
        current["content"] += line + "\n"
        if "<table" in line.lower():
            in_table = True
        if "</table>" in line.lower():
            in_table = False
    return sections


def latest_verified_documents(documents: list[dict], doc_type: str, year: int) -> list[dict]:
    """Latest effective year in a verified catalog; unknown status never qualifies.

    This is not a historical legal-status reconstruction. The caller must ensure
    the catalog's verification date meets its freshness requirement.
    """
    eligible = [doc for doc in documents if doc.get("doc_type") == doc_type
                and doc.get("status") == "còn hiệu lực" and doc.get("status_verified_at")
                and doc.get("source_url") and doc.get("evidence")
                and type(doc.get("effective_year")) is int and doc["effective_year"] <= year]
    newest = max((doc["effective_year"] for doc in eligible), default=None)
    return [doc for doc in eligible if doc["effective_year"] == newest]
