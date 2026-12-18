import { Fragment, useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { AlertModal } from './modal';
import { BannerChoices } from './banner-choices';
import { campaignApi, campaignLink, errorMessage, jsonRequest, type RequestApi } from './api';
import { evidenceLink, type ContentIndex, type DraftDetail, type Evidence, type GenerationOptions, type GenerationProvider, type GenerationRun } from './editorial-types';
import { sourceLabel } from './source-viewer';
import { CHATGPT_USAGE } from './external-settings';
import { ExternalPermission } from './external-permission';

const statuses = { preview: '입력 확인', queued: '대기 중', running: '모델 처리 중', succeeded: '생성 완료', failed: '실패', cancelled: '취소됨' };
const SOURCE_LIMIT = 10;

function SourceExcerptSelection({ sources, recommended, external }: {
  sources: Evidence[]; recommended: ReadonlySet<number>; external: boolean;
}) {
  const [selection, setSelection] = useState<Set<number>>();
  const selectAll = useRef<HTMLInputElement>(null);
  const sourceIds = sources.map(item => item.revision_id);
  const selected = new Set(sourceIds.filter(id => selection ? selection.has(id) : !external && recommended.has(id)));
  const allSelected = sources.length > 0 && selected.size === sources.length;

  useEffect(() => {
    if (selectAll.current) selectAll.current.indeterminate = selected.size > 0 && !allSelected;
  }, [selected.size, allSelected]);

  return <fieldset className="selection-list">
    {sources.length === 0 ? <p>{external ? 'GPT 전송을 허용한 발췌가 아직 없습니다.' : '교재 자료에서 검색 승인한 원문이 표시됩니다.'}</p> : <>
      <div className="source-selection-toolbar">
        <label className="check"><input ref={selectAll} type="checkbox" checked={allSelected}
          onChange={event => setSelection(new Set(event.target.checked ? sourceIds : []))} />전체 선택</label>
        <span className="subtle" aria-live="polite">{selected.size}/{sources.length}개 선택</span>
      </div>
      <div className="source-selection-items" role="group" aria-label="원문 발췌 목록" tabIndex={0}>
        {sources.map(item => <label key={item.revision_id} className="check">
          <input type="checkbox" name="sources" value={item.revision_id} checked={selected.has(item.revision_id)}
            onChange={event => {
              const next = new Set(selected);
              if (event.target.checked) next.add(item.revision_id);
              else next.delete(item.revision_id);
              setSelection(next);
            }} />
          <span>{recommended.has(item.revision_id) && <strong>추천 · </strong>}{item.filename} · {sourceLabel(item.locator)} · {item.text.slice(0, 110)}</span>
        </label>)}
      </div>
      {sources.length > SOURCE_LIMIT && <small className={selected.size > SOURCE_LIMIT ? 'error-text' : 'subtle'}>
        한 요청에는 확인 사실의 출처를 포함해 원문 근거를 최대 {SOURCE_LIMIT}개 사용할 수 있습니다.
      </small>}
    </>}
  </fieldset>;
}

export function GenerationPanel({ campaignId, request, content, draft, beforePreview, applyDraft, refreshKey, selectedQuestion }: {
  campaignId: string; request: RequestApi; content: ContentIndex; draft?: DraftDetail; beforePreview?: () => Promise<number>;
  applyDraft?: (requestId: string, variantIndex?: number) => Promise<DraftDetail>; refreshKey?: string; selectedQuestion?: string;
}) {
  const [options, setOptions] = useState<GenerationOptions>();
  const [runs, setRuns] = useState<GenerationRun[]>([]);
  const [chosen, setChosen] = useState<string>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [question, setQuestion] = useState('');
  const [continuation, setContinuation] = useState<GenerationRun>();
  const [linkedRun, setLinkedRun] = useState<GenerationRun>();
  const [providerChoice, setProvider] = useState<GenerationProvider>();
  const defaultProvider = content.is_demo ? 'demo' : options?.external.available ? 'openai' : 'local';
  const provider = providerChoice ?? defaultProvider;
  const [consent, setConsent] = useState('');
  const [variantChoice, setVariantChoice] = useState<{ runId: string; index: number }>();
  const path = `${campaignApi(campaignId)}/generation`;
  const draftId = draft?.id ?? null;
  const run = runs.find(item => item.id === chosen) ?? (chosen ? linkedRun : linkedRun ?? runs[0]);
  const variants = run?.result?.variants;
  const appliedVariant = run?.result?.applied_variant_index;
  const selected = variantChoice && variantChoice.runId === run?.id ? variantChoice.index : appliedVariant ?? 0;
  const citations = variants?.[selected]?.citations ?? run?.result?.citations ?? [];
  const pending = runs.some(item => item.status === 'queued' || item.status === 'running');
  const from = new URLSearchParams(window.location.search).get('from') ?? '';
  const linkedId = draft ? null : new URLSearchParams(window.location.search).get('followup');
  const suggested = new URLSearchParams(window.location.search).get('suggestion');

  useEffect(() => {
    if (selectedQuestion) {
      setQuestion(selectedQuestion);
      setContinuation(undefined);
    }
  }, [selectedQuestion]);

  useEffect(() => {
    if (!linkedId) return;
    let alive = true;
    void request<GenerationRun>(`${path}/${encodeURIComponent(linkedId)}`).then(item => {
      if (!alive || item.status !== 'succeeded') return;
      setLinkedRun(item);
      setContinuation(item);
      setProvider(item.provider);
      if (suggested !== null) setQuestion(item.followup_questions[Number(suggested)] ?? '');
    }).catch(error => { if (alive) setError(errorMessage(error)); });
    return () => { alive = false; };
  }, [linkedId, path, request, suggested]);

  const refreshOptions = useCallback(() => {
    void request<GenerationOptions>(`${path}/options`).then(setOptions).catch(error => setError(errorMessage(error)));
  }, [path, request]);
  useEffect(refreshOptions, [refreshOptions, refreshKey]);
  useEffect(() => {
    if (options) setProvider(current => current ?? defaultProvider);
  }, [options, defaultProvider]);
  useEffect(() => {
    if (provider !== 'openai') return;
    refreshOptions();
    window.addEventListener('focus', refreshOptions);
    return () => window.removeEventListener('focus', refreshOptions);
  }, [provider, refreshOptions]);

  useEffect(() => {
    let alive = true;
    const query = new URLSearchParams(draftId ? { draft_id: draftId } : { questions_only: 'true' });
    const read = () => void request<GenerationRun[]>(`${path}?${query}`)
      .then(items => { if (alive) setRuns(items); })
      .catch(error => { if (alive) setError(errorMessage(error)); });
    read();
    const timer = pending ? window.setInterval(read, 1100) : undefined;
    return () => { alive = false; window.clearInterval(timer); };
  }, [path, request, draftId, pending]);

  function remember(value: GenerationRun) {
    setRuns(items => [value, ...items.filter(item => item.id !== value.id)]);
    setChosen(value.id);
  }

  async function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const sourceIds = data.getAll('sources').map(Number);
    const candidateIds = data.getAll('facts');
    const references = new Set(sourceIds);
    for (const fact of options?.facts ?? []) {
      if (fact.confirmed && candidateIds.includes(fact.confirmed.id)) references.add(fact.confirmed.source.revision_id);
    }
    if (references.size > SOURCE_LIMIT) {
      setError(`선택한 원문 근거가 ${references.size}개입니다. 확인 사실의 출처를 포함해 ${SOURCE_LIMIT}개 이하로 줄여 주세요.`);
      return;
    }
    setError('');
    setConsent('');
    setBusy(true);
    try {
      if (beforePreview) await beforePreview();
      remember(await request<GenerationRun>(path, jsonRequest('POST', {
        purpose: draft ? 'draft' : 'question', provider: data.get('provider'), draft_id: draftId,
        question: data.get('question') ?? '', candidate_ids: candidateIds,
        source_ids: sourceIds, related_revision_id: Number(data.get('related')) || null,
        include_memo: data.has('external_memo'),
        previous_request_id: continuation?.id ?? null,
      })));
    } catch (error) { setError(errorMessage(error)); }
    finally { setBusy(false); }
  }

  async function transition(action: 'start' | 'cancel') {
    if (!run) return;
    setError('');
    setBusy(true);
    try {
      const init = action === 'start' && run.provider === 'openai'
        ? jsonRequest('POST', { external_confirmation: consent === run.id ? run.external_payload_digest : null })
        : { method: 'POST' };
      remember(await request<GenerationRun>(`${path}/${run.id}/${action}`, init));
      setConsent('');
    }
    catch (error) { setError(errorMessage(error)); }
    finally { setBusy(false); }
  }

  async function apply() {
    if (!draft || !run || !applyDraft) return;
    setError('');
    setBusy(true);
    try {
      const result = await applyDraft(run.id, variants ? selected : undefined);
      const outcome = run.result && variants ? { ...run.result, applied_variant_index: selected } : run.result;
      remember({ ...run, result: outcome, applied_revision_id: result.current_revision_id });
    } catch (error) { setError(errorMessage(error)); }
    finally { setBusy(false); }
  }

  const external = provider === 'openai';
  const pressRequest = draft?.channel === 'press_request';
  const recommended = new Set(pressRequest ? (external ? options?.external_press_source_ids : options?.press_source_ids) : []);
  const localRecommended = new Set(pressRequest ? options?.press_source_ids : []);
  const approved = new Set(options?.external_source_ids);
  const facts = options?.facts.filter(fact => fact.confirmed && (!external || approved.has(fact.confirmed.source.revision_id))) ?? [];
  const sources = options?.sources.filter(item => !external || approved.has(item.revision_id)) ?? [];
  if (pressRequest) sources.sort((first, second) => Number(recommended.has(second.revision_id)) - Number(recommended.has(first.revision_id)));
  const restricted = external ? options?.sources.filter(item => !approved.has(item.revision_id)) ?? [] : [];
  const restrictedRecommendations = restricted.filter(item => localRecommended.has(item.revision_id));
  const permissionChoices = restrictedRecommendations.length ? restrictedRecommendations : restricted.slice(0, 5);
  const related = content.drafts.filter(item => item.id !== draftId && (!external || item.external_allowed));
  const externalPreview = run?.provider === 'openai' && run.status === 'preview';
  return <section className="spaced-section" aria-labelledby={draft ? 'generation-title' : 'follow-up-title'}>
    <h2 id={draft ? 'generation-title' : 'follow-up-title'}>{pressRequest ? '참고자료로 요청서 초안 만들기' : draft ? 'AI 초안 제안' : '자료로 후속 질문'}</h2>
    {pressRequest && <p className="subtle">견본의 기사체와 분량에 맞춰 헤드라인·리드문·본문을 제안합니다. GPT는 근거가 있는 경우 마무리도 제안합니다. 담당자와 보도 희망일, 이미지 일정은 직접 입력하세요.</p>}
    {pressRequest && options && options.sources.length === 0 && <p>먼저 <a href={campaignLink(campaignId)}>교재 자료</a>에서 PDF나 서지 엑셀을 올리고 <strong>근거로 사용</strong>을 누르세요.</p>}
    <form className="form-stack" onSubmit={preview}>
      <label>실행 방식<select name="provider" value={provider} onChange={event => {
        setProvider(event.target.value as GenerationProvider);
        setConsent('');
        if (event.target.value === 'openai' && continuation && continuation.provider !== 'openai') {
          setContinuation(undefined);
        }
      }}>
        {content.is_demo && <option value="demo">가상 교재 데모</option>}<option value="local">PC 로컬 모델</option>
        {(options?.external.available || providerChoice === 'openai') && <option value="openai">GPT</option>}
      </select></label>
      {!draft && options?.external.available && <p><a href={`/gpt?${new URLSearchParams({ campaign: campaignId })}`}>GPT 작업실에서 자유롭게 대화하기</a></p>}
      {!options?.external.available && !content.is_demo && <p className="subtle"><a href="/settings#gpt-title">GPT 연결 및 사용 설정</a></p>}
      {external && options?.external.chatgpt.active && <p className="subtle">ChatGPT 플랜 사용 · <a href={CHATGPT_USAGE}
        target="_blank" rel="noreferrer">사용량 관리</a></p>}
      {external && <p className="subtle">GPT에 사용할 발췌는 전송 허용 후 선택할 수 있습니다. 미리보기에서 실제로 보낼 내용을 확인하세요.</p>}
      {continuation && <div className="actions"><span>이전 질문과 답변을 함께 사용합니다.</span>
        <button type="button" className="ghost" onClick={() => setContinuation(undefined)}>이전 대화 빼기</button>
      </div>}
      <label>{draft ? '작성 방향' : '질문'}<textarea id={draft ? undefined : 'follow-up-input'} required={!draft} name="question" rows={2} maxLength={500}
        value={question} onChange={event => setQuestion(event.target.value)} /></label>
      <Fragment key={`${provider}:${continuation?.id ?? ''}`}>
      <label>참고 산출물<select name="related" defaultValue={external ? '' : from}>
        <option value="">선택 안 함</option>
        {related.map(item => <option key={item.id} value={item.current_revision_id}>
          {content.templates[item.channel].name} · {item.fields.title || item.fields.copy || item.fields.body || '작성 중'}
        </option>)}
      </select></label>
      <fieldset className="selection-list"><legend>사용할 확인 사실</legend>
        {facts.length ? facts.map(item => <label className="check" key={item.confirmed!.id}>
          <input type="checkbox" name="facts" value={item.confirmed!.id} defaultChecked={!external && !pressRequest && !continuation} />{item.label} · {item.confirmed!.value}{item.confirmed!.unit}
        </label>) : <p className="subtle">{external ? '사실표에서 확인했고 원문 발췌의 GPT 전송을 허용한 항목이 여기에 표시됩니다.' : '사실표에서 확인한 항목이 여기에 표시됩니다.'}</p>}
      </fieldset>
      <details open={external || undefined}>
        <summary>{pressRequest || external ? `원문 발췌 선택${recommended.size ? ` · 추천 ${recommended.size}개` : ''}` : '추가 원문 발췌 선택'}</summary>
        <SourceExcerptSelection sources={sources} recommended={recommended} external={external} />
      </details>
      {external && restricted.length > 0 && <details open={sources.length === 0 || undefined}>
        <summary>{restrictedRecommendations.length ? '추천 발췌의 GPT 전송 권한' : '발췌의 GPT 전송 권한'}</summary>
        <p className="subtle">보낼 수 있는 발췌만 하나씩 허용하세요. 허용한 발췌는 위 목록에서 직접 선택할 수 있습니다.</p>
        {permissionChoices.map(item => <div key={item.revision_id} className="evidence-choice">
          <a href={evidenceLink(item)} target="_blank" rel="noreferrer">{item.filename} · {sourceLabel(item.locator)}</a>
          <p className="preserve">{item.text.slice(0, 260)}</p>
          <ExternalPermission campaignId={campaignId} request={request} kind="source" revisionId={item.revision_id}
            label="이 발췌의" onChange={refreshOptions} />
        </div>)}
        <p><a href={campaignLink(campaignId)} target="_blank" rel="noreferrer">교재 자료에서 다른 발췌 열기</a></p>
      </details>}
      {external && options?.sources.length === 0 && !pressRequest && <p><a href={campaignLink(campaignId)}>교재 자료</a>에서 원문을 등록하고 <strong>근거로 사용</strong>을 누르세요.</p>}
      {external && options?.external_memo_allowed && <label className="check">
        <input type="checkbox" name="external_memo" /> 전송을 허용한 캠페인 메모 포함
      </label>}
      </Fragment>
      <button disabled={busy || pending || !options || (external && !options.external.available)
        || ((pressRequest || external) && sources.length === 0)}>모델 입력 미리보기</button>
    </form>
    <AlertModal message={error} />
    {(runs.length > 1 || (linkedRun && runs.length > 0)) && <label className="spaced">요청 기록<select value={run?.id ?? ''} onChange={event => {
      setChosen(event.target.value);
      setConsent('');
    }}>
      {[...(linkedRun && !runs.some(item => item.id === linkedRun.id) ? [linkedRun] : []), ...runs].map(item =>
        <option key={item.id} value={item.id}>{statuses[item.status]} · {item.model} · {item.applied_revision_id ? '적용됨' : item.context.question || '초안'}</option>)}
    </select></label>}
    {run && <div className="generation-result">
      <h3>{statuses[run.status]}</h3>
      <p className="subtle">{run.model}{run.elapsed_ms !== null ? ` · ${(run.elapsed_ms / 1000).toFixed(1)}초` : ''}
        {run.usage && ` · 입력 ${run.usage.input_tokens ?? '–'} / 출력 ${run.usage.output_tokens ?? '–'} 토큰`}</p>
      {externalPreview ? <div className="external-preview">
        <h4>OpenAI로 전송할 입력</h4>
        {run.external_messages?.filter(message => message.role === 'user').map(message =>
          <p className="preserve" key={message.role}>{message.content}</p>)}
        <details><summary>함께 보내는 시스템 지시</summary>
          {run.external_messages?.filter(message => message.role === 'system').map(message =>
            <p className="preserve" key={message.role}>{message.content}</p>)}
        </details>
        <label className="check">
          <input type="checkbox" checked={consent === run.id} onChange={event => setConsent(event.target.checked ? run.id : '')} />
          위 내용을 확인했고 이 요청을 OpenAI로 전송하는 데 동의합니다.
        </label>
      </div> : <details open={run.status === 'preview' ? true : undefined}><summary>선택된 모델 입력</summary>
        {run.context.question && <p>{run.context.question}</p>}
        {run.context.facts.map(item => <p key={item.id}>{item.label} · {item.value}{item.unit}</p>)}
        {run.context.sources.map(item => <div key={item.revision_id}>
          <a href={evidenceLink(item)}>{item.filename} · {sourceLabel(item.locator)}</a><p className="preserve">{item.text}</p>
        </div>)}
        {run.context.related && <p className="preserve">참고 {run.context.related.channel} · {run.context.related.text}</p>}
        {run.context.conversation?.map((turn, index) => <div className="evidence-choice" key={index}>
          {turn.question && <p>이전 질문 · {turn.question}</p>}<p>이전 응답 · {turn.answer}</p>
        </div>)}
      </details>}
      {run.error && <AlertModal key={run.id} title="AI 요청 오류" message={run.error}
        linkHref={run.provider === 'openai' ? '/settings#gpt-title' : run.error.includes('Ollama') ? '/settings#model-title' : undefined}
        linkLabel={run.provider === 'openai' ? '외부 GPT 설정' : 'AI 연결 설정'} />}
      <div className="actions">
        {run.status === 'preview' && <button disabled={busy || (externalPreview && consent !== run.id)}
          onClick={() => void transition('start')}>{externalPreview ? '동의하고 GPT에 전송' : '이 입력으로 실행'}</button>}
        {['preview', 'queued', 'running'].includes(run.status) && <button disabled={busy} onClick={() => void transition('cancel')}>요청 취소</button>}
      </div>
      {run.result?.answer && <p className="preserve">{run.result.answer}</p>}
      {run.result?.fields && draft && <div className="work-grid">
        <div><h4>현재 저장본</h4>{Object.entries(run.result.fields).map(([key]) => <p key={key} className="preserve">{content.templates[draft.channel].fields[key]} · {draft.revision.fields[key] || '비어 있음'}</p>)}</div>
        <div><h4>AI 제안</h4>{variants ? <BannerChoices key={run.id} variants={variants} selected={selected}
          notice={run.result.variant_notice} onSelect={index => setVariantChoice({ runId: run.id, index })} />
          : Object.entries(run.result.fields).map(([key, value]) => <p key={key} className="preserve">{content.templates[draft.channel].fields[key]} · {value}</p>)}</div>
      </div>}
      {variants && citations.length > 0 && <h4>{selected + 1}번 후보의 인용 근거</h4>}
      {citations.map(id => {
        const source = run.context.sources.find(item => item.revision_id === id);
        return source ? <p key={id}><a href={evidenceLink(source)}>{source.filename} · {sourceLabel(source.locator)}</a></p> : null;
      })}
      {run.result?.questions.map((question, index) => <p key={index}>확인 질문 · {question}</p>)}
      {run.followup_questions.length > 0 && <div className="spaced">
        <h4>추천 후속 질문</h4>
        <ul className="plain-list">{run.followup_questions.map((prompt, index) => <li key={prompt}>
          {draft ? <a href={`${campaignLink(campaignId, new URLSearchParams({ tab: 'facts', followup: run.id, suggestion: String(index) }))}#follow-up-title`}>
            {prompt}</a> : <button type="button" className="link-button" onClick={() => {
              setProvider(run.provider);
              setContinuation(run);
              setQuestion(prompt);
              document.getElementById('follow-up-input')?.focus();
            }}>{prompt}</button>}
        </li>)}</ul>
      </div>}
      {run.result?.fields && !run.applied_revision_id && <button disabled={busy || draft?.current_revision_id !== run.base_revision_id}
        onClick={() => void apply()}>{variants ? '선택한 후보를 편집본에 적용' : '제안을 편집본에 적용'}</button>}
      {run.applied_revision_id && <p role="status">{appliedVariant !== undefined ? `${appliedVariant + 1}번 후보를 ` : ''}편집본에 적용했습니다.</p>}
    </div>}
  </section>;
}
