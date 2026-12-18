import { useEffect, useState } from 'react';
import { errorMessage, type RequestApi } from './api';
import { AlertModal, useConfirmDialog } from './modal';

type TrashItem = { kind: 'campaign' | 'document' | 'draft'; id: string; title: string; campaign_title: string; deleted_at: string; quick: 0 | 1 };
const kinds = { campaign: '캠페인', document: '자료', draft: '문구' };
const kindLabel = (item: TrashItem) => item.kind === 'campaign' && item.quick ? '빠른 작업' : kinds[item.kind];

export function TrashIcon() {
  return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    <path d="M3 6h18M9 6V4h6v2M5 6l1 14h12l1-14M10 10v6M14 10v6" />
  </svg>;
}

export function RemoveButton({ request, url, label, title, description, onRemoved, onError }: {
  request: RequestApi; url: string; label: string; title: string; description?: string;
  onRemoved: () => void; onError: (message: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const confirm = useConfirmDialog();

  async function remove() {
    const accepted = await confirm({ title: '휴지통으로 이동', tone: 'danger', confirmLabel: '휴지통으로 이동',
      message: [`‘${title}’ 항목을 휴지통으로 이동할까요?`, description, '설정의 휴지통에서 복원할 수 있습니다.'].filter(Boolean).join('\n') });
    if (!accepted) return;
    setBusy(true);
    onError('');
    try {
      await request(url, { method: 'DELETE' });
      onRemoved();
    } catch (error) { onError(errorMessage(error)); }
    finally { setBusy(false); }
  }

  return <button type="button" className="remove-button" aria-label={`${label} · ${title}`} title={label} disabled={busy}
    onClick={() => void remove()}>
    <TrashIcon />
  </button>;
}

export function TrashPanel({ request }: { request: RequestApi }) {
  const [items, setItems] = useState<TrashItem[]>();
  const [busy, setBusy] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    void request<TrashItem[]>('/api/trash', { signal: controller.signal }).then(setItems).catch(failure => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, [request]);

  async function restore(item: TrashItem) {
    setBusy(item.id);
    setMessage('');
    setError('');
    try {
      await request(`/api/trash/${item.kind}/${encodeURIComponent(item.id)}/restore`, { method: 'POST' });
      setItems(await request<TrashItem[]>('/api/trash'));
      setMessage(`${kindLabel(item)} 복원을 완료했습니다.`);
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(''); }
  }

  return <section aria-labelledby="trash-title">
    <h2 id="trash-title">휴지통</h2>
    <AlertModal message={error} />
    {message && <p role="status">{message}</p>}
    {!items && !error && <p role="status">휴지통을 불러오는 중입니다.</p>}
    {items?.length === 0 && <p>휴지통이 비어 있습니다.</p>}
    {items && items.length > 0 && <ul className="plain-list">
      {items.map(item => <li key={`${item.kind}-${item.id}`} className="work-list-row removable-row list-row">
        <div className="removed-item">
          <strong>{item.title.slice(0, 120) || '제목 없는 문구'}</strong>
          <small>{kindLabel(item)}{item.kind !== 'campaign' && ` · ${item.campaign_title}`} · {new Date(item.deleted_at).toLocaleDateString()}</small>
        </div>
        <button type="button" disabled={Boolean(busy)} aria-label={`복원 · ${item.title || '제목 없는 문구'}`}
          onClick={() => void restore(item)}>복원</button>
      </li>)}
    </ul>}
  </section>;
}
