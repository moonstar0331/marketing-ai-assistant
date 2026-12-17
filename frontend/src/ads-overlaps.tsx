import { useState } from 'react';
import { AlertModal } from './modal';
import { campaignApi, errorMessage, jsonRequest, type RequestApi } from './api';
import type { Overlap } from './ads-types';
import { SummaryCells, MetricsHead } from './ads-metrics';

const grainNames = { daily: '일별 행', period: '기간 집계 행' } as const;
const states = { choose: '집계 기준 선택 필요 — 합산 보류 중', blocked: '선택한 기준에서도 같은 단위의 기간이 겹쳐 합산 보류 중', resolved: '선택 완료' } as const;

export function AdOverlaps({ campaignId, request, overlaps, onChanged }: {
  campaignId: string; request: RequestApi; overlaps: Overlap[]; onChanged: () => void;
}) {
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [picks, setPicks] = useState<Record<string, number[]>>({});

  async function choose(key: string, basis: string, keep?: number[]) {
    setBusy(true);
    setError('');
    try {
      await request(`${campaignApi(campaignId)}/ads/overlaps`, jsonRequest('POST', { key, basis, keep: keep ?? null }));
      onChanged();
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  if (overlaps.length === 0) return null;
  return (
    <section aria-labelledby="ad-overlap-title" className="spaced-section">
      <h2 id="ad-overlap-title">겹치는 범위 {overlaps.filter(item => item.state !== 'resolved').length > 0 && `· 선택 필요 ${overlaps.filter(item => item.state !== 'resolved').length}곳`}</h2>
      <p className="subtle">일별 행과 기간 집계가 같은 날짜를 포함하면 이중 합산을 막기 위해 자동으로 합산하지 않습니다. 사용할 집계 기준을 선택해 주세요.</p>
      <AlertModal message={error} />
      {overlaps.map(item => <div key={item.key} className="fact-row">
        <h3>{item.creative} · {item.start} ~ {item.end}</h3>
        <p className="subtle">{item.channel || '채널 미지정'}{item.account && ` · 계정 ${item.account}`} · {item.currency} · 전환 정의 {item.conversion_definition || '미지정'}</p>
        <p role="status" className={item.state === 'resolved' ? undefined : 'error-text'}>
          {states[item.state]}{item.basis && item.state === 'resolved' && ` — ${grainNames[item.basis]}만 사용`}
        </p>
        <div className="block-list"><table>
          <thead><tr>{item.needs_rows.length > 0 && <th scope="col">합산할 행</th>}<th scope="col">단위</th><th scope="col">기간</th><th scope="col">출처 파일 · 행</th><th scope="col">노출</th><th scope="col">클릭</th><th scope="col">광고비</th><th scope="col">전환</th><th scope="col">매출</th></tr></thead>
          <tbody>{item.rows.map(row => <tr key={row.id} className={item.basis && !item.kept.includes(row.id) ? 'subtle' : undefined}>
            {item.needs_rows.length > 0 && <td>{item.needs_rows.includes(row.grain) &&
              <input type="checkbox" aria-label={`${row.source_row}행 합산에 사용`} checked={(picks[item.key] ?? item.kept).includes(row.id)}
                onChange={event => setPicks(current => {
                  const chosen = current[item.key] ?? item.kept;
                  return { ...current, [item.key]: event.target.checked ? [...chosen, row.id] : chosen.filter(id => id !== row.id) };
                })} />}</td>}
            <td>{grainNames[row.grain]}</td><td>{row.start === row.end ? row.start : `${row.start} ~ ${row.end}`}</td>
            <td>{row.filename} · {row.source_row}행</td><td>{row.impressions ?? '누락'}</td><td>{row.clicks ?? '누락'}</td>
            <td>{row.cost ?? '누락'}</td><td>{row.conversions ?? '누락'}</td><td>{row.revenue ?? '누락'}</td>
          </tr>)}</tbody>
        </table></div>
        <div className="actions overlap-options">
          {item.options.map(basis => <div key={basis}>
            <div className="table-wrap" tabIndex={0} role="region" aria-label={`${grainNames[basis]} 합계`}>
              <table><thead><tr><th scope="col">{grainNames[basis]} 합계</th><MetricsHead /></tr></thead>
                <tbody><tr><th scope="row">{item.totals[basis]?.rows}행</th>{item.totals[basis] && <SummaryCells summary={item.totals[basis]} currency={item.currency} />}</tr></tbody></table>
            </div>
            {item.needs_rows.includes(basis) && <p className="subtle">{grainNames[basis]}끼리도 기간이 겹칩니다. 위 표에서 서로 겹치지 않는 행을 골라 주세요.</p>}
            <button disabled={busy} aria-pressed={item.basis === basis} onClick={() => void choose(item.key, basis,
              item.needs_rows.includes(basis) ? (picks[item.key] ?? item.kept).filter(id => item.rows.some(row => row.id === id && row.grain === basis)) : undefined)}>
              {grainNames[basis]} 기준으로 집계{item.basis === basis ? ' (선택됨)' : ''}
            </button>
          </div>)}
        </div>
      </div>)}
    </section>
  );
}
