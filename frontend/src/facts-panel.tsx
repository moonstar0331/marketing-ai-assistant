import { useEffect, useState, type FormEvent } from 'react';
import { AlertModal } from './modal';
import { campaignApi, campaignLink, errorMessage, jsonRequest, quickLink, type RequestApi } from './api';
import { evidenceLink, type ContentIndex, type Fact } from './editorial-types';
import { GenerationPanel } from './generation-panel';
import { FactChangesPanel } from './fact-changes';
import { sourceLabel } from './source-viewer';

const statusLabels = { unreviewed: '확인 전', needs_review: '확인 필요', confirmed: '확인 완료' };
const launchFields = ['book_title', 'edition', 'grade', 'release', 'contents', 'items'];

export function FactsPanel({ campaignId, request, quickTool, documentRevision, onLaunch }: {
  campaignId: string; request: RequestApi; quickTool?: string; documentRevision?: string; onLaunch?: () => void;
}) {
  const [facts, setFacts] = useState<Fact[]>([]);
  const [content, setContent] = useState<ContentIndex>();
  const [error, setError] = useState('');
  const [saved, setSaved] = useState('');
  const [reviewer, setReviewer] = useState('');
  const [followUp, setFollowUp] = useState('');
  const [showQuestion, setShowQuestion] = useState(() => new URLSearchParams(window.location.search).has('followup'));
  const [saving, setSaving] = useState(false);
  const path = campaignApi(campaignId);
  const selectedField = new URLSearchParams(window.location.search).get('field');
  const firstField = selectedField ?? (facts.find(item => item.state === 'needs_review' && item.candidates.length)
    ?? facts.find(item => item.state === 'unreviewed' && item.candidates.length))?.field;

  useEffect(() => {
    const controller = new AbortController();
    void request<Fact[]>(`${path}/facts`, { signal: controller.signal }).then(items => {
      if (!controller.signal.aborted) setFacts(items);
    }).catch(error => { if (!controller.signal.aborted) setError(errorMessage(error)); });
    return () => controller.abort();
  }, [path, request, documentRevision]);
  useEffect(() => {
    if (quickTool && !showQuestion) return;
    const controller = new AbortController();
    void request<ContentIndex>(`${path}/content`, { signal: controller.signal }).then(value => {
      if (!controller.signal.aborted) setContent(value);
    }).catch(error => { if (!controller.signal.aborted) setError(errorMessage(error)); });
    return () => controller.abort();
  }, [path, quickTool, request, showQuestion]);
  useEffect(() => {
    if (content && window.location.hash === '#follow-up-title') document.getElementById('follow-up-title')?.scrollIntoView();
  }, [content]);

  async function confirm(event: FormEvent<HTMLFormElement>, fact: Fact) {
    event.preventDefault();
    setError('');
    setSaved('');
    setSaving(true);
    const data = new FormData(event.currentTarget);
    try {
      await request<Fact>(`${path}/facts/${fact.field}/confirm`, jsonRequest('POST', {
        candidate_id: data.get('candidate'), scope: fact.scope, reviewer, reason: data.get('reason'),
      }));
      setFacts(await request<Fact[]>(`${path}/facts`));
      setSaved(`${fact.label} 확인을 저장했습니다.`);
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setSaving(false);
    }
  }

  const visible = quickTool ? launchFields.flatMap(field => facts.filter(item => item.field === field)) : facts;
  const documents = quickTool ? quickLink(campaignId, new URLSearchParams({ tool: 'summary' })) : campaignLink(campaignId);
  return <>
    <section className="spaced-section" aria-labelledby="fact-title">
      <div className="section-heading"><h2 id="fact-title">{quickTool ? '교재 정보 확인' : '교재 사실표'}</h2>
        {onLaunch && <button type="button" onClick={onLaunch}>출간 홍보 묶음 열기</button>}</div>
      <p className="subtle">교재명과 판본을 먼저 확인하세요. 값이 다르거나 OCR 확인이 필요하면 원문을 열어 대조한 후 저장할 수 있습니다.</p>
      <label>확인자<input value={reviewer} onChange={event => setReviewer(event.target.value)} maxLength={100} /></label>
      {!facts.length && <p role="status">사실표를 불러오는 중입니다.</p>}
      {!!visible.length && visible.every(item => item.candidates.length === 0) &&
        <p>확인할 사실이 아직 없습니다. <a href={documents}>참고자료</a>의 처리 상태와 본문을 확인하세요.</p>}
      {saved && <p role="status">{saved}</p>}
      <AlertModal message={error} />
      <div className="fact-list">
        {visible.map(fact => <details key={fact.field} className="fact-row" open={firstField === fact.field ? true : undefined}>
          <summary>{fact.label} · {fact.candidates.length ? statusLabels[fact.state] : '자료에서 찾지 못함'}
            {fact.confirmed && ` · ${fact.confirmed.value}${fact.confirmed.unit}`}
            {!fact.confirmed && fact.conflict && ' · 값이 서로 다름'}{!fact.confirmed && fact.needs_ocr && ' · 원문 대조 필요'}</summary>
          {fact.question && (quickTool ? <p className="subtle">{fact.question}</p> : <p><button className="link-button" type="button" onClick={() => {
            setFollowUp(fact.question);
            setShowQuestion(true);
            window.requestAnimationFrame(() => document.getElementById('follow-up-title')?.scrollIntoView());
          }}>{fact.question}</button></p>)}
          {fact.review && <p className="subtle">{fact.confirmed ? '확인 기록' : '이전 확인 기록'} · {fact.review.reviewer} · {new Date(fact.review.created_at).toLocaleString()} · {fact.review.reason}</p>}
          {!!fact.candidates.length && <form className="form-stack" onSubmit={event => void confirm(event, fact)}>
            <fieldset className="selection-list" key={fact.scope + fact.confirmed?.id}><legend>원문 후보</legend>
              {fact.candidates.map(candidate => <div key={candidate.id} className="evidence-choice">
                <label className="check"><input required type="radio" name="candidate" value={candidate.id}
                  disabled={candidate.other_edition || fact.requires_identity || saving} defaultChecked={candidate.id === fact.confirmed?.id} />
                  {candidate.value}{candidate.unit}{candidate.id === fact.confirmed?.id && ' · 확정'}</label>
                <a href={evidenceLink(candidate.source, quickTool)}>{candidate.source.filename} · 자료 v{candidate.source.version} · {sourceLabel(candidate.source.locator)}</a>
                {(candidate.other_edition || candidate.source.needs_review || candidate.source.garbled) && <small>
                  {candidate.other_edition ? '다른 교재·판본이거나 판본을 구분할 수 없는 발췌'
                    : candidate.source.method === 'ocr' ? 'OCR 결과 대조 필요' : '원문 대조 필요'}</small>}
                <p className="preserve subtle">{candidate.source.text}</p>
              </div>)}
            </fieldset>
            <label>선택 사유<input name="reason" required maxLength={500} /></label>
            <button disabled={!reviewer.trim() || saving || fact.requires_identity || fact.candidates.every(candidate => candidate.other_edition)}>확인 완료로 저장</button>
          </form>}
        </details>)}
      </div>
    </section>
    <FactChangesPanel id={campaignId} request={request} quickTool={quickTool}
      snapshot={`${documentRevision ?? ''}/${facts.map(fact => fact.scope + (fact.confirmed?.id ?? '')).join(',')}`} />
    {content && <details className="context-disclosure" open={showQuestion} onToggle={event => setShowQuestion(event.currentTarget.open)}>
      <summary>자료에 질문하기</summary>
      <GenerationPanel campaignId={campaignId} request={request} content={content} refreshKey={saved} selectedQuestion={followUp} />
    </details>}
  </>;
}
