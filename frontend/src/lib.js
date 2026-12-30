import { api, mediaUrl } from './api';

/* ---------- catalogue facts the design relies on ---------- */

// The hero slides are fixed artwork (wide banners shipped with the site); each links to its catalogue image.
export const FEATURES = [
  { code: 'AB-rajasthan', src: '/hero/rajasthan.jpg', place: 'Thar Desert, Rajasthan', alt: 'A woman in an orange veil in the Thar Desert' },
  { code: 'AB-alleppey', src: '/hero/alleppey.jpg', place: 'Alappuzha, Kerala', alt: 'Dawn on the Kerala backwaters' },
  { code: 'AB-holi', src: '/hero/holi.jpg', place: 'Holi celebrations', alt: 'Friends celebrating Holi' },
];

// Where to crop the three wide banners so the subject stays in frame (the design's object-position).
const FOCUS = { 'AB-holi': '72% 44%', 'AB-alleppey': '73% 50%', 'AB-rajasthan': '74% 50%' };
export const focusOf = (item) => FOCUS[item?.code] || '50% 50%';

export const TRY_TERMS = ['Diwali', 'Indian family', 'Kerala', 'Chai'];
export const TYPES = ['All images', 'Photos', 'Illustrations'];
export const MOODS = ['Any', 'Warm', 'Calm', 'Bright'];
export const FORMATS = ['Any', 'Landscape', 'Portrait', 'Square'];
const KIND = { Photos: 'photo', Illustrations: 'illustration' };

// Style Match: three pairs of contrasting images (missing ones are replaced at random).
export const MATCH_ROUNDS = [['AB-0', 'AB-6'], ['AB-2', 'AB-7'], ['AB-5', 'AB-8']];
// Images in the "What catches your eye?" fan, the studio's first picks and the colour examples.
export const PROMO_FAN = ['AB-2', 'AB-0', 'AB-6'];
export const STUDIO_POOL = ['AB-rajasthan', 'AB-alleppey', 'AB-5', 'AB-7', 'AB-2'];
export const COLOUR_EXAMPLES = ['AB-0', 'AB-6', 'AB-8'];

/* "More to explore" (design v3.2). Codes the catalogue no longer has are skipped. */
const ab = (ids) => ids.split(' ').map((id) => `AB-${id}`);
export const KITES = ab('kite1 kite2 kite3 kite4');
export const EDITORS_PICKS = ab('11 9 8 10 1 0 7 4');
export const TRENDING_PICKS = ab('5 holi 2 3 rajasthan 8 7 9');
export const STUDIO_EXCLUSIVES = [...ab('rajasthan alleppey holi'), ...KITES];
export const FOR_YOU_START = ab('6 5 11 3 9 4 10 1');
const WEEKLY = ab('6 8 4 1 2 10 9 holi');
/** The weekly picks, this week's first (the rest stand in if it has gone). */
export const weeklyPicks = () => {
  const n = Math.floor(Date.now() / 604800000) % WEEKLY.length;
  return [...WEEKLY.slice(n), ...WEEKLY.slice(0, n)];
};
/** Festival images, the next festival first: Uttarayan (January), Holi (March), Diwali (autumn). */
export function festivalCodes(month = new Date().getMonth()) {
  const holi = ab('0 holi e6ec');
  const diwali = ab('5 a2d1 62ec');
  if (month >= 3 && month <= 9) return [...diwali, ...KITES, ...holi];
  if (month >= 1 && month <= 2) return [...holi, ...diwali, ...KITES];
  return [...KITES, ...holi, ...diwali];
}
/** Uploaded images are numbered from 2500000; the design's own have short codes (AB-holi, AB-2). */
export const isUpload = (item) => /^AB-\d{7,}$/.test(item.code);

/** Images by code, in the order given; codes the catalogue doesn't have are left out. */
export async function fetchCodes(codes) {
  const wanted = [...new Set(codes)].slice(0, 100);
  if (!wanted.length) return [];
  const r = await api.images({ codes: wanted.join(','), page_size: wanted.length });
  const byCode = new Map(r.items.map((i) => [i.code, normalize(i)]));
  return wanted.map((c) => byCode.get(c)).filter(Boolean);
}

