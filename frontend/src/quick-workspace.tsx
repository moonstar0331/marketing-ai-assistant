import { useEffect, useState } from 'react';
import { campaignApi, errorMessage, quickLink, type Campaign, type RequestApi } from './api';
import { AgentPlanPanel } from './agent-panel';
import { CampaignProposals } from './campaign-workflow';
import { acceptedDocuments, documentUploadHint, DocumentsPanel, type ImportOutcome } from './documents';
import { DraftsPanel } from './drafts-panel';
import { FactsPanel } from './facts-panel';
import { InstagramWorkspace } from './instagram-workspace';
import { PromoteQuick } from './launch-package';
import { AlertModal } from './modal';
import { ScreenGuide, quickGuides } from './screen-guide';
import { SharedFolder } from './shared-folder';
import { RemoveButton } from './trash';

const tools = {
  summary: '문서 요약·핵심 단어',
  facts: '교재 정보 확인',
  launch: '출간 홍보 묶음',
  agent: 'AI 작업 계획',
  press_request: '보도자료 요청서',
  press: '보도자료',
  banner15: '배너 15자',
  banner21: '배너 21자',
  instagram: '인스타그램 게시물',
  edit: '문구 편집·검토',
} as const;
type QuickTool = keyof typeof tools;
const toolIds = Object.keys(tools) as QuickTool[];

function selectedTool(): QuickTool {
  const value = new URLSearchParams(window.location.search).get('tool');
  return toolIds.find(id => id === value) ?? 'summary';
}

export function QuickStartLinks() {
  return <nav className="quick-links" aria-labelledby="home-quick-title">
    {toolIds.filter(id => id !== 'edit').map(id => <a className="button" key={id} href={quickLink(undefined, new URLSearchParams({ tool: id }))}><span>{tools[id]}</span></a>)}
  </nav>;
}

