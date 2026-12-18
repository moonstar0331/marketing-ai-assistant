import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { AlertModal } from './modal';
import { campaignApi, errorMessage, jsonRequest, type RequestApi, type Version } from './api';
import { ExternalPermission } from './external-permission';

export type Locator = {
  kind: string; page?: number; box?: [number, number, number, number];
  start?: number; end?: number; paragraph?: number; table?: number; row?: number; column?: number; heading?: string;
  sheet?: string; cell?: string;
};

type Revision = {
  id: number; block_id: string; revision: number; text: string; locator: Locator;
  confidence: number | null; needs_review: boolean; method: string;
};

type SourceUnit = { unit_key: string; status: string; error_code: string | null };

export function sourceLabel(locator: Locator) {
  if (locator.sheet && locator.cell) return `${locator.sheet} · ${locator.cell}`;
  const heading = locator.heading ? `${locator.heading} · ` : '';
  const table = locator.table ? `표 ${locator.table} · ${locator.row}행 ${locator.column}열` : '';
  if (locator.page) return `${locator.page}쪽${table ? ` · ${table}` : ''}`;
  if (table) return `${heading}${table}`;
  if (locator.paragraph) return `${heading}문단 ${locator.paragraph}`;
  if (locator.start) return `${heading}${locator.start}${locator.end !== locator.start ? `–${locator.end}` : ''}줄`;
  return heading || '원문';
}

const unitStates: Record<string, string> = { pending: '대기', completed: '완료', failed: '실패' };
export const extractionErrors: Record<string, string> = {
  extraction_failed: '파일 또는 페이지 내용을 추출하지 못했습니다.',
  ocr_engine_missing: 'OCR 프로그램(Tesseract)을 실행하지 못했습니다. 설치와 APP_TESSERACT 경로를 고친 뒤 재시도하세요. 설정 전에는 재시도해도 같은 결과입니다.',
  original_missing: '원본 파일을 찾을 수 없습니다. 파일을 다시 등록하세요.',
  ocr_or_original_missing: 'OCR 프로그램 또는 원본 파일을 찾을 수 없습니다. 설치와 APP_TESSERACT 경로를 확인하세요.',
  ocr_timeout: 'OCR 처리 시간이 제한을 초과했습니다.',
  extraction_timeout: '페이지 처리 시간이 제한을 초과했습니다.',
};

