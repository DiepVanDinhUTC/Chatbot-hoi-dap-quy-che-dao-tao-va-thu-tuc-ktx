"""Immutable Qdrant snapshots, coupled to a versioned local corpus manifest."""

import json
from pathlib import Path
import uuid

from ..ingestion.indexing import _unit
from .sparse import validate_filters


class QdrantStore:
    def __init__(self, client, manifest):
        if manifest.get("schema_version") != 1:
            raise ValueError("Unsupported retrieval manifest")
        self.client = client
        self.manifest = manifest
        self.collection = manifest["collection"]
        self.model_id = manifest["model_id"]
        self.dimension = manifest["dimension"]
        self.children, self.parents = manifest["children"], manifest["parents"]
        info = client.get_collection(self.collection)
        if info.config.params.vectors.size != self.dimension:
            raise ValueError("Qdrant dimension differs from manifest")
        if info.points_count != len(self.children):
            raise ValueError("Qdrant snapshot is incomplete or changed")

    @classmethod
    def build(cls, client, bundles, embedder, *, collection_prefix="regulations", batch_size=16):
        from qdrant_client import models
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        parents = [p for b in bundles for p in b["parents"]]
        children = [c for b in bundles for c in b["children"]]
        parent_ids = {p["id"] for p in parents}
        if len(parent_ids) != len(parents) or len({c["id"] for c in children}) != len(children):
            raise ValueError("Duplicate corpus IDs")
        if not children or any(c["parent_id"] not in parent_ids for c in children):
            raise ValueError("Empty corpus or missing parents")
        collection = f"{collection_prefix}_{uuid.uuid4().hex}"
        dimension = None
        created = False
        try:
            for offset in range(0, len(children), batch_size):
                batch = children[offset:offset + batch_size]
                vectors = list(embedder.encode_documents([c["embedding_text"] for c in batch]))
                if len(vectors) != len(batch):
                    raise ValueError("Embedder returned incorrect batch size")
                if dimension is None:
                    dimension = len(vectors[0])
                vectors = [_unit(v, dimension) for v in vectors]
                if not created:
                    client.create_collection(collection, vectors_config=models.VectorParams(
                        size=dimension, distance=models.Distance.COSINE))
                    created = True
                client.upsert(collection, points=[models.PointStruct(
                    id=str(uuid.uuid5(uuid.NAMESPACE_URL, child["id"])), vector=vector,
                    payload={"child_id": child["id"], "metadata": child["metadata"]})
                    for child, vector in zip(batch, vectors)], wait=True)
        except Exception:
            if created:
                client.delete_collection(collection)
            raise
        return cls(client, {"schema_version": 1, "collection": collection,
            "model_id": embedder.model_id, "dimension": dimension,
            "parents": parents, "children": children})

    def save(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps(self.manifest, ensure_ascii=False) + "\n", encoding="utf-8")
        temporary.replace(path)

    @classmethod
    def load(cls, client, path):
        return cls(client, json.loads(Path(path).read_text(encoding="utf-8")))

    def search(self, vector, limit=30, filters=None):
        from qdrant_client import models
        if limit <= 0:
            raise ValueError("limit must be positive")
        filters = validate_filters(filters)
        condition = models.Filter(must=[models.FieldCondition(
            key=f"metadata.{key}", match=models.MatchValue(value=value))
            for key, value in filters.items()]) if filters else None
        result = self.client.query_points(collection_name=self.collection,
            query=_unit(vector, self.dimension), query_filter=condition,
            limit=limit, with_payload=True)
        return [{"id": p.payload["child_id"], "score": float(p.score)} for p in result.points]
