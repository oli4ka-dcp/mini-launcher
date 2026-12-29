/* Мини-Лаунчер — ядро интерфейса: состояние, API, навигация, задачи, уведомления */
'use strict';

const PAGE_TITLES = { home: 'Играть', catalog: 'Каталог', content: 'Содержимое', instances: 'Инстансы', settings: 'Настройки', skins: 'Скины (бета)', servers: 'Серверы', support: 'Поддержка' };
const LOADER_NAMES = { vanilla: 'Vanilla', fabric: 'Fabric', forge: 'Forge', neoforge: 'NeoForge', quilt: 'Quilt' };
const LOADER_BADGE = { vanilla: 'line', fabric: 'accent', forge: 'amber', neoforge: 'blue', quilt: 'purple' };
const TYPE_NAMES = { mod: 'Моды', resourcepack: 'Ресурспаки', shader: 'Шейдеры' };
const TYPE_TO_KIND = { mod: 'mods', resourcepack: 'resourcepacks', shader: 'shaderpacks' };
const KIND_TO_TYPE = { mods: 'mod', resourcepacks: 'resourcepack', shaderpacks: 'shader' };
const KIND_NAMES = { mods: 'Моды', resourcepacks: 'Ресурспаки', shaderpacks: 'Шейдеры' };
const KIND_ACC = { mods: 'модов', resourcepacks: 'ресурспаков', shaderpacks: 'шейдеров' };
const SOURCE_LABELS = { modrinth: 'Modrinth', curseforge: 'CurseForge', manual: 'Нет в Modrinth' };
const THEMES = {
  cream: { label: 'Бело-тёмно-коричневый', href: 'themes/cream-graphite.css' },
  graphite: { label: 'Графит и лёд', href: 'themes/graphite-ice.css' },
  night: { label: 'Ночной синий', href: 'themes/night-blue.css' },
  forest: { label: 'Тёмный лес', href: 'themes/forest.css' },
  sunset: { label: 'Закат', href: 'themes/sunset.css' },
  neon: { label: 'Неон', href: 'themes/neon.css' },
};
const THEME_STORAGE_KEY = 'mini-launcher-theme';

const S = {
  app: null, settings: {}, instances: [], activeId: '', javas: [], system: {}, accents: [],
  auth: { configured: false, account: null, pending: null }, msPollTimer: null, msLoginActive: false,
  running: {}, catalogInfo: { using_proxy: true },
  page: 'home', mcVersions: null, booted: false, stateBusy: false,
  launching: new Set(), installing: new Set(), watches: new Map(), prevExit: {}, launcherMinimizedForGame: false, taskDockCollapsed: false,
  installedByKey: new Map(), installedLoadedFor: null,
  catalog: { source: 'modrinth', type: 'mod', query: '', sort: 'popular', category: '', categories: [], categoriesKey: '', offset: 0, total: 0, items: [], loading: false, loadingMore: false, loadMoreFailed: false, seq: 0, error: null, note: '', installedOnly: false },
  content: { data: null, tab: 'mods', loading: false, category: 'all', sort: 'name', sortDir: 'asc' },
  instanceView: null, updates: null,
  support: { configured: false, bot_online: false, direct_available: false, ticket: null, messages: [], faq: [], error: '', loading: false, sending: false, pollBusy: false, timer: null, lastCount: -1, faqSig: '' },
  skins: { loading: false, state: null, error: null, preview: null, previewLoading: false, previewError: null, busy: false },
  servers: { loading: false, overview: null, error: null, busy: false, logTimer: null, logText: '' },
  detail: null, pollTimer: null,
};

