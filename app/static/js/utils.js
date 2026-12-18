// Shared helpers, icons, pure layout math (mirrors app/layout.py) and PDF crop marks.

const PAth = {
  cards: '<rect x="4" y="5" width="11" height="15" rx="2"/><path d="M8 5V3.8A1.8 1.8 0 0 1 9.8 2h8.4A1.8 1.8 0 0 1 20 3.8v12.4a1.8 1.8 0 0 1-1.8 1.8H15"/>',
  upload: '<path d="M12 16V4"/><path d="m7 9 5-5 5 5"/><path d="M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>',
  download: '<path d="M12 4v12"/><path d="m7 11 5 5 5-5"/><path d="M4 17v1a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-1"/>',
  fileText: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h6"/>',
  trash: '<path d="M3 6h18"/><path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.6-3.6"/>',
  searchX: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.6-3.6"/><path d="m8.5 8.5 5 5M13.5 8.5l-5 5"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  checkCircle: '<circle cx="12" cy="12" r="9"/><path d="m8.5 12.3 2.5 2.5 4.8-5.2"/>',
  alertTriangle: '<path d="M10.3 3.9 2.6 17.2A1.9 1.9 0 0 0 4.3 20h15.4a1.9 1.9 0 0 0 1.7-2.8L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4"/><path d="M12 16.5h.01"/>',
  alertCircle: '<circle cx="12" cy="12" r="9"/><path d="M12 7.5V13"/><path d="M12 16.5h.01"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><path d="M12 7.5h.01"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  refresh: '<path d="M20 11a8 8 0 0 0-14.6-4.2L4 8"/><path d="M4 4v4h4"/><path d="M4 13a8 8 0 0 0 14.6 4.2L20 16"/><path d="M20 20v-4h-4"/>',
  image: '<rect x="3" y="4" width="18" height="16" rx="2.5"/><circle cx="8.5" cy="9.5" r="1.6"/><path d="m21 15-4.5-4.5L7 20"/>',
  skip: '<path d="M5 5l7 7-7 7"/><path d="M13 5l7 7-7 7"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.6 9a2.5 2.5 0 1 1 3.8 2.1c-.9.6-1.4 1.1-1.4 2.2"/><path d="M12 17h.01"/>',
  chevronLeft: '<path d="m14.5 5-7 7 7 7"/>',
  chevronRight: '<path d="m9.5 5 7 7-7 7"/>',
  printer: '<path d="M6 9V3h12v6"/><rect x="3" y="9" width="18" height="8" rx="2"/><path d="M6 14h12v7H6z"/>',
  sliders: '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
  layers: '<path d="m12 3 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5"/><path d="m3 16 9 5 9-5"/>',
  layout: '<rect x="3" y="3" width="18" height="18" rx="2.5"/><path d="M3 9h18M3 15h18M9 3v18M15 3v18"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z"/>',
  save: '<path d="M5 3h11l3 3v13a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z"/><path d="M7 3v6h8V3"/><path d="M7 21v-7h10v7"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  minus: '<path d="M5 12h14"/>',
  external: '<path d="M14 4h6v6"/><path d="M20 4 10 14"/><path d="M18 13v5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h5"/>',
  sparkles: '<path d="m12 3 1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8L12 3Z"/><path d="m19 15 .9 2.3L22 18.2l-2.1.9L19 21.5l-.9-2.4-2.1-.9 2.1-.9L19 15Z"/>',
  flipH: '<path d="M12 3v18"/><path d="M8 7 4 12l4 5V7ZM16 7l4 5-4 5V7Z"/>',
  flipV: '<path d="M3 12h18"/><path d="M7 8l5-4 5 4H7ZM7 16l5 4 5-4H7Z"/>',
  target: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.2 2"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
  eye: '<path d="M2 12s3.8-7 10-7 10 7 10 7-3.8 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
};
// Fix the capitalisation typo for the first icon key without changing callers.
PAth.cards = PAth.cards;

export const ICONS = PAth;

export function icon(name, size = 18, cls = '') {
  const body = ICONS[name] || ICONS.info;
  return `<svg class="${cls}" viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
}

export function esc(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function pad2(n) { return String(n).padStart(2, '0'); }

export function fmtDateTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

export function fmtClock(date = new Date()) {
  return `${pad2(date.getHours())}:${pad2(date.getMinutes())}:${pad2(date.getSeconds())}`;
}

export function fmtBytes(n) {
  const value = Number(n);
  if (!Number.isFinite(value) || value < 0) return '—';
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(2)} MB`;
}

export function fmtNum(n, digits = 2) {
  const value = Number(n);
  if (!Number.isFinite(value)) return '0';
  return String(Number(value.toFixed(digits)));
}

export function clampNum(value, min, max, fallback) {
  const n = Number(value);
  if (!Number.isFinite(n)) return fallback;
  return Math.min(max, Math.max(min, n));
}

