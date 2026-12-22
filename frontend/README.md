# Frontend ReactJS

Giao diện dùng React + Vite, kết nối các API `/api/status` và `/api/search` của backend Python.
Yêu cầu Node.js 20.19+ hoặc 22.12+ và môi trường Python đã cài dependency retrieval.

## Chạy cùng backend

Từ thư mục gốc repository, cài dependency và build frontend:

```powershell
cd frontend
npm install
npm run build
cd ..
```

Khởi động LLM local và backend:

```powershell
.\backend\scripts\start_query_llm.ps1 -Background
.\.venv-ml\Scripts\python.exe -X utf8 -m backend.app.preview
```

Mở **http://127.0.0.1:8000**. Backend phục vụ các file trong `frontend/dist`.
Chạy lại `npm run build` sau khi sửa frontend nếu dùng cách này.
Nếu máy thiếu CUDA, thêm `--device cpu` vào lệnh backend.

Qdrant local chỉ cho một tiến trình mở chỉ mục: dừng preview bằng Ctrl+C trước khi
chạy benchmark CLI hoặc tiến trình retrieval khác trên cùng chỉ mục.
Bản preview chỉ dành cho máy local.

## Phát triển giao diện

Giữ backend chạy trên cổng 8000, mở terminal thứ hai:

```powershell
cd frontend
npm run dev
```

Mở **http://127.0.0.1:5173**. Vite cập nhật giao diện khi lưu file và chuyển tiếp
`/api` sang backend. `npm run preview` xem bản build tại cổng 4173, cũng dùng backend 8000.

## Cấu trúc

- `src/App.jsx`: quản lý lượt tra cứu, trạng thái chờ và lỗi.
- `src/components/SearchForm.jsx`: câu hỏi, chế độ xử lý, phạm vi và câu hỏi mẫu.
- `src/components/QueryPlan.jsx`: câu hỏi viết lại, các ý và cảnh báo.
- `src/components/SearchResults.jsx`: đoạn trích, metadata, Điều cha và dữ liệu chẩn đoán.
- `src/components/SystemSidebar.jsx`: trạng thái hệ thống và hướng dẫn.
- `src/api.js`, `src/useSystemStatus.js`: gọi API và cập nhật trạng thái mỗi 10 giây.
- `src/styles.css`: giao diện responsive cho desktop và điện thoại.

Màn hình giữ các chức năng kiểm thử giai đoạn 4: so sánh LLM/rules/câu nguyên bản,
chọn phạm vi tài liệu, xem các ý đã tách, đoạn trích, Điều cha, trang và metadata.
Hệ thống chưa có bước sinh câu trả lời hoặc hội thoại nhiều lượt.

## Kiểm tra

Build frontend trước, sau đó chạy kiểm tra giao diện bằng API giả lập
(không nạp mô hình, không đánh giá chất lượng retrieval):

```powershell
.\.venv-ml\Scripts\python.exe -m pip install -r backend/requirements-preview-dev.txt
.\.venv-ml\Scripts\python.exe -m playwright install chromium
.\.venv-ml\Scripts\python.exe -X utf8 -m unittest backend.tests.test_preview_frontend -v
```

Kiểm thử với backend và LLM thật đang hoạt động tại cổng 8000:

```powershell
.\.venv-ml\Scripts\python.exe -X utf8 backend/scripts/audit_preview.py
```

Ảnh và kết quả kiểm thử thật: `backend/data/evaluation/reports/visual-audit/`.
