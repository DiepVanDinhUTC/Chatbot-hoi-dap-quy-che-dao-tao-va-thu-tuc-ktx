# Chạy thử trực quan — 22/12/2026

Đã chạy hệ thống local với LLM thật và kiểm thử qua Chromium. Giao diện có thể
mở tại **http://127.0.0.1:8000** khi tiến trình preview đang hoạt động.
Đây là bản kiểm thử truy xuất giai đoạn 4, chưa phải chatbot sinh câu trả lời.

## Môi trường và bằng chứng

- RTX 5050 Laptop 8 GB; LLM Qwen2.5-3B-Instruct Q4_K_M, llama.cpp b13578 Vulkan.
- LLM loopback: `http://127.0.0.1:8081/v1`, alias `qwen2.5-3b-instruct-q4_k_m`.
- Corpus: 398 child, 201 parent; embedding E5 Base và BGE reranker đã ghim revision.
- Chromium thật, viewport desktop 1440×1000 và mobile 390×844.
- 12 câu hỏi phát triển: 10 có nhãn nguồn, 2 câu ngoài phạm vi/mơ hồ.
- 22 lượt truy xuất thật qua UI: 10 câu chạy cả nguyên bản/LLM và 2 câu chạy LLM.
- [Kết quả từng lượt và các kiểm tra UI](reports/visual-audit/results.json).
- [Desktop ban đầu](reports/visual-audit/desktop-empty.png),
  [câu đa ý sau sửa hiển thị](reports/visual-audit/mixed-debt-current.png),
  [mobile](reports/visual-audit/mobile-empty.png),
  [mobile có kết quả](reports/visual-audit/mobile-results.png),
  [trạng thái lỗi](reports/visual-audit/mobile-error.png).

## Thiếu sót còn lại, theo mức ưu tiên

| Ưu tiên | Tái hiện và ảnh hưởng | Hướng xử lý |
| --- | --- | --- |
| P1 | **Routing làm mất nguồn B1.** Câu “Có B1 rồi thì em có được miễn học ngoại ngữ không?” có đúng nguồn `sotaysinhvienk64_S0042:parent` khi truy xuất nguyên bản; chế độ LLM chọn `education` và lọc `doc_type=quy chế đào tạo`, trong khi đoạn này chưa được phân loại. Recall của câu giảm từ 1 xuống 0. | Rà soát và bổ sung phân loại các phần sổ tay có căn cứ; cập nhật chunks/manifest/Qdrant đồng bộ, kiểm thử lại các câu đã biết. Không tự gán năm hiệu lực. |
| P1 | **Còn bỏ ý của câu đa ý.** Câu hỏi về số tín chỉ tối thiểu và giấy tờ nhận phòng chỉ còn ý tín chỉ trong lượt UI đã ghi nhận, bỏ miền KTX. | Đánh giá mô hình/prompt trên tập đa ý lớn hơn; kiểm tra mức bao phủ trước khi áp dụng bộ lọc theo ý. |
| P1 | **Chưa có cơ chế nhận biết thiếu bằng chứng/ngoài phạm vi.** “Ngày mai trời có mưa không?” được phân loại `unknown` nhưng vẫn nhận 6 đoạn quy chế không liên quan; “Em bị phạt thì sao?” còn bị suy diễn thành ngữ cảnh đào tạo. | Tách `unknown` do thiếu thông tin và câu ngoài miền; yêu cầu làm rõ hoặc từ chối khi không có bằng chứng phù hợp. Không dùng Top K như bằng chứng câu hỏi đã được trả lời. |
| P1 trước khi dùng làm chatbot | **Chưa có bước sinh câu trả lời có dẫn nguồn và kiểm tra đủ điều kiện.** Hiện mới trả đoạn văn/Điều cha; nguồn trong Top 6 không đồng nghĩa với bằng chứng đủ cho kết luận, chẳng hạn câu hỏi nợ 4 tín chỉ. | Thực hiện bước tổng hợp câu trả lời và kiểm chứng nguồn ở giai đoạn sau; giữ khả năng nói chưa đủ thông tin. |
| P2 | Một số đoạn thứ hạng cao ít liên quan; ví dụ ý mất chỗ ở có thể xếp đoạn vệ sinh môi trường trước thủ tục vào/ra KTX. Có nhiều child cùng parent. | Đánh giá lại reranker/merge theo mức liên quan và bao phủ parent; bổ sung nhãn âm. |
| P2 | Năm/tình trạng hiệu lực nhiều văn bản chưa xác minh; chưa có liên kết mở tài liệu gốc tại đúng trang. | Hoàn thiện catalog có bằng chứng, source URL và kiểm tra văn bản thay thế; thêm mở tài liệu gốc. |
| P2 khi triển khai nhiều người | Preview dùng Qdrant local và một lượt xử lý tại một thời điểm; chưa có quản lý hội thoại, streaming hoặc vận hành nhiều worker. | Dùng Qdrant server và xây API/app phục vụ thực tế khi chuyển sang giai đoạn sản phẩm. |

