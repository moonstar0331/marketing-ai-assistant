import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { AlertModal } from './modal';
import { campaignApi, campaignLink, editorLink, errorMessage, jsonRequest, quickLink, type RequestApi } from './api';
import { draftStates, evidenceLink, type ContentIndex, type DraftDetail, type DraftState, type GenerationOptions, type Revision } from './editorial-types';
import { AdContextCard } from './ad-context';
import { ExternalPermission } from './external-permission';
import { GenerationPanel } from './generation-panel';
import { sourceLabel } from './source-viewer';
import { ViewSwitch } from './view-switch';
import { RemoveButton } from './trash';
import { SeriesPanel } from './series-panel';
import { ScreenGuide, editorGuides } from './screen-guide';

type Edit = Pick<Revision, 'fields' | 'rules' | 'citations'>;
const editable = (revision: Revision): Edit => ({ fields: revision.fields, rules: revision.rules, citations: revision.citations });
const editorViews = [
  { key: 'write', label: '직접 작성' }, { key: 'ai', label: 'AI 초안' }, { key: 'review', label: '검토·내보내기' },
] as const;
type EditorView = typeof editorViews[number]['key'];

export function DraftsPanel({ campaignId, request, quick = false, helpMount }: {
  campaignId: string; request: RequestApi; quick?: boolean; helpMount: HTMLDivElement | null;
}) {
  const query = new URLSearchParams(window.location.search);
  const [index, setIndex] = useState<ContentIndex>();
  const [options, setOptions] = useState<GenerationOptions>();
  const [selected, setSelected] = useState<DraftDetail>();
  const [error, setError] = useState('');
  const [showCreate, setShowCreate] = useState(query.has('channel'));
  const [creating, setCreating] = useState(false);
  const [removed, setRemoved] = useState(false);
  const linked = query.get('draft');
  const path = `${campaignApi(campaignId)}/content`;

  const refresh = useCallback(() => request<ContentIndex>(path).then(setIndex), [path, request]);
  useEffect(() => {
    void refresh().catch(error => setError(errorMessage(error)));
    if (!linked) return;
    void Promise.all([
      request<GenerationOptions>(`${campaignApi(campaignId)}/generation/options`),
      request<DraftDetail>(`${path}/${encodeURIComponent(linked)}`),
    ]).then(([found, draft]) => { setOptions(found); setSelected(draft); }).catch(error => setError(errorMessage(error)));
  }, [campaignId, linked, path, refresh, request]);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const channel = new FormData(event.currentTarget).get('channel');
    setCreating(true);
    setError('');
    try {
      const created = await request<DraftDetail>(path, jsonRequest('POST', { channel }));
      const next = new URLSearchParams({ draft: created.id });
      const from = query.get('from');
      if (from) next.set('from', from);
      window.location.assign(editorLink(campaignId, quick, next));
    } catch (error) { setError(errorMessage(error)); setCreating(false); }
  }

  if (!index || (linked && (!selected || !options))) return <>
    {error ? <AlertModal title="문구를 열 수 없습니다" message={error} /> : <p role="status">문구를 불러오는 중입니다.</p>}
    {error && linked && <a href={editorLink(campaignId, quick)}>문구 목록으로 돌아가기</a>}
  </>;
  if (selected && options) {
    return <DraftEditor key={selected.id} initial={selected} request={request} campaignId={campaignId} quick={quick}
      content={index} options={options} onChange={refresh} helpMount={helpMount} />;
  }
  const createOpen = showCreate || index.drafts.length === 0;
  return <>
    <ScreenGuide guide={editorGuides.list} mount={helpMount} />
    <section aria-labelledby="draft-picker-title">
      <div className="section-heading">
        <h2 id="draft-picker-title">문구 목록</h2>
        {index.drafts.length > 0 && <button className={createOpen ? 'ghost' : 'primary'} aria-expanded={createOpen}
          aria-controls="create-copy" onClick={() => setShowCreate(value => !value)}>{createOpen ? '닫기' : '새 문구'}</button>}
      </div>
      <form onSubmit={create} id="create-copy" className="form-row create-copy" hidden={!createOpen}>
        <label>만들 문구<select name="channel" defaultValue={query.get('channel') ?? 'press_request'}>
          {Object.entries(index.templates).map(([key, item]) => <option key={key} value={key}>{item.name}</option>)}
        </select></label><button className="primary align-end" disabled={creating}>문구 만들기</button>
      </form>
      {removed && <p role="status">문구를 휴지통으로 이동했습니다. <a href="/settings#trash-title">휴지통 열기</a></p>}
      <ul className="plain-list">
        {index.drafts.map(item => <li key={item.id} className="work-list-row removable-row">
          <a href={editorLink(campaignId, quick, new URLSearchParams({ draft: item.id }))}>
            <strong>{item.fields.title || item.fields.copy || item.fields.body || '작성 중인 문구'}</strong>
            <small>{index.templates[item.channel].name} · {draftStates[item.state]}</small>
          </a>
          <RemoveButton request={request} url={`${path}/${encodeURIComponent(item.id)}`} label="문구 삭제"
            title={(item.fields.title || item.fields.copy || item.fields.body || index.templates[item.channel].name).slice(0, 120)}
            onError={setError} onRemoved={() => {
              setRemoved(true);
              setIndex(current => current && { ...current, drafts: current.drafts.filter(draft => draft.id !== item.id) });
            }} />
        </li>)}
      </ul>
      <AlertModal message={error} />
    </section>
  </>;
}

