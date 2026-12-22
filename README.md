# Chatbot-hoi-dap-quy-che-dao-tao-va-thu-tuc-ktx

Đã có [giao diện ReactJS + Vite](frontend/README.md): chạy phát triển tại
`http://127.0.0.1:5173`, hoặc build frontend để backend phục vụ tại `http://127.0.0.1:8000`.
Xem [kết quả chạy thử và thiếu sót còn lại](backend/data/evaluation/VISUAL_AUDIT.md).

Giai đoạn 4 — **Query Transformation**: LLM chuẩn hóa viết tắt, mở rộng/tách câu
hỏi, truy xuất song song theo `doc_type` và gộp ngữ cảnh có ưu tiên `effective_year`.
Xem [cấu hình LLM, chạy thử và kiểm thử](backend/app/services/retrieval/QUERY_TRANSFORMATION.md).

Giai đoạn 3 — truy xuất lai: **Qdrant Dense + BM25 tiếng Việt → RRF Top 30
→ Cross-Encoder Top 6**, có lọc metadata và công cụ so sánh embedding.
Xem [hướng dẫn cài đặt, build, search và đánh giá](backend/app/services/retrieval/README.md).
Đã có [kết quả benchmark mô hình thật trên GPU](backend/data/evaluation/REPORT.md).

Giai đoạn 2 — chia chunk theo Chương → Điều → Khoản và chuẩn bị chỉ mục:

```powershell
python -X utf8 backend/app/services/ingestion/build_index.py
```

Đầu vào là `.sections.json` của bước chuyển đổi; đầu ra tại
`backend/data/chunks/structured/` gồm parent toàn Điều, child từng Khoản và bảng HTML
nguyên vẹn. Có bộ máy tìm kiếm vector trả về parent, lưu/tải chỉ mục và lọc metadata.
Vector thực được tạo khi cấu hình `--embedder` và `--model-id`;
lệnh mặc định chỉ xuất chunks và đầu vào embedding.
Xem [hướng dẫn chunking và indexing](backend/app/services/ingestion/README.md#giai-đoạn-2-chunking-và-indexing).

Chuyển PaddleOCR JSON, PDF/PDF scan và DOCX sang Markdown:

```powershell
python -X utf8 backend/app/services/ingestion/convert.py
```

Kết quả: `backend/data/markdown/`. Xem [hướng dẫn xử lý tài liệu](backend/app/services/ingestion/README.md)
để cài OCR tiếng Việt, chọn đầu vào và kiểm tra cảnh báo bảng thiếu nội dung.

Tiền xử lý đã tích hợp vào lệnh trên: làm sạch nhiễu có nhật ký và xuất metadata
cấp tài liệu/cấp Điều (`.metadata.json`, `.sections.json`). Căn cứ metadata được
quản lý trong [catalog tài liệu](backend/data/document_catalog.json); trường chưa
xác minh được giữ rõ ràng để tránh lọc nhầm quy định “mới nhất còn hiệu lực”.
