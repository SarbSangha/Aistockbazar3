import { flushActivity } from './track';

const BASE = import.meta.env.VITE_API_BASE || '';

// Sent on every call: the server refuses session-cookie changes without it (cross-site protection).
const XRW = { 'X-Requested-With': 'aisb' };

async function request(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, {
    credentials: BASE ? 'include' : 'same-origin',
    ...options,
    headers: { ...XRW, ...(options.headers || {}) },
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === 'string') detail = body.detail;
      else if (Array.isArray(body.detail)) detail = body.detail.map((d) => d.msg).join('; ');
    } catch { /* not JSON */ }
    throw Object.assign(new Error(detail), { status: res.status });
  }
  return res.status === 204 ? null : res.json();
}

/** Prefix backend-relative media URLs when the API lives on another origin. */
export const mediaUrl = (url) => (url && url.startsWith('/') ? `${BASE}${url}` : url);

export const api = {
  images: (params = {}) => {
    const qs = new URLSearchParams(
      Object.entries(params).filter(([k, v]) =>
        // An empty `codes` list is meaningful (empty cart → no results), so keep it.
        v !== undefined && v !== null && v !== 'all' && (v !== '' || k === 'codes')),
    );
    return request(`/api/images?${qs}`);
  },
  image: (code) => request(`/api/images/${encodeURIComponent(code)}`),
  similar: (code, limit = 24) => request(`/api/images/${encodeURIComponent(code)}/similar?limit=${limit}`),
  /** Images like all of these together (Style Match). */
  recommend: (codes, limit = 24) =>
    request(`/api/images/recommend?${new URLSearchParams({ codes: codes.join(','), limit })}`),
  places: () => request('/api/images/places'),
  /** Search by colour: send a reference picture's 216-bin histogram, get the closest images. */
  colourMatch: (bins, exclude, limit = 12) => request('/api/images/colour-match', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ bins, exclude, limit }),
  }),
  categories: () => request('/api/categories'),
  collections: () => request('/api/collections'),

  /** The free watermarked JPEG. Resolves to a Blob; the server counts the download. */
  async preview(code) {
    const res = await fetch(`${BASE}/api/images/${encodeURIComponent(code)}/preview`);
    if (!res.ok) throw Object.assign(new Error(`Download failed (${res.status})`), { status: res.status });
    return res.blob();
  },
};

export const formatINR = (n) => `₹${Number(n).toLocaleString('en-IN')}`;
export const formatCount = (n) => Number(n).toLocaleString('en-IN');

const json = (method, body) => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: body === undefined ? undefined : JSON.stringify(body),
});

const query = (params = {}) => new URLSearchParams(
  Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '' && v !== 'any'),
);

/* ---------- customer accounts ---------- */

export const authApi = {
  config: () => request('/api/auth/config'),
  me: () => request('/api/auth/me'),
  // Whoever is signed in when activity arrives is who did it, so send what is waiting before that changes.
  signup: (body) => flushActivity().then(() => request('/api/auth/signup', json('POST', body))),
  login: (body) => flushActivity().then(() => request('/api/auth/login', json('POST', body))),
  google: (credential) => flushActivity().then(() => request('/api/auth/google', json('POST', { credential }))),
  logout: () => flushActivity().then(() => request('/api/auth/logout', json('POST'))),
  changePassword: (body) => request('/api/auth/password', json('POST', body)),
  plans: () => request('/api/plans'),
  account: () => request('/api/account'),
  requestPlan: (plan, message = '') => request('/api/account/requests', json('POST', { plan, message })),
  withdrawRequest: (id) => request(`/api/account/requests/${id}`, json('DELETE')),
  licences: (params = {}) => request(`/api/account/licences?${query(params)}`),
  license: (code) => request('/api/account/licences', json('POST', { code })),
  /** Downloads a licensed original. Resolves to a Blob. */
  async original(code) {
    const res = await fetch(`${BASE}/api/account/licences/${encodeURIComponent(code)}/download`,
      { credentials: BASE ? 'include' : 'same-origin', headers: XRW });
    if (!res.ok) throw Object.assign(new Error(`Download failed (${res.status})`), { status: res.status });
    return res.blob();
  },
};

