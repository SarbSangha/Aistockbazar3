import { useEffect, useRef } from 'react';

/** Keeps a native <dialog> (modal, with its backdrop and Esc) in step with `open`. */
export function useDialog(open, onClosed) {
  const ref = useRef(null);
  const closed = useRef(onClosed);
  closed.current = onClosed;
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) { d.showModal(); d.scrollTop = 0; }
    else if (!open && d.open) d.close();
  }, [open]);
  useEffect(() => {
    const d = ref.current;
    const onClose = () => closed.current();
    const onClick = (e) => { if (e.target === d) d.close(); }; // a click on the backdrop
    d.addEventListener('close', onClose);
    d.addEventListener('click', onClick);
    return () => { d.removeEventListener('close', onClose); d.removeEventListener('click', onClick); };
  }, []);
  return ref;
}
