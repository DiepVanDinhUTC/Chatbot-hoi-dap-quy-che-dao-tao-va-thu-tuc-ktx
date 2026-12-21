import unittest

from backend.app.services.ingestion.cleaning import clean_blocks
from backend.app.services.ingestion.metadata import (
    enrich_metadata, latest_verified_documents, sections_from_markdown,
)


def block(text, page=1, y=20, label="text"):
    return {"content": text, "page": page, "label": label,
            "bbox": [0, y, 100, y + 20], "page_height": 1000}


class CleaningTests(unittest.TestCase):
    def test_repeated_headers_removed_but_body_and_legal_headings_survive(self):
        blocks = [block("Tên trường", page=p) for p in range(1, 4)]
        blocks += [block("Nghĩa vụ", page=p, y=400) for p in range(1, 4)]
        blocks += [block("Điều 1. Phạm vi", page=p) for p in range(1, 4)]
        kept, removed = clean_blocks(blocks)
        self.assertEqual(len(removed), 3)
        self.assertEqual(len(kept), 6)
        self.assertTrue(all(x["reason"] == "repeated_margin" for x in removed))

    def test_page_numbers_watermarks_and_tables(self):
        table = "<table><tr><td>STSV * 5</td></tr></table>"
        kept, removed = clean_blocks([
            block("STSV * 5", y=950), block("6 * STSV", y=950),
            block("- 7 -", y=950), block("8", y=400),
            block("Mờ", label="watermark"), block(table, label="table", y=950),
            block("ĐẠI HỌC", y=400),
        ])
        self.assertEqual([b["content"] for b in kept], ["8", table, "ĐẠI HỌC"])
        self.assertEqual(len(removed), 4)

    def test_repetition_without_geometry_is_not_deleted(self):
        kept, _ = clean_blocks([{"content": "Text", "label": "text", "page": p} for p in range(4)])
        self.assertEqual(len(kept), 4)

    def test_handbook_footer_does_not_depend_on_assumed_page_height(self):
        kept, removed = clean_blocks([block("STSV * 5", y=800)])
        self.assertEqual(kept, [])
        self.assertEqual(removed[0]["reason"], "page_number")


class MetadataTests(unittest.TestCase):
    def test_chapter_title_in_a_separate_ocr_block_keeps_context(self):
        sections = sections_from_markdown("test", "# Chương I\n## QUY ĐỊNH CHUNG\n## Điều 1. Phạm vi\nText", enrich_metadata({}))
        self.assertEqual(sections[-1]["chapter"], "Chương I QUY ĐỊNH CHUNG")

    def test_mixed_handbook_classifies_only_the_reviewed_section(self):
        markdown = "# PHẦN 2.1. QUY CHẾ ĐÀO TẠO ĐẠI HỌC\n# CHƯƠNG I\n## Điều 1. Phạm vi\nText\n# PHẦN 2.2. NGOẠI NGỮ\nText"
        sections = sections_from_markdown("handbook", markdown, enrich_metadata({}),
            {"PHẦN 2.1. QUY CHẾ ĐÀO TẠO ĐẠI HỌC": "quy chế đào tạo"})
        self.assertEqual(sections[2]["doc_type"], "quy chế đào tạo")
        self.assertIsNone(sections[-1]["doc_type"])
        self.assertIsNone(sections[2]["effective_year"])

    def test_sections_inherit_facts_and_repeated_articles_are_unique(self):
        meta = enrich_metadata({}, {"doc_type": "nội quy KTX", "effective_date": "2024-10-23"})
        sections = sections_from_markdown(
            "test", "## Điều 1. Ban hành\n# Chương I\n## Điều 1. Phạm vi", meta,
        )
        articles = [section for section in sections if section["article_number"] == 1]
        self.assertEqual(len(articles), 2)
        self.assertEqual(len({section["section_id"] for section in sections}), len(sections))
        self.assertTrue(all(section["effective_year"] == 2024 for section in sections))
        self.assertTrue(all(section["doc_type"] == "nội quy KTX" for section in sections))

    def test_issue_year_is_not_assumed_to_be_effective_year(self):
        meta = enrich_metadata({"issued_date": "2023-12-01"})
        self.assertEqual(meta["issued_year"], 2023)
        self.assertIsNone(meta["effective_year"])
        self.assertEqual(meta["status"], "chưa xác minh")
        self.assertIsNone(meta["source_url"])

    def test_explicit_effective_date_and_validation(self):
        self.assertEqual(enrich_metadata({}, {"effective_date": "2024-10-23"})["effective_year"], 2024)
        for facts in ({"effective_year": "2026"}, {"status": "còn hiệu lực"},
                      {"source_url": "file:///local.pdf"}, {"doc_type": "guess"},
                      {"effective_date": "2024-01-01", "effective_year": 2026}):
            with self.subTest(facts=facts), self.assertRaises(ValueError):
                enrich_metadata({}, facts)

    def test_repeated_articles_have_unique_ids_and_cross_page_context(self):
        markdown = "<!-- page: 1 -->\n## Điều 1. Quyết định\nBan hành\n# QUY CHẾ\n# CHƯƠNG I\n## Điều 1. Phạm vi\nText\n<!-- page: 2 -->\nTiếp theo\n# PHỤ LỤC\nBảng"
        sections = sections_from_markdown("test", markdown, enrich_metadata({}))
        ids = [s["section_id"] for s in sections]
        self.assertEqual(len(ids), len(set(ids)))
        articles = [s for s in sections if s["article_number"] == 1]
        self.assertEqual(len(articles), 2)
        self.assertEqual(articles[1]["pages"], [1, 2])
        self.assertEqual(articles[1]["chapter"], "CHƯƠNG I")
        self.assertIsNone(sections[-1]["article"])

    def test_table_and_contents_do_not_create_articles(self):
        markdown = "Điều 9. Mục lục ... 10\n<table>\n## Điều 99. Ô bảng\n</table>"
        sections = sections_from_markdown("test", markdown, enrich_metadata({}))
        self.assertEqual(len(sections), 1)
        self.assertIsNone(sections[0]["article"])

    def test_latest_2026_excludes_unknown_future_and_keeps_ties(self):
        base = {"doc_type": "nội quy KTX", "status": "còn hiệu lực",
                "source_url": "https://example.org/source", "status_verified_at": "2026-01-01",
                "evidence": {"status": "reviewed"}}
        docs = [{**base, "effective_year": year} for year in (2023, 2024, 2024, 2027)]
        docs += [{**base, "effective_year": 2026, "status": "chưa xác minh"}]
        docs += [{**base, "effective_year": 2026, "status": "đã thay thế"}]
        self.assertEqual([d["effective_year"] for d in latest_verified_documents(docs, "nội quy KTX", 2026)], [2024, 2024])


if __name__ == "__main__":
    unittest.main()
