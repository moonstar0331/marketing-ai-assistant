import { useEffect, useState, type FormEvent } from 'react';
import { AlertModal } from './modal';
import { campaignApi, campaignLink, errorMessage, jsonRequest, type Campaign, type RequestApi } from './api';
import { AdsPanel } from './ads-panel';
import { CampaignProposals } from './campaign-workflow';
import { DocumentsPanel } from './documents';
import { DraftsPanel } from './drafts-panel';
import { ExternalPermission } from './external-permission';
import { FactsPanel } from './facts-panel';
import { SearchPanel } from './search';
import { ScreenGuide, campaignGuides, screenGuides } from './screen-guide';
import { RemoveButton } from './trash';

const preparation = [
  { key: 'documents', label: '교재 자료' },
  { key: 'search', label: '근거 찾기' },
  { key: 'facts', label: '사실 확인' },
];

const steps = [
  { key: 'documents', label: '자료 등록·요약' },
  { key: 'proposals', label: 'AI 제안·피드백' },
  { key: 'content', label: '문구 편집·검토' },
  { key: 'ads', label: '광고 성과' },
];

export function Campaigns({ request }: { request: RequestApi }) {
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState('');
  const [error, setError] = useState('');
  const [removed, setRemoved] = useState(false);
  useEffect(() => {
    void request<Campaign[]>('/api/campaigns').then(setCampaigns).catch(error => setError(errorMessage(error))).finally(() => setLoading(false));
  }, [request]);

  const term = query.trim().normalize('NFC').toLowerCase();
  const found = campaigns.filter(item => [item.title, item.book_title, item.edition]
    .some(value => value.normalize('NFC').toLowerCase().includes(term)));
  return <>
    <div className="page-heading">
      <div className="page-title"><h1>캠페인</h1><ScreenGuide guide={screenGuides.campaigns} fallback="#campaign-list-title" /></div>
      <a className="button primary" href="/campaigns/new">새 캠페인</a>
    </div>
    <section aria-labelledby="campaign-list-title">
      <div className="section-heading">
        <h2 id="campaign-list-title">캠페인 목록</h2>
        {campaigns.length > 0 && <input className="list-search" type="search" aria-label="캠페인 검색" placeholder="캠페인명, 교재명, 판본 검색"
          value={query} onChange={event => setQuery(event.target.value)} />}
      </div>
      <AlertModal message={error} />
      {removed && <p role="status">캠페인을 휴지통으로 이동했습니다. <a href="/settings#trash-title">휴지통 열기</a></p>}
      {loading && <p role="status">캠페인을 불러오는 중입니다.</p>}
      {!loading && !error && !found.length && <p className="subtle">{term ? '검색어와 맞는 캠페인이 없습니다.' : '등록된 캠페인이 없습니다.'}</p>}
      <ul className="plain-list">
        {found.map(item => <li key={item.id} className="work-list-row removable-row">
          <a href={campaignLink(item.id)}><strong>{item.title}</strong>
            <small>{item.book_title} · {item.edition}{item.deadline && ` · 자료 마감 ${item.deadline}`}</small>
          </a>
          <RemoveButton request={request} url={campaignApi(item.id)} label="캠페인 삭제" title={item.title}
            description="이 캠페인의 자료, 문구, 광고 성과가 함께 숨겨집니다." onError={setError} onRemoved={() => {
              setCampaigns(current => current.filter(campaign => campaign.id !== item.id));
              setRemoved(true);
            }} />
        </li>)}
      </ul>
    </section>
  </>;
}

