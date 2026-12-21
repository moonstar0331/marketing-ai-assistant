import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { campaignApi, errorMessage, jsonRequest, quickLink, type RequestApi } from './api';
import { CampaignProposals, agentRunStates, type AgentRunSummary } from './campaign-workflow';
import { evidenceLink, type Candidate, type Evidence } from './editorial-types';
import { AlertModal } from './modal';
import { sourceLabel } from './source-viewer';

const outputs = { press_request: '보도자료 요청서', banner15: '배너 15자', banner21: '배너 21자' } as const;
type Output = keyof typeof outputs;
const outputIds = Object.keys(outputs) as Output[];
const materialStates: Record<string, string> = {
  queued: '대기', running: '처리 중', completed: '완료', partial: '일부 실패', failed: '실패', cancelled: '취소',
};
const labels = { confirmed: '확인 완료', missing: '근거 없음', conflict: '값이 다름', ocr_review: '원문 대조 필요', confirmation: '확인 전' };

type Plan = {
  status: 'choose_outputs' | 'needs_materials' | 'processing_materials' | 'needs_review' | 'ready';
  message: string;
  outputs: { id: Output; label: string }[];
  steps: { id: string; label: string; description: string }[];
  materials: { id: string; filename: string; status: string }[];
  highlights: Evidence[];
  keywords: string[];
  excluded_sources: number;
  facts: { field: string; label: string; state: keyof typeof labels; message: string; candidates: Candidate[]; confirmed_id: string | null }[];
};

function SourceLink({ source }: { source: Evidence }) {
  return <a href={evidenceLink(source, 'agent')} target="_blank" rel="noreferrer">
    {source.filename} · {sourceLabel(source.locator)}
  </a>;
}

