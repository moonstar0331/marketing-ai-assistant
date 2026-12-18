import { useState, type ChangeEvent } from 'react';
import { AlertModal } from './modal';
import { campaignApi, errorMessage, jsonRequest, type RequestApi } from './api';
import type { AdOptions, AdPreview, AdSource, ImportResult, Mapping, PreviewRow, RowStatus } from './ads-types';

const roles: [string, string][] = [
  ['date', '날짜(일별)'], ['start', '시작일(기간 집계)'], ['end', '종료일(기간 집계)'], ['creative', '소재'], ['channel', '채널'], ['account', '광고 계정'],
  ['currency', '통화'], ['row_id', '매체 행 ID'], ['impressions', '노출'], ['clicks', '클릭'], ['cost', '광고비'],
  ['conversions', '전환'], ['revenue', '매출'],
];
const statusNames: Record<RowStatus, string> = { add: '추가', update: '수정 대상', duplicate: '중복', conflict: '충돌', error: '오류' };
const delimiters: Record<string, string> = { ',': '쉼표', ';': '세미콜론', '\t': '탭', '|': '세로선' };
const metricNames = { impressions: '노출', clicks: '클릭', cost: '광고비', conversions: '전환', revenue: '매출' } as const;
const blank: AdOptions = { creative: '', channel: '', account: '', currency: 'KRW', timezone: 'Asia/Seoul', conversion_definition: '' };

function changed(row: PreviewRow) {
  if (!row.previous || !row.values) return '';
  return (Object.keys(metricNames) as (keyof typeof metricNames)[])
    .filter(key => (row.previous![key] === null ? null : Number(row.previous![key])) !== (row.values![key] === null ? null : Number(row.values![key])))
    .map(key => `${metricNames[key]} ${row.previous![key] ?? '누락'} → ${row.values![key] ?? '누락'}`).join(', ');
}

