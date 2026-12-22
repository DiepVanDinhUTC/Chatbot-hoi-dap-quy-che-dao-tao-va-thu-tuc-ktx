async function request(path, options) {
  const response = await fetch(path, options);
  let data;
  try {
    data = await response.json();
  } catch {
    throw new Error('Backend trả về dữ liệu không hợp lệ. Hãy kiểm tra dịch vụ local.');
  }
  if (!response.ok) throw new Error(data.error || 'Không thể kết nối dịch vụ truy xuất.');
  return data;
}

export function getStatus(signal) {
  return request('/api/status', { signal });
}

export function searchDocuments({ query, mode, scope }, signal) {
  return request('/api/search', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, mode, doc_type: scope }),
    signal,
  });
}
