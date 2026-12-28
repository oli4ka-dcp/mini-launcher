/* Мини-Лаунчер — каталог Modrinth и CurseForge, установка и совместимость */
'use strict';

function setInstalledFromContent(data) {
  S.installedByKey = new Map();
  if (!data) { S.installedLoadedFor = null; return; }
  const groups = data.groups || {};
  for (const kind of ['mods', 'resourcepacks', 'shaderpacks']) {
    for (const it of (groups[kind] || [])) {
      if (it.registered && it.source && it.source !== 'manual' && it.project_id) {
        S.installedByKey.set(`${it.source}:${String(it.project_id)}`, it);
      }
    }
  }
  S.installedLoadedFor = data.instance_id || S.activeId;
}
function isInstalled(item) {
  return !!item && S.installedByKey.has(`${item.source}:${String(item.id)}`);
}
async function ensureInstalledKeys(force = false) {
  const inst = activeInstance();
  if (!inst) { S.installedByKey = new Map(); S.installedLoadedFor = null; return; }
  if (!force && S.installedLoadedFor === inst.id) return;
  const res = await callApi('get_content', inst.id);
  if (S.activeId !== inst.id) return;
  setInstalledFromContent(res);
}
function canInstallItem(item) {
  const inst = activeInstance();
  if (!inst) return { ok: false, reason: 'Нет активного инстанса' };
  if (item.project_type === 'mod' && inst.loader === 'vanilla') {
    return { ok: false, reason: 'Нужен инстанс с Fabric, Forge, NeoForge или Quilt' };
  }
  if (item.project_type === 'shader' && inst.loader === 'vanilla') {
    return { ok: false, reason: 'Шейдерам нужен Iris: выберите Fabric или NeoForge-инстанс' };
  }
  return { ok: true };
}

function renderCatalogCategories() {
  const sel = $('catalogCategory');
  if (!sel) return;
  const C = S.catalog;
  const items = C.categories || [];
  const current = C.category || '';
  const active = items.find((it) => String(it.id) === String(current));
  sel.innerHTML = '<option value="">Все категории</option>' +
    items.map((it) => `<option value="${esc(it.id)}">${esc(it.label || it.name || it.id)}</option>`).join('');
  sel.value = active ? current : '';
  sel.disabled = !items.length;
  sel.title = active ? `Категория: ${active.label || active.name || active.id}` : 'Все категории';
}

async function loadCatalogCategories(force = false) {
  const C = S.catalog;
  const key = `${C.source}:${C.type}`;
  if (!force && C.categoriesKey === key && C.categories.length) { renderCatalogCategories(); return; }
  C.categoriesKey = key;
  C.categories = [];
  renderCatalogCategories();
  try {
    const res = await callApi('catalog_categories', C.source, C.type);
    if (`${S.catalog.source}:${S.catalog.type}` !== key) return;
    S.catalog.categories = res.items || [];
  } catch (e) {
    if (`${S.catalog.source}:${S.catalog.type}` !== key) return;
    S.catalog.categories = [];
    S.catalog.categoriesKey = '';
  }
  renderCatalogCategories();
}

function updateCatalogControlsUI() {
  const C = S.catalog;
  const inst = activeInstance();
  document.querySelectorAll('#sourceSwitch button').forEach((b) => b.classList.toggle('active', b.dataset.source === C.source));
  document.querySelectorAll('#catalogTypes .chip').forEach((b) => b.classList.toggle('active', b.dataset.type === C.type));
  renderCatalogCategories();
  const sort = $('catalogSort');
  if (sort) sort.value = C.sort;
  const only = $('catalogInstalledOnly');
  if (only) only.checked = !!C.installedOnly;
  const si = $('catalogSearch');
  if (si && document.activeElement !== si) si.value = C.query || '';
  const clear = $('catalogClear');
  if (clear && si) clear.classList.toggle('hidden', !si.value);
  if (si) si.placeholder = C.type === 'resourcepack' ? 'Найти ресурспак…' : C.type === 'shader' ? 'Найти шейдер…' : 'Найти мод…';

  const pick = $('catalogInstanceSelect');
  if (pick) {
    pick.innerHTML = S.instances.length
      ? S.instances.map((i) => `<option value="${esc(i.id)}">${esc(i.name)}</option>`).join('')
      : '<option value="">нет инстансов</option>';
    pick.value = inst ? inst.id : '';
    pick.disabled = !S.instances.length;
  }
  let sub = 'Создайте инстанс, чтобы подбирать совместимый контент';
  if (inst) {
    const src = C.source === 'curseforge'
      ? (S.catalogInfo && S.catalogInfo.using_proxy ? 'CurseForge · публичный API-прокси' : 'CurseForge · ваш API-ключ')
      : 'Modrinth';
    sub = `Minecraft ${inst.mc_version} · ${loaderName(inst.loader)} · ${src}`;
  }
  const subEl = $('catalogSub');
  if (subEl) subEl.textContent = sub;
}