/* ---------- базовые утилиты ---------- */
const $ = (id) => document.getElementById(id);
const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const icon = (name, cls = '') => `<svg class="ic ${cls}" aria-hidden="true"><use href="#i-${name}"></use></svg>`;
const AVATAR_COLORS = ['#e08a2e', '#2fa58b', '#3f8be8', '#8b63e8', '#d45890', '#d65a4a', '#1e9fc4'];
const _hexMix = (hex, target, amount) => {
  const n = parseInt(String(hex || '').replace('#', ''), 16);
  if (!Number.isFinite(n)) return hex;
  const mix = (c) => Math.round(c + (target - c) * amount);
  return `#${[mix((n >> 16) & 255), mix((n >> 8) & 255), mix(n & 255)].map((v) => clampNum(v, 0, 255).toString(16).padStart(2, '0')).join('')}`;
};
function instanceAvatarSrc(inst) {
  if (!inst) return '';
  if (inst.avatar) return inst.avatar;
  return (inst.modpack && inst.modpack.icon_url) || '';
}
function instanceAutoColor(inst) {
  const accent = String((inst && inst.accent) || '');
  if (/^#[0-9a-f]{6}$/i.test(accent)) return accent;
  const seed = String((inst && (inst.id || inst.name)) || '');
  let h = 0;
  for (let i = 0; i < seed.length; i += 1) h = (h * 31 + seed.charCodeAt(i)) >>> 0;
  return AVATAR_COLORS[h % AVATAR_COLORS.length];
}
function instanceAutoAvatarSrc(inst) {
  const name = String((inst && inst.name) || '').trim();
  const m = name.match(/[A-Za-zА-Яа-яЁё0-9]/);
  const letter = m ? m[0].toUpperCase() : '?';
  const base = instanceAutoColor(inst);
  const light = _hexMix(base, 255, 0.28);
  const dark = _hexMix(base, 0, 0.22);
  const n = parseInt(base.replace('#', ''), 16);
  const lum = 0.299 * ((n >> 16) & 255) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255);
  const fg = lum > 165 ? '#142018' : '#ffffff';
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${light}"/><stop offset="1" stop-color="${dark}"/></linearGradient></defs><rect width="128" height="128" rx="28" fill="url(#g)"/><text x="64" y="68" text-anchor="middle" dominant-baseline="middle" font-family="Segoe UI, Arial, sans-serif" font-size="64" font-weight="700" fill="${fg}">${letter}</text></svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}
function instanceAvatarHtml(inst, cls = '') {
  const src = instanceAvatarSrc(inst) || instanceAutoAvatarSrc(inst);
  const remote = /^https?:\/\//i.test(src) ? ' referrerpolicy="no-referrer"' : '';
  return `<img class="inst-avatar ${cls}" src="${esc(src)}" alt=""${remote}>`;
}
const clampNum = (n, lo, hi) => Math.max(lo, Math.min(hi, n));

function normalizeTheme(name) {
  return THEMES[name] ? name : 'cream';
}
function applyTheme(name, options = {}) {
  const theme = normalizeTheme(name);
  const link = $('themeStyles');
  if (link) {
    const href = THEMES[theme].href;
    if (!(link.getAttribute('href') || '').endsWith(href)) link.setAttribute('href', href);
  }
  document.documentElement.setAttribute('data-theme', theme);
  if (options.persist !== false) {
    try { localStorage.setItem(THEME_STORAGE_KEY, theme); } catch (_) { /* localStorage может быть недоступен */ }
    try {
      const url = new URL(location.href);
      if (url.searchParams.get('theme') !== theme) {
        url.searchParams.set('theme', theme);
        history.replaceState(null, '', url.pathname + url.search + url.hash);
      }
    } catch (_) { /* адрес может быть недоступен для замены */ }
  }
  S.theme = theme;
  const wrap = $('themeOptions');
  if (wrap) {
    wrap.querySelectorAll('.theme-option').forEach((btn) => {
      const active = btn.dataset.theme === theme;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-checked', active ? 'true' : 'false');
    });
  }
  return theme;
}

function fmtNum(n) {
  const num = Number(n) || 0;
  try { return new Intl.NumberFormat('ru-RU').format(num); } catch (_) { return String(num); }
}
function fmtCompact(n) {
  const num = Number(n) || 0;
  if (num >= 1e9) return (num / 1e9).toFixed(1).replace('.', ',') + ' млрд';
  if (num >= 1e6) return (num / 1e6).toFixed(1).replace('.', ',') + ' млн';
  if (num >= 1e3) return (num / 1e3).toFixed(1).replace('.', ',') + ' тыс.';
  return fmtNum(num);
}
function fmtSize(bytes) {
  let num = Number(bytes) || 0;
  if (num <= 0) return '0 Б';
  const units = ['Б', 'КБ', 'МБ', 'ГБ', 'ТБ'];
  let i = 0;
  while (num >= 1024 && i < units.length - 1) { num /= 1024; i += 1; }
  if (i === 0) return `${Math.round(num)} ${units[i]}`;
  return num.toFixed(1).replace('.', ',') + ' ' + units[i];
}
function fmtDate(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  try { return d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'short', year: 'numeric' }); } catch (_) { return d.toISOString().slice(0, 10); }
}
function timeAgo(ts) {
  if (!ts) return 'ещё не запускался';
  const diff = Date.now() / 1000 - Number(ts);
  if (diff < 60) return 'только что';
  if (diff < 3600) return `${Math.floor(diff / 60)} мин назад`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} ч назад`;
  if (diff < 86400 * 7) return `${Math.floor(diff / 86400)} дн назад`;
  return fmtDate(new Date(Number(ts) * 1000).toISOString());
}
function fmtPlayTime(sec) {
  const s = Number(sec) || 0;
  if (s < 60) return s > 0 ? `${s} сек` : '0 мин';
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return h > 0 ? `${h} ч ${m} мин` : `${m} мин`;
}
function loaderName(l) { return LOADER_NAMES[l] || l || 'Vanilla'; }
function sourceLabel(s) { return SOURCE_LABELS[s] || s || 'Каталог'; }
function profileName(inst) {
  if (S.settings && S.settings.auth_mode === 'microsoft' && S.auth && S.auth.account) return S.auth.account.name || 'Steve';
  return (inst && inst.profile_nickname) || S.settings.nickname || 'Steve';
}
function activeInstance() { return S.instances.find((i) => i.id === S.activeId) || null; }
function getInstance(id) { return S.instances.find((i) => i.id === id) || null; }
function versionTypeLabel(t) { return ({ release: 'стабильная', beta: 'бета', alpha: 'альфа' }[t] || 'стабильная'); }
function itemIcon(item, size = '') {
  const letter = esc(String((item && item.title) || '?').trim().charAt(0).toUpperCase() || '?');
  const img = item && item.icon_url ? `<img src="${esc(item.icon_url)}" alt="" loading="lazy" data-fb referrerpolicy="no-referrer">` : '';
  return `<div class="mod-icon${size ? ' ' + size : ''}"><span>${letter}</span>${img}</div>`;
}
function wireImages(root = document) {
  root.querySelectorAll('img[data-fb]').forEach((img) => {
    if (img.dataset.wired) return;
    img.dataset.wired = '1';
    img.addEventListener('error', () => { img.style.display = 'none'; });
  });
}
function debounce(fn, ms) {
  let t = null;
  return function (...args) { clearTimeout(t); t = setTimeout(() => fn.apply(this, args), ms); };
}

/* ---------- API ---------- */
async function callApi(name, ...args) {
  const api = window.pywebview && window.pywebview.api;
  if (!api || typeof api[name] !== 'function') throw new Error('Интерфейс ещё не готов — подождите секунду');
  const res = await api[name](...args);
  if (res && res.ok === false) throw new Error(res.error || 'Неизвестная ошибка');
  return res;
}
async function rawApi(name, ...args) {
  const api = window.pywebview && window.pywebview.api;
  if (!api || typeof api[name] !== 'function') throw new Error('Интерфейс ещё не готов');
  return api[name](...args);
}

/* ---------- уведомления ---------- */
function toast(message, type = 'info', ms = 4200) {
  if (type !== 'error' && S.settings && S.settings.notifications_enabled === false) return;
  const root = $('toastRoot');
  if (!root) return;
  const ic = type === 'success' ? 'check' : type === 'error' ? 'warning' : type === 'warn' ? 'warning' : 'info';
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.innerHTML = `${icon(ic)}<div>${esc(message)}</div>`;
  root.appendChild(el);
  while (root.children.length > 5) root.removeChild(root.firstElementChild);
  setTimeout(() => {
    el.classList.add('out');
    setTimeout(() => { if (el.parentNode) el.parentNode.removeChild(el); }, 240);
  }, Math.max(1500, ms));
}

/* ---------- модальные окна ---------- */
function openModal(html) {
  $('modalRoot').innerHTML = html;
}
function closeModal() {
  $('modalRoot').innerHTML = '';
  S.detail = null;
  S.updates = null;
}
function closeContextMenu() {
  const el = $('contextMenu');
  if (!el) return;
  el.classList.add('hidden');
  el.innerHTML = '';
}
function openContextMenu(x, y, items) {
  let el = $('contextMenu');
  if (!el) {
    el = document.createElement('div');
    el.id = 'contextMenu';
    el.className = 'context-menu hidden';
    el.setAttribute('role', 'menu');
    document.body.appendChild(el);
  }
  const list = (items || []).filter(Boolean);
  if (!list.length) return;
  el.innerHTML = list.map((it, i) => it.sep
    ? '<div class="ctx-sep" role="separator"></div>'
    : `<button type="button" class="ctx-item${it.danger ? ' danger' : ''}" role="menuitem" data-ctx-i="${i}"${it.disabled ? ' disabled' : ''}>${it.icon ? icon(it.icon) : ''}<span>${esc(it.label)}</span></button>`).join('');
  el.classList.remove('hidden');
  el.style.left = '0px';
  el.style.top = '0px';
  const r = el.getBoundingClientRect();
  const left = Math.max(6, Math.min(x, window.innerWidth - r.width - 8));
  const top = Math.max(6, Math.min(y, window.innerHeight - r.height - 8));
  el.style.left = `${left}px`;
  el.style.top = `${top}px`;
  el.querySelectorAll('[data-ctx-i]').forEach((btn) => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    const it = list[Number(btn.dataset.ctxI)];
    closeContextMenu();
    if (it && typeof it.onClick === 'function') it.onClick();
  }));
}
async function syncWindowState() {
  try {
    const r = await callApi('window_state');
    const max = !!(r && r.maximized);
    document.documentElement.classList.toggle('window-maximized', max);
    const btn = $('btnWinMax');
    if (btn) {
      btn.innerHTML = icon(max ? 'win-restore' : 'win-max');
      btn.title = max ? 'Восстановить' : 'Развернуть';
      btn.setAttribute('aria-label', btn.title);
    }
  } catch (_) { /* без pywebview — предпросмотр в браузере */ }
}
function bindWindowControls() {
  const min = $('btnWinMin');
  const max = $('btnWinMax');
  const close = $('btnWinClose');
  const drag = $('windowDrag');
  if (min) min.addEventListener('click', () => { callApi('minimize_window').catch(() => {}); });
  if (close) close.addEventListener('click', () => { callApi('close_window').catch(() => {}); });
  if (max) max.addEventListener('click', async () => {
    try { await callApi('toggle_maximize'); } catch (_) { /* ignore */ }
    syncWindowState();
  });
  if (drag) {
    drag.addEventListener('mousedown', (e) => {
      if (document.documentElement.classList.contains('window-maximized')) e.stopPropagation();
    });
    drag.addEventListener('dblclick', () => { if (max) max.click(); });
  }
  let resizeTimer = null;
  window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(syncWindowState, 180);
  });
  syncWindowState();
}
function confirmAction(opts) {
  const { title, message, confirmLabel = 'Подтвердить', cancelLabel = 'Отмена', danger = false, onConfirm } = opts;
  closeModal();
  openModal(`<div class="overlay" data-overlay="1"><div class="modal" role="dialog" aria-modal="true" style="width:min(480px,94vw)">
    <div class="modal-head"><div><h3>${esc(title)}</h3></div><button type="button" class="modal-close" data-close-modal>${icon('close')}</button></div>
    <div class="modal-body"><p class="confirm-text">${message}</p></div>
    <div class="modal-foot"><button type="button" class="btn btn-secondary" data-close-modal>${esc(cancelLabel)}</button><button type="button" class="btn ${danger ? 'btn-danger' : 'btn-primary'}" id="confirmOk">${esc(confirmLabel)}</button></div>
  </div></div>`);
  const ok = $('confirmOk');
  ok.addEventListener('click', async () => {
    if (ok.disabled) return;
    const old = ok.textContent;
    ok.disabled = true;
    ok.textContent = 'Выполняется…';
    try {
      await onConfirm();
      closeModal();
    } catch (e) {
      toast(e.message || String(e), 'error', 6000);
      ok.disabled = false;
      ok.textContent = old;
    }
  });
}

/* ---------- безопасный HTML для описаний ---------- */
function sanitizeHtml(raw) {
  const allowed = new Set(['P', 'BR', 'STRONG', 'B', 'EM', 'I', 'U', 'S', 'DEL', 'CODE', 'PRE', 'BLOCKQUOTE', 'UL', 'OL', 'LI', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'A', 'IMG', 'HR', 'SPAN', 'DIV', 'TABLE', 'THEAD', 'TBODY', 'TR', 'TD', 'TH', 'FIGURE', 'FIGCAPTION']);
  const drop = new Set(['SCRIPT', 'STYLE', 'IFRAME', 'OBJECT', 'EMBED', 'FORM', 'INPUT', 'BUTTON', 'TEXTAREA', 'SELECT', 'SVG', 'MATH', 'LINK', 'META', 'BASE', 'NOSCRIPT', 'TEMPLATE', 'VIDEO', 'AUDIO', 'SOURCE', 'CANVAS']);
  const doc = new DOMParser().parseFromString('<!doctype html><html><body><div id="__safe_root"></div></body></html>', 'text/html');
  const root = doc.getElementById('__safe_root');
  root.innerHTML = String(raw || '');
  const walk = (node) => {
    const children = Array.from(node.childNodes);
    for (const ch of children) {
      if (ch.nodeType === 3) continue;
      if (ch.nodeType !== 1) { ch.remove(); continue; }
      const tag = ch.tagName;
      if (drop.has(tag)) { ch.remove(); continue; }
      if (!allowed.has(tag)) {
        const frag = doc.createDocumentFragment();
        while (ch.firstChild) frag.appendChild(ch.firstChild);
        ch.replaceWith(frag);
        walk(frag);
        continue;
      }
      for (const attr of Array.from(ch.attributes)) {
        const name = attr.name.toLowerCase();
        const val = attr.value.trim();
        let keep = false;
        if (tag === 'A' && name === 'href') keep = /^https?:\/\//i.test(val);
        else if (tag === 'IMG' && name === 'src') keep = /^https?:\/\//i.test(val);
        else if (name === 'alt' || name === 'title') keep = true;
        else if (['width', 'height', 'colspan', 'rowspan'].includes(name)) keep = /^\d{1,4}%?$/.test(val);
        if (!keep) ch.removeAttribute(attr.name);
      }
      if (tag === 'A') { ch.setAttribute('target', '_blank'); ch.setAttribute('rel', 'noopener noreferrer'); }
      if (tag === 'IMG') { ch.setAttribute('loading', 'lazy'); ch.setAttribute('referrerpolicy', 'no-referrer'); }
      walk(ch);
    }
  };
  walk(root);
  return root.innerHTML;
}

/* ---------- фоновые задачи ---------- */
function renderTaskDock() {
  const dock = $('taskDock');
  const list = $('taskList');
  if (!dock || !list) return;
  const watches = Array.from(S.watches.values())
    .filter((w) => w && w.task)
    .sort((a, b) => Number(a.task.created_at || 0) - Number(b.task.created_at || 0));
  if (!watches.length) {
    S.taskDockCollapsed = false;
    dock.classList.add('hidden');
    dock.classList.remove('collapsed');
    list.innerHTML = '';
    const emptyToggle = $('taskDockToggle');
    if (emptyToggle) { emptyToggle.title = 'Свернуть задачи'; emptyToggle.setAttribute('aria-label', 'Свернуть задачи'); emptyToggle.setAttribute('aria-expanded', 'true'); }
    return;
  }
  dock.classList.remove('hidden');
  const collapsed = !!S.taskDockCollapsed;
  dock.classList.toggle('collapsed', collapsed);
  const toggleBtn = $('taskDockToggle');
  if (toggleBtn) {
    const toggleTitle = collapsed ? 'Развернуть задачи' : 'Свернуть задачи';
    toggleBtn.title = toggleTitle;
    toggleBtn.setAttribute('aria-label', toggleTitle);
    toggleBtn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
  }
  const count = $('taskCount');
  if (count) {
    count.textContent = watches.length > 1 ? String(watches.length) : '';
    count.style.display = watches.length > 1 ? '' : 'none';
  }
  const queued = watches.filter(({ task }) => task.status === 'queued');
  const running = watches.filter(({ task }) => task.status !== 'queued');
  const maxQueuedVisible = 4;
  const shown = [...running, ...queued.slice(0, maxQueuedVisible)];
  const hiddenQueued = Math.max(0, queued.length - maxQueuedVisible);
  const modWord = (n) => {
    const a = Math.abs(n) % 100;
    const b = a % 10;
    if (a > 10 && a < 20) return 'модов';
    if (b === 1) return 'мод';
    if (b >= 2 && b <= 4) return 'мода';
    return 'модов';
  };
  const rowsHtml = shown.map(({ task: t }) => {
    const active = t.status === 'queued' || t.status === 'running';
    const indeterminate = t.progress == null && active;
    const width = t.progress == null ? '35%' : `${Math.round(clampNum(Number(t.progress) * 100, 0, 100))}%`;
    const terminal = !active;
    let iconHtml;
    if (active) iconHtml = '<span class="spinner"></span>';
    else if (t.status === 'error') iconHtml = icon('warning');
    else iconHtml = icon('check');
    const cancelLabel = t.status === 'queued' ? 'Убрать' : (t.cancel_requested ? 'Отменяется…' : 'Отмена');
    const cancelDisabled = terminal || !!t.cancel_requested;
    return `<div class="task-row" data-task-id="${esc(t.id)}">
      <div class="task-head">${iconHtml}<strong title="${esc(t.title || 'Задача')}">${esc(t.title || 'Задача')}</strong><button type="button" class="btn btn-ghost btn-xs" data-task-cancel="${esc(t.id)}" ${cancelDisabled ? 'disabled' : ''}>${esc(cancelLabel)}</button></div>
      <div class="task-msg">${esc(t.message || (t.status === 'queued' ? 'В очереди…' : 'Выполняется…'))}</div>
      <div class="progress${indeterminate ? ' indeterminate' : ''}"><div style="width:${width}"></div></div>
    </div>`;
  }).join('');
  const moreHtml = hiddenQueued > 0 ? `<div class="task-more">Ещё ${hiddenQueued} ${modWord(hiddenQueued)} в очереди</div>` : '';
  list.innerHTML = rowsHtml + moreHtml;
}
function watchTask(task, opts = {}) {
  const id = task.id;
  S.watches.set(id, { task, opts });
  renderTaskDock();
  const tick = async () => {
    const w = S.watches.get(id);
    if (!w) return;
    try {
      const res = await rawApi('get_task', id);
      if (!res || res.ok === false) throw new Error((res && res.error) || 'Задача потеряна');
      const t = res.task;
      w.task = t;
      if (opts.onUpdate) { try { opts.onUpdate(t); } catch (e) { console.error(e); } }
      renderTaskDock();
      if (t.status === 'done') {
        S.watches.delete(id);
        renderTaskDock();
        try { if (opts.onDone) await opts.onDone(t); } catch (e) { toast(e.message || String(e), 'error', 6000); }
        return;
      }
      if (t.status === 'error' || t.status === 'cancelled') {
        S.watches.delete(id);
        renderTaskDock();
        if (t.status === 'error') {
          toast(t.error || 'Операция завершилась с ошибкой', 'error', 7000);
          if (opts.onError) { try { await opts.onError(t); } catch (_) { /* ignore */ } }
        } else {
          toast('Операция отменена', 'warn', 2800);
          if (opts.onCancel) { try { await opts.onCancel(t); } catch (_) { /* ignore */ } }
        }
        return;
      }
    } catch (e) {
      S.watches.delete(id);
      renderTaskDock();
      toast(e.message || String(e), 'error', 7000);
      if (opts.onError) { try { await opts.onError({ error: e.message || String(e) }); } catch (_) { /* ignore */ } }
      return;
    }
    setTimeout(tick, 350);
  };
  setTimeout(tick, 150);
}

/* ---------- состояние и опрос ---------- */
async function refreshState(opts = {}) {
  try {
    const res = await callApi('get_state');
    applyState(res, opts);
    return res;
  } catch (e) {
    if (opts.silent !== true) console.error(e);
    return null;
  }
}
function applyState(res, opts = {}) {
  if (!res) return;
  const notify = opts.notify !== false;
  const oldRunning = S.running || {};
  const oldActive = S.activeId;
  const oldInstancesJson = JSON.stringify(S.instances);
  const oldRunningJson = JSON.stringify(oldRunning);
  const oldSettingsJson = JSON.stringify(S.settings || {});
  const newInstances = res.instances || [];
  const newRunning = res.running || {};

  if (notify) {
    for (const iid of Object.keys(oldRunning)) {
      if (newRunning[iid]) continue;
      const inst = newInstances.find((i) => i.id === iid);
      const ex = inst && inst.last_exit;
      if (ex && S.prevExit[iid] !== ex.at) {
        if (Number(ex.code) === 0) toast(`Minecraft завершён · «${inst.name}»`, 'success', 3400);
        else toast(`Игра завершилась с кодом ${ex.code}. Откройте «Лог игры», чтобы узнать причину.`, 'error', 8000);
      }
    }
  }

  S.instances = newInstances;
  S.activeId = res.active_instance_id || '';
  S.running = newRunning;
  if (!Object.keys(newRunning).length && S.launcherMinimizedForGame) {
    S.launcherMinimizedForGame = false;
    callApi('restore_window').catch(() => {});
  }
  if (res.settings) S.settings = res.settings;
  if (res.auth) S.auth = res.auth;
  S.prevExit = {};
  for (const i of newInstances) if (i.last_exit) S.prevExit[i.id] = i.last_exit.at;

  const instancesChanged = oldInstancesJson !== JSON.stringify(newInstances);
  const runningChanged = oldRunningJson !== JSON.stringify(newRunning);
  const activeChanged = oldActive !== S.activeId;
  const settingsChanged = oldSettingsJson !== JSON.stringify(S.settings || {});

  if (settingsChanged) {
    const newTheme = normalizeTheme((S.settings && S.settings.theme) || S.theme || 'cream');
    if (newTheme !== S.theme) applyTheme(newTheme);
    if (S.page === 'settings' && typeof renderSettings === 'function') {
      const ae = document.activeElement;
      const editing = ae && ae.closest && ae.closest('#page-settings') && ae.matches('input, select, textarea');
      if (!editing) renderSettings();
    }
  }

  renderSidebar();
  updateTopbar();

  if (S.page === 'home') {
    if (instancesChanged || activeChanged || settingsChanged) renderHome(); else updateHomeRuntime();
  } else if (S.page === 'instances') {
    if (instancesChanged || runningChanged || activeChanged) renderInstances();
  } else if (S.page === 'catalog') {
    if (activeChanged) enterCatalog();
  } else if (S.page === 'servers' && typeof refreshServersOverview === 'function' && !S.servers.busy) {
    refreshServersOverview({ silent: true });
  }
}
async function refreshFromOtherWindows() {
  if (!S.booted || document.hidden) return;
  await refreshState({ notify: false });
  try {
    if (S.page === 'instances' && S.instanceView && typeof loadInstanceView === 'function') {
      await loadInstanceView(true, S.instanceView.tab);
    } else if (S.page === 'catalog' && typeof ensureInstalledKeys === 'function') {
      await ensureInstalledKeys(true);
      if (typeof renderCatalogResults === 'function') renderCatalogResults();
    } else if (S.page === 'servers' && typeof svLoadList === 'function') {
      await svLoadList();
    } else if (S.page === 'skins' && typeof loadSkinsState === 'function' && !S.skins.loading) {
      await loadSkinsState(false);
    } else if (S.page === 'settings' && typeof renderSettings === 'function') {
      const ae = document.activeElement;
      const editing = ae && ae.closest && ae.closest('#page-settings') && ae.matches('input, select, textarea');
      if (!editing) renderSettings();
    }
  } catch (_) { /* не мешаем работе окна */ }
}
async function pollState() {
  if (S.stateBusy) return;
  S.stateBusy = true;
  try {
    const res = await rawApi('get_state');
    if (res && res.ok !== false) applyState(res, { notify: true });
  } catch (_) { /* тихо игнорируем временные сбои */ }
  finally { S.stateBusy = false; }
}

/* ---------- боковая панель и верхняя строка ---------- */
function renderSidebar() {
  const msAccount = S.settings.auth_mode === 'microsoft' && S.auth && S.auth.account ? S.auth.account : null;
  const nick = msAccount ? (msAccount.name || 'Steve') : (S.settings.nickname || 'Steve');
  $('profileName').textContent = nick;
  $('profileAvatar').textContent = nick.charAt(0).toUpperCase();
  const mode = $('profileMode');
  if (mode) mode.textContent = msAccount ? 'лицензия Microsoft' : 'офлайн-профиль';
  $('navInstancesCount').textContent = String(S.instances.length);
  const app = S.app || {};
  const footSize = $('footSize');
  if (app.frozen && app.exe_size_mb) footSize.textContent = `EXE ${String(app.exe_size_mb).replace('.', ',')} МБ`;
  else footSize.textContent = 'исходники';
  footSize.title = app.data_dir ? `Данные: ${app.data_dir}` : '';
}
function updateTopbar() {
  $('crumbPage').textContent = PAGE_TITLES[S.page] || 'Мини-Лаунчер';
  const inst = activeInstance();
  const ctx = $('topContext');
  if (ctx) {
    ctx.textContent = inst
      ? `${inst.name} · ${inst.mc_version} · ${loaderName(inst.loader)}`
      : 'инстанс не выбран';
    ctx.title = inst ? `${inst.name} · ${inst.game_dir || ''}` : 'Создайте инстанс, чтобы начать';
  }
  $('btnTopFolder').disabled = !inst;
}

/* ---------- навигация и инстансы ---------- */
function navigate(page) {
  if (!PAGE_TITLES[page]) page = 'home';
  if (page === 'content') page = 'instances';
  if (typeof stopSupportPolling === 'function') stopSupportPolling();
  if ($('modalRoot').innerHTML.trim()) closeModal();
  S.page = page;
  document.querySelectorAll('.page').forEach((p) => p.classList.toggle('active', p.id === `page-${page}`));
  document.querySelectorAll('#mainNav .nav-btn').forEach((b) => b.classList.toggle('active', b.dataset.page === page));
  updateTopbar();
  const scroller = $('pages');
  if (scroller) scroller.scrollTop = 0;
  if (page === 'home') renderHome();
  else if (page === 'catalog') enterCatalog();
  else if (page === 'content') enterContent();
  else if (page === 'instances') renderInstances();
  else if (page === 'skins') enterSkins();
  else if (page === 'servers') enterServers();
  else if (page === 'support' && typeof enterSupport === 'function') enterSupport();
  else if (page === 'settings') renderSettings();
}
async function activateInstance(id, opts = {}) {
  const goHome = opts.goHome !== false;
  if (!id) return;
  if ($('modalRoot').innerHTML.trim()) closeModal();
  if (S.activeId !== id) {
    try { await callApi('set_active_instance', id); }
    catch (e) { toast(e.message || String(e), 'error'); return; }
    S.activeId = id;
    S.instances.forEach((i) => { i.active = i.id === id; });
    S.installedLoadedFor = null;
    S.installedByKey = new Map();
    S.content.data = null;
    S.content.tab = 'mods';
    S.catalog.seq += 1;
  }
  renderSidebar();
  updateTopbar();
  if (goHome) navigate('home');
  else if (S.page === 'home') renderHome();
  else if (S.page === 'instances') renderInstances();
}
function selectInstance(id) { return activateInstance(id, { goHome: true }); }

/* ---------- папки и ссылки ---------- */
async function openFolder(subpath = '') {
  const inst = activeInstance();
  if (!inst) { toast('Сначала создайте инстанс', 'warn'); return; }
  try { await callApi('open_folder', inst.id, subpath || ''); }
  catch (e) { toast(e.message || String(e), 'error', 5000); }
}
async function closeFolders() {
  const inst = activeInstance();
  if (!inst) { toast('Сначала создайте инстанс', 'warn'); return; }
  try {
    const res = await callApi('close_folders', inst.id);
    toast(res.message || 'Готово', 'info', 2800);
  } catch (e) { toast(e.message || String(e), 'error', 5000); }
}
async function openUrl(url) {
  try { await callApi('open_url', url); }
  catch (e) { toast(e.message || String(e), 'error', 5000); }
}

/* ---------- глобальные обработчики ---------- */
function globalNavClick(e) {
  const go = e.target.closest('[data-goto]');
  if (go) { e.preventDefault(); navigate(go.dataset.goto); return; }
  const oc = e.target.closest('[data-open-catalog]');
  if (oc) {
    const t = oc.dataset.openCatalog;
    S.catalog.type = ['mod', 'resourcepack', 'shader'].includes(t) ? t : (KIND_TO_TYPE[t] || 'mod');
    S.catalog.source = 'modrinth';
    navigate('catalog');
    return;
  }
  const of = e.target.closest('[data-open-folder]');
  if (of) { openFolder(of.dataset.openFolder); return; }
  const ni = e.target.closest('[data-new-instance]');
  if (ni) { openInstanceModal(null); }
}
function bindEvents() {
  $('mainNav').addEventListener('click', (e) => {
    const btn = e.target.closest('.nav-btn');
    if (!btn || !btn.dataset.page) return;
    if (btn.dataset.page === 'instances') S.instanceView = null;
    navigate(btn.dataset.page);
  });
  $('profileCard').addEventListener('click', () => openNicknameModal());
  $('btnTopFolder').addEventListener('click', () => openFolder(''));
  bindWindowControls();
  document.addEventListener('click', (e) => { if (!e.target.closest('#contextMenu')) closeContextMenu(); });
  document.addEventListener('contextmenu', (e) => {
    if (e.target.closest('input, textarea, [contenteditable="true"]')) return;
    if (e.target.closest('#contextMenu')) { e.preventDefault(); return; }
    if (e.defaultPrevented) return;
    closeContextMenu();
    e.preventDefault();
  });
  window.addEventListener('resize', closeContextMenu);
  window.addEventListener('blur', closeContextMenu);
  document.addEventListener('scroll', closeContextMenu, true);
  window.addEventListener('focus', () => { refreshFromOtherWindows(); });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshFromOtherWindows(); });

  $('modalRoot').addEventListener('click', (e) => {
    if (e.target.matches('[data-overlay]')) { closeModal(); return; }
    if (e.target.closest('[data-close-modal]')) closeModal();
  });
  const taskDockToggle = $('taskDockToggle');
  if (taskDockToggle) {
    taskDockToggle.addEventListener('click', () => {
      S.taskDockCollapsed = !S.taskDockCollapsed;
      renderTaskDock();
    });
  }
  const taskList = $('taskList');
  if (taskList) {
    taskList.addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-task-cancel]');
      if (!btn || btn.disabled) return;
      const id = btn.dataset.taskCancel;
      const w = S.watches.get(id);
      if (!w) return;
      btn.disabled = true;
      try {
        await callApi('cancel_task', id);
        w.task.cancel_requested = true;
        if (w.task.status === 'queued') { w.task.status = 'cancelled'; w.task.message = 'Отменено'; }
        renderTaskDock();
      } catch (err) { btn.disabled = false; toast(err.message || String(err), 'error'); }
    });
  }

  document.addEventListener('click', globalNavClick);
  document.addEventListener('click', (e) => {
    const a = e.target.closest('a[href]');
    if (!a) return;
    const href = a.getAttribute('href') || '';
    if (/^https?:\/\//i.test(href)) {
      e.preventDefault();
      e.stopPropagation();
      openUrl(href);
    }
  }, true);
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    const ctx = $('contextMenu');
    if (ctx && !ctx.classList.contains('hidden')) { closeContextMenu(); return; }
    const lb = $('lightboxRoot');
    if (lb && lb.innerHTML.trim()) { lb.innerHTML = ''; return; }
    if ($('modalRoot').innerHTML.trim()) closeModal();
  });

  bindHomeEvents();
  bindCatalogEvents();
  bindContentEvents();
  bindInstancesEvents();
  bindSettingsEvents();
  if (typeof bindSupportEvents === 'function') bindSupportEvents();
  if (typeof bindDonateEvents === 'function') bindDonateEvents();
  if (typeof bindUpdateEvents === 'function') bindUpdateEvents();
  bindSkinsEvents();
  bindServersEvents();
}

/* ---------- запуск ---------- */
async function init() {
  if (S.booted) return;
  S.booted = true;
  try {
    const b = await callApi('get_bootstrap');
    S.app = b.app || {};
    S.settings = b.settings || {};
    S.auth = b.auth || { configured: false, account: null, pending: null };
    applyTheme(S.settings.theme || 'cream');
    S.instances = b.instances || [];
    S.activeId = b.active_instance_id || '';
    S.javas = b.javas || [];
    S.system = b.system || {};
    S.accents = b.accents || ['#9be564', '#6ee7d8', '#8fb8ff', '#f6b45c', '#f58ea8', '#c39bff'];
    S.running = b.running || {};
    S.catalogInfo = b.catalog || { using_proxy: true };
    S.prevExit = {};
    for (const i of S.instances) if (i.last_exit) S.prevExit[i.id] = i.last_exit.at;
    bindEvents();
    renderSidebar();
    updateTopbar();
    navigate(S.activeId ? 'home' : 'home');
    clearInterval(S.pollTimer);
    S.pollTimer = setInterval(pollState, 2500);
    setTimeout(() => { if (typeof checkAppUpdate === 'function') checkAppUpdate(false, true); }, 1500);
  } catch (e) {
    S.booted = false;
    console.error(e);
    const box = document.createElement('div');
    box.style.cssText = 'position:fixed;inset:0;z-index:999;display:grid;place-items:center;background:#090d12;color:#eef4ef;padding:30px;text-align:center;font:14px Segoe UI,sans-serif';
    box.innerHTML = `<div><img src="assets/icon.png" style="width:72px;height:72px;border-radius:18px;margin-bottom:14px"><h2 style="margin:0 0 8px">Не удалось запустить интерфейс</h2><p style="color:#8b98a5;max-width:480px;margin:0 auto 14px">${esc(e.message || String(e))}</p><button onclick="location.reload()" style="padding:9px 16px;border-radius:10px;background:#9be564;color:#0d1b0a;font-weight:700;cursor:pointer">Повторить</button></div>`;
    document.body.appendChild(box);
  }
}
window.addEventListener('pywebviewready', init);
window.addEventListener('DOMContentLoaded', () => {
  setTimeout(() => { if (!S.booted && window.pywebview && window.pywebview.api) init(); }, 180);
});
