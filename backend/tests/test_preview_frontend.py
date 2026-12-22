"""React integration checks with a fixture API; no model or Qdrant is loaded."""

import json
from http.server import ThreadingHTTPServer
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend.app import preview


class FixtureApplication:
    def __init__(self):
        self.requests = []

    def status(self):
        return dict(ready=True, error=None, llm_ready=True, model="fixture-model", children=398, parents=90)

    def search(self, data):
        self.requests.append(data)
        if data["query"] == "error":
            raise RuntimeError("Lỗi kết nối kiểm thử")
        return {
            "elapsed": 0.12,
            "results": [] if data["query"] == "empty" else [{
                "chunk": {"id": "fixture-child", "content": "## Quy định\n<img src=x onerror=alert(1)>",
                          "metadata": {"article": "Điều 15", "doc_type": "nội quy KTX", "pages": [12]}},
                "parent": {"content": "Nội dung đầy đủ của Điều 15."},
            }],
            "transformation": None if data["mode"] == "off" else {
                "mode": data["mode"], "rewritten_query": "Câu hỏi đã chuẩn hóa",
                "subqueries": [{"question": "Giờ hội họp?", "intent": "dormitory", "filters": {}}],
                "warnings": ["Some document statuses are unverified"],
            },
        }


class ReactFrontendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (preview.FRONTEND_DIST / "index.html").is_file():
            raise RuntimeError("Run npm run build in frontend before these tests.")
        cls.app = FixtureApplication()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), preview.handler_for(cls.app, "http://fixture.local"))
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.server.RequestHandlerClass = preview.handler_for(cls.app, cls.base)
        cls.thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def test_static_assets_and_boundaries(self):
        with urlopen(self.base + "/") as response:
            html = response.read().decode("utf-8-sig")
        assets = re.findall(r'(?:src|href)="(/assets/[^\"]+)"', html)
        self.assertGreaterEqual(len(assets), 2)
        for asset in assets:
            with urlopen(self.base + asset + "?v=1") as response:
                self.assertGreater(len(response.read()), 0)
                self.assertIn(response.headers.get_content_type(), {"text/javascript", "text/css"})
        for path in ("/src/App.jsx", "/%2e%2e/package.json", "/assets/missing.js"):
            with self.assertRaises(HTTPError) as failure:
                urlopen(self.base + path)
            self.assertEqual(failure.exception.code, 404)
        with TemporaryDirectory() as directory, patch.object(preview, "FRONTEND_DIST", Path(directory)):
            with self.assertRaises(HTTPError) as failure:
                urlopen(self.base + "/")
            self.assertEqual(failure.exception.code, 503)
        request = Request(self.base + "/api/search", data=b'{"query":"x"}',
                          headers={"Origin": "https://example.invalid", "Content-Type": "application/json"})
        with self.assertRaises(HTTPError) as failure:
            urlopen(request)
        self.assertEqual(failure.exception.code, 403)

    def test_react_user_flow(self):
        from playwright.sync_api import sync_playwright, expect
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(self.base)
            expect(page.locator("#submit")).to_be_enabled()
            expect(page.locator("#retrieval-state")).to_contain_text("398")
            page.locator(".example").first.click()
            expect(page.locator("#query")).to_have_value("Em nợ 4 tc thì có bị đuổi học với mất phòng KTX không?")
            page.locator("#mode").select_option("rules")
            page.locator("#scope").select_option("nội quy KTX")
            page.locator("#submit").click()
            expect(page.locator("#results .source")).to_have_count(1)
            expect(page.locator("#plan")).to_contain_text("Một số văn bản chưa được xác minh")
            expect(page.locator("#results img")).to_have_count(0)
            expect(page.locator(".excerpt")).to_contain_text("<img src=x onerror=alert(1)>")
            self.assertEqual(self.app.requests[-1]["doc_type"], "nội quy KTX")
            self.assertEqual(self.app.requests[-1]["mode"], "rules")
            page.locator("#results summary").click()
            expect(page.locator("#results pre")).to_be_visible()
            page.locator("#diagnostics summary").click()
            expect(page.locator("#raw")).to_contain_text('"elapsed": 0.12')

            page.locator("#query").fill("empty")
            page.locator("#mode").select_option("off")
            page.locator("#submit").click()
            expect(page.locator("#count")).to_have_text("0 đoạn")
            expect(page.locator("#plan")).to_have_count(0)

            page.locator("#query").fill("error")
            page.locator("#submit").click()
            expect(page.locator("#message .error")).to_contain_text("Lỗi kết nối kiểm thử")
            expect(page.locator("#submit")).to_be_enabled()
            expect(page.locator("#diagnostics")).to_have_count(0)

            page.set_viewport_size({"width": 390, "height": 844})
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            page.route("**/api/status", lambda route: route.fulfill(status=503,
                       content_type="application/json", body=json.dumps({"error": "offline"})))
            page.reload()
            expect(page.locator("#retrieval-state")).to_contain_text("Không kết nối được backend")
            expect(page.locator("#submit")).to_be_disabled()
            self.assertEqual(errors, [])
            browser.close()


if __name__ == "__main__":
    unittest.main()