function showCatalogNotices(notices) {
  const el = $('catalogNotice');
  if (!el) return;
  if (!notices || !notices.length) { el.className = 'notice hidden'; el.innerHTML = ''; return; }
  const prio = { info: 0, warn: 1, error: 2 };
  const type = notices.reduce((a, n) => (prio[n.type] > prio[a] ? n.type : a), 'info');
  el.className = `notice ${type}`;
  el.innerHTML = `${icon(type === 'warn' || type === 'error' ? 'warning' : 'info')}<div style="flex:1">${notices.map((n) => `<div style="margin:2px 0">${n.text}${n.retry ? ' <button type="button" class="notice-btn" data-cat-retry>Повторить</button>' : ''}</div>`).join('')}</div>`;
}

function renderCatalogSkeletons() {
  const sk = `<div class="mod-card sk-card"><div class="mod-top"><div class="skeleton sk-icon"></div><div style="flex:1"><div class="skeleton sk-line w80" style="margin-bottom:8px"></div><div class="skeleton sk-line w40"></div></div></div><div class="skeleton sk-line"></div><div class="skeleton sk-line w80"></div><div class="skeleton sk-line w60"></div><div class="mod-foot"><div class="skeleton sk-line w40" style="height:12px"></div><div class="skeleton" style="width:88px;height:28px;border-radius:8px"></div></div></div>`;
  $('catalogGrid').innerHTML = sk.repeat(6);
  $('catalogEmpty').classList.add('hidden');
  $('catalogMore').classList.add('hidden');
  $('catalogMeta').textContent = 'Загрузка каталога…';
  showCatalogNotices([]);
}

function catalogCardHtml(item) {
  const installed = isInstalled(item);
  const installing = S.installing.has(item.uid);
  const can = canInstallItem(item);
  const targetInst = activeInstance();
  const installTitle = can.reason || (targetInst ? `Установить в «${targetInst.name}»` : 'Установить');
  let btn;
  if (installing) {
    btn = `<button type="button" class="btn btn-secondary" disabled><span class="spinner" style="width:12px;height:12px"></span>Установка…</button>`;
  } else if (installed) {
    btn = `<button type="button" class="btn btn-installed" data-mod-action="content" title="Открыть содержимое инстанса">${icon('check')}Установлено</button>`;
  } else {
    btn = `<button type="button" class="btn btn-primary" data-mod-action="install" ${can.ok ? '' : 'disabled'} title="${esc(installTitle)}">${icon('download')}Установить</button>`;
  }
  const tags = (item.categories || []).slice(0, 2).map((c) => `<span class="tag">${esc(c)}</span>`).join('') || `<span class="tag">${esc(sourceLabel(item.source))}</span>`;
  const author = item.author || sourceLabel(item.source);
  return `<article class="mod-card" data-uid="${esc(item.uid)}" tabindex="0" role="button" aria-label="${esc(item.title)}">
    <div class="mod-top">${itemIcon(item)}<div class="mod-title"><h3>${esc(item.title)}</h3><span class="mod-author">${esc(author)} · ${esc(sourceLabel(item.source))}</span></div></div>
    <p class="mod-summary">${esc(item.summary || 'Без описания')}</p>
    <div class="mod-tags">${tags}</div>
    <div class="mod-foot"><span class="dl-count" title="${fmtNum(item.downloads)} скачиваний">${icon('download')}${fmtCompact(item.downloads)}</span>${btn}</div>
  </article>`;
}