export function NewCampaign({ request }: { request: RequestApi }) {
  const [books, setBooks] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    void request<Campaign[]>('/api/campaigns').then(items => setBooks([...new Set(items.map(item => item.book_title))]))
      .catch(() => {});
  }, [request]);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError('');
    const fields = new FormData(event.currentTarget);
    const payload = Object.fromEntries(fields.entries());
    try {
      const campaign = await request<Campaign>('/api/campaigns', jsonRequest('POST', {
        ...payload, release_date: payload.release_date || null, deadline: payload.deadline || null,
      }));
      window.location.assign(campaignLink(campaign.id));
    } catch (error) {
      setError(errorMessage(error));
      setSaving(false);
    }
  }

  return <div className="entry-page">
    <a className="back-link" href="/campaigns">← 캠페인 목록</a>
    <div className="page-heading"><div className="page-title">
      <h1 id="new-campaign-title">새 캠페인</h1><ScreenGuide guide={screenGuides.newCampaign} />
    </div></div>
    <section aria-labelledby="new-campaign-title">
      <form className="form-stack entry-form" onSubmit={create}>
        <label>교재명<input required name="book_title" list="known-books" maxLength={160} placeholder="예: 한걸음 수학" /></label>
        <datalist id="known-books">{books.map(title => <option key={title} value={title} />)}</datalist>
        <label>판본<input required name="edition" maxLength={160} placeholder="예: 2026년판" /></label>
        <label>캠페인명<input required name="title" maxLength={160} placeholder="예: 봄 학기 출시" /></label>
        <details><summary>일정과 메모 추가 (선택)</summary>
          <div className="form-row">
            <label>교재 출시일<input name="release_date" type="date" /></label>
            <label>자료 마감<input name="deadline" type="date" /></label>
          </div>
          <label className="spaced">메모<textarea name="notes" rows={3} maxLength={5000} /></label>
        </details>
        <AlertModal message={error} />
        <div className="actions">
          <button className="primary" disabled={saving}>캠페인 만들기</button>
          <a className="button ghost" href="/campaigns">취소</a>
        </div>
      </form>
    </section>
  </div>;
}

