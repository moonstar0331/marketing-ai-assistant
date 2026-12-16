import { useCallback, useEffect, useState } from 'react';
import { errorMessage, type RequestApi } from './api';
import { ExternalSettings } from './external-settings';
import { useTheme } from './theme';
import { WorkspaceRecovery } from './workspace-recovery';

type SystemStatus = {
  workspace: { directory: string };
  ollama: { state: 'unavailable' | 'models_missing' | 'ready'; models: string[]; missing: string[] };
};

const modelStates = {
  ready: '사용할 수 있음',
  models_missing: '모델 등록 필요',
  unavailable: 'Ollama 연결 필요',
};

export function SettingsPage({ request, close }: { request: RequestApi; close: () => void }) {
  const [status, setStatus] = useState<SystemStatus>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const { theme, toggle } = useTheme();

  const refresh = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError('');
    try {
      const data = await request<SystemStatus>('/api/status', { signal });
      if (!signal?.aborted) setStatus(data);
    } catch (failure) {
      if (!signal?.aborted) setError(errorMessage(failure));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [request]);

  useEffect(() => {
    const controller = new AbortController();
    void refresh(controller.signal);
    if (['#model-title', '#gpt-title'].includes(window.location.hash)) {
      document.getElementById(window.location.hash.slice(1))?.scrollIntoView();
    }
    return () => controller.abort();
  }, [refresh]);

  return <>
    <div className="page-heading"><h1>설정</h1></div>
    <div className="settings-grid">
      <section aria-labelledby="storage-title">
        <h2 id="storage-title">백업·복원</h2>
        <WorkspaceRecovery request={request} directory={status?.workspace.directory} />
      </section>
      <section aria-labelledby="model-title">
        <h2 id="model-title">AI 연결</h2>
        {status && <p className={`model-pill ${status.ollama.state}`} role="status">{modelStates[status.ollama.state]}</p>}
        {status?.ollama.state === 'unavailable' && <p>PC에서 Ollama를 실행한 뒤 연결 상태를 확인하세요.</p>}
        {status?.ollama.state === 'models_missing' && <p>Ollama에 모델을 등록한 뒤 연결 상태를 확인하세요.</p>}
        <div className="actions">
          <button disabled={loading} onClick={() => void refresh()}>{loading ? '연결 확인 중' : '연결 상태 확인'}</button>
        </div>
        {error && <p role="alert">{error}</p>}
        {status && <details className="setting-details">
          <summary>모델 정보</summary>
          <ul>{status.ollama.models.map((model, index) => (
            <li key={`${index}-${model}`}><code>{model}</code>{status.ollama.missing.includes(model) && ' · 미등록'}</li>
          ))}</ul>
        </details>}
      </section>
      <section aria-labelledby="display-title">
        <h2 id="display-title">화면과 연결</h2>
        <div className="actions">
          <button aria-pressed={theme === 'dark'} onClick={toggle}>다크 모드</button>
          <button onClick={close}>브라우저 연결 종료</button>
        </div>
      </section>
      <ExternalSettings request={request} />
    </div>
  </>;
}
