"""Vietnamese BM25 with explicit tokenizer selection and exact scalar filters."""

from collections import Counter
import html
import importlib
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import unicodedata


def normalize(text):
    return unicodedata.normalize("NFC", text).lower()


class VietnameseTokenizer:
    def __init__(self, mode="underthesea"):
        if mode not in {"underthesea", "regex"}:
            raise ValueError("Tokenizer must be underthesea or regex")
        self.mode = mode
        self.segment = None
        if mode == "underthesea":
            from underthesea import word_tokenize
            # CRFsuite uses narrow Windows paths and cannot open a model under
            # Vietnamese directory names. Load the same installed model through
            # a temporary ASCII path; all parameters stay in memory afterwards.
            module = importlib.import_module(word_tokenize.__module__)
            if os.name == "nt" and getattr(module, "word_tokenize_model", None) is None:
                directory = Path(module.__file__).parent / "models" / "ws_crf_vlsp2013_20230727"
                if directory.is_dir():
                    with tempfile.TemporaryDirectory(prefix="retrieval-uts-") as temporary:
                        for name in ("models.bin", "features.bin", "dictionary.bin"):
                            shutil.copyfile(directory / name, Path(temporary) / name)
                        model = module.FastCRFSequenceTagger()
                        model.load(temporary)
                        module.word_tokenize_model = model
            self.segment = word_tokenize

    def __call__(self, text):
        text = normalize(html.unescape(re.sub(r"<[^>]+>", " ", text)))
        # Keep single syllables and codes even when segmentation joins words.
        tokens = re.findall(r"[^\W_]+", text, re.UNICODE)
        if self.segment:
            segmented = self.segment(text, format="text")
            tokens.extend(t for t in re.findall(r"\w+", segmented) if "_" in t)
        # Exact references receive their own tokens; Dieu 15 differs from Dieu 16.
        tokens.extend(f"{kind}_{number}" for kind, number in
                      re.findall(r"\b(điều|khoản|phòng)\s+(\d+[a-z]?)\b", text))
        return tokens


def validate_filters(filters):
    filters = filters or {}
    for key, value in filters.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise ValueError("Filter keys must be plain metadata field names")
        if type(value) not in (str, int, bool):
            raise ValueError("Filters support exact string, integer or boolean values")
    return filters


def matches(child, filters):
    metadata = child["metadata"]
    return all(key in metadata and type(metadata[key]) is type(value)
               and metadata[key] == value for key, value in filters.items())


class BM25Index:
    def __init__(self, children, tokenize, k1=1.5, b=0.75):
        if not math.isfinite(k1) or k1 <= 0 or not 0 <= b <= 1:
            raise ValueError("Invalid BM25 parameters")
        self.children, self.tokenize, self.k1, self.b = children, tokenize, k1, b
        self.terms = [Counter(tokenize(c["embedding_text"] + "\n" +
                                      str(c["metadata"].get("doc_number") or ""))) for c in children]
        self.lengths = [sum(t.values()) for t in self.terms]
        self.average = sum(self.lengths) / max(1, len(children)) or 1
        frequencies = Counter(term for terms in self.terms for term in terms)
        self.idf = {t: math.log(1 + (len(children) - n + .5) / (n + .5))
                    for t, n in frequencies.items()}

    def search(self, query, limit=30, filters=None):
        if limit <= 0:
            raise ValueError("limit must be positive")
        filters = validate_filters(filters)
        terms, results = set(self.tokenize(query)), []
        for child, counts, length in zip(self.children, self.terms, self.lengths):
            if not matches(child, filters):
                continue
            score = 0.0
            for term in sorted(terms & counts.keys()):
                frequency = counts[term]
                score += self.idf[term] * frequency * (self.k1 + 1) / (
                    frequency + self.k1 * (1 - self.b + self.b * length / self.average))
            if score > 0:
                results.append({"id": child["id"], "score": score})
        return sorted(results, key=lambda r: (-r["score"], r["id"]))[:limit]
