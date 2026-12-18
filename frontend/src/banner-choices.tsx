import { useId, useState } from 'react';
import type { BannerVariant } from './editorial-types';

export function BannerChoices({ variants, selected, onSelect, notice }: {
  variants: BannerVariant[]; selected: number; onSelect: (index: number) => void; notice?: string;
}) {
  const name = useId();
  const [copyStatus, setCopyStatus] = useState('');

  async function copy() {
    try {
      await navigator.clipboard.writeText(variants[selected].copy);
      setCopyStatus(`${selected + 1}번 후보를 복사했습니다.`);
    } catch {
      setCopyStatus('복사하지 못했습니다. 화면의 문구를 선택해 복사해 주세요.');
    }
  }

  return <div className="banner-results">
    <fieldset className="banner-choices">
      <legend>배너 후보 {variants.length}개</legend>
      {variants.map((variant, index) => <label className="banner-choice" key={variant.copy}>
        <input type="radio" name={name} checked={selected === index}
          onChange={() => { setCopyStatus(''); onSelect(index); }} />
        <span><small>{index + 1}번 후보</small><strong>{variant.copy}</strong></span>
        <small>{Array.from(variant.copy).length}자</small>
      </label>)}
    </fieldset>
    {notice && <p className="status-warning" role="status">{notice}</p>}
    <div className="actions">
      <button type="button" onClick={() => void copy()}>선택한 문구 복사</button>
      <span role="status">{copyStatus}</span>
    </div>
  </div>;
}
