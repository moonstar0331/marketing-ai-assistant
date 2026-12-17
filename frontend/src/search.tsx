import { useEffect, useState, type FormEvent } from 'react';
import { AlertModal } from './modal';
import { campaignApi, campaignLink, errorMessage, type DocumentSummary, type IndexStatus, type RequestApi } from './api';
import { sourceLabel, type Locator } from './source-viewer';

type Hit = {
  revision_id: number; text: string; locator: Locator; block_id: string; unit_key: string; version_id: string;
  version: number; filename: string; campaign_id: string; campaign_title: string; edition: string;
  matched_by: ('keyword' | 'semantic')[]; needs_review: boolean;
};
type SearchResult = { mode: 'hybrid' | 'keywords' | 'keywords_fallback'; hits: Hit[] };

export function SearchPanel({ campaignId, request }: { campaignId: string; request: RequestApi }) {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [index, setIndex] = useState<IndexStatus>();
  const [results, setResults] = useState<SearchResult>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const path = campaignApi(campaignId);

  useEffect(() => {
    void request<DocumentSummary[]>(`${path}/documents`).then(setDocuments).catch(error => setError(errorMessage(error)));
    const refresh = () => void request<IndexStatus>(`${path}/search/index`).then(setIndex).catch(() => {});
    refresh();
    const interval = window.setInterval(refresh, 2000);
    return () => window.clearInterval(interval);
  }, [path, request]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const query = new URLSearchParams({
      q: String(data.get('q') ?? ''), include_editions: String(data.get('include') === 'on'), semantic: String(data.get('semantic') === 'on'),
    });
    const version = data.get('version');
    if (version) query.set('version_id', String(version));
    setLoading(true);
    setError('');
    try { setResults(await request<SearchResult>(`${path}/search?${query}`)); }
    catch (error) { setError(errorMessage(error)); }
    finally { setLoading(false); }
  }

  return (
    <section aria-labelledby="search-title">
      <h2 id="search-title">근거 찾기</h2>
      <p className="subtle">검색 승인한 자료가 대상입니다.{index && ` · 의미 검색 준비 ${index.embedded}/${index.total}`}</p>
      <form className="form-stack" onSubmit={submit}>
        <label>검색어<input required name="q" maxLength={160} placeholder="예: 문항 수 또는 교육과정" /></label>
        <label>문서 버전<select name="version" defaultValue="">
          <option value="">적용 버전 전체</option>
          {documents.flatMap(document => document.versions.filter(version => version.approved).map(version =>
            <option key={version.id} value={version.id}>{version.filename} · {version.version}판</option>,
          ))}
        </select></label>
        <div className="actions">
          <label className="check"><input type="checkbox" name="include" /> 다른 판본 포함</label>
          <label className="check"><input type="checkbox" name="semantic" defaultChecked /> 관련 표현도 찾기</label>
          <button disabled={loading}>검색</button>
        </div>
      </form>
      <AlertModal message={error} />
      {loading && <p role="status">근거를 찾고 있습니다.</p>}
      {results?.mode === 'keywords_fallback' && <p role="status">의미 검색을 사용할 수 없어 현재 키워드 결과를 표시합니다.</p>}
      {results && !results.hits.length && <p>해당 범위에서 찾은 근거가 없습니다.</p>}
      <ol className="plain-list search-results">{results?.hits.map(hit => (
        <li key={hit.revision_id}>
          <a href={campaignLink(hit.campaign_id, new URLSearchParams({
            version: hit.version_id, unit: hit.unit_key, block: hit.block_id, rev: String(hit.revision_id),
          }))}>{hit.filename} · {sourceLabel(hit.locator)}</a>
          <small>{hit.edition} · {hit.version}판 · {hit.campaign_title} · {hit.matched_by.map(value => value === 'keyword' ? '키워드' : '의미').join(' + ')}
            {hit.needs_review && ' · 원문 확인 필요'}</small>
          <p className="preserve">{hit.text}</p>
        </li>
      ))}</ol>
    </section>
  );
}
