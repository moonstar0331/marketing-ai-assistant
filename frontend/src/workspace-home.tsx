import { useEffect, useState } from 'react';
import { campaignLink, errorMessage, type Campaign, type RequestApi } from './api';
import { draftStates, type DraftState } from './editorial-types';

type WorkDate = { date: string; title: string; kind: string; campaign_id: string; draft_id?: string; state?: DraftState };
type Suggestion = {
  title: string; campaign: string; campaign_id: string; tab: string; note: string;
  field?: string; draft_id?: string; channel?: string; related?: number;
};
type Workspace = { campaigns: Campaign[]; dates: WorkDate[]; suggestions: Suggestion[]; recent: WorkDate[]; today: string };

function localDate() {
  const today = new Date();
  return [today.getFullYear(), today.getMonth() + 1, today.getDate()].map(value => String(value).padStart(2, '0')).join('-');
}

function workDateLink(item: WorkDate) {
  if (!item.draft_id) return campaignLink(item.campaign_id);
  const query = new URLSearchParams({ tab: 'content', draft: item.draft_id });
  if (item.state && item.state !== 'writing') query.set('step', 'review');
  return campaignLink(item.campaign_id, query);
}

function suggestionLink(item: Suggestion) {
  const query = new URLSearchParams({ tab: item.tab });
  if (item.field) query.set('field', item.field);
  if (item.draft_id) {
    query.set('draft', item.draft_id);
    query.set('step', 'review');
  }
  if (item.channel) query.set('channel', item.channel);
  if (item.related) query.set('from', String(item.related));
  return campaignLink(item.campaign_id, query);
}

const calendarDate = new Intl.DateTimeFormat('ko-KR', { month: 'short', day: 'numeric', weekday: 'short' });

function Schedule({ workspace }: { workspace: Workspace }) {
  const [view, setView] = useState('upcoming');
  const [month, setMonth] = useState(workspace.today.slice(0, 7));
  const entries = view === 'upcoming'
    ? workspace.dates.filter(item => item.date >= workspace.today && ['출시', '자료 마감', '검토 예정'].includes(item.kind))
    : workspace.dates.filter(item => item.date.startsWith(month));
  const rows = (items: WorkDate[]) => items.map(item => (
    <li className="work-list-row" key={`${item.campaign_id}-${item.draft_id ?? ''}-${item.kind}-${item.date}`}>
      <a href={workDateLink(item)}><strong>{item.title}</strong>
        <small>{item.date === workspace.today ? '오늘 · ' : ''}{calendarDate.format(new Date(`${item.date}T00:00:00`))} · {item.kind}
          {item.state && ` · ${draftStates[item.state]}`}</small>
      </a>
    </li>
  ));
  return <section aria-labelledby="schedule-title">
    <div className="section-heading">
      <h2 id="schedule-title">일정</h2>
      <select aria-label="일정 보기" value={view} onChange={event => setView(event.target.value)}>
        <option value="upcoming">다가오는 일정</option><option value="month">월별 일정</option>
      </select>
    </div>
    {view === 'month' && <label className="spaced">볼 달<input type="month" value={month} onChange={event => setMonth(event.target.value)} /></label>}
    {entries.length ? <>
      <ul className="plain-list">{rows(entries.slice(0, 5))}</ul>
      {entries.length > 5 && <details><summary>일정 더 보기 ({entries.length - 5})</summary><ul className="plain-list">{rows(entries.slice(5))}</ul></details>}
    </> : <p className="subtle">{view === 'upcoming' ? '예정된 출시, 마감, 검토 일정이 없습니다.' : '선택한 달에 기록된 일정이 없습니다.'}</p>}
  </section>;
}