export function AdImport({ campaignId, request, samples, onImported, onViewResults }: {
  campaignId: string; request: RequestApi; samples: { name: string; label: string }[]; onImported: () => void; onViewResults: () => void;
}) {
  const [source, setSource] = useState<AdSource>();
  const [options, setOptions] = useState<AdOptions>(blank);
  const [preview, setPreview] = useState<AdPreview>();
  // What the shown preview was computed from. Confirm sends exactly this, never unpreviewed edits.
  const [previewed, setPreviewed] = useState<{ options: AdOptions; requestId: string }>();
  const [selected, setSelected] = useState<string[]>([]);
  const [result, setResult] = useState<ImportResult>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const path = `${campaignApi(campaignId)}/ads`;

  async function run<T>(work: () => Promise<T>) {
    setBusy(true);
    setError('');
    try { return await work(); }
    catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function load(next: AdSource, nextOptions: AdOptions) {
    const loaded = await run(() => request<AdPreview>(`${path}/preview`, jsonRequest('POST', { sha: next.sha, filename: next.filename, options: nextOptions })));
    if (!loaded) return;
    const resolved = { ...nextOptions, sheet: loaded.file.sheet, encoding: loaded.file.encoding, delimiter: loaded.file.delimiter,
      grain: loaded.profile.grain, mapping: loaded.mapping };
    setSource(next);
    setPreview(loaded);
    setSelected([]);
    setOptions(resolved);
    setPreviewed({ options: resolved, requestId: crypto.randomUUID() });
  }

  async function choose(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    setResult(undefined);
    const body = new FormData();
    body.set('file', file);
    const uploaded = await run(() => request<AdSource>(`${path}/files`, { method: 'POST', body }));
    if (uploaded) await load(uploaded, { ...options, sheet: null, encoding: null, delimiter: null, grain: null, mapping: null });
  }

  async function useSample(name: string) {
    setResult(undefined);
    const uploaded = await run(() => request<AdSource>(`${path}/samples/${encodeURIComponent(name)}`, { method: 'POST' }));
    if (uploaded) await load(uploaded, { ...options, sheet: null, encoding: null, delimiter: null, grain: null, mapping: null });
  }

  // Sheet, encoding, delimiter and unit change what the columns are, so the mapping is re-detected.
  function reread(change: Partial<AdOptions>) {
    if (source && !busy) void load(source, { ...options, grain: null, ...change, mapping: null });
  }

  function map(role: string, value: string) {
    setOptions(current => ({ ...current, mapping: { ...(current.mapping as Mapping), [role]: value === '' ? null : Number(value) } }));
  }

  async function confirm() {
    if (!source || !preview || !previewed) return;
    const done = await run(() => request<ImportResult>(`${path}/confirm`, jsonRequest('POST', {
      sha: source.sha, filename: source.filename, options: previewed.options, fingerprint: preview.fingerprint,
      request_id: previewed.requestId, update_keys: selected,
    })));
    if (done) {
      setResult(done);
      setPreview(undefined);
      setSource(undefined);
      onImported();
    }
  }

  const updates = preview?.update_keys ?? [];
  const stale = !!previewed && JSON.stringify(options) !== JSON.stringify(previewed.options);
  const applicable = (preview?.counts.add ?? 0) + selected.length;
  const header = preview?.file.header ?? [];
  const showRole = (role: string) => preview?.profile.grain === 'period' ? role !== 'date' : !['start', 'end'].includes(role);

  return (
    <section aria-labelledby="ad-import-title">
      <h2 id="ad-import-title">광고 파일 가져오기</h2>
      <p className="subtle">파일을 고르면 먼저 미리보기만 표시하며, 확정하기 전에는 등록된 광고 성과가 바뀌지 않습니다.</p>
      <div className="actions">
        <label>CSV 또는 XLSX 파일<input type="file" accept=".csv,.xlsx,.txt,.tsv" disabled={busy} onChange={event => void choose(event)} /></label>
        {samples.length > 0 && <label>가상 교재 샘플 광고 파일
          <select value="" disabled={busy} onChange={event => event.target.value && void useSample(event.target.value)}>
            <option value="">샘플 선택</option>{samples.map(item => <option key={item.name} value={item.name}>{item.name} — {item.label}</option>)}
          </select></label>}
      </div>
      <AlertModal message={error} />
      {result && <>
        <p role="status">{result.repeated ? '이미 처리된 확정 요청입니다 — ' : '가져오기를 확정했습니다 — '}추가 {result.counts.add} · 수정 {result.counts.update} · 중복 {result.counts.duplicate} · 충돌 {result.counts.conflict} · 오류 {result.counts.error}.</p>
        <button type="button" onClick={onViewResults}>등록한 성과 보기</button>
      </>}
      {preview && source && <div className="spaced-section">
        <h3>미리보기 · {preview.file.filename}</h3>
        <p className="preserve">
          파일 {preview.file.format.toUpperCase()} · 해시 <code>{preview.file.sha.slice(0, 12)}</code>
          {preview.file.encoding && ` · 인코딩 ${preview.file.encoding === 'cp949' ? 'CP949' : 'UTF-8'}`}
          {preview.file.delimiter && ` · 구분자 ${delimiters[preview.file.delimiter]}`}
          {preview.period && ` · 기간 ${preview.period.start} ~ ${preview.period.end}`} · 읽은 행 {preview.total}
        </p>
        {preview.file.known_import && <p role="status">이 파일(해시 동일)은 {preview.file.known_import.created_at.slice(0, 10)}에 이미 가져온 적이 있습니다. 아래 건수는 현재 등록된 데이터와 비교한 결과입니다.</p>}
        <AlertModal title="광고 파일 확인" message={[
          ...(preview.file.truncated ? ['행이 너무 많아 일부만 읽었습니다. 파일을 나누어 주세요.'] : []),
          ...preview.problems,
        ].join('\n')} />
        {preview.file.format === 'xlsx' && <label className="sheet-picker">시트<select disabled={busy} value={preview.file.sheet ?? ''} onChange={event => reread({ sheet: event.target.value })}>
          {preview.file.sheets.map(name => <option key={name}>{name}</option>)}</select></label>}

        <p className="stats">{(['add', 'update', 'duplicate', 'conflict', 'error'] as RowStatus[]).map(status =>
          <span key={status} className={`chip chip-${status}`}>{statusNames[status]} <b>{preview.counts[status]}</b></span>)}</p>
        <p className="subtle">누락값 — {(Object.keys(metricNames) as (keyof typeof metricNames)[]).map(key => `${metricNames[key]} ${preview.missing[key]}행`).join(' · ')}</p>
        {preview.new_overlaps > 0 && <p role="status" className="error-text">이미 등록된 자료와 겹치는 기간이 {preview.new_overlaps}곳 있습니다. 가져온 뒤 성과 보기에서 집계 기준을 선택하세요.</p>}
        <details className="import-options" open={preview.problems.length > 0 || stale ? true : undefined}>
          <summary>열 매핑과 가져오기 설정</summary>
          <fieldset className="form-stack selection-list" disabled={busy}>
            <legend>파일 해석 설정</legend>
            <div className="form-row">
              {preview.file.format === 'csv' && <>
                <label>인코딩<select value={options.encoding ?? ''} onChange={event => reread({ encoding: event.target.value })}>
                  <option value="utf-8-sig">UTF-8</option><option value="cp949">CP949</option></select></label>
                <label>구분자<select value={options.delimiter ?? ','} onChange={event => reread({ delimiter: event.target.value })}>
                  {Object.entries(delimiters).map(([value, name]) => <option key={value} value={value}>{name}</option>)}</select></label>
              </>}
              <label>집계 단위<select value={options.grain ?? 'daily'} onChange={event => reread({ grain: event.target.value as 'daily' | 'period' })}>
                <option value="daily">일별</option><option value="period">기간별 집계</option></select></label>
            </div>
            <div className="form-row">
              <label>소재 이름(열이 없을 때)<input value={options.creative} maxLength={200} onChange={event => setOptions({ ...options, creative: event.target.value })} /></label>
              <label>채널(열이 없을 때)<input value={options.channel} maxLength={200} onChange={event => setOptions({ ...options, channel: event.target.value })} /></label>
              <label>광고 계정(열이 없을 때)<input value={options.account} maxLength={200} onChange={event => setOptions({ ...options, account: event.target.value })} /></label>
              <label>통화(열이 없을 때)<input value={options.currency} maxLength={3} onChange={event => setOptions({ ...options, currency: event.target.value.toUpperCase() })} /></label>
            </div>
            <div className="form-row">
              <label>시간대<input value={options.timezone} maxLength={60} onChange={event => setOptions({ ...options, timezone: event.target.value })} /></label>
              <label>전환 정의<input value={options.conversion_definition} maxLength={200} placeholder="예: 구매 완료" onChange={event => setOptions({ ...options, conversion_definition: event.target.value })} /></label>
            </div>
            <p className="subtle">교재·캠페인은 현재 캠페인에 연결됩니다. 통화·전환 정의가 다른 자료는 합산하지 않고 따로 집계합니다.</p>
            <div className="form-row">
              {roles.filter(([role]) => showRole(role)).map(([role, name]) => <label key={role}>{name}
                <select value={options.mapping?.[role] ?? ''} onChange={event => map(role, event.target.value)}>
                  <option value="">사용 안 함</option>{header.map((column, index) => <option key={index} value={index}>{column}</option>)}
                </select></label>)}
            </div>
            <button type="button" onClick={() => void load(source, options)}>열 매핑·프로필 적용해 다시 미리보기</button>
          </fieldset>
        </details>

        {updates.length > 0 && <div>
          <label className="check"><input type="checkbox" checked={selected.length === updates.length}
            onChange={event => setSelected(event.target.checked ? updates : [])} />수정 대상 모두 선택 ({updates.length}건)</label>
          <p className="subtle">선택한 행만 등록된 값을 바꿉니다. 선택하지 않은 행은 그대로 둡니다.</p>
        </div>}
        <div className="block-list" tabIndex={0} role="region" aria-label="광고 파일 미리보기 표">
          <table>
            <thead><tr><th scope="col">선택</th><th scope="col">원본 행</th><th scope="col">상태</th>
              {header.map((name, index) => <th key={index} scope="col">{name}</th>)}<th scope="col">설명</th></tr></thead>
            <tbody>{preview.rows.map(row => <tr key={row.source_row} className={`row-${row.status}`}>
              <td>{row.status === 'update' && row.key && <input type="checkbox" aria-label={`${row.source_row}행 수정 선택`} checked={selected.includes(row.key)}
                onChange={event => setSelected(event.target.checked ? [...selected, row.key!] : selected.filter(key => key !== row.key))} />}</td>
              <td>{row.source_row}</td><td><span className={`chip chip-${row.status}`}>{statusNames[row.status]}</span></td>
              {row.raw.map((cell, index) => <td key={index}>{cell}</td>)}
              <td>{[...row.messages, changed(row)].filter(Boolean).join(' · ')}</td>
            </tr>)}</tbody>
          </table>
        </div>
        {preview.total > preview.shown && <p className="subtle">{preview.total}행 중 {preview.shown}행만 표시했습니다(오류·충돌·수정·추가·중복 순).</p>}
        <div className="actions">
          <button className="primary" disabled={busy || stale || preview.problems.length > 0 || applicable === 0} onClick={() => void confirm()}>
            확정해서 가져오기 (추가 {preview.counts.add} · 수정 {selected.length})
          </button>
          <button type="button" onClick={() => { setPreview(undefined); setSource(undefined); }}>미리보기 닫기</button>
        </div>
        {stale && <p role="status" className="error-text">프로필이나 열 매핑을 바꿨습니다. ‘다시 미리보기’로 결과를 확인한 뒤 확정할 수 있습니다.</p>}
        {applicable === 0 && preview.problems.length === 0 && <p className="subtle">새로 추가하거나 수정할 행이 없습니다. 이미 등록된 파일을 다시 확인한 경우입니다.</p>}
      </div>}
    </section>
  );
}