/* ---------- admin ---------- */

export const adminApi = {
  session: () => request('/api/admin/session'),
  setup: (body) => request('/api/admin/setup', json('POST', body)),
  images: (params = {}) => request(`/api/images?${query(params)}`),
  update: (code, changes) => request(`/api/images/${encodeURIComponent(code)}`, json('PATCH', changes)),
  remove: (code) => request(`/api/images/${encodeURIComponent(code)}`, { method: 'DELETE' }),
  /** AI suggestion for one image's details; saves nothing. */
  describe(file, { note = '', sha256 = '' } = {}) {
    const form = new FormData();
    form.append('file', file, 'image.jpg');
    form.append('note', note);
    form.append('sha256', sha256);
    return request('/api/admin/describe', { method: 'POST', body: form });
  },
  createCategory: (name) => request('/api/categories', json('POST', { name })),

  stats: () => request('/api/admin/stats'),
  plans: () => request('/api/admin/plans'),
  createPlan: (body) => request('/api/admin/plans', json('POST', body)),
  updatePlan: (id, body) => request(`/api/admin/plans/${id}`, json('PATCH', body)),
  customers: (params) => request(`/api/admin/customers?${query(params)}`),
  customer: (id) => request(`/api/admin/customers/${id}`),
  customerActivity: (id, params) => request(`/api/admin/customers/${id}/activity?${query(params)}`),
  signOutCustomer: (id) => request(`/api/admin/customers/${id}/sign-out`, json('POST')),
  browsing: (params) => request(`/api/admin/browsing?${query(params)}`),
  insights: (params) => request(`/api/admin/insights?${query(params)}`),
  createCustomer: (body) => request('/api/admin/customers', json('POST', body)),
  updateCustomer: (id, body) => request(`/api/admin/customers/${id}`, json('PATCH', body)),
  resetCustomerPassword: (id) => request(`/api/admin/customers/${id}/password-reset`, json('POST')),
  activate: (id, body) => request(`/api/admin/customers/${id}/activate`, json('POST', body)),
  extend: (id, body) => request(`/api/admin/customers/${id}/subscription/extend`, json('POST', body)),
  cancel: (id, body) => request(`/api/admin/customers/${id}/subscription/cancel`, json('POST', body)),
  adjustCredits: (id, body) => request(`/api/admin/customers/${id}/credits`, json('POST', body)),
  requests: (params) => request(`/api/admin/requests?${query(params)}`),
  declineRequest: (id) => request(`/api/admin/requests/${id}/decline`, json('POST')),
  payments: (params) => request(`/api/admin/payments?${query(params)}`),
  licences: (params) => request(`/api/admin/licences?${query(params)}`),
  team: () => request('/api/admin/team'),
  addStaff: (body) => request('/api/admin/team', json('POST', body)),
  updateStaff: (id, body) => request(`/api/admin/team/${id}`, json('PATCH', body)),
  resetStaffPassword: (id) => request(`/api/admin/team/${id}/password-reset`, json('POST')),
  activity: (params) => request(`/api/admin/activity?${query(params)}`),

  /** Upload one image with its details. Uses XHR so the caller can show progress (0 to 1). */
  upload(file, fields, onProgress) {
    return new Promise((resolve, reject) => {
      const form = new FormData();
      form.append('file', file);
      Object.entries(fields).forEach(([k, v]) => form.append(k, Array.isArray(v) ? v.join(',') : String(v)));
      const xhr = new XMLHttpRequest();
      xhr.open('POST', `${BASE}/api/images`);
      xhr.withCredentials = !!BASE;
      Object.entries(XRW).forEach(([k, v]) => xhr.setRequestHeader(k, v));
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
      xhr.onload = () => {
        let body = null;
        try { body = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
        if (xhr.status >= 200 && xhr.status < 300) return resolve(body);
        const detail = typeof body?.detail === 'string' ? body.detail
          : Array.isArray(body?.detail) ? body.detail.map((d) => d.msg).join('; ')
          : `Upload failed (${xhr.status})`;
        return reject(Object.assign(new Error(detail), { status: xhr.status }));
      };
      xhr.onerror = () => reject(new Error('Network error: is the server running?'));
      xhr.send(form);
    });
  },
};
