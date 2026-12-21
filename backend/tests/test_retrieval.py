import json
import importlib.util
import math
from pathlib import Path
import tempfile
import subprocess
import sys
import unicodedata
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend.app.services.ingestion.chunking import chunk_sections
from backend.app.services.ingestion.metadata import enrich_metadata, sections_from_markdown
from backend.app.services.retrieval.evaluation import evaluate, metrics
from backend.app.services.retrieval.pipeline import HybridRetriever, reciprocal_rank_fusion
from backend.app.services.retrieval.qdrant_store import QdrantStore
from backend.app.services.retrieval.models import CrossEncoderReranker, SentenceEmbedding
from backend.app.services.retrieval.sparse import BM25Index, VietnameseTokenizer, matches
from backend.app.services.retrieval.windows import text_windows
from backend.app.services.retrieval.cli import parse_filters


def bundle():
    return chunk_sections(sections_from_markdown("test",
        "## Điều 15. Ngoại ngữ\n### 1. Chứng chỉ B1\nCần chứng chỉ ngoại ngữ B1.\n"
        "## Điều 16. Ký túc xá\n### 1. Phòng dịch vụ 4 người\nĐăng ký phòng dịch vụ.\n",
        enrich_metadata({})))


class Embedding:
    model_id = "controlled-vectors-v1"

    def encode_documents(self, texts):
        return [[1, 0] if "B1" in text else [0, 1] for text in texts]

    def encode_queries(self, texts):
        return [[1, 0] for text in texts]


class Reranker:
    def __init__(self):
        self.seen = []

    def score(self, query, passages):
        self.seen = passages
        return [10 if "4 người" in p else -1 for p in passages]


class MemoryStore:
    def __init__(self):
        self.parents, self.children = bundle()["parents"], bundle()["children"]
        self.model_id = Embedding.model_id

    def search(self, vector, limit, filters):
        return [{"id": c["id"], "score": 1.0} for c in self.children
                if matches(c, filters)][:limit]


