import { useEffect, useRef, useState } from 'react';
import { searchDocuments } from './api.js';
import useSystemStatus from './useSystemStatus.js';
import SearchForm from './components/SearchForm.jsx';
import QueryPlan from './components/QueryPlan.jsx';
import SearchResults from './components/SearchResults.jsx';
import SystemSidebar from './components/SystemSidebar.jsx';

export default function App() {
  const { status, ready, connectionError } = useSystemStatus();
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const activeRequest = useRef(null);
  useEffect(() => () => activeRequest.current?.abort(), []);

  async function search(question) {
    if (!ready || activeRequest.current) return;
    const controller = new AbortController();
    activeRequest.current = controller;
    setBusy(true); setData(null); setError('');
    try {
      const result = await searchDocuments(question, controller.signal);
      setData(result);
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.message);
    } finally {
      if (!controller.signal.aborted) setBusy(false);
      if (activeRequest.current === controller) activeRequest.current = null;
    }
  }

  const message = busy ? 'Đang xử lý câu hỏi và truy xuất tài liệu. Lượt đầu có thể cần thêm thời gian.'
    : data ? `Hoàn thành trong ${Number(data.elapsed).toFixed(2)} giây. Các đoạn dưới đây cần được đối chiếu với đầy đủ điều kiện.` : '';
  const systemError = connectionError || status?.error;
  return (
    <>
      <header>
        <div className="brand"><span className="logo">UTC</span>TRỢ LÝ SINH VIÊN</div>
        <span className="badge">Bản kiểm thử · Giai đoạn 4</span>
      </header>
      <main>
        <div className="eyebrow">Quy chế đào tạo & đời sống nội trú</div>
        <h1>Tra cứu rõ ràng.<br />Kiểm chứng từ nguồn.</h1>
        <p className="muted">Đặt câu hỏi theo cách của bạn. Xem cách hệ thống hiểu câu hỏi và tìm các đoạn quy định liên quan.</p>
        <div className="layout">
          <section aria-label="Tra cứu tài liệu">
            <SearchForm ready={ready} busy={busy} onSearch={search} />
            <div id="message" className="status" role="status" aria-live="polite">
              {error ? <div className="error">{error}</div> : message}
              {systemError && <div className="error">{systemError}</div>}
            </div>
            <QueryPlan plan={data?.transformation} />
            <SearchResults data={data} busy={busy} error={error} />
          </section>
          <SystemSidebar status={status} connectionError={connectionError} />
        </div>
        <footer>UTC · Không gian kiểm thử local — Quy chế đào tạo và thủ tục ký túc xá</footer>
      </main>
    </>
  );
}
