import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { AlertModal } from './modal';
import { BannerChoices } from './banner-choices';
import { campaignApi, campaignLink, editorLink, errorMessage, jsonRequest, quickLink, type RequestApi } from './api';
import { evidenceLink, type Candidate, type Evidence, type Fact, type GenerationProvider, type GenerationRun } from './editorial-types';
import type { ExternalStatus } from './external-settings';
import { downloadBlob, LaunchExport, packageResult, type LaunchChoice, type LaunchSelection } from './launch-package';
import { sourceLabel } from './source-viewer';
import { SeriesPanel } from './series-panel';

type Highlight = Evidence & { approved: boolean; external_allowed: boolean };
export type CampaignOverview = {
  documents: { version_id: string; title: string; count: number; highlights: Highlight[]; keywords: string[] }[];
  keywords: string[];
  suggested_source_ids: number[];
  source_limit: number;
  press_sources: Highlight[];
  press_source_limit: number;
  external: ExternalStatus;
  is_demo: boolean;
};
type Proposal = {
  channel: string; label: string; fields: Record<string, string>;
  run: GenerationRun | null; previous: GenerationRun | null; revision_id: number | null;
  attempt?: number; local_retried?: boolean;
  delivery?: { id: string; variants: { index: number | null; issue: string }[];
    edited: { revision_id: number; version: number; fields: Record<string, string>; issue: string } | null } | null;
};
export type AgentRunSummary = {
  id: string; goal: string; created_at: string; outputs: string[];
  status: 'preview' | 'running' | 'review_ready' | 'needs_attention' | 'cancelled';
};
type AgentExecution = AgentRunSummary & { proposals: Proposal[] };
export const agentRunStates: Record<AgentRunSummary['status'], string> = {
  preview: '제안 입력 확인 대기', running: '초안 작성 중', review_ready: '검토 준비',
  needs_attention: '확인 필요', cancelled: '실행 취소',
};
type LaunchContext = {
  facts: (Fact & { confirmed: (Candidate & { source: Highlight }) | null })[];
  excluded_source_ids: number[];
  identity_unresolved: boolean;
};
type AgentModels = {
  models: { id: 'local' | 'openai'; label: string; model: string; available: boolean; reason: string }[];
  recommended: 'local' | 'openai' | null;
  reason: string;
};
const launchChannels = ['press_request', 'banner15', 'banner21'];

const statuses: Record<GenerationRun['status'], string> = {
  preview: '전송 확인 대기', queued: '작성 대기', running: '작성 중', succeeded: '제안 완료', failed: '제안 실패', cancelled: '취소됨',
};

function Keywords({ words }: { words: string[] }) {
  return words.length > 0 && <ul className="stats" aria-label="핵심 단어">{words.map(word => <li className="chip" key={word}>{word}</li>)}</ul>;
}

export function CampaignSummary({ campaignId, overview, processing, quickTool }: {
  campaignId: string; overview?: CampaignOverview; processing: boolean; quickTool?: string;
}) {
  return <section aria-labelledby="campaign-summary-title" className="spaced-section">
    <div className="section-heading"><h2 id="campaign-summary-title">자료 요약과 핵심 단어</h2>
      {!quickTool && !!overview?.documents.length && <a className="button primary" href={campaignLink(campaignId, new URLSearchParams({ tab: 'proposals' }))}>이 자료로 AI 제안 받기</a>}
    </div>
    {processing && <p role="status">자료를 읽고 있습니다. 먼저 처리한 파일의 요약부터 표시합니다.</p>}
    {overview?.documents.length ? <>
      {quickTool && <p className="subtle">자료마다 중요한 문장을 골라 정리했습니다. 출처를 누르면 원문을 확인할 수 있습니다.</p>}
      <Keywords words={overview.keywords} />
      <div className="campaign-summary-grid">{overview.documents.map(document => <article key={document.version_id}>
        <h3>{document.title}</h3>
        <ul>{document.highlights.map(item => <li key={item.revision_id}>
          <p>{item.text}</p><a href={evidenceLink(item, quickTool)}>{sourceLabel(item.locator)}{item.needs_review && ' · 원문 확인 필요'}</a>
        </li>)}</ul>
        <Keywords words={document.keywords} />
      </article>)}</div>
    </> : !processing && <p>파일을 올리면 중요한 원문과 핵심 단어가 자동으로 표시됩니다.</p>}
  </section>;
}

