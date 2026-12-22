const steps = [
  ['01 · HIỂU CÂU HỎI', 'Viết lại & tách từng ý', 'Chuẩn hóa viết tắt, giữ điều kiện của bạn.'],
  ['02 · TÌM ĐÚNG TÀI LIỆU', 'Đào tạo hoặc ký túc xá', 'Tìm kiếm kết hợp và xếp hạng đoạn liên quan.'],
  ['03 · ĐỐI CHIẾU NGUỒN', 'Xem đoạn trích và Điều cha', 'Giữ thông tin tài liệu, trang và năm hiệu lực.'],
];

export default function SystemSidebar({ status, connectionError }) {
  const retrieval = connectionError ? 'Không kết nối được backend'
    : !status ? 'Đang kiểm tra bộ truy xuất…'
      : status.ready ? `${status.children} đoạn · ${status.parents} Điều/ngữ cảnh cha`
        : status.error ? 'Lỗi khởi động bộ truy xuất' : 'Đang nạp mô hình truy xuất…';
  return (
    <aside className="aside">
      <div className="card">
        <div className="eyebrow">Tình trạng hệ thống</div>
        <div className="status" id="retrieval-state"><span className={`dot ${status?.ready ? 'on' : ''}`} />{retrieval}</div>
        <div className="status" id="llm-state"><span className={`dot ${status?.llm_ready ? 'on' : ''}`} />
          {!status ? (connectionError ? 'LLM chưa kết nối' : 'Đang kiểm tra LLM…') : `LLM ${status.llm_ready ? 'sẵn sàng' : 'chưa kết nối'}`}
        </div>
        <small className="muted" id="model">{status?.model}</small>
      </div>
      <div className="card">
        <h2>Một câu hỏi, từng bước rõ ràng</h2>
        {steps.map(([number, title, description]) => <div className="step" key={number}>
          <span className="number">{number}</span><b>{title}</b><small className="muted">{description}</small>
        </div>)}
      </div>
      <div className="note">Đây là màn hình kiểm thử truy xuất. Hệ thống chưa có bước tổng hợp câu trả lời. Đoạn được tìm thấy chưa đồng nghĩa với câu trả lời đã được xác nhận.</div>
    </aside>
  );
}