export function QuickWorkspace({ workId, request }: { workId?: string; request: RequestApi }) {
  const [tool, setTool] = useState(selectedTool);
  const [work, setWork] = useState<Campaign>();
  const [history, setHistory] = useState<Campaign[]>();
  const [outcomes, setOutcomes] = useState<ImportOutcome[]>([]);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState('');
  const [documentRevision, setDocumentRevision] = useState('');
  const [helpMount, setHelpMount] = useState<HTMLDivElement | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const load = workId
      ? request<Campaign>(`/api/quick/${encodeURIComponent(workId)}`, { signal: controller.signal }).then(setWork)
      : request<Campaign[]>('/api/quick', { signal: controller.signal }).then(setHistory);
    void load.catch(failure => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, [workId, request]);

  function chooseTool(id: QuickTool) {
    setTool(id);
    const query = new URLSearchParams(window.location.search);
    query.set('tool', id);
    if (id !== 'agent') query.delete('run');
    if (id !== 'facts') {
      query.delete('followup');
      query.delete('suggestion');
    }
    if (id !== 'edit') {
      query.delete('draft');
      query.delete('revision');
      query.delete('step');
    }
    window.history.replaceState(null, '', quickLink(work?.id, query));
  }

  async function upload(data: FormData) {
    setUploading(true);
    setError('');
    setOutcomes([]);
    try {
      const result = await request<{ work: Campaign | null; outcomes: ImportOutcome[] }>('/api/quick', {
        method: 'POST', body: data,
      });
      setOutcomes(result.outcomes.filter(item => item.error));
      if (result.work) {
        window.history.replaceState(null, '', quickLink(result.work.id, new URLSearchParams({ tool })));
        setWork(result.work);
      }
      return Boolean(result.work);
    } catch (failure) { setError(errorMessage(failure)); return false; }
    finally { setUploading(false); }
  }

  return <>
    <div className="page-heading">
      <div>
        <div className="page-title">
          <h1>빠른 작업</h1>
          {tool === 'edit' ? <div className="page-help-anchor" ref={setHelpMount} />
            : (!workId || work) && <ScreenGuide key={tool} guide={quickGuides[tool]}
              fallback="#quick-add-materials, [aria-labelledby='quick-upload-title'] input[name='files']" />}
        </div>
        {work && <p className="subtle">{work.title}</p>}
      </div>
      {work && <div className="actions page-actions">
      <a className="button" href={quickLink(undefined, new URLSearchParams({ tool: tool === 'edit' ? 'launch' : tool }))}>새 작업</a>
        <RemoveButton request={request} url={campaignApi(work.id)} label="빠른 작업 삭제" title={work.title}
          description="이 작업에 올린 자료와 만든 제안이 함께 이동합니다."
          onError={setError} onRemoved={() => window.location.assign(quickLink())} />
      </div>}
    </div>
    <AlertModal message={error} />
    {(!workId || work) && <nav className="quick-switch" aria-label="할 작업">
      {toolIds.filter(id => id !== 'edit' || work).map(id => <button type="button" className={id === tool ? 'primary' : ''} aria-pressed={id === tool}
        key={id} disabled={uploading} onClick={() => chooseTool(id)}>{tools[id]}</button>)}
    </nav>}
    {outcomes.length > 0 && <ul className="plain-list status-message error-text" role="status">
      {outcomes.map((outcome, index) => <li className="error-text" key={index}>{outcome.filename} · {outcome.error}</li>)}
    </ul>}
    {work ? <>
      <DocumentsPanel campaignId={work.id} request={request} quickTool={tool} onDocumentChange={setDocumentRevision} />
      {tool === 'agent' && <AgentPlanPanel key={work.id} workId={work.id} request={request} documentRevision={documentRevision} />}
      {tool === 'facts' && <FactsPanel campaignId={work.id} request={request} quickTool={tool}
        documentRevision={documentRevision} onLaunch={() => chooseTool('launch')} />}
      {tool === 'edit' && <DraftsPanel campaignId={work.id} request={request} quick helpMount={helpMount} />}
      {tool === 'instagram' && <InstagramWorkspace key={work.id} campaignId={work.id} request={request} documentRevision={documentRevision} />}
      {tool !== 'summary' && tool !== 'facts' && tool !== 'edit' && tool !== 'agent' && tool !== 'instagram' && <CampaignProposals key={tool} campaignId={work.id} request={request} quickTool={tool}
        documentRevision={documentRevision} />}
      {tool === 'launch' && <PromoteQuick work={work} request={request} />}
    </> : workId ? (error ? <a href={quickLink()}>빠른 작업 목록으로 돌아가기</a>
      : <p role="status">자료를 불러오는 중입니다.</p>) : <div className="quick-start-layout">
      <section className="quick-upload" aria-labelledby="quick-upload-title">
        <h2 id="quick-upload-title">참고자료 올리기</h2>
        <p className="subtle" id="quick-upload-hint">교재 소개서나 원고를 올리면 바로 작업할 수 있습니다. PDF, Word, Excel, 이미지, 텍스트 파일을 여러 개 선택할 수 있습니다.</p>
        <form className="form-stack" onSubmit={event => {
          event.preventDefault();
          void upload(new FormData(event.currentTarget));
        }}>
          <label>파일 선택<input type="file" name="files" required multiple accept={acceptedDocuments} aria-describedby="quick-upload-hint quick-upload-limit" /></label>
          <small id="quick-upload-limit">{documentUploadHint}</small>
          <button className="primary" disabled={uploading}>{uploading ? '파일 올리는 중…' : '파일 올리기'}</button>
        </form>
        <SharedFolder accept={acceptedDocuments} busy={uploading} onImport={upload} />
      </section>
      {!!history?.length && <section className="quick-history" aria-labelledby="quick-history-title">
        <h2 id="quick-history-title">이전 작업</h2>
        <ul className="plain-list">
          {history.map(item => <li key={item.id} className="work-list-row">
            <a href={quickLink(item.id, new URLSearchParams({ tool }))}><strong>{item.title}</strong>
              <small>{new Date(item.last_opened ?? item.created_at).toLocaleDateString()}</small>
            </a>
          </li>)}
        </ul>
      </section>}
    </div>}
  </>;
}
