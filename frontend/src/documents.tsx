import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { campaignApi, errorMessage, jsonRequest, type DocumentSummary, type IndexStatus, type RequestApi, type Version } from './api';
import { SourceViewer } from './source-viewer';

type ImportOutcome = { filename: string; error?: string; duplicate?: boolean; version?: Version };

const states: Record<string, string> = {
  queued: '대기', running: '처리 중', completed: '완료', partial: '일부 실패', failed: '실패', cancelled: '취소',
};

export function DocumentsPanel({ campaignId, request }: { campaignId: string; request: RequestApi }) {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [index, setIndex] = useState<IndexStatus>();
  const [selectedId, setSelectedId] = useState(new URLSearchParams(window.location.search).get('version') ?? '');
  const [target, setTarget] = useState('');
  const [outcomes, setOutcomes] = useState<ImportOutcome[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState('');
  const path = campaignApi(campaignId);
  const refresh = useCallback(async () => {
    try {
      const [items, status] = await Promise.all([request<DocumentSummary[]>(`${path}/documents`), request<IndexStatus>(`${path}/search/index`)]);
      setDocuments(items);
      setIndex(status);
    } catch (error) { setError(errorMessage(error)); }
    finally { setLoading(false); }
  }, [path, request]);

  useEffect(() => {
    void refresh();
    const interval = window.setInterval(() => void refresh(), 1600);
    return () => window.clearInterval(interval);
  }, [refresh]);

  const selected = documents.flatMap(document => document.versions).find(version => version.id === selectedId);

  async function importFiles(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const query = target ? `?document_id=${encodeURIComponent(target)}` : '';
    setUploading(true);
    setError('');
    setOutcomes([]);
    try {
      const result = await request<ImportOutcome[]>(`${path}/documents${query}`, { method: 'POST', body: data });
      setOutcomes(result);
      const version = result.find(item => item.version)?.version;
      if (version) setSelectedId(version.id);
      form.reset();
      await refresh();
    } catch (error) { setError(errorMessage(error)); }
    finally { setUploading(false); }
  }

  async function importText(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    setUploading(true);
    setError('');
    setOutcomes([]);
    try {
      const result = await request<ImportOutcome>(`${path}/documents/text`, jsonRequest('POST', {
        title: data.get('title'), text: data.get('text'), document_id: target || null,
      }));
      setOutcomes([result]);
      if (result.version) setSelectedId(result.version.id);
      form.reset();
      await refresh();
    } catch (error) { setError(errorMessage(error)); }
    finally { setUploading(false); }
  }

  async function changeVersion(version: Version, action: 'approve' | 'activate' | 'retry' | 'cancel') {
    setError('');
    try {
      const url = `${path}/versions/${version.id}`;
      if (action === 'approve' || action === 'activate') {
        await request(url, jsonRequest('PATCH', action === 'approve' ? { approved: !version.approved } : { activate: true }));
      } else { await request(`${url}/${action}`, { method: 'POST' }); }
      await refresh();
    } catch (error) { setError(errorMessage(error)); }
  }

  return (
    <>
      {error && <p role="alert" className="error-text">{error}</p>}
      <div className="work-grid document-grid">
        <section aria-labelledby="import-title">
          <h2 id="import-title">자료 등록</h2>
          <label className="spaced">등록 위치<select value={target} onChange={event => setTarget(event.target.value)}>
            <option value="">새 자료</option>
            {documents.map(document => <option key={document.id} value={document.id}>{document.title}의 새 버전</option>)}
          </select></label>
          <form className="form-stack" onSubmit={importFiles}>
            <label>파일 선택<input aria-label="파일 선택" required name="files" type="file" multiple={!target} accept=".pdf,.png,.jpg,.jpeg,.docx,.md,.txt" /></label>
            <button disabled={uploading}>파일 등록</button>
          </form>
          <details className="spaced">
            <summary>텍스트 직접 입력</summary>
            <form className="form-stack" onSubmit={importText}>
              <label>자료 제목<input required name="title" maxLength={160} /></label>
              <label>본문<textarea required name="text" rows={4} /></label>
              <button disabled={uploading}>텍스트 등록</button>
            </form>
          </details>
          {outcomes.length > 0 && <ul role="status" className="plain-list spaced">
            {outcomes.map((item, i) => <li key={`${item.filename}-${i}`}>
              {item.filename} · {item.error ?? (item.duplicate ? '기존 버전과 같은 자료입니다.' : '처리 대기열에 추가했습니다.')}
            </li>)}
          </ul>}
        </section>
        <section aria-labelledby="document-list-title">
          <h2 id="document-list-title">문서 버전</h2>
          {index && index.total > 0 && <p className="subtle">의미 검색 준비 {index.embedded}/{index.total}{index.unavailable ? ' · 모델 연결 확인 필요' : ''}</p>}
          {loading ? <p role="status">등록 자료를 불러오는 중입니다.</p> : documents.length === 0 && <p>등록된 자료가 없습니다.</p>}
          {documents.map(document => (
            <div className="document-entry" key={document.id}>
              <h3>{document.title}</h3>
              {document.versions.map(version => (
                <div className="version-row" key={version.id}>
                  <button className="link-button" type="button" onClick={() => setSelectedId(version.id)} aria-pressed={selectedId === version.id}>
                    {version.version}판 · {version.filename}
                  </button>
                  <small>{states[version.status] ?? version.status} · 완료 {version.progress.completed} · 실패 {version.progress.failed}
                    {version.active && ' · 적용 버전'}{version.approved && ' · 검색 승인'}</small>
                  <div className="actions">
                    <button type="button" onClick={() => void changeVersion(version, 'approve')}>{version.approved ? '검색 승인 해제' : '검색 승인'}</button>
                    {!version.active && <button type="button" onClick={() => void changeVersion(version, 'activate')}>이 버전 적용</button>}
                    {['failed', 'partial', 'cancelled'].includes(version.status) && <button type="button" onClick={() => void changeVersion(version, 'retry')}>남은 항목 재시도</button>}
                    {['queued', 'running'].includes(version.status) && <button type="button" onClick={() => void changeVersion(version, 'cancel')}>처리 취소</button>}
                  </div>
                </div>
              ))}
            </div>
          ))}
        </section>
      </div>
      {selected && <SourceViewer key={selected.id} campaignId={campaignId} version={selected} request={request} />}
    </>
  );
}