export function CampaignProposals({ campaignId, request, quickTool, documentRevision, plannedOutputs, agentRunId, agentGoal, onAgentRun }: {
  campaignId: string; request: RequestApi; quickTool?: string; documentRevision?: string; plannedOutputs?: string[];
  agentRunId?: string; agentGoal?: string; onAgentRun?: (run: AgentRunSummary, open?: boolean) => void;
}) {
  const campaign = campaignApi(campaignId);
  const path = `${campaign}/workflow`;
  const agent = quickTool === 'agent';
  const agentPath = `${campaign}/agent/runs`;
  const runPath = agentRunId ? `${agentPath}/${encodeURIComponent(agentRunId)}` : undefined;
  const agentOutputs = plannedOutputs?.join(',') ?? '';
  const launchPackage = quickTool === 'launch' || agent;
  const quickSingle = Boolean(quickTool && !launchPackage);
  const launchQuery = launchPackage ? '?launch_package=true' : '';
  const [launch, setLaunch] = useState<LaunchContext>();
  const [downloads, setDownloads] = useState<Record<string, LaunchSelection>>({});
  const [overview, setOverview] = useState<CampaignOverview>();
  const [items, setItems] = useState<Proposal[]>([]);
  const [providerChoice, setProvider] = useState<GenerationProvider | ''>('');
  const [agentModels, setAgentModels] = useState<AgentModels>();
  const [agentExecution, setAgentExecution] = useState<AgentExecution>();
  const [sourceChoice, setSourceChoice] = useState<number[]>();
  const [chosen, setChosen] = useState<Set<string>>();
  const [granted, setGranted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const previewArea = useRef<HTMLElement>(null);
  const focusPreview = useRef(Boolean(agentRunId));
  const overviewRequest = useRef(0);
  const requestKeys = useRef(new Map<string, string>());

  const display = useCallback((result: Proposal[] | AgentExecution, open?: boolean) => {
    if (Array.isArray(result)) setItems(result);
    else {
      setItems(result.proposals);
      setAgentExecution(result);
      onAgentRun?.(result, open);
    }
  }, [onAgentRun]);
  const load = useCallback(() => {
    if (runPath) return request<AgentExecution>(runPath);
    if (agent) return Promise.resolve([] as Proposal[]);
    return request<Proposal[]>(`${path}/proposals${launchQuery}`);
  }, [agent, path, launchQuery, request, runPath]);
  const refresh = useCallback(() => load().then(display), [display, load]);
  const readOverview = useCallback(async () => {
    if (runPath) return;
    const currentRequest = ++overviewRequest.current;
    const [value, launchContext, models] = await Promise.all([
      request<CampaignOverview>(`${path}/overview`),
      launchPackage ? request<LaunchContext>(`${path}/launch`) : undefined,
      agentOutputs ? request<AgentModels>(`${campaign}/agent/models`, jsonRequest('POST', { outputs: agentOutputs.split(',') })) : undefined,
    ]);
    if (currentRequest !== overviewRequest.current) return;
    setOverview(value);
    setLaunch(launchContext);
    setAgentModels(models);
    if (!agent) setProvider(current => current || (value.external.available ? 'openai' : value.is_demo ? 'demo' : ''));
  }, [agent, agentOutputs, campaign, path, launchPackage, request, runPath]);
  useEffect(() => {
    const read = () => void Promise.all([readOverview(), refresh()]).catch(error => setError(errorMessage(error)));
    read();
    window.addEventListener('focus', read);
    return () => window.removeEventListener('focus', read);
  }, [readOverview, refresh]);
  useEffect(() => {
    if (documentRevision && !agent) void readOverview().catch(error => setError(errorMessage(error)));
    if (documentRevision && runPath) void refresh().catch(error => setError(errorMessage(error)));
  }, [agent, documentRevision, readOverview, refresh, runPath]);

  const visibleItems = quickSingle ? items.filter(item => item.channel === quickTool) : items;
  const writing = visibleItems.some(item => item.run?.status === 'queued' || item.run?.status === 'running');
  useEffect(() => {
    if (!writing) return;
    let active = true;
    let timer: number;
    const poll = async () => {
      try {
        const value = await load();
        if (active) display(value);
      } catch (error) { if (active) setError(errorMessage(error)); }
      if (active) timer = window.setTimeout(poll, 900);
    };
    timer = window.setTimeout(poll, 600);
    return () => { active = false; window.clearTimeout(timer); };
  }, [writing, display, load]);

  const previews = visibleItems.filter(item => item.run?.status === 'preview');
  const provider = agent ? (previews[0]?.run?.provider || providerChoice || agentModels?.recommended || '') : providerChoice;
  const agentChoice = agentModels?.models.find(model => model.id === provider);
  useEffect(() => {
    if (focusPreview.current && previews.length) {
      focusPreview.current = false;
      previewArea.current?.focus();
    }
  }, [previews.length, items]);

  const highlights = overview?.documents.flatMap(document => document.highlights) ?? [];
  const selected = agent ? new Set(plannedOutputs) : quickSingle && quickTool ? new Set([quickTool]) : chosen ?? new Set(items
    .filter(item => (!launchPackage || launchChannels.includes(item.channel)) && (!item.run || ['failed', 'cancelled'].includes(item.run.status)))
    .map(item => item.channel));
  const usePressSources = provider === 'openai' && selected.has('press_request') && !!overview?.press_sources.length;
  const recommended = usePressSources
    ? [...overview.press_sources, ...highlights.filter(item => !overview.press_sources.some(source => source.revision_id === item.revision_id))]
    : highlights;
  const fixedSources = new Map<number, Highlight>();
  launch?.facts.forEach(fact => {
    if (fact.confirmed) fixedSources.set(fact.confirmed.source.revision_id, fact.confirmed.source);
  });
  const excluded = new Set(launch?.excluded_source_ids);
  const sources = [...fixedSources.values(), ...recommended.filter(item => !fixedSources.has(item.revision_id))]
    .filter(item => !excluded.has(item.revision_id) && (!agent || fixedSources.has(item.revision_id)
      || (item.approved && !item.needs_review && !item.garbled && (provider !== 'openai' || item.external_allowed))));
  const suggested = usePressSources ? overview.press_sources.map(item => item.revision_id) : overview?.suggested_source_ids;
  const sourceLimit = usePressSources ? overview.press_source_limit : overview?.source_limit ?? 0;
  const sourceIds = [...new Set([...fixedSources.keys(), ...(sourceChoice ?? suggested ?? [])])]
    .filter(id => sources.some(item => item.revision_id === id)).slice(0, sourceLimit);
  const needsPermission = sources.some(item => sourceIds.includes(item.revision_id)
    && (!item.approved || (provider === 'openai' && !item.external_allowed)));
  const quickLocal = quickSingle && provider === 'local';
  const availableDownloads = visibleItems.map(item => item.run?.status === 'succeeded' ? item.run : item.previous)
    .filter(run => packageResult(run, launch?.facts ?? []));
  const selections = Object.values(downloads).filter(choice => {
    if (!agent) return availableDownloads.some(run => run?.id === choice.id);
    const delivery = visibleItems.find(item => item.channel === choice.channel)?.delivery;
    if (delivery?.id !== choice.id) return false;
    return choice.revision_id ? delivery.edited?.revision_id === choice.revision_id && !delivery.edited.issue
      : delivery.variants.some(variant => variant.index === (choice.variant_index ?? null) && !variant.issue);
  });

  function selectDownload(channel: string, choice?: LaunchSelection) {
    setDownloads(current => {
      const next = { ...current };
      if (choice) next[channel] = choice; else delete next[channel];
      return next;
    });
  }

  async function act(operation: () => Promise<void>) {
    setBusy(true);
    setError('');
    try { await operation(); }
    catch (error) { setError(errorMessage(error)); }
    finally { setBusy(false); }
  }

  function withRequestKey<T extends object>(input: T) {
    const signature = JSON.stringify(input);
    const key = requestKeys.current.get(signature) ?? crypto.randomUUID();
    requestKeys.current.set(signature, key);
    return { ...input, request_key: key };
  }

  function createPreview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void act(async () => {
      if (agent) {
        const input = withRequestKey({ goal: agentGoal ?? '', outputs: [...selected], provider, source_ids: sourceIds });
        display(await request<AgentExecution>(agentPath, jsonRequest('POST', input)), true);
        return;
      }
      const result = await request<Proposal[]>(`${path}/proposals/preview`, jsonRequest('POST', {
        channels: [...selected], provider, source_ids: sourceIds, authorize_sources: needsPermission && (granted || quickLocal),
        launch_package: launchPackage,
      }));
      if (quickLocal) {
        setItems(result);
        const run = result.find(item => item.channel === quickTool)?.run;
        if (run) await start([{ id: run.id, confirmation: null }]);
        if (needsPermission) await readOverview();
        return;
      }
      focusPreview.current = true;
      setItems(result);
      setChosen(undefined);
      setGranted(false);
      if (needsPermission) await readOverview();
    });
  }

  async function start(requests: { id: string; confirmation: string | null }[]) {
    const body = jsonRequest('POST', { requests });
    if (runPath) display(await request<AgentExecution>(`${runPath}/confirm`, body));
    else setItems(await request<Proposal[]>(`${path}/proposals/start${launchQuery}`, body));
  }

  async function send() {
    await act(() => start(previews.map(item => ({ id: item.run!.id, confirmation: item.run!.external_payload_digest }))));
  }

  async function feedback(item: Proposal, run: GenerationRun, text: string, variantIndex?: number) {
    if (runPath) {
      await retry(item, run, text, variantIndex);
      return;
    }
    await act(async () => {
      const result = await request<GenerationRun>(`${path}/proposals/${item.channel}/feedback`, jsonRequest('POST', {
        request_id: run.id, text, variant_index: variantIndex,
      }));
      setItems(list => list.map(current => current.channel === item.channel ? { ...current, previous: run, run: result } : current));
      if (quickSingle && run.provider === 'local') await start([{ id: result.id, confirmation: null }]);
      else focusPreview.current = true;
    });
  }

  async function retry(item: Proposal, run: GenerationRun, feedback?: string, variantIndex?: number) {
    if (!runPath) return;
    await act(async () => {
      const input = withRequestKey({ request_id: run.id, feedback, variant_index: variantIndex });
      focusPreview.current = true;
      display(await request<AgentExecution>(`${runPath}/steps/${encodeURIComponent(item.channel)}/retry`, jsonRequest('POST', input)));
    });
  }

  const original = campaignLink(campaignId, new URLSearchParams({ tab: 'documents' }));
  const facts = launchPackage ? quickLink(campaignId, new URLSearchParams({ tool: 'facts' }))
    : campaignLink(campaignId, new URLSearchParams({ tab: 'facts' }));
  const launchBlocked = launchPackage && (!launch || launch.identity_unresolved || !fixedSources.size
    || [...fixedSources.keys()].some(id => excluded.has(id)));
  return <>
    <section className="form-stack" aria-labelledby="proposal-title">
      <div className="section-heading">
        <h2 id="proposal-title">{agent ? (runPath ? '실행 상태와 결과' : '계획대로 초안 만들기') : launchPackage ? '출간 홍보 묶음'
          : quickTool ? visibleItems[0]?.label ?? 'AI 제안' : '교재 자료로 AI 제안 만들기'}</h2>
        {!quickTool && <a href={original}>자료 요약으로 돌아가기</a>}
      </div>
      {runPath && !agentExecution && !error && <p role="status">저장된 실행을 불러오는 중입니다.</p>}
      {agentExecution && <div className="actions">
        <span className="chip" role="status">{agentRunStates[agentExecution.status]}</span>
        {(agentExecution.status === 'running' || agentExecution.status === 'preview') &&
          <button type="button" disabled={busy} onClick={() => void act(async () => {
            display(await request<AgentExecution>(`${runPath}/cancel`, { method: 'POST' }));
          })}>남은 작업 취소</button>}
      </div>}
      {!runPath && overview && !highlights.length && (quickTool ? <p>올린 자료에서 아직 사용할 문장을 찾지 못했습니다. 위에서 파일의 처리 상태를 확인해 주세요.</p>
        : <p>먼저 <a href={original}>교재 자료를 올리고</a> 텍스트 처리가 끝날 때까지 기다려 주세요.</p>)}
      {!runPath && launchPackage && launch && <div className="launch-facts">
        <p><a href={facts}>교재 정보 확인</a> · 확정한 정보 {launch.facts.filter(fact => fact.confirmed).length}개</p>
        {launchBlocked && <p role="status">교재 정보에서 교재명과 판본이 서로 다른 후보를 확인하고, 이번 제안에 쓸 사실을 저장하세요.</p>}
        <ul className="stats" aria-label="확정한 교재 정보">
          {launch.facts.filter(fact => fact.confirmed).map(fact => <li className="chip" key={fact.field}>
            {fact.label} · {fact.confirmed?.value}{fact.confirmed?.unit}
          </li>)}
        </ul>
      </div>}
      {!runPath && !!overview && (!!highlights.length || !!fixedSources.size) && <form className="form-stack" onSubmit={createPreview}>
        {!quickTool && <Keywords words={overview.keywords} />}
        {!agent && !quickSingle && <fieldset className="guided-channels"><legend>만들 산출물</legend>
          {items.map(item => <label className="check" key={item.channel}>
            <input type="checkbox" checked={selected.has(item.channel)} disabled={busy || ['queued', 'running'].includes(item.run?.status ?? '')}
              onChange={event => {
                const next = new Set(selected);
                if (event.target.checked) next.add(item.channel); else next.delete(item.channel);
                setChosen(next);
                if (item.channel === 'press_request' && provider === 'openai') setGranted(false);
              }} />{item.label}
          </label>)}
        </fieldset>}
        <details><summary>제안에 쓸 원문 {sourceIds.length}개 / 최대 {sourceLimit}개</summary>
          {quickTool && !sourceIds.length && <p>자동으로 선택된 문장이 없습니다. 아래 내용을 원문과 대조한 뒤 사용할 문장을 선택해 주세요.</p>}
          {usePressSources && <p>보도자료 요청서에 쓸 책소개와 교재 구성 발췌를 먼저 표시합니다.</p>}
          {usePressSources && sourceChoice && <button type="button" disabled={busy} onClick={() => {
            setSourceChoice(undefined); setGranted(false);
          }}>요청서 추천 원문 선택</button>}
          <div className="guided-sources">{sources.map(item => <label className="check" key={item.revision_id}>
            <input type="checkbox" checked={sourceIds.includes(item.revision_id)}
              disabled={busy || fixedSources.has(item.revision_id) || (!sourceIds.includes(item.revision_id) && sourceIds.length >= sourceLimit)}
              onChange={event => {
                setSourceChoice(event.target.checked ? [...sourceIds, item.revision_id] : sourceIds.filter(id => id !== item.revision_id));
                setGranted(false);
              }} />
            <span><a href={evidenceLink(item, quickTool)} target="_blank" rel="noreferrer">{item.filename} · {sourceLabel(item.locator)}</a>
              {fixedSources.has(item.revision_id) && ' · 확정 사실의 원문'}
              {item.needs_review && ' · 원문 확인 필요'}
              {item.garbled && ' · 문장이 뒤섞였을 수 있어 기본으로 제외했습니다. 원문과 대조해 확인하세요'}<br />{item.text}</span>
          </label>)}</div>
        </details>
        <label className="guided-model">실행 방식<select value={provider} disabled={busy || (agent && (writing || previews.length > 0))} onChange={event => {
          setProvider(event.target.value as GenerationProvider | ''); setGranted(false);
          if (agent) setSourceChoice(undefined);
        }}>
          <option value="">실행 방식 선택</option>
          {agent ? agentModels?.models.map(model => <option key={model.id} value={model.id} disabled={!model.available}>
            {model.label}{model.model ? ` · ${model.model}` : ''}{model.id === agentModels.recommended ? ' · 추천' : ''}
          </option>) : <>
            {overview.external.available && <option value="openai">GPT</option>}
            {overview.is_demo && <option value="demo">가상 교재 데모</option>}
            <option value="local">PC 로컬 모델</option>
          </>}
        </select></label>
        {agentModels && <div>
          <p className="subtle">{agentModels.reason}</p>
          {agentModels.models.filter(model => !model.available).map(model => <p key={model.id} className="subtle">{model.label} · {model.reason}</p>)}
        </div>}
        {!overview.external.available && <a href="/settings#gpt-title">GPT 연결 및 사용 설정</a>}
        {!agent && needsPermission && provider && !quickLocal && <label className="check"><input type="checkbox" checked={granted} disabled={busy}
          onChange={event => setGranted(event.target.checked)} />
          {provider === 'openai' ? '선택한 자료를 근거로 사용하고 표시된 발췌의 GPT 전송을 허용합니다.' : '선택한 자료를 제안의 근거로 사용합니다.'}
        </label>}
        <div className="actions"><button className="primary" disabled={busy || (Boolean(quickTool) && (writing || previews.length > 0)) || launchBlocked
          || !provider || !sourceIds.length || !selected.size
          || (agent && !agentChoice?.available)
          || (provider === 'openai' && !overview.external.available) || (needsPermission && !granted && !quickLocal)}>
          {quickLocal ? 'PC에서 제안 만들기' : '제안 입력 미리보기'}</button>
          {!quickTool && <a href={facts}>교재명·수치 등 사실 확인</a>}</div>
      </form>}
      <AlertModal message={error} />
    </section>
    {!agent && <SeriesPanel campaignId={campaignId} request={request} channel={quickSingle ? quickTool : undefined} />}
    {!!previews.length && <section className="spaced-section form-stack external-preview" ref={previewArea} tabIndex={-1} aria-labelledby="bundle-preview-title">
      <h2 id="bundle-preview-title">{quickSingle ? '제안에 사용할 입력' : `제안에 사용할 입력 · ${previews.length}종`}</h2>
      {previews.map(({ label, run }, index) => <details key={run!.id} open={index === 0 || undefined}>
        <summary>{label} · {run!.model}{run!.context.external_account_label ? ` · ${run!.context.external_account_label}` : ''}</summary>
        {run!.external_messages ? run!.external_messages.map(message => <p key={message.role} className="preserve">{message.content}</p>) : <>
          <p className="preserve">{run!.context.question}</p>
          {launchPackage && <ul>{run!.context.facts.map(fact => <li key={fact.id}>{fact.label} · {fact.value}{fact.unit}</li>)}</ul>}
          {run!.context.sources.map(item => <p className="preserve" key={item.revision_id}>{item.filename} · {item.text}</p>)}
        </>}
        <button type="button" className="ghost" disabled={busy} onClick={() => void act(async () => {
          await request(`${campaign}/generation/${run!.id}/cancel`, { method: 'POST' }); await refresh();
        })}>이 제안 미리보기 취소</button>
      </details>)}
      <div className="actions"><button type="button" disabled={busy} onClick={() => void send()}>
        {previews.some(item => item.run?.provider === 'openai') ? '동의하고 제안 요청' : '이 입력으로 제안 요청'}
      </button></div>
    </section>}
    {writing && <p className="spaced" role="status">AI가 선택한 문구를 작성 중입니다. 완료되는 제안부터 표시합니다.</p>}
    <div className={quickSingle ? 'quick-proposal' : 'campaign-proposal-grid'}>{visibleItems.filter(item => !quickTool || item.run || agent).map(item => <ProposalCard
      key={item.channel} item={item} busy={busy} quickTool={quickTool}
      downloadChoice={downloads[item.channel]}
      chooseDownload={(agent ? Boolean(item.delivery) : launchPackage && availableDownloads.some(run => run?.context.channel === item.channel))
        ? choice => selectDownload(item.channel, choice) : undefined}
      campaignId={campaignId} sendFeedback={!agent || (agentExecution?.status !== 'cancelled' && item.run?.status === 'succeeded')
        ? (run, text, variantIndex) => feedback(item, run, text, variantIndex) : undefined}
      retry={agentExecution?.status !== 'cancelled' && runPath && (item.run?.status === 'failed' || item.run?.status === 'cancelled')
        ? run => retry(item, run) : undefined}
      download={run => act(async () => {
        const blob = await request<Blob>(`${path}/proposals/${run.id}/docx`);
        downloadBlob(blob, `${item.label} 초안.docx`);
      })}
      apply={(run, variantIndex) => act(async () => {
        await request(`${campaign}/generation/${run.id}/apply`, jsonRequest('POST', {
          expected_revision_id: item.revision_id, variant_index: variantIndex,
        }));
        if (quickTool && run.draft_id) window.location.assign(editorLink(campaignId, true, new URLSearchParams({ draft: run.draft_id })));
        else await refresh();
      })} cancel={run => act(async () => {
        await request(`${campaign}/generation/${run.id}/cancel`, { method: 'POST' }); await refresh();
      })} />)}</div>
    {(agent ? Boolean(runPath && visibleItems.some(item => item.delivery)) : launchPackage && !!availableDownloads.length) &&
      <LaunchExport path={path} handoffEndpoint={runPath ? `${runPath}/handoff` : undefined} request={request} selections={selections}
      includesRequest={agent ? selections.some(item => item.channel === 'press_request') : availableDownloads.some(run => run?.context.channel === 'press_request')}
      onRemove={id => {
        const channel = Object.keys(downloads).find(key => downloads[key].id === id);
        if (channel) selectDownload(channel);
      }} />}
  </>;
}

