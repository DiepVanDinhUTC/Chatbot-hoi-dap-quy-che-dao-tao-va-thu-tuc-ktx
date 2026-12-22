import { useEffect, useState } from 'react';
import { getStatus } from './api.js';

export default function useSystemStatus() {
  const [status, setStatus] = useState(null);
  const [connectionError, setConnectionError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function poll() {
      try {
        const nextStatus = await getStatus(controller.signal);
        if (!controller.signal.aborted) {
          setStatus(nextStatus);
          setConnectionError('');
        }
      } catch {
        if (!controller.signal.aborted) {
          setStatus(null);
          setConnectionError('Không kết nối được backend. Hãy kiểm tra dịch vụ local.');
        }
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(poll, 10000);
      }
    }
    poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, []);
  return { status, connectionError, ready: Boolean(status?.ready) };
}
