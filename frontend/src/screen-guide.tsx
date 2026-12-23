/// <reference types="vite/client" />

import { useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

type Guide = {
  title: string;
  purpose: string;
  steps: readonly string[];
  image: string;
  target: string;
};

const images = import.meta.glob<string>('./guide-images/*.webp', { eager: true, query: '?url', import: 'default' });

function guideText(text: string) {
  return text.split(/\*\*([^*]+)\*\*/u).map((part, index) =>
    index % 2 ? <strong key={index}>{part}</strong> : part);
}

export function ScreenGuide({ guide, fallback, mount }: { guide: Guide; fallback?: string; mount?: HTMLElement | null }) {
  const [missingTarget, setMissingTarget] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const titleId = useId();
  const image = images[`./guide-images/${guide.image}.webp`];

  function openGuide() {
    setMissingTarget(false);
    dialog.current?.showModal();
    closeButton.current?.focus();
  }

  function showLocation() {
    const visibleTarget = (selector: string) => [...document.querySelectorAll<HTMLElement>(selector)]
      .find(element => element.getClientRects().length > 0 && !element.matches(':disabled'));
    const target = visibleTarget(guide.target) ?? (fallback ? visibleTarget(fallback) : undefined);
    setMissingTarget(!target);
    if (!target) return;

    dialog.current?.close();
    if (!target.matches('[tabindex], button:enabled, input:enabled, select:enabled, textarea:enabled, a[href], summary')) {
      target.setAttribute('tabindex', '-1');
      target.addEventListener('blur', () => target.removeAttribute('tabindex'), { once: true });
    }
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: 'center' });
    target.setAttribute('data-guide-highlight', '');
    target.addEventListener('blur', () => target.removeAttribute('data-guide-highlight'), { once: true });
  }

  const help = <>
    <button type="button" className="screen-guide-trigger ghost" aria-haspopup="dialog"
      aria-label={`${guide.title} 설명과 사용 방법`} title={`${guide.title} 설명과 사용 방법`} onClick={openGuide}>
      <span aria-hidden="true">i</span>
    </button>
    <dialog className="app-modal screen-guide" ref={dialog} aria-labelledby={titleId} aria-describedby={`${titleId}-intro`}
      data-guide-image={guide.image}>
      <div className="app-modal-content">
        <div className="section-heading screen-guide-heading">
          <h2 id={titleId}>{guide.title} 사용 방법</h2>
          <button type="button" ref={closeButton} className="ghost" onClick={() => dialog.current?.close()}>닫기</button>
        </div>
        <p className="screen-guide-intro" id={`${titleId}-intro`}>{guideText(guide.purpose)}</p>
        <div className="screen-guide-content">
          {image && <figure>
            <a href={image} target="_blank" rel="noreferrer" aria-label={`${guide.title} 예시 화면 크게 보기 (새 탭)`}>
              <img src={image} alt={`${guide.title} 화면에서 사용할 위치를 테두리로 표시한 예시`} loading="lazy" />
            </a>
            <figcaption>가상 교재로 찍은 예시 화면 · <strong>이미지를 눌러 크게 보기</strong></figcaption>
          </figure>}
          <div>
            <ol>{guide.steps.map(step => <li key={step}>{guideText(step)}</li>)}</ol>
            <button type="button" className="ghost screen-guide-locate" onClick={showLocation}>현재 화면에서 위치 보기</button>
            {missingTarget && <p className="subtle" role="status">이 항목이 아직 보이지 않습니다. 예시 화면과 앞 단계부터 확인하세요.</p>}
          </div>
        </div>
      </div>
    </dialog>
  </>;

  return mount === undefined ? help : mount ? createPortal(help, mount) : null;
}