function DraftEditor({ initial, request, campaignId, content, options, onChange, quick, helpMount }: {
  initial: DraftDetail; request: RequestApi; campaignId: string; content: ContentIndex; options: GenerationOptions;
  onChange: () => Promise<void>; quick: boolean; helpMount: HTMLDivElement | null;
}) {
  const [detail, setDetail] = useState(initial);
  const [edit, setEdit] = useState(() => editable(initial.revision));
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const [previous, setPrevious] = useState<Revision>();
  const [reuseId, setReuseId] = useState('');
  const [reason, setReason] = useState('');
  const [view, setView] = useState<EditorView>(() => {
    const query = new URLSearchParams(window.location.search);
    if (query.has('revision') || query.get('step') === 'review') return 'review';
    return query.get('step') === 'ai' ? 'ai' : 'write';
  });
  const latest = useRef({ edit, reason });
  latest.current = { edit, reason };
  const saved = useRef({ id: initial.current_revision_id, text: JSON.stringify(editable(initial.revision)) });
  const writing = useRef<Promise<void> | null>(null);
  const conflict = useRef(false);
  const template = content.templates[detail.channel];
  const path = `${campaignApi(campaignId)}/content/${detail.id}`;

  const flush = useCallback(async (): Promise<number> => {
    while (writing.current) await writing.current;
    const data = latest.current;
    const text = JSON.stringify(data.edit);
    if (text === saved.current.text) return saved.current.id;
    if (conflict.current) throw new Error('저장 충돌을 해결하려면 작성 중인 내용을 복사한 뒤 산출물을 다시 열어 주세요.');
    setStatus('저장 중');
    const promise = request<DraftDetail>(path, jsonRequest('PUT', {
      ...data.edit, expected_revision_id: saved.current.id, reason: data.reason.trim() || '편집 내용 자동 저장',
    })).then(next => {
      saved.current = { id: next.current_revision_id, text };
      setDetail(next);
      setStatus('저장됨');
      void onChange().catch(() => {});
    }).catch((failure: unknown) => {
      if (/다른 화면/.test(errorMessage(failure))) conflict.current = true;
      setStatus('저장 실패');
      throw failure;
    });
    writing.current = promise;
    try { await promise; }
    finally { if (writing.current === promise) writing.current = null; }
    return saved.current.id;
  }, [onChange, path, request]);

  useEffect(() => {
    if (busy || JSON.stringify(edit) === saved.current.text || conflict.current) return;
    const timer = window.setTimeout(() => void flush().catch(error => setError(errorMessage(error))), 650);
    return () => window.clearTimeout(timer);
  }, [edit, flush, busy]);

  useEffect(() => {
    const guard = (event: BeforeUnloadEvent) => {
      if (JSON.stringify(latest.current.edit) !== saved.current.text) { event.preventDefault(); event.returnValue = ''; }
    };
    window.addEventListener('beforeunload', guard);
    return () => window.removeEventListener('beforeunload', guard);
  }, []);

  useEffect(() => {
    const query = new URLSearchParams(window.location.search);
    const revision = Number(query.get('revision'));
    if (query.get('draft') === initial.id && Number.isInteger(revision) && revision > 0) {
      void request<Revision>(`${path}/revisions/${revision}`).then(setPrevious).catch(error => setError(errorMessage(error)));
    }
  }, [initial.id, path, request]);

  function accept(next: DraftDetail) {
    const value = editable(next.revision);
    setDetail(next);
    setEdit(value);
    saved.current = { id: next.current_revision_id, text: JSON.stringify(value) };
    setPrevious(undefined);
    setStatus('저장됨');
    void onChange().catch(() => {});
  }

  async function action(work: (id: number) => Promise<void>) {
    setError('');
    setBusy(true);
    try { await work(await flush()); }
    catch (error) { setError(errorMessage(error)); }
    finally { setBusy(false); }
  }

  async function changeReview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    await saveReview(data.get('state'), data.get('note'), data.get('review_on'));
  }

  async function saveReview(state: FormDataEntryValue | null, note: FormDataEntryValue | null, reviewOn: FormDataEntryValue | null) {
    await action(async expected => accept(await request<DraftDetail>(`${path}/review`, jsonRequest('POST', {
      expected_revision_id: expected, state, note, review_on: reviewOn || null,
    }))));
  }

  async function applyDraft(requestId: string, variantIndex?: number) {
    setError('');
    setBusy(true);
    try {
      const expected = await flush();
      const next = await request<DraftDetail>(`${campaignApi(campaignId)}/generation/${requestId}/apply`,
        jsonRequest('POST', { expected_revision_id: expected, variant_index: variantIndex }));
      accept(next);
      setStatus('AI 초안을 편집본에 적용했습니다.');
      setView('write');
      return next;
    } finally { setBusy(false); }
  }

  async function exportFile(format: 'txt' | 'md' | 'docx' | 'handoff', copy = false) {
    await action(async expected => {
      const blob = await request<Blob>(`${path}/export`, jsonRequest('POST', { expected_revision_id: expected, format }));
      accept(await request<DraftDetail>(path));
      if (copy) {
        await navigator.clipboard.writeText(await blob.text());
        setStatus('클립보드에 복사했습니다.');
        return;
      }
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = format === 'handoff' ? '출간 홍보 검토 전달.zip' : `${template.name}-${expected}.${format}`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  }

  async function recordPublication(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    await action(async expected => {
      await request(`${path}/publication`, jsonRequest('POST', {
        expected_revision_id: expected, outcome: data.get('outcome'), url: data.get('url'),
        occurred_at: data.get('occurred_at'), note: data.get('note'),
      }));
      accept(await request<DraftDetail>(path));
      form.reset();
    });
  }

  const design = detail.channel === 'press';
  const pressRequest = detail.channel === 'press_request';
  const hasWord = design || pressRequest;
  const approved = detail.state === 'reviewed' || detail.state === 'exported';
  const reuse = content.reusable.find(item => String(item.id) === reuseId);
  const reusable = content.reusable.filter(item => item.draft_id !== detail.id && Object.keys(item.fields).length);
  return <>
    <div className="editor-heading">
      <a className="back-link" href={editorLink(campaignId, quick)}>← 문구 목록</a>
      <div className="section-heading"><h2>{template.name}</h2><span className="chip">{draftStates[detail.state]} · {detail.revision.version}차</span></div>
    </div>
    {pressRequest && <p className="subtle">유관부서 참고자료를 바탕으로 언론보도 담당자에게 전달할 요청서를 작성합니다.</p>}
    <ViewSwitch label="문구 작업" views={editorViews} current={view} onChange={setView} />
    <ScreenGuide key={view} guide={editorGuides[view]} mount={helpMount} />
    {status && <p role="status">{status}</p>}
    <AlertModal message={error} />
    <SeriesPanel campaignId={campaignId} request={request} channel={detail.channel}
      approved={approved ? { id: detail.id, revision: detail.current_revision_id,
        fields: Object.fromEntries(Object.entries(detail.revision.fields).filter(([, text]) => text.trim())) } : undefined}
      onUseBlocked={words => {
        const blocked = [...new Set([...edit.rules.blocked, ...words])];
        if (blocked.length > 30 || blocked.join(', ').length > 800) {
          setError('현재 편집본의 금칙어는 최대 30개, 입력창 기준 800자입니다. 적용할 단어를 직접 선택해 주세요.');
          return;
        }
        setEdit(current => ({ ...current, rules: { ...current.rules, blocked } }));
        setView('write');
        setStatus('제품군의 금칙어를 편집본에 추가했습니다.');
      }} />
    {detail.ad_context && <details className="context-disclosure">
      <summary>광고 성과 근거 · {detail.ad_context.label}</summary>
      <AdContextCard campaignId={campaignId} context={detail.ad_context} />
    </details>}
    <section className="task-panel" aria-labelledby="draft-editor-title" hidden={view !== 'write'}>
      <h2 id="draft-editor-title">{pressRequest ? '요청서 편집' : '문구 편집'}</h2>
      {pressRequest && <div className="actions">
        <button className="primary" disabled={busy || ['title', 'lead', 'body'].every(key => edit.fields[key]?.trim())}
          onClick={() => void action(async expected => {
            accept(await request<DraftDetail>(`${path}/press-starter`, jsonRequest('POST', { expected_revision_id: expected })));
            setStatus('비어 있는 항목에 원문 기반 기본안을 채웠습니다. 문구와 출처를 확인해 주세요.');
          })}>원문으로 기본안 채우기</button>
        <button className="ghost" onClick={() => setView('ai')}>AI에 초안 요청</button>
      </div>}
      {detail.reuse_origin && <p><a href={campaignLink(detail.reuse_origin.campaign_id, new URLSearchParams({
        tab: 'content', draft: detail.reuse_origin.draft_id, revision: String(detail.reuse_origin.revision_id),
      }))}>재사용 출처 · {detail.reuse_origin.title} {detail.reuse_origin.version}차</a></p>}
      <div className="work-grid">
        <div>
          <fieldset className="form-stack selection-list" disabled={busy}>
            <legend>{pressRequest ? '요청 정보와 본문' : '문구 입력'}</legend>
            {Object.entries(template.fields).map(([key, title]) => <label key={key}>{title}
              <textarea rows={key === 'body' || key === 'lead' ? 4 : 2} value={edit.fields[key] ?? ''} maxLength={5000}
                placeholder={pressRequest ? ({ press_schedule: '희망 송출일과 전달할 사항', attachments: '첨부파일명이나 링크',
                  asset_note: '최종 이미지 전달 예정일', closing: '판매처, 확인한 책임자 코멘트, 추가 참고사항' } as Record<string, string>)[key] : undefined}
                onChange={event => setEdit(value => ({ ...value, fields: { ...value.fields, [key]: event.target.value } }))} />
              {edit.rules.limits[key] && <small>{[...(edit.fields[key] ?? '').normalize('NFC')].length} / {edit.rules.limits[key]}자 · 공백과 문장부호 포함</small>}
            </label>)}
            <details><summary>글자 수와 금칙어 설정</summary>
              {Object.keys(template.limits).map(key => <label key={key}>{template.fields[key]} 글자 수 제한
                <input type="number" min={1} max={500} value={edit.rules.limits[key]} onChange={event => {
                  const limit = event.target.valueAsNumber;
                  if (Number.isInteger(limit) && limit >= 1 && limit <= 500) setEdit(value => ({ ...value, rules: { ...value.rules, limits: { ...value.rules.limits, [key]: limit } } }));
                }} />
              </label>)}
              <label>금칙어, 쉼표로 구분<input key={edit.rules.blocked.join(', ')} defaultValue={edit.rules.blocked.join(', ')} maxLength={800}
                onBlur={event => setEdit(value => ({ ...value, rules: { ...value.rules, blocked: event.target.value.split(',').map(word => word.trim()).filter(Boolean).slice(0, 30) } }))} /></label>
            </details>
            <details><summary>원문 근거 선택 · {edit.citations.length}개</summary>
              {options.sources.map(item => <div key={item.revision_id} className="evidence-choice">
                <label className="check"><input type="checkbox" checked={edit.citations.includes(item.revision_id)} onChange={event => {
                  const checked = event.target.checked;
                  setEdit(value => ({ ...value, citations: checked ? [...value.citations, item.revision_id] : value.citations.filter(id => id !== item.revision_id) }));
                }} />{item.text.slice(0, 120)}</label>
                <a href={evidenceLink(item, quick ? 'edit' : undefined)}>{item.filename} · {sourceLabel(item.locator)}</a>
              </div>)}
              {edit.citations.filter(id => !options.sources.some(item => item.revision_id === id)).map(id => <label key={id} className="check">
                <input type="checkbox" checked onChange={() => setEdit(value => ({ ...value, citations: value.citations.filter(value => value !== id) }))} />이전 근거 {id}
              </label>)}
            </details>
            <details><summary>수정 사유 남기기</summary>
              <label>수정 사유<input value={reason} onChange={event => setReason(event.target.value)} maxLength={500} /></label>
            </details>
            <button className="primary" onClick={() => void action(async () => setStatus('저장됨'))}>편집 저장</button>
          </fieldset>
        </div>
        <div>
          <h3>채널 미리보기</h3>
          {design && <p className="subtle">A4 편집 목표 · 리드 5~6줄 · 본문 12~15줄</p>}
          <div className={`draft-preview${design ? ' press-preview' : ''}`}>
            {Object.entries(template.fields).map(([key, label]) => edit.fields[key] && <div key={key}><strong>{label}</strong>
              <p className="preserve">{edit.fields[key]}</p></div>)}
          </div>
        </div>
      </div>
    </section>
    <div className="task-panel" hidden={view !== 'ai'}>
      <GenerationPanel campaignId={campaignId} request={request} content={content} draft={detail} beforePreview={flush} applyDraft={applyDraft} />
    </div>
    <section className="task-panel" aria-labelledby="draft-review-title" hidden={view !== 'review'}>
      <h2 id="draft-review-title">검토·내보내기</h2>
      <h3>저장본 검수</h3>
      {[...detail.validation.errors, ...detail.validation.warnings].length ? <ul>
        {detail.validation.errors.map(text => <li key={text} className="error-text">{text}</li>)}
        {detail.validation.warnings.map(text => <li key={text}>{text}</li>)}
      </ul> : <p>저장한 편집본이 채널 규격을 충족합니다.</p>}
      <div className="actions">
        {detail.validation.errors.length > 0 && <button onClick={() => setView('write')}>문구 수정</button>}
        {!approved && <button className="primary" disabled={busy || detail.validation.errors.length > 0}
          onClick={() => void saveReview('reviewed', detail.review_note, detail.review_on)}>검토 완료로 표시</button>}
        <a className="button ghost" href={quick ? quickLink(campaignId, new URLSearchParams({ tool: 'facts' }))
          : campaignLink(campaignId, new URLSearchParams({ tab: 'facts' }))}>교재 사실표 확인</a>
      </div>
      <h3>파일 저장과 복사</h3>
      {!approved && <p className="subtle">검토 완료로 표시하면 문구를 복사하거나 내려받을 수 있습니다.</p>}
      <div className="actions">
        {hasWord && <button className="primary" disabled={busy || !approved} onClick={() => void exportFile('docx')}>{pressRequest ? '보도자료 요청서 Word 다운로드' : 'Word 다운로드'}</button>}
        {pressRequest && <button disabled={busy || !approved} onClick={() => void exportFile('handoff')}>검토 전달 ZIP 내려받기</button>}
        <button className={hasWord ? undefined : 'primary'} disabled={busy || !approved} onClick={() => void exportFile('txt', true)}>문구 복사</button>
        <button disabled={busy || !approved} onClick={() => void exportFile('txt')}>텍스트 다운로드</button>
        <button disabled={busy || !approved} onClick={() => void exportFile('md')}>Markdown 다운로드</button>
      </div>
      <ExternalPermission key={detail.current_revision_id} campaignId={campaignId} request={request}
        kind="draft" revisionId={detail.current_revision_id} label="저장한 문구" />
      <details className="spaced"><summary>검토 일정·메모</summary>
        <form className="form-stack" key={`${detail.id}-${detail.review_note}-${detail.state}-${detail.review_on}`} onSubmit={changeReview}>
          <label>상태<select name="state" defaultValue={detail.state === 'exported' ? 'reviewed' : detail.state}>
            {(['writing', 'review_needed', 'reviewed'] as DraftState[]).map(state => <option key={state} value={state}>{draftStates[state]}</option>)}
          </select></label>
          <label>검토 메모<textarea name="note" defaultValue={detail.review_note} rows={3} maxLength={5000} /></label>
          <label>검토 예정일<input name="review_on" type="date" defaultValue={detail.review_on ?? ''} /></label>
          <button disabled={busy}>검토 상태 저장</button>
        </form>
      </details>
      <details className="spaced" open={new URLSearchParams(window.location.search).has('revision') ? true : undefined}><summary>편집 이력과 복원</summary>
        <ul className="plain-list">{detail.history.map(item => <li key={item.id} className="list-row">
          <button className="link-button" onClick={() => void request<Revision>(`${path}/revisions/${item.id}`).then(setPrevious).catch(error => setError(errorMessage(error)))}>{item.version}차 · {item.reason}</button>
        </li>)}</ul>
        {previous && <div className="work-grid">
          <div><h4>{previous.version}차 저장본</h4>{Object.entries(previous.fields).map(([key, text]) => <p key={key} className="preserve">{template.fields[key]} · {text}</p>)}</div>
          <div><h4>현재 편집본</h4>{Object.entries(edit.fields).map(([key, text]) => <p key={key} className="preserve">{template.fields[key]} · {text}</p>)}
            <button disabled={busy || previous.id === detail.current_revision_id} onClick={() => void action(async expected => {
              accept(await request<DraftDetail>(`${path}/revisions/${previous.id}/restore`, jsonRequest('POST', { expected_revision_id: expected })));
            })}>이 버전을 복원</button>
          </div>
        </div>}
      </details>
      {reusable.length > 0 && <details className="spaced"><summary>같은 교재의 승인 문구 재사용</summary>
        <form className="form-stack" onSubmit={event => {
          event.preventDefault();
          if (!reuse) return;
          const data = new FormData(event.currentTarget);
          void action(async expected => accept(await request<DraftDetail>(`${path}/reuse`, jsonRequest('POST', {
            expected_revision_id: expected, source_revision_id: reuse.id, source_field: data.get('source'), target_field: data.get('target'),
          }))));
        }}>
          <label>승인 산출물<select value={reuseId} onChange={event => setReuseId(event.target.value)}>
            <option value="">선택</option>{reusable.map(item => <option key={item.id} value={item.id}>{item.title} · {content.templates[item.channel].name}</option>)}
          </select></label>
          {reuse && <>
            <label>가져올 문구<select name="source">{Object.entries(reuse.fields).map(([key, text]) => <option key={key} value={key}>{text}</option>)}</select></label>
            <label>적용 위치<select name="target">{Object.entries(template.fields).filter(([key]) => key !== 'link').map(([key, title]) => <option key={key} value={key}>{title}</option>)}</select></label>
            <button disabled={busy}>편집본에 재사용</button>
          </>}
        </form>
      </details>}
      {!pressRequest && <details className="spaced"><summary>실제 게시 결과 기록</summary>
        <form className="form-stack" onSubmit={recordPublication}>
          <label>결과<select name="outcome"><option value="posted">게시 완료</option><option value="failed">게시 실패</option></select></label>
          <label>게시 링크<input type="url" name="url" maxLength={2000} /></label>
          <label>게시 또는 확인 시각<input type="datetime-local" name="occurred_at" required /></label>
          <label>메모<input name="note" maxLength={5000} /></label>
          <button disabled={busy}>게시 기록 저장</button>
        </form>
        <ul className="plain-list">{detail.publications.map(item => <li key={item.id} className="list-row">
          {item.outcome === 'posted' ? '게시 완료' : '게시 실패'} · {new Date(item.occurred_at).toLocaleString()} · {item.note}
          {item.publication_url && <p><a href={item.publication_url} target="_blank" rel="noreferrer">게시 링크</a></p>}
        </li>)}</ul>
      </details>}
    </section>
  </>;
}
