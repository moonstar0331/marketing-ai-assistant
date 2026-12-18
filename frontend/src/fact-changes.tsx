import { useEffect, useState } from 'react';
import { campaignApi, editorLink, errorMessage, jsonRequest, type RequestApi } from './api';
import { evidenceLink, type Candidate, type Evidence } from './editorial-types';
import { AlertModal } from './modal';
import { sourceLabel } from './source-viewer';

type Change = {
  field: string; label: string; confirmed: boolean; awaiting_activation: boolean;
  previous: { value: string; unit: string; source: Evidence | null }; candidates: Candidate[];
};
type Impact = {
  key: string; draft_id: string; label: string; run_id: string | null; variant_index: number | null;
  blocks: { label: string; before: string; after: string; line: number }[];
  affected_fields: string[];
};
type Report = { changes: Change[]; impacts: Impact[] };

export function FactChangesPanel({ id, request, quickTool, snapshot }: {
  id: string; request: RequestApi; quickTool?: string; snapshot: string;
}) {
  const [report, setReport] = useState<Report>();
  const [error, setError] = useState('');
  const [saved, setSaved] = useState<{ draft_id: string; revision_id: number }>();
  const [busy, setBusy] = useState(false);
  const path = `${campaignApi(id)}/fact-changes`;
  useEffect(() => {
    const controller = new AbortController();
    void request<Report>(path, { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) setReport(data);
    })
      .catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)); });
    return () => controller.abort();
  }, [path, request, snapshot]);

  async function apply(key: string, blocks: number[]) {
    setError('');
    setBusy(true);
    try {
      setSaved(await request(`${path}/apply`, jsonRequest('POST', { key, blocks })));
      setReport(await request<Report>(path));
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  const original = (source: Evidence) => <a href={evidenceLink(source, quickTool)}>
    {source.filename} · 자료 v{source.version} · {sourceLabel(source.locator)}
  </a>;
  return <>
    <details className="spaced-section task-panel" id="fact-changes" open={report?.changes.length ? true : undefined}>
      <summary>자료 변경과 문구 영향{report?.changes.length ? ` · ${report.changes.length}개 항목` : ''}</summary>
      {report && !report.changes.length && <p>이전에 확정한 값과 달라진 항목이 없습니다.</p>}
      {report?.changes.map(change => <div className="fact-row" key={`${change.field}/${change.awaiting_activation}`}>
        <h3>{change.label} · {change.awaiting_activation ? '새 버전 비교' : change.confirmed ? '새 값 확인 완료' : '새 값 확인 필요'}</h3>
        {change.awaiting_activation && <p className="subtle">올린 자료에서 새 버전을 적용하면 이 값을 교재 사실표에서 확인할 수 있습니다.</p>}
        <p>이전 값 {change.previous.value}{change.previous.unit}{change.previous.source && <> · {original(change.previous.source)}</>}</p>
        {change.candidates.length ? <ul>{change.candidates.map(candidate => <li key={candidate.id}>
          {candidate.value}{candidate.unit} · {original(candidate.source)}
        </li>)}</ul> : <p>현재 자료에서 이전 값에 해당하는 근거를 찾지 못했습니다.</p>}
      </div>)}
      {report?.impacts.map(impact => <form className="task-panel form-stack" key={impact.key} onSubmit={event => {
        event.preventDefault();
        const blocks = new FormData(event.currentTarget).getAll('blocks').map(Number);
        if (blocks.length) void apply(impact.key, blocks);
        else setError('적용할 부분을 하나 이상 선택해 주세요.');
      }}>
        <h3>{impact.label}{impact.variant_index !== null && ` · ${impact.variant_index + 1}번 후보`}</h3>
        {!!impact.blocks.length ? <>
          <fieldset className="selection-list" disabled={busy}><legend>새 편집본에 적용할 부분</legend>
            {impact.blocks.map((block, index) => <div key={index} className="evidence-choice">
              <label className="check"><input type="checkbox" name="blocks" value={index} />{block.label} · {block.line + 1}번째 줄</label>
              <p className="preserve">이전 · {block.before}</p><p className="preserve">수정 제안 · {block.after}</p>
            </div>)}
          </fieldset>
          <button type="submit" disabled={busy}>선택한 부분을 새 편집본으로 저장</button>
        </> : <p>변경된 자료를 참조한 문구입니다. 교재 사실을 확인하고 편집본에서 표현을 검토하세요.</p>}
        {!impact.run_id && <a href={editorLink(id, Boolean(quickTool), new URLSearchParams({ draft: impact.draft_id }))}>편집본 열기</a>}
      </form>)}
      {saved && <p role="status">새 편집본에 저장했습니다. <a href={editorLink(id, Boolean(quickTool), new URLSearchParams({ draft: saved.draft_id }))}>새 편집본 열기</a></p>}
    </details>
    <AlertModal message={error} />
  </>;
}
