import type { Summary } from './ads-types';

export const ratioNames = { ctr: 'CTR', cpc: 'CPC', conversion_rate: '전환율', roas: 'ROAS' } as const;
export const statusNames = { ok: '', pending: '집계 기준 선택 필요', partial: '기간 경계 걸침', empty: '데이터 없음' } as const;

export function amount(value: number | null, suffix = '') {
  return value === null ? '누락' : `${value.toLocaleString('ko-KR')}${suffix}`;
}

export function ratioText(summary: Summary, key: keyof typeof ratioNames, currency: string) {
  const value = summary.ratios[key];
  if (value === null) return { text: '계산 불가', why: summary.reasons[key] ?? '' };
  return { text: key === 'cpc' ? `${Number(value).toLocaleString('ko-KR')} ${currency}` : `${value}%`, why: '' };
}

export function SummaryCells({ summary, currency }: { summary: Summary; currency: string }) {
  const { totals } = summary;
  return <>
    <td>{amount(totals.impressions)}</td><td>{amount(totals.clicks)}</td><td>{amount(totals.cost, ` ${currency}`)}</td>
    <td>{amount(totals.conversions)}</td><td>{amount(totals.revenue, ` ${currency}`)}</td>
    {(Object.keys(ratioNames) as (keyof typeof ratioNames)[]).map(key => {
      const { text, why } = ratioText(summary, key, currency);
      return <td key={key} title={why || undefined} className={why ? 'subtle' : undefined}>{text}</td>;
    })}
  </>;
}

export const metricHeaders = ['노출', '클릭', '광고비', '전환', '매출', 'CTR', 'CPC', '전환율', 'ROAS'];

export function MetricsHead() {
  return <>{metricHeaders.map(name => <th key={name} scope="col">{name}</th>)}</>;
}

export function unavailableReasons(summary: Summary) {
  return Object.entries(summary.reasons).map(([key, why]) => `${ratioNames[key as keyof typeof ratioNames]}: ${why}`);
}
