import { useEffect, useState } from 'react';
import { AlertModal } from './modal';
import { campaignLink, errorMessage, type Campaign, type RequestApi } from './api';
import { draftStates } from './editorial-types';
import { HomeCalendar, localDate, type WorkDate } from './home-calendar';
import { QuickStartLinks } from './quick-workspace';
import { ScreenGuide, screenGuides } from './screen-guide';

type Suggestion = {
  title: string; campaign: string; campaign_id: string; tab: string; note: string;
  field?: string; draft_id?: string; channel?: string; related?: number;
};
type Workspace = { campaigns: Campaign[]; dates: WorkDate[]; suggestions: Suggestion[]; recent: WorkDate[]; today: string };

function workDateLink(item: WorkDate) {
  if (!item.draft_id) return campaignLink(item.campaign_id);
  const query = new URLSearchParams({ tab: 'content', draft: item.draft_id });
  if (item.kind === '검토 예정' || item.kind === '게시 확인' || item.kind === '게시 실패' || (item.state && item.state !== 'writing')) query.set('step', 'review');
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
    <div className="page-heading home-heading">
      <div className="page-title"><h1>홈</h1><ScreenGuide guide={screenGuides.home} /></div>
      {!!workspace?.campaigns.length && <div className="actions page-actions">
        <button className="ghost" disabled={loadingDemo} onClick={() => void demo()}>예시 캠페인 열기</button>
        <a className={resume ? 'button' : 'button primary'} href="/campaigns/new">새 캠페인</a>
      </div>}
    </div>
    <AlertModal message={error} />
    <section className="home-start spaced-section" aria-labelledby="home-quick-title">
      <div className="home-start-intro">
        <h2 id="home-quick-title">빠른 작업</h2>
        <p>참고자료를 올려 요약하고 홍보 문구를 만들어 보세요. 교재명이나 캠페인 정보를 입력할 필요가 없습니다.</p>
      </div>
      <QuickStartLinks />
    </section>
    {!workspace && !error && <p role="status">작업을 불러오는 중입니다.</p>}
    {workspace && workspace.campaigns.length === 0 && <section className="spaced-section home-campaign-start" aria-labelledby="home-start-title">
      <h2 id="home-start-title">캠페인 관리</h2>
      <p>캠페인을 만들면 교재 자료, 홍보 문구, 출시 일정을 한곳에서 관리할 수 있습니다.</p>
      <div className="actions">
        <a className="button primary" href="/campaigns/new">새 캠페인</a>
        <button disabled={loadingDemo} onClick={() => void demo()}>예시 캠페인 열기</button>
      </div>
    </section>}
    {!!workspace?.campaigns.length && resume && <section className="resume-card" aria-labelledby="resume-title">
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
    {workspace && <HomeCalendar today={workspace.today} dates={workspace.dates} eventLink={workDateLink}
      campaignTitles={Object.fromEntries(workspace.campaigns.map(item => [item.id, item.title]))} />}
    {!!workspace?.campaigns.length && <>
      <div className="home-grid">
        <section aria-labelledby="suggestions-title">
          <h2 id="suggestions-title">할 일</h2>
          {suggestions.length ? <>
            <ul className="plain-list">{tasks(suggestions.slice(0, 5))}</ul>
            {suggestions.length > 5 && <details><summary>할 일 더 보기 ({suggestions.length - 5})</summary>
              <ul className="plain-list">{tasks(suggestions.slice(5))}</ul>
            </details>}
          </> : <p className="empty">지금 확인할 항목이 없습니다.</p>}
        </section>
        <section aria-labelledby="work-title">
          <div className="section-heading"><h2 id="work-title">캠페인</h2><a href="/campaigns">전체 캠페인 보기</a></div>
          <ul className="plain-list">{workspace.campaigns.slice(0, 5).map(item => <li className="work-list-row" key={item.id}>
            <a href={campaignLink(item.id)}><strong>{item.title}</strong>
              <small>{item.book_title} · {item.edition}{item.deadline && ` · 마감 ${item.deadline}`}</small>
            </a>
          </li>)}</ul>
        </section>
      </div>
    </>}
  </>;
}
