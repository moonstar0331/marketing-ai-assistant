import { useEffect, useMemo, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { localApi } from './api';
import { CampaignDetail, Campaigns } from './campaigns';
import { Logo } from './logo';
import { applyTheme, initialTheme, useTheme } from './theme';
import { WorkspaceHome } from './workspace-home';
import { WorkspaceRecovery } from './workspace-recovery';
import './styles.css';

applyTheme(initialTheme()); // before the first render, so the page never flashes the wrong theme

type SystemStatus = {
  workspace: { directory: string; storage: string };
  ollama: {
    state: 'unavailable' | 'models_missing' | 'ready';
    models: string[];
    missing: string[];
  };
};

type Screen =
  | { state: 'loading' }
  | { state: 'disconnected' }
  | { state: 'error' }
  | { state: 'ready'; status: SystemStatus; csrfToken: string };

const modelStates = {
  ready: '연결됨',
  models_missing: '모델 등록 필요',
  unavailable: '연결할 수 없음',
};

async function loadScreen(): Promise<Screen> {
  const ticket = new URLSearchParams(window.location.hash.slice(1)).get('ticket');
  const session = await fetch('/api/session', ticket ? {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ticket }),
  } : undefined);
  if (ticket) {
    window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}`);
  }
  if (!session.ok) return { state: session.status === 401 ? 'disconnected' : 'error' };
  const { csrfToken } = await session.json() as { csrfToken: string };
  const response = await fetch('/api/status');
  if (response.status === 401) return { state: 'disconnected' };
  if (!response.ok) return { state: 'error' };
  return { state: 'ready', status: await response.json() as SystemStatus, csrfToken };
}

function App() {
  const [screen, setScreen] = useState<Screen>({ state: 'loading' });
  const campaign = window.location.pathname.startsWith('/campaigns');
  const campaignId = window.location.pathname.split('/')[2];
  const csrf = screen.state === 'ready' ? screen.csrfToken : '';
  const request = useMemo(() => localApi(csrf), [csrf]);
  const { theme, toggle } = useTheme();

  const refresh = () => {
    setScreen({ state: 'loading' });
    void loadScreen().then(setScreen).catch(() => setScreen({ state: 'error' }));
  };

  useEffect(refresh, []);

  async function closeSession(csrfToken: string) {
    try {
      const response = await fetch('/api/session', {
        method: 'DELETE', headers: { 'X-CSRF-Token': csrfToken },
      });
      setScreen({ state: response.ok || response.status === 401 ? 'disconnected' : 'error' });
    } catch {
      setScreen({ state: 'error' });
    }
  }

  return (
    <>
      <header>
        {screen.state === 'loading'
          ? <span className="brand"><Logo /><span className="brand-sub">교재 마케팅 작업실</span></span>
          : <a className="brand" href="/" aria-label="EToos 교재 마케팅 작업실, 개인 홈"><Logo /><span className="brand-sub">교재 마케팅 작업실</span></a>}
        {screen.state === 'ready' && <nav aria-label="주 메뉴">
          <a href="/" aria-current={campaign ? undefined : 'page'}>개인 홈</a>
          <a href="/campaigns" aria-current={campaign ? 'page' : undefined}>캠페인</a>
        </nav>}
        <div className="header-tools">
          {screen.state === 'ready' && <span className={`model-pill ${screen.status.ollama.state}`}>로컬 모델 · {modelStates[screen.status.ollama.state]}</span>}
          <button className="ghost" onClick={toggle} aria-label={theme === 'dark' ? '라이트 모드로 전환' : '다크 모드로 전환'}>
            {theme === 'dark' ? '라이트 모드' : '다크 모드'}
          </button>
          {screen.state === 'ready' && <button className="ghost" onClick={() => void closeSession(screen.csrfToken)}>연결 종료</button>}
        </div>
      </header>
      <main>
        {(!campaignId || screen.state !== 'ready') && <div className="heading">
          <h1>{campaign ? '캠페인' : '개인 홈'}</h1>
          {screen.state === 'ready' && !campaign && <button onClick={refresh}>상태 새로고침</button>}
        </div>}
        {screen.state === 'loading' && <p role="status">연결을 확인하고 있습니다.</p>}
        {screen.state === 'disconnected' && <p role="status">브라우저 연결이 만료되었습니다. Windows에서 실행 스크립트로 작업실을 다시 열어 주세요.</p>}
        {screen.state === 'error' && <p role="alert">작업실에 연결할 수 없습니다. 실행 스크립트와 포트 설정을 확인한 뒤 <button onClick={refresh}>다시 확인</button>해 주세요.</p>}
        {screen.state === 'ready' && campaign && (campaignId
          ? <CampaignDetail id={campaignId} request={request} />
          : <Campaigns request={request} />)}
        {screen.state === 'ready' && !campaign && (
          <>
          <WorkspaceHome request={request} />
          <div className="cards">
            <section aria-labelledby="storage-title">
              <h2 id="storage-title">작업 데이터</h2>
              <p>{screen.status.workspace.storage} · <code>{screen.status.workspace.directory}</code></p>
              <WorkspaceRecovery request={request} />
            </section>
            <section aria-labelledby="model-title">
              <h2 id="model-title">로컬 모델</h2>
              <p className="model-status" role="status">{modelStates[screen.status.ollama.state]}</p>
              <ul>{screen.status.ollama.models.map((model, index) => (
                <li key={`${index}-${model}`}><code>{model}</code>{screen.status.ollama.missing.includes(model) && ' · 미등록'}</li>
              ))}</ul>
              {screen.status.ollama.state === 'unavailable' && <p>Ollama 컨테이너가 실행 중인지 확인해 주세요.</p>}
              {screen.status.ollama.state === 'models_missing' && <p>모델 등록을 마친 뒤 연결 상태를 다시 확인해 주세요.</p>}
            </section>
          </div>
          </>
        )}
      </main>
    </>
  );
}

createRoot(document.getElementById('root')!).render(<App />);
