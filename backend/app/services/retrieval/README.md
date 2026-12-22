# Giai đoạn 3: Hybrid Retrieval

Đã có [Giai đoạn 4: Query Transformation](QUERY_TRANSFORMATION.md): LLM viết lại,
tách ý, định tuyến metadata và truy xuất song song. Bật bằng `--query-transform llm`.

Pipeline dùng `*.chunks.json` từ giai đoạn 2: encode child → Qdrant cosine và
BM25 → RRF Top 30 → CrossEncoder Top 6. Không cần chạy lại OCR/chunking.
Hai nhánh lọc metadata **trước khi xếp hạng**. Kết quả có chunk, metadata,
Điều cha nguyên văn và điểm/rank từng bước để kiểm tra dẫn nguồn.

## Cài đặt

Chạy từ thư mục gốc repository. Dùng Python 3.11/3.12 để có wheel tương thích
cho PyTorch và bộ tách từ tiếng Việt; lần chạy đầu tải mô hình từ Hugging Face.

```powershell
py -3.12 -m venv .venv-retrieval
.\.venv-retrieval\Scripts\Activate.ps1
python -m pip install -r backend/requirements-retrieval.txt
```

Môi trường đã thiết lập trong workspace này là `.venv-ml` (Python 3.12), có thể
kích hoạt bằng `.\.venv-ml\Scripts\Activate.ps1` hoặc gọi trực tiếp
`.\.venv-ml\Scripts\python.exe`. Python hệ thống không bị thay đổi.

Qdrant local mặc định nằm trong `backend/data/retrieval/qdrant/`, không cần Docker.
Để dùng server, thêm `--qdrant-url http://localhost:6333` **trước** subcommand;
đặt biến môi trường `QDRANT_API_KEY` nếu server yêu cầu. Không lưu khóa vào Git.
Local chỉ cho một tiến trình mở cùng đường dẫn; dùng server cho nhiều worker.

## Build và tìm kiếm

```powershell
python -X utf8 -m backend.app.services.retrieval.cli build --model BAAI/bge-m3 --manifest backend/data/retrieval/bge.json
python -X utf8 -m backend.app.services.retrieval.cli search --manifest backend/data/retrieval/bge.json 'Điều 15 quy định hội họp tại KTX thế nào?'
python -X utf8 -m backend.app.services.retrieval.cli search --manifest backend/data/retrieval/bge.json --filter doc_id=QD2506 --filter article_number=15 'Hoạt động phải kết thúc lúc nào?'
```

Mặc định: `--branch-k 30 --fusion-k 30 --top-k 6`, RRF k=60,
`BAAI/bge-reranker-v2-m3`, tokenizer `underthesea`. Có thể dùng `--top-k 5`
hoặc `7`; số kết quả thực tế có thể ít hơn khi filter loại hết dữ liệu.
Không tự thay reranker bằng thứ hạng RRF khi mô hình lỗi.
`--tokenizer regex` là chế độ nhẹ để debug, không có tách từ tiếng Việt;
không tự động fallback khi thiếu underthesea.

Trên Windows PowerShell cũ, dùng `--filter key=value` lặp lại như ví dụ trên,
hoặc `--filters-file filters.json`; một số phiên bản shell làm mất dấu nháy
trong JSON truyền trực tiếp qua `--filters`. Giá trị số nguyên và `true/false`
được tự chuyển kiểu để khớp metadata. Không trộn ba cách truyền filter.

`results` chứa tối đa Top K child; `chunk.embedding_text` có tiêu đề và nội dung
để đưa vào bước xây prompt. `parent` giữ đầy đủ Điều, điều kiện và ngoại lệ;
bước xây prompt cần chọn phần ngữ cảnh này theo ngân sách token và không bỏ
các điều kiện liên quan. Metadata cung cấp `source_file`, `pages`, Điều, Khoản.
`dense`, `sparse`, `fused` chỉ phục vụ kiểm tra, không đưa tất cả vào LLM.

Mỗi lần build tạo collection mới; chỉ cập nhật manifest sau khi upload thành công.
Giữ manifest cùng thư mục Qdrant tương ứng để khôi phục được chỉ mục.
Collection cũ được giữ để rollback; quản trị viên có thể xóa sau khi kiểm tra
không manifest nào còn sử dụng. Không tái sử dụng collection cho mô hình khác.

Build mặc định dùng `--overflow window`: chunk vượt giới hạn được đọc qua các
cửa sổ chồng lấn, lấy trung bình vector rồi chuẩn hóa, giữ một vector cho mỗi
child gốc. Không mất nội dung bảng/Khoản. Dùng `--overflow error` để từ chối
chunk dài khi muốn rà soát dữ liệu. Query quá dài luôn bị từ chối.
Reranker mặc định giới hạn **cặp query/passage 1024 token**. Cặp dài được đọc
qua nhiều cửa sổ, lấy điểm cao nhất của các cửa sổ. Nội dung gốc được giữ nguyên.
Cấu hình cửa sổ và PyVi được ghi vào model identity để tránh dùng nhầm cấu hình.

## So sánh embedding trên cùng tập câu hỏi

Ba cấu hình có thể build qua cùng adapter SentenceTransformer:

| Mô hình | Cấu hình đầu vào |
| --- | --- |
| `BAAI/bge-m3` | Không thêm prefix |
| `intfloat/multilingual-e5-base` | Tự thêm `query: ` và `passage: ` |
| `dangvantuan/vietnamese-embedding` | PyVi; giới hạn thực 256 token theo cấu trúc RoBERTa |