export const screenGuides = {
  home: {
    title: '홈',
    image: 'home', target: '.quick-links',
    purpose: '**새 작업**을 시작하고, 진행 중인 **교재 홍보와 오늘 일정**을 확인하는 곳입니다.',
    steps: [
      '받은 자료로 요약이나 배너처럼 필요한 결과를 바로 만들려면 ‘**빠른 작업**’에서 결과 종류를 고르세요.',
      '신간 한 종의 자료·문구·마감을 함께 관리하려면 ‘**새 캠페인**’을 누르세요. 처음이라면 ‘**예시 캠페인 열기**’로 연습할 수 있습니다.',
      '‘**작업 이어하기**’에서 최근 문구를 열거나, ‘**일정 캘린더**’에서 날짜를 눌러 자료 마감·출시·검토 일정을 확인하세요.',
    ],
  },
  campaigns: {
    title: '캠페인 목록',
    image: 'campaigns', target: '.list-search',
    purpose: '**교재와 판본별로 등록한 홍보 업무**를 찾아 다시 여는 곳입니다.',
    steps: [
      '**캠페인명, 교재명, 판본**으로 검색하고 목록에서 이어갈 캠페인을 여세요.',
      '새 교재 홍보라면 ‘**새 캠페인**’을 눌러 자료와 문구를 모을 공간을 만드세요.',
      '삭제한 캠페인은 ‘**설정 → 휴지통**’에서 찾아 복원할 수 있습니다.',
    ],
  },
  newCampaign: {
    title: '캠페인 등록',
    image: 'campaign-new', target: '.entry-form input[name="book_title"]',
    purpose: '한 교재의 **홍보 자료, 문구, 출시 일정**을 관리할 캠페인을 만듭니다.',
    steps: [
      '**교재명과 판본**을 입력하고 나중에 알아보기 쉬운 **캠페인명**을 적으세요.',
      '일정이 정해졌다면 ‘**일정과 메모 추가 (선택)**’에서 출시일과 자료 마감을 적으세요. 홈 캘린더에 표시됩니다.',
      '‘**캠페인 만들기**’를 누르고 새로 열린 화면에서 ‘**교재 자료**’를 올리세요.',
    ],
  },
  gpt: {
    title: 'GPT 작업실',
    image: 'gpt', target: '[aria-label="GPT 대화"] textarea',
    purpose: '**GPT에 자유롭게 질문**하고 주고받은 답변을 다시 열어 이어가는 곳입니다.',
    steps: [
      '처음 사용한다면 ‘**설정 → 외부 GPT**’에서 계정을 연결하고 ‘**GPT 사용 허용**’을 켜세요.',
      '‘**새 대화**’를 누르고 질문을 적으세요. 교재 자료를 함께 쓰려면 캠페인을 선택하고 ‘**교재 발췌 선택**’에서 필요한 부분을 고르세요.',
      '‘**보낼 내용 미리보기**’에서 질문과 발췌를 확인하고 ‘**동의하고 GPT에 전송**’을 누르세요. 이어 물으려면 같은 대화에 질문을 입력하세요.',
      'ChatGPT에서 내보낸 대화 파일이 있다면 ‘**ChatGPT 대화 가져오기**’에서 고르세요. 특정 프로젝트를 자주 열면 캠페인에 ‘**ChatGPT 프로젝트·대화 링크**’를 저장하세요.',
    ],
  },
  settings: {
    title: '설정',
    image: 'settings', target: '[data-oai-siwc-button]',
    purpose: '**AI 연결**을 확인하고 **PC에 저장된 작업과 삭제한 항목**을 관리하는 곳입니다.',
    steps: [
      '‘**AI 연결**’에서 PC 로컬 모델 상태를 확인하세요. Ollama를 실행하거나 모델을 등록했다면 ‘**연결 상태 확인**’을 누르세요.',
      '‘**외부 GPT**’에서 ‘**Continue with ChatGPT**’로 계정을 연결하세요. 외부 처리 승인을 확인한 뒤 ‘**GPT 사용 허용**’을 누르세요.',
      '‘**백업·복원**’에서 작업 데이터 ZIP을 내려받으세요. 백업을 되돌릴 때는 ZIP을 선택해 복원을 예약한 뒤 앱을 다시 시작하세요.',
      '캠페인·자료·문구를 다시 쓰려면 ‘**휴지통**’에서 항목을 찾아 복원하세요.',
    ],
  },
} satisfies Record<string, Guide>;

