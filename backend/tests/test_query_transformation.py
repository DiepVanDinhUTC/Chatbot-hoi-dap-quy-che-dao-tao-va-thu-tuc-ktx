import json
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Barrier
from types import SimpleNamespace
import unicodedata
import unittest
from unittest.mock import patch
from urllib.error import URLError

from backend.app.services.retrieval.pipeline import HybridRetriever
from backend.app.services.retrieval.cli import make_transformer
from backend.app.services.retrieval.evaluation import evaluate
from backend.app.services.retrieval.qdrant_store import QdrantStore
from backend.app.services.retrieval.sparse import VietnameseTokenizer, matches
from backend.app.services.retrieval.transformation import (
    ChatCompletionPlanner, QueryTransformer, expand_abbreviations,
)
from backend.app.services.retrieval.transformed import TransformedRetriever


QUESTION = "Em nợ 4 tc thì có bị đuổi học với mất phòng KTX không?"


def mixed_plan():
    return {"rewritten_query": "Nợ 4 tín chỉ có bị buộc thôi học và mất chỗ ở ký túc xá không?",
            "subqueries": [
                {"question": "Nợ 4 tín chỉ có bị buộc thôi học không?", "intent": "education",
                 "expansions": ["cảnh báo học vụ buộc thôi học"]},
                {"question": "Nợ 4 tín chỉ có mất chỗ ở ký túc xá không?", "intent": "dormitory",
                 "expansions": ["điều kiện duy trì nội trú chấm dứt hợp đồng"]}]}


class PlannerTests(unittest.TestCase):
    def test_persistent_llm_config_and_explicit_overrides(self):
        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / "query-llm.json"
            config.write_text(json.dumps({"model": "configured-model", "base_url": "http://127.0.0.1:8081/v1",
                                          "timeout": 90}), encoding="utf-8")
            args = SimpleNamespace(query_transform="llm", llm_config=config, llm_model=None,
                                   llm_base_url=None, llm_timeout=None, strict_transform=True)
            planner = make_transformer(args).planner
            self.assertEqual((planner.model, planner.timeout), ("configured-model", 90))
            args.llm_model, args.llm_timeout = "explicit-model", 7
            planner = make_transformer(args).planner
            self.assertEqual((planner.model, planner.timeout), ("explicit-model", 7))
            config.write_text('{"api_key":"should-use-environment"}', encoding="utf-8")
            with self.assertRaises(ValueError):
                make_transformer(args)

    def test_abbreviations_unicode_word_boundaries_and_original(self):
        source = unicodedata.normalize("NFD", "KTX tc CTĐT sv tctest")
        self.assertEqual(expand_abbreviations(source),
                         "ký túc xá tín chỉ chương trình đào tạo sinh viên tctest")
        plan = QueryTransformer().transform(QUESTION)
        self.assertEqual(plan["original_query"], QUESTION)
        self.assertIn("4 tín chỉ", plan["rewritten_query"])
        self.assertEqual(plan["subqueries"][0]["intent"], "unknown")

    def test_llm_plan_preserves_shared_condition_and_independent_intents(self):
        plan = QueryTransformer(lambda query: mixed_plan()).transform(QUESTION)
        self.assertEqual(plan["mode"], "llm")
        self.assertEqual(len(plan["subqueries"]), 2)
        self.assertTrue(all("4 tín chỉ" in row["question"] for row in plan["subqueries"]))

    def test_invalid_plans_fallback_and_strict_failure(self):
        invalid = [None, [], {}, {**mixed_plan(), "subqueries": []},
                   {**mixed_plan(), "subqueries": mixed_plan()["subqueries"] * 3},
                   {**mixed_plan(), "rewritten_query": "Có bị đuổi học không?"}]
        for field, value in (("intent", "DROP"), ("intent", []), ("expansions", ["x"] * 3),
                             ("question", ""), ("expansions", [None]),
                             ("expansions", ["Điều 999"])):
            data = mixed_plan()
            data["subqueries"][0][field] = value
            invalid.append(data)
        for data in invalid:
            with self.subTest(data=data):
                plan = QueryTransformer(lambda q: data).transform(QUESTION)
                self.assertEqual(plan["mode"], "rules")
                self.assertTrue(plan["warnings"])
                self.assertEqual(plan["subqueries"][0]["intent"], "unknown")
                with self.assertRaises(ValueError):
                    QueryTransformer(lambda q: data, strict=True).transform(QUESTION)
        for source in ("", " ", "x" * 2001, None):
            with self.assertRaises(ValueError):
                QueryTransformer().transform(source)

    def test_timeout_does_not_leak_error_or_drop_original(self):
        def fail(query):
            raise URLError("secret-api-key")
        result = QueryTransformer(fail).transform(QUESTION)
        self.assertNotIn("secret-api-key", json.dumps(result))
        self.assertEqual(result["original_query"], QUESTION)

    def test_http_adapter_json_auth_timeout_and_response_bounds(self):
        payload = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(mixed_plan())}}]}
        class Response:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def read(self, limit):
                self.limit = limit
                return json.dumps(payload).encode()
        response = Response()
        planner = ChatCompletionPlanner("test-model", api_key="test-secret", timeout=2)
        with patch("backend.app.services.retrieval.transformation.urlopen", return_value=response) as send:
            self.assertEqual(planner(QUESTION), mixed_plan())
            request = send.call_args.args[0]
            body = json.loads(request.data)
            self.assertEqual(request.full_url, "http://localhost:11434/v1/chat/completions")
            self.assertEqual(request.get_header("Authorization"), "Bearer test-secret")
            self.assertEqual(body["messages"][1]["content"], QUESTION)
            self.assertEqual(body["response_format"], {"type": "json_object"})
            self.assertEqual(send.call_args.kwargs["timeout"], 2)
            self.assertEqual(response.limit, 65537)
            structured = ChatCompletionPlanner("test-model", structured_output=True)
            self.assertEqual(structured(QUESTION), mixed_plan())
            sent_format = json.loads(send.call_args.args[0].data)["response_format"]
            self.assertEqual(sent_format["type"], "json_schema")
            self.assertEqual(sent_format["json_schema"]["schema"]["properties"]["subqueries"]["items"][
                "properties"]["intent"]["enum"], ["education", "dormitory", "unknown"])
            payload["choices"][0]["finish_reason"] = "length"
            with self.assertRaises(ValueError):
                planner(QUESTION)
        for options in ({"model": None}, {"model": "x", "timeout": float("nan")},
                        {"model": "x", "base_url": "file:///tmp/x"}):
            with self.assertRaises(ValueError):
                ChatCompletionPlanner(**options)

    def test_cli_plan_runs_without_retrieval_dependencies(self):
        result = subprocess.run([sys.executable, "-X", "utf8", "-m",
            "backend.app.services.retrieval.cli", "plan", QUESTION],
            capture_output=True, text=True, encoding="utf-8", cwd=Path(__file__).resolve().parents[2])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["mode"], "rules")