/** API image → what the page uses. */
export function normalize(img) {
  return {
    ...img,
    src: mediaUrl(img.url), // 960 px: cards, studio, moodboard
    thumb: mediaUrl(img.thumb_url), // 480 px: small tiles
    preview: mediaUrl(img.preview_url), // 1600 px, watermarked: the preview dialog and its download
    typeLabel: img.kind === 'photo' ? 'Photo' : img.kind === 'vector' ? 'Vector' : 'Illustration',
  };
}

/* ---------- search state ---------- */

export const blank = () => ({
  q: '', cat: 'All', type: 'All images', mood: 'Any', format: 'Any', place: 'Any', event: 'Any',
  group: null, // { title, collection } from the server, or { title, items } for a fixed list
  favs: false,
  personal: null, // Style Match results (items)
});

/** Query parameters for /api/images. */
export function apiParams(s, categories) {
  return {
    q: s.q || undefined,
    category: s.cat === 'All' ? undefined : categories.find((c) => c.name === s.cat)?.slug,
    kind: KIND[s.type],
    mood: s.mood === 'Any' ? undefined : s.mood.toLowerCase(),
    orientation: s.format === 'Any' ? undefined : s.format.toLowerCase(),
    location: s.place === 'Any' ? undefined : s.place,
    event: s.event === 'Any' ? undefined : s.event,
    collection: s.group?.collection,
  };
}

/** The same filters, for fixed lists (saved images, Style Match, similar, colour matches). */
export function matches(item, s) {
  return (s.cat === 'All' || item.category === s.cat)
    && (s.type === 'All images' || item.kind === KIND[s.type])
    && (s.mood === 'Any' || item.moods.includes(s.mood.toLowerCase()))
    && (s.place === 'Any' || item.location === s.place)
    && (s.event === 'Any' || item.event === s.event)
    && (s.format === 'Any' || item.orientation === s.format.toLowerCase());
}

/* ---------- pictures on canvas ---------- */

const loaded = new Map();
/** Loads an image for drawing on a canvas (CORS-clean, so the canvas can be exported). */
export function loadImage(url) {
  if (!loaded.has(url)) {
    const pic = new Image();
    pic.crossOrigin = 'anonymous';
    pic.src = url;
    loaded.set(url, pic.decode().then(() => pic).catch((e) => { loaded.delete(url); throw e; }));
  }
  return loaded.get(url);
}

/** Cover-fit `pic` into the box, cropping around the image's focal point. */
export function paintImage(ctx, item, pic, x, y, w, h) {
  const scale = Math.max(w / pic.naturalWidth, h / pic.naturalHeight);
  const cw = w / scale;
  const ch = h / scale;
  const [px, py] = focusOf(item).split(' ').map(parseFloat);
  ctx.drawImage(pic, (pic.naturalWidth - cw) * px / 100, (pic.naturalHeight - ch) * py / 100, cw, ch, x, y, w, h);
}

/** Canvas → JPEG object URL (the caller revokes it). */
export function canvasUrl(canvas, quality = 0.93) {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => (blob ? resolve(URL.createObjectURL(blob)) : reject(new Error('Export failed'))), 'image/jpeg', quality);
  });
}

export function saveBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

/**
 * Colour histogram for search by colour: the picture drawn on white at 56x56, counted into
 * 6x6x6 RGB bins. The server keeps the same measure for every image (backend/app/colour.py),
 * so only these 216 numbers are sent, never the file.
 */
export function histogram(pic) {
  const c = document.createElement('canvas');
  c.width = 56;
  c.height = 56;
  const ctx = c.getContext('2d', { willReadFrequently: true });
  ctx.fillStyle = 'white';
  ctx.fillRect(0, 0, 56, 56);
  ctx.drawImage(pic, 0, 0, 56, 56);
  const px = ctx.getImageData(0, 0, 56, 56).data;
  const bins = new Array(216).fill(0);
  for (let i = 0; i < px.length; i += 4) {
    bins[Math.floor(px[i] * 6 / 256) * 36 + Math.floor(px[i + 1] * 6 / 256) * 6 + Math.floor(px[i + 2] * 6 / 256)]++;
  }
  return bins;
}

export const reduceMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
export function jumpTo(id) {
  document.getElementById(id)?.scrollIntoView({ block: 'start', behavior: reduceMotion() ? 'instant' : 'smooth' });
}

/** A plan's billing period: "month", "year", "3 months". */
export const per = (m) => (m === 12 ? 'year' : m === 1 ? 'month' : `${m} months`);

export const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
