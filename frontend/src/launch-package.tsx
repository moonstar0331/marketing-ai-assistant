import { useEffect, useState, type FormEvent } from 'react';
import { campaignApi, campaignLink, errorMessage, jsonRequest, type Campaign, type RequestApi } from './api';
import type { Fact, GenerationRun } from './editorial-types';
import { AlertModal } from './modal';

export type LaunchChoice = { id: string; variant_index?: number; revision_id?: number };
export type LaunchSelection = LaunchChoice & { label: string; channel: string; copy?: string; requestDetails?: Record<string, string> };
type LaunchDefaults = { department: string; contact: string };

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function LaunchExport({ path, handoffEndpoint, request, selections, includesRequest, onRemove }: {
  path: string; handoffEndpoint?: string; request: RequestApi; selections: LaunchSelection[]; includesRequest: boolean;
  onRemove: (id: string) => void;
}) {
  const [defaults, setDefaults] = useState<LaunchDefaults>();
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [reviewed, setReviewed] = useState(false);
  const selectionKey = selections.map(item => `${item.id}/${item.variant_index ?? ''}/${item.revision_id ?? ''}`).join(',');
  const editedRequest = selections.find(item => item.channel === 'press_request' && item.requestDetails);
  const edited = editedRequest?.requestDetails;
  const requestDetails = { department: edited?.department || defaults?.department, contact: edited?.contact || defaults?.contact };
  useEffect(() => { setReviewed(false); }, [selectionKey]);
  useEffect(() => {
    const controller = new AbortController();
    void request<LaunchDefaults>('/api/launch/defaults', { signal: controller.signal }).then(setDefaults)
      .catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)); });
    return () => controller.abort();
  }, [request]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    const action = (event.nativeEvent as SubmitEvent).submitter?.getAttribute('value');
    setError('');
    setStatus('');
    setBusy(true);
    try {
      if (action === 'defaults') {
        setDefaults(await request<LaunchDefaults>('/api/launch/defaults', jsonRequest('PUT', {
          department: values.department, contact: values.contact,
        })));
        setStatus('다음 출간 홍보 작업에 사용할 기본값을 저장했습니다.');
      } else {
        const choices = selections.map(({ id, variant_index, revision_id }) => ({ id, variant_index, revision_id }));
        const handoff = action === 'handoff';
        const zip = await request<Blob>(handoffEndpoint ?? `${path}/launch/export`, jsonRequest('POST', handoffEndpoint
          ? { choices, details: values, review_confirmed: reviewed } : { choices, details: values, handoff }));
        downloadBlob(zip, handoffEndpoint || handoff ? '출간 홍보 검토 전달.zip' : '출간 홍보 묶음.zip');
      }
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  return <section className="spaced-section task-panel" aria-labelledby="launch-export-title">
    <h2 id="launch-export-title">검토한 결과 내려받기</h2>
    {selections.length ? <ul className="plain-list">
      {selections.map(item => <li className="launch-selected" key={item.id}>
        <span>{item.label}{item.revision_id && ' · 검토 완료 편집본'}{item.copy && ` · ${item.copy}`}</span>
        <button type="button" className="link-button" onClick={() => onRemove(item.id)} aria-label={`${item.label} 다운로드 선택 해제`}>선택 해제</button>
      </li>)}
    </ul> : <p>제안 내용을 확인한 뒤 내려받을 요청서나 문구를 선택하세요.</p>}
    <form className="form-stack" onSubmit={event => void submit(event)}>
      {includesRequest && (defaults ? <fieldset className="launch-details" key={editedRequest?.revision_id ?? 'defaults'}>
        <legend>보도자료 요청서에 넣을 정보</legend>
        <p className="subtle">입력한 정보는 요청서 Word에 들어갑니다. 빈 필수 항목은 Word에 ‘확인 필요’로 표시됩니다.</p>
        <label>요청 부서<input name="department" maxLength={160} defaultValue={requestDetails?.department} placeholder="확인 필요" /></label>
        <label>담당자<input name="contact" maxLength={160} defaultValue={requestDetails?.contact} placeholder="확인 필요" /></label>
        <label>보도 희망일 및 당부사항<textarea name="press_schedule" maxLength={500} rows={2} defaultValue={editedRequest?.requestDetails?.press_schedule} placeholder="확인 필요" /></label>
        <label>첨부 이미지·파일명<textarea name="attachments" maxLength={500} rows={2} defaultValue={editedRequest?.requestDetails?.attachments} placeholder="확인 필요 · 예시 표지.jpg" /></label>
        <label>이미지 전달 메모 (선택)<input name="asset_note" maxLength={500} defaultValue={editedRequest?.requestDetails?.asset_note} /></label>
      </fieldset> : <p role="status">요청서 기본값을 불러오는 중입니다.</p>)}
      {handoffEndpoint && !!selections.length && <label className="check">
        <input type="checkbox" checked={reviewed} onChange={event => setReviewed(event.target.checked)} />
        선택한 결과와 남은 확인 사항을 검토했습니다.
      </label>}
      <div className="actions">
        <button type="submit" className="primary" disabled={busy || !selections.length || (includesRequest && !defaults) || (Boolean(handoffEndpoint) && !reviewed)}>
          {handoffEndpoint ? '검토 전달 ZIP 내려받기' : selections.length ? `선택한 결과 ${selections.length}종 ZIP 내려받기` : '선택한 결과 ZIP 내려받기'}
        </button>
        {!handoffEndpoint && selections.some(item => item.channel === 'press_request') && <button type="submit" value="handoff" disabled={busy || !defaults}>
          검토 전달 목록과 함께 내려받기
        </button>}
        {includesRequest && defaults && !editedRequest && <button type="submit" value="defaults" className="ghost" disabled={busy}>
          부서와 담당자를 기본값으로 저장
        </button>}
      </div>
      {status && <p role="status">{status}</p>}
    </form>
    <AlertModal message={error} />
  </section>;
}

