# Chatbot-hoi-dap-quy-che-dao-tao-va-thu-tuc-ktx

Chuyển PaddleOCR JSON, PDF/PDF scan và DOCX sang Markdown:

```powershell
python -X utf8 backend/app/services/ingestion/convert.py
```

Kết quả: `backend/data/markdown/`. Xem [hướng dẫn xử lý tài liệu](backend/app/services/ingestion/README.md)
để cài OCR tiếng Việt, chọn đầu vào và kiểm tra cảnh báo bảng thiếu nội dung.

Giai đoạn 3 đã tích hợp vào lệnh trên: làm sạch nhiễu có nhật ký và xuất metadata
cấp tài liệu/cấp Điều (`.metadata.json`, `.sections.json`). Căn cứ metadata được
quản lý trong [catalog tài liệu](backend/data/document_catalog.json); trường chưa
xác minh được giữ rõ ràng để tránh lọc nhầm quy định “mới nhất còn hiệu lực”.
