import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { campaignApi, campaignLink, errorMessage, jsonRequest, type RequestApi } from './api';
import { draftStates, evidenceLink, type ContentIndex, type DraftDetail, type DraftState, type GenerationOptions, type Revision } from './editorial-types';
import { AdContextCard } from './ad-context';
import { GenerationPanel } from './generation-panel';
import { sourceLabel } from './source-viewer';

type Edit = Pick<Revision, 'fields' | 'rules' | 'citations'>;
const editable = (revision: Revision): Edit => ({ fields: revision.fields, rules: revision.rules, citations: revision.citations });

export function DraftsPanel({ campaignId, request }: { campaignId: string; request: RequestApi }) {
  const query = new URLSearchParams(window.location.search);
  const [index, setIndex] = useState<ContentIndex>();
  const [options, setOptions] = useState<GenerationOptions>();
  const [selected, setSelected] = useState<DraftDetail>();
  const [error, setError] = useState('');
  const path = `${campaignApi(campaignId)}/content`;

  const refresh = useCallback(() => request<ContentIndex>(path).then(setIndex), [path, request]);
  useEffect(() => {
    void refresh().catch(error => setError(errorMessage(error)));
    void request<GenerationOptions>(`${campaignApi(campaignId)}/generation/options`).then(setOptions).catch(error => setError(errorMessage(error)));
    const linked = new URLSearchParams(window.location.search).get('draft');
    if (linked) void request<DraftDetail>(`${path}/${encodeURIComponent(linked)}`).then(setSelected).catch(error => setError(errorMessage(error)));
  }, [campaignId, path, refresh, request]);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const channel = new FormData(event.currentTarget).get('channel');
    try {
      const created = await request<DraftDetail>(path, jsonRequest('POST', { channel }));
      const next = new URLSearchParams({ tab: 'content', draft: created.id });
      const from = query.get('from');
      if (from) next.set('from', from);
      window.location.assign(campaignLink(campaignId, next));
    } catch (error) { setError(errorMessage(error)); }
  }

  if (!index || !options) return <p role={error ? 'alert' : 'status'}>{error || '산출물을 불러오는 중입니다.'}</p>;
  return <>
    <section aria-labelledby="draft-picker-title">
      <h2 id="draft-picker-title">캠페인 산출물</h2>
      <form onSubmit={create} className="form-row spaced">
        <label>채널<select name="channel" defaultValue={query.get('channel') ?? 'press'}>
          {Object.entries(index.templates).map(([key, item]) => <option key={key} value={key}>{item.name}</option>)}
        </select></label><button className="primary align-end">새 산출물</button>
      </form>
      <ul className="plain-list">
        {index.drafts.map(item => <li key={item.id} className="list-row">
          <a href={campaignLink(campaignId, new URLSearchParams({ tab: 'content', draft: item.id }))}>
            {index.templates[item.channel].name} · {item.fields.title || item.fields.copy || item.fields.body || '새 문구'}
          </a><small>{draftStates[item.state]}</small>
        </li>)}
      </ul>
      {error && <p className="error-text" role="alert">{error}</p>}
    </section>
    {selected && <DraftEditor key={selected.id} initial={selected} request={request} campaignId={campaignId} content={index} options={options} onChange={refresh} />}
  </>;
}

