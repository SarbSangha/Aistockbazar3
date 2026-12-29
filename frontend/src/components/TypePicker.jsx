import { useEffect, useRef, useState } from 'react';
import Icon from '../icons';
import { TYPES } from '../lib';

const ICONS = { 'All images': 'All', Photos: 'camera', Illustrations: 'picture' };

/** The image type menu in the search box: a styled list that works with mouse, touch and keyboard. */
export default function TypePicker({ value, onOpen, onPick }) {
  const [open, setOpen] = useState(false);
  const wrap = useRef(null);
  const button = useRef(null);
  const options = () => [...wrap.current.querySelectorAll('[role=menuitemradio]')];

  useEffect(() => {
    if (!open) return undefined;
    wrap.current.querySelector('[aria-checked=true]')?.focus({ preventScroll: true });
    const away = (e) => { if (!wrap.current?.contains(e.target)) setOpen(false); };
    document.addEventListener('pointerdown', away);
    return () => document.removeEventListener('pointerdown', away);
  }, [open]);

  const toggle = () => { if (!open) onOpen?.(); setOpen(!open); };
  const close = () => { setOpen(false); button.current.focus({ preventScroll: true }); };
  const onKeyDown = (e) => {
    if (!open) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); toggle(); }
      return;
    }
    const all = options();
    const at = all.indexOf(document.activeElement);
    const to = { ArrowDown: (at + 1) % all.length, ArrowUp: (at - 1 + all.length) % all.length, Home: 0, End: all.length - 1 }[e.key];
    if (to !== undefined) { e.preventDefault(); all[to].focus(); }
    else if (e.key === 'Escape') { e.preventDefault(); close(); }
    else if (e.key === 'Tab') setOpen(false);
  };

  return (
    <div className="kindWrap" ref={wrap} onKeyDown={onKeyDown}>
      <button type="button" className="kind" ref={button} aria-haspopup="menu" aria-expanded={open} aria-label={`Image type: ${value}`} onClick={toggle}>
        <Icon name="picture" /><span>{value}</span><Icon name="down" />
      </button>
      {open && (
        <div id="kindMenu" role="menu" aria-label="Image type">
          {TYPES.map((t) => (
            <button type="button" key={t} role="menuitemradio" aria-checked={t === value} tabIndex={-1} onClick={() => { close(); onPick(t); }}>
              <Icon name={ICONS[t]} /><span>{t}</span>{t === value && <Icon name="check" />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