class RetrievalTests(unittest.TestCase):
    def test_cli_search_command_initializes_and_documents_filters(self):
        run = subprocess.run([sys.executable, "-X", "utf8", "-m",
                              "backend.app.services.retrieval.cli", "search", "--help"],
                             cwd=Path(__file__).resolve().parents[2],
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("--filter", run.stdout)

    def test_cli_filters_handle_powershell_without_json_quotes(self):
        args = SimpleNamespace(filters_file=None, filters=None,
                               filter=["doc_id=QD2506", "article_number=7", "clause_number=11", "verified=true"])
        self.assertEqual(parse_filters(args), {"doc_id": "QD2506", "article_number": 7,
                                              "clause_number": 11, "verified": True})
        args.filter = ["article_number=7", "article_number=8"]
        with self.assertRaises(ValueError):
            parse_filters(args)
        args.filter = None
        args.filters = "[]"
        with self.assertRaises(ValueError):
            parse_filters(args)

    @unittest.skipUnless(importlib.util.find_spec("underthesea"), "Install underthesea for segmentation integration")
    def test_real_vietnamese_segmentation_in_unicode_workspace(self):
        tokens = VietnameseTokenizer()("Chứng chỉ B1 và phòng dịch vụ 4 người")
        self.assertIn("chứng_chỉ", tokens)
        self.assertIn("b1", tokens)
        self.assertIn("4", tokens)

    def test_unicode_and_exact_codes(self):
        tokenize = VietnameseTokenizer("regex")
        tokens = tokenize(unicodedata.normalize("NFD", "Điều 15 chứng chỉ B1 phòng dịch vụ 4 người"))
        self.assertIn("điều_15", tokens)
        self.assertIn("b1", tokens)
        self.assertIn("4", tokens)
        index = BM25Index(bundle()["children"], tokenize)
        hits = index.search("chứng chỉ B1 Điều 15")
        children = {c["id"]: c for c in index.children}
        self.assertEqual(children[hits[0]["id"]]["metadata"]["article_number"], 15)
        hits = index.search("phòng dịch vụ 4 người", filters={"article_number": 16})
        self.assertTrue(hits)
        self.assertTrue(all(children[h["id"]]["metadata"]["article_number"] == 16 for h in hits))
        self.assertEqual(index.search("B1", filters={"missing": "x"}), [])
        self.assertEqual(index.search("unknown_token"), [])

    def test_segmented_tokens_keep_codes_and_syllables(self):
        tokenize = VietnameseTokenizer("regex")
        tokenize.segment = lambda text, format: "chứng_chỉ b1"
        tokens = tokenize("Chứng chỉ B1")
        self.assertIn("chứng_chỉ", tokens)
        self.assertIn("chứng", tokens)
        self.assertIn("b1", tokens)

    def test_rrf_uses_ranks_deduplicates_and_has_stable_ties(self):
        fused = reciprocal_rank_fusion({
            "dense": [{"id": "a", "score": -100}, {"id": "b", "score": -200}],
            "sparse": [{"id": "b", "score": 1}, {"id": "b", "score": 1}, {"id": "c", "score": 0}]})
        self.assertEqual(fused[0]["id"], "b")
        self.assertAlmostEqual(fused[0]["rrf_score"], 1/62 + 1/61)
        self.assertEqual(len(fused), 3)

    def test_pipeline_reranks_bounded_candidates_and_keeps_parent_citations(self):
        store, reranker = MemoryStore(), Reranker()
        retriever = HybridRetriever(store, Embedding(), reranker, VietnameseTokenizer("regex"))
        result = retriever.search("phòng dịch vụ 4 người", branch_k=4, fusion_k=3, top_k=1)
        self.assertEqual(len(reranker.seen), 3)
        self.assertEqual(len(result["results"]), 1)
        hit = result["results"][0]
        self.assertIn("4 người", hit["chunk"]["content"])
        self.assertEqual(hit["chunk"]["parent_id"], hit["parent"]["id"])
        filtered = retriever.search("B1", filters={"article_number": 15})
        self.assertTrue(all(h["chunk"]["metadata"]["article_number"] == 15 for h in filtered["results"]))
        self.assertEqual(retriever.search("B1", filters={"missing": "x"})["results"], [])

    def test_validation_and_reranker_failure(self):
        retriever = HybridRetriever(MemoryStore(), Embedding(), Reranker(), VietnameseTokenizer("regex"))
        for options in ({"top_k": 31}, {"query": " "}, {"filters": {"article_number": None}},
                        {"filters": {"metadata.article": "x"}}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                query = options.pop("query", "B1")
                retriever.search(query, **options)
        for bad in ([], [float("nan")] * 4):
            retriever.reranker.score = lambda q, p: bad
            with self.assertRaises(ValueError):
                retriever.search("B1")
        store = MemoryStore()
        store.model_id = "other"
        with self.assertRaises(ValueError):
            HybridRetriever(store, Embedding(), Reranker(), VietnameseTokenizer("regex"))

    def test_metrics_deduplicate_parents_and_report_each_stage(self):
        values = metrics(["wrong", "right", "right"], {"right", "missing"}, 3)
        self.assertEqual(values["recall"], .5)
        self.assertEqual(values["mrr"], .5)
        self.assertAlmostEqual(values["ndcg"], (1/math.log2(3)) / (1 + 1/math.log2(3)))
        store = MemoryStore()
        retriever = HybridRetriever(store, Embedding(), Reranker(), VietnameseTokenizer("regex"))
        report = evaluate(retriever, [{"query": "B1", "relevant_parent_ids": [store.parents[0]["id"]]}])
        self.assertEqual(set(report["metrics"]), {"dense", "sparse", "fused", "reranked"})
        with self.assertRaises(ValueError):
            evaluate(retriever, [{"query": "B1", "relevant_parent_ids": ["absent"]}])


class ModelAdapterTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("backend.app.services.retrieval.models.prepare_model",
                                side_effect=lambda model, revision, cache: (model, revision)))

    def test_prefixes_pinned_identity_and_rejects_truncation(self):
        captured = []

        class Model:
            max_seq_length = 8
            tokenizer = SimpleNamespace(init_kwargs={"_commit_hash": "resolved-commit"},
                                        encode=lambda text, truncation, **kw: text.split())

            def encode(self, texts, **options):
                captured.extend(texts)
                return SimpleNamespace(tolist=lambda: [[1, 0] for t in texts])

        module = SimpleNamespace(SentenceTransformer=lambda *a, **kw: Model())
        with patch.dict("sys.modules", {"sentence_transformers": module}):
            embedder = SentenceEmbedding("intfloat/multilingual-e5-base", max_tokens=6)
            self.assertEqual(embedder.encode_queries(["B1"]), [[1, 0]])
            embedder.encode_documents(["B1"])
            self.assertEqual(captured, ["query: B1", "passage: B1"])
            self.assertEqual(json.loads(embedder.model_id)["revision"], "resolved-commit")
            with self.assertRaises(ValueError):
                embedder.encode_documents(["a " * 8])
            with self.assertRaises(ValueError):
                SentenceEmbedding(max_tokens=0)

    def test_reranker_sends_query_passage_pairs_and_configured_length(self):
        pairs, settings = [], {}

        class Model:
            tokenizer = SimpleNamespace(encode=lambda query, passage, truncation, **kw: (query + ' ' + passage).split())

            def __init__(self, model, **options):
                settings.update(options)

            def predict(self, batch, **options):
                pairs.extend(batch)
                return SimpleNamespace(tolist=lambda: [-1, 2])

        with patch.dict("sys.modules", {"sentence_transformers": SimpleNamespace(CrossEncoder=Model)}):
            reranker = CrossEncoderReranker(max_tokens=512)
            self.assertEqual(reranker.score("B1", ["a", "b"]), [-1, 2])
            self.assertEqual(pairs, [("B1", "a"), ("B1", "b")])
            self.assertEqual(settings["max_length"], 512)

    def test_windows_preserve_all_characters_and_embedding_cardinality(self):
        source = "Điều 15: chứng chỉ B1. " * 30
        windows = text_windows(source, lambda text: len(text) <= 50, overlap_chars=0)
        self.assertEqual("".join(windows), source)
        self.assertTrue(all(len(w) <= 50 for w in windows))
        self.assertGreater(len(text_windows(source, lambda t: len(t) <= 50)), 1)
        with self.assertRaises(ValueError):
            text_windows("abc", lambda text: False)

        captured = []

        class Model:
            max_seq_length = 8
            tokenizer = SimpleNamespace(init_kwargs={}, encode=lambda text, truncation, **kw: text.split())

            def encode(self, texts, **options):
                captured.extend(texts)
                return SimpleNamespace(tolist=lambda: [[1, 0] for text in texts])

        with patch.dict("sys.modules", {"sentence_transformers": SimpleNamespace(SentenceTransformer=lambda *a, **kw: Model())}):
            embedder = SentenceEmbedding(max_tokens=6, overflow="window")
            self.assertEqual(embedder.encode_documents(["a " * 20, "short"]), [[1, 0], [1, 0]])
            self.assertGreater(len(captured), 2)
            self.assertTrue(all(len(t.split()) <= 6 for t in captured))
            with self.assertRaises(ValueError):
                embedder.encode_queries(["a " * 20])

    def test_reranker_scores_evidence_at_end_of_long_passage(self):
        class Model:
            tokenizer = SimpleNamespace(encode=lambda q, p, truncation, **kw: (q + ' ' + p).split())

            def predict(self, pairs, **options):
                return SimpleNamespace(tolist=lambda: [10 if "B1" in p else -10 for q, p in pairs])

        with patch.dict("sys.modules", {"sentence_transformers": SimpleNamespace(CrossEncoder=lambda *a, **kw: Model())}):
            reranker = CrossEncoderReranker(max_tokens=8)
            self.assertEqual(reranker.score("Q", ["a " * 30 + "B1", "wrong"]), [10, -10])

    def test_embedding_respects_roberta_positions_over_exported_length(self):
        config = SimpleNamespace(max_position_embeddings=258, model_type="roberta", pad_token_id=1)
        model = SimpleNamespace(max_seq_length=512, tokenizer=SimpleNamespace(init_kwargs={}),
                                _first_module=lambda: SimpleNamespace(auto_model=SimpleNamespace(config=config)))
        with patch.dict("sys.modules", {"sentence_transformers": SimpleNamespace(SentenceTransformer=lambda *a, **kw: model)}):
            embedder = SentenceEmbedding()
            self.assertEqual(embedder.max_tokens, 256)
            self.assertEqual(model.max_seq_length, 256)
            with self.assertRaises(ValueError):
                SentenceEmbedding(max_tokens=512)


try:
    from qdrant_client import QdrantClient
except ImportError:
    QdrantClient = None


@unittest.skipIf(QdrantClient is None, "Install qdrant-client for real local Qdrant integration")
class QdrantTests(unittest.TestCase):
    def test_persistence_filters_model_identity_and_snapshot_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, manifest = str(Path(tmp) / "db"), Path(tmp) / "manifest.json"
            client = QdrantClient(path=db)
            try:
                store = QdrantStore.build(client, [bundle()], Embedding(), batch_size=2)
                store.save(manifest)
                first = store.search([1, 0], filters={"article_number": 15})
                self.assertTrue(first)
                self.assertTrue(all("S0001" in h["id"] for h in first))
                self.assertEqual(store.search([1, 0], filters={"missing": "x"}), [])
                replacement = QdrantStore.build(client, [bundle()], Embedding())
                self.assertNotEqual(replacement.collection, store.collection)
                self.assertEqual(store.search([1, 0], filters={"article_number": 15}), first)
                with self.assertRaises(ValueError):
                    store.search([1])
            finally:
                client.close()
            client = QdrantClient(path=db)
            try:
                loaded = QdrantStore.load(client, manifest)
                self.assertEqual(loaded.search([1, 0], filters={"article_number": 15}), first)
                retriever = HybridRetriever(loaded, Embedding(), Reranker(), VietnameseTokenizer("regex"))
                self.assertTrue(retriever.search("B1")["results"])
                data = json.loads(manifest.read_text(encoding="utf-8"))
                data["dimension"] += 1
                with self.assertRaises(ValueError):
                    QdrantStore(client, data)
            finally:
                client.close()

    def test_rejects_duplicate_ids_and_cleans_failed_build(self):
        client = QdrantClient(":memory:")
        try:
            with self.assertRaises(ValueError):
                QdrantStore.build(client, [bundle(), bundle()], Embedding())
            embedder = Embedding()
            calls = []

            def broken(texts):
                calls.append(texts)
                return [[1, 0]] if len(calls) == 1 else []

            embedder.encode_documents = broken
            with self.assertRaises(ValueError):
                QdrantStore.build(client, [bundle()], embedder, batch_size=1)
            self.assertEqual(client.get_collections().collections, [])
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()
