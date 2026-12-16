import { useEffect, useState, type FormEvent } from 'react';
import { campaignApi, campaignLink, errorMessage, jsonRequest, type Campaign, type RequestApi } from './api';
import { AdsPanel } from './ads-panel';
import { DocumentsPanel } from './documents';
import { DraftsPanel } from './drafts-panel';
import { FactsPanel } from './facts-panel';
import { SearchPanel } from './search';

const tabs = [
  { key: 'documents', label: '교재 자료' },
  { key: 'search', label: '근거 검색' },
  { key: 'facts', label: '사실표' },
  { key: 'content', label: '산출물' },
  { key: 'ads', label: '광고 성과' },
];

export function Campaigns({ request }: { request: RequestApi }) {
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    void request<Campaign[]>('/api/campaigns').then(setCampaigns).catch(error => setError(errorMessage(error))).finally(() => setLoading(false));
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

  return (
    <div className="work-grid">
      <section aria-labelledby="campaign-list-title">
        <h2 id="campaign-list-title">작업 목록</h2>
        {loading ? <p role="status">작업을 불러오는 중입니다.</p> : campaigns.length === 0 && <p>등록된 캠페인이 없습니다.</p>}
        <ul className="plain-list">
          {campaigns.map(campaign => (
            <li key={campaign.id} className="list-row">
              <a href={campaignLink(campaign.id)}>{campaign.title}</a>
              <small>{campaign.book_title} · {campaign.edition}{campaign.deadline ? ` · 마감 ${campaign.deadline}` : ''}</small>
            </li>
          ))}
        </ul>
      </section>
      <section aria-labelledby="new-campaign-title">
        <h2 id="new-campaign-title">새 캠페인</h2>
        <form className="form-stack" onSubmit={create}>
          <label>교재명<input required name="book_title" list="known-books" maxLength={160} /></label>
          <datalist id="known-books">{[...new Set(campaigns.map(item => item.book_title))].map(title => <option key={title} value={title} />)}</datalist>
          <label>판본<input required name="edition" maxLength={160} /></label>
          <label>캠페인명<input required name="title" maxLength={160} /></label>
          <div className="form-row">
            <label>교재 출시일<input name="release_date" type="date" /></label>
            <label>자료 마감<input name="deadline" type="date" /></label>
          </div>
          <label>메모<textarea name="notes" rows={3} maxLength={5000} /></label>
          <button className="primary" disabled={saving}>캠페인 만들기</button>
        </form>
        {error && <p role="alert" className="error-text">{error}</p>}
      </section>
    </div>
  );
}

export function CampaignDetail({ id, request }: { id: string; request: RequestApi }) {
  const [campaign, setCampaign] = useState<Campaign>();
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const url = new URLSearchParams(window.location.search);
  const tab = url.get('tab') ?? 'documents';
  useEffect(() => {
    void request<Campaign>(campaignApi(id)).then(setCampaign).catch(error => setError(errorMessage(error)));
    void request(`${campaignApi(id)}/open`, { method: 'POST' }).catch(error => setError(errorMessage(error)));
  }, [id, request]);

  async function update(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError('');
    setMessage('');
    const fields = new FormData(event.currentTarget);
    try {
      const updated = await request<Campaign>(campaignApi(id), jsonRequest('PATCH', {
        title: fields.get('title'), notes: fields.get('notes'), deadline: fields.get('deadline') || null,
      }));
      setCampaign(updated);
      setMessage('캠페인 메모와 마감을 저장했습니다.');
    } catch (error) { setError(errorMessage(error)); }
  }

  if (!campaign) return <p role={error ? 'alert' : 'status'}>{error || '캠페인을 불러오는 중입니다.'}</p>;
  return (
    <div className="campaign-layout">
      <aside className="campaign-rail" aria-label="캠페인 메뉴">
        <a className="back" href="/campaigns">← 캠페인 목록</a>
        <p className="subtle">{campaign.book_title} · {campaign.edition}</p>
        <h1>{campaign.title}</h1>
        {(campaign.release_date || campaign.deadline) && <div className="rail-dates">
          {campaign.release_date && <span>교재 출시 <strong>{campaign.release_date}</strong></span>}
          {campaign.deadline && <span>자료 마감 <strong>{campaign.deadline}</strong></span>}
        </div>}
        <nav className="rail-nav" aria-label="캠페인 작업">
          {tabs.map(item => <a key={item.key} aria-current={tab === item.key ? 'page' : undefined}
            href={campaignLink(id, new URLSearchParams({ tab: item.key }))}>{item.label}</a>)}
        </nav>
      </aside>
      <div className="campaign-main">
        <details className="campaign-details">
          <summary>메모와 일정{campaign.deadline ? ` · 마감 ${campaign.deadline}` : ''}</summary>
          {campaign.release_date && <p>교재 출시일 {campaign.release_date}</p>}
          <form className="form-stack" onSubmit={update}>
            <div className="form-row">
              <label>캠페인명<input name="title" required maxLength={160} defaultValue={campaign.title} /></label>
              <label>자료 마감<input name="deadline" type="date" defaultValue={campaign.deadline ?? ''} /></label>
            </div>
            <label>메모<textarea name="notes" rows={3} maxLength={5000} defaultValue={campaign.notes} /></label>
            <button>저장</button>
          </form>
          {message && <p role="status">{message}</p>}
          {error && <p role="alert" className="error-text">{error}</p>}
        </details>
        {tab === 'documents' && <DocumentsPanel campaignId={id} request={request} />}
        {tab === 'search' && <SearchPanel campaignId={id} request={request} />}
        {tab === 'facts' && <FactsPanel campaignId={id} request={request} />}
        {tab === 'content' && <DraftsPanel campaignId={id} request={request} />}
        {tab === 'ads' && <AdsPanel campaignId={id} request={request} />}
        {error && <p role="alert" className="error-text">{error}</p>}
      </div>
    </div>
  );
}
