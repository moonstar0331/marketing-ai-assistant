import { useMemo, useState } from 'react';
import { AlertModal } from './modal';
import { errorMessage, jsonRequest, type RequestApi } from './api';

type ImportedMessage = { role: 'user' | 'assistant'; content: string };
type ImportedThread = { imported_id: string; title: string; project: string | null; created_at: string | null; messages: ImportedMessage[] };

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

function string(value: unknown) {
  return typeof value === 'string' ? value : '';
}

function timestamp(value: unknown) {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0;
}

function parseConversation(raw: unknown): ImportedThread | null {
  const thread = record(raw);
  const imported_id = string(thread.id || thread.conversation_id).trim();
  if (!imported_id || imported_id.length > 160) return null;
  const mapping = record(thread.mapping);
  let nodeId = string(thread.current_node);
  if (!Object.hasOwn(mapping, nodeId)) {
    const leaves = Object.entries(mapping).filter(([, value]) => {
      const children = record(value).children;
      return !Array.isArray(children) || !children.length;
    });
    leaves.sort((a, b) => timestamp(record(record(b[1]).message).create_time) - timestamp(record(record(a[1]).message).create_time));
    nodeId = leaves[0]?.[0] ?? '';
  }
  const messages: ImportedMessage[] = [];
  const visited = new Set<string>();
  while (nodeId && Object.hasOwn(mapping, nodeId) && !visited.has(nodeId)) {
    visited.add(nodeId);
    const node = record(mapping[nodeId]);
    const message = record(node.message);
    const role = record(message.author).role;
    const parts = record(message.content).parts;
    if ((role === 'user' || role === 'assistant') && Array.isArray(parts)
        && !record(message.metadata).is_visually_hidden_from_conversation
        && (!message.recipient || message.recipient === 'all')) {
      const content = parts.filter((part): part is string => typeof part === 'string').join('\n').trim();
      if (content) messages.push({ role, content });
    }
    nodeId = string(node.parent);
  }
  if (!messages.length) return null;
  const created = new Date(timestamp(thread.create_time) * 1000);
  const project = string(thread.project_name || record(thread.project).name || thread.project_id)
    || (string(thread.gizmo_id).startsWith('g-p-') ? string(thread.gizmo_id) : '');
  return { imported_id, title: string(thread.title).trim().slice(0, 160) || '제목 없는 대화',
    project: project.trim().slice(0, 160) || null,
    created_at: Number.isNaN(created.getTime()) || !created.getTime() ? null : created.toISOString(),
    messages: messages.reverse() };
}

