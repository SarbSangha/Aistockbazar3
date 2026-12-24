import { useState } from 'react';
import Icon from './AdminIcon';

const clean = (t) => t.trim().toLowerCase().replace(/\s+/g, ' ').slice(0, 60);

/** Tags as chips. Enter or comma adds; pasting "a, b, c" adds all; Backspace on empty removes the last. */
export default function TagInput({ value, onChange, id, placeholder = 'Add a tag and press Enter' }) {
  const [draft, setDraft] = useState('');

  const add = (raw) => {
    const next = [...value];
    raw.split(',').map(clean).filter(Boolean).forEach((t) => { if (!next.includes(t)) next.push(t); });
    onChange(next.slice(0, 50));
    setDraft('');
  };

  return (
    <div className="taginput input" onClick={(e) => e.currentTarget.querySelector('input')?.focus()}>
      {value.map((t) => (
        <span key={t} className="chip chip-sm chip-soft">
          {t}
          <button type="button" className="x" aria-label={`Remove tag ${t}`}
            onClick={(e) => { e.stopPropagation(); onChange(value.filter((v) => v !== t)); }}>
            <Icon name="close" />
          </button>
        </span>
      ))}
      <input id={id} value={draft} placeholder={value.length ? '' : placeholder}
        onChange={(e) => (e.target.value.includes(',') ? add(e.target.value) : setDraft(e.target.value))}
        onKeyDown={(e) => {
          if (e.key === 'Enter') { e.preventDefault(); if (draft.trim()) add(draft); }
          else if (e.key === 'Backspace' && !draft && value.length) onChange(value.slice(0, -1));
        }}
        onBlur={() => draft.trim() && add(draft)} />
    </div>
  );
}
