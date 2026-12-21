"""Conservative layout cleanup with an audit trail; never edit table cells."""

import re
import unicodedata
from collections import defaultdict

NOISE_LABELS = {
    "seal", "watermark", "header", "footer", "page_header", "page_footer",
    "header_image", "footer_image", "page_number",
}
PAGE_NUMBER = re.compile(r"^(?:[-–—]\s*)?\d{1,4}(?:\s*[-–—])?$|^(?:STSV\s*\*\s*\d+|\d+\s*\*\s*STSV)$", re.I)
HANDBOOK_FOOTER = re.compile(r"^(?:STSV\s*\*\s*\d+|\d+\s*\*\s*STSV)$", re.I)
LEGAL = re.compile(r"^(?:Chương|Điều|Khoản|Phần|Phụ lục)\b", re.I)


def clean_blocks(blocks: list[dict]) -> tuple[list[dict], list[dict]]:
    candidates = defaultdict(set)
    for block in blocks:
        text = unicodedata.normalize("NFC", block["content"]).strip()
        bbox = block.get("bbox", [])
        height = block.get("page_height")
        # Repetition alone is insufficient: require page geometry at the margin.
        edge = None
        if height and len(bbox) == 4:
            if bbox[3] <= height * .10:
                edge = "top"
            elif bbox[1] >= height * .90:
                edge = "bottom"
        if edge and block["label"] == "text" and len(text) < 180 and not LEGAL.match(text):
            candidates[(edge, text.casefold())].add(block["page"])
    kept, removed = [], []
    for block in blocks:
        text = unicodedata.normalize("NFC", block["content"]).strip()
        label = block["label"]
        bbox = block.get("bbox", [])
        height = block.get("page_height")
        edge = None
        if height and len(bbox) == 4:
            edge = "top" if bbox[3] <= height * .10 else "bottom" if bbox[1] >= height * .90 else None
        reason = None
        if label in NOISE_LABELS:
            reason = "layout_noise"
        elif label == "text" and (HANDBOOK_FOOTER.fullmatch(text) or (PAGE_NUMBER.fullmatch(text) and edge)):
            reason = "page_number"
        elif label == "text" and edge and len(candidates[(edge, text.casefold())]) >= 3:
            reason = "repeated_margin"
        if reason:
            removed.append({"page": block["page"], "label": label, "content": text,
                            "bbox": bbox, "reason": reason})
        elif text:
            kept.append({**block, "content": block["content"] if label == "table" else text})
    return kept, removed
