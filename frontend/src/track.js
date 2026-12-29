/** Browsing activity for the admin's Browsing tab. Events wait here briefly and go in batches;
 *  sign-ins, plan requests, licences and downloads are recorded by the server instead. */
const BASE = import.meta.env.VITE_API_BASE || '';
const KEY = 'aistockbazar3:visit';
const MAX_BATCH = 50; // the server's limit

let queue = [];
let timer = 0;
let last = { id: '', at: 0 };
let visit = '';

/** A random id for this browser tab; it says nothing about who is visiting. */
function visitId() {
  if (visit) return visit;
  try { visit = sessionStorage.getItem(KEY) || ''; } catch { /* storage blocked */ }
  if (!visit) {
    visit = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join('');
    try { sessionStorage.setItem(KEY, visit); } catch { /* kept for this page only */ }
  }
  return visit;
}

/** Sends what is waiting. Never throws: losing an event must not disturb the visitor. */
export async function flushActivity() {
  clearTimeout(timer);
  timer = 0;
  const now = Date.now();
  while (queue.length) {
    const events = queue.splice(0, MAX_BATCH).map(({ at, ...e }) => ({ ...e, ago_ms: Math.max(0, now - at) }));
    try {
      await fetch(`${BASE}/api/activity`, {
        method: 'POST', keepalive: true, credentials: BASE ? 'include' : 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'aisb' },
        body: JSON.stringify({ visit: visitId(), events }),
      });
    } catch { /* offline */ }
  }
}

export function track(kind, subject = '', { value, detail = '' } = {}) {
  const id = `${kind}|${subject}|${detail}`;
  const at = Date.now();
  if (id === last.id && at - last.at < 1000) return; // a double click, or StrictMode running effects twice
  last = { id, at };
  queue.push({ kind, subject: String(subject).slice(0, 200), value, detail: String(detail).slice(0, 300), at });
  if (queue.length >= 20) flushActivity();
  else if (!timer) timer = setTimeout(flushActivity, 4000);
}

document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') flushActivity(); });
window.addEventListener('pagehide', flushActivity);
