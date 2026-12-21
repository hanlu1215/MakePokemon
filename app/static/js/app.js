// Pokémon TCG Print Studio — single-page vanilla JS frontend.
import { api, ApiError } from './api.js';
import {
  icon, esc, fmtDateTime, fmtClock, fmtBytes, fmtNum, fmtMm, debounce, pad2,
  computeLayout, slotPosition, cropMarkSegments, buildPrintCards, imgTag,
  STATUS_META, FILTERS, itemPassesFilter, PAPER_LABELS, FALLBACK_PAPERS, MODE_LABELS,
} from './utils.js';

const CATEGORY_LABELS = { pokemon: '宝可梦', trainer: '训练家', energy: '能量' };
const SIDE_LABELS = { front: '正面', back: '背面' };
const FLIP_LABELS = { long: '长边翻转', short: '短边翻转' };

function newSearchState() {
  return {
    name: '', setCode: '', number: '',
    loading: false, refreshing: false, hasSearched: false,
    results: null, meta: null, errors: [], query: null,
    addBusy: new Set(),
    listBusy: false,
    uploadBusyKey: null,
    custom: {
      name: '', setCode: '', number: '', quantity: 1,
      file: null, fileLabel: '', previewUrl: '', loading: false, autoName: '',
    },
  };
}

const state = {
  config: null,
  deck: null,
  step: 1,
  // step 1: manual single-card search & print list
  search: newSearchState(),
  // print list page (step 2)
  matchFilter: 'ALL',
  matchQuery: '',
  busyItems: new Set(),
  batchBusy: null,
  pendingManualItemId: null,
  pendingResultUpload: null,
  candidateModalItemId: null,
  // modals
  historyOpen: false,
  historyDecks: [],
  historyLoading: false,
  historyError: '',
  confirmDialog: null,
  // print settings
  draftSettings: null,
  settingsVersion: 0,
  dirtySettings: false,
  savingSettings: false,
  settingsError: '',
  lastSavedAt: null,
  saveSeq: 0,
  backUploading: false,
  previewPage: 0,
  previewSide: 'front',
  // export
  preflight: null,
  preflightLoading: false,
  preflightError: '',
  allowLowRes: false,
  exportBusy: null,
  lastExport: null,
  saveProjectBusy: false,
};

const els = {
  main: document.getElementById('main'),
  modalRoot: document.getElementById('modal-root'),
  toastRoot: document.getElementById('toast-root'),
  providerBadge: document.getElementById('provider-badge'),
  deckChip: document.getElementById('deck-chip'),
  globalFile: document.getElementById('global-file-input'),
};

// ===========================================================================
// Toasts
// ===========================================================================
function toast(message, type = 'info', timeout = null) {
  const icons = { success: 'checkCircle', error: 'alertCircle', warning: 'alertTriangle', info: 'info' };
  const el = document.createElement('div');
  el.className = `toast toast-${type}`;
  el.setAttribute('role', type === 'error' ? 'alert' : 'status');
  el.innerHTML = `${icon(icons[type] || 'info', 18)}<div class="toast-msg">${esc(message)}</div><button class="toast-close" type="button" aria-label="关闭提示">${icon('x', 14)}</button>`;
  const remove = () => {
    if (!el.isConnected) return;
    el.classList.add('leaving');
    setTimeout(() => el.remove(), 180);
  };
  el.querySelector('.toast-close').addEventListener('click', remove);
  while (els.toastRoot.children.length >= 4) els.toastRoot.firstElementChild.remove();
  els.toastRoot.appendChild(el);
  const ms = timeout ?? (type === 'error' ? 6500 : type === 'warning' ? 5200 : 4200);
  if (ms > 0) setTimeout(remove, ms);
}

// ===========================================================================
// Global image error fallback
// ===========================================================================
document.addEventListener('error', (event) => {
  const img = event.target;
  if (!img || img.tagName !== 'IMG' || !img.dataset.fallback) return;
  const kind = img.dataset.fallback;
  const text = img.dataset.fallbackText || '图片无法显示';
  const el = document.createElement('div');
  if (kind === 'paper') {
    el.className = 'placeholder';
    el.innerHTML = `${icon('alertTriangle', 20)}<span>${esc(text)}</span>`;
  } else if (kind === 'thumb') {
    el.className = 'thumb-placeholder';
    el.innerHTML = `${icon('image', 22)}<span>${esc(text)}</span>`;
  } else if (kind === 'modal') {
    el.style.cssText = 'display:flex;flex-direction:column;align-items:center;gap:6px;color:var(--muted);font-size:12px;text-align:center;padding:12px';
    el.innerHTML = `${icon('image', 28)}<span>${esc(text)}</span>`;
  } else if (kind === 'result') {
    el.className = 'result-thumb-empty';
    el.innerHTML = `${icon('image', 26)}<span>${esc(text)}</span>`;
  } else {
    el.innerHTML = icon('image', 18);
  }
  img.replaceWith(el);
}, true);

// ===========================================================================
// Core helpers
// ===========================================================================
function getItem(itemId) {
  return (state.deck?.items || []).find((item) => item.id === Number(itemId));
}

function persistDeckId(deckId) {
  try {
    if (deckId) localStorage.setItem('pokeprint.lastDeckId', String(deckId));
    else localStorage.removeItem('pokeprint.lastDeckId');
  } catch { /* storage may be unavailable */ }
}

function setDeck(deck, { persist = true } = {}) {
  state.deck = deck;
  if (persist) persistDeckId(deck.id);
  state.draftSettings = deck ? structuredClone(deck.settings) : null;
  state.dirtySettings = false;
  state.savingSettings = false;
  state.settingsError = '';
  state.settingsVersion = 0;
  state.preflight = null;
  state.preflightError = '';
  state.preflightLoading = false;
  state.allowLowRes = false;
  state.lastExport = null;
  state.previewPage = 0;
  state.previewSide = 'front';
  state.exportBusy = null;
  state.candidateModalItemId = null;
}

function clearCurrentDeck() {
  state.deck = null;
  persistDeckId(null);
  state.draftSettings = null;
  state.preflight = null;
  state.lastExport = null;
  state.step = 1;
}

function countStatuses(items) {
  const counts = { MATCHED: 0, MANUAL: 0, AMBIGUOUS: 0, NOT_FOUND: 0, SKIPPED: 0 };
  for (const item of items || []) counts[item.status] = (counts[item.status] || 0) + 1;
  return counts;
}

function validateClientImage(file) {
  if (!file) return false;
  const limits = state.config?.limits || {};
  const maxBytes = limits.max_upload_bytes || 15 * 1024 * 1024;
  const ext = (file.name.match(/\.[^.]+$/) || [''])[0].toLowerCase();
  if (!['.jpg', '.jpeg', '.png', '.webp'].includes(ext)) {
    toast('仅支持 JPG、PNG、WEBP 图片。', 'error');
    return false;
  }
  if (file.size > maxBytes) {
    toast(`图片文件过大，最大允许 ${Math.floor(maxBytes / (1024 * 1024))} MB。`, 'error');
    return false;
  }
  return true;
}

function triggerDownload(url) {
  const a = document.createElement('a');
  a.href = url;
  a.download = '';
  a.style.display = 'none';
  document.body.appendChild(a);
  a.click();
  a.remove();
}

// ===========================================================================
// Header & stepper
// ===========================================================================
function renderHeader() {
  const providers = state.config?.providers;
  const badge = els.providerBadge;
  if (!badge) return;
  if (!providers) {
    badge.className = 'provider-badge';
    badge.textContent = '正在连接本地服务…';
    badge.title = '';
  } else if (!providers.online_enabled) {
    badge.className = 'provider-badge';
    badge.textContent = '离线模式 · 仅本地缓存';
    badge.title = '在线数据源已关闭，仅使用已经缓存的卡牌与图片。';
  } else if (providers.cardcorpus_configured) {
    badge.className = 'provider-badge tone-success';
    badge.textContent = '简中卡库已启用';
    badge.title = '优先检索 CardCorpus 简体中文卡库，并自动匹配高清简中卡图；未收录的卡牌再回退到 Scrydex / PokemonTCG API。';
  } else if (providers.scrydex_configured) {
    badge.className = 'provider-badge tone-success';
    badge.textContent = 'Scrydex 已配置';
    const scope = providers.scrydex_language_scope === 'all' ? 'API 返回的全部语言' : providers.scrydex_language_scope;
    badge.title = `优先使用 Scrydex。语言范围：${scope}。PokemonTCG API 作为回退数据源。`;
  } else {
    const fallback = (providers.providers || []).filter((p) => p.online && p.configured);
    if (fallback.length) {
      badge.className = 'provider-badge tone-warning';
      badge.textContent = '兼容数据源模式';
      badge.title = 'Scrydex 未配置（缺少 SCRYDEX_API_KEY / SCRYDEX_TEAM_ID），将使用 PokemonTCG API（兼容性数据源，可能已弃用）。';
    } else {
      badge.className = 'provider-badge';
      badge.textContent = '仅本地缓存';
      badge.title = '没有可用的在线数据源，仅使用本地缓存。';
    }
  }

  if (els.deckChip) {
    if (state.deck && state.deck.items.length) {
      els.deckChip.textContent = `${state.deck.name} · ${state.deck.stats.print_total} 张待打印`;
      els.deckChip.classList.remove('hidden');
    } else {
      els.deckChip.classList.add('hidden');
    }
  }

  document.querySelectorAll('.step-btn').forEach((btn) => {
    const n = Number(btn.dataset.step);
    btn.classList.toggle('active', n === state.step);
    btn.classList.toggle('done', Boolean(state.deck) && n < state.step);
    btn.disabled = n > 1 && !state.deck;
    if (n === state.step) btn.setAttribute('aria-current', 'step');
    else btn.removeAttribute('aria-current');
  });
}

function updateDeckChipOnly() {
  if (!els.deckChip) return;
  if (state.deck && state.deck.items.length) {
    els.deckChip.textContent = `${state.deck.name} · ${state.deck.stats.print_total} 张待打印`;
    els.deckChip.classList.remove('hidden');
  } else {
    els.deckChip.classList.add('hidden');
  }
}

// ===========================================================================
// Modals
// ===========================================================================
function renderModal() {
  if (state.candidateModalItemId != null) {
    const item = getItem(state.candidateModalItemId);
    if (!item) {
      state.candidateModalItemId = null;
      renderModal();
      return;
    }
    const cards = (item.candidates || []).map((c) => candidateModalCardHtml(c, item)).join('');
    els.modalRoot.innerHTML = `
      <div class="modal-backdrop" data-action="modal-backdrop">
        <div class="modal modal-lg" role="dialog" aria-modal="true" aria-label="候选卡牌">
          <div class="modal-head">
            <div>
              <div class="modal-title">选择候选卡牌：${esc(item.name)}</div>
              <div class="modal-sub">请人工核对卡牌图片、系列、编号与语言。系统不会在存在歧义时自动选择。</div>
            </div>
            <button class="modal-close" type="button" data-action="modal-close" aria-label="关闭">${icon('x', 17)}</button>
          </div>
          <div class="modal-body">
            ${item.candidates.length ? `<div class="candidate-modal-grid">${cards}</div>` : `<div class="list-empty">没有候选卡牌，请重新搜索或手动上传图片。</div>`}
          </div>
          <div class="modal-foot">
            <button class="btn btn-secondary" type="button" data-action="upload-manual" data-item-id="${item.id}">${icon('upload', 16)} 手动上传图片替换</button>
            <button class="btn btn-secondary" type="button" data-action="modal-close">关闭</button>
          </div>
        </div>
      </div>`;
    document.body.classList.add('modal-open');
    return;
  }

  if (state.confirmDialog) {
    const d = state.confirmDialog;
    els.modalRoot.innerHTML = `
      <div class="modal-backdrop" data-action="modal-backdrop">
        <div class="modal modal-sm" role="dialog" aria-modal="true" aria-label="${esc(d.title)}">
          <div class="modal-head">
            <div class="modal-title">${esc(d.title)}</div>
            <button class="modal-close" type="button" data-action="confirm-cancel" aria-label="关闭" ${d.busy ? 'disabled' : ''}>${icon('x', 17)}</button>
          </div>
          <div class="modal-body"><div class="confirm-body">${esc(d.message)}</div></div>
          <div class="modal-foot">
            <button class="btn btn-secondary" type="button" data-action="confirm-cancel" ${d.busy ? 'disabled' : ''}>取消</button>
            <button class="btn ${d.danger ? 'btn-danger-solid' : 'btn-primary'}" type="button" data-action="confirm-ok" ${d.busy ? 'disabled' : ''}>
              ${d.busy ? '<span class="spinner"></span>' : ''}${esc(d.confirmLabel || '确认')}
            </button>
          </div>
        </div>
      </div>`;
    document.body.classList.add('modal-open');
    return;
  }

  if (state.historyOpen) {
    let body;
    if (state.historyLoading) {
      body = `<div class="empty-state"><span class="spinner spinner-lg"></span><p>正在加载项目列表…</p></div>`;
    } else if (state.historyError) {
      body = `<div class="notice tone-danger">${icon('alertCircle', 18)}<div>${esc(state.historyError)}</div></div>`;
    } else if (!state.historyDecks.length) {
      body = `<div class="empty-state"><span class="empty-icon">${icon('folder', 26)}</span><h3>还没有打印清单</h3><p>搜索并添加第一张卡牌时，会自动创建项目并保存在本地数据库中。</p></div>`;
    } else {
      body = `<div class="history-list">${state.historyDecks.map(historyItemHtml).join('')}</div>`;
    }
    els.modalRoot.innerHTML = `
      <div class="modal-backdrop" data-action="modal-backdrop">
        <div class="modal modal-lg" role="dialog" aria-modal="true" aria-label="卡组项目">
          <div class="modal-head">
            <div>
              <div class="modal-title">卡组项目</div>
              <div class="modal-sub">打印清单与设置保存在本地 SQLite（data/pokeprint.db）。打开已有项目可继续添加卡牌、调整排版并重新生成 PDF。</div>
            </div>
            <button class="modal-close" type="button" data-action="modal-close" aria-label="关闭">${icon('x', 17)}</button>
          </div>
          <div class="modal-body">${body}</div>
          <div class="modal-foot">
            <button class="btn btn-secondary" type="button" data-action="history-refresh" ${state.historyLoading ? 'disabled' : ''}>${icon('refresh', 15)} 刷新</button>
            <button class="btn btn-primary" type="button" data-action="history-new">${icon('plus', 16)} 新建空白清单</button>
          </div>
        </div>
      </div>`;
    document.body.classList.add('modal-open');
    return;
  }

  els.modalRoot.innerHTML = '';
  document.body.classList.remove('modal-open');
}

function historyItemHtml(deck) {
  const counts = deck.status_counts || {};
  const current = state.deck && state.deck.id === deck.id;
  const pending = (counts.AMBIGUOUS || 0) + (counts.NOT_FOUND || 0);
  return `
    <div class="history-item ${current ? 'current' : ''}">
      <div class="history-icon">${icon('cards', 20)}</div>
      <div class="history-info">
        <div class="history-name">${esc(deck.name)} ${current ? '<span class="pill tone-primary">当前</span>' : ''}</div>
        <div class="history-meta">
          <span>${deck.total_cards} 张 · ${deck.entry_count} 项</span>
          <span>已确认 ${counts.MATCHED || 0}${counts.MANUAL ? ` + 手动 ${counts.MANUAL}` : ''}</span>
          ${pending ? `<span class="pill tone-warning">待处理 ${pending}</span>` : '<span class="pill tone-success">已就绪</span>'}
          <span>${fmtDateTime(deck.updated_at)}</span>
        </div>
      </div>
      <div class="history-actions">
        <button class="btn btn-primary btn-sm" type="button" data-action="history-open" data-deck-id="${deck.id}">打开</button>
        <button class="btn btn-danger btn-sm btn-icon" type="button" data-action="history-delete" data-deck-id="${deck.id}" title="删除项目" aria-label="删除项目 ${esc(deck.name)}">${icon('trash', 15)}</button>
      </div>
    </div>`;
}

async function loadHistory() {
  state.historyLoading = true;
  state.historyError = '';
  renderModal();
  try {
    const res = await api.listDecks();
    state.historyDecks = res.decks || [];
  } catch (err) {
    state.historyError = err.message || '加载项目列表失败';
    state.historyDecks = [];
  } finally {
    state.historyLoading = false;
    renderModal();
  }
}

