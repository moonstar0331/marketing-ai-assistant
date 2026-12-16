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
  return campaignLink(item.campaign_id, item.draft_id ? new URLSearchParams({ tab: 'content', draft: item.draft_id }) : undefined);
}

function suggestionLink(item: Suggestion) {
  const query = new URLSearchParams({ tab: item.tab });
  if (item.field) query.set('field', item.field);
  if (item.draft_id) query.set('draft', item.draft_id);
  if (item.channel) query.set('channel', item.channel);
  if (item.related) query.set('from', String(item.related));
  return campaignLink(item.campaign_id, query);
}

export function WorkspaceHome({ request }: { request: RequestApi }) {
  const [workspace, setWorkspace] = useState<Workspace>();
  const [error, setError] = useState('');
  const [loadingDemo, setLoadingDemo] = useState(false);
  const [month, setMonth] = useState(() => localDate().slice(0, 7));
  useEffect(() => {
    void request<Workspace>(`/api/workspace?today=${localDate()}`).then(setWorkspace).catch(error => setError(errorMessage(error)));
  }, [request]);

  async function demo() {
    setLoadingDemo(true);
    try {
      const result = await request<Campaign>('/api/demo', { method: 'POST' });
      window.location.assign(campaignLink(result.id));
    } catch (error) {
      setError(errorMessage(error));
      setLoadingDemo(false);
    }
  }

  const recent = workspace?.campaigns.find(item => item.last_opened);
  const today = workspace?.dates.filter(item => item.date === workspace.today && item.kind !== '내보낸 편집본') ?? [];
  const dates = workspace?.dates.filter(item => item.date.startsWith(month)) ?? [];
  return <>
    <div className="actions dashboard-actions">
      <button className="primary" disabled={loadingDemo} onClick={() => void demo()}>가상 교재 데모 열기</button>
      <a href="/campaigns">캠페인 목록과 새 캠페인</a>
      {recent && <a href={campaignLink(recent.id)}>최근 열기 · {recent.title}</a>}
    </div>
    {error && <p className="error-text" role="alert">{error}</p>}
    {workspace && <>
      <div className="stat-row">
        <div className="stat"><b>{workspace.campaigns.length}</b><span>진행 중인 캠페인</span></div>
        <div className="stat"><b>{today.length}</b><span>오늘 일정</span></div>
        <div className="stat"><b>{workspace.suggestions.length}</b><span>다음 업무</span></div>
      </div>
      <div className="home-grid">
        <div className="home-main">
          <section aria-labelledby="suggestions-title">
            <h2 id="suggestions-title">다음 업무</h2>
            {workspace.suggestions.length === 0 && <p className="empty">확인하거나 이어서 작성할 업무가 생기면 여기에 표시됩니다.</p>}
            <ul className="plain-list suggestion-list">{workspace.suggestions.map((item, index) => <li key={index} className="list-row">
              <a href={suggestionLink(item)}>{item.title}</a><small>{item.campaign}{item.note && ` · ${item.note}`}</small>
            </li>)}</ul>
          </section>
          <section aria-labelledby="work-title">
            <h2 id="work-title">진행 중인 캠페인</h2>
            {workspace.campaigns.length === 0 && <p className="empty">캠페인을 등록하거나 가상 교재 데모를 열어 보세요.</p>}
            <ul className="plain-list">{workspace.campaigns.slice(0, 6).map(item => <li className="list-row" key={item.id}>
              <a href={campaignLink(item.id)}>{item.title}</a><small>{item.book_title} · {item.edition}{item.deadline && ` · 마감 ${item.deadline}`}</small>
            </li>)}</ul>
          </section>
        </div>
        <div className="home-side">
          <section aria-labelledby="today-title">
            <h2 id="today-title">오늘 일정</h2>
            {today.length ? <ul className="plain-list">{today.map((item, index) => <li key={index} className="list-row"><a href={workDateLink(item)}>{item.kind} · {item.title}</a></li>)}</ul>
              : <p className="subtle">오늘 예정된 일정이 없습니다.</p>}
          </section>
          <section aria-labelledby="calendar-title">
            <h2 id="calendar-title">개인 캠페인 캘린더</h2>
            <label className="spaced">볼 달<input type="month" value={month} onChange={event => setMonth(event.target.value)} /></label>
            {dates.length === 0 && <p className="subtle">이 달에 기록된 일정이 없습니다.</p>}
            <ul className="plain-list">{dates.map((item, index) => <li key={index} className="list-row">
              <a href={workDateLink(item)}>{item.date} · {item.kind} · {item.title}</a>
              {item.state && <small>{draftStates[item.state]}</small>}
            </li>)}</ul>
          </section>
          {workspace.recent.length > 0 && <section aria-labelledby="recent-title">
            <h2 id="recent-title">최근 편집한 산출물</h2>
            <ul className="plain-list">{workspace.recent.map(item => <li key={item.draft_id} className="list-row">
              <a href={workDateLink(item)}>{item.title} · {item.kind}</a><small>{item.state && draftStates[item.state]}</small>
            </li>)}</ul>
          </section>}
        </div>
      </div>
    </>}
  </>;
}
