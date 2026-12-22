# Giai đoạn 4: Query Transformation

Luồng mới: **câu hỏi gốc → LLM rewrite/expansion/decomposition/intent →
Hybrid Retrieval song song theo ý → ưu tiên năm hiệu lực → gộp child và Điều cha**.
Sử dụng lại manifest và Qdrant ở giai đoạn 3, không cần build lại chỉ mục.

## Cấu hình local đã chuẩn bị cho workspace

Workspace dùng **Qwen2.5-3B-Instruct Q4_K_M** và **llama.cpp b13578 Vulkan**.
Model/runtime lưu ở `backend/data/retrieval/llm/` (được loại khỏi Git).
Script setup ghim revision và kiểm tra SHA256 do nguồn tải công bố; không cài
dịch vụ hệ thống. Nguồn: [GGUF model card](https://huggingface.co/bartowski/Qwen2.5-3B-Instruct-GGUF)
và [llama.cpp server](https://github.com/ggml-org/llama.cpp/tree/master/tools/server).

Từ thư mục gốc dự án, các lệnh sau cài/chạy lại được cấu hình:

```powershell
# Chỉ cần lần đầu, hoặc để kiểm tra/tải lại tài nguyên bị thiếu:
.\.venv-ml\Scripts\python.exe -X utf8 backend/scripts/setup_query_llm.py

# Giữ terminal này mở; dùng terminal khác để tìm kiếm/đánh giá:
.\backend\scripts\start_query_llm.ps1

# Hoặc khởi động nền, không bật cửa sổ:
.\backend\scripts\start_query_llm.ps1 -Background
```

Chọn một cách khởi động. Với tiến trình chạy ở terminal, dùng Ctrl+C để dừng.
Ở chế độ nền, PID nằm tại `backend/data/retrieval/llm/server.pid`; log tại
`server.stdout.log` và `server.stderr.log` trong cùng thư mục. Không tự khởi
động lại sau reboot. Server chỉ lắng nghe loopback `127.0.0.1:8081`.

`backend/config/query-llm.json` lưu sẵn model alias, endpoint
`http://127.0.0.1:8081/v1` và timeout 90 giây. CLI đọc file khi bật chế độ
`llm`; biến môi trường và tham số CLI ghi đè cấu hình này. Dùng
`--llm-config <file.json>` để đổi cấu hình. Không đặt khóa API trong JSON.
File local cũng bật `structured_output: true`: ràng buộc JSON schema và enum
để mô hình không trả nhãn intent dạng chuỗi ghép. Với endpoint chỉ hỗ trợ JSON
mode, bỏ tùy chọn này hoặc đặt `false`; kiểm tra Python vẫn được giữ nguyên.
Kết quả chạy LLM và browser thật: [báo cáo audit](../../../data/evaluation/VISUAL_AUDIT.md).

```powershell
.\.venv-ml\Scripts\python.exe -X utf8 -m backend.app.services.retrieval.cli plan --query-transform llm --strict-transform 'Em nợ 4 tc thì có bị đuổi học với mất phòng KTX không?'
.\.venv-ml\Scripts\python.exe -X utf8 -m backend.app.services.retrieval.query_benchmark
```

Script khởi động chọn `Vulkan1` (RTX 5050 trên máy này), context 4096 và một
slot để hạn chế VRAM. Trên máy khác, xem `llama-server.exe --list-devices`
và truyền `-GpuDevice Vulkan0` nếu cần. Benchmark dùng E5 Base và reranker
đã ghim revision để chừa VRAM cho LLM trên GPU 8 GB; không tạo lại chỉ mục.

Benchmark lưu báo cáo tại `backend/data/evaluation/reports/query-transformation.json`.
Nó gọi LLM thật với strict mode, đo JSON/intent/số ý/giữ điều kiện số, rồi so sánh
retrieval bật/tắt transformation trên **cùng các câu có nhãn và kế hoạch hợp lệ**.
Lỗi kế hoạch và các câu bị loại khỏi so sánh được ghi rõ. Retrieval tái sử dụng
kế hoạch vừa sinh, nên thời gian lập kế hoạch và thời gian retrieval được báo
riêng. Dataset phát triển chưa có gán nhãn độc lập; không coi các metric này là
độ chính xác trả lời. Dùng `--plans-only` để chỉ đánh giá LLM, không nạp mô hình
retrieval. Dùng `--dataset backend/data/evaluation/retrieval-dev.jsonl` để đo thêm
trên tập giai đoạn 3 (tập này không có nhãn intent/decomposition chuyên biệt).

## Cấu hình LLM

Adapter dùng HTTP chuẩn Python, không cần cài thêm SDK. Hỗ trợ endpoint
`/v1/chat/completions` có JSON mode, chẳng hạn
[Ollama OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility).
Chuẩn bị một mô hình instruction tiếng Việt ở server LLM của bạn, rồi đặt đúng
tên mô hình đang có. Ví dụ PowerShell, sau khi kích hoạt `.venv-ml`:

```powershell
$env:QUERY_LLM_BASE_URL = 'http://localhost:11434/v1'
$env:QUERY_LLM_MODEL = '<ten-mo-hinh-da-cai-tren-server>'
python -X utf8 -m backend.app.services.retrieval.cli plan --query-transform llm 'Em nợ 4 tc thì có bị đuổi học với mất phòng KTX không?'
```

`plan` chỉ gọi LLM, không tải embedding/reranker hoặc mở Qdrant. Endpoint mặc
định khi không có file cấu hình là Ollama local. Nếu endpoint yêu cầu xác thực, đặt `QUERY_LLM_API_KEY`
trong môi trường; không ghi khóa vào mã nguồn. Câu hỏi được gửi tới endpoint
đã cấu hình. Cũng có thể truyền `--llm-base-url`, `--llm-model`,
`--llm-timeout 30` qua CLI. Không tự tải mô hình LLM hay tự đổi sang dịch vụ cloud.

## Viết lại và tách câu hỏi

LLM trả JSON có `rewritten_query` và tối đa 4 `subqueries`. Mỗi ý có `question`,
`intent` và tối đa 2 cụm `expansions` để tìm từ đồng nghĩa. Cụm mở rộng được
nối vào câu hỏi tìm kiếm trước cả dense, BM25 và reranker; mỗi ý chạy một lần
Hybrid Retrieval. Không lấy câu trả lời do LLM tạo làm bằng chứng.

Với câu hỏi ví dụ trên, kế hoạch mong đợi:

| Câu hỏi độc lập | Intent | Bộ lọc tự động |
| --- | --- | --- |
| Nợ 4 tín chỉ có bị cảnh báo học vụ hoặc buộc thôi học không? | `education` | `doc_type=quy chế đào tạo` |
| Nợ 4 tín chỉ ảnh hưởng thế nào đến quyền tiếp tục ở ký túc xá? | `dormitory` | `doc_type=nội quy KTX` |

Prompt yêu cầu giữ phủ định, số liệu, mã văn bản và điều kiện chung trong từng
ý liên quan. Bộ kiểm tra giới hạn schema, độ dài, số ý và phát hiện mất số liệu.
Đây là kiểm tra cấu trúc, chưa chứng minh được toàn bộ tính tương đương ngữ
nghĩa: cần đánh giá kế hoạch LLM với câu hỏi thực tế trước khi dùng rộng rãi.
Câu hỏi gốc luôn được lưu trong kết quả để đối chiếu.

## Truy xuất và định tuyến

```powershell
python -X utf8 -m backend.app.services.retrieval.cli search --manifest backend/data/retrieval/bge.json --query-transform llm 'Em nợ 4 tc thì có bị đuổi học với mất phòng KTX không?'
python -X utf8 -m backend.app.services.retrieval.cli search --manifest backend/data/retrieval/bge.json --query-transform llm --filter effective_year=2024 'Điều kiện tiếp tục ở KTX?'
```

`education` và `dormitory` ánh xạ đúng các giá trị metadata đang dùng trong
catalog. `unknown` không tự thêm `doc_type`. Bộ lọc áp dụng trước xếp hạng ở
cả Qdrant và BM25. Filter do người dùng truyền được giữ nguyên, kể cả khi
mâu thuẫn với intent suy ra; kết quả có cảnh báo để kiểm tra. Nếu hết dữ liệu,
trả rỗng và báo ý chưa tìm được bằng chứng, không tự bỏ filter để lấy dữ liệu khác.

Tối đa `--query-workers 4` worker chạy các ý song song. Embedding và reranker
dùng chung instance có khóa để tránh đồng thời sửa trạng thái mô hình/GPU;
các bước đọc Qdrant và tính BM25 có thể chạy chồng nhau. Muốn chạy nhiều
tiến trình độc lập, dùng Qdrant server theo hướng dẫn giai đoạn 3.

Trong mỗi ý, giữ `fusion_k` ứng viên đã rerank rồi áp dụng ưu tiên nhẹ:
`selection_score = 1 / (rrf_k + rerank_position) + recency_bonus`.
Bonus tuyến tính giữa năm nhỏ nhất/lớn nhất trong ứng viên cùng ý, tối đa
`--recency-weight 0.002` (mặc định; đặt `0` để tắt). Năm thiếu, ở tương lai,
hoặc văn bản có trạng thái `đã thay thế` không nhận bonus. Nếu có filter
`effective_year` rõ ràng thì tắt bonus. Không loại bằng chứng chỉ vì thiếu năm.

Đây là ưu tiên khi tìm kiếm, **không phải xác nhận văn bản còn hiệu lực**.
Catalog hiện có KTX năm 2024 nhưng chưa xác minh trạng thái; phần đào tạo
chưa xác minh năm hiệu lực. Không dùng năm xuất bản sổ tay làm năm hiệu lực.

Gộp kết quả bằng cách lần lượt lấy một child từ mỗi ý, khử trùng theo child ID,
giữ `subquery_indices`, metadata và Điều cha để xây prompt về sau. Tổng số child
cuối cùng giới hạn bởi `top_k`; nên đặt `top_k` ít nhất bằng số ý. Kết quả
bao gồm `transformation` (kế hoạch, filters, cảnh báo), `branches` (từng lần
Hybrid Retrieval), `results` (ngữ cảnh hợp nhất). Các trường `dense`, `sparse`,
`fused` ở cấp ngoài là RRF giữa các ý, phục vụ giao diện đánh giá hiện có.
`timings.total` là thời gian thực; thời gian từng stage là tổng các nhánh và
có thể lớn hơn thời gian thực do song song/chờ khóa mô hình.

## Chế độ lỗi và tương thích

CLI mặc định `--query-transform off` để giữ hành vi và benchmark giai đoạn 3.
Chọn `llm` để bật đầy đủ giai đoạn 4. Timeout, JSON sai hoặc output bị cắt
sẽ fallback có cảnh báo sang mở rộng viết tắt theo từ điển. Fallback giữ toàn
bộ câu hỏi, không tự tách ý/định tuyến. `--strict-transform` đổi thành lỗi để
phát hiện cấu hình LLM hoặc đo chất lượng mà không trộn fallback.
Lỗi embedding/Qdrant/reranker vẫn được báo lỗi.

Có thể chạy chế độ nhẹ `rules` khi chưa có LLM:

```powershell
python -X utf8 -m backend.app.services.retrieval.cli plan 'KTX có xét số tc nợ trong ctđt không?'
```

Các viết tắt được thay ở ranh giới từ, không thay chuỗi nằm trong từ khác.
Chế độ này chỉ kiểm tra chuẩn hóa viết tắt, không thay cho LLM.

## Kiểm thử và đánh giá

```powershell
python -X utf8 -m unittest discover -s backend/tests -v
python -X utf8 -m backend.app.services.retrieval.cli evaluate --manifest backend/data/retrieval/bge.json --dataset backend/data/evaluation/retrieval-dev.jsonl --query-transform llm --strict-transform --output backend/data/retrieval/transformed-dev.json
```

So sánh với lần chạy cùng dataset có `--query-transform off`. Báo cáo lưu
mode/model, trọng số năm và kế hoạch/cảnh báo từng câu. Đánh giá parent relevance
cũ vẫn dùng được; cần bổ sung nhãn cho cả hai intent của các câu đa ý để đo
khả năng bao phủ. Unit test dùng kế hoạch LLM kiểm soát được, kiểm tra JSON,
fallback, HTTP adapter, truy xuất song song, routing, khử trùng, filter, năm hiệu
lực và dẫn nguồn. Các test này chưa đo chất lượng ngôn ngữ của mô hình LLM thật.