function openHistory() {
  if (state.step === 3 && state.dirtySettings) saveSettingsNow();
  state.candidateModalItemId = null;
  state.confirmDialog = null;
  state.historyOpen = true;
  loadHistory();
}

function closeTransientModals() {
  state.candidateModalItemId = null;
  state.historyOpen = false;
  state.confirmDialog = null;
  renderModal();
}

function openConfirm(opts) {
  state.confirmDialog = {
    title: opts.title || '确认操作',
    message: opts.message || '',
    confirmLabel: opts.confirmLabel || '确认',
    danger: Boolean(opts.danger),
    onConfirm: opts.onConfirm || (() => {}),
    busy: false,
  };
  renderModal();
}

async function runConfirm() {
  const d = state.confirmDialog;
  if (!d || d.busy) return;
  d.busy = true;
  renderModal();
  let ok = true;
  try {
    await d.onConfirm();
  } catch (err) {
    ok = false;
    toast(err.message || '操作失败', 'error');
  }
  d.busy = false;
  state.confirmDialog = null;
  if (!ok) {
    renderModal();
    return;
  }
  if (state.historyOpen) await loadHistory();
  else renderModal();
}

function cancelConfirm() {
  state.confirmDialog = null;
  renderModal();
}

function candidateInlineHtml(c, item) {
  const lang = [c.language_code, c.language].filter(Boolean).join(' · ') || '未知语言';
  return `
    <div class="candidate-card">
      <div class="candidate-thumb">${c.image_url ? imgTag(c.image_url, c.name, 'candidate', '无图') : icon('image', 18)}</div>
      <div class="candidate-info">
        <div class="candidate-name" title="${esc(c.name)}">${esc(c.name)}</div>
        <div class="candidate-meta" title="${esc(c.set_name)}">${esc(c.set_name || '未知系列')} · ${esc(c.set_code || '?')} ${esc(c.card_number || '?')}</div>
        <div class="candidate-lang-row">
          <span class="pill tone-muted">${esc(lang)}</span>
          <span class="pill tone-muted">${esc(c.source || '')}</span>
        </div>
      </div>
      <div class="candidate-actions">
        <button class="btn btn-primary btn-sm" type="button" data-action="confirm-candidate" data-item-id="${item.id}" data-card-key="${esc(c.key)}" ${state.busyItems.has(item.id) ? 'disabled' : ''}>使用此卡</button>
      </div>
    </div>`;
}

function candidateModalCardHtml(c, item) {
  const selected = item.selected_card && item.selected_card.key === c.key;
  const lang = [c.language_code, c.language].filter(Boolean).join(' · ') || '未知语言';
  return `
    <div class="candidate-modal-card ${selected ? 'selected' : ''}">
      <div class="candidate-modal-img">${c.image_url ? imgTag(c.image_url, c.name, 'modal', '图片无法加载') : icon('image', 32)}</div>
      <div class="candidate-modal-body">
        <div class="candidate-modal-name">${esc(c.name)}</div>
        <div class="candidate-meta" title="${esc(c.set_name)}">${esc(c.set_name || '未知系列')}</div>
        <div class="candidate-meta mono">${esc(c.set_code || '?')} ${esc(c.card_number || '?')}${c.set_name ? '' : ''}</div>
        <div class="candidate-lang-row">
          <span class="pill tone-muted">${esc(lang)}</span>
          <span class="pill tone-muted">${esc(c.source || '')}</span>
          ${selected ? '<span class="pill tone-success">当前使用</span>' : ''}
        </div>
        <button class="btn btn-primary btn-sm btn-block" type="button" data-action="confirm-candidate" data-item-id="${item.id}" data-card-key="${esc(c.key)}" ${state.busyItems.has(item.id) ? 'disabled' : ''}>${icon('check', 14)} 使用这张卡</button>
      </div>
    </div>`;
}

// ===========================================================================
// Step 1 — Manual single-card search & add
// ===========================================================================
function resetSearchState() {
  if (state.search && state.search.custom && state.search.custom.previewUrl) {
    try { URL.revokeObjectURL(state.search.custom.previewUrl); } catch { /* ignore */ }
  }
  state.search = newSearchState();
}