export function packageResult(run: GenerationRun | null, facts: Fact[]) {
  if (!run?.result || !run.context.launch_package) return false;
  const ids = facts.flatMap(fact => fact.confirmed ? [fact.confirmed.id] : []);
  return ids.length === run.context.facts.length && run.context.facts.every(fact => ids.includes(fact.id));
}

export function PromoteQuick({ work, request }: { work: Campaign; request: RequestApi }) {
  const [facts, setFacts] = useState<Fact[]>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    void request<Fact[]>(`${campaignApi(work.id)}/facts`, { signal: controller.signal }).then(setFacts)
      .catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)); });
    return () => controller.abort();
  }, [request, work.id]);
  const confirmed = (field: string) => facts?.find(item => item.field === field)?.confirmed?.value ?? '';

  async function promote(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError('');
    const values = Object.fromEntries(new FormData(event.currentTarget));
    try {
      const campaign = await request<Campaign>(`/api/quick/${encodeURIComponent(work.id)}/promote`, jsonRequest('POST', {
        ...values, release_date: values.release_date || null,
      }));
      window.location.assign(campaignLink(campaign.id, new URLSearchParams({ tab: 'proposals' })));
    } catch (failure) { setError(errorMessage(failure)); setBusy(false); }
  }

  const release = confirmed('release').match(/^(\d{4})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})(?:\s*[일.])?$/);
  return <details className="spaced-section">
    <summary>이 작업을 캠페인으로 이어서 관리</summary>
    <p>참고자료, 확인한 사실과 AI 제안을 캠페인에서 이어서 볼 수 있습니다.</p>
    {facts && <form className="form-stack" onSubmit={event => void promote(event)}>
      <label>캠페인 이름<input name="title" maxLength={160} required defaultValue={confirmed('book_title').slice(0, 160) || work.title} /></label>
      <label>교재명<input name="book_title" maxLength={160} required defaultValue={confirmed('book_title').slice(0, 160)} /></label>
      <label>판본<input name="edition" maxLength={160} required defaultValue={confirmed('edition').slice(0, 160)} /></label>
      <label>출간일 (선택)<input type="date" name="release_date" defaultValue={release?.slice(1).map(part => part.padStart(2, '0')).join('-')} /></label>
      <button type="submit" disabled={busy}>캠페인으로 전환</button>
    </form>}
    <AlertModal message={error} />
  </details>;
}
