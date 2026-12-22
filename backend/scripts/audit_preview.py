"""Exercise the live local UI in Chromium and save reproducible audit evidence."""

from datetime import datetime, timezone
import json
from pathlib import Path
import time

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "backend/data/evaluation/reports/visual-audit"
BASE = "http://127.0.0.1:8000"


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    cases = [json.loads(row) for row in (ROOT / "backend/data/evaluation/query-transform-dev.jsonl").read_text(
        encoding="utf-8").splitlines() if row.strip()]
    report = {"date": datetime.now(timezone.utc).isoformat(), "live_cases": [], "browser_errors": [], "checks": {}}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 1000}, device_scale_factor=1)
        page = context.new_page()
        page.on("pageerror", lambda error: report["browser_errors"].append(str(error)))
        page.goto(BASE)
        expect(page.locator("#submit")).to_be_enabled(timeout=180000)
        expect(page.locator("#retrieval-state")).to_contain_text("398")
        expect(page.locator("#llm-state")).to_contain_text("sẵn sàng")
        page.screenshot(path=str(OUTPUT / "desktop-empty.png"), full_page=True)
        page.locator(".example").first.click()
        expect(page.locator("#query")).to_have_value(cases[0]["query"])
        report["checks"]["example_fills_query"] = True

        for case in cases:
            modes = ("off", "llm") if case.get("relevant_parent_ids") else ("llm",)
            for mode in modes:
                page.locator("#mode").select_option(mode)
                page.locator("#query").fill(case["query"])
                started = time.perf_counter()
                with page.expect_response(lambda response: response.url.endswith("/api/search")
                        and response.request.method == "POST", timeout=180000) as response_info:
                    page.locator("#submit").click()
                response = response_info.value
                data = response.json()
                if response.status != 200:
                    raise RuntimeError(f"Live case failed: {case['id']}: {data}")
                expect(page.locator("#submit")).to_be_enabled(timeout=10000)
                expect(page.locator("#results .source")).to_have_count(len(data["results"]))
                ids = list(dict.fromkeys(hit["parent"]["id"] for hit in data["results"]))
                relevant = set(case.get("relevant_parent_ids", []))
                row = {"id": case["id"], "mode": mode, "seconds": time.perf_counter() - started,
                    "parent_ids": ids, "recall": len(relevant & set(ids)) / len(relevant) if relevant else None,
                    "transformation": data.get("transformation"), "result_count": len(data["results"])}
                report["live_cases"].append(row)
                print(f"UI {case['id']} {mode}: recall={row['recall']}, {row['seconds']:.2f}s", flush=True)
                if case["id"] in {"mixed-debt", "metadata-gap-b1", "unknown-weather"} and mode == "llm":
                    page.screenshot(path=str(OUTPUT / (case["id"] + ".png")), full_page=True)
                (OUTPUT / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

        # Check the source expander and document text; all raw corpus is escaped.
        details = page.locator("#results details").first
        details.locator("summary").click()
        expect(details.locator("pre")).to_be_visible()
        report["checks"]["parent_expander"] = True

        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(BASE)
        expect(page.locator("#submit")).to_be_enabled(timeout=30000)
        report["checks"]["mobile_no_horizontal_overflow"] = page.evaluate(
            "document.documentElement.scrollWidth <= window.innerWidth")
        page.screenshot(path=str(OUTPUT / "mobile-empty.png"), full_page=True)
        # An injected failure tests UI recovery, separately from the live cases.
        page.route("**/api/search", lambda route: route.fulfill(status=503,
            content_type="application/json", body=json.dumps({"error": "Lỗi kết nối kiểm thử"})))
        page.locator("#query").fill("Kiểm tra trạng thái lỗi")
        page.locator("#submit").click()
        expect(page.locator("#message .error")).to_contain_text("Lỗi kết nối kiểm thử")
        expect(page.locator("#submit")).to_be_enabled()
        report["checks"]["simulated_error_recovery"] = True
        page.screenshot(path=str(OUTPUT / "mobile-error.png"), full_page=True)
        page.unroute("**/api/search")
        invalid = context.request.post(BASE + "/api/search", data={"query": " "})
        report["checks"]["blank_query_rejected"] = invalid.status == 400
        forbidden = context.request.post(BASE + "/api/search", data={"query": "x"},
                                          headers={"Origin": "https://example.invalid"})
        report["checks"]["cross_origin_rejected"] = forbidden.status == 403
        browser.close()
    report["retrieval_summary"] = {}
    for mode in ("off", "llm"):
        rows = [row for row in report["live_cases"] if row["mode"] == mode and row["recall"] is not None]
        report["retrieval_summary"][mode] = {"count": len(rows),
            "mean_parent_recall_at_6": sum(row["recall"] for row in rows) / len(rows),
            "mean_seconds": sum(row["seconds"] for row in rows) / len(rows)}
    (OUTPUT / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("checks", "retrieval_summary", "browser_errors")}, indent=2))


if __name__ == "__main__":
    main()