## Đã sửa trong lần chạy thử

1. **Chưa có giao diện/API để thử:** thêm trang local và API nối với retrieval thật,
   có lựa chọn chế độ, phạm vi, câu mẫu, trạng thái mô hình, nguồn và Điều cha.
2. **LLM trả nhãn intent sai định dạng:** prompt cũ chứa chuỗi
   `education|dormitory|unknown`, bị mô hình sao chép nguyên văn. Ban đầu chỉ
   **3/12** kế hoạch hợp lệ. Đã sửa ví dụ và bật JSON schema với enum trên
   endpoint local; lượt cuối **12/12** kế hoạch hợp lệ.
3. **Trộn nguyên nhân học vụ với intent nội trú:** bổ sung chỉ dẫn phân loại
   từng câu hỏi con. Lượt lập kế hoạch cuối đạt intent match **10/12**, số ý
   theo nhãn **10/12**. Vẫn còn các lỗi nội dung nêu trên.
4. **Thông báo/cách đọc nguồn:** Việt hóa các cảnh báo thông dụng, bỏ ký hiệu
   heading Markdown khỏi đoạn trích, escape nội dung nguồn, giữ raw JSON trong
   phần chi tiết đóng mặc định. Có trạng thái đang xử lý và phục hồi sau lỗi.

Các báo cáo trước/sau được giữ để kiểm tra:
[ban đầu](reports/query-transformation-initial.json),
[sau ràng buộc schema](reports/query-transformation-schema.json),
[lượt lập kế hoạch cuối](reports/query-transformation.json).

## Kết quả truy xuất và UI

| Chế độ | Số câu có nhãn | Trung bình parent Recall@6 | Giây/lượt UI trung bình |
| --- | ---: | ---: | ---: |
| Nguyên bản | 10 | 0,900 | 3,60 |
| LLM transformation | 10 | 0,850 | 3,19 |

Câu nợ tín chỉ và mất phòng KTX cải thiện từ Recall 0,5 lên 1,0; câu B1 giảm
từ 1,0 xuống 0. Vì vậy chưa thể kết luận transformation cải thiện tổng thể.
Đây là nhãn phát triển tự biên soạn, một lượt chạy theo thứ tự cố định, không
warmup riêng cho UI; độ trễ chịu ảnh hưởng cache và độ dài ứng viên. Không
suy diễn các số này thành độ chính xác trả lời hoặc kết luận LLM nhanh hơn.

Các kiểm tra trình duyệt đạt: câu mẫu điền đúng, mở Điều cha, mobile không
tràn ngang, lỗi 503 hiển thị đúng và bật lại nút, câu trắng trả 400, yêu cầu
khác origin trả 403. **Không có lỗi JavaScript** trong lượt audit. Riêng 503
được giả lập để kiểm tra phục hồi; các lượt hỏi đáp còn lại gọi hệ thống thật.

## Chạy lại

Xem [hướng dẫn giao diện](../../../frontend/README.md) từ thư mục gốc dự án.
Chạy LLM và preview ở hai tiến trình; dùng script `backend/scripts/audit_preview.py`
để chạy lại Chromium và ghi ảnh/kết quả. Dừng preview trước khi mở cùng chỉ mục
Qdrant local bằng CLI benchmark độc lập.
