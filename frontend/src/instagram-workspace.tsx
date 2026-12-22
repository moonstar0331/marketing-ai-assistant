import { useEffect, useRef, useState, type ReactNode } from 'react';
import { campaignApi, errorMessage, jsonRequest, type RequestApi } from './api';
import { evidenceLink, type Evidence, type GenerationOptions, type GenerationRun } from './editorial-types';
import { ExternalPermission } from './external-permission';
import { downloadBlob } from './launch-package';
import { AlertModal } from './modal';
import './instagram.css';

const roles = { cover: '교재 소개', comparison: '교재 비교', example: '본문 미리보기', supplement: '워크북·부록' } as const;
type Role = keyof typeof roles;
const backgrounds = { blue: '파랑', purple: '보라', red: '로즈', green: '초록', sand: '샌드' } as const;
type Background = keyof typeof backgrounds;
const cropLabels = { left: '왼쪽', top: '위', right: '오른쪽', bottom: '아래' } as const;
type Crop = Record<keyof typeof cropLabels, number>;
type CardDesign = { font_family: string; description_family: string | null; title_weight: 'regular' | 'bold'; title_scale: number;
  description_scale: number; alignment: 'center' | 'left' | 'right'; image_layout: 'standard' | 'large' | 'inset';
  background: Background | null; title_color: string | null; description_color: string | null; image_frame: 'none' | 'line' | 'paper' };
const defaultDesign: CardDesign = { font_family: 'sans', title_weight: 'bold', title_scale: 100,
  description_scale: 100, alignment: 'center', image_layout: 'standard', description_family: null,
  background: null, title_color: null, description_color: null, image_frame: 'none' };
type InstalledFont = { id: string; label: string };
type DesignOptions = { fonts: InstalledFont[]; cover_colors: Record<Background, { title: string; description: string }>;
  interior_color: string };
type Card = { role: Role; version_id: string; crop: Crop; secondary_crop?: Crop | null; title: string; text: string; design?: CardDesign };
type Book = { version_id: string; crop: Crop; title: string; audience: string; count: number | null; evidence_ids: number[];
  reviewed: boolean; description: string };
type Layout = { cards: Card[]; books: Book[]; caption: string; hashtags: string; scan_source_ids: number[];
  series_title: string; kicker: string; publisher: string; background: Background | 'auto'; suggested_background: Background;
  background_style: 'gradient' | 'solid' };
type Saved = { id: string; revision_id: number; layout: Layout; citations: number[] };
type Source = {
  id: string; filename: string; width: number; height: number; book: Book; approved: boolean;
  regions: Record<Role, { crop: Crop; secondary_crop?: Crop; evidence_id: number | null }>; evidence: Evidence[];
};
type Inventory = { sources: Source[]; initial: Layout | null; saved: Saved | null; outdated: string[];
  scanning: boolean; suggestion_id: string | null; suggestion_sources: Evidence[]; card_limit: number };

function FontOptions({ fonts, selected }: { fonts: InstalledFont[]; selected: string | null }) {
  return <>
    <option value="sans">고딕체</option><option value="serif">명조체</option>
    {selected?.startsWith('font-') && !fonts.some(font => font.id === selected) &&
      <option value={selected}>설치 글꼴을 찾을 수 없어 기본 글꼴 사용</option>}
    {!!fonts.length && <optgroup label="설치된 한글 글꼴">
      {fonts.map(font => <option key={font.id} value={font.id}>{font.label}</option>)}
    </optgroup>}
  </>;
}

function TextColor({ label, value, fallback, onChange }: {
  label: string; value: string | null; fallback: string; onChange: (color: string | null) => void;
}) {
  return <div className="instagram-text-color">
    <label>{label}<input type="color" value={value ?? fallback} onChange={event => onChange(event.currentTarget.value)} /></label>
    <button className="ghost" type="button" disabled={!value} aria-label={`${label} 기본값 사용`} onClick={() => onChange(null)}>기본색</button>
  </div>;
}