function defaultListName() {
  const d = new Date();
  return `打印清单 ${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

function sourceLabel(source) {
  return {
    cache: '本地缓存', cardcorpus: '简中卡库 CardCorpus', scrydex: 'Scrydex', pokemontcg: 'PokemonTCG API',
    fake: '在线数据源', none: '无数据源',
  }[source] || source || '未知来源';
}

// Effective-DPI warning threshold shared with the backend (2% tolerance, so
// the official 733×1024 assets at ~296 DPI are accepted).
function dpiWarnThreshold(warnDpi = 300) {
  const base = Number(warnDpi) > 0 ? Number(warnDpi) : 300;
  return base * 0.98;
}

function maxUploadMb() {
  return Math.floor((state.config?.limits?.max_upload_bytes || 15 * 1024 * 1024) / (1024 * 1024));
}

function cardDpiBadge(card) {
  let dpi = card && Number.isFinite(Number(card.dpi)) ? Number(card.dpi) : null;
  if (dpi == null && card && card.image_width && card.image_height) {
    dpi = Math.min(card.image_width / (63 / 25.4), card.image_height / (88 / 25.4));
  }
  if (dpi == null) return '';
  const rounded = Math.round(dpi);
  const low = rounded < dpiWarnThreshold();
  return `<span class="pill ${low ? 'tone-warning' : 'tone-success'}" title="按标准 63 × 88 mm 卡位估算的有效分辨率">${icon(low ? 'alertTriangle' : 'checkCircle', 12)} ${rounded} DPI</span>`;
}

function countCardInList(cardKey) {
  if (!state.deck) return 0;
  const item = state.deck.items.find(
    (i) => (i.status === 'MATCHED' || i.status === 'MANUAL') && i.linked_card_key === cardKey,
  );
  return item ? item.quantity : 0;
}

function resultNeedsManualHd(card) {
  if (!card) return false;
  if (!card.image_url) return true;
  // Same tolerance as the PDF preflight: 733 × 1024 (~296 DPI) and above pass.
  const threshold = dpiWarnThreshold();
  if (card.dpi != null && Number(card.dpi) < threshold) return true;
  return Boolean(card.image_width && card.image_height && Math.min(
    card.image_width / (63 / 25.4), card.image_height / (88 / 25.4),
  ) < threshold);
}

function searchResultCardHtml(card) {
  const key = String(card.key);
  const inList = countCardInList(card.key);
  const listItem = state.deck
    ? state.deck.items.find((i) => (i.status === 'MATCHED' || i.status === 'MANUAL') && i.linked_card_key === card.key)
    : null;
  const manualOverride = Boolean(listItem && listItem.status === 'MANUAL' && listItem.image_source === 'manual' && listItem.effective_dpi != null);
  const busy = state.search.addBusy.has(card.key);
  const lang = [card.language_code, card.language].filter(Boolean).join(' · ') || '未知语言';
  const thumb = card.image_url
    ? imgTag(card.image_url, card.name, 'result', '图片无法加载')
    : `<div class="result-thumb-empty">${icon('image', 26)}<span>暂无图片</span></div>`;
  const low = card.dpi != null && Number(card.dpi) < dpiWarnThreshold();
  const needsHd = resultNeedsManualHd(card);
  const uploading = state.search.uploadBusyKey === card.key;
  const dpiText = card.dpi != null ? Math.round(Number(card.dpi)) : null;
  return `
    <article class="result-card" data-card-key="${esc(key)}">
      <div class="result-thumb">${thumb}</div>
      <div class="result-body">
        <div class="result-name" title="${esc(card.name)}">${esc(card.name)}</div>
        <div class="result-set" title="${esc(card.set_name || '')}">${esc(card.set_name || '未知系列')}</div>
        <div class="result-tags">
          <span class="pill tone-primary mono">${esc(card.set_code || '?')} ${esc(card.card_number || '?')}</span>
          <span class="pill tone-muted">${esc(lang)}</span>
          ${cardDpiBadge(card)}
        </div>
        <div class="result-meta-line">
          ${icon('layers', 12)} 来源：${esc(sourceLabel(card.source))}${card.local_image ? ' · 已缓存' : ''}
          ${inList ? `<span class="pill tone-primary">已在清单 ×${inList}</span>` : ''}
          ${low && !manualOverride ? '<span class="pill tone-warning">在线图低分辨率</span>' : ''}
        </div>
        ${needsHd ? (manualOverride
          ? `<div class="result-hd-note is-ok">${icon('checkCircle', 13)}<span>清单中已使用你上传的图片（${listItem.image_width}×${listItem.image_height} px，约 ${Math.round(Number(listItem.effective_dpi))} DPI）</span></div>`
          : `<div class="result-hd-note">${icon('alertTriangle', 13)}<span>${card.image_url ? `在线图片仅约 ${dpiText} DPI，高清不足` : '没有可用的在线图片'}，可以自己上传高清图</span></div>`) : ''}
        <div class="result-actions">
          <label class="result-qty">数量
            <input type="number" inputmode="numeric" min="1" max="99" step="1" value="1" data-result-qty="${esc(key)}" aria-label="${esc(card.name)} 添加数量">
          </label>
          <button class="btn btn-primary btn-sm" type="button" data-action="add-search-result" data-card-key="${esc(key)}" ${busy ? 'disabled' : ''}>
            ${busy ? '<span class="spinner"></span> 添加中…' : `${icon('plus', 14)} 加入清单`}
          </button>
        </div>
        <button class="btn btn-sm btn-block result-upload-btn ${needsHd && !manualOverride ? 'is-needed' : ''}" type="button" data-action="upload-result-image" data-card-key="${esc(key)}" ${uploading ? 'disabled' : ''} title="${needsHd && !manualOverride ? '搜索不到高清图？上传自己的 JPG / PNG / WEBP 图片替换' : '用自己的图片替换当前卡图'}">
          ${uploading ? '<span class="spinner"></span> 正在上传…' : `${icon('upload', 13)} ${needsHd && !manualOverride ? '上传高清图片替换' : (manualOverride ? '重新上传图片' : '手动上传图片')}`}
        </button>
      </div>
    </article>`;
}

function searchDiscoveryHtml() {
  return `
    <section class="card card-pad search-help">
      <div>
        <div class="card-title">${icon('sparkles', 18)} 想打印哪张，就搜哪张</div>
        <div class="card-sub">不需要整理整套卡组列表：逐个搜索你需要的单卡，加入右侧打印清单即可。</div>
      </div>
      <div class="search-help-grid">
        <div class="help-step">
          <span class="help-step-num">1</span>
          <div><strong>输入想打印的卡牌</strong><p>优先检索<strong>简体中文卡库</strong>：简中卡名、英文卡名（如 Buddy-Buddy Poffin）或“系列代码 + 编号”（如 CSV7C 177）都可以搜索。</p></div>
        </div>
        <div class="help-step">
          <span class="help-step-num">2</span>
          <div><strong>在结果中挑选并加入清单</strong><p>每个结果都会显示图片、系列、编号、语言与分辨率。有多个版本或语言时由你选择，不会自动替你决定。</p></div>
        </div>
        <div class="help-step">
          <span class="help-step-num">3</span>
          <div><strong>调整份数并拼页打印</strong><p>在右侧清单增减份数或移除卡牌；下一步可细调打印份数、更换图片、设置卡背与双面，并导出 63 × 88 mm 的 PDF。</p></div>
        </div>
      </div>
      <div class="notice tone-info">${icon('info', 18)}<div>结果优先来自<strong>简体中文卡库</strong>（含简中卡名、系列、编号与卡图，并自动匹配高清简中卡图）；极少数暂无高清图的卡牌可点“上传高清图片替换”。卡牌数据来自 CardCorpus（cardcorpus.com），卡图版权归宝可梦公司所有。已有缓存时断网也能搜索和打印。</div></div>
    </section>`;
}

function searchQueryText() {
  const q = state.search.query;
  if (!q) return '';
  return [
    q.name ? `名称“${q.name}”` : '',
    q.code ? `系列“${q.code}”` : '',
    q.num ? `编号“${q.num}”` : '',
  ].filter(Boolean).join(' · ');
}

function searchResultsHtml() {
  const s = state.search;
  if (s.loading) {
    return `<section class="card card-pad"><div class="loading-banner"><span class="spinner spinner-lg"></span><div>${s.refreshing ? '正在重新搜索在线数据源…' : '正在搜索卡牌…'}<small>${s.refreshing ? '忽略本地缓存，重新请求简中卡库与在线数据源并下载图片' : '优先使用本地缓存，未命中时查询在线数据源'}</small></div></div></section>`;
  }
  if (!s.hasSearched) return searchDiscoveryHtml();

  const parts = [];
  const count = (s.results || []).length;
  const meta = s.meta;
  parts.push(`
    <div class="results-head">
      <div>
        <div class="card-title">${icon('search', 17)} 搜索结果 ${count ? `<span class="pill tone-primary">${count}</span>` : ''}</div>
        ${s.query ? `<div class="card-sub">查询条件：${esc(searchQueryText())}</div>` : ''}
      </div>
      <div class="toolbar-actions">
        ${meta ? `<span class="pill tone-muted">来源：${esc(sourceLabel(meta.source))}${meta.cached ? ' · 缓存命中' : ''}</span>` : ''}
        <button class="btn btn-secondary btn-sm" type="button" data-action="refresh-search" ${s.loading ? 'disabled' : ''}>${icon('refresh', 14)} 重新在线搜索</button>
      </div>
    </div>`);

  if (meta && meta.alias) {
    parts.push(`
      <div class="notice tone-info">${icon('sparkles', 18)}<div><strong>简中名称搜索：</strong>${esc(meta.alias.note)}。结果可能来自简中卡库或其他数据源，请核对卡名、卡图、系列与编号；如果仍不符合预期，可在结果卡片下方上传自己的图片。</div></div>`);
  }
  if (s.errors && s.errors.length) {
    parts.push(`
      <div class="notice tone-warning">${icon('alertTriangle', 18)}<div><strong>数据源提示：</strong>${s.errors.map(esc).join('；')}</div></div>`);
  }

  if (!count) {
    const nameHasCjk = Boolean(s.query && /[\u3400-\u4dbf\u4e00-\u9fff]/.test(s.query.name || ''));
    parts.push(`
      <section class="card">
        <div class="empty-state">
          <span class="empty-icon">${icon('searchX', 26)}</span>
          <h3>没有找到匹配的卡牌</h3>
          <p>可以尝试只输入名称的一部分、核对系列代码和编号，或点击“重新在线搜索”。如果数据库中没有这张卡，请手动添加自定义卡牌并上传图片。</p>
          ${nameHasCjk ? `<p>简中名称提示：简中卡库与在线数据源都没有返回结果，参考译名表中也没有对应条目。可以只输入卡名的一部分、核对系列代码和编号、改用英文卡名搜索，或在下方“手动添加自定义卡牌”上传图片。</p>` : ''}
          <div class="toolbar-actions" style="margin-top:6px">
            <button class="btn btn-secondary btn-sm" type="button" data-action="open-custom">${icon('plus', 14)} 手动添加自定义卡牌</button>
            <button class="btn btn-ghost btn-sm" type="button" data-action="refresh-search" ${s.loading ? 'disabled' : ''}>${icon('refresh', 14)} 重新在线搜索</button>
          </div>
        </div>
      </section>`);
  } else {
    parts.push(`<div class="result-grid">${s.results.map(searchResultCardHtml).join('')}</div>`);
  }
  return parts.join('');
}

function customFilePreviewHtml() {
  const c = state.search.custom;
  if (!c.file) {
    return `<div class="custom-file-empty">${icon('image', 22)}<span>尚未选择图片（必填）</span></div>`;
  }
  return `${c.previewUrl ? `<img src="${esc(c.previewUrl)}" alt="自定义卡牌图片预览">` : ''}
    <div class="custom-file-meta"><strong title="${esc(c.fileLabel)}">${esc(c.fileLabel)}</strong><span>${fmtBytes(c.file.size)} · 将保存为 JPEG</span></div>`;
}

function customCardHtml() {
  const c = state.search.custom;
  return `
    <details class="card custom-card-box" id="custom-box">
      <summary>${icon('plus', 16)} 找不到想要的卡？手动添加自定义卡牌 <span class="field-hint" style="font-weight:500">（自定义名称 + 上传图片）</span></summary>
      <div class="custom-card-body">
        <div class="custom-grid">
          <div class="field">
            <label class="field-label" for="custom-name">卡牌名称 <span style="color:var(--danger)">*</span> <span class="field-hint" style="font-weight:500">默认使用图片文件名，可修改</span></label>
            <input id="custom-name" class="input" type="text" maxlength="120" placeholder="选择图片后自动填入文件名，可修改" value="${esc(c.name)}" autocomplete="off">
          </div>
          <div class="field">
            <label class="field-label" for="custom-code">系列代码 <span class="field-hint" style="font-weight:500">可选</span></label>
            <input id="custom-code" class="input mono" type="text" maxlength="20" placeholder="如 CUS" value="${esc(c.setCode)}" autocomplete="off" spellcheck="false">
          </div>
          <div class="field">
            <label class="field-label" for="custom-number">卡牌编号 <span class="field-hint" style="font-weight:500">可选</span></label>
            <input id="custom-number" class="input mono" type="text" maxlength="20" placeholder="如 001" value="${esc(c.number)}" autocomplete="off" spellcheck="false">
          </div>
          <div class="field">
            <label class="field-label" for="custom-qty">数量</label>
            <input id="custom-qty" class="input" type="number" inputmode="numeric" min="1" max="99" step="1" value="${c.quantity}">
          </div>
        </div>
        <div class="custom-upload-row">
          <input id="custom-file-input" type="file" accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp" hidden>
          <div class="custom-file-preview" id="custom-file-preview">${customFilePreviewHtml()}</div>
          <div class="custom-upload-actions">
            <button class="btn btn-secondary btn-sm" type="button" data-action="custom-pick-file">${icon('upload', 15)} ${c.file ? '更换图片' : '选择图片'}</button>
            <span class="field-hint">支持 JPG / PNG / WEBP，最大 ${maxUploadMb()} MB；图片按原始比例放入卡位，不会拉伸。</span>
          </div>
        </div>
        <div class="toolbar-actions">
          <button class="btn btn-primary" id="custom-add-btn" type="button" data-action="custom-add" ${c.loading ? 'disabled' : ''}>${c.loading ? '<span class="spinner"></span> 正在添加…' : `${icon('plus', 16)} 添加到打印清单`}</button>
          <span class="field-hint">适合在线数据源找不到、或你想使用自己图片的卡牌（状态显示为“手动图片”）。</span>
        </div>
      </div>
    </details>`;
}

function listPanelHtml() {
  const deck = state.deck;
  const items = deck?.items || [];
  const count = items.length;
  const total = deck?.stats?.total_cards || 0;
  const printTotal = deck?.stats?.print_total || 0;
  const head = `
    <div class="list-panel-head">
      <div>
        <div class="card-title">${icon('layers', 17)} 当前打印清单</div>
        <div class="card-sub">${count ? `${count} 项 · 共 ${total} 张 · 已选打印 ${printTotal} 张` : '还没有添加卡牌'}</div>
      </div>
      ${count ? `<span class="pill tone-primary">${count} 项</span>` : ''}
    </div>`;

  if (!count) {
    return `${head}
      <div class="empty-state list-panel-empty">
        <span class="empty-icon">${icon('cards', 24)}</span>
        <h3>清单还是空的</h3>
        <p>在左侧搜索卡牌并点击“加入清单”，或在页面下方手动添加自定义卡牌。添加第一张卡牌时会自动创建项目。</p>
      </div>`;
  }

  const rows = items.map((item) => {
    const meta = STATUS_META[item.status] || STATUS_META.NOT_FOUND;
    const printable = item.status === 'MATCHED' || item.status === 'MANUAL';
    const thumb = item.image_url
      ? `<div class="mini-thumb">${imgTag(item.image_url, item.name, 'thumb', '')}</div>`
      : `<div class="mini-thumb"><div class="thumb-placeholder">${icon(meta.icon, 15)}</div></div>`;
    const codeText = item.set_code ? `${item.set_code}${item.number ? ` ${item.number}` : ''}` : (item.number || '');
    const warnDpi = dpiWarnThreshold(deck.settings?.warn_dpi || 300);
    const lowDpi = printable && item.effective_dpi != null && Number(item.effective_dpi) < warnDpi;
    const missingImg = printable && !item.image_url;
    const needsHd = lowDpi || missingImg;
    const bits = [];
    if (codeText) bits.push(esc(codeText));
    if (item.print_quantity !== item.quantity) bits.push(`打印 ${item.print_quantity}`);
    if (lowDpi) bits.push(`<span class="pill tone-warning" title="在线图片分辨率偏低，可上传高清图">低清</span>`);
    if (missingImg) bits.push(`<span class="pill tone-warning" title="缺少卡牌图片，可上传图片">缺图</span>`);
    if (!printable) bits.push(`<span class="pill tone-${meta.tone}">${esc(meta.label)}</span>`);
    return `
      <div class="mini-item ${printable ? '' : 'is-pending'} ${item.status === 'SKIPPED' ? 'is-skipped' : ''}" data-item-id="${item.id}">
        ${thumb}
        <div class="mini-info">
          <div class="mini-name" title="${esc(item.name)}">${esc(item.name)}</div>
          <div class="mini-meta">${bits.join(' · ')}</div>
        </div>
        <div class="mini-controls">
          <button class="mini-btn" type="button" data-action="list-dec" data-item-id="${item.id}" aria-label="减少 ${esc(item.name)} 的份数" ${item.quantity <= 1 ? 'disabled' : ''}>${icon('minus', 13)}</button>
          <span class="mini-count" title="份数">${item.quantity}</span>
          <button class="mini-btn" type="button" data-action="list-inc" data-item-id="${item.id}" aria-label="增加 ${esc(item.name)} 的份数" ${item.quantity >= 999 ? 'disabled' : ''}>${icon('plus', 13)}</button>
          ${needsHd ? `<button class="mini-btn warn mini-remove" type="button" data-action="upload-manual" data-item-id="${item.id}" aria-label="上传高清图片替换 ${esc(item.name)}" title="上传高清图片替换">${icon('upload', 13)}</button>` : ''}
          <button class="mini-btn danger mini-remove" type="button" data-action="quick-remove-item" data-item-id="${item.id}" aria-label="移除 ${esc(item.name)}" title="从清单移除（立即删除）">${icon('trash', 13)}</button>
        </div>
      </div>`;
  }).join('');

  return `${head}
    <div class="mini-list">${rows}</div>
    <div class="list-panel-foot">
      <button class="btn btn-primary btn-block btn-lg" type="button" data-action="go-step" data-step="2">下一步：确认打印清单 ${icon('chevronRight', 16)}</button>
      <div class="field-hint" style="text-align:center">继续搜索可添加更多卡牌；下一步可细调“打印份数”、更换图片或移除条目。</div>
    </div>`;
}

function updateSearchResultsDom() {
  const box = document.getElementById('search-results');
  if (box) box.innerHTML = searchResultsHtml();
}

function updateListPanelDom() {
  const panel = document.getElementById('list-panel');
  if (panel) panel.innerHTML = listPanelHtml();
}

function syncSearchSubmitUi() {
  const s = state.search;
  const btn = document.querySelector('[data-action="do-search"]');
  if (btn) {
    btn.disabled = s.loading;
    btn.innerHTML = s.loading
      ? `<span class="spinner"></span> ${s.refreshing ? '重新搜索中…' : '搜索中…'}`
      : `${icon('search', 18)} 搜索卡牌`;
  }
  document.querySelectorAll('[data-action="refresh-search"]').forEach((b) => { b.disabled = s.loading; });
}

function renderSearch() {
  const s = state.search;
  const hasItems = Boolean(state.deck && state.deck.items.length);
  els.main.innerHTML = `
    <div class="page-head">
      <div>
        <div class="eyebrow">Step 1 · Search & Add</div>
        <h1>搜索并添加卡牌</h1>
        <p>一张一张搜索你需要的卡牌：输入名称（可加系列代码和编号）→ 在结果中挑选 → 点击“加入清单”。不需要准备整套卡组列表，想打哪张就加哪张。</p>
      </div>
      ${hasItems ? `<div class="toolbar-actions"><button class="btn btn-secondary" type="button" data-action="start-new-list">${icon('plus', 16)} 新建空白清单</button></div>` : ''}
    </div>
    <div class="search-layout">
      <div class="search-main">
        <section class="card card-pad search-panel">
          <div class="search-form">
            <div class="field search-field-name">
              <label class="field-label" for="search-name">卡牌名称</label>
              <input id="search-name" class="input input-lg" type="text" maxlength="120" placeholder="例如：多龙巴鲁托ex、Latias ex、Pikachu ex、基本超能量" value="${esc(s.name)}" autocomplete="off" spellcheck="false">
            </div>
            <div class="field">
              <label class="field-label" for="search-code">系列代码 <span class="field-hint" style="font-weight:500">可选</span></label>
              <input id="search-code" class="input mono" type="text" maxlength="24" placeholder="如 PRE" value="${esc(s.setCode)}" autocomplete="off" autocapitalize="characters" spellcheck="false">
            </div>
            <div class="field">
              <label class="field-label" for="search-number">卡牌编号 <span class="field-hint" style="font-weight:500">可选</span></label>
              <input id="search-number" class="input mono" type="text" maxlength="24" placeholder="如 71" value="${esc(s.number)}" autocomplete="off" spellcheck="false">
            </div>
            <button class="btn btn-primary search-submit" type="button" data-action="do-search" ${s.loading ? 'disabled' : ''}>${s.loading ? '<span class="spinner"></span> 搜索中…' : `${icon('search', 18)} 搜索卡牌`}</button>
          </div>
          <div class="search-form-foot">
            <div class="field-hint">${icon('info', 13)} 可以只填名称模糊搜索；也可以只填“系列代码 + 编号”精确定位，或三者同时填写。中文卡名与英文卡名都可以搜索：简中名称会先直接搜索，未收录时按参考译名换算成英文名再搜；按回车即可开始。</div>
            <div class="suggest-row">
              <span class="field-hint">试试：</span>
              ${[['友好宝芬', ''], ['多龙巴鲁托ex', ''], ['Latias ex', ''], ['Pikachu ex', ''], ['Iono', ''], ['Dreepy', 'PRE'], ['基本超能量', '']].map(([n]) => `<button class="suggest-chip" type="button" data-action="search-suggest" data-name="${esc(n)}">${esc(n)}</button>`).join('')}
            </div>
          </div>
        </section>
        <div id="search-results" class="search-results">${searchResultsHtml()}</div>
        ${customCardHtml()}
      </div>
      <aside class="card list-panel" id="list-panel">${listPanelHtml()}</aside>
    </div>`;
}

async function runSearch(refresh = false) {
  const s = state.search;
  if (s.loading) return;
  const name = s.name.trim();
  const code = s.setCode.trim().toUpperCase();
  const num = s.number.trim();
  if (!name && !(code && num)) {
    toast('请输入卡牌名称，或同时填写系列代码与卡牌编号。', 'warning');
    const target = document.getElementById(!name && !code ? 'search-name' : (!code ? 'search-code' : 'search-number'));
    if (target) target.focus();
    return;
  }
  s.loading = true;
  s.refreshing = Boolean(refresh);
  s.hasSearched = true;
  syncSearchSubmitUi();
  const box = document.getElementById('search-results');
  if (box) box.innerHTML = searchResultsHtml();
  try {
    const res = await api.searchCards({ name, set_code: code, number: num, refresh: Boolean(refresh) });
    s.results = res.results || [];
    s.meta = res;
    s.errors = res.errors || [];
    s.query = { name, code, num };
    if (!s.results.length && !s.errors.length) toast('没有找到匹配的卡牌，可以调整关键字或手动添加自定义卡牌。', 'info');
  } catch (err) {
    s.results = [];
    s.meta = null;
    s.errors = [err.message || '搜索失败'];
    toast(err.message || '搜索失败', 'error');
  } finally {
    s.loading = false;
    s.refreshing = false;
    if (state.step === 1) {
      syncSearchSubmitUi();
      updateSearchResultsDom();
    }
  }
}

async function addSearchResult(cardKey, rawQty) {
  if (!cardKey || state.search.addBusy.has(cardKey)) return;
  let qty = parseInt(rawQty, 10);
  if (!Number.isFinite(qty)) qty = 1;
  qty = Math.min(99, Math.max(1, qty));
  const card = (state.search.results || []).find((c) => c.key === cardKey);
  state.search.addBusy.add(cardKey);
  updateSearchResultsDom();
  try {
    let deck = state.deck;
    if (!deck) {
      deck = await api.createPrintList(defaultListName());
      state.deck = deck;
      persistDeckId(deck.id);
    }
    const updated = await api.addCardToPrintList(deck.id, cardKey, qty);
    setDeck(updated);
    renderHeader();
    updateListPanelDom();
    const item = updated.items.find((i) => i.linked_card_key === cardKey);
    if (item && item.image_missing) {
      toast(`已加入“${card?.name || item.name}” ×${qty}，但图片尚未缓存；请在打印清单中更换或上传图片。`, 'warning');
    } else {
      toast(`已加入“${card?.name || item?.name || '卡牌'}” ×${qty} 到打印清单。`, 'success');
    }
  } catch (err) {
    toast(err.message || '添加失败', 'error');
  } finally {
    state.search.addBusy.delete(cardKey);
    if (state.step === 1) updateSearchResultsDom();
  }
}

async function adjustListItem(itemId, delta) {
  if (state.search.listBusy) return;
  const item = getItem(itemId);
  if (!item) return;
  const newQty = Math.max(1, Math.min(999, item.quantity + delta));
  const printBase = item.status === 'SKIPPED' ? item.print_quantity : item.print_quantity + delta;
  const newPq = Math.max(0, Math.min(newQty, printBase));
  if (newQty === item.quantity && newPq === item.print_quantity) return;
  state.search.listBusy = true;
  try {
    const deck = await api.updateItem(state.deck.id, itemId, { quantity: newQty, print_quantity: newPq });
    setDeck(deck);
    renderHeader();
    updateListPanelDom();
    updateSearchResultsDom();
  } catch (err) {
    toast(err.message || '调整份数失败', 'error');
  } finally {
    state.search.listBusy = false;
  }
}

function handleCustomFile(file) {
  if (!file) return;
  const input = document.getElementById('custom-file-input');
  if (!validateClientImage(file)) {
    if (input) input.value = '';
    return;
  }
  const c = state.search.custom;
  if (c.previewUrl) { try { URL.revokeObjectURL(c.previewUrl); } catch { /* ignore */ } }
  c.file = file;
  c.fileLabel = file.name;
  c.previewUrl = URL.createObjectURL(file);
  // Default the card name to the image file name (without extension), while
  // still letting the user overwrite it before or after choosing the image.
  const autoName = (file.name.replace(/\.[^.]+$/, '').trim() || '自定义卡牌').slice(0, 120);
  const currentName = String(c.name || '').trim();
  if (!currentName || currentName === c.autoName) {
    c.name = autoName;
    c.autoName = autoName;
    const nameEl = document.getElementById('custom-name');
    if (nameEl) nameEl.value = autoName;
  }
  const prev = document.getElementById('custom-file-preview');
  if (prev) prev.innerHTML = customFilePreviewHtml();
  const pick = document.querySelector('[data-action="custom-pick-file"]');
  if (pick) pick.innerHTML = `${icon('upload', 15)} 更换图片`;
}

function syncCustomAddUi() {
  const c = state.search.custom;
  const btn = document.getElementById('custom-add-btn');
  if (btn) {
    btn.disabled = Boolean(c.loading);
    btn.innerHTML = c.loading ? '<span class="spinner"></span> 正在添加…' : `${icon('plus', 16)} 添加到打印清单`;
  }
}

function resetCustomFormDom() {
  [['custom-name', ''], ['custom-code', ''], ['custom-number', ''], ['custom-qty', '1']].forEach(([id, val]) => {
    const el = document.getElementById(id);
    if (el) el.value = val;
  });
  const prev = document.getElementById('custom-file-preview');
  if (prev) prev.innerHTML = customFilePreviewHtml();
  const pick = document.querySelector('[data-action="custom-pick-file"]');
  if (pick) pick.innerHTML = `${icon('upload', 15)} 选择图片`;
  syncCustomAddUi();
}

async function addCustomCard() {
  const c = state.search.custom;
  if (c.loading) return;
  const name = c.name.trim();
  const qty = Math.min(99, Math.max(1, parseInt(c.quantity, 10) || 1));
  if (!name) {
    toast('请输入卡牌名称。', 'warning');
    const el = document.getElementById('custom-name');
    if (el) el.focus();
    return;
  }
  if (!c.file) {
    toast('请选择卡牌图片（JPG / PNG / WEBP）。', 'warning');
    return;
  }
  if (!validateClientImage(c.file)) return;
  c.loading = true;
  syncCustomAddUi();
  try {
    let deck = state.deck;
    if (!deck) {
      deck = await api.createPrintList(defaultListName());
      state.deck = deck;
      persistDeckId(deck.id);
    }
    const updated = await api.addCustomCardToPrintList(
      deck.id,
      { name, setCode: c.setCode.trim().toUpperCase(), number: c.number.trim(), quantity: qty },
      c.file,
    );
    if (c.previewUrl) { try { URL.revokeObjectURL(c.previewUrl); } catch { /* ignore */ } }
    state.search.custom = {
      name: '', setCode: '', number: '', quantity: 1,
      file: null, fileLabel: '', previewUrl: '', loading: false, autoName: '',
    };
    setDeck(updated);
    renderHeader();
    resetCustomFormDom();
    updateListPanelDom();
    updateSearchResultsDom();
    toast(`已添加自定义卡牌“${name}” ×${qty} 到打印清单。`, 'success');
  } catch (err) {
    c.loading = false;
    syncCustomAddUi();
    toast(err.message || '添加自定义卡牌失败', 'error');
  }
}

function requestRemoveItem(itemId) {
  const item = getItem(itemId);
  if (!item) return;
  const stepAtOpen = state.step;
  openConfirm({
    title: '从打印清单移除',
    message: `确定移除“${item.name}”吗？已缓存的卡牌图片不会被删除，之后仍可重新搜索添加。`,
    confirmLabel: '移除',
    danger: true,
    onConfirm: async () => {
      const deck = await api.deletePrintListItem(state.deck.id, itemId);
      if (stepAtOpen === 2) {
        setDeck(deck);
        if (!deck.items.length) { state.matchFilter = 'ALL'; state.matchQuery = ''; }
        renderMatch();
      } else {
        setDeck(deck);
        renderHeader();
        updateSearchResultsDom();
        updateListPanelDom();
      }
      toast(`已移除“${item.name}”。`, 'info');
    },
  });
}

async function removeItemDirect(itemId) {
  if (state.search.listBusy || !state.deck) return;
  const item = getItem(itemId);
  if (!item) return;
  state.search.listBusy = true;
  try {
    const deck = await api.deletePrintListItem(state.deck.id, itemId);
    setDeck(deck);
    renderHeader();
    updateSearchResultsDom();
    updateListPanelDom();
    toast(`已移除“${item.name}”。已缓存的卡牌图片不会被删除。`, 'info', 2600);
  } catch (err) {
    toast(err.message || '移除失败', 'error');
  } finally {
    state.search.listBusy = false;
  }
}

// ===========================================================================
// Step 2 — Matching
// ===========================================================================
function visibleItems() {
  const items = state.deck?.items || [];
  const q = state.matchQuery.trim().toLowerCase();
  return items.filter((item) => {
    if (!itemPassesFilter(item, state.matchFilter)) return false;
    if (!q) return true;
    const hay = [
      item.name, item.set_code, item.number, item.raw_line, item.category_label,
      item.selected_card?.name, item.selected_card?.set_name, item.selected_card?.language,
      item.match_note,
    ].filter(Boolean).join(' ').toLowerCase();
    return hay.includes(q);
  });
}

function filterChipsHtml() {
  const items = state.deck?.items || [];
  return FILTERS.map((f) => {
    const count = items.filter((item) => itemPassesFilter(item, f.key)).length;
    return `<button class="chip ${state.matchFilter === f.key ? 'active' : ''}" type="button" data-action="set-filter" data-filter="${f.key}">${esc(f.label)}<span class="chip-count">${count}</span></button>`;
  }).join('');
}

function itemThumbHtml(item) {
  const meta = STATUS_META[item.status] || STATUS_META.NOT_FOUND;
  if (item.image_url) {
    const warnDpi = dpiWarnThreshold(state.deck.settings?.warn_dpi || 300);
    const dpi = item.effective_dpi;
    const low = dpi != null && dpi < warnDpi;
    const badge = dpi != null ? `<span class="thumb-badge ${low ? 'warn' : ''}" title="${low ? '低于建议分辨率' : '有效打印分辨率'}">${Math.round(dpi)} DPI</span>` : '';
    return `<div class="thumb">${imgTag(item.image_url, item.name, 'thumb', '图片无法加载')}${badge}</div>`;
  }
  let label = '无图片';
  if (item.status === 'AMBIGUOUS') label = '待确认';
  else if (item.status === 'NOT_FOUND') label = '未找到';
  else if (item.status === 'SKIPPED') label = '已跳过';
  else if (item.image_missing) label = '缺少图片';
  return `<div class="thumb"><div class="thumb-placeholder">${icon(meta.icon, 24)}<span>${esc(label)}</span></div></div>`;
}

function renderMatchItem(item) {
  const meta = STATUS_META[item.status] || STATUS_META.NOT_FOUND;
  const sc = item.selected_card;
  const busy = state.busyItems.has(item.id);
  const hasImage = Boolean(item.image_url);
  const pqDisabled = item.status === 'SKIPPED';
  const warnDpi = dpiWarnThreshold(state.deck.settings?.warn_dpi || 300);
  const needsHd = item.image_missing || (item.effective_dpi != null && Number(item.effective_dpi) < warnDpi)
    || (item.warnings || []).some((w) => w.includes('分辨率偏低'));

  let matchedLine = '';
  if (item.status === 'MANUAL') {
    matchedLine = `${icon('image', 14)} 使用手动上传的图片${item.image_width ? `（${item.image_width}×${item.image_height} px）` : ''}`;
  } else if (sc) {
    const lang = [sc.language_code, sc.language].filter(Boolean).join(' · ');
    matchedLine = `${icon('checkCircle', 14)} <span class="set-name">${esc(sc.name)}</span> ${esc(sc.set_name || '')} <span class="muted">·</span> <span class="mono">${esc(sc.set_code || '?')} ${esc(sc.card_number || '?')}</span> ${lang ? `<span class="muted">· ${esc(lang)}</span>` : ''}`;
  } else if (item.status === 'AMBIGUOUS') {
    matchedLine = `${icon('help', 14)} 找到 ${item.candidate_count} 个候选，尚未选择`;
  } else if (item.status === 'NOT_FOUND') {
    matchedLine = `${icon('searchX', 14)} 在线数据源与本地缓存均未找到匹配卡牌`;
  } else if (item.status === 'SKIPPED') {
    matchedLine = `${icon('skip', 14)} 已跳过，不参与打印`;
  }

  const warningsHtml = (item.warnings || []).map((w) => `<div class="item-warning ${w.includes('缺少') || w.includes('丢失') || w.includes('没有图片') ? 'danger' : ''}">${icon('alertTriangle', 13)}<span>${esc(w)}</span></div>`).join('');

  const actions = [];
  if (item.candidates && item.candidates.length) {
    actions.push(`<button class="btn btn-secondary btn-sm" type="button" data-action="open-candidates" data-item-id="${item.id}">${icon('layers', 14)} 候选 (${item.candidate_count})</button>`);
  }
  actions.push(`<button class="btn btn-secondary btn-sm" type="button" data-action="research-item" data-item-id="${item.id}" ${busy ? 'disabled' : ''}>${busy ? '<span class="spinner"></span> 搜索中…' : `${icon('refresh', 14)} ${item.status === 'SKIPPED' ? '重新匹配' : '重新搜索'}`}</button>`);
  actions.push(`<button class="btn ${needsHd ? 'btn-accent' : 'btn-secondary'} btn-sm" type="button" data-action="upload-manual" data-item-id="${item.id}" title="${needsHd ? '在线图片缺失或分辨率不足，上传自己的高清图片替换' : '用本地图片替换当前卡图'}">${icon('upload', 14)} ${needsHd ? '上传高清图' : (hasImage ? '更换图片' : '上传图片')}</button>`);
  actions.push(`<button class="btn btn-ghost btn-sm" type="button" data-action="remove-item" data-item-id="${item.id}" title="从打印清单移除这张卡牌">${icon('trash', 14)} 移除</button>`);

  const inlineCandidates = (item.status === 'AMBIGUOUS' && item.candidates && item.candidates.length)
    ? `<div class="candidate-strip">
         <div class="candidate-strip-head">
           <div class="candidate-strip-title">${icon('help', 15)} 找到 ${item.candidate_count} 个候选，请人工确认（系统不会自动选择）</div>
           ${item.candidate_count > 3 ? `<button class="btn btn-secondary btn-sm" type="button" data-action="open-candidates" data-item-id="${item.id}">查看全部 ${item.candidate_count} 个</button>` : ''}
         </div>
         <div class="candidate-grid">${item.candidates.slice(0, 3).map((c) => candidateInlineHtml(c, item)).join('')}</div>
       </div>`
    : '';

  return `
    <article class="match-card ${item.status === 'AMBIGUOUS' ? 'is-ambiguous' : ''} ${item.status === 'NOT_FOUND' ? 'is-not_found' : ''} ${item.status === 'SKIPPED' ? 'is-skipped' : ''}" data-item-id="${item.id}">
      <div class="match-card-main">
        ${itemThumbHtml(item)}
        <div class="item-main">
          <div class="item-top">
            <div class="item-name-wrap">
              <div class="item-name">${esc(item.name)} ${item.needs_confirmation ? '<span class="pill tone-warning">待人工确认</span>' : ''}</div>
              <div class="item-parsed">
                ${item.line_number > 0
                  ? `<span>解析</span>${item.set_code ? `<span class="mono">${esc(item.set_code)} ${esc(item.number)}</span>` : '<span class="pill tone-warning">无系列 / 编号</span>'}<span>· 第 ${item.line_number} 行</span>`
                  : `<span>手动添加</span>${item.set_code || item.number ? `<span class="mono">${esc(item.set_code || '')}${item.set_code && item.number ? ' ' : ''}${esc(item.number || '')}</span>` : ''}`}
              </div>
            </div>
            <div class="item-badges">
              <span class="pill tone-${meta.tone}">${icon(meta.icon, 12)} ${esc(meta.label)}</span>
              <span class="pill tone-muted">${esc(item.category_label)}</span>
              ${item.status !== 'SKIPPED' && item.effective_print_quantity > 0 ? `<span class="pill tone-primary">打印 ${item.effective_print_quantity}</span>` : ''}
            </div>
          </div>
          <div class="item-matched">${matchedLine}</div>
          ${item.match_note ? `<div class="item-note">${esc(item.match_note)}</div>` : ''}
          ${warningsHtml ? `<div class="item-warnings">${warningsHtml}</div>` : ''}
          <div class="item-controls">
            <div class="qty-group">
              <div class="qty-field">
                <label for="qty-${item.id}">数量</label>
                <input id="qty-${item.id}" type="number" inputmode="numeric" min="1" max="999" step="1" value="${item.quantity}" data-field="quantity" data-item-id="${item.id}" aria-label="${esc(item.name)} 数量">
              </div>
              <div class="qty-field ${!pqDisabled && item.print_quantity > 0 ? 'highlight' : ''}">
                <label for="pq-${item.id}">打印份数</label>
                <input id="pq-${item.id}" type="number" inputmode="numeric" min="0" max="${item.quantity}" step="1" value="${pqDisabled ? 0 : item.print_quantity}" data-field="print-quantity" data-item-id="${item.id}" ${pqDisabled ? 'disabled' : ''} aria-label="${esc(item.name)} 打印份数" title="${pqDisabled ? '已跳过的卡牌不参与打印；请先重新匹配或上传图片。' : '设置为 0 表示不打印这张卡牌'}">
              </div>
              <div class="qty-hint">${pqDisabled ? '已跳过，不打印' : `共 ${item.quantity} 份`}</div>
            </div>
            <div class="item-actions">${actions.join('')}</div>
          </div>
        </div>
      </div>
      ${inlineCandidates}
    </article>`;
}

function matchListHtml() {
  const items = visibleItems();
  if (!state.deck.items.length) {
    return `<div class="empty-state card"><span class="empty-icon">${icon('cards', 26)}</span><h3>打印清单是空的</h3><p>回到第一步搜索并添加想打印的卡牌，或打开其他项目。</p><button class="btn btn-primary" type="button" data-action="go-step" data-step="1" style="margin-top:6px">${icon('search', 16)} 去搜索添加卡牌</button></div>`;
  }
  if (!items.length) {
    return `<div class="list-empty">当前筛选条件下没有卡牌。<br><button class="btn btn-secondary btn-sm" type="button" data-action="set-filter" data-filter="ALL" style="margin-top:10px">查看全部卡牌</button></div>`;
  }
  return items.map(renderMatchItem).join('');
}

function updateMatchList() {
  const list = document.getElementById('match-list');
  if (list) list.innerHTML = matchListHtml();
}

function renderMatch() {
  const deck = state.deck;
  if (!deck) { state.step = 1; render(); return; }
  const stats = deck.stats;
  const batch = state.batchBusy;
  const hasUnresolved = deck.items.some((i) => i.status === 'AMBIGUOUS' || i.status === 'NOT_FOUND');
  els.main.innerHTML = `
    <div class="page-head">
      <div>
        <div class="eyebrow">Step 2 · Print List</div>
        <h1>确认打印清单</h1>
        <p>核对要打印的卡牌与份数：可以继续增减数量、更换或上传图片、移除条目，也可以用“全部打印 / 全部不选”快速选择要拼成一页的卡牌。</p>
      </div>
      <div class="toolbar-actions">
        <button class="btn btn-secondary" type="button" data-action="go-step" data-step="1">${icon('search', 16)} 继续添加卡牌</button>
        <button class="btn btn-danger" type="button" data-action="clear-list" title="清空打印清单中的全部卡牌条目" ${deck.items.length ? '' : 'disabled'}>${icon('trash', 16)} 清空清单</button>
        <button class="btn btn-primary" type="button" data-action="go-step" data-step="3" ${deck.items.length ? '' : 'disabled'}>${icon('sliders', 16)} 下一步：打印设置 ${icon('chevronRight', 15)}</button>
      </div>
    </div>

    <section class="card card-pad match-toolbar">
      <div class="deck-heading">
        <div>
          <h1>${esc(deck.name)}</h1>
          <div class="deck-meta-row">
            <span class="meta-chip">${icon('layers', 13)} 共 ${stats.total_cards} 张 · ${stats.entry_count} 项</span>
            <span class="meta-chip">宝可梦 ${stats.counts.pokemon}</span>
            <span class="meta-chip">训练家 ${stats.counts.trainer}</span>
            <span class="meta-chip">能量 ${stats.counts.energy}</span>
            <span class="meta-chip tone-primary">${icon('printer', 13)} 已选打印 ${stats.print_total} 张</span>
            ${stats.unresolved_entries ? `<span class="meta-chip tone-warning">${icon('alertTriangle', 13)} 待处理 ${stats.unresolved_entries} 项</span>` : ''}
          </div>
        </div>
        ${hasUnresolved ? `<div class="toolbar-actions">
          <button class="btn btn-secondary btn-sm" type="button" data-action="match-unresolved" ${batch ? 'disabled' : ''}>
            ${batch === 'unresolved' ? '<span class="spinner"></span> 正在重试…' : `${icon('refresh', 15)} 重试未完成`}
          </button>
          <button class="btn btn-soft btn-sm" type="button" data-action="match-all" ${batch ? 'disabled' : ''}>
            ${batch === 'all' ? '<span class="spinner"></span> 正在重新匹配…' : `${icon('refresh', 15)} 重新搜索全部`}
          </button>
        </div>` : ''}
      </div>

      ${batch ? `<div class="loading-banner"><span class="spinner"></span><div>${batch === 'all' ? '正在重新搜索全部卡牌（已跳过与手动图片的条目保持不动）…' : '正在重试所有未完成的卡牌…'}<small>请求会依次查询在线数据源并复用本地缓存，请稍候。</small></div></div>` : ''}

      <div class="selection-bar">
        <span>已选打印 <strong>${stats.print_total}</strong> 张 · 来自 <strong>${stats.print_entries}</strong> / ${stats.entry_count} 项</span>
        <span class="selection-hint">${stats.print_entries === stats.entry_count && stats.print_total === stats.total_cards && stats.skipped_entries === 0 ? '当前所有条目都按数量打印。把某张的“打印份数”改为 0 可暂不打印它，或只保留其中几张拼成一页。' : '当前为自定义选择：只打印“打印份数”大于 0 且未跳过的卡牌，不足一页也会自动拼在同一张纸上。'}</span>
        <span class="spacer"></span>
        <button class="btn btn-secondary btn-sm" type="button" data-action="select-all">${icon('check', 14)} 全部打印</button>
        <button class="btn btn-ghost btn-sm" type="button" data-action="select-none">${icon('x', 14)} 全部不选</button>
      </div>

      <div class="toolbar-row">
        <div class="filter-chips">${filterChipsHtml()}</div>
        <div class="search-box">
          ${icon('search', 16)}
          <input id="match-search" class="input" type="search" placeholder="搜索名称、系列或编号…" value="${esc(state.matchQuery)}" autocomplete="off">
        </div>
      </div>
    </section>

    <div id="match-list" class="match-list">${matchListHtml()}</div>`;
  renderHeader();
}

function applyDeckFromMatch(deck) {
  setDeck(deck);
  if (state.step === 2) renderMatch();
  else if (state.step === 3) renderPrint();
  else if (state.step === 4) { renderHeader(); renderExport(); }
  else render();
}

async function updateItemField(itemId, field, rawValue) {
  const num = parseInt(rawValue, 10);
  if (!Number.isFinite(num)) { renderMatch(); return; }
  const payload = field === 'quantity'
    ? { quantity: Math.min(999, Math.max(1, num)) }
    : { print_quantity: Math.max(0, num) };
  try {
    const deck = await api.updateItem(state.deck.id, itemId, payload);
    setDeck(deck);
    renderMatch();
  } catch (err) {
    toast(err.message || '更新数量失败', 'error');
    renderMatch();
  }
}

async function selectAllOrNone(mode) {
  if (!state.deck) return;
  if (state.step === 3 && state.dirtySettings) {
    const ok = await saveSettingsNow();
    if (!ok) return;
  }
  try {
    const deck = await api.bulkItems(state.deck.id, { action: mode === 'all' ? 'all' : 'none', items: [] });
    if (state.step === 3) {
      const keepDraft = state.draftSettings ? structuredClone(state.draftSettings) : null;
      const keepPage = state.previewPage;
      setDeck(deck);
      if (keepDraft) state.draftSettings = keepDraft;
      state.previewPage = keepPage;
      renderPrint();
      renderHeader();
    } else {
      state.deck = deck;
      renderMatch();
      renderHeader();
    }
    updateDeckChipOnly();
    toast(mode === 'all' ? '已全部设为打印：所有条目按当前数量打印。' : '已全部设为不打印：所有条目的打印份数设为 0。', 'info');
  } catch (err) {
    toast(err.message || '更新选择失败', 'error');
  }
}

async function beginResearch(itemId) {
  if (state.busyItems.has(itemId)) return;
  state.busyItems.add(itemId);
  renderMatch();
  try {
    const deck = await api.searchItem(state.deck.id, itemId);
    setDeck(deck);
    renderMatch();
    const item = deck.items.find((i) => i.id === Number(itemId));
    if (item) {
      const type = item.status === 'MATCHED' ? 'success' : item.status === 'NOT_FOUND' ? 'warning' : 'info';
      const extra = item.status === 'MATCHED' && item.image_missing ? '（图片尚未缓存，可手动上传）' : '';
      toast(`“${item.name}”：${STATUS_META[item.status]?.label || item.status}${extra}`, type);
    }
  } catch (err) {
    toast(err.message || '重新搜索失败', 'error');
    renderMatch();
  } finally {
    state.busyItems.delete(itemId);
    if (state.step === 2) renderMatch();
  }
}

async function confirmCandidate(itemId, cardKey) {
  const key = String(itemId);
  if (state.busyItems.has(key)) return;
  state.busyItems.add(key);
  renderModal();
  try {
    const deck = await api.confirmItem(state.deck.id, itemId, cardKey);
    state.candidateModalItemId = null;
    setDeck(deck);
    renderModal();
    renderMatch();
    const item = deck.items.find((i) => i.id === Number(itemId));
    if (item) {
      toast(item.image_missing ? '已确认卡牌，但图片下载失败，请重新搜索或手动上传图片。' : `已确认使用：${item.selected_card?.name || item.name}`, item.image_missing ? 'warning' : 'success');
    }
  } catch (err) {
    state.busyItems.delete(key);
    renderModal();
    renderMatch();
    toast(err.message || '确认卡牌失败', 'error');
  } finally {
    state.busyItems.delete(key);
  }
}

async function skipItem(itemId) {
  if (state.busyItems.has(itemId)) return;
  state.busyItems.add(itemId);
  try {
    const deck = await api.skipItem(state.deck.id, itemId);
    setDeck(deck);
    renderMatch();
    toast('已跳过该卡牌，不参与打印。之后仍可重新匹配或上传图片。', 'info');
  } catch (err) {
    state.busyItems.delete(itemId);
    toast(err.message || '跳过失败', 'error');
    renderMatch();
  }
}

async function batchMatch(kind) {
  if (state.batchBusy) return;
  state.batchBusy = kind;
  renderMatch();
  try {
    const deck = await api.matchDeck(state.deck.id, { force_refresh: true, only_unresolved: kind === 'unresolved' });
    setDeck(deck);
    renderMatch();
    const c = countStatuses(deck.items);
    toast(`重新匹配完成：已确认 ${c.MATCHED + c.MANUAL} 项，多候选 ${c.AMBIGUOUS} 项，未找到 ${c.NOT_FOUND} 项。`, c.AMBIGUOUS + c.NOT_FOUND ? 'info' : 'success');
  } catch (err) {
    toast(err.message || '批量匹配失败', 'error');
  } finally {
    state.batchBusy = null;
    if (state.step === 2) renderMatch();
  }
}

function pickManualFile(itemId) {
  state.pendingResultUpload = null;
  state.pendingManualItemId = Number(itemId);
  els.globalFile.value = '';
  els.globalFile.click();
}

function pickResultUpload(cardKey) {
  state.pendingManualItemId = null;
  state.pendingResultUpload = cardKey;
  els.globalFile.value = '';
  els.globalFile.click();
}

async function uploadResultImageFile(cardKey, file) {
  if (!validateClientImage(file)) return;
  const card = (state.search.results || []).find((c) => c.key === cardKey);
  const wasInList = countCardInList(cardKey) > 0;
  let qty = 1;
  if (!wasInList) {
    const cardEl = Array.from(document.querySelectorAll('.result-card')).find((el) => el.dataset.cardKey === cardKey);
    const qtyInput = cardEl ? cardEl.querySelector('[data-result-qty]') : null;
    const parsed = qtyInput ? parseInt(qtyInput.value, 10) : 1;
    if (Number.isFinite(parsed)) qty = Math.min(99, Math.max(1, parsed));
  }
  state.search.uploadBusyKey = cardKey;
  if (state.step === 1) updateSearchResultsDom();
  try {
    let deck = state.deck;
    if (!deck) {
      deck = await api.createPrintList(defaultListName());
      state.deck = deck;
      persistDeckId(deck.id);
    }
    const updated = await api.addCardWithManualImage(deck.id, cardKey, qty, file);
    setDeck(updated);
    renderHeader();
    updateListPanelDom();
    const item = updated.items.find((i) => i.linked_card_key === cardKey);
    if (item) {
      const warnDpi = dpiWarnThreshold(updated.settings?.warn_dpi || 300);
      const low = item.effective_dpi != null && Number(item.effective_dpi) < warnDpi;
      const dims = `${item.image_width}×${item.image_height} px`;
      const dpiTxt = item.effective_dpi != null ? `，约 ${Math.round(item.effective_dpi)} DPI` : '';
      if (wasInList) {
        toast(`已用上传的图片替换清单中“${item.name}”的卡图（${dims}${dpiTxt}）。`, low ? 'warning' : 'success');
      } else {
        toast(`已上传图片并加入“${item.name}” ×${qty}（${dims}${dpiTxt}）。`, low ? 'warning' : 'success');
      }
    }
  } catch (err) {
    toast(err.message || '图片上传失败', 'error');
  } finally {
    state.search.uploadBusyKey = null;
    if (state.step === 1) updateSearchResultsDom();
  }
}

async function handleManualFile(file) {
  if (!file) {
    state.pendingManualItemId = null;
    state.pendingResultUpload = null;
    return;
  }
  if (state.pendingResultUpload) {
    const cardKey = state.pendingResultUpload;
    state.pendingResultUpload = null;
    state.pendingManualItemId = null;
    await uploadResultImageFile(cardKey, file);
    return;
  }
  const itemId = state.pendingManualItemId;
  state.pendingManualItemId = null;
  if (!itemId) return;
  if (!validateClientImage(file)) return;
  const stepBefore = state.step;
  const prevDeck = state.deck;
  try {
    toast('正在上传并处理图片…', 'info', 2200);
    const deck = await api.uploadManualImage(state.deck.id, itemId, file);
    const wasModal = state.candidateModalItemId === itemId;
    if (wasModal) state.candidateModalItemId = null;
    setDeck(deck);
    renderModal();
    if (stepBefore === 2) renderMatch();
    else if (stepBefore === 1) {
      renderHeader();
      updateSearchResultsDom();
      updateListPanelDom();
    } else if (stepBefore === 3) {
      renderPrint();
    }
    const item = deck.items.find((i) => i.id === Number(itemId));
    const dpiTxt = item?.effective_dpi != null ? `（${item.image_width}×${item.image_height} px，约 ${Math.round(item.effective_dpi)} DPI）` : '';
    toast(`已使用手动上传的图片替换“${item?.name || '卡牌'}”${dpiTxt}，将按原始比例放入卡位。`, 'success');
  } catch (err) {
    if (prevDeck && stepBefore === 2) state.deck = prevDeck;
    toast(err.message || '图片上传失败', 'error');
    if (state.candidateModalItemId != null) renderModal();
  }
}

// ===========================================================================
// Step 3 — Print settings & live preview
// ===========================================================================
const SETTING_INPUT_IDS = {
  card_width_mm: 'set-cw', card_height_mm: 'set-ch', columns: 'set-columns',
  gap_x_mm: 'set-gapx', gap_y_mm: 'set-gapy', margin_mm: 'set-margin',
  offset_x_mm: 'set-offx', offset_y_mm: 'set-offy',
};

function settingsNumber(key, value, { min, max, step = 0.1, kind = 'float' } = {}) {
  const id = SETTING_INPUT_IDS[key] || `set-${key}`;
  return `<input id="${id}" class="input" type="number" inputmode="decimal" data-setting="${key}" data-kind="${kind}" min="${min}" max="${max}" step="${step}" value="${value}">`;
}

function settingsSectionsHtml(s) {
  const papers = state.config?.papers || FALLBACK_PAPERS;
  const paperKeys = Object.keys(papers);
  if (!paperKeys.includes(s.paper)) paperKeys.push(s.paper);
  const backUrl = s.back_image ? `/media/${s.back_image}` : '';
  const backName = s.back_image ? String(s.back_image).split('/').pop() : '尚未上传卡背图片';
  return `
    <div class="settings-section">
      <h3>${icon('layout', 16)} 纸张与卡牌尺寸</h3>
      <div class="field">
        <label class="field-label" for="set-paper">纸张</label>
        <select id="set-paper" class="select" data-setting="paper">
          ${paperKeys.map((k) => `<option value="${esc(k)}" ${s.paper === k ? 'selected' : ''}>${esc(PAPER_LABELS[k] || k)}</option>`).join('')}
        </select>
      </div>
      <div class="input-row">
        <div class="field">
          <label class="field-label" for="set-cw">卡牌宽度</label>
          <div class="input-with-unit">${settingsNumber('card_width_mm', s.card_width_mm, { min: 20, max: 250 })}<span>mm</span></div>
        </div>
        <div class="field">
          <label class="field-label" for="set-ch">卡牌高度</label>
          <div class="input-with-unit">${settingsNumber('card_height_mm', s.card_height_mm, { min: 20, max: 300 })}<span>mm</span></div>
        </div>
      </div>
      <div class="field-hint">默认 63 × 88 mm（宝可梦 TCG 标准尺寸）。图片会等比例放入卡位，不会被拉伸。</div>
    </div>

    <div class="settings-section">
      <h3>${icon('sliders', 16)} 布局与间距</h3>
      <div class="settings-grid-3">
        <div class="field">
          <label class="field-label" for="set-columns">列数</label>
          ${settingsNumber('columns', s.columns, { min: 1, max: 12, step: 1, kind: 'int' })}
        </div>
        <div class="field">
          <label class="field-label" for="set-gapx">横向间距</label>
          <div class="input-with-unit">${settingsNumber('gap_x_mm', s.gap_x_mm, { min: 0, max: 50 })}<span>mm</span></div>
        </div>
        <div class="field">
          <label class="field-label" for="set-gapy">纵向间距</label>
          <div class="input-with-unit">${settingsNumber('gap_y_mm', s.gap_y_mm, { min: 0, max: 50 })}<span>mm</span></div>
        </div>
      </div>
      <div class="field">
        <label class="field-label" for="set-margin">页面最小边距</label>
        <div class="input-with-unit" style="max-width:160px">${settingsNumber('margin_mm', s.margin_mm, { min: 0, max: 60 })}<span>mm</span></div>
      </div>
      <div class="layout-summary" id="layout-summary"></div>
      <div class="field-hint">行数根据页面可用高度自动计算；网格在页面上水平、垂直居中。A4 默认 3 × 3 = 9 张/页。</div>
    </div>

    <div class="settings-section">
      <h3>${icon('printer', 16)} 裁切与画面</h3>
      <div class="settings-toggles">
        <label class="switch"><input type="checkbox" data-setting="cut_marks" ${s.cut_marks ? 'checked' : ''}><span class="switch-track"></span><span>裁切线</span></label>
        <label class="switch"><input type="checkbox" data-setting="card_border" ${s.card_border ? 'checked' : ''}><span class="switch-track"></span><span>卡牌边框</span></label>
      </div>
      <div class="field-hint">裁切线为 0.25pt 细线，位于卡牌边缘外 0.8 mm，不遮挡卡面、不改变卡牌尺寸；间距过小时会自动省略会碰到相邻卡牌的内侧裁切线。</div>
    </div>

    <div class="settings-section">
      <h3>${icon('layers', 16)} 打印范围</h3>
      <div class="layout-summary" id="scope-summary"></div>
      <div class="toolbar-actions">
        <button class="btn btn-secondary btn-sm" type="button" data-action="select-all">${icon('check', 14)} 全部打印</button>
        <button class="btn btn-ghost btn-sm" type="button" data-action="select-none">${icon('x', 14)} 全部不选</button>
        <button class="btn btn-ghost btn-sm" type="button" data-action="go-step" data-step="2">去打印清单调整</button>
      </div>
    </div>

    <div class="settings-section">
      <h3>${icon('copy', 16)} 卡背与双面打印</h3>
      <div class="settings-toggles">
        <label class="switch"><input type="checkbox" data-setting="back_enabled" ${s.back_enabled ? 'checked' : ''}><span class="switch-track"></span><span>卡背图</span></label>
        <label class="switch"><input type="checkbox" data-setting="duplex" ${s.duplex ? 'checked' : ''}><span class="switch-track"></span><span>正反面打印</span></label>
      </div>
      <div class="back-upload">
        <div class="back-thumb" id="back-thumb">${backUrl ? imgTag(backUrl, '卡背图片', 'thumb', '卡背无法加载') : icon('image', 22)}</div>
        <div class="back-upload-info">
          <div class="file-name" title="${esc(backName)}">${esc(backName)}</div>
          <div class="back-upload-actions">
            <input id="back-file-input" type="file" accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp" hidden>
            <button class="btn btn-secondary btn-sm" type="button" data-action="pick-back-image" ${state.backUploading ? 'disabled' : ''}>${state.backUploading ? '<span class="spinner"></span> 上传中…' : `${icon('upload', 14)} ${s.back_image ? '更换卡背' : '上传卡背'}`}</button>
            ${s.back_image ? `<button class="btn btn-ghost btn-sm" type="button" data-action="remove-back">${icon('trash', 14)} 移除</button>` : ''}
          </div>
        </div>
      </div>
      <div class="field">
        <div class="field-label">翻转方向</div>
        <div class="segmented" role="group" aria-label="双面翻转方向">
          <button class="seg-btn ${s.flip !== 'short' ? 'active' : ''}" type="button" data-action="set-flip" data-flip="long">${icon('flipH', 14)} 长边翻转</button>
          <button class="seg-btn ${s.flip === 'short' ? 'active' : ''}" type="button" data-action="set-flip" data-flip="short">${icon('flipV', 14)} 短边翻转</button>
        </div>
      </div>
      <div class="input-row">
        <div class="field">
          <label class="field-label" for="set-offx">背面水平偏移</label>
          <div class="input-with-unit">${settingsNumber('offset_x_mm', s.offset_x_mm, { min: -50, max: 50 })}<span>mm</span></div>
        </div>
        <div class="field">
          <label class="field-label" for="set-offy">背面垂直偏移</label>
          <div class="input-with-unit">${settingsNumber('offset_y_mm', s.offset_y_mm, { min: -50, max: 50 })}<span>mm</span></div>
        </div>
      </div>
      <div class="field-hint">长边翻转会水平镜像背面；短边翻转会垂直镜像背面（以纵向纸张为准）。偏移正值表示在背面页上向右 / 向下移动，仅作用于背面。不同打印机翻转方向可能不同，请先用校准测试页确认。</div>
      <button class="btn btn-soft btn-sm" type="button" data-action="download-calibration">${icon('target', 15)} 下载校准测试页（含长边/短边对照）</button>
    </div>`;
}

function updateLayoutSummary(layout) {
  const box = document.getElementById('layout-summary');
  if (!box) return;
  let html = '';
  if (layout.fits) {
    html += `每页 <strong>${layout.cols} × ${layout.rows} = ${layout.perPage} 张</strong> · 网格 ${fmtMm(layout.gridW)} × ${fmtMm(layout.gridH)} mm`;
    html += `<br>左右边距 ${fmtMm(layout.x0)} mm · 上下边距 ${fmtMm(layout.y0)} mm · 纸张 ${fmtMm(layout.paperW)} × ${fmtMm(layout.paperH)} mm`;
  } else {
    html += '<span style="color:var(--danger)">当前设置无法排版</span>';
  }
  for (const w of layout.warnings) html += `<div class="layout-warn">${icon('alertTriangle', 13)}<span>${esc(w)}</span></div>`;
  for (const e of layout.errors) html += `<div class="layout-err">${icon('alertCircle', 13)}<span>${esc(e)}</span></div>`;
  box.innerHTML = html;

  const scope = document.getElementById('scope-summary');
  if (scope && state.deck) {
    const st = state.deck.stats;
    const custom = st.print_entries !== st.entry_count || st.print_total !== st.total_cards || st.skipped_entries > 0;
    scope.innerHTML = `当前已选 <strong>${st.print_total} 张</strong>（${st.print_entries} / ${st.entry_count} 项）· ${custom ? '自定义选择：只打印选中的卡牌，自动拼成整页（不足一页也会拼在同一张纸上）' : '全部打印：所有条目按当前数量打印'}`;
  }
}

function previewToolbarHtml(layout, totalPages, total) {
  const s = state.draftSettings;
  const note = layout.fits
    ? `${esc(layout.paper)} · ${fmtMm(layout.cw)} × ${fmtMm(layout.ch)} mm · ${layout.cols} × ${layout.rows} = ${layout.perPage} 张/页`
    : '排版无效，请修正左侧设置';
  const page = totalPages > 0 ? state.previewPage + 1 : 0;
  let sideNote = '';
  if (state.previewSide === 'back') {
    const flip = s.flip === 'short' ? '短边翻转（垂直镜像）' : '长边翻转（水平镜像）';
    sideNote = `背面预览：${flip} · 偏移 X ${fmtNum(s.offset_x_mm)} mm / Y ${fmtNum(s.offset_y_mm)} mm`;
    if (!s.duplex || !s.back_enabled) sideNote += ' · 注意：正反面打印未同时启用，实际导出不含背面';
    else if (!s.back_image) sideNote += ' · 尚未上传卡背图片';
  } else {
    sideNote = '正面预览 · 与 PDF 使用同一套毫米排版坐标';
  }
  return `
    <div class="preview-toolbar-left">
      <div>
        <div class="preview-title">${icon('eye', 15)} 实时排版预览</div>
        <div class="preview-note">${note}</div>
      </div>
    </div>
    <div class="preview-toolbar-right">
      <div class="segmented" role="group" aria-label="预览面">
        <button class="seg-btn ${state.previewSide === 'front' ? 'active' : ''}" type="button" data-action="preview-side" data-side="front">${icon('printer', 13)} 正面</button>
        <button class="seg-btn ${state.previewSide === 'back' ? 'active' : ''}" type="button" data-action="preview-side" data-side="back">${icon('copy', 13)} 背面</button>
      </div>
      <div class="toolbar-actions">
        <button class="btn btn-secondary btn-sm btn-icon" type="button" data-action="preview-page" data-delta="-1" ${page <= 1 ? 'disabled' : ''} aria-label="上一页">${icon('chevronLeft', 15)}</button>
        <span class="field-hint" style="min-width:74px;text-align:center;font-variant-numeric:tabular-nums">${page ? `第 ${page} / ${totalPages} 页` : '共 0 页'}</span>
        <button class="btn btn-secondary btn-sm btn-icon" type="button" data-action="preview-page" data-delta="1" ${!totalPages || page >= totalPages ? 'disabled' : ''} aria-label="下一页">${icon('chevronRight', 15)}</button>
      </div>
    </div>
    <div class="preview-note" style="flex-basis:100%">${esc(sideNote)}</div>`;
}

function cardStyle(pos, layout) {
  const pct = (v) => `${(v * 100).toFixed(4)}%`;
  return `left:${pct(pos.x / layout.paperW)};top:${pct(pos.y / layout.paperH)};width:${pct(pos.w / layout.paperW)};height:${pct(pos.h / layout.paperH)}`;
}

function previewStageHtml(layout, totalPages, total) {
  if (!layout.fits) {
    return `<div class="preview-empty">${icon('alertTriangle', 34)}<strong>当前设置无法排版</strong><p>${layout.errors.map(esc).join('<br>')}</p><p>请调整纸张、卡牌尺寸、列数、间距或边距。</p></div>`;
  }
  if (!total) {
    return `<div class="preview-empty">${icon('layers', 34)}<strong>还没有需要打印的卡牌</strong><p>请先在“卡牌匹配”页把至少一张卡牌的打印份数设为大于 0。</p><button class="btn btn-primary" type="button" data-action="go-step" data-step="2">${icon('cards', 16)} 去卡牌匹配</button></div>`;
  }
  if (state.previewSide === 'back') {
    const s = state.draftSettings || {};
    const cards = buildPrintCards(state.deck);
    const chunk = cards.slice(state.previewPage * layout.perPage, (state.previewPage + 1) * layout.perPage);
    const mirrorX = s.flip !== 'short';
    const mirrorY = s.flip === 'short';
    const ox = Number(s.offset_x_mm) || 0;
    const oy = Number(s.offset_y_mm) || 0;
    const backUrl = s.back_image ? `/media/${s.back_image}` : null;
    const inner = chunk.map((_, i) => {
      const pos = slotPosition(layout, i, { mirrorX, mirrorY, offsetX: ox, offsetY: oy });
      const style = cardStyle(pos, layout);
      const cls = `paper-card ${s.card_border ? 'bordered' : ''}`;
      const content = backUrl
        ? imgTag(backUrl, '卡背', 'paper', '卡背图片无法显示')
        : `<div class="placeholder">${icon('image', 20)}<span>未上传卡背</span></div>`;
      return `<div class="${cls}" style="${style}">${content}</div>`;
    }).join('');
    return `<div class="paper back-side" style="--pw:${layout.paperW};--ph:${layout.paperH}">${inner}</div>`;
  }

  const cards = buildPrintCards(state.deck);
  const chunk = cards.slice(state.previewPage * layout.perPage, (state.previewPage + 1) * layout.perPage);
  const s = state.draftSettings || {};
  const inner = chunk.map((card, i) => {
    const pos = slotPosition(layout, i);
    const style = cardStyle(pos, layout);
    let content;
    let cls = 'paper-card';
    if (card.imgUrl) {
      content = imgTag(card.imgUrl, card.name, 'paper', card.name);
    } else {
      cls += ' invalid';
      const label = card.status === 'AMBIGUOUS' ? '待确认' : card.status === 'NOT_FOUND' ? '未找到' : card.status === 'SKIPPED' ? '已跳过' : '缺少图片';
      content = `<div class="placeholder">${icon('alertTriangle', 20)}<span>${esc(card.name)}</span><span>${label}</span></div>`;
    }
    if (s.card_border) cls += ' bordered';
    return `<div class="${cls}" style="${style}">${content}</div>`;
  }).join('');
  let svg = '';
  if (s.cut_marks) {
    const segs = cropMarkSegments(layout, chunk.length);
    if (segs.length) {
      svg = `<svg class="crop-svg" viewBox="0 0 ${layout.paperW} ${layout.paperH}" preserveAspectRatio="none" aria-hidden="true">${segs.map(([x1, y1, x2, y2]) => `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="#4f5873" stroke-width="0.34" stroke-linecap="butt"/>`).join('')}</svg>`;
    }
  }
  return `<div class="paper" style="--pw:${layout.paperW};--ph:${layout.paperH}">${inner}${svg}</div>`;
}

function previewFooterHtml(layout, totalPages, total) {
  const pills = [];
  for (let i = 0; i < totalPages; i += 1) {
    pills.push(`<button class="page-pill ${i === state.previewPage ? 'active' : ''}" type="button" data-action="set-preview-page" data-page="${i}" aria-label="第 ${i + 1} 页">${i + 1}</button>`);
  }
  const invalidCount = buildPrintCards(state.deck).filter((c) => !c.imgUrl).length;
  return `
    <div class="page-pills">${pills.length ? pills.join('') : '<span class="field-hint">暂无页面</span>'}</div>
    <div class="preview-legend">
      <span class="legend-swatch">正常卡图</span>
      <span class="legend-swatch invalid">占位（待匹配/缺图）</span>
      <span>已选 <strong>${total}</strong> 张${invalidCount ? ` · <span style="color:var(--warning)">${invalidCount} 张缺少可用图片</span>` : ''}</span>
    </div>`;
}

function updateSaveIndicator() {
  const el = document.getElementById('save-indicator');
  if (!el) return;
  el.classList.remove('saving', 'error');
  let text = '所有更改会自动保存';
  if (state.settingsError) {
    el.classList.add('error');
    text = `保存失败：${state.settingsError}`;
  } else if (state.savingSettings) {
    el.classList.add('saving');
    text = '正在保存设置…';
  } else if (state.dirtySettings) {
    el.classList.add('saving');
    text = '正在等待保存…';
  } else if (state.lastSavedAt) {
    text = `已自动保存 · ${state.lastSavedAt}`;
  }
  el.innerHTML = `<span class="dot"></span>${esc(text)}`;
}

function currentLayout() {
  return computeLayout(state.draftSettings || state.deck?.settings || {}, state.config?.papers || FALLBACK_PAPERS);
}

function updateLivePreview() {
  if (!state.deck || state.step !== 3) return;
  const layout = currentLayout();
  const total = buildPrintCards(state.deck).length;
  const totalPages = layout.fits && total > 0 ? Math.ceil(total / layout.perPage) : 0;
  if (state.previewPage >= totalPages) state.previewPage = Math.max(0, totalPages - 1);
  if (state.previewPage < 0) state.previewPage = 0;
  updateLayoutSummary(layout);
  const toolbar = document.getElementById('preview-toolbar');
  const stage = document.getElementById('preview-stage');
  const footer = document.getElementById('preview-footer');
  if (toolbar) toolbar.innerHTML = previewToolbarHtml(layout, totalPages, total);
  if (stage) stage.innerHTML = previewStageHtml(layout, totalPages, total);
  if (footer) footer.innerHTML = previewFooterHtml(layout, totalPages, total);
  updateSaveIndicator();
}

function renderPrint() {
  const deck = state.deck;
  if (!deck) { state.step = 1; render(); return; }
  if (!state.draftSettings) state.draftSettings = structuredClone(deck.settings);
  els.main.innerHTML = `
    <div class="page-head">
      <div>
        <div class="eyebrow">Step 3 · Layout & Preview</div>
        <h1>打印设置与实时预览</h1>
        <p>调整纸张、卡牌尺寸、间距与双面打印选项，右侧预览会实时反映 PDF 的实际排版效果。所有尺寸以毫米计算，卡牌默认 63 × 88 mm。</p>
      </div>
      <div class="toolbar-actions">
        <button class="btn btn-secondary" type="button" data-action="go-step" data-step="2">${icon('cards', 16)} 返回打印清单</button>
        <button class="btn btn-primary" type="button" data-action="go-step" data-step="4">${icon('download', 16)} 下一步：导出 PDF</button>
      </div>
    </div>
    <div class="print-layout">
      <section class="card settings-panel">
        <div class="settings-scroll">${settingsSectionsHtml(state.draftSettings)}</div>
        <div class="settings-footer">
          <span id="save-indicator" class="save-indicator"><span class="dot"></span>所有更改会自动保存</span>
          <button class="btn btn-ghost btn-sm" type="button" data-action="reset-layout">${icon('refresh', 14)} 恢复默认排版</button>
        </div>
      </section>
      <section class="card preview-panel">
        <div class="preview-toolbar" id="preview-toolbar"></div>
        <div class="preview-stage" id="preview-stage"></div>
        <div class="preview-footer" id="preview-footer"></div>
      </section>
    </div>`;
  updateLivePreview();
}

function markSettingsDirty() {
  state.settingsVersion += 1;
  state.dirtySettings = true;
  state.settingsError = '';
  updateSaveIndicator();
  scheduleSaveSettings();
}

const scheduleSaveSettings = debounce(() => { saveSettingsNow(); }, 600);

async function saveSettingsNow() {
  scheduleSaveSettings.cancel();
  if (!state.deck || !state.draftSettings) return true;
  if (!state.dirtySettings) return true;
  const deckId = state.deck.id;
  const version = state.settingsVersion;
  const payload = structuredClone(state.draftSettings);
  const seq = ++state.saveSeq;
  state.savingSettings = true;
  state.settingsError = '';
  updateSaveIndicator();
  try {
    const deck = await api.updateDeck(deckId, { settings: payload });
    if (state.deck && state.deck.id === deckId) {
      const keepOutputs = state.deck.outputs;
      state.deck = deck;
      if (!deck.outputs || !deck.outputs.length) state.deck.outputs = keepOutputs || [];
      state.lastSavedAt = fmtClock();
      if (version === state.settingsVersion) {
        state.dirtySettings = false;
        state.savingSettings = false;
      } else {
        state.savingSettings = false;
        scheduleSaveSettings();
      }
    }
    updateSaveIndicator();
    updateDeckChipOnly();
    return true;
  } catch (err) {
    if (seq === state.saveSeq) {
      state.savingSettings = false;
      state.settingsError = err.message || '保存设置失败';
      updateSaveIndicator();
    }
    return false;
  }
}

function readSettingFromElement(el) {
  const key = el.dataset.setting;
  if (!key) return undefined;
  if (el.type === 'checkbox') return el.checked;
  if (el.tagName === 'SELECT') return el.value;
  const kind = el.dataset.kind || 'string';
  if (kind === 'int' || kind === 'float') {
    let num = kind === 'int' ? parseInt(el.value, 10) : parseFloat(el.value);
    if (!Number.isFinite(num)) return undefined;
    const min = el.min !== '' ? Number(el.min) : -Infinity;
    const max = el.max !== '' ? Number(el.max) : Infinity;
    num = Math.min(max, Math.max(min, num));
    return kind === 'int' ? Math.round(num) : num;
  }
  return el.value;
}

function applySettingElementLive(el) {
  const key = el.dataset.setting;
  if (!key || !state.draftSettings) return;
  const value = readSettingFromElement(el);
  if (value === undefined) return;
  state.draftSettings[key] = value;
}

function onSettingsInput(el) {
  applySettingElementLive(el);
  updateLivePreview();
  markSettingsDirty();
}

function onSettingsChange(el) {
  applySettingElementLive(el);
  const value = state.draftSettings?.[el.dataset.setting];
  if (el.type === 'number' && value !== undefined) el.value = value;
  updateLivePreview();
  markSettingsDirty();
}

async function handleBackFile(file) {
  if (!file || state.backUploading) return;
  if (!validateClientImage(file)) return;
  state.backUploading = true;
  if (state.step === 3) renderPrint();
  try {
    const info = await api.uploadBackImage(file);
    state.backUploading = false;
    state.draftSettings.back_image = info.path;
    state.draftSettings.back_enabled = true;
    if (state.step === 3) { renderPrint(); markSettingsDirty(); await saveSettingsNow(); }
    updateLivePreview();
    toast(`卡背图片已上传（${info.width} × ${info.height} px），已自动启用“卡背图”。`, 'success');
  } catch (err) {
    state.backUploading = false;
    if (state.step === 3) renderPrint();
    toast(err.message || '卡背图片上传失败', 'error');
  }
}

function resetLayoutSettings() {
  if (!state.draftSettings) return;
  Object.assign(state.draftSettings, {
    paper: 'A4', card_width_mm: 63, card_height_mm: 88, columns: 3,
    gap_x_mm: 3, gap_y_mm: 3, margin_mm: 5, cut_marks: true, card_border: false,
  });
  renderPrint();
  markSettingsDirty();
  toast('已恢复默认排版（A4 · 63 × 88 mm · 3 × 3 · 间距 3 mm）。', 'info');
}

async function downloadCalibration() {
  if (!state.deck) return;
  const layout = currentLayout();
  if (!layout.fits) {
    toast('当前排版设置无效，无法生成校准测试页。请先修正排版设置。', 'error');
    return;
  }
  if (state.dirtySettings) {
    const ok = await saveSettingsNow();
    if (!ok) { toast('设置保存失败，无法生成校准测试页。', 'error'); return; }
  }
  const url = api.calibrationUrl(state.deck.id);
  const a = document.createElement('a');
  a.href = url;
  a.target = '_blank';
  a.rel = 'noopener';
  a.style.display = 'none';
  document.body.appendChild(a);
  a.click();
  a.remove();
  toast('校准测试页已在新标签页生成（共 4 页：正面 / 长边背面 / 正面 / 短边背面）。', 'info');
}

// ===========================================================================
// Step 4 — Export
// ===========================================================================
async function loadPreflight() {
  if (!state.deck) return;
  state.preflightLoading = true;
  state.preflightError = '';
  if (state.step === 4) renderExport();
  try {
    const pre = await api.preflight(state.deck.id, 'both');
    state.preflight = pre;
  } catch (err) {
    state.preflightError = err.message || '检查失败';
    if (err.detail && err.detail.preflight) state.preflight = err.detail.preflight;
  } finally {
    state.preflightLoading = false;
    if (state.step === 4) renderExport();
  }
}

function preflightIssuesHtml(pre) {
  if (!pre) return '';
  const parts = [];
  if (pre.errors && pre.errors.length) {
    parts.push(`
      <div class="result-block">
        <div class="result-block-title" style="color:var(--danger)">${icon('alertCircle', 16)} 需要先处理（${pre.errors.length}）</div>
        <ul class="issue-list">${pre.errors.map((e) => `<li class="issue-item error">${icon('alertCircle', 15)}<span>${esc(e)}</span></li>`).join('')}</ul>
      </div>`);
  }
  if (pre.low_res && pre.low_res.length) {
    const warnDpi = pre.warn_dpi || 300;
    parts.push(`
      <div class="result-block">
        <div class="result-block-title" style="color:var(--warning)">${icon('alertTriangle', 16)} 分辨率提示（需确认）</div>
        <ul class="issue-list">
          ${pre.low_res.map((l) => `<li class="issue-item warn">${icon('alertTriangle', 15)}<span><strong>${esc(l.name)}</strong>：${l.width}×${l.height} px，按当前卡牌尺寸打印约为 <strong>${Math.round(l.dpi)} DPI</strong>（建议 ≥ ${warnDpi} DPI）。</span></li>`).join('')}
        </ul>
        <label class="ack-box">
          <input type="checkbox" id="allow-low-res" ${state.allowLowRes ? 'checked' : ''}>
          <span><strong>我已知晓以上图片分辨率不足，仍要生成 PDF</strong>图片不会被拉伸，会按原始比例放入卡位并居中留白；打印清晰度可能低于建议值。</span>
        </label>
      </div>`);
  }
  if (pre.aspect_warnings && pre.aspect_warnings.length) {
    parts.push(`
      <div class="result-block">
        <div class="result-block-title">${icon('info', 16)} 图片比例提示</div>
        <ul class="issue-list">${pre.aspect_warnings.map((a) => `<li class="issue-item info">${icon('info', 15)}<span>${esc(a.message)}</span></li>`).join('')}</ul>
      </div>`);
  }
  const general = (pre.warnings || []).filter((w) => !w.includes('分辨率偏低') && !w.includes('比例与卡牌尺寸不一致'));
  if (general.length) {
    parts.push(`
      <div class="result-block">
        <div class="result-block-title">${icon('info', 16)} 其他提示</div>
        <ul class="issue-list">${general.map((w) => `<li class="issue-item warn">${icon('info', 15)}<span>${esc(w)}</span></li>`).join('')}</ul>
      </div>`);
  }
  if (!parts.length) {
    parts.push(`<div class="notice tone-success">${icon('checkCircle', 18)}<div><strong>检查通过。</strong>所有待打印卡牌均已确认并缓存图片，可以生成 PDF。</div></div>`);
  }
  return parts.join('');
}

function exportResultHtml() {
  const res = state.lastExport;
  if (!res) return '';
  const out = res.output || {};
  const inlineUrl = out.inline_url || out.url;
  const downloadUrl = out.download_url || out.url;
  return `
    <div class="export-result">
      <div class="export-result-icon">${icon('checkCircle', 22)}</div>
      <div class="export-result-info">
        <strong>PDF 已生成 · ${res.pages} 页 · ${fmtBytes(res.size_bytes)}</strong>
        <span>${esc(res.filename || out.filename || '')}${res.low_res_acknowledged ? ' · 已确认低分辨率提示' : ''}</span>
      </div>
      <a class="btn btn-primary btn-sm" href="${esc(inlineUrl)}" target="_blank" rel="noopener">${icon('external', 14)} 打开 PDF</a>
      <a class="btn btn-secondary btn-sm" href="${esc(downloadUrl)}">${icon('download', 14)} 下载</a>
    </div>`;
}

function outputsHtml(outputs) {
  if (!outputs || !outputs.length) {
    return `<div class="empty-state" style="padding:22px 12px"><span class="empty-icon">${icon('fileText', 24)}</span><h3>还没有导出记录</h3><p>生成 PDF 后，文件会保存在 output/pdf/ 并显示在这里。</p></div>`;
  }
  return `<div class="outputs-list">${outputs.map((o) => {
    const inlineUrl = o.inline_url || o.url;
    const downloadUrl = o.download_url || o.url;
    return `
      <div class="output-item">
        <div class="output-icon">${icon('fileText', 18)}</div>
        <div class="output-info">
          <div class="output-name" title="${esc(o.filename)}">${esc(o.filename)}</div>
          <div class="output-meta">
            <span class="pill tone-muted">${esc(MODE_LABELS[o.mode] || o.mode)}</span>
            <span>${o.pages} 页${o.back_pages ? `（正 ${o.front_pages} / 背 ${o.back_pages}）` : ''}</span>
            <span>${fmtBytes(o.size_bytes)}</span>
            <span>${fmtDateTime(o.created_at)}</span>
          </div>
        </div>
        <div class="output-actions">
          <a class="btn btn-secondary btn-sm" href="${esc(inlineUrl)}" target="_blank" rel="noopener">打开</a>
          <a class="btn btn-ghost btn-sm" href="${esc(downloadUrl)}">${icon('download', 14)} 下载</a>
        </div>
      </div>`;
  }).join('')}</div>`;
}

function renderExport() {
  const deck = state.deck;
  if (!deck) { state.step = 1; render(); return; }
  const pre = state.preflight;
  const busy = state.exportBusy;
  const loading = state.preflightLoading && !pre;
  const outputs = deck.outputs || [];
  const s = deck.settings || {};
  const latestOutput = outputs[0];
  const sizeValue = state.lastExport ? fmtBytes(state.lastExport.size_bytes) : (latestOutput ? fmtBytes(latestOutput.size_bytes) : '—');
  const layoutText = pre ? `${pre.layout.cols} × ${pre.layout.rows} · ${pre.layout.per_page} 张/页` : `${s.columns} 列 · 行数自动`;
  const cardText = pre ? `${fmtMm(pre.layout.card_w_mm)} × ${fmtMm(pre.layout.card_h_mm)} mm` : `${fmtMm(s.card_width_mm)} × ${fmtMm(s.card_height_mm)} mm`;
  const canBack = Boolean(pre && pre.ok && pre.back_url && s.back_enabled);
  const ackBlocked = Boolean(pre && pre.needs_low_res_ack && !state.allowLowRes);
  const blocked = !pre || !pre.ok || ackBlocked;
  const lock = Boolean(busy) || blocked;

  els.main.innerHTML = `
    <div class="page-head">
      <div>
        <div class="eyebrow">Step 4 · Export</div>
        <h1>导出 PDF</h1>
        <p>使用 ReportLab 以毫米为单位生成实际尺寸 PDF。打印时请在 PDF 阅读器中选择“实际大小 / 100%”，不要选择“适合页面”。</p>
      </div>
      <div class="toolbar-actions">
        <button class="btn btn-secondary" type="button" data-action="go-step" data-step="3">${icon('sliders', 16)} 返回打印设置</button>
        <button class="btn btn-secondary" type="button" data-action="open-history">${icon('folder', 16)} 打开其他项目</button>
      </div>
    </div>

    <div class="summary-grid" style="margin-bottom:16px">
      <div class="summary-tile accent">
        <div class="label">${icon('layers', 14)} 打印卡牌</div>
        <div class="value">${pre ? pre.total_cards : '—'}</div>
        <div class="sub">${pre ? `来自 ${pre.print_entries} 项卡牌条目` : '等待检查'}</div>
      </div>
      <div class="summary-tile">
        <div class="label">${icon('fileText', 14)} 总页面数</div>
        <div class="value">${pre ? pre.pages : '—'}</div>
        <div class="sub">${pre ? (pre.duplex_active ? '正反面交替排列' : '按单面导出计算') : '等待检查'}</div>
      </div>
      <div class="summary-tile">
        <div class="label">${icon('printer', 14)} 正面页数</div>
        <div class="value">${pre ? pre.front_pages : '—'}</div>
        <div class="sub">${pre ? `每页最多 ${pre.per_page} 张` : '等待检查'}</div>
      </div>
      <div class="summary-tile">
        <div class="label">${icon('copy', 14)} 背面页数</div>
        <div class="value">${pre ? pre.back_pages : '—'}</div>
        <div class="sub">${pre ? (pre.back_pages ? `${s.flip === 'short' ? '短边' : '长边'}翻转 · 偏移 ${fmtNum(s.offset_x_mm)} / ${fmtNum(s.offset_y_mm)} mm` : '未启用背面') : '等待检查'}</div>
      </div>
      <div class="summary-tile">
        <div class="label">${icon('save', 14)} PDF 文件大小</div>
        <div class="value">${sizeValue}</div>
        <div class="sub">${state.lastExport ? '最近一次导出' : (latestOutput ? '最近一次输出' : '尚未生成')}</div>
      </div>
      <div class="summary-tile">
        <div class="label">${icon('layout', 14)} 排版</div>
        <div class="value" style="font-size:21px">${esc((pre?.layout.paper) || s.paper || 'A4')}</div>
        <div class="sub">${layoutText} · ${cardText}</div>
      </div>
    </div>

    <div class="export-layout">
      <div class="export-main">
        <section class="card export-panel">
          <div class="card-head" style="margin-bottom:0">
            <div>
              <div class="card-title">${icon('checkCircle', 18)} 导出前检查</div>
              <div class="card-sub">检查未完成匹配、缺失图片、分辨率、比例与卡背设置。</div>
            </div>
            <button class="btn btn-ghost btn-sm" type="button" data-action="refresh-preflight" ${state.preflightLoading || busy ? 'disabled' : ''}>${state.preflightLoading ? '<span class="spinner"></span> 检查中…' : `${icon('refresh', 14)} 重新检查`}</button>
          </div>
          ${loading ? `<div class="loading-banner"><span class="spinner spinner-lg"></span><div>正在检查卡牌、图片与排版…<small>读取本地缓存并计算每页布局与 DPI。</small></div></div>` : ''}
          ${!loading && state.preflightError && !pre ? `<div class="notice tone-danger">${icon('alertCircle', 18)}<div><strong>检查失败：</strong>${esc(state.preflightError)}</div></div>` : ''}
          ${pre ? preflightIssuesHtml(pre) : ''}
        </section>

        <section class="card export-panel">
          <div class="card-head" style="margin-bottom:0">
            <div>
              <div class="card-title">${icon('download', 18)} 生成 PDF</div>
              <div class="card-sub">${pre && pre.duplex_active ? '将生成正面 / 背面交替排列的 PDF，可直接用于打印机双面打印，也可分别导出正面与背面。' : '当前设置为单面输出；如需卡背，请在“打印设置”中上传卡背并同时开启“卡背图”和“正反面打印”。'}</div>
            </div>
          </div>
          ${pre && pre.ok && pre.needs_low_res_ack && !state.allowLowRes ? `<div class="notice tone-warning">${icon('alertTriangle', 18)}<div>存在低分辨率图片：请先在上方勾选“我已知晓以上图片分辨率不足，仍要生成 PDF”，导出按钮才会启用。</div></div>` : ''}
          <div class="export-buttons">
            <button class="btn btn-primary btn-lg" type="button" data-action="export-pdf" data-mode="both" ${lock ? 'disabled' : ''}>
              ${busy === 'both' ? '<span class="spinner"></span> 正在生成 PDF…' : `${icon('printer', 18)} ${pre && pre.duplex_active ? `生成双面 PDF（${pre.pages} 页）` : `生成 PDF（${pre ? pre.pages : 0} 页）`}`}
            </button>
            <button class="btn btn-secondary btn-lg" type="button" data-action="export-pdf" data-mode="front" ${lock ? 'disabled' : ''} title="只生成正面页">
              ${busy === 'front' ? '<span class="spinner"></span> 生成中…' : '仅导出正面 PDF'}
            </button>
            <button class="btn btn-secondary btn-lg" type="button" data-action="export-pdf" data-mode="back" ${busy || blocked || !canBack ? 'disabled' : ''} title="${canBack ? '只生成背面页' : '需要启用卡背图并上传卡背图片'}">
              ${busy === 'back' ? '<span class="spinner"></span> 生成中…' : '仅导出背面 PDF'}
            </button>
          </div>
          ${busy ? `<div class="loading-banner"><span class="spinner"></span><div>正在排版并写入 PDF…<small>${busy === 'back' ? '仅背面' : busy === 'front' ? '仅正面' : '按当前设置'}，完成后会自动下载。</small></div></div>` : ''}
          ${exportResultHtml()}
          <div class="field-hint">${icon('info', 13)} 打印提示：在 PDF 阅读器中选择“实际大小 / 100%”。打印完成后可用尺子测量卡牌，标准尺寸应为宽 63 mm、高 88 mm。双面打印前建议先下载并打印校准测试页。</div>
        </section>
      </div>

      <div class="export-side">
        <section class="card export-panel">
          <div class="card-head" style="margin-bottom:0">
            <div>
              <div class="card-title">${icon('folder', 18)} 项目</div>
              <div class="card-sub">自动保存在本地 SQLite；保存项目还会写入 data/decks/ 下的 JSON 快照。</div>
            </div>
          </div>
          <dl class="kv-list">
            <dt>项目名称</dt><dd>${esc(deck.name)}</dd>
            <dt>更新时间</dt><dd>${fmtDateTime(deck.updated_at)}</dd>
            <dt>清单总数</dt><dd>${deck.stats.total_cards} 张 · ${deck.stats.entry_count} 项</dd>
            <dt>排版设置</dt><dd>${esc((pre?.layout.paper) || s.paper)} · ${layoutText}</dd>
            <dt>卡背 / 双面</dt><dd>${s.duplex && s.back_enabled ? `${FLIP_LABELS[s.flip] || s.flip} · 偏移 ${fmtNum(s.offset_x_mm)} / ${fmtNum(s.offset_y_mm)} mm` : '未启用双面'}</dd>
          </dl>
          <div class="project-actions">
            <button class="btn btn-primary" type="button" data-action="save-project" ${state.saveProjectBusy ? 'disabled' : ''}>${state.saveProjectBusy ? '<span class="spinner"></span> 正在保存项目…' : `${icon('save', 16)} 保存项目`}</button>
            <button class="btn btn-secondary" type="button" data-action="open-history">${icon('folder', 16)} 再次打开项目 / 历史记录</button>
            <button class="btn btn-secondary" type="button" data-action="go-step" data-step="3">${icon('target', 16)} 打印设置与校准测试页</button>
          </div>
        </section>

        <section class="card export-panel">
          <div class="card-head" style="margin-bottom:0">
            <div>
              <div class="card-title">${icon('clock', 18)} 导出记录 <span class="pill tone-muted">${outputs.length}</span></div>
              <div class="card-sub">文件保存在 output/pdf/，可随时重新打开或重新生成。</div>
            </div>
          </div>
          ${outputsHtml(outputs)}
        </section>
      </div>
    </div>`;
  updateDeckChipOnly();
}

async function runExport(mode) {
  if (state.exportBusy || !state.deck) return;
  if (state.dirtySettings) {
    const ok = await saveSettingsNow();
    if (!ok) { toast('打印设置保存失败，无法生成 PDF。', 'error'); return; }
  }
  const pre = state.preflight;
  if (!pre || !pre.ok) {
    toast('还有问题需要先处理，请查看“导出前检查”。', 'error');
    return;
  }
  if (pre.needs_low_res_ack && !state.allowLowRes) {
    toast('存在低分辨率图片：请先勾选确认提示，再生成 PDF。', 'warning');
    return;
  }
  if (mode === 'back' && !(pre.back_url && state.deck.settings.back_enabled)) {
    toast('仅导出背面 PDF 需要先启用卡背图并上传卡背图片。', 'warning');
    return;
  }
  state.exportBusy = mode;
  state.preflightError = '';
  renderExport();
  try {
    const res = await api.exportPdf(state.deck.id, { mode, allow_low_res: state.allowLowRes });
    state.exportBusy = null;
    state.lastExport = res;
    const existing = (state.deck.outputs || []).filter((o) => o.id !== res.output.id);
    state.deck.outputs = [res.output, ...existing];
    state.deck.updated_at = new Date().toISOString();
    renderExport();
    toast(`PDF 已生成：${res.pages} 页，${fmtBytes(res.size_bytes)}。下载即将开始。`, 'success');
    triggerDownload(res.output.download_url || res.output.url);
  } catch (err) {
    state.exportBusy = null;
    if (err.code === 'low_res_ack_required' && err.detail) {
      if (err.detail.preflight) state.preflight = err.detail.preflight;
      state.allowLowRes = false;
      renderExport();
      toast('存在低分辨率图片：请勾选确认提示后再次导出。', 'warning');
    } else if (err.code === 'pdf_blocked' && err.detail) {
      if (err.detail.preflight) state.preflight = err.detail.preflight;
      renderExport();
      toast('无法生成 PDF，请先处理“导出前检查”中列出的问题。', 'error');
    } else {
      renderExport();
      toast(err.message || '生成 PDF 失败', 'error');
    }
  }
}

async function saveProject() {
  if (state.saveProjectBusy || !state.deck) return;
  state.saveProjectBusy = true;
  renderExport();
  try {
    if (state.dirtySettings) {
      const ok = await saveSettingsNow();
      if (!ok) throw new Error('打印设置保存失败，项目未保存。');
    }
    const res = await api.saveDeck(state.deck.id);
    state.deck = res.deck;
    if (!state.draftSettings) state.draftSettings = structuredClone(res.deck.settings);
    state.lastSavedAt = fmtClock();
    state.saveProjectBusy = false;
    renderExport();
    toast(`项目“${res.deck.name}”已保存，并写入 ${res.snapshot || 'data/decks/'}。`, 'success');
  } catch (err) {
    state.saveProjectBusy = false;
    renderExport();
    toast(err.message || '保存项目失败', 'error');
  }
}

// ===========================================================================
// Navigation & render
// ===========================================================================
function render() {
  renderHeader();
  if (state.step === 1) renderSearch();
  else if (state.step === 2) renderMatch();
  else if (state.step === 3) renderPrint();
  else if (state.step === 4) renderExport();
}

async function goStep(step) {
  const n = Number(step);
  if (n === state.step && n !== 4) return;
  if (n > 1 && (!state.deck || !state.deck.items.length)) {
    toast('请先搜索并添加至少一张卡牌。', 'info');
    return;
  }
  if (state.step === 3 && n !== 3) {
    const ok = await saveSettingsNow();
    if (!ok && n === 4) {
      toast('打印设置保存失败，请先修正设置再导出。', 'error');
      return;
    }
  }
  if (n === 2) state.candidateModalItemId = null;
  if (n === 3) {
    if (!state.draftSettings) state.draftSettings = structuredClone(state.deck.settings);
    state.previewPage = 0;
    state.previewSide = 'front';
  }
  if (n === 4) {
    state.allowLowRes = false;
    state.exportBusy = null;
    state.step = 4;
    state.preflight = null;
    state.preflightError = '';
    render();
    window.scrollTo({ top: 0, behavior: 'smooth' });
    await loadPreflight();
    return;
  }
  state.step = n;
  render();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

// ===========================================================================
// Event wiring
// ===========================================================================
async function onClick(event) {
  const el = event.target.closest('[data-action]');
  if (!el) return;
  const action = el.dataset.action;

  if (action === 'modal-backdrop') {
    if (event.target === el) {
      if (state.confirmDialog) cancelConfirm();
      else closeTransientModals();
    }
    return;
  }

  switch (action) {
    case 'go-step':
      if (el.disabled) return;
      goStep(el.dataset.step);
      break;
    case 'open-history': openHistory(); break;
    case 'modal-close': closeTransientModals(); break;
    case 'confirm-cancel': cancelConfirm(); break;
    case 'confirm-ok': runConfirm(); break;
    case 'history-refresh': loadHistory(); break;
    case 'history-new':
      state.historyOpen = false;
      state.confirmDialog = null;
      renderModal();
      clearCurrentDeck();
      resetSearchState();
      state.step = 1;
      state.matchFilter = 'ALL';
      state.matchQuery = '';
      render();
      window.scrollTo({ top: 0, behavior: 'smooth' });
      break;
    case 'history-open': {
      const id = Number(el.dataset.deckId);
      state.historyOpen = false;
      state.confirmDialog = null;
      renderModal();
      try {
        const deck = await api.getDeck(id);
        setDeck(deck);
        state.step = deck.items.length ? 2 : 1;
        state.matchFilter = 'ALL';
        state.matchQuery = '';
        render();
        window.scrollTo({ top: 0, behavior: 'smooth' });
        toast(`已打开项目“${deck.name}”。`, 'success');
      } catch (err) {
        toast(err.message || '打开项目失败', 'error');
      }
      break;
    }
    case 'history-delete': {
      const id = Number(el.dataset.deckId);
      const target = state.historyDecks.find((d) => d.id === id);
      const name = target?.name || '该项目';
      openConfirm({
        title: '删除打印清单项目',
        message: `确定删除项目“${name}”吗？清单内容、打印设置与导出记录会被移除，属于该项目的已生成 PDF 也会被删除；已经缓存的公共卡牌图片会被保留，不会被删除。此操作无法撤销。`,
        confirmLabel: '删除项目',
        danger: true,
        onConfirm: async () => {
          await api.deleteDeck(id);
          state.historyDecks = state.historyDecks.filter((d) => d.id !== id);
          if (state.deck && state.deck.id === id) {
            clearCurrentDeck();
            render();
          } else if (state.step > 1) {
            renderHeader();
          }
          toast(`已删除项目“${name}”。已缓存的公共卡牌图片保持不变。`, 'info');
        },
      });
      break;
    }
    // ---- step 1
    case 'do-search': runSearch(false); break;
    case 'refresh-search': runSearch(true); break;
    case 'search-suggest': {
      const s = state.search;
      s.name = el.dataset.name || '';
      s.setCode = '';
      s.number = '';
      const nEl = document.getElementById('search-name'); if (nEl) nEl.value = s.name;
      const cEl = document.getElementById('search-code'); if (cEl) cEl.value = '';
      const numEl = document.getElementById('search-number'); if (numEl) numEl.value = '';
      runSearch(false);
      break;
    }
    case 'add-search-result': {
      const cardEl = el.closest('.result-card');
      const qtyInput = cardEl ? cardEl.querySelector('[data-result-qty]') : null;
      addSearchResult(el.dataset.cardKey || '', qtyInput ? qtyInput.value : 1);
      break;
    }
    case 'upload-result-image': pickResultUpload(el.dataset.cardKey || ''); break;
    case 'list-inc': adjustListItem(Number(el.dataset.itemId), 1); break;
    case 'list-dec': adjustListItem(Number(el.dataset.itemId), -1); break;
    case 'quick-remove-item': removeItemDirect(Number(el.dataset.itemId)); break;
    case 'remove-item': requestRemoveItem(Number(el.dataset.itemId)); break;
    case 'clear-list': {
      if (!state.deck || !state.deck.items.length) break;
      const count = state.deck.items.length;
      const total = state.deck.stats.total_cards;
      openConfirm({
        title: '清空打印清单',
        message: `确定清空打印清单中的全部 ${count} 项（共 ${total} 张）吗？已缓存的卡牌图片和已上传的图片文件不会被删除，此操作无法撤销。`,
        confirmLabel: '清空清单',
        danger: true,
        onConfirm: async () => {
          const deck = await api.clearPrintListItems(state.deck.id);
          setDeck(deck);
          state.matchFilter = 'ALL';
          state.matchQuery = '';
          renderMatch();
          toast('打印清单已清空。已缓存的卡牌图片不会被删除。', 'info');
        },
      });
      break;
    }
    case 'open-custom': {
      const box = document.getElementById('custom-box');
      if (box) {
        box.open = true;
        box.scrollIntoView({ behavior: 'smooth', block: 'center' });
        const input = document.getElementById('custom-name');
        if (input) input.focus({ preventScroll: true });
      }
      break;
    }
    case 'custom-pick-file': {
      const input = document.getElementById('custom-file-input');
      if (input) input.click();
      break;
    }
    case 'custom-add': addCustomCard(); break;
    case 'start-new-list': {
      openConfirm({
        title: '新建空白打印清单',
        message: '当前打印清单会保留在项目历史中。确定新建一张空白打印清单吗？',
        confirmLabel: '新建清单',
        onConfirm: async () => {
          state.historyOpen = false;
          clearCurrentDeck();
          resetSearchState();
          state.step = 1;
          state.matchFilter = 'ALL';
          state.matchQuery = '';
          render();
          window.scrollTo({ top: 0, behavior: 'smooth' });
          toast('已新建空白打印清单，可以开始搜索添加卡牌。', 'info');
        },
      });
      break;
    }
    // ---- step 2
    case 'set-filter':
      state.matchFilter = el.dataset.filter || 'ALL';
      if (state.step === 2) renderMatch();
      break;
    case 'open-candidates': {
      state.candidateModalItemId = Number(el.dataset.itemId);
      renderModal();
      break;
    }
    case 'confirm-candidate':
      confirmCandidate(Number(el.dataset.itemId), el.dataset.cardKey);
      break;
    case 'research-item':
      if (state.step === 2) beginResearch(Number(el.dataset.itemId));
      break;
    case 'upload-manual':
      pickManualFile(Number(el.dataset.itemId));
      break;
    case 'skip-item':
      if (state.step === 2) skipItem(Number(el.dataset.itemId));
      break;
    case 'match-all': batchMatch('all'); break;
    case 'match-unresolved': batchMatch('unresolved'); break;
    case 'select-all': selectAllOrNone('all'); break;
    case 'select-none': selectAllOrNone('none'); break;
    // ---- step 3
    case 'preview-side':
      state.previewSide = el.dataset.side === 'back' ? 'back' : 'front';
      updateLivePreview();
      break;
    case 'preview-page': {
      const delta = Number(el.dataset.delta) || 0;
      const layout = currentLayout();
      const total = buildPrintCards(state.deck).length;
      const totalPages = layout.fits && total > 0 ? Math.ceil(total / layout.perPage) : 0;
      state.previewPage = Math.min(Math.max(0, state.previewPage + delta), Math.max(0, totalPages - 1));
      updateLivePreview();
      break;
    }
    case 'set-preview-page':
      state.previewPage = Number(el.dataset.page) || 0;
      updateLivePreview();
      break;
    case 'set-flip':
      if (!state.draftSettings) break;
      state.draftSettings.flip = el.dataset.flip === 'short' ? 'short' : 'long';
      renderPrint();
      markSettingsDirty();
      break;
    case 'reset-layout': resetLayoutSettings(); break;
    case 'pick-back-image': {
      const input = document.getElementById('back-file-input');
      if (input) input.click();
      break;
    }
    case 'remove-back':
      if (!state.draftSettings) break;
      state.draftSettings.back_image = null;
      state.draftSettings.back_enabled = false;
      state.draftSettings.duplex = false;
      renderPrint();
      markSettingsDirty();
      toast('已移除卡背图片并关闭双面打印。', 'info');
      break;
    case 'download-calibration': downloadCalibration(); break;
    // ---- step 4
    case 'refresh-preflight':
      if (state.dirtySettings) await saveSettingsNow();
      loadPreflight();
      break;
    case 'export-pdf': runExport(el.dataset.mode || 'both'); break;
    case 'save-project': saveProject(); break;
    default:
      break;
  }
}

function onInput(event) {
  const el = event.target;
  if (!el || !el.dataset) return;

  if (el.id === 'search-name') { state.search.name = el.value; return; }
  if (el.id === 'search-code') { state.search.setCode = el.value; return; }
  if (el.id === 'search-number') { state.search.number = el.value; return; }
  if (el.id === 'custom-name') { state.search.custom.name = el.value; return; }
  if (el.id === 'custom-code') { state.search.custom.setCode = el.value; return; }
  if (el.id === 'custom-number') { state.search.custom.number = el.value; return; }
  if (el.id === 'custom-qty') { state.search.custom.quantity = el.value; return; }
  if (el.id === 'match-search') {
    state.matchQuery = el.value;
    updateMatchList();
    return;
  }
  if (el.dataset.setting && state.step === 3 && el.type === 'number') {
    onSettingsInput(el);
  }
}

function onChange(event) {
  const el = event.target;
  if (!el || !el.dataset) return;

  if (el.id === 'custom-file-input') {
    const file = el.files && el.files[0];
    el.value = '';
    handleCustomFile(file);
    return;
  }
  if (el.id === 'global-file-input') {
    const file = el.files && el.files[0];
    el.value = '';
    handleManualFile(file);
    return;
  }
  if (el.id === 'back-file-input') {
    const file = el.files && el.files[0];
    el.value = '';
    handleBackFile(file);
    return;
  }
  if (el.id === 'allow-low-res') {
    state.allowLowRes = el.checked;
    if (state.step === 4) renderExport();
    return;
  }
  if (el.dataset.setting && state.step === 3) {
    if (el.type !== 'number') onSettingsChange(el);
    else onSettingsChange(el);
    return;
  }
  if (el.dataset.field && el.dataset.itemId && state.step === 2) {
    updateItemField(Number(el.dataset.itemId), el.dataset.field, el.value);
  }
}

function onKeyDown(event) {
  if (event.key === 'Enter' && event.target && ['search-name', 'search-code', 'search-number'].includes(event.target.id)) {
    event.preventDefault();
    runSearch(false);
    return;
  }
  if (event.key !== 'Escape') return;
  if (state.confirmDialog) cancelConfirm();
  else if (state.candidateModalItemId != null || state.historyOpen) closeTransientModals();
}

window.addEventListener('dragover', (e) => {
  if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files')) e.preventDefault();
});
window.addEventListener('drop', (e) => {
  if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files')) e.preventDefault();
});

function bindGlobalHandlers() {
  document.addEventListener('click', onClick);
  document.addEventListener('input', onInput);
  document.addEventListener('change', onChange);
  document.addEventListener('keydown', onKeyDown);
}

// ===========================================================================
// Initialisation
// ===========================================================================
async function init() {
  bindGlobalHandlers();
  try {
    state.config = await api.getConfig();
  } catch (err) {
    toast(err.message || '无法连接本地服务', 'error', 8000);
  }
  renderHeader();
  try {
    const lastId = localStorage.getItem('pokeprint.lastDeckId');
    if (lastId) {
      const deck = await api.getDeck(Number(lastId));
      setDeck(deck);
      state.step = deck.items.length ? 2 : 1;
      state.matchFilter = 'ALL';
    }
  } catch {
    persistDeckId(null);
  }
  render();
}

init();
