// Thin Fetch API wrapper for the local backend.

export class ApiError extends Error {
  constructor(message, status = 0, detail = null, code = '') {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.code = code;
  }
}

function messageFromDetail(detail, status) {
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const parts = detail.map((d) => {
      const loc = Array.isArray(d.loc) ? d.loc.filter((x) => x !== 'body').join('.') : '';
      return loc ? `${loc}: ${d.msg || ''}` : (d.msg || '');
    }).filter(Boolean);
    if (parts.length) return `请求参数有误：${parts.join('；')}`;
  }
  if (detail && typeof detail === 'object' && detail.message) return detail.message;
  if (status === 0) return '无法连接到本地服务，请确认程序仍在运行。';
  return `请求失败（HTTP ${status}）`;
}

async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(path, options);
  } catch (err) {
    throw new ApiError('无法连接到本地服务，请确认程序仍在运行。', 0, null, 'network');
  }
  const contentType = response.headers.get('content-type') || '';
  let data = null;
  if (contentType.includes('application/json')) {
    try { data = await response.json(); } catch { data = null; }
  }
  if (!response.ok) {
    const detail = data && Object.prototype.hasOwnProperty.call(data, 'detail') ? data.detail : null;
    const code = detail && typeof detail === 'object' && !Array.isArray(detail) ? (detail.code || '') : '';
    throw new ApiError(messageFromDetail(detail, response.status), response.status, detail, code);
  }
  return data;
}

function jsonOptions(method, body) {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body ?? {}),
  };
}

export const api = {
  getConfig: () => request('/api/config'),
  getExampleDeck: (lang = 'en') => request(`/api/example-deck?lang=${encodeURIComponent(lang)}`),

  // Manual single-card search & print list workflow
  searchCards: ({ name = '', set_code = '', number = '', refresh = false } = {}) => {
    const params = new URLSearchParams();
    if (name) params.set('name', name);
    if (set_code) params.set('set_code', set_code);
    if (number) params.set('number', number);
    if (refresh) params.set('refresh', '1');
    return request(`/api/cards/search?${params.toString()}`);
  },
  createPrintList: (name = '') => request('/api/print-lists', jsonOptions('POST', { name })),
  addCardToPrintList: (listId, cardKey, quantity = 1) =>
    request(`/api/print-lists/${listId}/items/from-card`, jsonOptions('POST', { card_key: cardKey, quantity })),
  addCardWithManualImage: (listId, cardKey, quantity, file) => {
    const form = new FormData();
    form.append('card_key', cardKey);
    form.append('quantity', String(quantity || 1));
    form.append('file', file, file.name);
    return request(`/api/print-lists/${listId}/items/from-card-manual`, { method: 'POST', body: form });
  },
  addCustomCardToPrintList: (listId, payload, file) => {
    const form = new FormData();
    form.append('name', payload.name);
    form.append('set_code', payload.setCode || '');
    form.append('number', payload.number || '');
    form.append('quantity', String(payload.quantity || 1));
    form.append('file', file, file.name);
    return request(`/api/print-lists/${listId}/items/custom`, { method: 'POST', body: form });
  },
  deletePrintListItem: (listId, itemId) =>
    request(`/api/print-lists/${listId}/items/${itemId}`, { method: 'DELETE' }),
  clearPrintListItems: (listId) =>
    request(`/api/print-lists/${listId}/items`, { method: 'DELETE' }),

  parseDeck: (text) => request('/api/decks/parse', jsonOptions('POST', { text })),
  createDeck: (name, text, match = true) => request('/api/decks', jsonOptions('POST', { name, text, match })),

  listDecks: () => request('/api/decks'),
  getDeck: (deckId) => request(`/api/decks/${deckId}`),
  updateDeck: (deckId, payload) => request(`/api/decks/${deckId}`, jsonOptions('PATCH', payload)),
  deleteDeck: (deckId) => request(`/api/decks/${deckId}`, { method: 'DELETE' }),
  saveDeck: (deckId) => request(`/api/decks/${deckId}/save`, { method: 'POST' }),

  updateItem: (deckId, itemId, payload) => request(`/api/decks/${deckId}/items/${itemId}`, jsonOptions('PATCH', payload)),
  bulkItems: (deckId, payload) => request(`/api/decks/${deckId}/items/bulk`, jsonOptions('POST', payload)),
  matchDeck: (deckId, payload) => request(`/api/decks/${deckId}/match`, jsonOptions('POST', payload)),
  confirmItem: (deckId, itemId, cardKey) => request(`/api/decks/${deckId}/items/${itemId}/confirm`, jsonOptions('POST', { card_key: cardKey })),
  searchItem: (deckId, itemId) => request(`/api/decks/${deckId}/items/${itemId}/search`, jsonOptions('POST', { force_refresh: true })),
  skipItem: (deckId, itemId) => request(`/api/decks/${deckId}/items/${itemId}/skip`, { method: 'POST' }),

  uploadManualImage: (deckId, itemId, file) => {
    const form = new FormData();
    form.append('file', file, file.name);
    return request(`/api/decks/${deckId}/items/${itemId}/manual-image`, { method: 'POST', body: form });
  },
  uploadBackImage: (file) => {
    const form = new FormData();
    form.append('file', file, file.name);
    return request('/api/back-image', { method: 'POST', body: form });
  },

  preflight: (deckId, mode = 'both') => request(`/api/decks/${deckId}/preflight?mode=${encodeURIComponent(mode)}`, { method: 'POST' }),
  exportPdf: (deckId, payload) => request(`/api/decks/${deckId}/export`, jsonOptions('POST', payload)),
  calibrationUrl: (deckId) => `/api/decks/${deckId}/calibration.pdf?t=${Date.now()}`,
};
