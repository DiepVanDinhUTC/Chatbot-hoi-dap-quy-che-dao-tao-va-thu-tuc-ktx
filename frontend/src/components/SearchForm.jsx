import { useRef, useState } from 'react';

const examples = [
  ['Nợ tín chỉ & KTX', 'Em nợ 4 tc thì có bị đuổi học với mất phòng KTX không?'],
  ['Giờ hội họp KTX', 'Điều 15 nội quy KTX quy định hội họp kết thúc lúc mấy giờ?'],
  ['Miễn học ngoại ngữ', 'Có B1 rồi thì em có được miễn học ngoại ngữ không?'],
  ['Câu ngoài phạm vi', 'Ngày mai trời có mưa không?'],
];

export default function SearchForm({ ready, busy, onSearch }) {
  const [query, setQuery] = useState('');
  const [mode, setMode] = useState('llm');
  const [scope, setScope] = useState('');
  const input = useRef(null);
  function submit(event) {
    event.preventDefault();
    if (ready && !busy && query.trim()) onSearch({ query: query.trim(), mode, scope });
  }
  return (
    <form className="card" id="form" onSubmit={submit}>
      <label htmlFor="query">Bạn muốn tìm hiểu điều gì?</label>
      <textarea id="query" ref={input} maxLength={2000} required value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="Ví dụ: Em nợ 4 tc thì có bị đuổi học với mất phòng KTX không?" />
      <div className="controls">
        <div className="control">
          <label htmlFor="mode">Xử lý câu hỏi</label>
          <select id="mode" value={mode} onChange={(event) => setMode(event.target.value)}>
            <option value="llm">LLM · viết lại & tách ý</option>
            <option value="rules">Chỉ mở rộng viết tắt</option>
            <option value="off">Câu hỏi nguyên bản</option>
          </select>
        </div>
        <div className="control">
          <label htmlFor="scope">Phạm vi tài liệu</label>
          <select id="scope" value={scope} onChange={(event) => setScope(event.target.value)}>
            <option value="">Tự động theo câu hỏi</option>
            <option value="quy chế đào tạo">quy chế đào tạo</option>
            <option value="nội quy KTX">nội quy KTX</option>
          </select>
        </div>
        <button type="submit" className="submit" id="submit" disabled={!ready || busy}>
          {busy ? 'Đang tìm nguồn…' : 'Tra cứu nguồn →'}
        </button>
      </div>
      <div className="examples">
        {examples.map(([label, question]) => (
          <button key={label} type="button" className="example" onClick={() => {
            setQuery(question); input.current?.focus();
          }}>{label}</button>
        ))}
      </div>
    </form>
  );
}