class Store:
    model_id = "test"

    def __init__(self):
        self.children, self.parents = [], []
        for kind, text in (("quy chế đào tạo", "Nợ 4 tín chỉ cảnh báo học vụ buộc thôi học"),
                           ("nội quy KTX", "Nợ 4 tín chỉ điều kiện ký túc xá duy trì nội trú hợp đồng")):
            for index, year in enumerate((2020, 2025, None)):
                child_id = f"{kind}-{index}"
                self.children.append({"id": child_id, "parent_id": child_id,
                    "embedding_text": text, "metadata": {"doc_type": kind,
                    "effective_year": year, "status": "chưa xác minh", "doc_id": "test"}})
                self.parents.append({"id": child_id, "content": "Nguyên Điều " + text})

    def search(self, vector, limit, filters):
        return [{"id": c["id"], "score": 1} for c in self.children if matches(c, filters)][:limit]


class Embedder:
    model_id = "test"

    def encode_queries(self, texts):
        return [[1, 0] for text in texts]

    encode_documents = encode_queries


class Reranker:
    def score(self, query, passages):
        return [1 for passage in passages]


def retrieval(store=None):
    return HybridRetriever(store or Store(), Embedder(), Reranker(), VietnameseTokenizer("regex"))


class RoutedRetrievalTests(unittest.TestCase):
    def test_parallel_filtered_branches_merge_citations_and_intent_coverage(self):
        base = retrieval()
        original = base.search
        barrier = Barrier(2)
        calls = []
        def search(query, **options):
            calls.append((query, options["filters"]))
            barrier.wait(timeout=5)
            return original(query, **options)
        base.search = search
        retriever = TransformedRetriever(base, QueryTransformer(lambda q: mixed_plan()))
        result = retriever.search(QUESTION, top_k=2)
        self.assertEqual({f["doc_type"] for _, f in calls}, {"quy chế đào tạo", "nội quy KTX"})
        self.assertEqual({h["chunk"]["metadata"]["doc_type"] for h in result["results"]},
                         {"quy chế đào tạo", "nội quy KTX"})
        self.assertEqual(len({h["id"] for h in result["results"]}), 2)
        for hit in result["results"]:
            self.assertEqual(hit["chunk"]["parent_id"], hit["parent"]["id"])
            self.assertEqual(hit["chunk"]["metadata"]["effective_year"], 2025)
        self.assertTrue(result["transformation"]["warnings"])

    def test_explicit_filters_override_intent_and_year_preference(self):
        filters = {"doc_type": "nội quy KTX", "effective_year": 2020}
        result = TransformedRetriever(retrieval(), QueryTransformer(lambda q: mixed_plan())).search(
            QUESTION, filters=filters)
        self.assertTrue(result["results"])
        self.assertTrue(all(matches(hit["chunk"], filters) for hit in result["results"]))
        self.assertEqual(filters, {"doc_type": "nội quy KTX", "effective_year": 2020})
        self.assertTrue(all(len(hit["subquery_indices"]) == 2 for hit in result["results"]))

    def test_no_hits_and_no_silent_unfiltered_retry(self):
        result = TransformedRetriever(retrieval(), QueryTransformer(lambda q: mixed_plan())).search(
            QUESTION, filters={"doc_id": "missing"})
        self.assertEqual(result["results"], [])
        self.assertEqual(len(result["transformation"]["warnings"]), 2)

    def test_recency_is_soft_unknown_and_future_years_do_not_remove_evidence(self):
        store = Store()
        store.children[1]["metadata"]["effective_year"] = 2200
        base = retrieval(store)
        expected = base.search(expand_abbreviations(QUESTION))
        result = TransformedRetriever(base, QueryTransformer(), recency_weight=0).search(
            QUESTION, top_k=6)
        self.assertEqual(len(result["results"]), 6)
        self.assertEqual([h["id"] for h in result["results"]], [h["id"] for h in expected["results"]])
        self.assertTrue(any(h["chunk"]["metadata"]["effective_year"] is None for h in result["results"]))

    def test_limits_and_failure_propagation(self):
        for options in ({"max_workers": 0}, {"max_workers": 5}, {"recency_weight": float("nan")}):
            with self.assertRaises(ValueError):
                TransformedRetriever(retrieval(), QueryTransformer(), **options)
        base = retrieval()
        def fail(*args, **kwargs):
            raise RuntimeError("reranker failed")
        base.search = fail
        with self.assertRaises(RuntimeError):
            TransformedRetriever(base, QueryTransformer()).search(QUESTION)

    def test_evaluation_retains_plan_and_both_relevant_intents(self):
        base = retrieval()
        retriever = TransformedRetriever(base, QueryTransformer(lambda q: mixed_plan()))
        relevant = [child["parent_id"] for child in base.store.children
                    if child["metadata"]["effective_year"] == 2025]
        report = evaluate(retriever, [{"query": QUESTION, "relevant_parent_ids": relevant}], top_k=2)
        self.assertEqual(report["metrics"]["reranked"]["recall"], 1)
        self.assertEqual(report["queries"][0]["transformation"]["mode"], "llm")

    @unittest.skipUnless(importlib.util.find_spec("qdrant_client"), "Install qdrant-client for integration")
    def test_real_qdrant_parallel_metadata_routing(self):
        from qdrant_client import QdrantClient
        client = QdrantClient(":memory:")
        try:
            data = Store()
            store = QdrantStore.build(client, [{"parents": data.parents, "children": data.children}], Embedder())
            result = TransformedRetriever(retrieval(store), QueryTransformer(lambda q: mixed_plan())).search(
                QUESTION, top_k=2)
            self.assertEqual(len(result["results"]), 2)
            self.assertEqual({h["chunk"]["metadata"]["doc_type"] for h in result["results"]},
                             {"quy chế đào tạo", "nội quy KTX"})
            for job, branch in zip(result["transformation"]["subqueries"], result["branches"]):
                for hit in branch["dense"]:
                    self.assertTrue(matches(next(c for c in store.children if c["id"] == hit["id"]), job["filters"]))
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()
