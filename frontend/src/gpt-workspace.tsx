import { useEffect, useRef, useState, type FormEvent } from 'react';
import { ScreenGuide, screenGuides } from './screen-guide';
import { AlertModal, useConfirmDialog } from './modal';
import { campaignApi, campaignLink, errorMessage, jsonRequest, localResponse, type Campaign, type RequestApi } from './api';
import { ChatGPTImport } from './chatgpt-import';
import { evidenceLink, type ContentIndex, type GenerationOptions } from './editorial-types';
import { ExternalPermission } from './external-permission';
import type { ExternalStatus } from './external-settings';
import { sourceLabel } from './source-viewer';
import { TrashIcon } from './trash';

const THREADS = '/api/gpt/threads';
const GPT_SETTINGS = '/settings#gpt-title';
const parameters = new URLSearchParams(window.location.search);

type Message = { id: number; role: 'user' | 'assistant'; content: string; model: string | null; source_ids: number[] };
type Thread = { id: string; title: string; campaign_id: string | null; imported_id: string | null; project: string | null };
type Conversation = Thread & { messages: Message[]; suggestions: string[] };
type Prompt = { question: string; source_ids: number[]; include_history: boolean };
type Preview = { model: string; confirmation: string; messages: { role: string; content: string }[]; instructions: string };
type StreamEvent = { type: 'delta' | 'error'; value: string } | { type: 'completed'; value: Conversation };

function threadLink(id: string | null, campaign: string) {
  const query = new URLSearchParams();
  if (id) query.set('thread', id);
  if (campaign) query.set('campaign', campaign);
  return `/gpt${query.size ? `?${query}` : ''}`;
}

async function receive(response: Response, progress: (text: string) => void): Promise<Conversation> {
  if (!response.body) throw new Error('GPT 응답을 읽을 수 없습니다.');
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = '';
  let answer = '';
  try {
    for (;;) {
      const chunk = await reader.read();
      if (chunk.done) break;
      buffer += chunk.value;
      let end = buffer.indexOf('\n');
      while (end >= 0) {
        const event = JSON.parse(buffer.slice(0, end)) as StreamEvent;
        buffer = buffer.slice(end + 1);
        if (event.type === 'error') throw new Error(event.value);
        if (event.type === 'completed') return event.value;
        answer += event.value;
        progress(answer);
        end = buffer.indexOf('\n');
      }
    }
    throw new Error('답변이 완료되기 전에 연결이 끝났습니다. 작성한 질문을 다시 확인해 주세요.');
  } finally { void reader.cancel().catch(() => {}); }
}

