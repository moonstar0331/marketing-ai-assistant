import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { AlertModal } from './modal';
import { campaignApi, campaignLink, errorMessage, jsonRequest, type DocumentSummary, type IndexStatus, type RequestApi, type Version } from './api';
import { CampaignSummary, type CampaignOverview } from './campaign-workflow';
import { SourceViewer, extractionErrors } from './source-viewer';
import { RemoveButton } from './trash';
import { SharedFolder } from './shared-folder';

export type ImportOutcome = { filename: string; error?: string; duplicate?: boolean; version?: Version };
export const acceptedDocuments = '.pdf,.png,.jpg,.jpeg,.docx,.xlsx,.md,.txt';
export const documentUploadHint = '파일당 PDF 300MiB, 이미지·Word·Excel 128MiB, 텍스트 2MiB까지 올릴 수 있습니다. 한 번에 총 400MiB를 넘지 않아야 합니다.';

const states: Record<string, string> = {
  queued: '대기', running: '처리 중', completed: '완료', partial: '일부 실패', failed: '실패', cancelled: '취소',
};

export function DocumentsPanel({ campaignId, request, quickTool, onDocumentChange }: {
  campaignId: string; request: RequestApi; quickTool?: string; onDocumentChange?: (revision: string) => void;
}) {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [index, setIndex] = useState<IndexStatus>();
  const [overview, setOverview] = useState<CampaignOverview>();
  const [summaryRevision, setSummaryRevision] = useState(0);
  const linkedVersion = new URLSearchParams(window.location.search).get('version') ?? '';
  const [selectedId, setSelectedId] = useState(linkedVersion);
  const moveToViewer = useRef(Boolean(linkedVersion));
  const viewer = useRef<HTMLDivElement>(null);
  const [target, setTarget] = useState('');
  const [outcomes, setOutcomes] = useState<ImportOutcome[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState('');
  const [removed, setRemoved] = useState(false);
  const refreshVersion = useRef(0);
  const path = campaignApi(campaignId);
  const quick = Boolean(quickTool);
  const showSummary = !quick || quickTool === 'summary';
  const refresh = useCallback(async () => {
    const version = ++refreshVersion.current;
    try {
      const [items, status] = await Promise.all([
        request<DocumentSummary[]>(`${path}/documents`),
        quick ? undefined : request<IndexStatus>(`${path}/search/index`),
      ]);
      if (version !== refreshVersion.current) return;
      setDocuments(items);
      setIndex(status);
    } catch (error) { if (version === refreshVersion.current) setError(errorMessage(error)); }
    finally { if (version === refreshVersion.current) setLoading(false); }
  }, [path, quick, request]);

  useEffect(() => {
    void refresh();
    const interval = window.setInterval(() => void refresh(), 1600);
    return () => window.clearInterval(interval);
  }, [refresh]);

  const selected = documents.flatMap(document => document.versions).find(version => version.id === selectedId);
  const documentState = documents.flatMap(document => document.versions.filter(item => item.active).map(item =>
    `${item.id}:${item.status}:${item.progress.completed}:${item.approved}`)).join(',');
  const uploadedState = documents.flatMap(document => document.versions.filter(item => !item.active).map(item =>
    `${item.id}:${item.status}:${item.progress.completed}`)).join(',');
  useEffect(() => {
    onDocumentChange?.(`${documentState}/${uploadedState}/${summaryRevision}`);
  }, [documentState, onDocumentChange, summaryRevision, uploadedState]);
  useEffect(() => {
    if (!showSummary || !documentState) { setOverview(undefined); return; }
    const controller = new AbortController();
    void request<CampaignOverview>(`${path}/workflow/overview`, { signal: controller.signal }).then(value => {
      if (!controller.signal.aborted) setOverview(value);
    }).catch(error => { if (!controller.signal.aborted) setError(errorMessage(error)); });
    return () => controller.abort();
  }, [documentState, path, request, showSummary, summaryRevision]);
  const processing = documents.some(document => document.versions.some(item => item.active && ['queued', 'running'].includes(item.status)));
  const viewedId = selected?.id;
  useEffect(() => {
    if (viewedId && moveToViewer.current) {
      moveToViewer.current = false;
      viewer.current?.focus();
    }
  }, [viewedId]);

  function showOriginal(version: Version) {
    if (selectedId === version.id) {
      viewer.current?.focus();
    } else {
      moveToViewer.current = true;
      setSelectedId(version.id);
    }
  }

  async function importFiles(data: FormData) {
    const query = target ? `?document_id=${encodeURIComponent(target)}` : '';
    setUploading(true);
    setError('');
    setOutcomes([]);
    try {
      const result = await request<ImportOutcome[]>(`${path}/documents${query}`, { method: 'POST', body: data });
      setOutcomes(result);
      const version = result.find(item => item.version)?.version;
      if (version && !quick) setSelectedId(version.id);
      await refresh();
      return result.every(item => !item.error);
    } catch (error) { setError(errorMessage(error)); return false; }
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
      if (result.version && !quick) setSelectedId(result.version.id);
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

  const upload = <>
    {!quickTool && <p className="subtle">교재 소개서, 원고, 스캔 이미지를 올리세요.</p>}
    {documents.length > 0 && <details>
      <summary>등록 위치 {target ? '· 기존 자료의 새 버전' : '· 새 자료'}</summary>
      <label>등록 위치<select value={target} onChange={event => setTarget(event.target.value)}>
        <option value="">새 자료</option>
        {documents.map(document => <option key={document.id} value={document.id}>{document.title}의 새 버전</option>)}
      </select></label>
    </details>}
    <form className="form-stack" onSubmit={async event => {
      event.preventDefault();
      const form = event.currentTarget;
      if (await importFiles(new FormData(form))) form.reset();
    }}>
      <label>파일 선택<input required name="files" type="file" multiple={!target} accept={acceptedDocuments} aria-describedby="document-upload-hint" /></label>
      <small id="document-upload-hint">{documentUploadHint}</small>
      <button className="primary" disabled={uploading}>{uploading ? '올리는 중…' : quickTool ? '파일 추가' : '파일 등록'}</button>
    </form>
    <SharedFolder key={target} accept={acceptedDocuments} busy={uploading} limit={target ? 1 : 12} onImport={importFiles} />
    <details className="spaced">
      <summary>텍스트 직접 입력</summary>
      <form className="form-stack" onSubmit={importText}>
        <label>자료 제목<input required name="title" maxLength={160} /></label>
        <label>본문<textarea required name="text" rows={4} /></label>
        <button disabled={uploading}>텍스트 등록</button>
      </form>
    </details>
    {outcomes.length > 0 && <ul role="status" className="plain-list status-message">
      {outcomes.map((item, i) => <li key={`${item.filename}-${i}`}>
        {item.filename} · {item.error ?? (item.duplicate ? '기존 버전과 같은 자료입니다.' : '처리 대기열에 추가했습니다.')}
      </li>)}
    </ul>}
  </>;
  const versionState = (version: Version) => <span className="chip version-state" data-status={version.status}>
    {states[version.status] ?? version.status}
  </span>;
  const openOriginal = (version: Version) => <button className={quickTool ? 'ghost version-open' : 'link-button version-open'}
    type="button" onClick={() => showOriginal(version)} aria-pressed={selectedId === version.id}>
    {quickTool ? '원문 열기' : `${version.version}판 · ${version.filename}`}
  </button>;
  const approveButton = (version: Version) => <button type="button" disabled={!version.approved && version.progress.completed === 0}
    onClick={() => void changeVersion(version, 'approve')}>{version.approved ? '근거 사용 중지' : '근거로 사용'}</button>;
  const cancelButton = (version: Version) => ['queued', 'running'].includes(version.status) &&
    <button className="document-cancel" type="button" onClick={() => void changeVersion(version, 'cancel')}>처리 취소</button>;
  const library = <>
    {removed && <p role="status" className="status-success">자료를 휴지통으로 이동했습니다. <a href="/settings#trash-title">휴지통 열기</a></p>}
    {loading ? <p role="status">등록 자료를 불러오는 중입니다.</p> : documents.length === 0 && <p className="empty">등록된 자료가 없습니다.</p>}
    {documents.length > 0 && <ul className="document-list">
      {documents.map(document => {
        const headingVersion = quickTool ? (document.versions.find(version => version.active) ?? document.versions[0]) : undefined;
        const approveVersion = quickTool ? undefined : (document.versions.find(version => version.active) ?? document.versions[0]);
        return <li className="document-entry" key={document.id}>
          <div className="document-heading">
            <div className="document-identity">
              <h3>{document.title}</h3>
              {headingVersion && versionState(headingVersion)}
            </div>
            <div className="document-actions">
              {headingVersion && cancelButton(headingVersion)}
              {headingVersion && openOriginal(headingVersion)}
              {approveVersion && approveButton(approveVersion)}
              <RemoveButton request={request} url={`${path}/documents/${encodeURIComponent(document.id)}`} label="자료 삭제" title={document.title}
                description="이 자료의 모든 버전이 함께 숨겨집니다." onError={setError} onRemoved={() => {
                  setDocuments(current => current.filter(item => item.id !== document.id));
                  setTarget(current => current === document.id ? '' : current);
                  setSelectedId(current => document.versions.some(version => version.id === current) ? '' : current);
                  setRemoved(true);
                  void refresh();
                }} />
            </div>
          </div>
          <div className="version-list">
            {document.versions.map(version => <div className="version-row" key={version.id}>
              <div className="version-details">
                {!quickTool && <div className="document-identity">{openOriginal(version)}{versionState(version)}</div>}
                <div className="version-summary">
                  {quickTool && version !== headingVersion && versionState(version)}
                  <small>완료 {version.progress.completed}/{version.progress.pending + version.progress.completed + version.progress.failed}</small>
                  <small>실패 {version.progress.failed}</small>
                  {!quickTool && version.active && <small>적용 버전</small>}
                  {!quickTool && version.approved && <small>근거로 사용 중</small>}
                </div>
                {!['queued', 'running'].includes(version.status) && Object.entries(version.failures ?? {}).map(([code, count]) =>
                  <small className="version-error error-text" key={code}>실패 {count}건 · {extractionErrors[code] ?? '추출에 실패했습니다.'}</small>)}
              </div>
              <div className="version-actions">
                {quickTool && version !== headingVersion && openOriginal(version)}
                {!quickTool && version !== approveVersion && approveButton(version)}
                {!version.active && <button type="button" disabled={version.progress.completed === 0}
                  onClick={() => void changeVersion(version, 'activate')}>이 버전 적용</button>}
                {['failed', 'partial', 'cancelled'].includes(version.status) && <button type="button" onClick={() => void changeVersion(version, 'retry')}>남은 항목 재시도</button>}
                {version !== headingVersion && cancelButton(version)}
              </div>
            </div>)}
          </div>
        </li>;
      })}
    </ul>}
    {index && index.total > 0 && <details><summary>AI 검색 준비 상태</summary>
      <p>준비 완료 {index.embedded}/{index.total}{index.unavailable && <> · <a href="/settings#model-title">AI 연결 확인</a></>}</p>
    </details>}
  </>;

  return (
    <>
      <AlertModal message={error} />
      <div className="workflow-documents">
        {quickTool ? <details><summary id="quick-add-materials">자료 추가</summary>{upload}</details> : <section aria-labelledby="import-title">
          <h2 id="import-title">자료 등록</h2>{upload}
        </section>}
        {showSummary && <CampaignSummary overview={overview} campaignId={campaignId} processing={processing} quickTool={quickTool} />}
        {quickTool ? <details open={linkedVersion || documents.some(document => document.versions.some(version =>
          ['failed', 'partial', 'cancelled'].includes(version.status))) ? true : undefined}>
          <summary>올린 자료 {documents.length}개{processing && ' · 읽는 중'}</summary>{library}
        </details> : <section aria-labelledby="document-list-title">
          <div className="section-heading"><h2 id="document-list-title">등록한 자료</h2>
            {documents.some(document => document.versions.some(version => version.active && version.approved)) &&
              <a className="button" href={campaignLink(campaignId, new URLSearchParams({ tab: 'content', channel: 'press_request' }))}>보도자료 요청서 작성</a>}
          </div>{library}
        </section>}
      </div>
      {selected && <div className="source-destination" ref={viewer} tabIndex={-1} role="region" aria-label="선택한 원문">
        <SourceViewer key={selected.id} campaignId={campaignId} version={selected} request={request} onCorrection={() => setSummaryRevision(value => value + 1)} />
      </div>}
    </>
  );
}
