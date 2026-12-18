import { useEffect, useRef, useState } from 'react';
import { AlertModal } from './modal';
import { campaignApi, campaignLink, errorMessage, jsonRequest, type RequestApi } from './api';
import type { Analysis, Group, Weekly, Window } from './ads-types';
import { MetricsHead, ratioNames, statusNames, SummaryCells, unavailableReasons } from './ads-metrics';
import type { DraftDetail } from './editorial-types';

type Overview = { start: string | null; end: string | null; rows: number };
type Scope = 'campaign' | 'book';
type Improvement = (group: Group, report: Analysis) => void;
type Result<T> = { key: string; data?: T; error?: string };

function sourceText(window: Window) {
  return window.sources.map(source => `${source.filename}(${source.sha.slice(0, 8)}) ${source.rows.join(', ')}행`).join(' / ');
}

function changeText(group: Group) {
  return (Object.keys(group.change) as (keyof typeof ratioNames)[]).map(key => {
    const value = Number(group.change[key]);
    const sign = value > 0 ? '+' : '';
    const delta = key === 'cpc' ? `${value.toLocaleString('ko-KR')} ${group.currency}` : `${group.change[key]}%p`;
    return `${ratioNames[key]} ${sign}${delta}`;
  }).join(' · ');
}

function WindowRows({ group, report, kind, onImprove }: { group: Group; report: Analysis; kind: 'current' | 'previous'; onImprove?: Improvement }) {
  const window = group[kind];
  const range = `${window.start} ~ ${window.end}`;
  const name = kind === 'current' ? '기준' : '비교';
  return <tr className={`cmp-${kind}`}>
    <th scope="row">{kind === 'current' && <>
      {group.label}<small>{group.currency} · 전환 정의 {group.conversion_definition || '미지정'}</small>
      {window.status === 'ok' && onImprove && (report.group_by === 'creative' || report.group_by === 'channel') &&
        <button className="primary" onClick={() => onImprove(group, report)}>대체 문구 작성</button>}
    </>}</th>
    <td><strong>{name}</strong><small>{range}</small></td>
    {window.summary ? <SummaryCells summary={window.summary} currency={group.currency} />
      : <td colSpan={9} className={window.status === 'empty' ? 'subtle' : 'error-text'}>{statusNames[window.status] || '계산하지 않음'} — {window.note}</td>}
    <td>
      {window.summary && <>{window.units}{window.daily_days > 0 && ` · ${window.daily_days}일`}<small>{sourceText(window)}</small>
        {unavailableReasons(window.summary).length > 0 && <small>{unavailableReasons(window.summary).join(' · ')}</small>}</>}
      {kind === 'current' && window.summary && Object.keys(group.change).length > 0 &&
        <small>비교 대비 변화 — {changeText(group)}</small>}
    </td>
  </tr>;
}

function Report({ title, report, onImprove }: { title: string; report: Analysis; onImprove?: Improvement }) {
  return <div className="spaced-section">
    <h3>{title}</h3>
    <p className="preserve">기준 기간 {report.current.start} ~ {report.current.end} · 비교 기간 {report.previous.start} ~ {report.previous.end} · 범위 {report.scope === 'book' ? '같은 교재의 모든 캠페인' : '이 캠페인'}</p>
    {report.groups.length === 0 ? <p className="subtle">두 기간 모두 등록된 데이터가 없습니다.</p> :
      <div className="table-wrap" tabIndex={0} role="region" aria-label={title}><table className="metrics">
        <thead><tr><th scope="col">구분</th><th scope="col">기간</th><MetricsHead /><th scope="col">단위 · 출처 · 변화</th></tr></thead>
        <tbody>{report.groups.map(group => <FragmentRows key={`${group.label}|${group.currency}|${group.conversion_definition}`} group={group} report={report} onImprove={onImprove} />)}</tbody>
      </table></div>}
    <p className="subtle">{report.formula} 필요한 원천값이 누락되었거나 분모가 0이면 ‘계산 불가’로 표시합니다.</p>
  </div>;
}

function FragmentRows(props: { group: Group; report: Analysis; onImprove?: Improvement }) {
  return <>
    <WindowRows {...props} kind="current" />
    <WindowRows {...props} kind="previous" />
  </>;
}