export function AgentPlanPanel({ workId, request, documentRevision }: {
  workId: string; request: RequestApi; documentRevision: string;
}) {
  const [goal, setGoal] = useState('');
  const [selected, setSelected] = useState<Output[]>([]);
  const [result, setResult] = useState<{ plan: Plan; documentRevision: string }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [runs, setRuns] = useState<AgentRunSummary[]>([]);
  const [runId, setRunId] = useState(() => new URLSearchParams(window.location.search).get('run') ?? '');
  const plan = result?.plan;

  useEffect(() => {
    const controller = new AbortController();
    void request<AgentRunSummary[]>(`${campaignApi(workId)}/agent/runs`, { signal: controller.signal }).then(value => {
      if (!controller.signal.aborted) setRuns(current => [...current, ...value.filter(run => !current.some(item => item.id === run.id))].slice(0, 20));
    }).catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)); });
    return () => controller.abort();
  }, [request, workId]);

  const openRun = useCallback((id = '') => {
    setRunId(id);
    const query = new URLSearchParams(window.location.search);
    if (id) query.set('run', id); else query.delete('run');
    window.history.replaceState(null, '', quickLink(workId, query));
  }, [workId]);

  const showRun = useCallback((run: AgentRunSummary, open?: boolean) => {
    setRuns(current => current.some(item => item.id === run.id)
      ? current.map(item => item.id === run.id ? run : item) : [run, ...current].slice(0, 20));
    if (open) openRun(run.id);
  }, [openRun]);

  async function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      const plan = await request<Plan>(`${campaignApi(workId)}/agent/plan`, jsonRequest('POST', { goal, outputs: selected }));
      setResult({ plan, documentRevision });
      openRun();
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  return <section className="task-panel spaced-section" aria-labelledby="agent-plan-title">
    <h2 id="agent-plan-title">AI 작업 계획</h2>
    <p className="subtle">원하는 결과를 적거나 고르면 참고자료에서 확인할 항목과 작업 순서를 보여줍니다.</p>
    <form className="form-stack" onSubmit={event => void preview(event)}>
      <label>작업 목표<textarea rows={2} maxLength={500} value={goal} disabled={busy} placeholder="보도자료 요청서와 21자 배너를 준비해 줘"
        onChange={event => { setGoal(event.target.value); setResult(undefined); }} /></label>
      <fieldset className="selection-list" disabled={busy}>
        <legend>만들 결과</legend>
        <div className="actions">
          {outputIds.map(output => <label className="check" key={output}>
            <input type="checkbox" checked={selected.includes(output)} onChange={event => {
              setSelected(event.target.checked ? [...selected, output] : selected.filter(item => item !== output));
              setResult(undefined);
            }} />{outputs[output]}
          </label>)}
        </div>
      </fieldset>
      <button className="primary" disabled={busy}>{busy ? '계획 확인 중…' : plan ? '계획 다시 보기' : '계획 미리보기'}</button>
    </form>
    <AlertModal message={error} />
    {!!runs.length && <section className="spaced-section" aria-labelledby="agent-runs-title">
      <h3 id="agent-runs-title">최근 실행</h3>
      <ul className="plain-list">{runs.map(run => <li className="work-list-row" key={run.id}>
        <strong>{run.goal || run.outputs.map(output => outputs[output as Output]).join(' · ')}</strong>
        <span className="subtle">{agentRunStates[run.status]} · {new Date(run.created_at).toLocaleString()}</span>
        <button type="button" disabled={run.id === runId} onClick={() => openRun(run.id)}>
          {run.id === runId ? '열려 있는 실행' : '이어서 보기'}
        </button>
      </li>)}</ul>
    </section>}
    {runId ? <CampaignProposals key={runId} campaignId={workId} request={request} quickTool="agent"
      documentRevision={documentRevision} agentRunId={runId} onAgentRun={showRun} />
      : result && result.documentRevision !== documentRevision ? <p role="status">자료 상태가 바뀌었습니다. 계획을 다시 확인해 주세요.</p>
      : plan && <div className="spaced-section">
        <p role="status">{plan.message}</p>
        {!!plan.steps.length && <section aria-labelledby="agent-steps-title">
          <h3 id="agent-steps-title">작업 순서</h3>
          <ol>{plan.steps.map(step => <li key={step.id}><strong>{step.label}</strong> · {step.description}</li>)}</ol>
        </section>}
        {!!plan.materials.length && <details className="spaced-section">
          <summary>참고자료 처리 상태 · {plan.materials.length}개</summary>
          <ul>{plan.materials.map(file => <li key={file.id}>{file.filename} · {materialStates[file.status] ?? file.status}</li>)}</ul>
        </details>}
        {!!plan.highlights.length && <section className="spaced-section" aria-labelledby="agent-highlights-title">
          <h3 id="agent-highlights-title">참고자료 핵심 내용</h3>
          {!!plan.keywords.length && <p className="subtle">핵심 단어 · {plan.keywords.join(' · ')}</p>}
          <ul className="plain-list">{plan.highlights.map(source => <li className="fact-row" key={source.revision_id}>
            <SourceLink source={source} /><p className="preserve">{source.text}</p>
          </li>)}</ul>
        </section>}
        {!!plan.steps.length && !!plan.materials.length && plan.status !== 'processing_materials' && <section className="spaced-section" aria-labelledby="agent-facts-title">
          <div className="actions">
            <h3 id="agent-facts-title">확인할 교재 정보</h3>
            <a href={quickLink(workId, new URLSearchParams({ tool: 'facts' }))} target="_blank" rel="noreferrer">교재 정보 확인 열기</a>
          </div>
          {!!plan.excluded_sources && <p className="subtle">다른 교재·판본이거나 확정값과 다른 발췌 {plan.excluded_sources}개를 요약에서 제외했습니다.</p>}
          <ul className="plain-list">{plan.facts.map(fact => <li className="fact-row" key={fact.field}>
            <strong>{fact.label}</strong> · {labels[fact.state]}
            {fact.message && <p>{fact.message}</p>}
            {!!fact.candidates.length && <ul className="plain-list">{fact.candidates.map(item => <li key={item.id}>
              {item.value}{item.unit ? ` ${item.unit}` : ''}{item.other_edition ? ' (다른 교재·판본)' : item.id === fact.confirmed_id ? ' (사용할 값)' : ''}
              {' · '}<SourceLink source={item.source} />
            </li>)}</ul>}
          </li>)}</ul>
        </section>}
        {plan.status === 'ready' && <CampaignProposals campaignId={workId} request={request} quickTool="agent"
          documentRevision={documentRevision} plannedOutputs={plan.outputs.map(output => output.id)} agentGoal={goal.trim()} onAgentRun={showRun} />}
      </div>}
  </section>;
}