Tham khảo model card [BGE-M3](https://huggingface.co/BAAI/bge-m3),
[E5](https://huggingface.co/intfloat/multilingual-e5-base),
[Vietnamese embedding](https://huggingface.co/dangvantuan/vietnamese-embedding),
[reranker](https://huggingface.co/BAAI/bge-reranker-v2-m3) và
[Qdrant query/filter](https://qdrant.tech/documentation/quickstart/).
Chưa tích hợp OpenAI/Cohere API; các mô hình local không phát sinh phí API.

```powershell
python -X utf8 -m backend.app.services.retrieval.cli build --model intfloat/multilingual-e5-base --manifest backend/data/retrieval/e5.json
python -X utf8 -m backend.app.services.retrieval.cli build --model dangvantuan/vietnamese-embedding --manifest backend/data/retrieval/vietnamese.json
python -X utf8 -m backend.app.services.retrieval.cli evaluate --manifest backend/data/retrieval/bge.json backend/data/retrieval/e5.json backend/data/retrieval/vietnamese.json --dataset backend/data/evaluation/retrieval-smoke.jsonl --output backend/data/retrieval/comparison.json
```

Giới hạn token mỗi mô hình khác nhau. Cơ chế cửa sổ cho phép dùng **cùng một
corpus đầy đủ**; báo cáo lưu hash để ngăn so sánh corpus khác nhau.
Không bỏ chunk lỗi riêng ở từng mô hình. Dùng `--revision <commit>` khi build
và `--reranker-revision <commit>` khi search/evaluate để cố định phiên bản.
Query tự dùng cấu hình embedding từ manifest, gồm prefix và giới hạn token.

Dataset JSONL gồm `query`, `filters` tùy chọn và `relevant_parent_ids`.
File `retrieval-smoke.jsonl` có 6 câu dựa trên nội dung corpus hiện tại,
chỉ để kiểm tra luồng hoạt động; chưa phải bộ đánh giá độc lập đầy đủ.
Bổ sung câu hỏi thật, cách diễn đạt lại, mã điều khoản, B1, phòng 4 người
(khi corpus có tài liệu tương ứng), bảng, và câu hỏi dễ nhầm giữa các văn bản.
Gán nhãn mọi Điều liên quan, rà soát độc lập và tách tập chọn cấu hình/test.

Báo cáo tính Recall@K, MRR@K, nDCG@K (nhãn nhị phân) cho dense, BM25,
RRF và reranked, cùng thời gian query trung bình. Mỗi danh sách child được
đổi sang parent và loại trùng trước khi tính metric; số lượng candidate vẫn
được giới hạn theo child. Thời gian query bao gồm encode/retrieve/rerank,
không bao gồm tải mô hình; lần đầu có thể chậm hơn do warmup.
Không suy ra mô hình tốt nhất từ thông số nhà cung cấp hoặc các vector giả.

## Benchmark mô hình thật

```powershell
$env:HF_HOME = Join-Path (Get-Location) 'backend/data/retrieval/hf-cache'
python -X utf8 -u -m backend.app.services.retrieval.benchmark
```

Lệnh cố định commit của ba embedding và reranker, dùng Underthesea thật,
build toàn bộ corpus, warmup trước khi đo, rồi xuất kết quả mỗi mô hình vào
`backend/data/evaluation/reports/comparison.json`. Chỉ mục ở
`backend/data/retrieval/{bge,e5,vietnamese}.json`; lần chạy lại tái sử dụng
chỉ mục nếu corpus và cấu hình trùng khớp. Có thể chỉ chạy một mô hình bằng
`--models e5` hoặc dùng CPU với `--device cpu`.

Tập `retrieval-dev.jsonl` có 18 câu dựa trên tài liệu hiện có, gồm câu hỏi
ngữ nghĩa và tham chiếu Điều/Khoản. Đây là tập phát triển do người triển khai
biên soạn, có giới hạn phạm vi tài liệu qua filter; chưa được gán nhãn độc lập
và không đại diện cho toàn bộ câu hỏi của sinh viên. Báo cáo lưu thứ hạng parent
để kiểm tra nhãn và các trường hợp sai. Không suy rộng chất lượng từ tập này.

Trên Windows, adapter Underthesea tải mô hình từ đường dẫn tạm để tương thích
với thư mục dự án có dấu tiếng Việt. Nếu dùng GPU NVIDIA, cài bản PyTorch CUDA
phù hợp trước khi benchmark theo [hướng dẫn PyTorch](https://pytorch.org/get-started/locally/).

Cache tải mô hình nằm trong dự án. Trên Windows, snapshot đã ghim phiên bản
được staging ở `%TEMP%/utc-rag-model-*` để tránh lỗi đường dẫn dài/Unicode của
thư viện native; dùng hardlink cùng ổ đĩa hoặc bản sao khi khác ổ. Vì vậy ổ
chứa thư mục tạm cũng cần đủ dung lượng cho trọng số. Xóa staging khi không có
tiến trình dùng mô hình sẽ chỉ làm lần chạy sau tạo lại từ cache trong dự án.

## Kiểm thử

```powershell
python -X utf8 -m unittest discover -s backend/tests -v
```

Test cơ chế dùng vector/reranker kiểm soát được, không đo chất lượng ngữ nghĩa.
Test Qdrant local thật chạy khi có `qdrant-client`, nếu thiếu sẽ báo skip.
