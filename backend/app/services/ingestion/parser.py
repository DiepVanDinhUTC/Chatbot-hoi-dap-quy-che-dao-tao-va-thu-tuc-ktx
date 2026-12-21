import json
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

if __package__:
    from .cleaning import clean_blocks as clean_layout_blocks
else:
    from cleaning import clean_blocks as clean_layout_blocks


def clean_text(text: str) -> str:
    """Chuẩn hóa khoảng trắng và sửa một số lỗi OCR tiếng Việt phổ biến."""
    text = re.sub(r"\s+", " ", text).strip()
    # Ví dụ sửa lỗi OCR nhẹ thấy trong file mẫu:
    text = text.replace("PHỐ HIỆU TRƯỞNG", "PHÓ HIỆU TRƯỞNG")
    text = text.replace("Noi nhận:", "Nơi nhận:")
    return text


def clean_block_content(text: str, label: str) -> str:
    """Giữ HTML bảng và ngắt dòng; chỉ chuẩn hóa khoảng trắng trong dòng."""
    if label == "table":
        return text.strip()
    return "\n".join(clean_text(line) for line in text.splitlines()).strip()


def parse_paddleocr_json(json_path: str | Path) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """
    Đọc file JSON từ PaddleOCR-VL-1.5.
    Trả về: (doc_metadata, list_of_clean_blocks)
    """
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    if isinstance(data, list):
        pages = data
    elif isinstance(data, dict) and isinstance(data.get("layoutParsingResults"), list):
        pages = data["layoutParsingResults"]
    elif isinstance(data, dict) and ("prunedResult" in data or "parsing_res_list" in data):
        pages = [data]
    else:
        raise ValueError(
            "Expected a list of PaddleOCR pages or an object containing "
            "a 'layoutParsingResults' list."
        )
    clean_blocks: List[Dict[str, Any]] = []
    doc_metadata: Dict[str, Any] = {
        "source_file": Path(json_path).name,
        "doc_number": None,
        "issued_date": None,
        "doc_title": None,
        "page_count": len(pages),
        "warnings": [],
    }

    for page_idx, page in enumerate(pages, start=1):
        if not isinstance(page, dict):
            raise ValueError(f"Invalid PaddleOCR page {page_idx}: expected an object.")
        pruned = page.get("prunedResult", page)
        if not isinstance(pruned, dict) or not isinstance(pruned.get("parsing_res_list"), list):
            raise ValueError(f"Invalid PaddleOCR page {page_idx}: missing parsing_res_list.")
        page_height = pruned.get("height", 1684)
        blocks = pruned.get("parsing_res_list", [])

        # Sắp xếp đúng thứ tự đọc
        blocks = sorted(blocks, key=lambda b: b.get("block_order") or 0)

        for b in blocks:
            if b.get("block_label") == "table" and not b.get("block_content", "").strip():
                doc_metadata["warnings"].append({
                    "page": page_idx,
                    "message": "OCR table has no content; check the source document.",
                    "bbox": b.get("block_bbox", []),
                })
            label = b.get("block_label", "text")
            content = clean_block_content(b.get("block_content", ""), label)

            # Rút trích metadata ở trang 1
            if page_idx == 1:
                if not doc_metadata["doc_number"]:
                    m_num = re.search(r"Số:\s*([0-9]+(?:\s*/[A-ZĐa-zđ0-9\-]+))", content)
                    if m_num:
                        doc_metadata["doc_number"] = m_num.group(1).replace(" ", "")
                if not doc_metadata["issued_date"]:
                    m_date = re.search(r"ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+(\d{4})", content)
                    if m_date:
                        d, m, y = m_date.groups()
                        doc_metadata["issued_date"] = f"{y}-{int(m):02d}-{int(d):02d}"
                if label == "doc_title" and not doc_metadata["doc_title"]:
                    doc_metadata["doc_title"] = content

            clean_blocks.append({
                "page": page_idx,
                "label": label,
                "content": content,
                "bbox": b.get("block_bbox", []),
                "page_height": page_height,
            })

    clean_blocks_result, removed = clean_layout_blocks(clean_blocks)
    doc_metadata["cleaning"] = {"removed_count": len(removed), "removed_blocks": removed}
    return doc_metadata, clean_blocks_result
