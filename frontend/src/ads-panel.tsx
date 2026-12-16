import { useCallback, useEffect, useState } from 'react';
import { campaignApi, errorMessage, type RequestApi } from './api';
import { AdAnalysis } from './ads-analysis';
import { AdImport } from './ads-import';
import { AdOverlaps } from './ads-overlaps';
import type { ImportRecord, Overlap } from './ads-types';

export function AdsPanel({ campaignId, request }: { campaignId: string; request: RequestApi }) {
  const [samples, setSamples] = useState<{ name: string; label: string }[]>([]);
  const [overlaps, setOverlaps] = useState<Overlap[]>([]);
  const [imports, setImports] = useState<ImportRecord[]>([]);
  const [version, setVersion] = useState(0);
  const [error, setError] = useState('');
  const path = `${campaignApi(campaignId)}/ads`;

  useEffect(() => {
    void request<{ name: string; label: string }[]>(`${path}/samples`).then(setSamples).catch(failure => setError(errorMessage(failure)));
  }, [path, request]);
  useEffect(() => {
    void Promise.all([request<Overlap[]>(`${path}/overlaps`), request<ImportRecord[]>(`${path}/imports`)])
      .then(([found, history]) => { setOverlaps(found); setImports(history); })
      .catch(failure => setError(errorMessage(failure)));
  }, [path, request, version]);

  const changed = useCallback(() => setVersion(value => value + 1), []);
  return <>
    <AdImport campaignId={campaignId} request={request} samples={samples} onImported={changed} />
    <AdOverlaps campaignId={campaignId} request={request} overlaps={overlaps} onChanged={changed} />
    <AdAnalysis campaignId={campaignId} request={request} refresh={version} />
    <section aria-labelledby="ad-history-title" className="spaced-section">
      <h2 id="ad-history-title">가져온 파일 기록</h2>
      {imports.length === 0 ? <p className="subtle">아직 확정한 가져오기가 없습니다.</p> : <ul className="plain-list">
        {imports.map(item => <li key={item.id} className="list-row">
          {item.filename}{item.sheet && ` · ${item.sheet}`}
          <small>{item.created_at.slice(0, 16).replace('T', ' ')} · 해시 {item.file_sha.slice(0, 12)} · {item.profile.grain === 'daily' ? '일별' : '기간 집계'} · {item.profile.currency || '통화 열'}
            · 추가 {item.added} · 수정 {item.updated} · 중복 {item.duplicates} · 충돌 {item.conflicts} · 오류 {item.errors}</small>
        </li>)}
      </ul>}
      {error && <p role="alert" className="error-text">{error}</p>}
    </section>
  </>;
}
