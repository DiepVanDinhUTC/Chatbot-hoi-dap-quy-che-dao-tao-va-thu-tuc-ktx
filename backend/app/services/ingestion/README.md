# Chuyển tài liệu sang Markdown

## Giai đoạn 3: làm sạch và metadata

Lệnh chuyển đổi bên dưới đồng thời chạy làm sạch và gắn metadata. Chạy lại để cập nhật
hai tài liệu hiện có; dữ liệu OCR nguồn được giữ nguyên:

```powershell
python -X utf8 backend/app/services/ingestion/convert.py
```

Mỗi đầu vào sinh ba file trong `backend/data/markdown`:

- `.md`: văn bản sạch, giữ bảng HTML và mốc trang.
- `.metadata.json`: metadata tài liệu, cảnh báo và `cleaning.removed_blocks`
  ghi nội dung, trang, tọa độ và lý do xóa để đối chiếu.
- `.sections.json`: toàn bộ nội dung theo cấu trúc Markdown, gồm cả lời dẫn và phụ lục;
  từng phần kế thừa metadata, có `chapter`, `article`, `article_number`, `pages`,
  `document_section`, `scope` và `section_id` duy nhất trong tài liệu.
  ID phụ thuộc thứ tự phần; cần dựng lại chỉ mục khi cấu trúc đầu vào thay đổi.

Thông tin có căn cứ được khai báo theo **tên file đầu vào** trong
[`document_catalog.json`](../../../data/document_catalog.json).
Dùng `--catalog path/to/catalog.json` để chọn catalog khác. Khi gọi Python trực tiếp,
truyền đối tượng tương ứng qua `convert_document(..., document_facts=...)`;
hàm này không tự tải catalog mặc định.

| Trường | Quy ước |
| --- | --- |
| `doc_type` | `quy chế đào tạo`, `nội quy KTX`; `null` khi chưa xác định hoặc tài liệu tổng hợp |
| `issued_date`, `issued_year` | Ngày/năm ban hành, độc lập với thời điểm hiệu lực |
| `effective_date`, `effective_year` | Chỉ khai báo khi có căn cứ; năm được suy ra từ ngày hiệu lực nếu có |
| `status` | `còn hiệu lực`, `đã thay thế`, hoặc `chưa xác minh` |
| `source_url` | URL HTTP(S) của văn bản nguồn; thiếu nguồn thì `null`, không dùng URL ảnh OCR có chữ ký tạm thời |
| `status_verified_at`, `evidence` | Ngày kiểm tra và căn cứ; bắt buộc khi xác nhận tình trạng văn bản |
| `replaced_by` | Mã văn bản thay thế nếu đã xác định |
| `chapter`, `article`, `article_number` | Lấy từ cấu trúc nhận diện được; cấp tài liệu là `null`, không suy đoán chương bị OCR thiếu |

`section_types` ánh xạ **nguyên văn tiêu đề Phần/Phụ lục** sang loại tài liệu,
chỉ áp dụng trong phần đó. Catalog hiện phân loại riêng Phần 2.1 của sổ tay
là `quy chế đào tạo`; không áp loại này cho toàn bộ sổ tay.

QĐ 2506 có hiệu lực từ ngày ký 23/10/2024 theo Điều 2, nhưng chưa xác minh tình trạng
hiện tại. Bìa sổ tay ghi 2023 không chứng minh năm hiệu lực của từng quy định.
Cả hai chưa có URL văn bản gốc được xác minh trong dữ liệu dự án.
Các trường thiếu được ghi trong `metadata_warnings`.

Hàm `latest_verified_documents(documents, doc_type, 2026)` trong `metadata.py`
lọc loại tài liệu, tình trạng đã xác minh, URL và căn cứ, năm hiệu lực <= 2026,
rồi chọn năm hiệu lực lớn nhất; giữ tất cả văn bản đồng hạng.
Đây là tiện ích lọc cho bước truy xuất sau này, chưa phải endpoint chatbot.
Hàm không tự tra cứu tình trạng pháp lý trên mạng hay tái dựng hiệu lực lịch sử;
bên gọi phải kiểm tra độ mới của `status_verified_at` và độ đầy đủ của catalog.
Với catalog hiện tại, kết quả “mới nhất còn hiệu lực” rỗng vì chưa đủ căn cứ.

Làm sạch loại nhãn con dấu/watermark/header/footer, số trang tại lề,
chân trang `STSV * N`/`N * STSV`, và block text ngắn trùng trên ít nhất ba trang
ở cùng lề khi có tọa độ và chiều cao trang. Không xóa chỉ vì văn bản lặp trong thân bài,
không sửa ô bảng hoặc xóa từ chung như “ĐẠI HỌC”. Dấu mộc lẫn vào chữ mà OCR không
gắn nhãn vẫn cần đối chiếu bản scan; bước này không xử lý điểm ảnh hay khôi phục chữ mờ.

Pipeline tiền xử lý có một điểm chạy duy nhất là `convert.py`.
Dùng `.sections.json` làm đầu vào cho bước chia chunk/embedding tiếp theo;
file này giữ cả nội dung ngoài Điều và metadata từng Phần. Bước tiền xử lý
hiện tại chưa chia child chunk theo Khoản hoặc tạo embedding.

## Chạy với dữ liệu hiện có

Từ thư mục gốc dự án:

```powershell
python -X utf8 backend/app/services/ingestion/convert.py
```

Hoặc từ thư mục `backend/app/services/ingestion`:

```powershell
python -X utf8 convert.py
```

