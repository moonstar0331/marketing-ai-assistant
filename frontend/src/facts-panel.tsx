import { useEffect, useState, type FormEvent } from 'react';
import { AlertModal } from './modal';
import { campaignApi, campaignLink, errorMessage, jsonRequest, type RequestApi } from './api';
import { evidenceLink, type ContentIndex, type Fact } from './editorial-types';
import { GenerationPanel } from './generation-panel';
import { sourceLabel } from './source-viewer';

const statusLabels = { unreviewed: '확인 전', needs_review: '확인 필요', confirmed: '확인 완료' };

export function FactsPanel({ campaignId, request }: { campaignId: string; request: RequestApi }) {
  const [facts, setFacts] = useState<Fact[]>([]);
  const [content, setContent] = useState<ContentIndex>();
  const [error, setError] = useState('');
  const [saved, setSaved] = useState('');
  const [reviewer, setReviewer] = useState('');
  const [followUp, setFollowUp] = useState('');
  const [showQuestion, setShowQuestion] = useState(() => new URLSearchParams(window.location.search).has('followup'));
  const path = campaignApi(campaignId);
  const selectedField = new URLSearchParams(window.location.search).get('field');
  const firstField = selectedField ?? (facts.find(item => item.state === 'needs_review' && item.candidates.length)
    ?? facts.find(item => item.state === 'unreviewed' && item.candidates.length))?.field;

  useEffect(() => {
    void request<Fact[]>(`${path}/facts`).then(setFacts).catch(error => setError(errorMessage(error)));
    void request<ContentIndex>(`${path}/content`).then(setContent).catch(error => setError(errorMessage(error)));
  }, [path, request]);

  async function confirm(event: FormEvent<HTMLFormElement>, fact: Fact) {
    event.preventDefault();
    setError('');
    setSaved('');
    const data = new FormData(event.currentTarget);
    try {
      const update = await request<Fact>(`${path}/facts/${fact.field}/confirm`, jsonRequest('POST', {
        candidate_id: data.get('candidate'), scope: fact.scope, reviewer, reason: data.get('reason'),
      }));
      setFacts(items => items.map(item => item.field === update.field ? update : item));
      setSaved(`${fact.label} 확인을 저장했습니다.`);
    } catch (error) { setError(errorMessage(error)); }
  }

  return <>
    <section aria-labelledby="fact-title">
      <div className="heading"><h2 id="fact-title">교재 사실표</h2><label>확인자<input value={reviewer} onChange={event => setReviewer(event.target.value)} maxLength={100} /></label></div>
      {!facts.length && <p role="status">사실표를 불러오는 중입니다.</p>}
      {!!facts.length && facts.every(item => item.candidates.length === 0) &&
        <p>확인할 사실이 아직 없습니다. <a href={campaignLink(campaignId)}>교재 자료</a>에서 근거로 쓸 자료를 선택하세요.</p>}
      {saved && <p role="status">{saved}</p>}
      <AlertModal message={error} />
      <div className="fact-list">
        {facts.map(fact => <details key={fact.field} className="fact-row" open={firstField === fact.field ? true : undefined}>
          <summary>{fact.label} · {statusLabels[fact.state]}{fact.confirmed && ` · ${fact.confirmed.value}${fact.confirmed.unit}`}</summary>
          {fact.question && <p><button className="link-button" type="button" onClick={() => {
            setFollowUp(fact.question);
            setShowQuestion(true);
            window.requestAnimationFrame(() => document.getElementById('follow-up-title')?.scrollIntoView());
          }}>{fact.question}</button></p>}
          {fact.review && <p className="subtle">{fact.confirmed ? '확인 기록' : '이전 확인 기록'} · {fact.review.reviewer} · {new Date(fact.review.created_at).toLocaleString()} · {fact.review.reason}</p>}
          {!!fact.candidates.length && <form className="form-stack" onSubmit={event => void confirm(event, fact)}>
            <fieldset className="selection-list"><legend>원문 후보</legend>
              {fact.candidates.map(candidate => <div key={candidate.id} className="evidence-choice">
                <label className="check"><input required type="radio" name="candidate" value={candidate.id} defaultChecked={candidate.id === fact.confirmed?.id} /> {candidate.value}{candidate.unit}</label>
                <a href={evidenceLink(candidate.source)}>{candidate.source.filename} · {sourceLabel(candidate.source.locator)}</a>
                <p className="preserve subtle">{candidate.source.text}</p>
              </div>)}
            </fieldset>
            <label>선택 사유<input name="reason" required maxLength={500} /></label>
            <button disabled={!reviewer.trim()}>확인 완료로 저장</button>
          </form>}
        </details>)}
      </div>
    </section>
    {content && <details className="context-disclosure" open={showQuestion} onToggle={event => setShowQuestion(event.currentTarget.open)}>
      <summary>자료에 질문하기</summary>
      <GenerationPanel campaignId={campaignId} request={request} content={content} refreshKey={saved} selectedQuestion={followUp} />
    </details>}
  </>;
}