export function GPTWorkspace({ request, csrf }: { request: RequestApi; csrf: string }) {
  const [threads, setThreads] = useState<Thread[]>([]);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [campaign, setCampaign] = useState(parameters.get('campaign') ?? '');
  const [id, setId] = useState(parameters.get('thread'));
  const [newConversation, setNewConversation] = useState(0);
  const [error, setError] = useState('');
  const [deleting, setDeleting] = useState(false);
  const confirm = useConfirmDialog();

  const refresh = () => request<Thread[]>(THREADS).then(setThreads);
  useEffect(() => {
    let alive = true;
    void Promise.all([request<Thread[]>(THREADS), request<Campaign[]>('/api/campaigns')]).then(([list, available]) => {
      if (!alive) return;
      setThreads(list);
      setCampaigns(available);
    }).catch(error => { if (alive) setError(errorMessage(error)); });
    return () => { alive = false; };
  }, [request]);

  function openThread(next: string | null) {
    setId(next);
    setError('');
    window.history.replaceState(null, '', threadLink(next, campaign));
  }

  const selected = threads.find(item => item.id === id);
  const targetCampaign = selected?.campaign_id ?? campaign;

  async function deleteThread() {
    if (!id) return;
    const accepted = await confirm({ title: '대화 삭제', confirmLabel: '삭제', tone: 'danger',
      message: '이 대화와 메시지를 PC에서 삭제할까요?' });
    if (!accepted) return;
    setDeleting(true);
    setError('');
    try {
      await request(`${THREADS}/${id}`, { method: 'DELETE' });
      openThread(null);
      await refresh();
    } catch (error) { setError(errorMessage(error)); }
    finally { setDeleting(false); }
  }

  return <>
    <div className="page-heading">
      <div className="page-title"><h1>GPT 작업실</h1><ScreenGuide guide={screenGuides.gpt} /></div>
      <a className="button ghost" href="https://chatgpt.com/" target="_blank" rel="noreferrer">ChatGPT 열기 ↗</a>
    </div>
    <AlertModal message={error} />
    <div className="chat-layout">
      <aside aria-label="대화 관리" className="form-stack">
        <label>캠페인<select value={campaign} onChange={event => {
          const value = event.target.value;
          setCampaign(value);
          if (!id) window.history.replaceState(null, '', threadLink(null, value));
        }}><option value="">전체 대화 / 캠페인 없이 작성</option>
          {campaigns.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select></label>
        <button type="button" onClick={() => {
          sessionStorage.removeItem(`gpt-question:${campaign}`);
          setNewConversation(value => value + 1);
          openThread(null);
          void refresh().catch(error => setError(errorMessage(error)));
        }}>새 대화</button>
        <div className="chat-thread-list" aria-label="저장한 대화">
          {threads.filter(item => !campaign || item.campaign_id === campaign || item.id === id).map(item =>
            <button type="button" className="ghost" aria-current={id === item.id ? 'true' : undefined} key={item.id}
              onClick={() => openThread(item.id)}>{item.title}</button>)}
        </div>
        {id && <button type="button" className="remove-button" title="대화 삭제" aria-label="대화 삭제"
          disabled={deleting} onClick={() => void deleteThread()}><TrashIcon /></button>}
        <ChatGPTImport request={request} campaignId={campaign} onImport={async result => { await refresh(); openThread(result); }} />
        {targetCampaign && <ChatGPTLinks campaignId={targetCampaign} request={request} key={targetCampaign} />}
      </aside>
      <ConversationPane key={id ?? `new-${campaign}-${newConversation}`} id={id} campaign={campaign} request={request} csrf={csrf}
        onChange={async result => { await refresh(); openThread(result); }} />
    </div>
  </>;
}

function ConversationPane({ id, campaign, request, csrf, onChange }: {
  id: string | null; campaign: string; request: RequestApi; csrf: string;
  onChange: (id: string) => Promise<void>;
}) {
  const [detail, setDetail] = useState<Conversation>();
  const key = `gpt-question:${id ?? campaign}`;
  const [question, setQuestion] = useState(() => sessionStorage.getItem(key) ?? '');
  const [sourceIds, setSourceIds] = useState<number[]>([]);
  const [history, setHistory] = useState(true);
  const [preview, setPreview] = useState<{ body: Prompt; result: Preview; thread: string }>();
  const [options, setOptions] = useState<GenerationOptions>();
  const [settings, setSettings] = useState<ExternalStatus>();
  const [pending, setPending] = useState(false);
  const [partial, setPartial] = useState('');
  const [error, setError] = useState('');
  const [draftMessage, setDraftMessage] = useState<Message>();
  const [temporaryId, setTemporaryId] = useState<string>();
  const active = useRef<AbortController | null>(null);
  const questionInput = useRef<HTMLTextAreaElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const campaignId = id ? detail?.campaign_id : campaign;
  const actualId = id ?? temporaryId;

  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [detail, partial]);

  useEffect(() => {
    let alive = true;
    if (id) void request<Conversation>(`${THREADS}/${encodeURIComponent(id)}`).then(value => {
      if (!alive) return;
      setDetail(value);
      setHistory(!value.imported_id);
    }).catch(error => { if (alive) setError(errorMessage(error)); });
    return () => { alive = false; active.current?.abort(); };
  }, [id, request]);

  const refreshOptions = () => {
    if (!campaignId) return;
    void request<GenerationOptions>(`${campaignApi(campaignId)}/generation/options`).then(setOptions).catch(error => setError(errorMessage(error)));
  };

  useEffect(() => {
    let alive = true;
    const read = () => {
      void request<ExternalStatus>('/api/gpt/settings').then(value => { if (alive) setSettings(value); })
        .catch(error => { if (alive) setError(errorMessage(error)); });
      if (campaignId) void request<GenerationOptions>(`${campaignApi(campaignId)}/generation/options`)
        .then(value => { if (alive) setOptions(value); }).catch(error => { if (alive) setError(errorMessage(error)); });
    };
    setOptions(undefined);
    read();
    window.addEventListener('focus', read);
    return () => { alive = false; window.removeEventListener('focus', read); };
  }, [campaignId, request]);

  function edit(value: string) {
    setQuestion(value);
    setPreview(undefined);
    if (value) sessionStorage.setItem(key, value);
    else sessionStorage.removeItem(key);
  }

  async function showPreview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError('');
    setPending(true);
    try {
      let thread = actualId;
      if (!thread) {
        const result = await request<{ id: string }>(THREADS, jsonRequest('POST', {
          title: question.trim().replace(/\s+/g, ' ').slice(0, 85), campaign_id: campaign || null,
        }));
        thread = result.id;
        setTemporaryId(thread);
        window.history.replaceState(null, '', threadLink(thread, campaign));
      }
      sessionStorage.setItem(`gpt-question:${thread}`, question);
      const body = { question, source_ids: sourceIds, include_history: history };
      const result = await request<Preview>(`${THREADS}/${thread}/preview`, jsonRequest('POST', body));
      setPreview({ body, result, thread });
    } catch (error) { setError(errorMessage(error)); }
    finally { setPending(false); }
  }

  async function send() {
    if (!preview || active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setPending(true);
    setPartial('');
    setError('');
    try {
      const response = await localResponse(csrf, `${THREADS}/${preview.thread}/send`, {
        ...jsonRequest('POST', { ...preview.body, confirmation: preview.result.confirmation }), signal: controller.signal,
      });
      const result = await receive(response, setPartial);
      setDetail(result);
      edit('');
      sessionStorage.removeItem(`gpt-question:${result.id}`);
      setSourceIds([]);
      if (!id) await onChange(result.id);
    } catch (error) {
      if (!controller.signal.aborted) setError(errorMessage(error));
    } finally {
      active.current = null;
      setPartial('');
      setPending(false);
      setPreview(undefined);
    }
  }

  const allowed = new Set(options?.external_source_ids);
  const choices = options?.sources.filter(item => allowed.has(item.revision_id)) ?? [];
  const restricted = options?.sources.filter(item => !allowed.has(item.revision_id)) ?? [];
  return <section className="task-panel form-stack" aria-label="GPT 대화">
    <h2>{detail?.title ?? '새 대화'}</h2>
    {detail?.project && <p className="subtle">가져온 프로젝트 · {detail.project}</p>}
    {detail?.campaign_id && <a href={campaignLink(detail.campaign_id)}>연결한 캠페인 열기</a>}
    {detail && !detail.campaign_id && campaign && <button type="button" className="ghost" disabled={pending} onClick={async () => {
      try {
        await request(`${THREADS}/${detail.id}/campaign`, jsonRequest('PUT', { campaign_id: campaign }));
        setDetail({ ...detail, campaign_id: campaign });
        setPreview(undefined);
        await onChange(detail.id);
      } catch (error) { setError(errorMessage(error)); }
    }}>선택한 캠페인에 연결</button>}
    {!settings?.available && settings && <p>대화하려면 <a href={GPT_SETTINGS}>설정에서 GPT를 연결하고 사용을 허용</a>해 주세요.</p>}
    {detail?.messages.length || active.current ? <div className="chat-messages" aria-label="대화 기록" ref={log} tabIndex={0}>
      {detail?.messages.map(message => <article key={message.id} className={`chat-message ${message.role}`}>
        <strong>{message.role === 'user' ? '나' : 'GPT'}</strong>
        <p className="preserve">{message.content}</p>
        {!!message.source_ids.length && <ul className="plain-list">
          {options?.sources.filter(item => message.source_ids.includes(item.revision_id)).map(item =>
            <li key={item.revision_id}><a href={evidenceLink(item)} target="_blank" rel="noreferrer">
              {item.filename} · {sourceLabel(item.locator)}</a></li>)}
        </ul>}
        {message.role === 'assistant' && detail.campaign_id && <button type="button" className="ghost"
          onClick={() => setDraftMessage(message)}>이 답변을 문구에 추가</button>}
      </article>)}
      {active.current && <><article className="chat-message user"><strong>나</strong><p className="preserve">{question}</p></article>
        <article className="chat-message assistant"><strong>GPT</strong><p className="preserve">{partial || '답변을 기다리는 중…'}</p></article></>}
    </div> : null}
    {draftMessage && detail?.campaign_id && <SaveAnswer key={draftMessage.id} threadId={detail.id} message={draftMessage}
      campaignId={detail.campaign_id} request={request} close={() => setDraftMessage(undefined)} />}
    {!!detail?.suggestions.length && <div className="form-stack"><strong>추천 후속 질문</strong>
      {detail.suggestions.map(text => <button type="button" className="ghost" key={text} disabled={pending}
        onClick={() => { edit(text); questionInput.current?.focus(); }}>{text}</button>)}
    </div>}
    <form className="form-stack" onSubmit={showPreview}>
      <label>GPT에게 질문<textarea ref={questionInput} value={question} required maxLength={5000} rows={4} disabled={pending}
        onChange={event => edit(event.target.value)} /></label>
      {!!detail?.messages.length && <label className="check"><input type="checkbox" checked={history} disabled={pending}
        onChange={event => { setHistory(event.target.checked); setPreview(undefined); }} /> 최근 대화 포함 (최대 8개 메시지)</label>}
      {campaignId && options && <details>
        <summary>교재 발췌 선택 ({sourceIds.length}개)</summary>
        {choices.length ? <div className="chat-preview">{choices.map(item => <label className="check" key={item.revision_id}>
          <input type="checkbox" disabled={pending || (!sourceIds.includes(item.revision_id) && sourceIds.length >= 10)}
            checked={sourceIds.includes(item.revision_id)} onChange={event => {
              setSourceIds(event.target.checked ? [...sourceIds, item.revision_id] : sourceIds.filter(key => key !== item.revision_id));
              setPreview(undefined);
            }} /> <span><a href={evidenceLink(item)} target="_blank" rel="noreferrer">{item.filename} · {sourceLabel(item.locator)}</a> · {item.text.slice(0, 190)}</span>
        </label>)}</div> : <p>선택할 수 있는 GPT 전송 허용 발췌가 없습니다.</p>}
        {restricted.length > 0 && <details><summary>발췌 전송 권한 확인</summary><div className="chat-preview">
          {restricted.map(item => <ExternalPermission request={request} campaignId={campaignId} kind="source" key={item.revision_id}
            revisionId={item.revision_id} label={`${item.filename} · ${item.text.slice(0, 120)}`} onChange={refreshOptions} />)}
        </div></details>}
        <a href={campaignLink(campaignId)}>교재 자료 및 원문 확인</a>
      </details>}
      <div className="actions">
        <button disabled={pending || !settings?.available || !question.trim() || (!!id && !detail)}>보낼 내용 미리보기</button>
        {active.current && <button type="button" className="ghost" onClick={() => active.current?.abort()}>답변 받기 중지</button>}
      </div>
    </form>
    {preview && <section className="external-preview form-stack" aria-label="GPT 전송 미리보기">
      <h3>GPT에 보내는 내용 · {preview.result.model}</h3>
      <div className="chat-preview">{preview.result.messages.map((message, index) => <p className="preserve" key={index}>
        {message.role === 'user' ? '질문' : '이전 답변'} · {message.content}</p>)}</div>
      <details><summary>GPT 작업 지시 보기</summary><p>{preview.result.instructions}</p></details>
      <div className="actions"><button type="button" disabled={pending} onClick={() => void send()}>동의하고 GPT에 전송</button>
        <button type="button" className="ghost" disabled={pending} onClick={() => setPreview(undefined)}>미리보기 닫기</button></div>
    </section>}
    <AlertModal message={error} />
  </section>;
}

