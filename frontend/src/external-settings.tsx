import { useEffect, useRef, useState } from 'react';
import { errorMessage, jsonRequest, type RequestApi } from './api';

type ChatGPTAccount = { id: string; label: string };
type Model = { id: string; label: string };
export type ExternalStatus = { enabled: boolean; configured: boolean; available: boolean; model: string;
  chatgpt: { active: string | null; accounts: ChatGPTAccount[] } };
type Catalog = { models: Model[]; settings: ExternalStatus };
export const CHATGPT_USAGE = 'https://chatgpt.com/settings/usage';

const outcomes: Record<string, string> = {
  connected: 'ChatGPT 계정을 연결했습니다.',
  expired: '로그인 시간이 지났거나 시작한 브라우저와 다릅니다. 다시 로그인해 주세요.',
  declined: 'ChatGPT 로그인 또는 플랜 사용 동의가 취소되었습니다.',
  ineligible: '이 계정에서 ChatGPT 플랜으로 모델을 사용할 권한을 받지 못했습니다.',
  unavailable: '현재 계정이나 워크스페이스에서 이 앱의 ChatGPT 연결을 사용할 수 없습니다.',
  failed: 'ChatGPT 연결을 확인하지 못했습니다. 다시 로그인해 주세요.',
};

export function ExternalSettings({ request }: { request: RequestApi }) {
  const [status, setStatus] = useState<ExternalStatus>();
  const [approved, setApproved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [outcome] = useState(() => new URLSearchParams(window.location.search).get('chatgpt') ?? '');
  const [message, setMessage] = useState(outcomes[outcome] ?? '');
  const [account, setAccount] = useState('');
  const [models, setModels] = useState<Model[]>([]);
  const welcome = useRef<HTMLDialogElement>(null);
  const active = status?.chatgpt.accounts.find(item => item.id === status.chatgpt.active);

  useEffect(() => {
    void request<ExternalStatus>('/api/gpt/settings')
      .then(setStatus).catch(failure => setError(errorMessage(failure)));
  }, [request]);

  useEffect(() => {
    if (outcome === 'first') welcome.current?.showModal();
    if (outcome) {
      const url = new URL(window.location.href);
      url.searchParams.delete('chatgpt');
      window.history.replaceState(null, '', url.pathname + url.search + url.hash);
    }
  }, [outcome]);

  useEffect(() => {
    if (!active?.id) return;
    const controller = new AbortController();
    void request<Catalog>('/api/gpt/chatgpt/models', { ...jsonRequest('POST', {}), signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) { setModels(result.models); setStatus(result.settings); } })
      .catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)); });
    return () => controller.abort();
  }, [request, active?.id]);

  async function connect() {
    setBusy(true);
    setError('');
    try {
      const { url } = await request<{ url: string }>('/api/gpt/chatgpt/authorize', jsonRequest('POST', { client_id: account || null }));
      window.location.assign(url);
    } catch (failure) { setError(errorMessage(failure)); setBusy(false); }
  }

  async function model(value: string | null) {
    setBusy(true);
    setError('');
    try {
      const result = await request<Catalog>('/api/gpt/chatgpt/models', jsonRequest('POST', { model: value }));
      setModels(result.models);
      setStatus(result.settings);
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function disconnect() {
    setBusy(true);
    setError('');
    try {
      const result = await request<{ revoked: boolean; settings: ExternalStatus }>('/api/gpt/chatgpt', { method: 'DELETE' });
      setStatus(result.settings);
      setModels([]);
      setApproved(false);
      setMessage(result.revoked ? 'ChatGPT 연결을 해제했습니다.' : '이 PC에서 연결을 해제했습니다. ChatGPT 설정에서 연결 상태를 확인해 주세요.');
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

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
    <p>ChatGPT 계정을 연결하면 사용 자격이 있는 플랜으로 GPT를 호출할 수 있습니다.</p>
    {status && status.chatgpt.accounts.length > 0 && <label>로그인할 계정
      <select value={account} disabled={busy} onChange={event => setAccount(event.target.value)}>
        <option value="">새 ChatGPT 계정</option>
        {status.chatgpt.accounts.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
      </select>
    </label>}
    <div className="actions">
      <button type="button" data-oai-siwc-button="" disabled={!status || busy} onClick={() => void connect()}>Continue with ChatGPT</button>
      {active && <button type="button" disabled={busy} onClick={() => void disconnect()}>ChatGPT 연결 해제</button>}
    </div>
    {active && <>
      <p>연결된 계정 {active.label} · <a href={CHATGPT_USAGE} target="_blank" rel="noreferrer">ChatGPT 사용량 관리</a></p>
      {models.length > 0 ? <label>사용할 모델<select value={status?.model ?? ''} disabled={busy}
        onChange={event => void model(event.target.value)}>
        {models.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
      </select></label> : <button type="button" disabled={busy} onClick={() => void model(null)}>모델 목록 확인</button>}
    </>}
    {!active && status?.model && <p>API 키 연결 모델 <code>{status.model}</code></p>}
    {message && <p role="status">{message}</p>}
    {status && <p role="status">{status.available ? '요청 화면에서 GPT를 선택할 수 있습니다.' : 'GPT 전송이 꺼져 있습니다.'}</p>}
    {status && !status.configured && !active && <p className="subtle">
      조직에서 받은 API 키로 연결하려면 <code>.env</code>에 모델과 키 파일 경로를 설정하세요.
    </p>}
    {status?.configured && !status.enabled && <label className="check">
      <input type="checkbox" checked={approved} onChange={event => setApproved(event.target.checked)} />
      외부 처리 승인을 받고 전송 범위와 {active ? 'ChatGPT 플랜' : 'API'} 사용 조건을 확인했습니다.
    </label>}
    {status && (status.enabled || status.configured) && <div className="actions">
      <button type="button" disabled={busy || (!status.enabled && !approved)} onClick={() => void change(!status.enabled)}>
        {status.enabled ? 'GPT 사용 중지' : 'GPT 사용 허용'}
      </button>
    </div>}
    {error && <p role="alert">{error}</p>}
    <dialog ref={welcome} aria-labelledby="chatgpt-welcome">
      <h3 id="chatgpt-welcome">ChatGPT 플랜을 연결했습니다</h3>
      <p>연결된 계정의 플랜 사용량이 적용됩니다. <a href={CHATGPT_USAGE} target="_blank" rel="noreferrer">ChatGPT 사용량 관리</a></p>
      <form method="dialog"><button>확인</button></form>
    </dialog>
  </section>;
}
