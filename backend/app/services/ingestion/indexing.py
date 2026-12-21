"""Small persistent cosine index with an injectable, batched embedding function.

Only children are embedded. Search expands child matches into complete parents.
The caller owns model setup and must reject over-limit inputs rather than silently
truncating them. This exact index is intended for the current small corpus.
"""

import json
import math
from pathlib import Path
from typing import Callable

Embedder = Callable[[list[str]], list[list[float]]]


def _unit(vector, dimension: int | None = None) -> list[float]:
    try:
        values = list(vector)
        if any(isinstance(value, (bool, str)) for value in values):
            raise ValueError("Embedding values must be numbers")
        values = [float(value) for value in values]
    except (TypeError, OverflowError) as exc:
        raise ValueError("Invalid embedding vector") from exc
    if not values or (dimension is not None and len(values) != dimension):
        raise ValueError("Embedding dimension mismatch or empty vector")
    norm = math.hypot(*values)
    if not math.isfinite(norm) or norm == 0:
        raise ValueError("Embeddings must be finite nonzero vectors")
    return [value / norm for value in values]


class ParentChildIndex:
    def __init__(self, parents: list[dict], children: list[dict], vectors: list[list[float]], model_id: str):
        if not model_id.strip():
            raise ValueError("model_id is required, including model revision/configuration")
        self.parents = {parent["id"]: parent for parent in parents}
        self.children = children
        if len(self.parents) != len(parents) or len({c["id"] for c in children}) != len(children):
            raise ValueError("Duplicate parent or child IDs")
        if len(vectors) != len(children):
            raise ValueError("Expected one vector per child")
        if any(child["parent_id"] not in self.parents for child in children):
            raise ValueError("Child references a missing parent")
        self.model_id = model_id
        self.dimension = len(vectors[0]) if vectors else 0
        self.vectors = [_unit(vector, self.dimension) for vector in vectors]

    @classmethod
    def build(cls, bundles: list[dict], embed: Embedder, model_id: str, batch_size: int = 32):
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        parents = [parent for bundle in bundles for parent in bundle["parents"]]
        children = [child for bundle in bundles for child in bundle["children"]]
        vectors = []
        for offset in range(0, len(children), batch_size):
            batch = children[offset:offset + batch_size]
            encoded = list(embed([child["embedding_text"] for child in batch]))
            if len(encoded) != len(batch):
                raise ValueError("Embedder returned the wrong batch size")
            vectors.extend(encoded)
        return cls(parents, children, vectors, model_id)

    def search_vector(self, vector: list[float], *, model_id: str, top_k: int = 5,
                      filters: dict | None = None, min_score: float = -1.0) -> list[dict]:
        """top_k counts distinct parents; filters are exact metadata matches.

        Filter before ranking; each parent's score is its best child's cosine.
        All matching child evidence is returned in descending score order.
        """
        if model_id != self.model_id:
            raise ValueError("Query and index must use the same embedding model/configuration")
        if top_k <= 0:
            raise ValueError("top_k must be positive")
        if not math.isfinite(min_score) or not -1 <= min_score <= 1:
            raise ValueError("min_score must be between -1 and 1")
        if not self.children:
            return []
        query = _unit(vector, self.dimension)
        filters = filters or {}
        ranked = []
        for child, values in zip(self.children, self.vectors):
            if any(key not in child["metadata"] or child["metadata"][key] != value
                   for key, value in filters.items()):
                continue
            score = max(-1.0, min(1.0, sum(a * b for a, b in zip(query, values))))
            if score >= min_score:
                ranked.append((score, child))
        ranked.sort(key=lambda item: (-item[0], item[1]["id"]))
        results = {}
        for score, child in ranked:
            parent_id = child["parent_id"]
            if parent_id not in results:
                if len(results) == top_k:
                    continue
                results[parent_id] = {"parent": self.parents[parent_id], "score": score, "matches": []}
            results[parent_id]["matches"].append({"child_id": child["id"], "kind": child["kind"],
                                                   "clause_number": child["metadata"].get("clause_number"),
                                                   "score": score})
        return list(results.values())

    def search(self, query: str, embed: Embedder, *, model_id: str, **options) -> list[dict]:
        if model_id != self.model_id:
            raise ValueError("Query and index must use the same embedding model/configuration")
        vectors = list(embed([query]))
        if len(vectors) != 1:
            raise ValueError("Expected one query embedding")
        return self.search_vector(vectors[0], model_id=model_id, **options)

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps({"schema_version": 1, "model_id": self.model_id,
            "dimension": self.dimension, "parents": list(self.parents.values()),
            "children": self.children, "vectors": self.vectors}, ensure_ascii=False) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("schema_version") != 1:
            raise ValueError("Unsupported index schema")
        index = cls(data["parents"], data["children"], data["vectors"], data["model_id"])
        if index.dimension != data["dimension"]:
            raise ValueError("Stored index dimension mismatch")
        return index
