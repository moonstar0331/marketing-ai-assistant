import { useEffect, useRef, useState } from 'react';
import { campaignApi, errorMessage, jsonRequest, type RequestApi } from './api';
import { evidenceLink, type Evidence, type GenerationOptions, type GenerationRun } from './editorial-types';
import { ExternalPermission } from './external-permission';
import { downloadBlob } from './launch-package';
import { AlertModal } from './modal';
import './instagram.css';

const roles = { cover: '교재 소개', comparison: '교재 비교', example: '본문 미리보기', supplement: '워크북·부록' } as const;
type Role = keyof typeof roles;
const cropLabels = { left: '왼쪽', top: '위', right: '오른쪽', bottom: '아래' } as const;
type Crop = Record<keyof typeof cropLabels, number>;
type Card = { role: Role; version_id: string; crop: Crop; title: string; text: string };
type Book = { version_id: string; crop: Crop; title: string; audience: string; count: number | null; evidence_ids: number[]; reviewed: boolean };
type Layout = { cards: Card[]; books: Book[]; caption: string; hashtags: string };
type Saved = { id: string; revision_id: number; layout: Layout; citations: number[] };
type Source = {
  id: string; filename: string; width: number; height: number; book: Book; approved: boolean;
  regions: Record<Role, { crop: Crop; evidence_id: number | null }>; evidence: Evidence[];
};
type Inventory = { sources: Source[]; initial: Layout | null; saved: Saved | null; outdated: string[]; checklist: string[] };

function CropPicker({ source, crop, onChange, base, suggested }: {
  source: Source; crop: Crop; onChange: (crop: Crop) => void; base: string; suggested?: Evidence;
}) {
  const outline = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const context = outline.current?.getContext('2d');
    if (!context) return;
    context.clearRect(0, 0, 1000, 1000);
    const box = [crop.left * 10, crop.top * 10, (crop.right - crop.left) * 10, (crop.bottom - crop.top) * 10] as const;
    context.fillStyle = 'rgb(4 127 137 / .18)';
    context.fillRect(...box);
    context.strokeStyle = '#087c71';
    context.lineWidth = 12;
    context.strokeRect(...box);
  }, [crop]);
  return <div className="instagram-crop">
    <details>
      <summary>원본에서 자를 영역 보기</summary>
      <p className="subtle">이미지의 왼쪽 위부터 0~100%로 위치를 조정합니다.</p>
      {suggested && <p className="subtle">OCR 추천 위치 · <a href={evidenceLink(suggested, 'instagram')}>{suggested.text.slice(0, 70)}</a></p>}
      <div className="instagram-crop-image">
        <div>
          <img src={`${base}/versions/${source.id}/preview/1`} alt={source.filename} loading="lazy" />
          <canvas ref={outline} width="1000" height="1000" aria-hidden="true" />
        </div>
      </div>
    </details>
    <div className="instagram-crop-values">
      {(Object.keys(cropLabels) as (keyof Crop)[]).map(key => <label key={key}>{cropLabels[key]}(%)
        <input type="number" min="0" max="100" step="0.1" value={crop[key]}
          onChange={event => onChange({ ...crop, [key]: Number(event.currentTarget.value) })} />
      </label>)}
    </div>
  </div>;
}

function ImageSelect({ sources, value, onChange }: { sources: Source[]; value: string; onChange: (id: string) => void }) {
  return <label>원본 이미지
    <select value={value} onChange={event => onChange(event.currentTarget.value)}>
      {!sources.some(item => item.id === value) && <option value={value} disabled>원본을 다시 선택해 주세요</option>}
      {sources.map(item => <option key={item.id} value={item.id}>{item.filename} · 폭 {item.width}px</option>)}
    </select>
  </label>;
}

