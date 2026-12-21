import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from backend.app.services.ingestion.convert import convert_document
from backend.app.services.ingestion.markdown_exporter import blocks_to_markdown
from backend.app.services.ingestion.parser import parse_paddleocr_json


class ParsingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write_json(self, value):
        path = self.root / "input.json"
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        return path

    def test_paddleocr_formats_preserve_order_lines_and_table_cells(self):
        table = '<table>\n<tr><td rowspan="2"> A  B </td><td>X</td></tr>\n<tr><td>Y</td></tr></table>'
        page = {"prunedResult": {"parsing_res_list": [
            {"block_label": "table", "block_content": table, "block_order": 2},
            {"block_label": "text", "block_content": "1. Một\n2. Hai", "block_order": 1},
        ]}}
        for data in ([page], {"layoutParsingResults": [page]}, page, page["prunedResult"]):
            with self.subTest(format=type(data).__name__):
                _, blocks = parse_paddleocr_json(self.write_json(data))
                self.assertEqual(blocks[0]["content"], "1. Một\n2. Hai")
                self.assertEqual(blocks[1]["content"], table)

    def test_empty_table_has_page_warning_and_markdown_marker(self):
        path = self.write_json([{"prunedResult": {"parsing_res_list": [
            {"block_label": "text", "block_content": "Nội dung"},
            {"block_label": "table", "block_content": "", "block_bbox": [1, 2, 3, 4]},
        ]}}])
        report = convert_document(path, self.root / "out")
        self.assertEqual(report["warnings"][0]["page"], 1)
        self.assertEqual(report["warnings"][0]["bbox"], [1, 2, 3, 4])
        self.assertIn("WARNING page 1", (self.root / "out/input.md").read_text(encoding="utf-8"))

    def test_malformed_pages_fail_instead_of_silently_losing_content(self):
        for value in ({}, [None], [{"prunedResult": {}}], {"layoutParsingResults": "bad"}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_paddleocr_json(self.write_json(value))

    def test_empty_document_does_not_create_output(self):
        path = self.write_json([])
        with self.assertRaisesRegex(ValueError, "No text or tables"):
            convert_document(path, self.root / "out")
        self.assertFalse((self.root / "out").exists())

    @unittest.skipUnless(importlib.util.find_spec("docling") and importlib.util.find_spec("docx"), "optional Docling/python-docx dependencies")
    def test_docx_conversion_keeps_merged_table_and_legal_headings(self):
        from docx import Document

        document = Document()
        document.add_heading("CHƯƠNG I. QUY ĐỊNH CHUNG", level=1)
        document.add_heading("Điều 1. Phạm vi áp dụng", level=2)
        document.add_paragraph("1. Nội dung tiếng Việt")
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "Ô gộp"
        table.cell(0, 0).merge(table.cell(1, 0))
        table.cell(0, 1).text = "Hàng 1"
        table.cell(1, 1).text = "Hàng 2"
        path = self.root / "sample.docx"
        document.save(path)
        report = convert_document(path, self.root / "out")
        markdown = (self.root / "out/sample.md").read_text(encoding="utf-8")
        self.assertIn("# CHƯƠNG I.", markdown)
        self.assertIn("## Điều 1.", markdown)
        self.assertIn("### 1. Nội dung tiếng Việt", markdown)
        self.assertIn('rowspan="2"', markdown)
        self.assertIn("Hàng 1", markdown)
        self.assertIn("Hàng 2", markdown)
        self.assertEqual(report["table_count"], 1)


class MarkdownTests(unittest.TestCase):
    def test_pages_without_text_still_have_page_markers(self):
        markdown = blocks_to_markdown(
            [{"page": 2, "label": "text", "content": "Only text page"}], page_count=3,
        )
        self.assertEqual(markdown.count("<!-- page:"), 3)

    def test_legal_hierarchy_survives_pages_and_preserves_table_html(self):
        table = '<table><tr><td colspan="2">Điều 99. Not a heading</td></tr></table>'
        blocks = [
            {"page": 1, "label": "text", "content": "1. Danh sách ngoài Điều"},
            {"page": 1, "label": "paragraph_title", "content": "CHƯƠNG I\nQUY ĐỊNH CHUNG"},
            {"page": 1, "label": "doc_title", "content": "ĐIỀU 1. Phạm vi"},
            {"page": 1, "label": "text", "content": "1. Khoản một\na) Điểm a"},
            {"page": 2, "label": "text", "content": "2. Khoản hai"},
            {"page": 2, "label": "table", "content": table},
            {"page": 2, "label": "paragraph_title", "content": "PHẦN 2. GIỚI THIỆU"},
            {"page": 2, "label": "text", "content": "1. Một mục khác"},
        ]
        markdown = blocks_to_markdown(blocks)
        self.assertIn("# CHƯƠNG I QUY ĐỊNH CHUNG", markdown)
        self.assertIn("## ĐIỀU 1. Phạm vi", markdown)
        self.assertIn("### 1. Khoản một", markdown)
        self.assertIn("### 2. Khoản hai", markdown)
        self.assertIn(table, markdown)
        self.assertNotIn("### 1. Danh sách", markdown)
        self.assertNotIn("### 1. Một mục khác", markdown)

    def test_contents_are_not_promoted_to_articles(self):
        markdown = blocks_to_markdown([{"page": 1, "label": "content", "content": "Điều 1. Phạm vi ... 12"}])
        self.assertNotIn("## Điều", markdown)


if __name__ == "__main__":
    unittest.main()