Không truyền tham số: tìm tất cả PaddleOCR JSON trong
`backend/data/chunks/parsed_json` và PDF/DOCX/JSON trong `backend/data/raw`.
Các đường dẫn mặc định được tính theo vị trí mã nguồn, không phụ thuộc thư mục chạy.

Kết quả UTF-8 nằm trong `backend/data/markdown`:

- `<tên tài liệu>.md`: nội dung Markdown, có mốc `<!-- page: N -->`.
- `<tên tài liệu>.metadata.json`: nguồn, engine, số trang, số block, số bảng có nội dung và cảnh báo.
- `<tên tài liệu>.sections.json`: nội dung theo phần/Điều và metadata kế thừa cho bước truy xuất.

Ví dụ chuyển riêng một file hoặc một thư mục:

```powershell
python -X utf8 backend/app/services/ingestion/convert.py backend/data/chunks/parsed_json/sotaysinhvienk64.json
python -X utf8 backend/app/services/ingestion/convert.py backend/data/raw --output-dir backend/data/markdown
```

Chạy lại sẽ cập nhật kết quả có cùng tên. Những đầu vào trùng tên gốc
(ví dụ `quyche.pdf` và `quyche.docx`) phải chuyển riêng vào các thư mục đầu ra khác nhau.

## PDF, PDF scan và DOCX

JSON đã được PaddleOCR nhận dạng nên không cần cài thêm thư viện.
Để đọc trực tiếp PDF/DOCX, cài nhóm phụ thuộc tùy chọn từ thư mục gốc:

```powershell
python -m pip install -r backend/requirements-ingestion.txt
python -X utf8 backend/app/services/ingestion/convert.py backend/data/raw/quyche.pdf
python -X utf8 backend/app/services/ingestion/convert.py backend/data/raw/quyche-scan.pdf --force-ocr
python -X utf8 backend/app/services/ingestion/convert.py backend/data/raw/quyche.docx
```

Docling đọc bố cục và tái dựng bảng PDF với `TableFormerMode.ACCURATE`,
bật đối sánh ô (`do_cell_matching`). EasyOCR nhận dạng tiếng Việt và tiếng Anh
(`vi`, `en`), chạy CPU. Mặc định OCR các vùng ảnh cần nhận dạng;
`--force-ocr` yêu cầu OCR toàn trang kể cả khi PDF có lớp văn bản.
DOCX dùng backend cấu trúc của Docling, không cần OCR văn bản gốc.
Ảnh scan nhúng bên trong DOCX không được OCR riêng bởi luồng này;
hãy xuất sang PDF rồi dùng `--force-ocr` nếu tài liệu chỉ chứa ảnh.

Lần chạy PDF đầu tiên có thể cần Internet để tải model Docling/EasyOCR.
Nếu engine báo chuyển đổi không đầy đủ, file đó được báo lỗi và không xuất Markdown mới;
các tài liệu còn lại vẫn được xử lý, lệnh trả mã lỗi 1.

## Quy tắc bảo toàn cấu trúc

- Nhận diện không phân biệt hoa/thường: `# CHƯƠNG I ...`, `## Điều 1. ...`.
- Khoản có dạng `1.` / `1)` / `Khoản 1` bên trong Điều được xuất thành `### ...`;
  ngữ cảnh Điều được giữ qua ngắt trang. Danh sách ngoài Điều không tự động thành Khoản.
- Giữ các tiêu đề khác của sổ tay (Phần, Phụ lục, tiêu đề mục), không tự tạo Chương/Điều thiếu trong OCR.
- Giữ thứ tự `block_order` do PaddleOCR cung cấp và ngắt dòng của từng block.
- Bảng HTML được giữ nguyên trong Markdown để bảo toàn hàng/cột và `rowspan`/`colspan`.
  Không chuyển bảng có ô gộp sang bảng dấu `|`, vì định dạng đó không hỗ trợ ô gộp.
- Bỏ các block nhiễu như dấu, đầu/chân trang và số trang do OCR gắn nhãn.
- Bảng OCR rỗng được ghi cảnh báo trong metadata, màn hình và comment Markdown theo trang;
  không suy đoán nội dung bảng. Bảng bị chia qua hai trang được giữ tách riêng để tránh ghép nhầm hàng.

Kết quả hiện tại:

| Tài liệu | Trang | Bảng có nội dung | Bảng rỗng cần kiểm tra |
| --- | ---: | ---: | --- |
| QD2506 | 14 | 1 | Trang 14 |
| sotaysinhvienk64 | 88 | 12 | Trang 86 |

Đây là số trang theo thứ tự JSON (bắt đầu từ 1), có thể khác số in trên trang.
Chuyển đổi giữ cấu trúc đã có trong JSON, không khôi phục được chữ/ô mà OCR nguồn chưa nhận dạng.
Các ảnh minh họa rỗng không có nội dung văn bản trong JSON cũng không được dựng lại từ file JSON.

## Kiểm thử

```powershell
python -X utf8 -m unittest discover -s backend/tests -v
```

Kiểm thử DOCX thực tế có bảng gộp ô chạy khi đã có Docling và python-docx;
các kiểm thử JSON/Markdown chỉ dùng thư viện chuẩn.
Nhánh PDF OCR cần EasyOCR và model; chưa kiểm thử trực tiếp với PDF scan của dự án.

Tài liệu API: [Docling pipeline options](https://docling-project.github.io/docling/reference/pipeline_options/),
[Docling table export](https://docling-project.github.io/docling/reference/docling_document/).
