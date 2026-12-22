function Source({ hit, index }) {
  const chunk = hit.chunk;
  const metadata = chunk.metadata || {};
  const excerpt = String(chunk.content || chunk.embedding_text || '').replace(/^\s{0,3}#{1,6}\s+/gm, '');
  return (
    <article className="source">
      <div className="tags">
        <span className="tag">Nguồn {index + 1}</span>
        <span className="tag">{metadata.doc_type || 'Chưa phân loại'}</span>
        <span className="tag">Hiệu lực: {metadata.effective_year || 'chưa xác minh'}</span>
      </div>
      <h3>{metadata.article || metadata.doc_id || chunk.id}</h3>
      <small className="muted">
        {metadata.source_file || metadata.doc_id} · Trang {(metadata.pages || []).join(', ') || 'chưa có'} · {metadata.status || 'chưa xác minh'}
      </small>
      <div className="excerpt">{excerpt}</div>
      {hit.parent && <details>
        <summary>Xem đầy đủ Điều/ngữ cảnh cha</summary><pre>{hit.parent.content}</pre>
      </details>}
    </article>
  );
}

export default function SearchResults({ data, busy, error }) {
  const results = data?.results || [];
  const count = busy ? 'Đang truy xuất' : error ? 'Lượt truy xuất thất bại' : data ? `${results.length} đoạn` : 'Chưa có truy vấn';
  const emptyText = busy ? 'Đang tìm các đoạn quy định liên quan…'
    : error ? 'Chưa có kết quả cho lượt này.'
      : data ? 'Không tìm được đoạn phù hợp với bộ lọc hiện tại. Hãy kiểm tra phạm vi tài liệu hoặc cách diễn đạt.'
        : 'Các đoạn quy định và nguồn trích dẫn sẽ xuất hiện ở đây.';
  return (
    <>
      <section className="card" id="evidence" aria-busy={busy} aria-labelledby="results-title">
        <div className="result-title">
          <h2 id="results-title">Ngữ cảnh tìm được</h2><span className="badge" id="count">{count}</span>
        </div>
        <div id="results">
          {results.length ? results.map((hit, index) => <Source key={hit.chunk.id || index} hit={hit} index={index} />)
            : <p className="empty">{emptyText}</p>}
        </div>
      </section>
      {data && <details className="card" id="diagnostics">
        <summary>Chi tiết kỹ thuật của lượt truy xuất</summary><pre id="raw">{JSON.stringify(data, null, 2)}</pre>
      </details>}
    </>
  );
}
