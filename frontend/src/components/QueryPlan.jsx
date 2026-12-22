const intentLabels = { education: 'Đào tạo', dormitory: 'Ký túc xá', unknown: 'Chưa xác định' };

function warningText(text) {
  if (text.startsWith('Some document statuses')) return 'Một số văn bản chưa được xác minh tình trạng hiệu lực. Năm mới hơn chưa đủ để khẳng định quy định còn hiệu lực.';
  if (text.startsWith('LLM planning failed')) return 'LLM chưa xử lý được câu hỏi. Lượt này chỉ mở rộng viết tắt, chưa tách ý hoặc tự định tuyến.';
  if (text.startsWith('Explicit doc_type')) return 'Phạm vi bạn chọn được ưu tiên hơn phân loại tự động. Một số ý có thể nằm ngoài phạm vi này.';
  if (text.startsWith('No evidence found')) return 'Chưa tìm được bằng chứng cho một ý của câu hỏi. Không nên suy diễn câu trả lời từ các ý còn lại.';
  if (text.startsWith('top_k is smaller')) return 'Số đoạn được chọn chưa đủ để bao phủ tất cả các ý.';
  return text;
}

export default function QueryPlan({ plan }) {
  if (!plan) return null;
  return (
    <section id="plan" className="card" aria-labelledby="plan-title">
      <h2 id="plan-title">Hệ thống hiểu câu hỏi như thế nào?</h2>
      <p>{plan.rewritten_query}</p>
      <span className="tag">{plan.mode === 'llm' ? 'Đã dùng LLM thật' : 'Mở rộng viết tắt'}</span>
      {(plan.subqueries || []).map((query, index) => (
        <div className="subquery" key={index}>
          <b>{index + 1}. {query.question}</b>
          <small>{intentLabels[query.intent] || intentLabels.unknown} · {query.filters?.doc_type || 'Toàn bộ tài liệu'}</small>
        </div>
      ))}
      {(plan.warnings || []).map((warning, index) => <div className="note" key={index}>{warningText(warning)}</div>)}
    </section>
  );
}
