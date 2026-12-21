import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from backend.app.services.ingestion.chunking import chunk_sections
from backend.app.services.ingestion.indexing import ParentChildIndex
from backend.app.services.ingestion.metadata import enrich_metadata, sections_from_markdown


def sections(markdown, doc_id="test"):
    return sections_from_markdown(doc_id, markdown, enrich_metadata({}))


class ChunkingTests(unittest.TestCase):
    def test_clauses_keep_conditions_points_and_parent_across_pages(self):
        source = sections("# Chương I\n## Điều 1. Kỷ luật\nÁp dụng khi vi phạm:\n"
                          "### 1. Điều kiện\na) Vi phạm nhiều lần\n<!-- page: 2 -->\n"
                          "Mức phạt: cảnh cáo.\n### 2) Ngoại lệ\nKhông xử lý.")
        bundle = chunk_sections(source)
        parent = next(p for p in bundle["parents"] if p["kind"] == "article")
        clauses = [c for c in bundle["children"] if c["kind"] == "clause"]
        self.assertEqual([c["metadata"]["clause_number"] for c in clauses], [1, 2])
        self.assertIn("a) Vi phạm nhiều lần\nMức phạt: cảnh cáo.", clauses[0]["content"])
        self.assertEqual(parent["content"], source[-1]["content"])
        self.assertEqual(clauses[0]["metadata"]["pages"], [1, 2])
        self.assertEqual(clauses[0]["metadata"]["page_precision"], "section")
        for child in bundle["children"]:
            p = next(p for p in bundle["parents"] if p["id"] == child["parent_id"])
            self.assertEqual(child["content"], p["content"][child["start_char"]:child["end_char"]])
        self.assertIn("Chương I", clauses[0]["embedding_text"])
        self.assertIn("Điều 1. Kỷ luật", clauses[0]["embedding_text"])

    def test_tables_are_atomic_with_merged_cells_and_fake_clause_headings(self):
        table = '<table>\n<tr><td rowspan="2">Hành vi</td><td>Phạt</td></tr>\n' \
                '<tr><td>\n### 99. Đây là ô bảng\n</td></tr></table>'
        bundle = chunk_sections(sections(f"## Điều 1. Xử lý\n### 1. Vi phạm\n{table}\n### 2. Ngoại lệ"))
        self.assertEqual(len([c for c in bundle["children"] if c["kind"] == "clause"]), 2)
        tables = [c for c in bundle["children"] if c["kind"] == "table"]
        self.assertEqual([c["content"] for c in tables], [table])
        first = next(c for c in bundle["children"] if c["kind"] == "clause")
        self.assertIn(table, first["content"])
        self.assertEqual(tables[0]["parent_id"], first["parent_id"])

    def test_repeated_articles_sections_and_unnumbered_articles_survive(self):
        source = sections("Lời dẫn\n## Điều 1. Quyết định\nBan hành\n# PHẦN 2\n"
                          "1. Mục ngoài Điều\n## Điều 1. Quy chế\nKhoản 1. Quyền\nKhoản 2. Nghĩa vụ\n"
                          "# PHỤ LỤC\n<table><tr><td>X</td></tr></table>")
        bundle = chunk_sections(source)
        self.assertEqual(len(bundle["parents"]), len(source))
        self.assertEqual(len({p["id"] for p in bundle["parents"]}), len(source))
        self.assertEqual(sum(c["kind"] == "clause" for c in bundle["children"]), 2)
        self.assertTrue(any(c["content"] == "## Điều 1. Quyết định\nBan hành\n"
                            for c in bundle["children"]))
        self.assertEqual(bundle, chunk_sections(source))

    def test_large_chunks_are_reported_and_not_cut(self):
        bundle = chunk_sections(sections("## Điều 1. A\n### 1. " + "Điều kiện và mức phạt. " * 50),
                                large_chunk_chars=100)
        clause = next(c for c in bundle["children"] if c["kind"] == "clause")
        self.assertEqual(clause["content"].count("Điều kiện và mức phạt."), 50)
        self.assertTrue(any(w["code"] == "large_chunk" for w in bundle["warnings"]))

    def test_unclosed_table_keeps_entire_section_for_review(self):
        source = sections("## Điều 1. A\n### 1. Văn bản\n<table>\n### 2. Trong bảng")
        bundle = chunk_sections(source)
        self.assertEqual(len(bundle["children"]), 1)
        self.assertEqual(bundle["children"][0]["content"], source[0]["content"])
        self.assertEqual(bundle["warnings"][0]["code"], "incomplete_table")