function ProposalCard({ item, campaignId, busy, quickTool, sendFeedback, retry, apply, cancel, download, downloadChoice, chooseDownload }: {
  item: Proposal; campaignId: string; busy: boolean; sendFeedback?: (run: GenerationRun, text: string, variantIndex?: number) => Promise<void>;
  retry?: (run: GenerationRun) => Promise<void>;
  quickTool?: string; apply: (run: GenerationRun, variantIndex?: number) => Promise<void>; cancel: (run: GenerationRun) => Promise<void>;
  downloadChoice?: LaunchChoice; chooseDownload?: (choice?: LaunchSelection) => void;
  download: (run: GenerationRun) => Promise<void>;
}) {
  const [notes, setNotes] = useState('');
  const [copyStatus, setCopyStatus] = useState('');
  const [variantChoice, setVariantChoice] = useState<{ runId: string; index: number }>();
  const result = item.run?.status === 'succeeded' ? item.run : item.previous;
  const variants = result?.result?.variants;
  const appliedVariant = result?.result?.applied_variant_index;
  const selected = variantChoice && variantChoice.runId === result?.id ? variantChoice.index : appliedVariant ?? 0;
  const citations = variants?.[selected]?.citations ?? result?.result?.citations ?? [];
  const resultFields: Record<string, string | undefined> | undefined = variants ? { copy: variants[selected]?.copy } : result?.result?.fields;
  const oldFields = result?.context.revision_feedback?.fields;
  const changedFields = Object.entries(oldFields ?? {}).filter(([key, value]) => resultFields?.[key] !== undefined && resultFields[key] !== value);
  const reviewIssue = item.delivery?.variants.find(variant => variant.index === (variants ? selected : null))?.issue;
  const edited = item.delivery?.edited;
  useEffect(() => { setNotes(''); setCopyStatus(''); }, [result?.id]);
  const run = item.run;
  const working = !!run && ['preview', 'running', 'queued'].includes(run.status);
  const editDraft = result?.draft_id ?? run?.draft_id;
  const editLink = editDraft && editorLink(campaignId, Boolean(quickTool), new URLSearchParams({ draft: editDraft }));
  return <section className="task-panel form-stack proposal-card" aria-label={`${item.label} 제안`}>
    <div className="section-heading"><h3>{item.label}</h3>{run && <span className="chip proposal-state" data-status={run.status}>{statuses[run.status]}</span>}</div>
    {run?.error && <AlertModal key={run.id} title={`${item.label} 제안 오류`} message={run.error} />}
    {item.attempt && <p className="subtle">채널 실행 {item.attempt}회{item.local_retried && ' · 로컬 연결 재시도 1회'}</p>}
    {item.attempt && !run && <p>원래 편집본을 열 수 없습니다. 휴지통에서 복원한 뒤 확인해 주세요.</p>}
    {run && retry && <button type="button" disabled={busy} onClick={() => void retry(run)}>이 채널 다시 준비</button>}
    {item.attempt && run?.external_dispatched_at && ['failed', 'cancelled'].includes(run.status) &&
      <p>GPT 전송 단계에 도달했습니다. 저장된 결과가 없어 다시 요청하려면 새 입력을 확인하고 동의해야 합니다.</p>}
    {run && ['running', 'queued'].includes(run.status) && <button type="button" disabled={busy} className="ghost" onClick={() => void cancel(run)}>제안 요청 취소</button>}
    {!item.attempt && !result && !working && <p className="empty">선택한 자료로 첫 제안을 만들 수 있습니다.</p>}
    {result?.result?.fields && <>
      {run !== result && <p className="subtle">마지막으로 완료한 제안</p>}
      {result.context.revision_feedback && <p className="subtle">반영을 요청한 피드백 · {result.context.question}</p>}
      {variants ? <BannerChoices key={result.id} variants={variants} selected={selected} notice={result.result.variant_notice}
        onSelect={index => setVariantChoice({ runId: result.id, index })} /> : Object.entries(result.result.fields).map(([key, value]) => <div className="proposal-field" key={key}>
        <strong>{item.fields[key]}</strong><p className="preserve">{value}</p>
        {item.channel === 'press_request' && key === 'body' && <p className="subtle">
          본문 {Array.from(value.trim().replace(/\s+/g, ' ')).length}자 · {value.split(/\r?\n/).filter(line => line.trim()).length}문단
          {' / 견본 목표 약 600~850자 · 3~6문단'}
        </p>}
      </div>)}
      <details><summary>{variants ? `${selected + 1}번 후보의 인용 근거와 확인 사항` : '인용 근거와 확인 사항'}</summary>
        <ul>{result.context.sources.filter(source => citations.includes(source.revision_id)).map(source =>
          <li key={source.revision_id}><a href={evidenceLink(source, quickTool)} target={quickTool === 'agent' ? '_blank' : undefined}
            rel={quickTool === 'agent' ? 'noreferrer' : undefined}>{source.filename} · {sourceLabel(source.locator)}</a></li>)}</ul>
        {result.result.questions.map(question => <p key={question}>{question}</p>)}
      </details>
      {reviewIssue && <p role="status">검토 필요 · {reviewIssue}</p>}
      {chooseDownload && !reviewIssue && <label className="check">
        <input type="checkbox" checked={downloadChoice?.id === result.id && !downloadChoice.revision_id
          && downloadChoice.variant_index === (variants ? selected : undefined)}
          onChange={event => chooseDownload(event.target.checked ? {
            id: result.id, label: item.label, channel: item.channel, variant_index: variants ? selected : undefined,
            copy: variants?.[selected]?.copy ?? result.result?.fields?.copy,
          } : undefined)} />
        {variants ? `${selected + 1}번 후보를 내려받기 목록에 추가` : '이 결과를 내려받기 목록에 추가'}
      </label>}
      {edited && <details>
        <summary>검토 완료 편집본 · {edited.version}차</summary>
        {Object.entries(edited.fields).filter(([, text]) => text).map(([key, text]) => <div className="proposal-field" key={key}>
          <strong>{item.fields[key]}</strong><p className="preserve">{text}</p>
        </div>)}
        {edited.issue ? <p role="status">검토 필요 · {edited.issue}</p> : chooseDownload && <label className="check">
          <input type="checkbox" checked={downloadChoice?.id === result.id && downloadChoice.revision_id === edited.revision_id}
            onChange={event => chooseDownload(event.target.checked ? {
              id: result.id, label: item.label, channel: item.channel, revision_id: edited.revision_id,
              copy: edited.fields.copy, requestDetails: item.channel === 'press_request' ? edited.fields : undefined,
            } : undefined)} />검토 완료 편집본을 내려받기 목록에 추가
        </label>}
      </details>}
      {quickTool === 'launch' && !chooseDownload && !result.applied_revision_id &&
        <p className="subtle"><a href={`${quickLink(campaignId, new URLSearchParams({ tool: 'facts' }))}#fact-changes`}>자료 변경 검토</a>
          {' · 현재 확정 사실에 맞춰 다시 제안하면 묶음으로 내려받을 수 있습니다.'}</p>}
      {quickTool && <div className="actions">
        {!result.applied_revision_id && result.base_revision_id === item.revision_id && (quickTool !== 'launch' || chooseDownload) &&
          <button type="button" disabled={busy || working}
          onClick={() => void apply(result, variants ? selected : undefined)}>편집본으로 검토</button>}
        {result.applied_revision_id && editLink && <a href={editLink}>저장한 편집본 검토</a>}
      </div>}
      {quickTool ? !variants && <div className="actions">
        <button type="button" onClick={() => {
          const text = Object.values(result.result!.fields!).filter(value => value.trim()).join('\n\n');
          void navigator.clipboard.writeText(text).then(() => setCopyStatus('복사했습니다.'))
            .catch(() => setCopyStatus('복사하지 못했습니다. 화면의 문구를 선택해 복사해 주세요.'));
        }}>결과 복사</button>
        {quickTool !== 'launch' && quickTool !== 'agent' && ['press_request', 'press'].includes(item.channel) && <button type="button" disabled={busy}
          onClick={() => void download(result)}>Word 초안 다운로드</button>}
        <span role="status">{copyStatus}</span>
      </div> : <div className="actions">
        {result.applied_revision_id ? <span role="status">{appliedVariant !== undefined ? `${appliedVariant + 1}번 후보를 ` : ''}편집본에 적용했습니다.</span> : result.base_revision_id === item.revision_id
          ? <button type="button" disabled={busy || working} onClick={() => void apply(result, variants ? selected : undefined)}>
            {variants ? '선택한 후보를 편집본에 적용' : '제안을 편집본에 적용'}</button>
          : <span>편집본이 바뀌었습니다. 다시 제안받아 적용하세요.</span>}
        {editLink && <a href={editLink}>편집·검토·내보내기</a>}
      </div>}
      {quickTool === 'agent' && !!changedFields.length && <details>
        <summary>피드백 전후 비교</summary>
        {changedFields.map(([key, prior]) => <div key={key} className="proposal-field">
          <strong>{item.fields[key]}</strong>
          <p className="preserve">수정 전 · {prior}</p>
          <p className="preserve">수정 후 · {resultFields?.[key]}</p>
        </div>)}
      </details>}
      {quickTool === 'agent' && !!result.followup_questions.length && <details>
        <summary>추천 후속 질문</summary>
        <ul>{result.followup_questions.map((question, index) => <li key={question}>
          <a target="_blank" rel="noreferrer" href={`${quickLink(campaignId, new URLSearchParams({
            tool: 'facts', followup: result.id, suggestion: String(index),
          }))}#follow-up-title`}>{question}</a>
        </li>)}</ul>
      </details>}
      {sendFeedback && result.provider !== 'demo' && <form className="form-stack" onSubmit={event => {
        event.preventDefault();
        void sendFeedback(result, notes, variants ? selected : undefined);
      }}>
        <label>{variants ? `${selected + 1}번 후보 수정 요청` : '수정 요청'}<textarea value={notes} required maxLength={500} rows={2} disabled={working || busy}
          placeholder="예: 학습 효과보다 실전 문제 구성부터 소개해 주세요."
          onChange={event => setNotes(event.target.value)} /></label>
        <button className="ghost" disabled={!notes.trim() || working || busy}>피드백으로 다시 제안</button>
      </form>}
    </>}
  </section>;
}
