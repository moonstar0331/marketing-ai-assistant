import { useState } from 'react';

export function SharedFolder({ accept, busy, limit = 12, onImport }: {
  accept: string; busy: boolean; limit?: number; onImport: (data: FormData) => Promise<boolean>;
}) {
  const [files, setFiles] = useState<File[]>();
  const [selected, setSelected] = useState<Set<File>>(new Set());
  const [pickerVersion, setPickerVersion] = useState(0);
  const extensions = accept.split(',');
  return <details className="spaced">
    <summary>공유 폴더에서 고르기</summary>
    <div className="form-stack">
      <p className="subtle">PC에서 열 수 있는 공유 드라이브나 동기화 폴더를 선택하세요. 목록에서 고른 파일만 자료로 등록됩니다.</p>
      <label>공유 폴더<input key={pickerVersion} type="file" multiple disabled={busy}
        ref={input => { input?.setAttribute('webkitdirectory', ''); }}
        onChange={event => {
          const items = Array.from(event.target.files ?? []);
          setFiles(items.filter(file => extensions.some(extension => file.name.toLowerCase().endsWith(extension)))
            .sort((left, right) => left.webkitRelativePath.localeCompare(right.webkitRelativePath)));
          setSelected(new Set());
        }} /></label>
      {files && !files.length && <p role="status">등록할 수 있는 파일이 없습니다.</p>}
      {!!files?.length && <>
        <fieldset className="selection-list folder-file-list"><legend>등록할 파일 {selected.size}개 / 최대 {limit}개</legend>
          {files.map(file => <label className="check" key={file.webkitRelativePath || file.name}>
            <input type="checkbox" checked={selected.has(file)} disabled={busy || (!selected.has(file) && selected.size >= limit)}
              onChange={event => {
                const next = new Set(selected);
                if (event.target.checked) next.add(file); else next.delete(file);
                setSelected(next);
              }} />
            <span>{file.webkitRelativePath || file.name}</span>
          </label>)}
        </fieldset>
        <button type="button" disabled={busy || selected.size === 0 || selected.size > limit} onClick={async () => {
          const data = new FormData();
          selected.forEach(file => data.append('files', file, file.name));
          if (await onImport(data)) {
            setFiles(undefined);
            setSelected(new Set());
            setPickerVersion(version => version + 1);
          }
        }}>선택한 파일 등록</button>
      </>}
    </div>
  </details>;
}