export function AdAnalysis({ campaignId, request, refresh, canImprove }: {
  campaignId: string; request: RequestApi; refresh: number; canImprove: boolean;
}) {
  const [overviewResult, setOverviewResult] = useState<Result<Overview>>();
  const [mode, setMode] = useState<'weekly' | 'custom'>('weekly');
  const [scope, setScope] = useState<Scope>('campaign');
  const [groupBy, setGroupBy] = useState<Analysis['group_by']>('creative');
  const [weekOf, setWeekOf] = useState('');
  const [dates, setDates] = useState({ start: '', end: '', compare_start: '', compare_end: '' });
  const [customQuery, setCustomQuery] = useState<{ url: string; attempt: number }>();
  const customAttempt = useRef(0);
  const [reportResult, setReportResult] = useState<Result<Weekly | Analysis>>();
  const [error, setError] = useState('');
  const path = `${campaignApi(campaignId)}/ads`;
  const overviewUrl = `${path}/overview?scope=${scope}`;
  const overviewKey = `${overviewUrl}#${refresh}`;
  const overview = overviewResult?.key === overviewKey ? overviewResult.data : undefined;
  const reportUrl = mode === 'weekly'
    ? `${path}/weekly?${new URLSearchParams({ ...(weekOf ? { week_of: weekOf } : {}), scope })}`
    : customQuery?.url;
  const reportKey = `${reportUrl}#${refresh}#${customQuery?.attempt ?? 0}`;
  const currentReport = reportResult?.key === reportKey ? reportResult : undefined;

  useEffect(() => {
    const controller = new AbortController();
    void request<Overview>(overviewUrl, { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setOverviewResult({ key: overviewKey, data }); })
      .catch(failure => { if (!controller.signal.aborted) setOverviewResult({ key: overviewKey, error: errorMessage(failure) }); });
    return () => controller.abort();
  }, [overviewUrl, overviewKey, request]);

  useEffect(() => {
    if (!reportUrl) return;
    const controller = new AbortController();
    void request<Weekly | Analysis>(reportUrl, { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setReportResult({ key: reportKey, data }); })
      .catch(failure => { if (!controller.signal.aborted) setReportResult({ key: reportKey, error: errorMessage(failure) }); });
    return () => controller.abort();
  }, [reportUrl, reportKey, request]);

  function runCustom() {
    setError('');
    const query = new URLSearchParams({ start: dates.start, end: dates.end, group_by: groupBy, scope });
    if (dates.compare_start) { query.set('compare_start', dates.compare_start); query.set('compare_end', dates.compare_end); }
    setCustomQuery({ url: `${path}/analysis?${query}`, attempt: ++customAttempt.current });
  }

  function changeDate(field: keyof typeof dates, value: string) {
    setDates(current => ({ ...current, [field]: value }));
    setCustomQuery(undefined);
  }

  async function improve(group: Group, report: Analysis) {
    setError('');
    try {
      const draft = await request<DraftDetail>(`${path}/improve`, jsonRequest('POST', {
        label: group.label, group_by: report.group_by, currency: group.currency, conversion_definition: group.conversion_definition,
        start: report.current.start, end: report.current.end, compare_start: report.previous.start, compare_end: report.previous.end, scope: report.scope,
      }));
      window.location.assign(campaignLink(campaignId, new URLSearchParams({ tab: 'content', draft: draft.id })));
    } catch (failure) { setError(errorMessage(failure)); }
  }

  const overviewError = overviewResult?.key === overviewKey ? overviewResult.error : undefined;
  const report = currentReport?.data;
  return (
    <section aria-labelledby="ad-analysis-title" className="spaced-section">
      <h2 id="ad-analysis-title">지표와 비교</h2>
      {overview?.rows === 0 && <p className="empty">이 범위에 등록된 광고 성과가 없습니다.</p>}
      {!!overview?.rows && <p className="subtle">등록된 기간 {overview.start} ~ {overview.end} · {overview.rows}행. 지표는 앱이 합계로 계산하며 모델은 계산하지 않습니다.</p>}
        <div className="form-row">
          <label>보기<select value={mode} onChange={event => setMode(event.target.value as 'weekly' | 'custom')}>
            <option value="weekly">주간 요약(월~일, 직전 주와 비교)</option><option value="custom">기간 직접 지정</option></select></label>
          <label>범위<select value={scope} onChange={event => { setScope(event.target.value as Scope); setWeekOf(''); setCustomQuery(undefined); }}>
            <option value="campaign">이 캠페인</option><option value="book">같은 교재의 모든 캠페인</option></select></label>
          {mode === 'weekly'
            ? <label>주간 기준일(해당 주 월~일)<input type="date" value={weekOf || overview?.end || ''} onChange={event => setWeekOf(event.target.value)} /></label>
            : <label>묶음<select value={groupBy} onChange={event => { setGroupBy(event.target.value as Analysis['group_by']); setCustomQuery(undefined); }}>
              <option value="creative">소재별</option><option value="channel">채널별</option><option value="edition">교재 판본별</option><option value="all">전체</option></select></label>}
        </div>
        {mode === 'custom' && <div className="form-row">
          <label>기준 시작<input type="date" value={dates.start} onChange={event => changeDate('start', event.target.value)} /></label>
          <label>기준 종료<input type="date" value={dates.end} onChange={event => changeDate('end', event.target.value)} /></label>
          <label>비교 시작(비우면 직전 같은 길이)<input type="date" value={dates.compare_start} onChange={event => changeDate('compare_start', event.target.value)} /></label>
          <label>비교 종료<input type="date" value={dates.compare_end} onChange={event => changeDate('compare_end', event.target.value)} /></label>
          <button className="primary align-end" disabled={!dates.start || !dates.end || Boolean(dates.compare_start) !== Boolean(dates.compare_end)} onClick={runCustom}>비교 보기</button>
        </div>}
      <AlertModal title="광고 성과 조회 오류" message={overviewError || currentReport?.error || error || ''} />
      {reportUrl && !currentReport && <p role="status">광고 성과를 불러오는 중입니다.</p>}
      {report && 'empty' in report && !report.empty && <>
        <Report title="주간 요약 — 전체" report={report.overall} />
        <Report title="소재별" report={report.by_creative} onImprove={canImprove ? improve : undefined} />
        <Report title="채널별" report={report.by_channel} />
      </>}
      {report && !('empty' in report) && <Report title="기간 비교" report={report} onImprove={canImprove ? improve : undefined} />}
    </section>
  );
}