export function ChatGPTImport({ request, campaignId, onImport }: {
  request: RequestApi; campaignId: string; onImport: (id: string) => Promise<void>;
}) {
  const [items, setItems] = useState<ImportedThread[]>([]);
  const [selected, setSelected] = useState('');
  const [search, setSearch] = useState('');
  const [project, setProject] = useState('');
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [limit, setLimit] = useState(40);
  const projects = useMemo(() => [...new Set(items.flatMap(item => item.project ? [item.project] : []))].sort(), [items]);
  const found = useMemo(() => {
    const query = search.trim().toLowerCase();
    return items.filter(item => (!project || item.project === project) && (!query
      || `${item.title} ${item.created_at ?? ''}`.toLowerCase().includes(query)
      || item.messages.some(message => message.content.toLowerCase().includes(query))));
  }, [items, project, search]);
  const preview = found.find(item => item.imported_id === selected);

  async function read(files: File[]) {
    setBusy(true);
    setStatus('');
    setError('');
    const entries = new Map<string, ImportedThread>();
    const failed: string[] = [];
    try {
      for (const file of files) {
        try {
          if (file.size > 64 * 1024 * 1024) throw new Error();
          const raw: unknown = JSON.parse((await file.text()).replace(/^\uFEFF/, ''));
          const conversations = Array.isArray(raw) ? raw : record(raw).conversations;
          if (!Array.isArray(conversations)) throw new Error();
          for (const item of conversations) {
            const parsed = parseConversation(item);
            if (parsed) entries.set(parsed.imported_id, parsed);
          }
        } catch { failed.push(file.name); }
      }
      setItems(current => [...new Map([...current.map(item => [item.imported_id, item] as const), ...entries]).values()]
        .sort((a, b) => (b.created_at ?? '').localeCompare(a.created_at ?? '')));
      if (failed.length) setError(`읽을 수 없는 파일 ${failed.length}개 · ${failed.join(', ')}. 파일당 64MiB 이하의 대화 JSON을 골라 주세요.`);
      if (!entries.size && !failed.length) setStatus('읽을 수 있는 텍스트 대화가 없습니다.');
    } finally { setBusy(false); }
  }

  async function save() {
    if (!preview) return;
    setBusy(true);
    setError('');
    setStatus('');
    try {
      const data = { ...preview, campaign_id: campaignId || null };
      if (data.messages.length > 1500 || data.messages.some(message => message.content.length > 100000)
          || new TextEncoder().encode(JSON.stringify(data)).length > 4 * 1024 * 1024) {
        throw new Error('이 대화가 가져오기 한도를 넘었습니다. 필요한 발췌를 선택해 새 대화에 붙여넣어 주세요.');
      }
      const result = await request<{ id: string; created: boolean }>('/api/gpt/import', jsonRequest('POST', data));
      await onImport(result.id);
      setStatus(result.created ? '선택한 대화를 가져왔습니다.' : '이미 가져온 대화를 열었습니다.');
    } catch (error) { setError(errorMessage(error)); }
    finally { setBusy(false); }
  }

  return <details className="task-panel">
    <summary>ChatGPT 대화 가져오기</summary>
    <p>ChatGPT 데이터 내보내기 ZIP을 풀고 대화 JSON을 선택하세요. 선택한 대화의 텍스트만 PC 작업실에 저장합니다.</p>
    <label>대화 JSON 파일<input type="file" accept=".json,application/json" multiple disabled={busy}
      onChange={event => { void read(Array.from(event.target.files ?? [])); event.target.value = ''; }} /></label>
    {items.length > 0 && <div className="form-stack">
      <label>대화 검색<input value={search} placeholder="제목, 날짜, 대화 내용"
        onChange={event => { setSearch(event.target.value); setLimit(40); }} /></label>
      {projects.length > 0 && <label>프로젝트<select value={project}
        onChange={event => { setProject(event.target.value); setLimit(40); }}>
        <option value="">전체</option>{projects.map(name => <option key={name}>{name}</option>)}
      </select></label>}
      {found.length ? <label>가져올 대화 ({found.length}개)<select value={preview?.imported_id ?? ''} onChange={event => setSelected(event.target.value)}>
        <option value="">대화 선택</option>{found.slice(0, Math.max(limit, found.findIndex(item => item.imported_id === selected) + 1)).map(item =>
          <option value={item.imported_id} key={item.imported_id}>{item.title}{item.created_at && ` · ${item.created_at.slice(0, 10)}`}</option>)}
      </select></label> : <p>검색 결과가 없습니다.</p>}
      {found.length > limit && <button type="button" className="ghost" onClick={() => setLimit(limit + 40)}>목록 더 보기</button>}
      {preview && <>
        <div className="chat-preview"><strong>{preview.title} · {preview.messages.length}개 메시지</strong>
          {preview.messages.map((message, index) => <p className="preserve" key={index}>{message.role === 'user' ? '사용자' : 'GPT'} · {message.content}</p>)}
        </div>
        <button type="button" disabled={busy} onClick={() => void save()}>선택한 대화 가져오기</button>
      </>}
    </div>}
    {busy && <p role="status">대화를 처리하고 있습니다.</p>}
    {status && <p role="status">{status}</p>}
    <AlertModal message={error} />
  </details>;
}