function ChatGPTLinks({ campaignId, request }: { campaignId: string; request: RequestApi }) {
  const path = `${campaignApi(campaignId)}/gpt-links`;
  type Link = { id: number; url: string; title: string };
  const [links, setLinks] = useState<Link[]>([]);
  const [error, setError] = useState('');
  const refresh = () => request<Link[]>(path).then(setLinks);
  useEffect(() => { void refresh().catch(error => setError(errorMessage(error))); }, [path, request]);

  return <details className="task-panel"><summary>ChatGPT 프로젝트·대화 링크</summary>
    <ul className="plain-list">{links.map(link => <li className="actions" key={link.id}>
      <a href={link.url} target="_blank" rel="noreferrer">{link.title} ↗</a>
      <button type="button" className="remove-button" title="링크 삭제" aria-label={`${link.title} 링크 삭제`} onClick={async () => {
        try { await request(`${path}/${link.id}`, { method: 'DELETE' }); await refresh(); }
        catch (error) { setError(errorMessage(error)); }
      }}><TrashIcon /></button>
    </li>)}</ul>
    <form className="form-stack" onSubmit={async event => {
      event.preventDefault();
      const form = event.currentTarget;
      const data = new FormData(form);
      setError('');
      try { await request(path, jsonRequest('POST', Object.fromEntries(data))); form.reset(); await refresh(); }
      catch (error) { setError(errorMessage(error)); }
    }}>
      <label>이름<input name="title" maxLength={160} required /></label>
      <label>ChatGPT 주소<input name="url" type="url" maxLength={2000} required /></label>
      <button>링크 저장</button>
    </form>
    <AlertModal message={error} />
  </details>;
}