const confirmFacts = '**교재명과 판본**부터 대조하고, 확인이 필요한 항목의 **원문 링크**를 열어 사용할 값을 고르세요.';
const saveFacts = '확인자와 선택 사유를 적고 ‘**확인 완료로 저장**’을 누르세요. 자료에 값이 없다면 유관부서에 확인하세요.';
const requestProposal = '참고자료를 올린 뒤 ‘**제안 입력 미리보기**’에서 근거를 확인해 요청하세요. PC 로컬 경로에 ‘**PC에서 제안 만들기**’가 보이면 바로 제안할 수 있습니다.';
const reviseProposal = '방향을 바꾸려면 바라는 수정 내용을 적고 ‘**피드백으로 다시 제안**’을 누르세요.';
const bannerSteps = [
  requestProposal,
  'GPT 후보가 나오면 문구를 비교해 **사용할 후보를 복사**하세요. 더 수정하려면 후보를 고르고 피드백을 적으세요.',
];

export const quickGuides = {
  summary: {
    title: '문서 요약·핵심 단어',
    image: 'quick-summary', target: '#campaign-summary-title',
    purpose: '받은 자료에서 **교재의 주요 특징**과 **반복해서 나오는 단어**를 빠르게 확인합니다.',
    steps: [
      '**교재 소개서, 서지 엑셀, 상세 이미지** 등 참고자료를 올리세요.',
      '읽기가 끝나면 ‘**자료 요약과 핵심 단어**’를 확인하고, 수치나 교재명이 중요하면 요약의 출처를 열어 대조하세요.',
      '같은 자료로 문구까지 만들려면 위에서 ‘**보도자료 요청서**’나 ‘**배너 15자**’처럼 필요한 작업을 고르세요.',
    ],
  },
  facts: {
    title: '교재 정보 확인',
    image: 'quick-facts', target: '#fact-title',
    purpose: '출간일·문항 수처럼 홍보 문구에 넣을 **교재 정보를 원문과 비교해 확정**합니다.',
    steps: ['**서지 엑셀이나 교재 소개 자료**를 올리세요.', confirmFacts, saveFacts],
  },
  launch: {
    title: '출간 홍보 묶음',
    image: 'quick-launch', target: '[aria-labelledby="proposal-title"] .guided-channels',
    purpose: '같은 교재 자료로 **보도자료 요청서와 배너** 등 여러 결과를 준비해 **ZIP**으로 받습니다.',
    steps: [
      '참고자료를 올리고 ‘**교재 정보 확인**’에서 사용할 판본과 수치를 확정하세요.',
      '‘**출간 홍보 묶음**’으로 돌아와 필요한 결과를 선택하고 제안에 쓸 근거를 확인한 뒤 요청하세요.',
      '내려받을 결과를 고르세요. 요청서의 담당자·보도 희망일 등 전달 정보를 채운 후 ‘**선택한 결과 ZIP 내려받기**’를 누르세요.',
    ],
  },
  agent: {
    title: 'AI 작업 계획',
    image: 'quick-agent', target: '[aria-labelledby="agent-plan-title"] textarea',
    purpose: '**원하는 결과**를 적으면 참고자료 검토부터 요청서·배너 초안까지 어떤 **순서로 준비할지** 보여줍니다.',
    steps: [
      '자료를 올리고 “보도자료 요청서와 21자 배너를 준비해 줘”처럼 원하는 결과를 적은 뒤 ‘**계획 미리보기**’를 누르세요.',
      '작업 순서와 원문에서 확인할 내용을 확인하세요. 초안에 쓸 **모델과 입력 내용**을 확인한 뒤 제안을 요청하세요.',
      '결과를 골라 **검토 전달 ZIP**을 받으세요. 중단한 작업은 ‘**최근 실행 → 이어서 보기**’에서 열 수 있습니다.',
    ],
  },
  press_request: {
    title: '보도자료 요청서',
    image: 'quick-request', target: '[aria-labelledby="proposal-title"] .guided-model select',
    purpose: '유관부서 자료로 언론보도 담당자에게 전달할 **사내 요청서 초안**을 만듭니다.',
    steps: [requestProposal, reviseProposal,
      '‘**Word 초안 다운로드**’로 파일을 받거나 ‘**편집본으로 검토**’를 열어 담당자와 보도 희망일 등 전달 정보를 채우세요.'],
  },
  press: {
    title: '보도자료',
    image: 'quick-press', target: '[aria-labelledby="proposal-title"] .guided-model select',
    purpose: '교재 출시 소식을 기사체로 알리는 **보도자료 초안**을 만듭니다.',
    steps: [requestProposal, reviseProposal,
      '제목·첫 문단·본문에서 교재명과 수치를 원문과 대조한 뒤 ‘**Word 초안 다운로드**’를 누르세요.'],
  },
  banner15: {
    title: '배너 15자',
    image: 'quick-banner-15', target: '[aria-labelledby="proposal-title"] .guided-model select',
    purpose: '좁은 배너에 넣을 교재 홍보 문구를 **공백과 기호를 포함해 최대 15자**로 만듭니다.',
    steps: bannerSteps,
  },
  banner21: {
    title: '배너 21자',
    image: 'quick-banner-21', target: '[aria-labelledby="proposal-title"] .guided-model select',
    purpose: '교재의 특징을 조금 더 담을 수 있는 배너 문구를 **공백과 기호를 포함해 최대 21자**로 만듭니다.',
    steps: bannerSteps,
  },
  instagram: {
    title: '인스타그램 게시물',
    image: 'quick-instagram', target: '#instagram-preview-title',
    purpose: '교재 상세 이미지에서 **카드, 게시글 본문, 해시태그**를 제안받고 게시 전에 미리 봅니다.',
    steps: [
      '**교재 상세 JPG 또는 PNG**를 올리세요. 스캔이 끝나면 미리보기와 ‘**제안에 사용한 원문**’을 확인하세요.',
      '‘**카드 편집**’에서 이미지 영역, 글꼴, 배경, 순서를 바꾸세요. ‘**카드 추가**’로 **최대 10장**까지 만들 수 있습니다.',
      '게시물 미리보기를 확인한 뒤 ‘**카드·본문·해시태그 ZIP**’을 받거나 본문과 해시태그를 따로 복사하세요.',
    ],
  },
} satisfies Record<string, Guide>;

