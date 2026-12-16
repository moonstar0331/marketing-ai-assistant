import { useEffect, useState } from 'react';
import { errorMessage, jsonRequest, type RequestApi } from './api';

export type ExternalStatus = { enabled: boolean; configured: boolean; available: boolean; model: string };

export function ExternalSettings({ request }: { request: RequestApi }) {
  const [status, setStatus] = useState<ExternalStatus>();
  const [approved, setApproved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    void request<ExternalStatus>('/api/gpt/settings')
      .then(setStatus).catch(failure => setError(errorMessage(failure)));
  }, [request]);

  async function change(enabled: boolean) {
    setBusy(true);
    setError('');
    try {
      setStatus(await request<ExternalStatus>('/api/gpt/settings', jsonRequest('PUT', { enabled, approved })));
      setApproved(false);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return <section aria-labelledby="gpt-title">
    <h2 id="gpt-title">외부 GPT</h2>
    {status?.model && <p>선택한 모델 <code>{status.model}</code></p>}
    {status && <p role="status">{status.available ? '요청 화면에서 GPT를 선택할 수 있습니다.' : 'GPT 전송이 꺼져 있습니다.'}</p>}
    {status && !status.configured && <p className="subtle">
      조직에서 외부 처리를 승인하고 테스트 키를 받았다면 <code>.env</code>에 모델과 키 파일 경로를 설정하고 앱을 다시 실행하세요.
    </p>}
    {status?.configured && !status.enabled && <label className="check">
      <input type="checkbox" checked={approved} onChange={event => setApproved(event.target.checked)} />
      외부 처리 승인을 받고 전송 범위와 API 사용 조건을 확인했습니다.
    </label>}
    {status && (status.enabled || status.configured) && <div className="actions">
      <button type="button" disabled={busy || (!status.enabled && !approved)} onClick={() => void change(!status.enabled)}>
        {status.enabled ? 'GPT 사용 중지' : 'GPT 사용 허용'}
      </button>
    </div>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
