"""Xuất các block theo thứ tự đọc sang Markdown, bảo toàn bảng HTML."""

import re
from collections import defaultdict
from typing import Any

CHAPTER = re.compile(r"^Chương\s+(?:[IVXLCDM]+|\d+)\b", re.IGNORECASE)
ARTICLE = re.compile(r"^Điều\s+\d+\b", re.IGNORECASE)
CLAUSE = re.compile(r"^(?:\d+[.)]\s+|Khoản\s+\d+\b)", re.IGNORECASE)
SECTION = re.compile(r"^(?:PHẦN|PHỤ LỤC)\b", re.IGNORECASE)
TITLE_LABELS = {"doc_title", "paragraph_title", "title", "section_header"}


def blocks_to_markdown(
    blocks: list[dict[str, Any]], warnings: list[dict[str, Any]] | None = None,
    page_count: int = 0,
) -> str:
    parts: list[str] = []
    in_article = False
    warnings_by_page: dict[int, list[str]] = defaultdict(list)
    for warning in warnings or []:
        warnings_by_page[warning["page"]].append(warning["message"])

    # Giữ trạng thái Điều qua ngắt trang để nhận diện Khoản ở trang tiếp theo.
    page_blocks: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for block in blocks:
        page_blocks[block["page"]].append(block)
    for page in sorted(set(page_blocks) | set(warnings_by_page) | set(range(1, page_count + 1))):
        parts.append(f"<!-- page: {page} -->")
        for block in page_blocks.get(page, []):
            content = block["content"].strip()
            label = block["label"]
            if not content:
                continue
            if label == "table":
                # Markdown pipe tables không biểu diễn được rowspan/colspan.
                parts.append(content)
                continue

            # Không áp quy tắc Điều/Khoản vào các dòng mục lục.
            if label == "content":
                parts.append(content)
                continue

            lines = content.splitlines()
            if label in TITLE_LABELS:
                lines = [" ".join(lines)]
            for line in lines:
                text = re.sub(r"^#{1,6}\s+", "", line).strip()
                if not text:
                    continue
                if CHAPTER.match(text) or SECTION.match(text):
                    parts.append(f"# {text}")
                    in_article = False
                elif ARTICLE.match(text):
                    parts.append(f"## {text}")
                    in_article = True
                elif in_article and CLAUSE.match(text):
                    parts.append(f"### {text}")
                elif label in TITLE_LABELS:
                    parts.append(f"{'#' if label in {'doc_title', 'title'} else '##'} {text}")
                    in_article = False
                else:
                    parts.append(text)

        for message in warnings_by_page.get(page, []):
            parts.append(f"<!-- WARNING page {page}: {message} -->")

    return "\n\n".join(parts).rstrip() + "\n"
