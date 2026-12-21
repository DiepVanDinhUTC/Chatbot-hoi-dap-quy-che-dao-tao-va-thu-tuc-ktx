"""Lazy optional model adapters. Input configuration is part of model identity."""

import json

from ..ingestion.indexing import _unit
from .windows import text_windows
from .runtime import configure_model_cache, prepare_model


class SentenceEmbedding:
    def __init__(self, model="BAAI/bge-m3", *, revision=None, device=None,
                 batch_size=16, max_tokens=None, query_prefix=None, passage_prefix=None,
                 overflow="error", overlap_chars=80, preprocessing=None):
        cache = configure_model_cache()
        from sentence_transformers import SentenceTransformer
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        local_model, revision = prepare_model(model, revision, cache)
        self.model = SentenceTransformer(local_model, revision=revision, device=device,
                                         cache_folder=cache, local_files_only=(local_model != model))
        e5 = model.startswith("intfloat/multilingual-e5-")
        self.query_prefix = ("query: " if e5 else "") if query_prefix is None else query_prefix
        self.passage_prefix = ("passage: " if e5 else "") if passage_prefix is None else passage_prefix
        limit = self.model.max_seq_length
        first = self.model._first_module() if hasattr(self.model, "_first_module") else None
        config = getattr(getattr(first, "auto_model", None), "config", None)
        positions = getattr(config, "max_position_embeddings", None)
        if isinstance(positions, int):
            # RoBERTa position IDs start after the padding index. Some exported
            # SentenceTransformer configs advertise 512 despite only 258 positions.
            if getattr(config, "model_type", "") in {"roberta", "xlm-roberta", "camembert"}:
                positions -= (getattr(config, "pad_token_id", 1) or 0) + 1
            limit = min(limit, positions)
        self.max_tokens = limit if max_tokens is None else max_tokens
        if not 0 < self.max_tokens <= limit:
            raise ValueError(f"max_tokens must fit effective model limit ({limit})")
        self.model.max_seq_length = self.max_tokens
        self.batch_size = batch_size
        if overflow not in {"error", "window"} or overlap_chars < 0:
            raise ValueError("Invalid overflow/window configuration")
        self.overflow, self.overlap_chars = overflow, overlap_chars
        self.preprocessing = ("pyvi" if model == "dangvantuan/vietnamese-embedding" else "none") if preprocessing is None else preprocessing
        if self.preprocessing not in {"none", "pyvi"}:
            raise ValueError("preprocessing must be none or pyvi")
        self.segment = None
        if self.preprocessing == "pyvi":
            from pyvi.ViTokenizer import tokenize
            self.segment = tokenize
        resolved_revision = self.model.tokenizer.init_kwargs.get("_commit_hash") or revision
        self.model_id = json.dumps({"model": model, "revision": resolved_revision,
            "query_prefix": self.query_prefix, "passage_prefix": self.passage_prefix,
            "max_tokens": self.max_tokens, "normalize": True,
            "overflow": overflow, "overlap_chars": overlap_chars,
            "preprocessing": self.preprocessing}, sort_keys=True)

    def _encode(self, texts, prefix, allow_windows=False):
        prepared, groups = [], []
        for text in texts:
            if self.segment:
                text = self.segment(text)
            fits = lambda value: len(self.model.tokenizer.encode(prefix + value, truncation=False, verbose=False)) <= self.max_tokens
            if not fits(text) and not (allow_windows and self.overflow == "window"):
                raise ValueError("Embedding input exceeds token limit; use explicit window overflow for documents")
            windows = text_windows(text, fits, self.overlap_chars)
            groups.append((len(prepared), len(windows)))
            prepared.extend(prefix + window for window in windows)
        if not prepared:
            return []
        vectors = self.model.encode(prepared, batch_size=self.batch_size,
                                    normalize_embeddings=True, show_progress_bar=False).tolist()
        # Normalized mean over all windows preserves one vector per original child.
        return [_unit([sum(v[d] for v in vectors[start:start + count]) / count
                       for d in range(len(vectors[start]))]) for start, count in groups]

    def encode_documents(self, texts):
        return self._encode(texts, self.passage_prefix, allow_windows=True)

    def encode_queries(self, texts):
        return self._encode(texts, self.query_prefix)


class CrossEncoderReranker:
    def __init__(self, model="BAAI/bge-reranker-v2-m3", *, revision=None,
                 device=None, batch_size=8, max_tokens=1024, overflow="window", overlap_chars=80):
        cache = configure_model_cache()
        from sentence_transformers import CrossEncoder
        if batch_size <= 0 or max_tokens <= 0:
            raise ValueError("batch_size and max_tokens must be positive")
        local_model, revision = prepare_model(model, revision, cache)
        cache_options = {"cache_folder": cache} if local_model == model else {}
        self.model = CrossEncoder(local_model, revision=revision, device=device, max_length=max_tokens,
                                  local_files_only=(local_model != model), **cache_options)
        self.batch_size = batch_size
        if overflow not in {"error", "window"} or overlap_chars < 0:
            raise ValueError("Invalid reranker overflow configuration")
        self.max_tokens, self.overflow, self.overlap_chars = max_tokens, overflow, overlap_chars
        self.model_id = json.dumps({"model": model, "revision": revision,
            "max_tokens": max_tokens, "overflow": overflow, "overlap_chars": overlap_chars}, sort_keys=True)

    def score(self, query, passages):
        if not passages:
            return []
        pairs, groups = [], []
        for passage in passages:
            fits = lambda value: len(self.model.tokenizer.encode(query, value, truncation=False, verbose=False)) <= self.max_tokens
            if self.overflow == "error" and not fits(passage):
                raise ValueError("Reranker pair exceeds token limit")
            windows = text_windows(passage, fits, self.overlap_chars)
            groups.append((len(pairs), len(windows)))
            pairs.extend((query, window) for window in windows)
        scores = self.model.predict(pairs, batch_size=self.batch_size, show_progress_bar=False).tolist()
        return [max(scores[start:start + count]) for start, count in groups]
