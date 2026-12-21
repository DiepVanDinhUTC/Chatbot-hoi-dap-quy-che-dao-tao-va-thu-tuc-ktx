# Kết quả kiểm chứng Hybrid Retrieval

Đã chạy mô hình thật trên GPU NVIDIA GeForce RTX 5050 Laptop GPU 8 GB,
Python 3.12.16, PyTorch 2.10.0+cu128. Số liệu đầy đủ, phiên bản thư viện,
commit mô hình và thứ hạng từng câu hỏi nằm trong
[comparison.json](reports/comparison.json).

## Phương pháp

- Corpus đầy đủ: **201 parent, 398 child**, từ hai tài liệu đã xử lý.
- Cùng một corpus và 18 câu hỏi trong [retrieval-dev.jsonl](retrieval-dev.jsonl).
- Dense và BM25/Underthesea lấy tối đa 30 child mỗi nhánh; RRF k=60 lấy 30;
  `BAAI/bge-reranker-v2-m3` chọn tối đa 6 child.
- Tính metric nhị phân ở cấp parent, loại trùng trong từng danh sách child.
  Thời gian bao gồm encode query, Dense, BM25, RRF và rerank; có warmup,
  không tính thời gian tải/nạp mô hình.
- Ghim commit cho cả ba embedding và reranker; báo cáo lưu hash corpus.
- E5 dùng đúng prefix query/passage; Vietnamese Embedding dùng PyVi.
  Chunk dài được xử lý qua cửa sổ, không bỏ tài liệu hoặc cắt mất phần cuối.

## Kết quả trên tập phát triển

| Embedding | MRR@6 Dense | MRR@6 RRF | MRR@6 sau rerank | Trung bình giây/câu | Build chỉ mục, giây |
| --- | ---: | ---: | ---: | ---: | ---: |
| BGE-M3 | 1,0000 | 1,0000 | 0,9722 | 1,714 | 27,90 |
| Multilingual E5 Base | 0,7685 | 0,9444 | 0,9722 | 1,916 | 11,66 |
| Vietnamese Embedding | 0,9444 | 0,9722 | 0,9722 | 1,512 | 12,16 |

Recall@6 sau rerank đạt **1,0000** và nDCG@6 đạt **0,9795** ở cả ba cấu hình.
BM25 riêng đạt Recall/MRR/nDCG@6 bằng 1,0000 trên tập này.
Không diễn giải Recall@6 = 100% thành độ chính xác trả lời của LLM.

E5 cải thiện MRR từ 0,7685 lên 0,9722 sau hybrid + rerank. Với BGE-M3,
reranker lại làm giảm MRR so với Dense/RRF trên tập phát triển này.
Câu hỏi “Khoản 11 Điều 7 ... nuôi động vật” được reranker ưu tiên bảng xử phạt
trong `QD2506_S0041:parent` trước đúng Điều 7 (`QD2506_S0016:parent`).
Bảng có nội dung liên quan nhưng không phải điều khoản được yêu cầu trực tiếp.
Điều 7 vẫn có trong Top 6. Nhãn được giữ nguyên; không sửa nhãn để nâng điểm.
Khi đã biết điều khoản cần tra cứu, dùng metadata filter `article_number`
và `clause_number` để giới hạn chính xác phạm vi.

Phần lớn độ trễ nằm ở reranker: trung bình khoảng 1,47–1,87 giây/câu;
Dense chỉ khoảng 0,038–0,056 giây/câu. Chênh lệch thời gian giữa các pipeline
còn phụ thuộc độ dài những candidate được từng embedding chọn.

Giữ cấu hình mặc định BGE-M3 để có baseline Dense mạnh trên tập phát triển.
Vietnamese Embedding là cấu hình nhanh nhất trong lần đo này. Tập 18 câu quá
nhỏ để kết luận một mô hình tốt nhất cho toàn bộ câu hỏi sinh viên.

## Những vấn đề đã xử lý khi chạy thực

- Cài Python 3.12 riêng tại `.venv-ml`, không thay Python hệ thống.
- Cài PyTorch CUDA, Underthesea, PyVi, SentencePiece và các thư viện truy xuất.
- Sửa Underthesea/CRFsuite không mở được model từ đường dẫn tiếng Việt.
- Xử lý giới hạn đường dẫn Windows bằng cache có đường dẫn mở rộng và staging
  snapshot local tại thư mục tạm ngắn; tránh tải lại trọng số khi chạy search.
- Vietnamese Embedding khai báo 512 token trong export nhưng cấu trúc RoBERTa
  chỉ có 258 vị trí. Adapter giới hạn thực ở 256 token và dùng cửa sổ cho
  phần còn lại. Cấu hình này được ghi vào identity của chỉ mục.
- Reranker đọc cả những cửa sổ phía cuối chunk, lấy điểm cao nhất; embedding
  lấy trung bình vector cửa sổ rồi chuẩn hóa, giữ nguyên ID/nội dung gốc.
- Lưu đủ ba collection Qdrant và ba manifest; ghi ví dụ kết quả có dẫn nguồn
  tại `backend/data/retrieval/{bge,e5,vietnamese}-example.json`.

## Giới hạn của số liệu

Đây là tập phát triển do người triển khai biên soạn từ corpus hiện có,
có nhiều câu hỏi ghi rõ Điều/Khoản và filter theo tài liệu. Tập này chưa được
gán nhãn độc lập, chưa có holdout và không bao phủ câu hỏi ngoài phạm vi dữ liệu.
Số liệu kiểm chứng pipeline và so sánh cấu hình trên tập này; chưa chứng minh
chất lượng trên câu hỏi thực tế chưa thấy hoặc khả năng từ chối câu không có
bằng chứng. Bước sinh câu trả lời của LLM chưa nằm trong benchmark truy xuất.

## Kiểm chứng cuối

- Bộ test: 47 test được thu thập trong môi trường retrieval, **46 đạt**;
  test DOCX được skip vì môi trường này không cài Docling. Test DOCX đã được
  chạy riêng bằng Python hệ thống có Docling và **đạt**.
- Đã nạp lại chỉ mục từ đĩa và tìm kiếm với `HF_HUB_OFFLINE=1`.
  Câu hỏi về giờ kết thúc hội họp trả Top 1 đúng Khoản 3 Điều 15, nội dung 22h.
- Filter tài liệu, Điều 7, Khoản 11 trả đúng duy nhất
  `QD2506_S0016:child:0012`; có metadata trang [4, 5] và Điều cha đầy đủ.
- Cú pháp `--filter key=value` đã được thử trực tiếp trên PowerShell của máy,
  tránh lỗi mất dấu nháy khi truyền JSON qua shell cũ.
- Ba báo cáo cùng hash corpus và đủ 398 child/18 câu mỗi mô hình;
  biên dịch module và `git diff --check` đều đạt.

## Chạy lại

Từ thư mục gốc, dùng môi trường đã cài:

```powershell
.\.venv-ml\Scripts\python.exe -X utf8 -u -m backend.app.services.retrieval.benchmark
```

Lần chạy lại dùng chỉ mục nếu corpus và model identity khớp; số liệu build
được ghi `null` khi tái sử dụng chỉ mục. Cache và Qdrant nằm trong
`backend/data/retrieval/`, đã được loại khỏi Git; báo cáo trong thư mục này
được giữ để review. Xem thêm [hướng dẫn](../../app/services/retrieval/README.md).
