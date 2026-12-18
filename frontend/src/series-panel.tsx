import { useEffect, useId, useState, type FormEvent } from 'react';
import { campaignApi, editorLink, errorMessage, jsonRequest, type RequestApi } from './api';
import { AlertModal, useConfirmDialog } from './modal';

type Guideline = { channel: string; brand: string; blocked: string[]; preference: string };
type Snippet = {
  revision_id: number; version: number; field: string; field_label: string; draft_id: string; campaign_id: string;
  title: string; channel: string; quick: boolean; text: string; requires_fact_review: boolean; same_edition: boolean;
};
type References = {
  series_key: string | null; series: { key: string; label: string }[]; guidelines: Guideline[];
  snippets: Snippet[]; channels: Record<string, string>;
};

export function SeriesPanel({ campaignId, request, channel, approved, onUseBlocked }: {
  campaignId: string; request: RequestApi; channel?: string;
  approved?: { id: string; revision: number; fields: Record<string, string> };
  onUseBlocked?: (words: string[]) => void;
}) {
  const [data, setData] = useState<References>();
  const [selectedChannel, setSelectedChannel] = useState(channel ?? 'all');
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const listId = useId();
  const confirm = useConfirmDialog();
  const path = `${campaignApi(campaignId)}/series`;
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    void request<References>(path, { signal: controller.signal }).then(item => {
      if (!controller.signal.aborted) setData(item);
    }).catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)); });
    return () => controller.abort();
  }, [path, open, request]);

  async function save(url: string, init: RequestInit, message: string) {
    setError('');
    setStatus('');
    setBusy(true);
    try {
      setData(await request<References>(url, init));
      setStatus(message);
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  function assignSeries(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const label = new FormData(event.currentTarget).get('series');
    void save(path, jsonRequest('PUT', { label }), '제품군을 저장했습니다.');
  }

  function saveGuideline(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const blocked = String(values.get('blocked')).split(/[\n,]/).map(word => word.trim()).filter(Boolean);
    void save(`${path}/guidelines`, jsonRequest('PUT', {
      channel: selectedChannel, brand: values.get('brand'), preference: values.get('preference'), blocked,
    }), '제품군의 문구 기준을 저장했습니다.');
  }

  const current = data?.series.find(item => item.key === data.series_key);
  const guide = data?.guidelines.find(item => item.channel === selectedChannel);
  const copyFields = approved && Object.entries(approved.fields)
    .filter(([key]) => ['title', 'lead', 'body', 'closing', 'copy', 'variant', 'plan'].includes(key));
  return <>
    <details className="spaced-section task-panel" onToggle={event => setOpen(event.currentTarget.open)}>
      <summary>제품군 기준과 승인 문구{current && ` · ${current.label}`}</summary>
      {!data ? <p role="status">제품군을 불러오는 중입니다.</p> : <>
        <form className="form-row" key={data.series_key ?? ''} onSubmit={assignSeries}>
          <label>제품군<input name="series" maxLength={160} list={listId} defaultValue={current?.label} placeholder="예시 본 수능실전" /></label>
          <datalist id={listId}>{data.series.map(item => <option key={item.key} value={item.label} />)}</datalist>
          <button disabled={busy}>제품군 저장</button>
        </form>
        {current && <>
          {!!data.guidelines.length && <ul className="plain-list">
            {data.guidelines.filter(item => !channel || item.channel === 'all' || item.channel === channel).map(item => <li className="fact-row" key={item.channel}>
              <strong>{data.channels[item.channel] ?? '채널 공통'}</strong>
              {item.brand && <p>브랜드 표기 · {item.brand}</p>}
              {!!item.blocked.length && <p>금칙어 · {item.blocked.join(', ')}</p>}
              {!!item.blocked.length && onUseBlocked && <button type="button" onClick={() => onUseBlocked(item.blocked)}>편집본 금칙어에 추가</button>}
              {item.preference && <p className="preserve">선호 표현 · {item.preference}</p>}
            </li>)}
          </ul>}
          <details className="spaced"><summary>제품군 문구 기준 편집</summary>
            <label>적용 채널<select value={selectedChannel} onChange={event => setSelectedChannel(event.target.value)}>
              <option value="all">채널 공통</option>
              {Object.entries(data.channels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select></label>
            <form className="form-stack" key={`${current.key}/${selectedChannel}`} onSubmit={saveGuideline}>
              <label>브랜드 표기<input name="brand" maxLength={160} defaultValue={guide?.brand} /></label>
              <label>금칙어<textarea name="blocked" rows={2} maxLength={5000} defaultValue={guide?.blocked.join('\n')} /></label>
              <p className="subtle">여러 금칙어는 줄바꿈이나 쉼표로 구분하세요.</p>
              <label>선호 표현<textarea name="preference" rows={2} maxLength={1200} defaultValue={guide?.preference} /></label>
              <button disabled={busy}>문구 기준 저장</button>
            </form>
          </details>
          {!!copyFields?.length && approved && <form className="form-stack spaced" onSubmit={event => {
            event.preventDefault();
            const field = new FormData(event.currentTarget).get('field');
            void save(`${campaignApi(campaignId)}/content/${encodeURIComponent(approved.id)}/approved-copy`, jsonRequest('POST', {
              revision_id: approved.revision, field,
            }), '검토 완료한 저장본의 문구를 제품군에 추가했습니다.');
          }}>
            <label>검토 완료한 저장본에서 고를 문구<select name="field">
              {copyFields.map(([key, value]) => <option value={key} key={key}>{value.slice(0, 75)}</option>)}
            </select></label>
            <button disabled={busy}>승인 문구에 저장</button>
          </form>}
          <h3 className="spaced">승인 문구</h3>
          {!data.snippets.length && <p>문구를 검토 완료한 뒤 제품군에 저장하면 여기에 표시됩니다.</p>}
          <ul className="plain-list">
            {data.snippets.map(item => <li className="fact-row" key={`${item.revision_id}/${item.field}`}>
              <p>{data.channels[item.channel]} · {item.field_label} · {item.same_edition ? '같은 판본' : '다른 작업의 판본'}</p>
              {item.requires_fact_review ? <p className="subtle">수치나 일정이 포함된 문구입니다. 이번 교재의 사실을 확인해 적용하세요.</p>
                : <p className="preserve">{item.text}</p>}
              <div className="actions">
                <a href={editorLink(item.campaign_id, item.quick, new URLSearchParams({
                  draft: item.draft_id, revision: String(item.revision_id),
                }))}>{item.title} · {item.version}차 출처</a>
                {item.text && <button type="button" onClick={() => void navigator.clipboard.writeText(item.text)
                  .then(() => setStatus('문구를 복사했습니다.')).catch(failure => setError(errorMessage(failure)))}>문구 복사</button>}
                <button type="button" className="ghost" disabled={busy} onClick={async () => {
                  if (await confirm({ title: '승인 문구 목록에서 제거', message: `${item.title}의 문구를 제품군 목록에서 제거합니다.`,
                    confirmLabel: '목록에서 제거' })) {
                    await save(`${path}/copy/${item.revision_id}/${encodeURIComponent(item.field)}`, { method: 'DELETE' },
                      '제품군의 승인 문구 목록에서 제거했습니다.');
                  }
                }}>목록에서 제거</button>
              </div>
            </li>)}
          </ul>
        </>}
      </>}
      {status && <p role="status">{status}</p>}
    </details>
    <AlertModal message={error} />
  </>;
}