export function SourceViewer({ campaignId, version, request, onCorrection }: {
  campaignId: string; version: Version; request: RequestApi; onCorrection?: () => void;
}) {
  const query = new URLSearchParams(window.location.search);
  const linked = query.get('version') === version.id;
  const [unit, setUnit] = useState(linked ? query.get('unit') ?? '1' : '1');
  const [units, setUnits] = useState<SourceUnit[]>([]);
  const [blocks, setBlocks] = useState<Revision[]>([]);
  const [selection, setSelection] = useState<Revision>();
  const [history, setHistory] = useState<Revision[]>([]);
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const path = `${campaignApi(campaignId)}/versions/${version.id}`;
  const showImage = ['pdf', 'png', 'jpeg'].includes(version.format);
  const box = selection?.locator.box;
  const current = blocks.find(item => item.block_id === selection?.block_id);
  const unitInfo = units.find(item => item.unit_key === unit);
  const progressKey = `${version.status}/${version.progress.completed}/${version.progress.failed}`;

  const load = useCallback(async () => {
    const [allUnits, visible] = await Promise.all([
      request<SourceUnit[]>(`${path}/units`),
      request<Revision[]>(`${path}/units/${unit}/blocks`),
    ]);
    setUnits(allUnits);
    setBlocks(visible);
  }, [path, request, unit]);

  useEffect(() => { void load().catch(error => setError(errorMessage(error))); }, [load, progressKey]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const block = params.get('block');
    const rev = Number(params.get('rev'));
    if (params.get('version') !== version.id || !block || !rev) return;
    let current = true;
    void request<Revision[]>(`${path}/blocks/${encodeURIComponent(block)}/revisions`).then(revisions => {
      if (!current) return;
      setHistory(revisions);
      setSelection(revisions.find(item => item.id === rev));
    }).catch(error => { if (current) setError(errorMessage(error)); });
    return () => { current = false; };
  }, [path, request, version.id]);

  async function select(block: Revision) {
    setEditing(false);
    setSelection(block);
    setHistory([]);
    try { setHistory(await request<Revision[]>(`${path}/blocks/${block.block_id}/revisions`)); }
    catch (error) { setError(errorMessage(error)); }
  }

  function chooseUnit(value: string) {
    setUnit(value);
    setBlocks([]);
    setSelection(undefined);
    setHistory([]);
    setEditing(false);
    setMessage('');
    setError('');
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selection || !current || selection.id !== current.id) return;
    setError('');
    setMessage('');
    try {
      const value = new FormData(event.currentTarget).get('text');
      const next = await request<Revision>(`${path}/blocks/${selection.block_id}/revisions`, jsonRequest('POST', {
        expected_revision_id: selection.id, text: value,
      }));
      onCorrection?.();
      await load();
      await select(next);
      setMessage('보정본을 저장하고 검색 색인을 갱신했습니다.');
    } catch (error) { setError(errorMessage(error)); }
  }

  return (
    <section className="source-viewer" aria-labelledby="source-viewer-title">
      <div className="heading">
        <h2 id="source-viewer-title">{version.filename} · {version.version}판</h2>
        <a href={`${path}/original`}>원본 다운로드</a>
      </div>
      <div className="viewer-toolbar">
        {showImage && units.length > 0 && <label>페이지<select value={unit} onChange={event => chooseUnit(event.target.value)}>
          {units.map(entry => <option key={entry.unit_key} value={entry.unit_key}>{entry.unit_key}{version.format === 'xlsx' ? '번 시트' : '쪽'} · {unitStates[entry.status] ?? entry.status}</option>)}
        </select></label>}
        {unitInfo?.error_code && <p role="status">{extractionErrors[unitInfo.error_code] ?? '추출에 실패했습니다.'}</p>}
      </div>
      <AlertModal message={error} />
      {message && <p role="status">{message}</p>}
      <div className={showImage ? 'preview-grid' : 'text-source-grid'}>
        {showImage && <div className="page-preview">
          <img src={`${path}/preview/${unit}`} alt={`${version.filename} ${unit}쪽 원본`} />
          {box && <span className="source-highlight" aria-label="선택한 근거 위치" style={{
            left: `${box[0] * 100}%`, top: `${box[1] * 100}%`, width: `${(box[2] - box[0]) * 100}%`, height: `${(box[3] - box[1]) * 100}%`,
          }} />}
        </div>}
        <div>
          <h3>추출한 내용</h3>
          {blocks.length === 0 && <p className="subtle">표시할 추출 내용이 없습니다.</p>}
          <ul className="plain-list block-list" aria-label="추출한 내용">{blocks.map(block => (
            <li key={block.id}>
              <button type="button" className="block-button" onClick={() => void select(block)} aria-pressed={selection?.block_id === block.block_id}>
                <small>{sourceLabel(block.locator)}{block.needs_review ? ' · 확인 필요' : ''}
                  {block.confidence !== null ? ` · OCR 신뢰도 ${Math.round(block.confidence)}%` : ''}</small>
                <span>{block.text}</span>
              </button>
            </li>
          ))}</ul>
          {selection && <div className="selection">
            <h3>선택한 발췌 · 보정 {selection.revision}</h3>
            <p className="preserve">{selection.text}</p>
            {history.length > 1 && <label>보정 이력<select value={selection.id} onChange={event => {
              setEditing(false);
              setSelection(history.find(item => item.id === Number(event.target.value)));
            }}>{history.map(item => <option key={item.id} value={item.id}>{item.revision}차{item.id === current?.id ? ' · 현재' : ''}</option>)}</select></label>}
            {current?.id === selection.id && !editing && <button type="button" onClick={() => setEditing(true)}>내용 보정</button>}
            {!editing && <ExternalPermission key={selection.id} campaignId={campaignId} request={request}
              kind="source" revisionId={selection.id} label="선택한 발췌" />}
            {editing && <form className="form-stack" onSubmit={save}>
              <label htmlFor="correction-text">보정 텍스트</label>
              <textarea id="correction-text" key={selection.id} name="text" defaultValue={selection.text} rows={4} required maxLength={5000} />
              <div className="actions"><button>보정 저장</button><button type="button" onClick={() => setEditing(false)}>취소</button></div>
            </form>}
          </div>}
        </div>
      </div>
    </section>
  );
}
