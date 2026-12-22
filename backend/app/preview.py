"""Local stage-4 review UI. Run: python -m backend.app.preview"""

import argparse
import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
import time
from types import SimpleNamespace
from urllib.request import urlopen
from urllib.parse import unquote, urlsplit

from .services.retrieval.benchmark import RERANKER
from .services.retrieval.cli import DATA, LLM_CONFIG, make_embedder, make_transformer
from .services.retrieval.models import CrossEncoderReranker
from .services.retrieval.pipeline import HybridRetriever
from .services.retrieval.qdrant_store import QdrantStore
from .services.retrieval.runtime import configure_model_cache
from .services.retrieval.sparse import VietnameseTokenizer
from .services.retrieval.transformation import QueryTransformer
from .services.retrieval.transformed import TransformedRetriever

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
FRONTEND_DIST = FRONTEND / "dist"


class Application:
    def __init__(self, manifest, device):
        self.manifest, self.device = manifest, device
        self.lock, self.ready, self.error = Lock(), False, None
        self.client, self.retriever = None, None
        self.transformer = make_transformer(SimpleNamespace(query_transform="llm", llm_config=LLM_CONFIG,
            llm_model=None, llm_base_url=None, llm_timeout=None, strict_transform=False))

    def load(self):
        try:
            configure_model_cache()
            import torch
            from qdrant_client import QdrantClient
            torch.set_num_threads(4)
            self.client = QdrantClient(path=str(DATA / "retrieval/qdrant"))
            store = QdrantStore.load(self.client, self.manifest)
            self.retriever = HybridRetriever(store, make_embedder(store, self.device),
                CrossEncoderReranker(RERANKER[0], revision=RERANKER[1], device=self.device,
                                     batch_size=4, max_tokens=1024), VietnameseTokenizer())
            self.ready = True
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            if self.client:
                self.client.close()

    def status(self):
        try:
            with urlopen(self.transformer.planner.base_url.removesuffix("/v1") + "/health", timeout=2) as response:
                llm_ready = response.status == 200
        except OSError:
            llm_ready = False
        return {"ready": self.ready, "error": self.error, "llm_ready": llm_ready,
                "model": self.transformer.planner.model,
                "children": len(self.retriever.children) if self.ready else 0,
                "parents": len(self.retriever.parents) if self.ready else 0}

    def search(self, data):
        query = data.get("query")
        if not isinstance(query, str) or not query.strip() or len(query) > 2000:
            raise ValueError("Nhập câu hỏi từ 1 đến 2000 ký tự.")
        mode = data.get("mode", "llm")
        if mode not in {"llm", "rules", "off"}:
            raise ValueError("Chế độ truy xuất không hợp lệ.")
        scope = data.get("doc_type", "")
        if scope not in {"", "quy chế đào tạo", "nội quy KTX"}:
            raise ValueError("Phạm vi tài liệu không hợp lệ.")
        if not self.ready:
            raise RuntimeError("Bộ truy xuất chưa sẵn sàng.")
        if not self.lock.acquire(blocking=False):
            raise RuntimeError("Hệ thống đang xử lý câu hỏi khác. Hãy thử lại sau.")
        try:
            started = time.perf_counter()
            retriever = self.retriever if mode == "off" else TransformedRetriever(
                self.retriever, self.transformer if mode == "llm" else QueryTransformer())
            result = retriever.search(query.strip(), filters={"doc_type": scope} if scope else {})
            result["elapsed"] = time.perf_counter() - started
            result["requested_mode"] = mode
            # Parent content/metadata and diagnostics are retained. Avoid sending
            # all intermediate candidate copies to a browser unnecessarily.
            result.pop("branches", None)
            return result
        finally:
            self.lock.release()


def handler_for(app, origin):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, value):
            payload = json.dumps(value, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            if self.path == "/api/status":
                return self.reply(200, app.status())
            path = unquote(urlsplit(self.path).path)
            relative = "index.html" if path == "/" else path.lstrip("/")
            root = FRONTEND_DIST.resolve()
            target = (root / relative).resolve()
            if not target.is_relative_to(root):
                return self.reply(404, {"error": "Không tìm thấy trang."})
            if not target.is_file():
                if path in {"/", "/index.html"}:
                    return self.reply(503, {"error": "Chưa build React frontend. Chạy npm install và npm run build trong thư mục frontend."})
                return self.reply(404, {"error": "Không tìm thấy trang."})
            payload = target.read_bytes()
            content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if target.suffix == ".js":
                content_type = "text/javascript"
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            if self.path != "/api/search":
                return self.reply(404, {"error": "Không tìm thấy API."})
            # The preview is loopback-only; reject cross-site browser requests.
            if self.headers.get("Origin") not in {None, origin}:
                return self.reply(403, {"error": "Yêu cầu khác nguồn bị từ chối."})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 16384:
                    raise ValueError("Dữ liệu câu hỏi vượt giới hạn.")
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError("Dữ liệu phải là JSON object.")
                self.reply(200, app.search(data))
            except ValueError as exc:
                self.reply(400, {"error": str(exc)})
            except RuntimeError as exc:
                self.reply(503, {"error": str(exc)})
            except Exception:
                self.reply(500, {"error": "Truy xuất thất bại. Kiểm tra mô hình và dịch vụ local."})

        def log_message(self, *args):
            pass
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--manifest", type=Path, default=DATA / "retrieval/e5.json")
    args = parser.parse_args()
    app = Application(args.manifest, args.device)
    Thread(target=app.load, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(app, f"http://127.0.0.1:{args.port}"))
    print(f"Review UI: http://127.0.0.1:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if app.client and app.ready:
            app.client.close()


if __name__ == "__main__":
    main()
