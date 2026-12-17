import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';

type ModalContent = {
  title: string;
  message: string;
  tone?: 'info' | 'error' | 'danger';
  confirmLabel?: string;
  linkHref?: string;
  linkLabel?: string;
  externalLink?: boolean;
};
type PendingModal = ModalContent & { id: number; cancelLabel?: string; finish?: (accepted: boolean) => void };
type ModalContext = {
  add: (content: Omit<PendingModal, 'id'>) => () => void;
  confirm: (content: ModalContent) => Promise<boolean>;
};

const Context = createContext<ModalContext | null>(null);

export function ModalProvider({ children }: { children: ReactNode }) {
  const [queue, setQueue] = useState<PendingModal[]>([]);
  const nextId = useRef(0);
  const panel = useRef<HTMLDialogElement>(null);
  const firstButton = useRef<HTMLButtonElement>(null);
  const current = queue[0];

  const add = useCallback((content: Omit<PendingModal, 'id'>) => {
    const item = { ...content, id: ++nextId.current };
    setQueue(items => [...items, item]);
    return () => setQueue(items => items.filter(value => value.id !== item.id));
  }, []);

  const confirm = useCallback((content: ModalContent) => new Promise<boolean>(resolve => {
    add({ ...content, cancelLabel: '취소', finish: resolve });
  }), [add]);
  const api = useMemo(() => ({ add, confirm }), [add, confirm]);

  useLayoutEffect(() => {
    const dialog = panel.current;
    if (!dialog) return;
    if (!current) {
      if (dialog.open) dialog.close();
      return;
    }
    if (!dialog.open) dialog.showModal();
    firstButton.current?.focus({ preventScroll: true });
  }, [current]);

  function close(accepted: boolean) {
    if (!current) return;
    setQueue(items => items.filter(item => {
      const duplicateNotice = !current.finish && !item.finish && item.title === current.title
        && item.message === current.message && item.linkHref === current.linkHref;
      return item.id !== current.id && !duplicateNotice;
    }));
    current.finish?.(accepted);
  }

  return <Context.Provider value={api}>
    {children}
    <dialog ref={panel} className="app-modal" data-tone={current?.tone ?? 'info'}
      role={current?.tone === 'info' ? 'dialog' : 'alertdialog'} aria-labelledby="app-modal-title" aria-describedby="app-modal-message"
      onCancel={event => { event.preventDefault(); close(false); }}>
      {current && <div className="app-modal-content">
        <h2 id="app-modal-title">{current.title}</h2>
        <p id="app-modal-message" className="preserve">{current.message}</p>
        {current.linkHref && <a href={current.linkHref} target={current.externalLink ? '_blank' : undefined}
          rel={current.externalLink ? 'noreferrer' : undefined}>{current.linkLabel}</a>}
        <div className="app-modal-actions">
          {current.cancelLabel && <button className="ghost" type="button" ref={firstButton} onClick={() => close(false)}>{current.cancelLabel}</button>}
          <button className={current.tone === 'danger' ? 'modal-danger' : 'primary'} type="button"
            ref={current.cancelLabel ? undefined : firstButton} onClick={() => close(true)}>{current.confirmLabel ?? '확인'}</button>
        </div>
      </div>}
    </dialog>
  </Context.Provider>;
}

function useModal() {
  const modal = useContext(Context);
  if (!modal) throw new Error('ModalProvider is required');
  return modal;
}

export function useConfirmDialog() { return useModal().confirm; }

export function AlertModal({ message, title = '알림', tone = 'error', confirmLabel,
  linkHref, linkLabel, externalLink, onConfirm }: Omit<ModalContent, 'title'> & { title?: string; onConfirm?: () => void }) {
  const { add } = useModal();
  useEffect(() => {
    if (!message) return;
    return add({ message, title, tone, confirmLabel, linkHref, linkLabel, externalLink,
      finish: onConfirm ? accepted => { if (accepted) onConfirm(); } : undefined });
  }, [add, message, title, tone, confirmLabel, linkHref, linkLabel, externalLink, onConfirm]);
  return null;
}
