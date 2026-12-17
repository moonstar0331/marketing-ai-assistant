import { useEffect, useState } from 'react';
import { AlertModal } from './modal';
import { campaignApi, errorMessage, jsonRequest, type RequestApi } from './api';

type Permission = { allowed: boolean; available?: boolean; sha?: string; text?: string };

export function ExternalPermission({ campaignId, request, kind, revisionId, label, onChange }: {
  campaignId: string; request: RequestApi; kind: 'source' | 'draft' | 'memo'; revisionId?: number; label: string; onChange?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [permission, setPermission] = useState<Permission>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const path = `${campaignApi(campaignId)}/gpt/${kind}${revisionId ? `/${revisionId}` : ''}`;

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    void request<Permission>(path, { signal: controller.signal })
      .then(setPermission).catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)); });
    return () => controller.abort();
  }, [open, path, request]);

  async function change(allowed: boolean) {
    setBusy(true);
    setError('');
    try {
      setPermission(await request<Permission>(path, jsonRequest('PUT', { allowed, sha: permission?.sha })));
      onChange?.();
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return <details className="spaced" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>{label} GPT 전송 권한</summary>
    {permission?.text && <p className="preserve">{permission.text}</p>}
    {permission && permission.available !== false && <>
      <p className="subtle" role="status">{permission.allowed ? '이 저장본의 GPT 전송을 허용했습니다.' : '이 저장본은 전송 제한 상태입니다.'}</p>
      <button type="button" disabled={busy} onClick={() => void change(!permission.allowed)}>
        {permission.allowed ? '전송 허용 취소' : '이 저장본의 GPT 전송 허용'}
      </button>
    </>}
    {permission?.available === false && <p className="subtle">메모를 먼저 저장해 주세요.</p>}
    <AlertModal message={error} />
  </details>;
}