export const campaignGuides = {
  documents: {
    title: '교재 자료',
    image: 'campaign-materials', target: '#import-title',
    purpose: '유관부서에서 받은 자료를 모아 읽고, **홍보 문구에 쓸 원문**을 지정합니다.',
    steps: [
      '‘**자료 등록**’에서 PDF·Word·Excel·이미지를 올리세요. 수정 파일이라면 ‘**등록 위치**’에서 기존 자료의 새 버전을 고르세요.',
      '읽기가 끝나면 요약을 보고 파일명을 눌러 원문을 확인하세요. 홍보에 사용할 자료는 ‘**근거로 사용**’을 누르세요.',
      '특정 문장이 필요하면 ‘**근거 찾기**’를, 문항 수나 출간일처럼 정확한 값이 필요하면 ‘**사실 확인**’을 여세요.',
    ],
  },
  search: {
    title: '근거 찾기',
    image: 'campaign-search', target: '[aria-labelledby="search-title"] input[name="q"]',
    purpose: '교재 자료에서 문구를 뒷받침할 **원문 문장과 페이지**를 찾습니다.',
    steps: [
      '검색할 파일에 ‘**교재 자료 → 근거로 사용**’을 적용하세요.',
      '“수록 문항 수”처럼 찾을 내용을 입력하고 ‘**검색**’을 누르세요. 다른 판본과 비교할 때만 ‘**다른 판본 포함**’을 체크하세요.',
      '결과의 **파일명이나 페이지**를 눌러 원문을 열고 현재 교재의 판본과 일치하는지 확인하세요.',
    ],
  },
  facts: {
    title: '사실 확인',
    image: 'campaign-facts', target: '#fact-title',
    purpose: '자료에서 찾은 교재 정보가 맞는지 확인하고 **문구에 사용할 값**을 저장합니다.',
    steps: [confirmFacts, saveFacts, '저장한 값은 ‘**AI 제안·피드백**’에서 문구를 제안받을 때 근거로 쓸 수 있습니다.'],
  },
  proposals: {
    title: 'AI 제안·피드백',
    image: 'campaign-proposals', target: '[aria-labelledby="proposal-title"] .guided-channels',
    purpose: '같은 교재 자료로 **여러 홍보 문구를 제안받고** 피드백으로 방향을 조정합니다.',
    steps: [
      '보도자료 요청서, 배너 등 필요한 결과와 원문을 고른 뒤 ‘**제안 입력 미리보기**’를 여세요.',
      'GPT를 쓸 때는 **보낼 내용과 모델**을 확인하고 동의한 뒤 요청하세요. 결과에서 **인용 근거와 확인 사항**을 펼쳐 보세요.',
      '수정할 부분은 피드백으로 다시 요청하세요. 사용할 제안은 편집본에 적용하고 ‘**문구 편집·검토**’에서 다듬으세요.',
    ],
  },
} satisfies Record<string, Guide>;