function DraftEditor({ initial, request, campaignId, content, options, onChange }: {
  initial: DraftDetail; request: RequestApi; campaignId: string; content: ContentIndex; options: GenerationOptions;
  onChange: () => Promise<void>;
}) {
  const [detail, setDetail] = useState(initial);
  const [edit, setEdit] = useState(() => editable(initial.revision));
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const [previous, setPrevious] = useState<Revision>();
  const [reuseId, setReuseId] = useState('');
  const [reason, setReason] = useState('');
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
    await action(async expected => accept(await request<DraftDetail>(`${path}/review`, jsonRequest('POST', {
      expected_revision_id: expected, state: data.get('state'), note: data.get('note'), review_on: data.get('review_on') || null,
    }))));
  }

  async function applyDraft(requestId: string) {
    setError('');
    setBusy(true);
    try {
      const expected = await flush();
      const next = await request<DraftDetail>(`${campaignApi(campaignId)}/generation/${requestId}/apply`,
        jsonRequest('POST', { expected_revision_id: expected }));
      accept(next);
      return next;
    } finally { setBusy(false); }
  }

  async function exportFile(format: 'txt' | 'md' | 'docx', copy = false) {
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
      link.download = `${template.name}-${expected}.${format}`;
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
  const approved = detail.state === 'reviewed' || detail.state === 'exported';
  const reuse = content.reusable.find(item => String(item.id) === reuseId);
  const reusable = content.reusable.filter(item => item.draft_id !== detail.id && Object.keys(item.fields).length);
  return <>
    <section className="spaced-section" aria-labelledby="draft-editor-title">
      <div className="heading"><h2 id="draft-editor-title">{template.name} 편집</h2><span>{draftStates[detail.state]} · {detail.revision.version}차</span></div>
      {status && <p role="status">{status}</p>}
      {error && <p role="alert" className="error-text">{error}</p>}
      {detail.reuse_origin && <p><a href={campaignLink(detail.reuse_origin.campaign_id, new URLSearchParams({
        tab: 'content', draft: detail.reuse_origin.draft_id, revision: String(detail.reuse_origin.revision_id),
      }))}>재사용 출처 · {detail.reuse_origin.title} {detail.reuse_origin.version}차</a></p>}
      {detail.ad_context && <AdContextCard campaignId={campaignId} context={detail.ad_context} />}
      <div className="work-grid">
        <div>
          <fieldset className="form-stack selection-list" disabled={busy}>
            <legend>문구 입력</legend>
            {Object.entries(template.fields).map(([key, title]) => <label key={key}>{title}
              <textarea rows={key === 'body' || key === 'lead' ? 4 : 2} value={edit.fields[key] ?? ''} maxLength={5000}
                onChange={event => setEdit(value => ({ ...value, fields: { ...value.fields, [key]: event.target.value } }))} />
              {edit.rules.limits[key] && <small>{[...(edit.fields[key] ?? '').normalize('NFC')].length} / {edit.rules.limits[key]}자 · 공백과 문장부호 포함</small>}
            </label>)}
            <label>수정 사유<input value={reason} onChange={event => setReason(event.target.value)} maxLength={500} /></label>
            <details><summary>글자 수와 금칙어 설정</summary>
              {Object.keys(template.limits).map(key => <label key={key}>{template.fields[key]} 글자 수 제한
                <input type="number" min={1} max={500} value={edit.rules.limits[key]} onChange={event => {
                  const limit = event.target.valueAsNumber;
                  if (Number.isInteger(limit) && limit >= 1 && limit <= 500) setEdit(value => ({ ...value, rules: { ...value.rules, limits: { ...value.rules.limits, [key]: limit } } }));
                }} />
              </label>)}
              <label>금칙어, 쉼표로 구분<input key={detail.id} defaultValue={edit.rules.blocked.join(', ')} maxLength={800}
                onBlur={event => setEdit(value => ({ ...value, rules: { ...value.rules, blocked: event.target.value.split(',').map(word => word.trim()).filter(Boolean).slice(0, 30) } }))} /></label>
            </details>
            <details><summary>원문 근거 선택 · {edit.citations.length}개</summary>
              {options.sources.map(item => <div key={item.revision_id} className="evidence-choice">
                <label className="check"><input type="checkbox" checked={edit.citations.includes(item.revision_id)} onChange={event => {
                  const checked = event.target.checked;
                  setEdit(value => ({ ...value, citations: checked ? [...value.citations, item.revision_id] : value.citations.filter(id => id !== item.revision_id) }));
                }} />{item.text.slice(0, 120)}</label>
                <a href={evidenceLink(item)}>{item.filename} · {sourceLabel(item.locator)}</a>
              </div>)}
              {edit.citations.filter(id => !options.sources.some(item => item.revision_id === id)).map(id => <label key={id} className="check">
                <input type="checkbox" checked onChange={() => setEdit(value => ({ ...value, citations: value.citations.filter(value => value !== id) }))} />이전 근거 {id}
              </label>)}
            </details>
            <button onClick={() => void action(async () => setStatus('저장됨'))}>편집 저장</button>
          </fieldset>
        </div>
        <div>
          <h3>채널 미리보기</h3>
          {design && <p className="subtle">A4 편집 목표 · 리드 5~6줄 · 본문 12~15줄</p>}
          <div className={`draft-preview${design ? ' press-preview' : ''}`}>
            {Object.entries(template.fields).map(([key, label]) => edit.fields[key] && <div key={key}><strong>{label}</strong>
              <p className="preserve">{edit.fields[key]}</p></div>)}
          </div>
          <h3>저장본 검수</h3>
          {[...detail.validation.errors, ...detail.validation.warnings].length ? <ul>
            {detail.validation.errors.map(text => <li key={text} className="error-text">{text}</li>)}
            {detail.validation.warnings.map(text => <li key={text}>{text}</li>)}
          </ul> : <p>저장한 편집본이 채널 규격을 충족합니다.</p>}
          <a href={`${window.location.pathname}?tab=facts`}>교재 사실표 확인</a>
        </div>
      </div>
      <details className="spaced"><summary>개인 검토와 내보내기</summary>
        <form className="form-stack" key={`${detail.id}-${detail.review_note}-${detail.state}-${detail.review_on}`} onSubmit={changeReview}>
          <label>상태<select name="state" defaultValue={detail.state === 'exported' ? 'reviewed' : detail.state}>
            {(['writing', 'review_needed', 'reviewed'] as DraftState[]).map(state => <option key={state} value={state}>{draftStates[state]}</option>)}
          </select></label>
          <label>검토 메모<textarea name="note" defaultValue={detail.review_note} rows={3} maxLength={5000} /></label>
          <label>검토 예정일<input name="review_on" type="date" defaultValue={detail.review_on ?? ''} /></label>
          <button disabled={busy}>검토 상태 저장</button>
        </form>
        <div className="actions">
          <button disabled={busy || !approved} onClick={() => void exportFile('txt', true)}>텍스트 복사</button>
          <button disabled={busy || !approved} onClick={() => void exportFile('txt')}>텍스트 다운로드</button>
          <button disabled={busy || !approved} onClick={() => void exportFile('md')}>Markdown 다운로드</button>
          {design && <button disabled={busy || !approved} onClick={() => void exportFile('docx')}>Word 다운로드</button>}
        </div>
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
      <details className="spaced"><summary>실제 게시 결과 기록</summary>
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
      </details>
    </section>
    <GenerationPanel campaignId={campaignId} request={request} content={content} draft={detail} beforePreview={flush} applyDraft={applyDraft} />
  </>;
}