function renderCatalogResults() {
  const C = S.catalog;
  const inst = activeInstance();
  if (!inst) return;
  if (C.loading && !C.items.length) return;

  const all = C.items || [];
  const shown = C.installedOnly ? all.filter(isInstalled) : all;
  const notices = [];
  if (C.error) {
    notices.push({ type: 'error', text: esc(C.error), retry: true });
  } else {
    if (C.type === 'mod' && inst.loader === 'vanilla') {
      notices.push({ type: 'warn', text: 'Моды требуют загрузчик. Выберите инстанс Fabric, Forge, NeoForge или Quilt — или создайте новый.' });
    } else if (C.type === 'shader' && inst.loader === 'vanilla') {
      notices.push({ type: 'warn', text: 'Шейдеры не работают в Vanilla: Iris доступен в Fabric/NeoForge-инстансах, установка будет недоступна.' });
    } else if (C.type === 'shader' && inst.loader === 'forge') {
      notices.push({ type: 'info', text: 'Для шейдеров на Forge нужен Oculus или OptiFine — установите его отдельно из каталога.' });
    }
    if (C.note) notices.push({ type: 'warn', text: esc(C.note) });
  }
  showCatalogNotices(notices);

  $('catalogMeta').textContent = all.length
    ? `Показано ${all.length} из ${fmtNum(C.total)}${C.installedOnly ? ` · установлено среди загруженных: ${shown.length}` : ''}`
    : '';

  const grid = $('catalogGrid');
  const empty = $('catalogEmpty');
  if (!shown.length) {
    grid.innerHTML = '';
    empty.classList.remove('hidden');
    if (C.error) {
      empty.innerHTML = `<div class="empty-ic" style="background:rgba(255,107,122,.1);color:#ff9ba5">${icon('warning')}</div>
        <h3>Не удалось загрузить каталог</h3>
        <p>${esc(C.error)}</p>
        ${C.source === 'curseforge' ? '<p>CurseForge работает через публичный API-прокси. Если он перегружен, повторите позже или укажите свой API-ключ в настройках.</p>' : ''}
        <div class="empty-actions"><button type="button" class="btn btn-primary btn-sm" data-cat-retry>${icon('refresh')}Повторить</button></div>`;
    } else if (C.installedOnly) {
      empty.innerHTML = `<div class="empty-ic">${icon('check')}</div><h3>Среди загруженных результатов установленных нет</h3>
        <p>Снимите фильтр «Только установленные» или нажмите «Показать ещё», чтобы загрузить больше проектов.</p>`;
    } else {
      empty.innerHTML = `<div class="empty-ic">${icon('search')}</div><h3>Ничего не найдено</h3>
        <p>${C.type === 'mod' && inst.loader === 'vanilla' ? 'В Vanilla-инстансе моды не ищутся. Выберите инстанс с загрузчиком или переключитесь на ресурспаки.' : 'Попробуйте изменить запрос, выбрать другой тип контента или источник.'}</p>
        <div class="empty-actions"><button type="button" class="btn btn-secondary btn-sm" data-catalog-reset>${icon('refresh')}Сбросить фильтры</button></div>`;
    }
  } else {
    empty.classList.add('hidden');
    grid.innerHTML = shown.map(catalogCardHtml).join('');
    wireImages(grid);
  }

  const more = $('catalogMore');
  more.classList.toggle('hidden', C.loading || !all.length || all.length >= C.total);
  more.disabled = !!C.loadingMore;
  more.textContent = C.loadingMore ? 'Загрузка…' : 'Показать ещё';
  if (!C.installedOnly) scheduleCatalogAutoLoad();
}

function catalogHasMore() {
  const C = S.catalog;
  return S.page === 'catalog' &&
    !C.loading && !C.loadingMore && !C.loadMoreFailed &&
    !!C.items && C.items.length > 0 && C.items.length < C.total;
}

function maybeLoadCatalogMore() {
  if (!catalogHasMore()) return;
  const scroller = $('pages');
  if (!scroller) return;
  const left = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight;
  if (left <= 320) loadCatalog(false);
}

function scheduleCatalogAutoLoad() {
  if (S.page !== 'catalog' || S.catalog.installedOnly) return;
  requestAnimationFrame(() => { maybeLoadCatalogMore(); });
}