class IndexTests(unittest.TestCase):
    def setUp(self):
        self.bundle = chunk_sections(sections("## Điều 1. A\n### 1. Một\n### 2. Hai\n"
                                              "## Điều 2. B\n### 1. Ba"))

    def make_index(self):
        # Controlled vectors test retrieval mechanics, not semantic model quality.
        vectors = [[1, 0] if c["metadata"]["article_number"] == 1 else [0, 1]
                   for c in self.bundle["children"]]
        return ParentChildIndex(self.bundle["parents"], self.bundle["children"], vectors, "fixture-v1")

    def test_small_to_big_deduplicates_and_counts_distinct_parents(self):
        index = self.make_index()
        results = index.search_vector([1, 0], model_id="fixture-v1", top_k=2)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["parent"]["content"], self.bundle["parents"][0]["content"])
        self.assertEqual(len(results[0]["matches"]), 3)
        self.assertIn("### 2. Hai", results[0]["parent"]["content"])
        self.assertEqual(len(index.search_vector([1, 0], model_id="fixture-v1", top_k=1)), 1)

    def test_filters_before_ranking_and_min_score(self):
        index = self.make_index()
        results = index.search_vector([1, 0], model_id="fixture-v1", filters={"article_number": 2}, top_k=1)
        self.assertEqual(results[0]["parent"]["metadata"]["article_number"], 2)
        self.assertEqual(index.search_vector([1, 0], model_id="fixture-v1",
                                            filters={"status": "còn hiệu lực"}), [])
        self.assertEqual(index.search_vector([1, 0], model_id="fixture-v1", filters={"typo": None}), [])
        self.assertEqual(len(index.search_vector([1, 0], model_id="fixture-v1", min_score=.5)), 1)

    def test_save_load_batched_embedding_and_query(self):
        batches = []

        def embed(texts):
            batches.append(texts)
            return [[1, 2] for text in texts]

        index = ParentChildIndex.build([self.bundle], embed, "fixture-v1", batch_size=2)
        self.assertTrue(all(len(batch) <= 2 for batch in batches))
        self.assertEqual(sum(map(len, batches)), len(self.bundle["children"]))
        self.assertEqual([s for batch in batches for s in batch],
                         [c["embedding_text"] for c in self.bundle["children"]])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "index.json"
            index.save(path)
            loaded = ParentChildIndex.load(path)
            self.assertEqual(loaded.search("Câu hỏi", embed, model_id="fixture-v1"),
                             index.search("Câu hỏi", embed, model_id="fixture-v1"))

    def test_rejects_invalid_vectors_wrong_model_and_broken_links(self):
        index = self.make_index()
        for vector in ([0, 0], [1], [float("nan"), 1], [float("inf"), 1], [True, 1]):
            with self.subTest(vector=vector), self.assertRaises(ValueError):
                index.search_vector(vector, model_id="fixture-v1")
        with self.assertRaises(ValueError):
            index.search_vector([1, 0], model_id="different-model")
        with self.assertRaises(ValueError):
            ParentChildIndex([], self.bundle["children"], [[1, 0]] * len(index.children), "fixture-v1")
        with self.assertRaises(ValueError):
            ParentChildIndex.build([self.bundle], lambda texts: [], "fixture-v1")
        with self.assertRaises(ValueError):
            ParentChildIndex.build([self.bundle, self.bundle], lambda texts: [[1, 0] for t in texts], "fixture-v1")


class BuildCommandTests(unittest.TestCase):
    def test_cli_configured_embedder_builds_reloadable_parent_child_index(self):
        script = Path(__file__).resolve().parents[1] / "app/services/ingestion/build_index.py"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "fixture_embedding.py").write_text(
                "def embed(texts):\n    return [[1.0, 2.0] for text in texts]\n", encoding="utf-8")
            source = root / "sample.sections.json"
            source.write_text(json.dumps(sections("## Điều 1. A\n### 1. B\n### 2. C")), encoding="utf-8")
            output = root / "out"
            run = subprocess.run([sys.executable, "-X", "utf8", str(script), str(source),
                                  "--output-dir", str(output), "--embedder", "fixture_embedding:embed",
                                  "--model-id", "fixture-v1", "--batch-size", "2"],
                                 env={**os.environ, "PYTHONPATH": str(root)},
                                 capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(run.returncode, 0, run.stderr)
            index = ParentChildIndex.load(output / "vector-index.json")
            hits = index.search_vector([1, 2], model_id="fixture-v1")
            self.assertEqual(len(hits), 1)
            self.assertIn("### 2. C", hits[0]["parent"]["content"])

    def test_cli_exports_chunks_embedding_inputs_and_source_warnings(self):
        script = Path(__file__).resolve().parents[1] / "app/services/ingestion/build_index.py"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "sample.sections.json"
            source.write_text(json.dumps(sections("## Điều 1. A\n### 1. B")), encoding="utf-8")
            (root / "sample.metadata.json").write_text(json.dumps({"warnings": [
                {"page": 2, "message": "Empty OCR table"}]}), encoding="utf-8")
            output = root / "out"
            run = subprocess.run([sys.executable, "-X", "utf8", str(script), str(source),
                                  "--output-dir", str(output)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(run.returncode, 0, run.stderr)
            bundle = json.loads((output / "sample.chunks.json").read_text(encoding="utf-8"))
            records = [json.loads(line) for line in (output / "sample.embedding-inputs.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(records), len(bundle["children"]))
            self.assertEqual(records[-1]["text"], bundle["children"][-1]["embedding_text"])
            self.assertEqual(bundle["source_warnings"][0]["page"], 2)
            self.assertFalse((output / "vector-index.json").exists())


if __name__ == "__main__":
    unittest.main()
