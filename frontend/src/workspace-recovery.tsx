import { useEffect, useState } from 'react';
import { AlertModal } from './modal';
import { errorMessage, type RequestApi } from './api';

type RecoveryStatus = {
  pending: boolean;
  lastRestore: { state: 'restored' | 'failed'; at: string } | null;
  schema: number;
  archiveLimit: number;
  databaseBytes: number;
  originalBytes: number;
  previousSnapshot: boolean;
  volume: string | null;
};

export function WorkspaceRecovery({ request, directory }: { request: RequestApi; directory?: string }) {
  const [status, setStatus] = useState<RecoveryStatus>();
  const [archive, setArchive] = useState<File>();
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    void request<RecoveryStatus>('/api/workspace/recovery', { signal: controller.signal })
      .then(setStatus).catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)); });
    return () => controller.abort();
  }, [request]);

  async function changeRestore(file?: File) {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      if (file) {
        const result = await request<{ originals: number }>('/api/workspace/restore', {
          method: 'PUT', body: file, headers: { 'Content-Type': 'application/zip' },
        });
        setMessage(`백업과 원본 파일 ${result.originals}개를 확인했습니다.`);
      } else {
        await request('/api/workspace/restore', { method: 'DELETE' });
        setMessage('복원 예약을 취소했습니다.');
      }
      setArchive(undefined);
      setAccepted(false);
      setStatus(await request<RecoveryStatus>('/api/workspace/recovery'));
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  const tooLarge = archive && status && archive.size > status.archiveLimit;
  return <div className="form-stack">
    <div><a className="button primary" href="/api/workspace/backup" download>작업 데이터 백업 내려받기</a></div>
    {status?.lastRestore && !status.pending && (status.lastRestore.state === 'failed'
      ? <AlertModal title="백업 복원 실패" message="복원을 적용하지 못했습니다. 기존 작업 데이터를 사용하고 있습니다." />
      : <p role="status">백업에서 작업 데이터를 복원했습니다.</p>)}
    {status?.pending ? <div>
      <p role="status">복원 대기 중입니다. 앱을 종료하고 다시 실행하면 백업의 작업 데이터로 바뀝니다.</p>
      <button disabled={busy} onClick={() => void changeRestore()}>복원 예약 취소</button>
    </div> : status && <details>
      <summary>백업 파일로 복원</summary>
      <p>재시작하면 이 작업 공간을 백업에 들어 있는 작업 데이터로 교체합니다. 현재 작업이 필요하면 먼저 백업을 내려받으세요.</p>
      <label>복원할 ZIP 파일
        <input type="file" accept=".zip,application/zip" disabled={busy} onChange={event => {
          setArchive(event.target.files?.[0]);
          setAccepted(false);
          setError('');
        }} />
      </label>
      {archive && <label className="check">
        <input type="checkbox" checked={accepted} disabled={busy} onChange={event => setAccepted(event.target.checked)} />
        재시작할 때 작업 데이터를 교체하는 데 동의합니다.
      </label>}
      {tooLarge && <AlertModal title="백업 파일 크기 초과" message="백업 파일은 최대 8GB입니다. 다른 ZIP 파일을 선택해 주세요." />}
      <button type="button" disabled={!archive || !accepted || busy || Boolean(tooLarge)}
        onClick={() => archive && void changeRestore(archive)}>백업 확인하고 복원 예약</button>
    </details>}
    {status && <details className="setting-details">
      <summary>저장 정보</summary>
      {directory && <p><code>{directory}</code></p>}
      <p className="subtle">데이터베이스 {Math.ceil(status.databaseBytes / 1024).toLocaleString('ko-KR')} KB · 원본 {Math.ceil(status.originalBytes / 1024).toLocaleString('ko-KR')} KB
        {' · '}스키마 {status.schema}{status.volume && ` · Docker 볼륨 ${status.volume}`}{status.previousSnapshot && ' · 이전 DB 스냅샷 보관 중'}</p>
    </details>}
    {busy && <p role="status">백업을 처리하고 있습니다.</p>}
    {message && <p role="status">{message}</p>}
    <AlertModal message={error} />
  </div>;
}