function DesignControls({ design, options, cover, background, onChange }: {
  design: CardDesign; options?: DesignOptions; cover: boolean; background: Background; onChange: (design: CardDesign) => void;
}) {
  const fonts = options?.fonts ?? [];
  const baseColor = options?.interior_color ?? '#13294c';
  const colors = cover ? options?.cover_colors[design.background ?? background] : undefined;
  return <details className="instagram-item">
    <summary>글꼴과 디자인</summary>
    <div className="instagram-design-controls">
      <label>제목 글꼴<select value={design.font_family} onChange={event => onChange({ ...design, font_family: event.currentTarget.value })}>
        <FontOptions fonts={fonts} selected={design.font_family} />
      </select></label>
      <label>설명 글꼴<select value={design.description_family ?? ''}
        onChange={event => onChange({ ...design, description_family: event.currentTarget.value || null })}>
        <option value="">제목과 같은 글꼴</option>
        <FontOptions fonts={fonts} selected={design.description_family} />
      </select></label>
      <label>제목 굵기<select value={design.title_weight} onChange={event => onChange({ ...design, title_weight: event.currentTarget.value as CardDesign['title_weight'] })}>
        <option value="regular">보통</option><option value="bold">굵게</option>
      </select></label>
      <label><span>제목 크기 <small className="subtle">{design.title_scale}%</small></span>
        <input type="range" min="70" max="140" step="5" value={design.title_scale}
          onChange={event => onChange({ ...design, title_scale: event.currentTarget.valueAsNumber })} />
      </label>
      <label><span>설명 크기 <small className="subtle">{design.description_scale}%</small></span>
        <input type="range" min="70" max="140" step="5" value={design.description_scale}
          onChange={event => onChange({ ...design, description_scale: event.currentTarget.valueAsNumber })} />
      </label>
      <label>문구 정렬<select value={design.alignment} onChange={event => onChange({ ...design, alignment: event.currentTarget.value as CardDesign['alignment'] })}>
        <option value="center">가운데</option><option value="left">왼쪽</option><option value="right">오른쪽</option>
      </select></label>
      <TextColor label="제목 색상" value={design.title_color} fallback={colors?.title ?? baseColor}
        onChange={title_color => onChange({ ...design, title_color })} />
      <TextColor label="설명 색상" value={design.description_color} fallback={colors?.description ?? baseColor}
        onChange={description_color => onChange({ ...design, description_color })} />
      <label>이 카드 배경색<select value={design.background ?? ''}
        onChange={event => onChange({ ...design, background: (event.currentTarget.value || null) as CardDesign['background'] })}>
        <option value="">공통 배경색 사용</option>
        {Object.entries(backgrounds).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      <label>이미지 배치<select value={design.image_layout} onChange={event => onChange({ ...design, image_layout: event.currentTarget.value as CardDesign['image_layout'] })}>
        <option value="standard">기본</option><option value="large">크게</option><option value="inset">여백 넓게</option>
      </select></label>
      <label>이미지 테두리<select value={design.image_frame} onChange={event => onChange({ ...design, image_frame: event.currentTarget.value as CardDesign['image_frame'] })}>
        <option value="none">없음</option><option value="line">윤곽선</option><option value="paper">밝은 액자</option>
      </select></label>
    </div>
    <button type="button" className="ghost instagram-design-reset" onClick={() => onChange(defaultDesign)}>기본 디자인으로 되돌리기</button>
  </details>;
}

function CropPicker({ source, crop, onChange, base, suggested, label = '원본에서 자를 영역 보기' }: {
  source: Source; crop: Crop; onChange: (crop: Crop) => void; base: string; suggested?: Evidence; label?: string;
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
      <summary>{label}</summary>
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

function ImageSelect({ sources, value, onChange, label = '원본 이미지' }: {
  sources: Source[]; value: string; onChange: (id: string) => void; label?: string;
}) {
  return <label>{label}
    <select value={value} onChange={event => onChange(event.currentTarget.value)}>
      {!sources.some(item => item.id === value) && <option value={value} disabled>원본을 다시 선택해 주세요</option>}
      {sources.map(item => <option key={item.id} value={item.id}>{item.filename} · 폭 {item.width}px</option>)}
    </select>
  </label>;
}

function PostPreview({ layout, shown, imageBase, card, onCard, dirty, children }: {
  layout: Layout; shown: Layout | null; imageBase: string; card: number; onCard: (index: number) => void; dirty: boolean; children: ReactNode;
}) {
  const [expanded, setExpanded] = useState(false);
  const [failedImage, setFailedImage] = useState('');
  const swipe = useRef<number | null>(null);
  const index = Math.min(card, (shown?.cards.length ?? 1) - 1);
  const image = imageBase ? `${imageBase}/${index}.jpg` : '';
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
          : <p className="subtle">{failedImage === image && image ? '이 카드를 표시할 수 없습니다. 원본과 한글 글꼴을 확인해 주세요.' : '스캔이 끝나면 추천 카드가 표시됩니다.'}</p>}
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
    {children}
  </aside>;
}

export function InstagramWorkspace({ campaignId, request, documentRevision }: {
  campaignId: string; request: RequestApi; documentRevision: string;
}) {
  const base = campaignApi(campaignId);
  const path = `${base}/instagram`;
  const generationPath = `${base}/generation`;
  const [inventory, setInventory] = useState<Inventory>();
  const [designOptions, setDesignOptions] = useState<DesignOptions>();
  const [layout, setLayout] = useState<Layout>();
  const [saved, setSaved] = useState<Saved | null>(null);
  const [options, setOptions] = useState<GenerationOptions>();
  const [permissionRevision, setPermissionRevision] = useState(0);
  const [provider, setProvider] = useState<'' | 'local' | 'openai'>('');
  const [selected, setSelected] = useState<number[] | null>(null);
  const [run, setRun] = useState<GenerationRun>();
  const [consent, setConsent] = useState(false);
  const [reconfirm, setReconfirm] = useState(false);
  const [fromSuggestion, setFromSuggestion] = useState(false);
  const [card, setCard] = useState(0);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const started = useRef(false);
  const edited = useRef(false);
  const dirty = JSON.stringify(layout) !== JSON.stringify(saved?.layout);
  const useSuggestionPreview = !saved || fromSuggestion;

  useEffect(() => {
    const controller = new AbortController();
    void request<DesignOptions>(`${path}/design-options`, { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setDesignOptions(result); })
      .catch(() => { if (!controller.signal.aborted) setDesignOptions(undefined); });
    return () => controller.abort();
  }, [path, request]);

  useEffect(() => {
    const controller = new AbortController();
    void request<Inventory>(path, { signal: controller.signal }).then(value => {
      if (controller.signal.aborted) return;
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
    setConsent(false);
  }

  function accept(value: Saved) {
    edited.current = false;
    setSaved(value);
    setLayout(value.layout);
    setReconfirm(false);
    setFromSuggestion(false);
    setInventory(current => current ? { ...current, saved: value, outdated: [] } : current);
  }

  async function perform(action: () => Promise<void>) {
    setError('');
    setMessage('');
    setBusy(true);
    try { await action(); }
    catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function save() {
    const areas = [...(layout?.cards.flatMap(item => item.secondary_crop ? [item.crop, item.secondary_crop] : [item.crop]) ?? []),
      ...(layout?.books.map(item => item.crop) ?? [])];
    if (areas.some(crop =>
      crop.right - crop.left < 1 || crop.bottom - crop.top < 1 || crop.left < 0 || crop.top < 0 ||
      crop.right > 100 || crop.bottom > 100)) {
      throw new Error('자를 영역은 0~100% 안에서 가로와 세로를 각각 1% 이상으로 지정해 주세요.');
    }
    const value = await request<Saved>(path, jsonRequest('PUT', {
      revision_id: saved?.revision_id ?? null, layout, reconfirm, from_suggestion: fromSuggestion,
    }));
    accept(value);
    return value;
  }

  function downloadVersion() {
    return !saved || dirty || fromSuggestion || reconfirm ? save() : Promise.resolve(saved);
  }

  if (!layout || !inventory) return <section className="spaced-section">
    <h2>인스타그램 게시물 만들기</h2>
    <p role="status">{!inventory || inventory.scanning ? '자료를 읽고 카드 이미지, 게시글 본문, 해시태그를 준비하고 있습니다.'
      : '교재 상세 JPG 또는 PNG를 올리면 스캔한 내용을 바탕으로 게시물을 제안합니다.'}</p>
    <AlertModal message={error} />
  </section>;

  const sources = inventory.sources;
  const versions = new Set([...layout.cards, ...layout.books].map(item => item.version_id));
  const evidence = options?.sources.filter(item => versions.has(item.version_id) || layout.scan_source_ids.includes(item.revision_id)) ?? [];
  const allowed = new Set(options?.external_source_ids ?? []);
  const picked = (selected ?? layout.scan_source_ids).filter(id => evidence.some(item => item.revision_id === id)
    && (provider !== 'openai' || allowed.has(id)));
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
    <p className="subtle">자료를 스캔해 카드 이미지, 게시글 본문, 해시태그를 함께 제안합니다. 제안을 그대로 내려받거나 편집할 수 있습니다.</p>
    <AlertModal title="인스타그램 게시물 작업" message={error} />
    {inventory.scanning && <p role="status" className="subtle">새 자료를 읽고 게시물 제안을 갱신하고 있습니다.</p>}
    {inventory.initial && <div className="instagram-scan-status">
      {useSuggestionPreview && <span role="status">{inventory.suggestion_sources.length ? '스캔한 내용을 바탕으로 초안을 만들었습니다.'
        : '읽을 수 있는 문구가 적어 이미지와 파일명으로 기본안을 만들었습니다.'}</span>}
      {!!inventory.suggestion_sources.length && useSuggestionPreview && <details>
        <summary>제안에 사용한 원문</summary>
        <ul className="plain-list">{inventory.suggestion_sources.map(item => <li key={item.revision_id}>
          <a href={evidenceLink(item, 'instagram')}>{item.filename} · {item.text.slice(0, 72)}</a>
        </li>)}</ul>
      </details>}
      {JSON.stringify(inventory.initial) !== JSON.stringify(layout) && <button type="button" disabled={busy}
          onClick={() => {
            if (!inventory.initial) return;
            change(inventory.initial);
            setFromSuggestion(true);
            setSelected(null);
            setCard(0);
          }}>최신 스캔 제안으로 바꾸기</button>}
    </div>}
    {!!inventory.outdated.length && !fromSuggestion && <div className="status-message" role="status">
      {inventory.outdated.map(issue => <p key={issue}>{issue}</p>)}
      <label className="check"><input type="checkbox" checked={reconfirm} onChange={event => setReconfirm(event.currentTarget.checked)} />현재 원문과 문구를 다시 대조했습니다</label>
    </div>}
    <div className="instagram-layout">
      <PostPreview layout={layout} shown={useSuggestionPreview ? inventory.initial : saved?.layout ?? null}
        imageBase={useSuggestionPreview ? (inventory.suggestion_id ? `${path}/suggestions/${inventory.suggestion_id}` : '')
          : `${path}/cards/${saved?.revision_id}`} card={card} onCard={setCard}
        dirty={useSuggestionPreview ? JSON.stringify(layout) !== JSON.stringify(inventory.initial) : dirty}>
        <div className="actions instagram-downloads" role="group" aria-label="게시물 내려받기와 복사">
          <button type="button" className="primary" disabled={busy} onClick={() => void perform(async () => {
            const version = await downloadVersion();
            const blob = await request<Blob>(`${path}/export`, jsonRequest('POST', { revision_id: version.revision_id }));
            downloadBlob(blob, 'instagram-feed.zip');
          })}>카드·본문·해시태그 ZIP</button>
          <button type="button" disabled={busy || !layout.caption.trim()} onClick={() => void perform(async () => {
            await navigator.clipboard.writeText(layout.caption);
            setMessage('게시글 본문을 복사했습니다.');
          })}>본문 복사</button>
          <button type="button" disabled={busy || !layout.hashtags.trim()} onClick={() => void perform(async () => {
            await navigator.clipboard.writeText(layout.hashtags);
            setMessage('해시태그를 복사했습니다.');
          })}>해시태그 복사</button>
          <button type="button" disabled={busy} onClick={() => void perform(async () => {
            const version = await downloadVersion();
            const index = Math.min(card, version.layout.cards.length - 1);
            const blob = await request<Blob>(`${path}/cards/${version.revision_id}/${index}.jpg?download=true`);
            downloadBlob(blob, `instagram-${index + 1}.jpg`);
          })}>현재 카드 JPG</button>
        </div>
        {message && <p className="subtle" role="status">{message}</p>}
      </PostPreview>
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
                <label>비교 카드 설명<input maxLength={65} value={book.description}
                  onChange={event => changeBook(index, { ...book, description: event.currentTarget.value })} /></label>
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
          <legend>카드 편집 · {layout.cards.length} / {inventory.card_limit}장</legend>
          <label>배경 색상<select value={layout.background}
            onChange={event => change({ ...layout, background: event.currentTarget.value as Layout['background'] })}>
            <option value="auto">표지 색상에 맞춤 · {backgrounds[layout.suggested_background]}</option>
            {(Object.entries(backgrounds) as [Background, string][]).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select></label>
          <label>배경 표현<select value={layout.background_style}
            onChange={event => change({ ...layout, background_style: event.currentTarget.value as Layout['background_style'] })}>
            <option value="gradient">그라데이션</option><option value="solid">단색</option>
          </select></label>
          <details className="instagram-item">
            <summary>카드 공통 표기</summary>
            <div className="form-stack">
              <label>시리즈명<input maxLength={54} value={layout.series_title} onChange={event => change({ ...layout, series_title: event.currentTarget.value })} /></label>
              <label>상단 짧은 문구<input maxLength={40} value={layout.kicker} onChange={event => change({ ...layout, kicker: event.currentTarget.value })} /></label>
              <label>출판사 표기<input maxLength={30} value={layout.publisher} onChange={event => change({ ...layout, publisher: event.currentTarget.value })} /></label>
            </div>
          </details>
          {layout.cards.map((item, index) => {
            const source = sources.find(value => value.id === item.version_id);
            return <details className="instagram-item" key={index}>
              <summary>{index + 1}. {item.title || roles[item.role]}</summary>
              <div className="form-stack">
                <label>카드 구성<select value={item.role} onChange={event => {
                  const role = event.currentTarget.value as Role;
                  const region = source?.regions[role];
                  changeCard(index, { ...item, role, crop: region?.crop ?? item.crop, secondary_crop: region?.secondary_crop ?? null });
                }}>{(Object.keys(roles) as Role[]).map(role => <option key={role} value={role}>{roles[role]}</option>)}</select></label>
                <label>제목<textarea maxLength={54} rows={2} value={item.title}
                  onChange={event => changeCard(index, { ...item, title: event.currentTarget.value })} /></label>
                <label>설명<textarea maxLength={130} rows={2} value={item.text}
                  onChange={event => changeCard(index, { ...item, text: event.currentTarget.value })} /></label>
                <DesignControls design={item.design ?? defaultDesign} options={designOptions} cover={item.role === 'cover'}
                  background={layout.background === 'auto' ? layout.suggested_background : layout.background} onChange={design => {
                    changeCard(index, { ...item, design });
                    setCard(index);
                  }} />
                <ImageSelect sources={sources} value={item.version_id} label={item.role === 'comparison' ? '비교 근거 이미지' : undefined}
                  onChange={id => {
                  const next = sources.find(value => value.id === id);
                  if (next) changeCard(index, { ...item, version_id: id, crop: next.regions[item.role].crop,
                    secondary_crop: next.regions[item.role].secondary_crop ?? null });
                }} />
                {item.role === 'comparison' ? <p className="subtle">비교 카드의 표지는 교재별 정보 확인에서 조정할 수 있습니다.</p> : <>
                  {source && <>
                    <button type="button" onClick={() => changeCard(index, { ...item, crop: source.regions[item.role].crop,
                      secondary_crop: source.regions[item.role].secondary_crop ?? null })}>현재 추천 영역 다시 적용</button>
                    <CropPicker base={base} source={source} crop={item.crop}
                      label={item.secondary_crop ? '워크북에서 자를 영역 보기' : undefined}
                      suggested={source.evidence.find(value => value.revision_id === source.regions[item.role].evidence_id)}
                      onChange={crop => changeCard(index, { ...item, crop })} />
                    {item.secondary_crop && <CropPicker base={base} source={source} crop={item.secondary_crop}
                      label="미니북에서 자를 영역 보기" onChange={crop => changeCard(index, { ...item, secondary_crop: crop })} />}
                  </>}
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
          {!!sources.length && <button type="button" disabled={layout.cards.length >= inventory.card_limit} onClick={() => {
            const next: Card = { role: 'cover', version_id: sources[0].id, crop: sources[0].regions.cover.crop, title: '', text: '' };
            change({ ...layout, cards: [...layout.cards, next] });
            setCard(layout.cards.length);
          }}>카드 추가</button>}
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
              setSelected(null);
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

      </div>
    </div>
  </section>;
}