export const editorGuides = {
  list: {
    title: '문구 목록',
    image: 'editor-list', target: '#draft-picker-title',
    purpose: '작성하거나 AI 제안을 적용한 **문구를 다시 열어 수정하고 내보냅니다**.',
    steps: [
      '이어서 수정하려면 목록에서 **문구 제목**을 선택하세요.',
      '직접 작성할 문구가 필요하면 ‘**새 문구**’를 누르거나 열린 양식에서 만들 문구를 골라 ‘**문구 만들기**’를 누르세요.',
    ],
  },
  write: {
    title: '직접 작성',
    image: 'editor-write', target: '#draft-editor-title',
    purpose: '**제목과 본문**을 직접 다듬고 전달에 필요한 항목을 채웁니다.',
    steps: ['입력란을 수정하고 필요한 **원문 근거**를 고르세요.', '‘**편집 저장**’을 누른 뒤 ‘**검토·내보내기**’로 이동하세요.'],
  },
  ai: {
    title: 'AI 초안',
    image: 'editor-ai', target: '#generation-title',
    purpose: '지금 열어 둔 문구의 초안을 **교재 발췌에 근거해 제안**받습니다.',
    steps: [
      '**사용할 모델과 원문 발췌**를 고르세요. 제안할 방향이 있다면 요청에 함께 적으세요.',
      '입력을 확인한 뒤 요청하세요. 결과의 근거와 내용을 비교하고 **사용할 제안만 편집본에 적용**하세요.',
    ],
  },
  review: {
    title: '검토·내보내기',
    image: 'editor-review', target: '#draft-review-title',
    purpose: '저장한 문구의 **길이, 수치, 원문 근거**를 확인하고 최종본을 받습니다.',
    steps: [
      '‘**저장본 검수**’에 수정할 항목이 있으면 ‘**직접 작성**’에서 고친 뒤 다시 저장하세요.',
      '확인이 끝나면 ‘**검토 완료로 표시**’를 누르고 ‘**파일 저장과 복사**’에서 필요한 형식을 고르세요.',
      '이전 내용을 되살리려면 ‘**편집 이력과 복원**’에서 해당 버전을 확인하세요.',
    ],
  },
} satisfies Record<string, Guide>;

export const adsGuides = {
  results: {
    title: '광고 성과 보기',
    image: 'ads-results', target: '#ad-analysis-title',
    purpose: '광고 자료가 있는 캠페인에서 **클릭률과 비용**을 기간이나 소재별로 비교합니다.',
    steps: ['‘**보기**’에서 주간 또는 기간 비교를 고르고 날짜와 범위를 지정하세요.', '같은 기간의 파일이 겹치면 사용할 **집계 기준**을 먼저 정하세요.'],
  },
  import: {
    title: '광고 파일 가져오기',
    image: 'ads-import', target: '[aria-labelledby="ad-import-title"] input[type="file"]',
    purpose: '전달받은 **광고 CSV나 Excel**을 캠페인의 성과 기록으로 등록합니다.',
    steps: ['파일을 선택하고 미리보기에서 **날짜·클릭·비용 열**이 맞는지 확인하세요.', '오류나 중복을 확인한 뒤 가져오기를 확정하고 ‘**성과 보기**’에서 결과를 확인하세요.'],
  },
  history: {
    title: '광고 파일 기록',
    image: 'ads-history', target: '#ad-history-title',
    purpose: '예전에 **가져온 파일과 처리 결과**를 확인해 같은 데이터를 다시 등록할지 판단합니다.',
    steps: ['**파일명, 시트, 등록 시간**을 확인하세요.', '**추가·수정·중복·오류 건수**를 비교해 이번 가져오기가 어떤 데이터를 반영했는지 확인하세요.'],
  },
} satisfies Record<string, Guide>;
