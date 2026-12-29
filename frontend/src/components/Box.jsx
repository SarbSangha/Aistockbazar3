import { useEffect } from 'react';
import Icon from '../icons';
import { useStore } from '../store';
import { useDialog } from './useDialog';

/** The design's one shared dialog (#box): Collections, Filters, previews, Style Match and the rest. */
export default function Box({ open, variant, onClose, children }) {
  const { notice } = useStore();
  const ref = useDialog(open, onClose);
  useEffect(() => {
    const d = ref.current;
    if (open && d) {
      d.scrollTop = 0;
      d.querySelector('#close')?.focus({ preventScroll: true });
    }
  }, [open, variant, children?.type, ref]);
  return (
    <dialog id="box" ref={ref} className={variant} aria-labelledby="dialogTitle">
      <button type="button" aria-label="Close" className="circle close" id="close" onClick={onClose}><Icon name="x" /></button>
      <div id="body">{children}</div>
      {/* The page's own notice is behind the dialog, so show it in here. */}
      <div role="status">{open && notice.show && <div className="inNote">{notice.text}</div>}</div>
    </dialog>
  );
}