export function WorkspaceHome({ request }: { request: RequestApi }) {
  const [workspace, setWorkspace] = useState<Workspace>();
  const [error, setError] = useState('');
  const [loadingDemo, setLoadingDemo] = useState(false);
  useEffect(() => {
    void request<Workspace>(`/api/workspace?today=${localDate()}`).then(setWorkspace).catch(error => setError(errorMessage(error)));
  }, [request]);

  async function demo() {
    const existing = workspace?.campaigns.find(item => item.is_demo);
    if (existing) {
      window.location.assign(campaignLink(existing.id));
      return;
    }
    setLoadingDemo(true);
    try {
      const result = await request<Campaign>('/api/demo', { method: 'POST' });
      window.location.assign(campaignLink(result.id));
    } catch (error) {
      setError(errorMessage(error));
      setLoadingDemo(false);
    }
  }

  const recent = workspace?.recent[0];
  const lastCampaign = workspace?.campaigns.find(item => item.last_opened);
  const resume = recent ? workDateLink(recent) : lastCampaign && campaignLink(lastCampaign.id);
  const suggestions = workspace?.suggestions ?? [];
  const tasks = (items: Suggestion[]) => items.map(item => (
    <li className="work-list-row" key={`${suggestionLink(item)}:${item.title}`}>
      <a href={suggestionLink(item)}><strong>{item.title}</strong>
        <small>{item.campaign}{item.note && ` · ${item.note}`}</small>
      </a>
    </li>
  ));

  return <>
    <div className="page-heading">
      <h1>홈</h1>
      {!!workspace?.campaigns.length && <div className="actions page-actions">
        <button className="ghost" disabled={loadingDemo} onClick={() => void demo()}>예시 캠페인 열기</button>
        <a className={resume ? 'button' : 'button primary'} href="/campaigns/new">새 캠페인</a>
      </div>}
    </div>
    {error && <p className="error-text" role="alert">{error}</p>}
    {!workspace && !error && <p role="status">작업을 불러오는 중입니다.</p>}
    {workspace && workspace.campaigns.length === 0 && <section className="home-start" aria-labelledby="home-start-title">
      <h2 id="home-start-title">교재 마케팅 작업 시작하기</h2>
      <p>캠페인을 만들면 교재 자료, 홍보 문구, 광고 성과를 한곳에서 관리할 수 있습니다.</p>
      <div className="actions">
        <a className="button primary" href="/campaigns/new">새 캠페인</a>
        <button disabled={loadingDemo} onClick={() => void demo()}>예시 캠페인 열기</button>
      </div>
    </section>}
    {!!workspace?.campaigns.length && <>
      {resume && <section className="resume-card" aria-labelledby="resume-title">
        <div>
          <h2 id="resume-title">작업 이어하기</h2>
          <p>{recent ? `${recent.title} · ${recent.kind}` : lastCampaign?.title}</p>
        </div>
        <a className="button primary" href={resume}>{recent ? '최근 문구 열기' : '최근 캠페인 열기'}</a>
        {workspace.recent.length > 1 && <details className="resume-history">
          <summary>다른 최근 문구</summary>
          <ul className="plain-list">{workspace.recent.slice(1).map(item => <li className="work-list-row" key={item.draft_id}>
            <a href={workDateLink(item)}><strong>{item.title}</strong><small>{item.kind} · {item.state && draftStates[item.state]}</small></a>
          </li>)}</ul>
        </details>}
      </section>}
      <div className="home-grid">
        <section aria-labelledby="suggestions-title">
          <h2 id="suggestions-title">할 일</h2>
          {suggestions.length ? <>
            <ul className="plain-list">{tasks(suggestions.slice(0, 5))}</ul>
            {suggestions.length > 5 && <details><summary>할 일 더 보기 ({suggestions.length - 5})</summary>
              <ul className="plain-list">{tasks(suggestions.slice(5))}</ul>
            </details>}
          </> : <p className="subtle">지금 확인할 항목이 없습니다.</p>}
        </section>
        <Schedule workspace={workspace} />
      </div>
      <section aria-labelledby="work-title" className="spaced-section">
        <div className="section-heading"><h2 id="work-title">캠페인</h2><a href="/campaigns">전체 캠페인 보기</a></div>
        <ul className="plain-list">{workspace.campaigns.slice(0, 5).map(item => <li className="work-list-row" key={item.id}>
          <a href={campaignLink(item.id)}><strong>{item.title}</strong>
            <small>{item.book_title} · {item.edition}{item.deadline && ` · 마감 ${item.deadline}`}</small>
          </a>
        </li>)}</ul>
      </section>
    </>}
  </>;
}