export function debounce(fn, wait = 400) {
  let timer = null;
  const wrapped = (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => { timer = null; fn(...args); }, wait);
  };
  wrapped.cancel = () => { clearTimeout(timer); timer = null; };
  wrapped.flush = (...args) => { clearTimeout(timer); timer = null; fn(...args); };
  return wrapped;
}

export function fmtMm(n) {
  const v = Number(n);
  if (!Number.isFinite(v)) return '0';
  return String(Math.round(v * 100) / 100);
}

// ------------------------------------------------------------------ constants
export const FALLBACK_PAPERS = {
  A4: { width_mm: 210, height_mm: 297 },
  A5: { width_mm: 148, height_mm: 210 },
  Letter: { width_mm: 215.9, height_mm: 279.4 },
};

export const PAPER_LABELS = { A4: 'A4（210 × 297 mm）', A5: 'A5（148 × 210 mm）', Letter: 'Letter（215.9 × 279.4 mm）' };

export const STATUS_META = {
  MATCHED: { label: '已确认', tone: 'success', icon: 'checkCircle', short: '已确认' },
  AMBIGUOUS: { label: '多候选待确认', tone: 'warning', icon: 'help', short: '待确认' },
  NOT_FOUND: { label: '未找到', tone: 'danger', icon: 'searchX', short: '未找到' },
  MANUAL: { label: '手动图片', tone: 'info', icon: 'image', short: '手动图片' },
  SKIPPED: { label: '已跳过', tone: 'muted', icon: 'skip', short: '已跳过' },
};

export const FILTERS = [
  { key: 'ALL', label: '全部卡牌' },
  { key: 'MATCHED', label: '已匹配' },
  { key: 'UNMATCHED', label: '未匹配' },
  { key: 'AMBIGUOUS', label: '多候选' },
  { key: 'POKEMON', label: '宝可梦' },
  { key: 'TRAINER', label: '训练家' },
  { key: 'ENERGY', label: '能量' },
  { key: 'SKIPPED', label: '已跳过' },
];

export function itemPassesFilter(item, filter) {
  switch (filter) {
    case 'MATCHED': return item.status === 'MATCHED' || item.status === 'MANUAL';
    case 'UNMATCHED': return item.status === 'AMBIGUOUS' || item.status === 'NOT_FOUND';
    case 'AMBIGUOUS': return item.status === 'AMBIGUOUS';
    case 'POKEMON': return item.category === 'pokemon';
    case 'TRAINER': return item.category === 'trainer';
    case 'ENERGY': return item.category === 'energy';
    case 'SKIPPED': return item.status === 'SKIPPED';
    default: return true;
  }
}

export const MODE_LABELS = { both: '完整 PDF', front: '仅正面', back: '仅背面' };

// ------------------------------------------------------------------ layout math
// Mirrors app/layout.py compute_layout so the live preview matches the PDF.
export function computeLayout(settings = {}, papers = {}) {
  const sizes = { ...FALLBACK_PAPERS, ...(papers || {}) };
  let paper = String(settings.paper || 'A4');
  const warnings = [];
  const errors = [];
  if (!sizes[paper]) {
    errors.push(`不支持的纸张类型“${paper}”，可选 A4 / A5 / Letter。`);
    paper = 'A4';
  }
  const paperW = sizes[paper].width_mm;
  const paperH = sizes[paper].height_mm;
  const num = (v, fallback) => {
    const n = Number(v);
    return Number.isFinite(n) ? n : fallback;
  };
  let cw = num(settings.card_width_mm, 63);
  let ch = num(settings.card_height_mm, 88);
  const gx = Math.max(0, num(settings.gap_x_mm, 3));
  const gy = Math.max(0, num(settings.gap_y_mm, 3));
  const margin = Math.max(0, num(settings.margin_mm, 5));
  let req = Math.round(num(settings.columns, 3));
  if (cw <= 0 || ch <= 0) {
    errors.push('卡牌尺寸必须大于 0。');
    cw = cw > 0 ? cw : 63;
    ch = ch > 0 ? ch : 88;
  }
  if (req < 1) { errors.push('列数必须至少为 1。'); req = 1; }
  if (req > 12) { req = 12; warnings.push('列数已限制为 12。'); }

  const availW = paperW - 2 * margin;
  const availH = paperH - 2 * margin;
  let cols = 0;
  let rows = 0;
  const eps = 1e-9;
  if (availW <= 0 || availH <= 0) {
    errors.push('页面边距过大，没有可用排版区域。');
  } else {
    if (cw > availW + 1e-6) {
      errors.push(`卡牌宽度 ${fmtNum(cw)} mm 超出 ${paper} 页面可用宽度 ${fmtNum(availW)} mm。`);
    } else {
      const capacity = Math.max(1, Math.floor((availW + gx + eps) / (cw + gx)));
      cols = Math.min(req, capacity);
      if (cols < req) {
        warnings.push(`${paper} 页面在 ${fmtNum(margin)} mm 边距下每行最多容纳 ${capacity} 列，列数已从 ${req} 自动调整为 ${cols}。`);
      }
    }
    if (ch > availH + 1e-6) {
      errors.push(`卡牌高度 ${fmtNum(ch)} mm 超出 ${paper} 页面可用高度 ${fmtNum(availH)} mm。`);
      rows = 0;
    } else {
      rows = Math.floor((availH + gy + eps) / (ch + gy));
      if (rows < 1) { errors.push('页面可用高度不足以放置一张卡牌。'); rows = 0; }
    }
  }
  let perPage = 0;
  let gridW = 0;
  let gridH = 0;
  let x0 = 0;
  let y0 = 0;
  if (cols >= 1 && rows >= 1) {
    perPage = cols * rows;
    gridW = cols * cw + (cols - 1) * gx;
    gridH = rows * ch + (rows - 1) * gy;
    if (gridW > paperW - 2 * margin + 1e-6) errors.push('排版宽度超出页面可用宽度，请减小卡牌尺寸、间距或列数。');
    if (gridH > paperH - 2 * margin + 1e-6) errors.push('排版高度超出页面可用高度，请减小卡牌尺寸或间距。');
    x0 = (paperW - gridW) / 2;
    y0 = (paperH - gridH) / 2;
  }
  return {
    paper, paperW, paperH, cw, ch, gx, gy, margin, columnsRequested: req,
    cols, rows, perPage, gridW, gridH, x0, y0,
    fits: errors.length === 0 && perPage > 0, warnings, errors,
  };
}

