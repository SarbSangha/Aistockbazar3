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
    // The browser sends "close" a little late: if the dialog has been opened again by then, leave it open.
    const onClose = () => { if (!d.open) closed.current(); };
    // Close on a click outside the box. The backdrop and the box's own padding are both the <dialog>
    // to the browser, so compare positions; the press must start outside too, or selecting text in
    // a field and letting go outside would close it.
    const outside = (e) => {
      if (e.target !== d) return false;
      const b = d.getBoundingClientRect();
      return e.clientX < b.left || e.clientX > b.right || e.clientY < b.top || e.clientY > b.bottom;
    };
    let pressedOutside = false;
    const onDown = (e) => { pressedOutside = outside(e); };
    const onClick = (e) => { if (pressedOutside && outside(e)) d.close(); };
    d.addEventListener('close', onClose);
    d.addEventListener('pointerdown', onDown);
    d.addEventListener('click', onClick);
    return () => {
      d.removeEventListener('close', onClose);
      d.removeEventListener('pointerdown', onDown);
      d.removeEventListener('click', onClick);
    };
  }, []);
  return ref;
}