export function CampaignDetail({ id, request }: { id: string; request: RequestApi }) {
  const [campaign, setCampaign] = useState<Campaign>();
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [showDetails, setShowDetails] = useState(false);
  const [saving, setSaving] = useState(false);
  const [helpMount, setHelpMount] = useState<HTMLDivElement | null>(null);
  const url = new URLSearchParams(window.location.search);
  const requested = url.get('tab');
  const tab = [...preparation, ...steps].some(item => item.key === requested) ? requested : 'documents';
  const stage = tab === 'proposals' || tab === 'content' || tab === 'ads' ? tab : 'documents';
  const guide = tab === 'documents' || tab === 'search' || tab === 'facts' || tab === 'proposals' ? campaignGuides[tab] : undefined;
  const link = (key: string) => campaignLink(id, new URLSearchParams({ tab: key }));
  useEffect(() => {
    void request<Campaign>(campaignApi(id)).then(setCampaign).catch(error => setError(errorMessage(error)));
    void request(`${campaignApi(id)}/open`, { method: 'POST' }).catch(error => setError(errorMessage(error)));
  }, [id, request]);

  async function update(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError('');
    setMessage('');
    setSaving(true);
    const fields = new FormData(event.currentTarget);
    try {
      const updated = await request<Campaign>(campaignApi(id), jsonRequest('PATCH', {
        title: fields.get('title'), notes: fields.get('notes'), deadline: fields.get('deadline') || null,
      }));
      setCampaign(updated);
      setShowDetails(false);
      setMessage('캠페인 정보를 저장했습니다.');
    } catch (error) { setError(errorMessage(error)); }
    finally { setSaving(false); }
  }

  async function changeAdsUsage(enabled: boolean) {
    setError('');
    setMessage('');
    setSaving(true);
    try {
      const updated = await request<Campaign>(`${campaignApi(id)}/ads/settings`, jsonRequest('PUT', { enabled }));
      setCampaign(updated);
      setMessage(enabled ? '이 캠페인의 광고 성과를 켰습니다.' : '광고 성과를 껐습니다. 저장한 성과는 조회할 수 있습니다.');
    } catch (error) { setError(errorMessage(error)); }
    finally { setSaving(false); }
  }

  if (!campaign) return error ? <>
    <AlertModal title="캠페인을 열 수 없습니다" message={error} />
    <a href="/campaigns">캠페인 목록으로 돌아가기</a>
  </> : <p role="status">캠페인을 불러오는 중입니다.</p>;
  return (
    <div className="campaign-workspace">
      <a className="back-link" href="/campaigns">← 캠페인 목록</a>
      <div className="page-heading campaign-heading">
        <div>
          <div className="page-title">
            <h1>{campaign.title}</h1>
            {guide ? <ScreenGuide guide={guide} fallback={tab === 'proposals' ? '#proposal-title' : undefined} />
              : <div className="page-help-anchor" ref={setHelpMount} />}
          </div>
          <p className="subtle campaign-meta">{campaign.book_title} · {campaign.edition}
            {campaign.release_date && <span>출시 {campaign.release_date}</span>}
            {campaign.deadline && <span>자료 마감 {campaign.deadline}</span>}
          </p>
        </div>
        <div className="actions">
          <a className="button ghost" href={`/gpt?${new URLSearchParams({ campaign: id })}`}>GPT 작업실</a>
          <button className="ghost" aria-expanded={showDetails} aria-controls="campaign-details"
            onClick={() => setShowDetails(value => !value)}>캠페인 설정</button>
        </div>
      </div>
      <section id="campaign-details" className="campaign-details" aria-label="캠페인 설정" hidden={!showDetails}>
        <form className="form-stack" onSubmit={update}>
          <div className="form-row">
            <label>캠페인명<input name="title" required maxLength={160} defaultValue={campaign.title} /></label>
            <label>자료 마감<input name="deadline" type="date" defaultValue={campaign.deadline ?? ''} /></label>
          </div>
          <label>메모<textarea name="notes" rows={3} maxLength={5000} defaultValue={campaign.notes} /></label>
          <button disabled={saving}>정보 저장</button>
        </form>
        {campaign.notes && <ExternalPermission key={campaign.notes} campaignId={id} request={request} kind="memo" label="저장한 메모" />}
        <div className="campaign-option">
          <h3>광고 성과 <span className="chip">{campaign.ads_enabled ? '사용 중' : '미사용'}</span></h3>
          <p className="subtle">성과 자료가 있는 캠페인에서 선택해 사용합니다. 끈 뒤에도 기존 기록을 볼 수 있습니다.</p>
          <div className="actions">
            <button type="button" disabled={saving} onClick={() => void changeAdsUsage(!campaign.ads_enabled)}>
              {campaign.ads_enabled ? '광고 성과 끄기' : '광고 성과 켜기'}
            </button>
            {!campaign.ads_enabled && <a className="button ghost" href={link('ads')}>광고 성과 기록 보기</a>}
          </div>
        </div>
      </section>
      {message && <p role="status">{message}</p>}
      <AlertModal message={error} />
      <div className="workspace-menu">
        <nav className="workflow-nav" aria-label="캠페인 단계">
          {steps.filter(item => item.key !== 'ads' || campaign.ads_enabled).map(item =>
            <a key={item.key} href={link(item.key)} aria-current={stage === item.key ? 'step' : undefined}>{item.label}</a>)}
        </nav>
        {stage === 'documents' && <nav className="workspace-subnav" aria-label="자료 준비 메뉴">
          {preparation.map(item => <a key={item.key} href={link(item.key)} aria-current={tab === item.key ? 'page' : undefined}>{item.label}</a>)}
        </nav>}
      </div>
      <div className="campaign-main">
        {tab === 'documents' && <DocumentsPanel campaignId={id} request={request} />}
        {tab === 'search' && <SearchPanel campaignId={id} request={request} />}
        {tab === 'facts' && <FactsPanel campaignId={id} request={request} />}
        {tab === 'proposals' && <CampaignProposals campaignId={id} request={request} />}
        {tab === 'content' && <DraftsPanel campaignId={id} request={request} helpMount={helpMount} />}
        {tab === 'ads' && <AdsPanel campaignId={id} request={request} enabled={Boolean(campaign.ads_enabled)} helpMount={helpMount} />}
      </div>
    </div>
  );
}