export function slotPosition(layout, index, opts = {}) {
  const { mirrorX = false, mirrorY = false, offsetX = 0, offsetY = 0 } = opts;
  const col = index % layout.cols;
  const row = Math.floor(index / layout.cols);
  let x = layout.x0 + col * (layout.cw + layout.gx);
  let y = layout.y0 + row * (layout.ch + layout.gy);
  if (mirrorX) x = layout.paperW - x - layout.cw;
  if (mirrorY) y = layout.paperH - y - layout.ch;
  x += offsetX;
  y += offsetY;
  return { x, y, w: layout.cw, h: layout.ch };
}

// Mirrors _crop_mark_segments in app/pdf_engine.py.
export function cropMarkSegments(layout, count) {
  const rects = [];
  for (let i = 0; i < count; i += 1) {
    const s = slotPosition(layout, i);
    rects.push({ x: s.x, y: s.y, w: s.w, h: s.h });
  }
  const off = 0.8;
  const len = 1.8;
  const eps = 1e-6;
  const segments = [];
  const hits = (x1, y1, x2, y2, r) => {
    const sx1 = Math.min(x1, x2); const sx2 = Math.max(x1, x2);
    const sy1 = Math.min(y1, y2); const sy2 = Math.max(y1, y2);
    return !(sx2 < r.x - eps || sx1 > r.x + r.w + eps || sy2 < r.y - eps || sy1 > r.y + r.h + eps);
  };
  for (let idx = 0; idx < rects.length; idx += 1) {
    const { x, y, w, h } = rects[idx];
    const corners = [
      [x, y, -1, -1], [x + w, y, 1, -1], [x, y + h, -1, 1], [x + w, y + h, 1, 1],
    ];
    for (const [cx, cy, sx, sy] of corners) {
      const hSeg = sx < 0 ? [cx - off - len, cy, cx - off, cy] : [cx + off, cy, cx + off + len, cy];
      const vSeg = sy < 0 ? [cx, cy - off - len, cx, cy - off] : [cx, cy + off, cx, cy + off + len];
      for (const [x1, y1, x2, y2] of [hSeg, vSeg]) {
        if (Math.min(x1, x2) < -eps || Math.max(x1, x2) > layout.paperW + eps) continue;
        if (Math.min(y1, y2) < -eps || Math.max(y1, y2) > layout.paperH + eps) continue;
        let blocked = false;
        for (let o = 0; o < rects.length; o += 1) {
          if (o !== idx && hits(x1, y1, x2, y2, rects[o])) { blocked = true; break; }
        }
        if (!blocked) segments.push([x1, y1, x2, y2]);
      }
    }
  }
  return segments;
}

export function buildPrintCards(deck) {
  const cards = [];
  for (const item of deck.items || []) {
    if (item.status === 'SKIPPED') continue;
    const copies = Math.max(0, Number(item.effective_print_quantity ?? item.print_quantity ?? 0));
    if (!copies) continue;
    const usable = item.status === 'MATCHED' || item.status === 'MANUAL';
    for (let i = 0; i < copies; i += 1) {
      cards.push({
        item,
        name: item.name,
        imgUrl: usable ? item.image_url : null,
        usable,
        status: item.status,
      });
    }
  }
  return cards;
}

// Small helper for safe inline image markup with a global error fallback.
export function imgTag(url, alt, fallbackKind, fallbackText) {
  if (!url) return '';
  return `<img src="${esc(url)}" alt="${esc(alt)}" loading="lazy" data-fallback="${esc(fallbackKind)}" data-fallback-text="${esc(fallbackText || '')}">`;
}
