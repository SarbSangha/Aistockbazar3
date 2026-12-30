import { adminApi } from '../../api';

const SIDE = 1024;

/** A small JPEG of the picture: the AI needs no more, and the full file is then sent only once, on upload. */
async function smallCopy(file) {
  try {
    const bmp = await createImageBitmap(file, { imageOrientation: 'from-image' });
    const scale = Math.min(1, SIDE / Math.max(bmp.width, bmp.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(bmp.width * scale));
    canvas.height = Math.max(1, Math.round(bmp.height * scale));
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#fff';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(bmp, 0, 0, canvas.width, canvas.height);
    bmp.close();
    const blob = await new Promise((done) => canvas.toBlob(done, 'image/jpeg', 0.88));
    return blob || file;
  } catch {
    return file; // the server can shrink it too
  }
}

/** Fingerprint of the original, so the server can skip images already on the site before paying to read them. */
async function fingerprint(file) {
  try {
    const hash = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
    return Array.from(new Uint8Array(hash), (b) => b.toString(16).padStart(2, '0')).join('');
  } catch {
    return ''; // needs https or localhost
  }
}

const wait = (ms) => new Promise((done) => { setTimeout(done, ms); });

/** Ask for one image's details. Waits and tries again while the AI is busy (429). */
export async function readImage(file, note, stillWanted = () => true) {
  const sha256 = await fingerprint(file);
  const small = await smallCopy(file);
  for (let attempt = 0; ; attempt += 1) {
    try {
      return await adminApi.describe(small, { note, sha256 });
    } catch (e) {
      if (e.status !== 429 || attempt >= 3 || !stillWanted()) throw e;
      await wait(10000 * (attempt + 1));
    }
  }
}

/** Put a suggestion into a form. Fields the admin typed in, and choices made for the batch, always win. */
export function withSuggestion(fields, s, batch, touched = []) {
  const mine = (k) => touched.includes(k);
  const out = { ...fields };
  if (!mine('title')) out.title = s.title;
  if (!mine('description')) out.description = s.description;
  if (!mine('category') && !batch.category && s.category) out.category = s.category;
  if (!mine('kind') && batch.kind === 'photo') out.kind = s.kind;
  if (!mine('moods') && !batch.moods.length) out.moods = s.moods;
  if (!mine('location')) out.location = s.location;
  if (!mine('event')) out.event = s.event;
  if (!mine('people')) out.people = s.people;
  out.to_check = s.issues;
  out.tags = [...new Set([...fields.tags, ...s.tags])].slice(0, 50);
  return out;
}

/** Run at most `n` of these at once. */
export function limiter(n) {
  let active = 0;
  const queue = [];
  return async (job) => {
    if (active >= n) await new Promise((go) => { queue.push(go); }); // woken with the finished job's place
    else active += 1;
    try { return await job(); } finally {
      const go = queue.shift();
      if (go) go(); else active -= 1;
    }
  };
}