async function loadCatalog(reset = true) {
  const C = S.catalog;
  const inst = activeInstance();
  if (!inst) { enterCatalog(); return; }
  if (!reset && (C.loading || C.loadingMore || C.loadMoreFailed)) return;
  if (reset) {
    C.offset = 0; C.items = []; C.total = 0; C.error = null; C.note = ''; C.loadMoreFailed = false;
    const scroller = $('pages');
    if (scroller && S.page === 'catalog' && scroller.scrollTop > 0) scroller.scrollTop = 0;
  } else {
    C.offset = C.items.length;
  }
  const seq = ++C.seq;
  C.loading = true;
  if (reset) { C.loadingMore = false; renderCatalogSkeletons(); }
  else { C.loadingMore = true; $('catalogMore').disabled = true; $('catalogMore').textContent = 'Загрузка…'; }
  updateCatalogControlsUI();
  try {
    const res = await callApi('catalog_search', inst.id, C.source, C.query, C.type, C.sort, C.offset, C.category || '');
    if (seq !== C.seq || S.activeId !== inst.id) return;
    C.items = reset ? (res.items || []) : C.items.concat(res.items || []);
    C.total = Number(res.total) || 0;
    C.note = res.note || '';
    C.offset = C.items.length;
    C.error = null;
    C.loading = false;
    C.loadingMore = false;
    C.loadMoreFailed = false;
    renderCatalogResults();
  } catch (e) {
    if (seq !== C.seq) return;
    C.loading = false;
    C.loadingMore = false;
    if (C.items.length) {
      C.error = null;
      C.loadMoreFailed = !reset;
      toast(e.message || String(e), 'error', 6500);
    } else {
      C.error = e.message || String(e);
      C.loadMoreFailed = false;
    }
    renderCatalogResults();
  }
}

async function enterCatalog() {
  const C = S.catalog;
  const inst = activeInstance();
  updateCatalogControlsUI();
  if (!inst) {
    C.seq += 1;
    C.loading = false; C.loadingMore = false; C.items = []; C.total = 0; C.error = null;
    $('catalogGrid').innerHTML = '';
    $('catalogMore').classList.add('hidden');
    $('catalogMeta').textContent = '';
    showCatalogNotices([]);
    const empty = $('catalogEmpty');
    empty.classList.remove('hidden');
    empty.innerHTML = `<div class="empty-ic">${icon('catalog')}</div><h3>Сначала создайте инстанс</h3>
      <p>Каталог подбирает версии модов, ресурспаков и шейдеров под активный инстанс: Minecraft, загрузчик и папки.</p>
      <div class="empty-actions"><button type="button" class="btn btn-primary" data-new-instance>${icon('plus')}Создать инстанс</button><button type="button" class="btn btn-secondary" data-goto="instances">К инстансам</button></div>`;
    return;
  }
  await ensureInstalledKeys(false).catch(() => {});
  if (S.page !== 'catalog' || S.activeId !== inst.id) return;
  loadCatalogCategories().catch(() => {});
  loadCatalog(true);
}

function resetCatalogFilters() {
  const C = S.catalog;
  C.query = ''; C.installedOnly = false; C.sort = 'popular'; C.category = '';
  const si = $('catalogSearch');
  if (si) si.value = '';
  updateCatalogControlsUI();
  loadCatalog(true);
}

