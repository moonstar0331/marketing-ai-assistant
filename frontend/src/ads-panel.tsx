import { useCallback, useEffect, useState } from 'react';
import { AlertModal } from './modal';
import { campaignApi, errorMessage, type RequestApi } from './api';
import { AdAnalysis } from './ads-analysis';
import { AdImport } from './ads-import';
import { AdOverlaps } from './ads-overlaps';
import { ViewSwitch } from './view-switch';
import type { ImportRecord, Overlap } from './ads-types';

const adViews = [
  { key: 'results', label: '성과 보기' }, { key: 'import', label: '파일 가져오기' }, { key: 'history', label: '가져오기 기록' },
] as const;
type AdView = typeof adViews[number]['key'];

export function AdsPanel({ campaignId, request }: { campaignId: string; request: RequestApi }) {
  const [samples, setSamples] = useState<{ name: string; label: string }[]>([]);
  const [overlaps, setOverlaps] = useState<Overlap[]>([]);
  const [imports, setImports] = useState<ImportRecord[]>([]);
  const [version, setVersion] = useState(0);
  const [error, setError] = useState('');
  const [selection, setSelection] = useState<AdView>();
  const [loading, setLoading] = useState(true);
  const path = `${campaignApi(campaignId)}/ads`;

  useEffect(() => {
    void request<{ name: string; label: string }[]>(`${path}/samples`).then(setSamples).catch(failure => setError(errorMessage(failure)));
  }, [path, request]);
  useEffect(() => {
    void Promise.all([request<Overlap[]>(`${path}/overlaps`), request<ImportRecord[]>(`${path}/imports`)])
      .then(([found, history]) => { setOverlaps(found); setImports(history); })
      .catch(failure => setError(errorMessage(failure)))
      .finally(() => setLoading(false));
  }, [path, request, version]);

  const view = selection ?? (imports.length ? 'results' : 'import');
  const changed = useCallback(() => setVersion(value => value + 1), []);
  const unresolved = overlaps.some(item => item.state !== 'resolved');
  if (loading) return <p role="status">광고 성과를 불러오는 중입니다.</p>;
  return <>
    <ViewSwitch label="광고 성과 메뉴" views={adViews} current={view} onChange={setSelection} />
    <AlertModal message={error} />
    <div className="task-panel" hidden={view !== 'import'}>
      <AdImport campaignId={campaignId} request={request} samples={samples} onImported={() => {
        setSelection('import');
        changed();
      }} onViewResults={() => setSelection('results')} />
    </div>
    <div className="task-panel" hidden={view !== 'results'}>
      {unresolved && <AdOverlaps campaignId={campaignId} request={request} overlaps={overlaps} onChanged={changed} />}
      <AdAnalysis campaignId={campaignId} request={request} refresh={version} />
      {!unresolved && overlaps.length > 0 && <details className="context-disclosure">
        <summary>겹치는 기간과 집계 기준</summary>
        <AdOverlaps campaignId={campaignId} request={request} overlaps={overlaps} onChanged={changed} />
      </details>}
    </div>
    <section aria-labelledby="ad-history-title" className="task-panel" hidden={view !== 'history'}>
      <h2 id="ad-history-title">가져온 파일 기록</h2>
      {imports.length === 0 ? <p className="subtle">아직 확정한 가져오기가 없습니다.</p> : <ul className="plain-list">
        {imports.map(item => <li key={item.id} className="list-row">
          {item.filename}{item.sheet && ` · ${item.sheet}`}
          <small>{item.created_at.slice(0, 16).replace('T', ' ')} · 해시 {item.file_sha.slice(0, 12)} · {item.profile.grain === 'daily' ? '일별' : '기간 집계'} · {item.profile.currency || '통화 열'}
            · 추가 {item.added} · 수정 {item.updated} · 중복 {item.duplicates} · 충돌 {item.conflicts} · 오류 {item.errors}</small>
        </li>)}
      </ul>}
    </section>
  </>;
}