function PostPreview({ layout, saved, path, card, onCard, dirty }: {
  layout: Layout; saved: Saved | null; path: string; card: number; onCard: (index: number) => void; dirty: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const [failedImage, setFailedImage] = useState('');
  const swipe = useRef<number | null>(null);
  const shown = saved?.layout;
  const index = Math.min(card, (shown?.cards.length ?? 1) - 1);
  const image = saved ? `${path}/cards/${saved.revision_id}/${index}.jpg` : '';
  const long = layout.caption.length > 84 || layout.caption.split('\n').length > 2;
  function move(step: number) {
    if (shown) onCard(Math.max(0, Math.min(shown.cards.length - 1, index + step)));
  }
  return <aside className="instagram-preview" aria-labelledby="instagram-preview-title">
    <h3 id="instagram-preview-title">게시물 미리보기</h3>
    <div className="instagram-phone">
      <div className="instagram-preview-head">
        <strong>교재 마케팅</strong>
        {shown && <span className="subtle" aria-live="polite">{index + 1} / {shown.cards.length}장</span>}
      </div>
      <div className="instagram-frame" onPointerDown={event => { swipe.current = event.clientX; }}
        onPointerCancel={() => { swipe.current = null; }} onPointerUp={event => {
          if (swipe.current === null) return;
          const distance = event.clientX - swipe.current;
          if (Math.abs(distance) >= 36) move(distance < 0 ? 1 : -1);
          swipe.current = null;
        }}>
        {image && failedImage !== image
          ? <img src={image} alt={shown?.cards[index].title || '인스타그램 카드'} draggable={false} onError={() => setFailedImage(image)} />
          : <p className="subtle">{failedImage === image && image ? '이 카드를 표시할 수 없습니다. 원본과 한글 글꼴을 확인해 주세요.' : '미리보기 갱신을 누르면 카드가 표시됩니다.'}</p>}
      </div>
      {shown && <div className="instagram-preview-navigation">
        <button type="button" disabled={index === 0} onClick={() => move(-1)}>이전 카드</button>
        <button type="button" disabled={index === shown.cards.length - 1} onClick={() => move(1)}>다음 카드</button>
      </div>}
      <div className="instagram-preview-copy">
        {dirty && <small className="subtle">카드 이미지를 갱신하려면 편집 내용을 저장해 주세요.</small>}
        <p className="preserve">{layout.caption ? (long && !expanded ? `${layout.caption.split('\n').slice(0, 2).join('\n').slice(0, 84)}…` : layout.caption) : '게시글 본문을 입력해 주세요.'}</p>
        {long && <button type="button" aria-expanded={expanded} onClick={() => setExpanded(value => !value)}>{expanded ? '접기' : '더 보기'}</button>}
        {layout.hashtags && <p className="instagram-tags">{layout.hashtags}</p>}
      </div>
    </div>
  </aside>;
}

export function InstagramWorkspace({ campaignId, request, documentRevision }: {
  campaignId: string; request: RequestApi; documentRevision: string;
}) {
  const base = campaignApi(campaignId);
  const path = `${base}/instagram`;
  const generationPath = `${base}/generation`;
  const [inventory, setInventory] = useState<Inventory>();
  const [layout, setLayout] = useState<Layout>();
  const [saved, setSaved] = useState<Saved | null>(null);
  const [options, setOptions] = useState<GenerationOptions>();
  const [permissionRevision, setPermissionRevision] = useState(0);
  const [provider, setProvider] = useState<'' | 'local' | 'openai'>('');
  const [selected, setSelected] = useState<number[]>([]);
  const [run, setRun] = useState<GenerationRun>();
  const [consent, setConsent] = useState(false);
  const [checks, setChecks] = useState<boolean[]>([]);
  const [reconfirm, setReconfirm] = useState(false);
  const [card, setCard] = useState(0);
  const [review, setReview] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const started = useRef(false);
  const edited = useRef(false);
  const dirty = JSON.stringify(layout) !== JSON.stringify(saved?.layout);

  useEffect(() => {
    const controller = new AbortController();
    void request<Inventory>(path, { signal: controller.signal }).then(value => {
      setInventory(value);
      setLayout(current => {
        if (current && (edited.current || value.saved)) return current;
        return value.saved?.layout ?? value.initial ?? current;
      });
      if (!started.current && (value.saved || value.initial)) {
        setSaved(value.saved);
        started.current = true;
      }
    }).catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)); });
    setChecks([]);
    return () => controller.abort();
  }, [path, request, documentRevision]);

  useEffect(() => {
    const controller = new AbortController();
    if (provider) void request<GenerationOptions>(`${generationPath}/options`, { signal: controller.signal }).then(setOptions)
      .catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)); });
    return () => controller.abort();
  }, [request, generationPath, documentRevision, permissionRevision, provider]);

  useEffect(() => {
    if (!run || !['queued', 'running'].includes(run.status)) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void request<GenerationRun>(`${generationPath}/${run.id}`, { signal: controller.signal }).then(setRun)
        .catch(failure => { if (!controller.signal.aborted) { setRun(undefined); setError(errorMessage(failure)); } });
    }, 800);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [request, generationPath, run]);

  function change(value: Layout) {
    edited.current = true;
    setLayout(value);
    setChecks([]);
    setConsent(false);
  }

  function accept(value: Saved) {
    edited.current = false;
    setSaved(value);
    setLayout(value.layout);
    setChecks([]);
    setReconfirm(false);
    setInventory(current => current ? { ...current, saved: value, outdated: [] } : current);
  }

  async function perform(action: () => Promise<void>) {
    setError('');
    setBusy(true);
    try { await action(); }
    catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function save() {
    if ([...(layout?.cards ?? []), ...(layout?.books ?? [])].some(({ crop }) =>
      crop.right - crop.left < 1 || crop.bottom - crop.top < 1 || crop.left < 0 || crop.top < 0 ||
      crop.right > 100 || crop.bottom > 100)) {
      throw new Error('자를 영역은 0~100% 안에서 가로와 세로를 각각 1% 이상으로 지정해 주세요.');
    }
    const value = await request<Saved>(path, jsonRequest('PUT', { revision_id: saved?.revision_id ?? null, layout, reconfirm }));
    accept(value);
    return value;
  }

  if (!layout || !inventory) return <section className="spaced-section">
    <h2>인스타그램 게시물 만들기</h2>
    <p role="status">{inventory ? '교재 상세 JPG 또는 PNG 파일을 올리면 카드 편집을 시작할 수 있습니다.' : '상세 이미지 소재를 확인하고 있습니다.'}</p>
    <AlertModal message={error} />
  </section>;

  const sources = inventory.sources;
  const versions = new Set([...layout.cards, ...layout.books].map(item => item.version_id));
  const evidence = options?.sources.filter(item => versions.has(item.version_id)) ?? [];
  const allowed = new Set(options?.external_source_ids ?? []);
  const picked = selected.filter(id => evidence.some(item => item.revision_id === id) && (provider !== 'openai' || allowed.has(id)));
  const pending = run?.status === 'queued' || run?.status === 'running';
  const matching = run?.provider === provider && run?.base_revision_id === saved?.revision_id && !dirty && !inventory.outdated.length
    && run?.context.sources.length === picked.length && run.context.sources.every(item => picked.includes(item.revision_id));
  const changeCard = (index: number, value: Card) => change({ ...layout, cards: layout.cards.map((item, at) => at === index ? value : item) });
  const changeBook = (index: number, value: Book) => change({ ...layout, books: layout.books.map((item, at) => at === index ? value : item) });

  function moveCard(index: number, direction: number) {
    const cards = [...layout!.cards];
    const next = index + direction;
    [cards[index], cards[next]] = [cards[next], cards[index]];
    change({ ...layout!, cards });
    setCard(next);
  }

  return <section className="spaced-section" aria-labelledby="instagram-title">
    <h2 id="instagram-title">인스타그램 게시물 만들기</h2>
    <p className="subtle">교재 상세 이미지에서 카드 소재를 골라 편집하고 게시글 본문과 해시태그를 함께 준비합니다.</p>
    <AlertModal title="인스타그램 게시물 작업" message={error} />
    {!!inventory.outdated.length && <div className="status-message" role="status">
      {inventory.outdated.map(issue => <p key={issue}>{issue}</p>)}
      <label className="check"><input type="checkbox" checked={reconfirm} onChange={event => setReconfirm(event.currentTarget.checked)} />현재 원문과 문구를 다시 대조했습니다</label>
    </div>}
    <div className="instagram-layout">
      <div className="instagram-editor">
        <fieldset disabled={busy} className="instagram-fields">
          <legend>교재별 정보 확인</legend>
          <p className="subtle">같은 이름의 상세 이미지는 해상도가 높은 파일을 기본으로 사용합니다. 어휘 수는 그 교재 원문에서 확인한 뒤 입력해 주세요.</p>
          {layout.books.map((book, index) => {
            const source = sources.find(item => item.id === book.version_id);
            const counts = source?.evidence.filter(item => /\d/.test(item.text) || book.evidence_ids.includes(item.revision_id)) ?? [];
            return <details className="instagram-item" key={index}>
              <summary>{book.title || '교재명 입력'} <small>{book.reviewed ? '확인됨' : '확인 필요'}</small></summary>
              <div className="form-stack">
                <ImageSelect sources={sources} value={book.version_id} onChange={id => {
                  const next = sources.find(item => item.id === id);
                  if (next) changeBook(index, next.book);
                }} />
                {source && <>
                  <button type="button" onClick={() => changeBook(index, source.book)}>현재 교재 추천값 다시 적용</button>
                  <CropPicker base={base} source={source} crop={book.crop} onChange={crop => changeBook(index, { ...book, crop, reviewed: false })} />
                </>}
                <label>교재명<input maxLength={50} value={book.title} onChange={event => changeBook(index, { ...book, title: event.currentTarget.value, reviewed: false })} /></label>
                <div className="instagram-crop-values">
                  <label>대상<input maxLength={30} value={book.audience} onChange={event => changeBook(index, { ...book, audience: event.currentTarget.value, reviewed: false })} /></label>
                  <label>어휘 수<input type="number" min="1" max="99999" value={book.count ?? ''}
                    onChange={event => changeBook(index, { ...book, count: Number(event.currentTarget.value) || null, reviewed: false })} /></label>
                </div>
                <label>수치 원문 발췌<select value={book.evidence_ids[0] ?? ''} onChange={event => {
                  const id = Number(event.currentTarget.value);
                  changeBook(index, { ...book, evidence_ids: id ? [id] : [], reviewed: false });
                }}>
                  <option value="">이미지에서 직접 확인</option>
                  {counts.map(item => <option key={item.revision_id} value={item.revision_id}>{item.text.slice(0, 105)}</option>)}
                </select></label>
                {counts.filter(item => book.evidence_ids.includes(item.revision_id)).map(item =>
                  <a key={item.revision_id} href={evidenceLink(item, 'instagram')}>원문 위치 열기 · {item.text.slice(0, 75)}</a>)}
                <label className="check"><input type="checkbox" checked={book.reviewed}
                  onChange={event => changeBook(index, { ...book, reviewed: event.currentTarget.checked })} />이 교재의 원문과 정보를 대조했습니다</label>
                <button type="button" onClick={() => change({ ...layout, books: layout.books.filter((_, at) => at !== index) })}>비교에서 교재 빼기</button>
              </div>
            </details>;
          })}
          {sources.some(item => !layout.books.some(book => book.version_id === item.id)) && layout.books.length < 6 && <label>비교할 교재 추가
            <select value="" onChange={event => {
              const source = sources.find(item => item.id === event.currentTarget.value);
              if (source) change({ ...layout, books: [...layout.books, source.book] });
            }}>
              <option value="">이미지 선택</option>
              {sources.filter(item => !layout.books.some(book => book.version_id === item.id)).map(item =>
                <option key={item.id} value={item.id}>{item.filename}</option>)}
            </select>
          </label>}
        </fieldset>

        <fieldset disabled={busy} className="instagram-fields">
          <legend>카드 편집</legend>
          {layout.cards.map((item, index) => {
            const source = sources.find(value => value.id === item.version_id);
            return <details className="instagram-item" key={index}>
              <summary>{index + 1}. {item.title || roles[item.role]}</summary>
              <div className="form-stack">
                <label>카드 구성<select value={item.role} onChange={event => {
                  const role = event.currentTarget.value as Role;
                  changeCard(index, { ...item, role, crop: source?.regions[role].crop ?? item.crop });
                }}>{(Object.keys(roles) as Role[]).map(role => <option key={role} value={role}>{roles[role]}</option>)}</select></label>
                <label>제목<input maxLength={54} value={item.title} onChange={event => changeCard(index, { ...item, title: event.currentTarget.value })} /></label>
                <label>설명<textarea maxLength={130} rows={2} value={item.text}
                  onChange={event => changeCard(index, { ...item, text: event.currentTarget.value })} /></label>
                <ImageSelect sources={sources} value={item.version_id} onChange={id => {
                  const next = sources.find(value => value.id === id);
                  if (next) changeCard(index, { ...item, version_id: id, crop: next.regions[item.role].crop });
                }} />
                {source && <>
                  <button type="button" onClick={() => changeCard(index, { ...item, crop: source.regions[item.role].crop })}>현재 추천 영역 다시 적용</button>
                  <CropPicker base={base} source={source} crop={item.crop} suggested={source.evidence.find(value =>
                    value.revision_id === source.regions[item.role].evidence_id)} onChange={crop => changeCard(index, { ...item, crop })} />
                </>}
                <div className="actions">
                  <button type="button" disabled={index === 0} onClick={() => moveCard(index, -1)}>위로 이동</button>
                  <button type="button" disabled={index === layout.cards.length - 1} onClick={() => moveCard(index, 1)}>아래로 이동</button>
                  <button type="button" disabled={layout.cards.length === 1}
                    onClick={() => change({ ...layout, cards: layout.cards.filter((_, at) => at !== index) })}>카드 빼기</button>
                </div>
              </div>
            </details>;
          })}
          {!!sources.length && layout.cards.length < 4 && <button type="button" onClick={() => change({
            ...layout, cards: [...layout.cards, { role: 'cover', version_id: sources[0].id, crop: sources[0].regions.cover.crop, title: '', text: '' }],
          })}>카드 추가</button>}
          <label>게시글 본문<textarea rows={5} maxLength={1500} value={layout.caption}
            onChange={event => change({ ...layout, caption: event.currentTarget.value })} /></label>
          <label>해시태그<input maxLength={250} placeholder="#교재명 #국어어휘 #중등국어" value={layout.hashtags}
            onChange={event => change({ ...layout, hashtags: event.currentTarget.value })} /></label>
          <div className="actions">
            <button type="button" className="primary" onClick={() => void perform(async () => { await save(); })}>미리보기 갱신</button>
            <a className="button instagram-preview-link" href="#instagram-preview-title">미리보기로 이동</a>
          </div>
        </fieldset>

        <details className="instagram-item">
          <summary>AI로 카드 문구·본문·해시태그 제안받기</summary>
          <fieldset disabled={busy || pending} className="instagram-fields">
            <legend>AI에 보낼 근거 선택</legend>
            <label>사용할 AI<select value={provider} onChange={event => {
              setProvider(event.currentTarget.value as typeof provider);
              setConsent(false);
              setSelected([]);
            }}>
              <option value="">AI 선택</option><option value="local">PC 로컬 모델(Qwen)</option><option value="openai">GPT</option>
            </select></label>
            {provider && options && <div className="selection-list instagram-evidence">
              {evidence.length ? evidence.map(item => <div key={item.revision_id}>
                <label className="check"><input type="checkbox" checked={picked.includes(item.revision_id)}
                  disabled={(provider === 'openai' && !allowed.has(item.revision_id)) || (picked.length >= 10 && !picked.includes(item.revision_id))}
                  onChange={event => {
                    setSelected(event.currentTarget.checked ? [...picked, item.revision_id] : picked.filter(id => id !== item.revision_id));
                    setConsent(false);
                  }} /><span>{item.text.slice(0, 150)} <small>{item.filename}</small></span></label>
                {provider === 'openai' && !allowed.has(item.revision_id) && <ExternalPermission campaignId={campaignId} request={request}
                  kind="source" revisionId={item.revision_id} label="이 발췌" onChange={() => setPermissionRevision(value => value + 1)} />}
              </div>) : <p className="subtle">올린 자료에서 이미지를 근거로 사용한 뒤 발췌를 선택해 주세요.</p>}
            </div>}
            {provider === 'openai' && options && !options.external.available && <p className="subtle">설정에서 사용할 GPT 연결을 확인해 주세요.</p>}
            <button type="button" disabled={!provider || !picked.length || (provider === 'openai' && !options?.external.available)}
              onClick={() => void perform(async () => {
                const value = dirty || !saved || reconfirm ? await save() : saved;
                setRun(await request<GenerationRun>(`${path}/generation`, jsonRequest('POST', {
                  provider, source_ids: picked, revision_id: value.revision_id,
                })));
                setConsent(false);
              })}>요청 미리보기</button>
          </fieldset>
          {run?.status === 'preview' && <div className="form-stack">
            <p>{run.context.external_account_label ? `${run.context.external_account_label} · ` : ''}{run.model}</p>
            {run.provider === 'openai' ? <>
              <details className="instagram-request"><summary>전송 내용 전체 보기</summary>
                {run.external_messages?.map((message, index) => <pre key={index}>{message.content}</pre>)}
              </details>
              <label className="check"><input type="checkbox" checked={consent} onChange={event => setConsent(event.currentTarget.checked)} />
                이 요청에 표시된 발췌와 입력의 GPT 전송에 동의합니다</label>
            </> : <p className="subtle">선택한 발췌 {run.context.sources.length}개를 이 PC에서 처리합니다.</p>}
            {!matching && <p className="subtle">편집본, 모델 또는 발췌가 변경되었습니다. 요청 미리보기를 다시 열어 주세요.</p>}
            <button type="button" className="primary" disabled={busy || !matching || (run.provider === 'openai' && !consent)}
              onClick={() => void perform(async () => {
                setRun(await request<GenerationRun>(`${generationPath}/${run.id}/start`, jsonRequest('POST', {
                  external_confirmation: run.provider === 'openai' ? run.external_payload_digest : null,
                })));
                setConsent(false);
              })}>{run.provider === 'openai' ? '동의하고 GPT에 보내기' : 'PC에서 제안 시작'}</button>
          </div>}
          {pending && <div className="actions"><span role="status">문구를 작성하는 중입니다.</span><button type="button" disabled={busy}
            onClick={() => void perform(async () => { setRun(await request<GenerationRun>(`${generationPath}/${run.id}/cancel`, { method: 'POST' })); })}>요청 취소</button></div>}
          {run?.error && <p role="status" className="error-text">{run.error}</p>}
          {run?.status === 'succeeded' && run.result?.fields && <div className="form-stack">
            <p>AI 제안</p>
            {Object.entries(run.result.fields).map(([key, value]) => <p className="preserve" key={key}>{value}</p>)}
            {run.context.sources.filter(item => run.result?.citations.includes(item.revision_id)).map(item =>
              <a key={item.revision_id} href={evidenceLink(item, 'instagram')}>{item.filename} · 인용 원문 보기</a>)}
            <button type="button" disabled={busy || !matching || !!run.applied_revision_id}
              onClick={() => void perform(async () => {
                await request(`${generationPath}/${run.id}/apply`, jsonRequest('POST', { expected_revision_id: saved?.revision_id }));
                const value = await request<Inventory>(path);
                if (value.saved) accept(value.saved);
                setInventory(value);
                setRun({ ...run, applied_revision_id: value.saved?.revision_id ?? null });
              })}>이 문구로 바꾸기</button>
          </div>}
        </details>

        <details className="instagram-item" open={review} onToggle={event => setReview(event.currentTarget.open)}>
          <summary>검토하고 내려받기</summary>
          <div className="form-stack">
            {inventory.checklist.map((item, index) => <label className="check" key={item}><input type="checkbox"
              checked={!!checks[index]} onChange={event => {
                const next = [...checks];
                next[index] = event.currentTarget.checked;
                setChecks(next);
              }} />{item}</label>)}
            <div className="actions">
              <button type="button" className="primary" disabled={!saved || dirty || busy || !!inventory.outdated.length ||
                !inventory.checklist.every((_, index) => checks[index])} onClick={() => void perform(async () => {
                  const blob = await request<Blob>(`${path}/export`, jsonRequest('POST', { revision_id: saved?.revision_id, reviewed: true }));
                  downloadBlob(blob, 'instagram-feed.zip');
                })}>카드·본문·해시태그 ZIP</button>
              <button type="button" disabled={!layout.caption.trim()} onClick={() => void perform(async () => {
                await navigator.clipboard.writeText(layout.caption);
              })}>본문 복사</button>
              <button type="button" disabled={!layout.hashtags.trim()} onClick={() => void perform(async () => {
                await navigator.clipboard.writeText(layout.hashtags);
              })}>해시태그 복사</button>
              {saved && !dirty && !inventory.outdated.length && <a className="button"
                href={`${path}/cards/${saved.revision_id}/${Math.min(card, saved.layout.cards.length - 1)}.jpg`}
                download={`instagram-${Math.min(card + 1, saved.layout.cards.length)}.jpg`}>현재 카드 JPG</a>}
            </div>
          </div>
        </details>
      </div>
      <PostPreview layout={layout} saved={saved} path={path} card={card} onCard={setCard} dirty={dirty} />
    </div>
  </section>;
}