function bindCatalogEvents() {
  const pick = $('catalogInstanceSelect');
  if (pick) pick.addEventListener('change', async (e) => {
    const id = e.target.value;
    if (!id || id === S.activeId) return;
    try {
      await activateInstance(id, { goHome: false });
      if (S.page === 'catalog') enterCatalog();
    } catch (err) { toast(err.message || String(err), 'error', 5500); updateCatalogControlsUI(); }
  });
  $('sourceSwitch').addEventListener('click', async (e) => {
    const b = e.target.closest('[data-source]');
    if (!b || b.dataset.source === S.catalog.source) return;
    S.catalog.source = b.dataset.source;
    S.catalog.category = '';
    S.catalog.categories = [];
    S.catalog.categoriesKey = '';
    updateCatalogControlsUI();
    loadCatalogCategories().catch(() => {});
    loadCatalog(true);
  });
  $('catalogTypes').addEventListener('click', (e) => {
    const b = e.target.closest('[data-type]');
    if (!b || b.dataset.type === S.catalog.type) return;
    S.catalog.type = b.dataset.type;
    S.catalog.category = '';
    S.catalog.categories = [];
    S.catalog.categoriesKey = '';
    updateCatalogControlsUI();
    loadCatalogCategories().catch(() => {});
    loadCatalog(true);
  });
  const catSel = $('catalogCategory');
  if (catSel) catSel.addEventListener('change', (e) => {
    const value = e.target.value || '';
    if (value === S.catalog.category) return;
    S.catalog.category = value;
    updateCatalogControlsUI();
    loadCatalog(true);
  });
  $('catalogSort').addEventListener('change', (e) => {
    S.catalog.sort = e.target.value;
    loadCatalog(true);
  });
  $('catalogInstalledOnly').addEventListener('change', (e) => {
    S.catalog.installedOnly = e.target.checked;
    renderCatalogResults();
  });

  const si = $('catalogSearch');
  const clear = $('catalogClear');
  const runSearch = () => {
    S.catalog.query = si.value.trim();
    clear.classList.toggle('hidden', !si.value);
    loadCatalog(true);
  };
  const debouncedSearch = debounce(runSearch, 450);
  si.addEventListener('input', () => {
    clear.classList.toggle('hidden', !si.value);
    debouncedSearch();
  });
  si.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); runSearch(); }
    if (e.key === 'Escape' && si.value) { e.stopPropagation(); si.value = ''; runSearch(); }
  });
  clear.addEventListener('click', () => {
    si.value = '';
    clear.classList.add('hidden');
    runSearch();
    si.focus();
  });

  $('catalogMore').addEventListener('click', () => {
    S.catalog.loadMoreFailed = false;
    loadCatalog(false);
  });
  const scroller = $('pages');
  if (scroller) {
    scroller.addEventListener('scroll', () => {
      if (S.page === 'catalog') maybeLoadCatalogMore();
    }, { passive: true });
  }

  $('catalogGrid').addEventListener('click', (e) => {
    const card = e.target.closest('.mod-card[data-uid]');
    if (!card) return;
    const item = S.catalog.items.find((x) => x.uid === card.dataset.uid);
    if (!item) return;
    const action = e.target.closest('[data-mod-action]');
    if (action) {
      e.stopPropagation();
      if (action.dataset.modAction === 'install') installCatalogItem(item);
      else if (action.dataset.modAction === 'content') {
        if (S.activeId) openInstanceView(S.activeId, TYPE_TO_KIND[item.project_type] || 'mods');
      }
      return;
    }
    openDetail(item);
  });
  $('catalogGrid').addEventListener('contextmenu', (e) => {
    const card = e.target.closest('.mod-card[data-uid]');
    if (!card) return;
    const item = S.catalog.items.find((x) => x.uid === card.dataset.uid);
    if (!item) return;
    e.preventDefault();
    const menu = [{ label: 'Подробнее', icon: 'info', onClick: () => openDetail(item) }];
    if (isInstalled(item)) {
      menu.push({ label: 'Открыть в инстансе', icon: 'folder-open', onClick: () => { if (S.activeId) openInstanceView(S.activeId, TYPE_TO_KIND[item.project_type] || 'mods'); } });
    } else {
      menu.push({ label: 'Установить', icon: 'download', onClick: () => installCatalogItem(item) });
    }
    openContextMenu(e.clientX, e.clientY, menu);
  });
  $('catalogGrid').addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const card = e.target.closest('.mod-card[data-uid]');
    if (!card || e.target.closest('[data-mod-action]')) return;
    e.preventDefault();
    const item = S.catalog.items.find((x) => x.uid === card.dataset.uid);
    if (item) openDetail(item);
  });

  $('catalogNotice').addEventListener('click', (e) => {
    if (e.target.closest('[data-cat-retry]')) loadCatalog(true);
  });
  $('catalogEmpty').addEventListener('click', (e) => {
    if (e.target.closest('[data-cat-retry]')) loadCatalog(true);
    else if (e.target.closest('[data-catalog-reset]')) resetCatalogFilters();
  });
}
