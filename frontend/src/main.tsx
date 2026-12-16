import { useEffect, useMemo, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { localApi } from './api';
import { CampaignDetail, Campaigns, NewCampaign } from './campaigns';
import { Logo } from './logo';
import { SettingsPage } from './settings-page';
import { applyTheme, initialTheme, useTheme } from './theme';
import { WorkspaceHome } from './workspace-home';
import './styles.css';

applyTheme(initialTheme()); // before the first render, so the page never flashes the wrong theme

type Screen =
  | { state: 'loading' }
  | { state: 'disconnected' }
  | { state: 'error' }
  | { state: 'ready'; csrfToken: string };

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
  return { state: 'ready', csrfToken };
}

function App() {
  const [screen, setScreen] = useState<Screen>({ state: 'loading' });
  const { theme, toggle } = useTheme();
  const pathname = window.location.pathname;
  const campaign = pathname === '/campaigns' || pathname.startsWith('/campaigns/');
  const campaignId = campaign ? pathname.split('/')[2] : undefined;
  const settings = pathname === '/settings';
  const csrf = screen.state === 'ready' ? screen.csrfToken : '';
  const request = useMemo(() => localApi(csrf), [csrf]);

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
      <a className="skip-link" href="#main-content">본문으로 건너뛰기</a>
      <header className="app-header">
        <a className="brand" href="/" aria-label="EToos 교재 마케팅 작업실 홈"><Logo /><span className="brand-sub">교재 마케팅 작업실</span></a>
        {screen.state === 'ready' && <nav aria-label="주 메뉴">
          <a href="/" aria-current={!campaign && !settings ? 'page' : undefined}>홈</a>
          <a href="/campaigns" aria-current={campaign ? 'page' : undefined}>캠페인</a>
          <a href="/settings" aria-current={settings ? 'page' : undefined}>설정</a>
        </nav>}
        <button type="button" className="ghost theme-toggle" aria-label="다크 모드" aria-pressed={theme === 'dark'}
          title={theme === 'dark' ? '라이트 모드로 전환' : '다크 모드로 전환'} onClick={toggle}>
          <span className="theme-symbol" aria-hidden="true">{theme === 'dark' ? '☀' : '☾'}</span>
          <span className="theme-label" aria-hidden="true">다크 모드</span>
        </button>
      </header>
      <main id="main-content" tabIndex={-1}>
        {screen.state !== 'ready' && <>
          <h1>교재 마케팅 작업실</h1>
          {screen.state === 'loading' && <p role="status">연결을 확인하고 있습니다.</p>}
          {screen.state === 'disconnected' && <p role="status">브라우저 연결이 만료되었습니다. 앱을 실행해 열린 새 탭에서 작업을 이어가세요.</p>}
          {screen.state === 'error' && <p role="alert">작업실에 연결할 수 없습니다. <button onClick={refresh}>다시 확인</button></p>}
        </>}
        {screen.state === 'ready' && <>
          {campaign && (campaignId === 'new' ? <NewCampaign request={request} />
            : campaignId ? <CampaignDetail id={campaignId} request={request} /> : <Campaigns request={request} />)}
          {settings && <SettingsPage request={request} close={() => void closeSession(screen.csrfToken)} />}
          {!campaign && !settings && <WorkspaceHome request={request} />}
        </>}
      </main>
    </>
  );
}

createRoot(document.getElementById('root')!).render(<App />);
