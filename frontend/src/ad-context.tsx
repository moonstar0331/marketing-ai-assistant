import { campaignLink } from './api';
import { MetricsHead, statusNames, SummaryCells, unavailableReasons } from './ads-metrics';
import type { AdContext } from './ads-types';

export function AdContextCard({ campaignId, context }: { campaignId: string; context: AdContext }) {
  const { snapshot } = context;
  const range = (value: { start: string | null; end: string | null }) => `${value.start} ~ ${value.end}`;
  return (
    <section aria-labelledby="ad-context-title" className="spaced-section">
      <h3 id="ad-context-title">광고 성과 분석에서 시작한 작업 · {context.label}</h3>
      <p>기준 기간 {range(context.current)} · 비교 기간 {range(context.previous)} · {snapshot.currency} · 전환 정의 {snapshot.conversion_definition || '미지정'}</p>
      {context.source_changed && <p role="status" className="error-text">이 분석 이후 원천 행이 수정되었습니다. 아래 수치는 분석 당시 값입니다. 광고 성과 탭에서 현재 값을 확인해 주세요.</p>}
      <div className="block-list"><table>
        <thead><tr><th scope="col">기간</th><MetricsHead /></tr></thead>
        <tbody>
          <tr><th scope="row">기준 ({snapshot.current.units})</th><SummaryCells summary={snapshot.current.summary} currency={snapshot.currency} /></tr>
          <tr><th scope="row">비교{snapshot.previous.units ? ` (${snapshot.previous.units})` : ''}</th>
            {snapshot.previous.summary ? <SummaryCells summary={snapshot.previous.summary} currency={snapshot.currency} /> : <td colSpan={9}>{statusNames[snapshot.previous.status as keyof typeof statusNames] || '비교 데이터 없음'} — {snapshot.previous.note}</td>}</tr>
        </tbody>
      </table></div>
      {unavailableReasons(snapshot.current.summary).map(reason => <small key={reason} className="subtle">{reason}<br /></small>)}
      <p>원천 파일·행: {context.sources.map(source => `${source.filename}(${source.sha.slice(0, 8)}) ${source.rows.join(', ')}행`).join(' / ')}</p>
      <a href={campaignLink(campaignId, new URLSearchParams({ tab: 'ads' }))}>광고 성과 탭에서 현재 값 확인</a>
      <p className="subtle">이 수치는 앱 코드가 계산한 값이며, 문구를 작성할 때 새 수치를 만들지 마세요. 확인된 사실에 없는 수치는 검수에서 막힙니다.</p>
    </section>
  );
}