function SaveAnswer({ threadId, message, campaignId, request, close }: {
  threadId: string; message: Message; campaignId: string; request: RequestApi; close: () => void;
}) {
  const [content, setContent] = useState<ContentIndex>();
  const [draftId, setDraftId] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => { void request<ContentIndex>(`${campaignApi(campaignId)}/content`).then(setContent)
    .catch(error => setError(errorMessage(error))); }, [campaignId, request]);
  const selected = content?.drafts.find(draft => draft.id === draftId);
  const fields = selected && content?.templates[selected.channel].fields;
  const draftsLink = campaignLink(campaignId, new URLSearchParams({ tab: 'content' }));

  return <form className="form-stack external-preview" onSubmit={async event => {
    event.preventDefault();
    if (!selected) return;
    const data = new FormData(event.currentTarget);
    setError('');
    setBusy(true);
    try {
      await request(`${THREADS}/${threadId}/messages/${message.id}/draft`, jsonRequest('POST', {
        draft_id: selected.id, expected_revision_id: selected.current_revision_id, field: data.get('field'),
      }));
      window.location.href = campaignLink(campaignId, new URLSearchParams({ tab: 'content', draft: selected.id }));
    } catch (error) { setError(errorMessage(error)); }
    finally { setBusy(false); }
  }}>
    <h3>답변을 추가할 문구 선택</h3>
    {content?.drafts.length ? <label>캠페인 문구<select required value={draftId} onChange={event => setDraftId(event.target.value)}>
      <option value="">문구 선택</option>{content.drafts.map(draft => <option key={draft.id} value={draft.id}>
        {content.templates[draft.channel].name} · {Object.values(draft.fields).find(Boolean)?.slice(0, 50) || '작성 중'}
      </option>)}
    </select></label> : <p><a href={draftsLink}>캠페인에서 문구 만들기</a></p>}
    {fields && <label>답변을 덧붙일 항목<select name="field" required key={draftId}><option value="">항목 선택</option>
      {Object.entries(fields).filter(([key]) => key !== 'link').map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </select></label>}
    <div className="actions"><button disabled={!selected || busy}>답변 추가 후 편집</button>
      <button type="button" className="ghost" onClick={close} disabled={busy}>닫기</button></div>
    <AlertModal message={error} />
  </form>;
}
