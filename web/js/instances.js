/* Мини-Лаунчер — список инстансов и модальное окно создания/редактирования */
'use strict';

const LOADER_ACCENTS = { vanilla: '#6ee7d8', fabric: '#9be564', forge: '#f6b45c', neoforge: '#8fb8ff', quilt: '#c39bff' };
const AVATAR_PRESETS = [
  ['cat', 'Кот'], ['fox', 'Белка'], ['panda', 'Лапка'], ['frog', 'Рыбка'],
  ['robot', 'Робот'], ['ghost', 'Призрак'], ['rocket', 'Ракета'], ['star', 'Звезда'],
  ['moon', 'Луна'], ['sun', 'Солнце'], ['cloud', 'Облако'], ['leaf', 'Лист'],
  ['flame', 'Огонь'], ['gem', 'Кристалл'], ['crown', 'Корона'], ['gamepad', 'Геймпад'],
  ['sword', 'Меч'], ['pickaxe', 'Кирка'], ['potion', 'Зелье'], ['chest', 'Сундук'],
  ['planet', 'Планета'], ['donut', 'Пончик'], ['coffee', 'Кофе'], ['block', 'Кубик'],
].map(([id, title]) => ({ path: `assets/avatars/${id}.svg`, title }));
let modpackView = null;
let modpackListState = { query: '', items: [], scrollTop: 0, loaded: false };

function instCardHtml(inst) {
  const counts = inst.counts || { mods: 0, resourcepacks: 0, shaderpacks: 0 };
  const total = (counts.mods || 0) + (counts.resourcepacks || 0) + (counts.shaderpacks || 0);
  const running = !!S.running[inst.id];
  const launching = S.launching.has(inst.id);
  const active = inst.id === S.activeId;
  const ac = inst.accent || '#9be564';
  let btn;
  if (running) btn = `<button type="button" class="btn btn-secondary" data-action="stop">${icon('stop')}<span>Остановить</span></button>`;
  else if (launching) btn = `<button type="button" class="btn btn-primary" data-action="play" disabled><span class="spinner" style="width:12px;height:12px;border-color:rgba(13,27,10,.25);border-top-color:#0d1b0a"></span><span>Запуск…</span></button>`;
  else btn = `<button type="button" class="btn btn-primary" data-action="play">${icon('play')}<span>${inst.installed ? 'Играть' : 'Скачать'}</span></button>`;
  return `<article class="inst-card ${active ? 'active' : ''}" data-inst="${esc(inst.id)}" style="--inst-accent:${esc(ac)}" tabindex="0">
    <div class="inst-top">
      <div class="inst-ic has-avatar">${instanceAvatarHtml(inst)}</div>
      <div class="inst-name">
        <h3 title="${esc(inst.name)}">${esc(inst.name)}</h3>
        <div class="badges">
          <span class="badge accent">${esc(inst.mc_version)}</span>
          <span class="badge ${LOADER_BADGE[inst.loader] || 'line'}">${esc(loaderName(inst.loader))}${inst.loader !== 'vanilla' && inst.loader_version ? ' ' + esc(inst.loader_version) : ''}</span>
          ${active ? '<span class="badge cyan">активный</span>' : ''}
          ${inst.installed ? '' : '<span class="badge amber">не скачан</span>'}
        </div>
      </div>
      ${running ? `<span class="inst-running"><i class="pulse-dot"></i>в игре</span>` : ''}
    </div>
    <div class="inst-stats">
      <div class="inst-stat"><b>${total}</b><small>контента</small></div>
      <div class="inst-stat"><b title="${fmtNum(inst.size_bytes)} байт">${fmtSize(inst.size_bytes)}</b><small>размер</small></div>
      <div class="inst-stat"><b>${fmtPlayTime(inst.play_time_seconds)}</b><small>наиграно</small></div>
    </div>
    <div class="inst-meta">
      <span>${icon('clock')}${inst.last_played ? 'последний запуск ' + esc(timeAgo(inst.last_played)) : 'ещё не запускался'}</span>
      <span>${icon('user')}${esc(profileName(inst))} · офлайн-профиль</span>
      <span title="${esc(inst.game_dir)}">${icon('folder')}<span style="overflow:hidden;text-overflow:ellipsis">${esc(inst.game_dir)}</span></span>
    </div>
    <div class="inst-actions">
      ${btn}
      <button type="button" class="btn btn-secondary btn-sm" data-action="open">${icon('chevron-right')}<span>Открыть</span></button>
      <button type="button" class="icon-btn" data-action="edit" title="Изменить настройки инстанса">${icon('edit')}</button>
      <button type="button" class="icon-btn" data-action="duplicate" title="Создать копию инстанса">${icon('layers')}</button>
      <button type="button" class="icon-btn" data-action="delete" title="Удалить инстанс">${icon('trash')}</button>
    </div>
  </article>`;
}

function ivCategoryFilter(items) {
  const cats = Array.from(new Set(items.flatMap((it) => Array.isArray(it.categories) ? it.categories : []))).sort((a, b) => contentCategoryLabel(a).localeCompare(contentCategoryLabel(b), 'ru'));
  let current = S.content.category || 'all';
  if (current !== 'all' && current !== '__none__' && !cats.includes(current)) { current = 'all'; S.content.category = 'all'; }
  return { cats, current };
}
function ivVisibleItems(items) {
  const { current } = ivCategoryFilter(items);
  let out = items.slice();
  if (current === '__none__') out = out.filter((it) => !(Array.isArray(it.categories) && it.categories.length));
  else if (current !== 'all') out = out.filter((it) => Array.isArray(it.categories) && it.categories.includes(current));
  const sort = S.content.sort || 'name';
  const dir = S.content.sortDir === 'desc' ? -1 : 1;
  const catOf = (it) => (Array.isArray(it.categories) && it.categories.length) ? contentCategoryLabel(it.categories[0]) : 'Без категории';
  const nameOf = (it) => String(it.title || it.filename || '');
  out.sort((a, b) => {
    const nameCmp = nameOf(a).localeCompare(nameOf(b), 'ru');
    let cmp;
    if (sort === 'category') cmp = catOf(a).localeCompare(catOf(b), 'ru') || nameCmp;
    else if (sort === 'size') cmp = (Number(a.size || 0) - Number(b.size || 0)) || nameCmp;
    else if (sort === 'installed') cmp = (Number(a.installed_at || 0) - Number(b.installed_at || 0)) || nameCmp;
    else if (sort === 'enabled') cmp = (!!a.enabled === !!b.enabled ? 0 : (a.enabled ? -1 : 1)) || nameCmp;
    else cmp = nameCmp;
    return cmp * dir;
  });
  return out;
}
function ivFilterControlsHtml(items) {
  const { cats, current } = ivCategoryFilter(items);
  const sort = S.content.sort || 'name';
  const dir = S.content.sortDir === 'desc' ? 'desc' : 'asc';
  const catOpts = [
    `<option value="all"${current === 'all' ? ' selected' : ''}>Все категории</option>`,
    ...cats.map((c) => `<option value="${esc(c)}"${current === c ? ' selected' : ''}>${esc(contentCategoryLabel(c))}</option>`),
    `<option value="__none__"${current === '__none__' ? ' selected' : ''}>Без категории</option>`,
  ].join('');
  const sortOpts = [['name', 'По имени'], ['category', 'По категории'], ['size', 'По размеру'], ['installed', 'По дате установки'], ['enabled', 'По включённости']]
    .map(([v, l]) => `<option value="${v}"${sort === v ? ' selected' : ''}>${l}</option>`).join('');
  return `<div class="inst-content-controls">
    <label class="inst-control"><span>Категория</span><select id="instCategoryFilter" class="select">${catOpts}</select></label>
    <label class="inst-control"><span>Сортировка</span><select id="instSort" class="select">${sortOpts}</select></label>
    <button type="button" class="btn btn-secondary btn-sm inst-sort-dir" id="instSortDir" data-iv-action="sort-dir" title="Изменить направление сортировки" aria-label="Изменить направление сортировки">${dir === 'asc' ? '↑' : '↓'}<span>${dir === 'asc' ? 'По возрастанию' : 'По убыванию'}</span></button>
  </div>`;
}

function renderInstanceView() {
  const v = S.instanceView;
  if (!v) return '';
  const inst = getInstance(v.id);
  if (!inst) return '';
  const data = v.data;
  const counts = (data && data.counts) || inst.counts || { mods: 0, resourcepacks: 0, shaderpacks: 0 };
  const active = S.activeId === inst.id;
  const running = !!S.running[inst.id];
  const launching = S.launching.has(inst.id);
  const tab = ['mods', 'resourcepacks', 'shaderpacks'].includes(v.tab) ? v.tab : 'mods';
  const rawItems = (data && data.groups && data.groups[tab]) || [];
  const visibleItems = ivVisibleItems(rawItems);
  const filtersBar = (data && rawItems.length) ? ivFilterControlsHtml(rawItems) : '';

  let playBtn;
  if (running) playBtn = `<button type="button" class="btn btn-stop" data-iv-action="stop">${icon('stop')}<span>Остановить</span></button>`;
  else if (launching) playBtn = `<button type="button" class="btn btn-play" data-iv-action="play" disabled><span class="play-ic"><span class="spinner" style="width:14px;height:14px;border-color:rgba(13,27,10,.25);border-top-color:#0d1b0a"></span></span><span>Запуск…</span></button>`;
  else playBtn = `<button type="button" class="btn btn-play" data-iv-action="play"><span class="play-ic">${icon('play')}</span><span>${inst.installed ? 'Играть' : 'Скачать и играть'}</span></button>`;

  const badges = [
    `<span class="badge accent">Minecraft ${esc(inst.mc_version)}</span>`,
    `<span class="badge ${LOADER_BADGE[inst.loader] || 'line'}">${esc(loaderName(inst.loader))}${inst.loader !== 'vanilla' && inst.loader_version ? ' ' + esc(inst.loader_version) : ''}</span>`,
    active ? '<span class="badge cyan">активный</span>' : '',
    running ? '<span class="badge accent">запущен</span>' : '',
    inst.installed ? '' : '<span class="badge amber">не скачан</span>',
  ].join('');

  const tabs = [
    ['mods', 'Моды', counts.mods || 0],
    ['resourcepacks', 'Ресурспаки', counts.resourcepacks || 0],
    ['shaderpacks', 'Шейдеры', counts.shaderpacks || 0],
  ].map(([id, label, n]) => `<button type="button" class="chip ${tab === id ? 'active' : ''}" data-iv-tab="${id}">${label} <b>${n}</b></button>`).join('');

  const tabsBar = `<div class="inst-view-tabs">
      <div class="chips">${tabs}</div>
      <button type="button" class="btn btn-primary btn-sm inst-catalog-btn" data-iv-action="catalog" data-kind="${tab}">${icon('catalog')}<span>Каталог</span></button>
      <div class="toolbar-actions inst-view-actions">
        <button type="button" class="btn btn-ghost btn-sm icon-btn" data-iv-action="refresh" title="Обновить список">${icon('refresh')}</button>
        <button type="button" class="btn btn-ghost btn-sm icon-btn" data-iv-action="edit" title="Изменить настройки инстанса">${icon('edit')}</button>
        <button type="button" class="btn btn-ghost btn-sm icon-btn" data-iv-action="log" title="Лог игры">${icon('terminal')}</button>
        <button type="button" class="btn btn-secondary btn-sm" data-iv-action="updates" title="Проверить обновление модов и обязательные зависимости">${icon('refresh')}<span>Проверить обновления</span></button>
        <button type="button" class="btn btn-secondary btn-sm" data-iv-action="deps" title="Проверить обязательные зависимости установленных модов">${icon('check')}<span>Проверить зависимости</span></button>
        <button type="button" class="btn btn-secondary btn-sm" data-iv-action="folder" data-kind="${tab}">${icon('folder-open')}<span>Открыть папку</span></button>
      </div>
    </div>`;

  const notices = [];
  if (running) notices.push(`<div class="notice warn">${icon('warning')}<div style="flex:1">Minecraft запущен — включение, отключение и удаление файлов применятся после перезапуска игры.</div></div>`);
  if (v.recognizing) notices.push(`<div class="notice info">${icon('info')}<div style="flex:1">Проверяем импортированные файлы по базе Modrinth…</div></div>`);
  if (v.recognizeError) notices.push(`<div class="notice warn">${icon('warning')}<div style="flex:1">Не удалось проверить импортированные файлы: ${esc(v.recognizeError)} <button type="button" class="notice-btn" data-iv-action="recognize">Повторить</button></div></div>`);
  const notice = notices.join('');
  let body = '';
  const skRow = '<div class="content-row"><div class="skeleton" style="width:32px;height:32px;border-radius:4px"></div><div style="flex:1"><div class="skeleton sk-line w60" style="margin-bottom:6px"></div><div class="skeleton sk-line w40"></div></div><div class="skeleton sk-line w40" style="width:52px"></div></div>';
  if (v.loading && !data) {
    body = `<div class="content-list inst-view-list">${skRow.repeat(4)}</div>`;
  } else if (v.error) {
    body = `<div class="inst-view-empty"><b>Не удалось загрузить содержимое</b><span>${esc(v.error)}</span><div class="empty-actions"><button type="button" class="btn btn-secondary btn-sm" data-iv-action="refresh">${icon('refresh')}Повторить</button></div></div>`;
  } else if (!data) {
    body = `<div class="inst-view-empty"><span>Загрузка…</span></div>`;
  } else {
    const items = (data.groups && data.groups[tab]) || [];
    if (!items.length) {
      let title;
      let desc;
      if (tab === 'mods' && inst.loader === 'vanilla') {
        title = 'Моды в Vanilla не загрузятся';
        desc = 'Создайте инстанс Fabric, Forge, NeoForge или Quilt — каталог подберёт совместимые версии.';
      } else if (tab === 'shaderpacks' && inst.loader === 'vanilla') {
        title = 'Шейдеры требуют Iris';
        desc = 'Нужен инстанс Fabric или NeoForge — Iris установится автоматически вместе с шейдером.';
      } else {
        title = 'Пока пусто';
        desc = tab === 'mods'
          ? 'Установите мод из каталога — совместимая версия и обязательные зависимости скачаются сами.'
          : tab === 'resourcepacks'
            ? 'Установите ресурспак из каталога или скопируйте .zip в папку resourcepacks — файл сразу появится здесь.'
            : 'Установите шейдер из каталога — для Fabric/NeoForge Iris и Sodium подтянутся автоматически.';
      }
      body = `<div class="inst-view-empty"><b>${esc(title)}</b><span>${esc(desc)}</span><div class="empty-actions"><button type="button" class="btn btn-primary btn-sm" data-iv-action="catalog" data-kind="${tab}">${icon('catalog')}Открыть каталог</button><button type="button" class="btn btn-secondary btn-sm" data-iv-action="folder" data-kind="${tab}">${icon('folder-open')}Открыть папку</button></div></div>`;
    } else if (!visibleItems.length) {
      body = `<div class="inst-view-empty"><b>В этой категории пока пусто</b><span>Выберите другую категорию или сбросьте фильтр.</span><div class="empty-actions"><button type="button" class="btn btn-secondary btn-sm" data-iv-action="clear-category">${icon('refresh')}Сбросить фильтр</button></div></div>`;
    } else {
      body = `<div class="content-list inst-view-list">${visibleItems.map((it) => contentRowHtml(it, tab)).join('')}</div>`;
    }
  }

  const totalFiles = (counts.mods || 0) + (counts.resourcepacks || 0) + (counts.shaderpacks || 0);
  const context = data
    ? `${inst.game_dir || ''} · всего файлов: ${totalFiles} · ${fmtSize(data.total_size || 0)}`
    : (inst.game_dir || '');

  return `<div class="inst-view-top">
      <button type="button" class="btn btn-ghost btn-sm" data-iv-action="back">${icon('chevron-left')}<span>Все инстансы</span></button>
      <span class="context-line" style="margin:0">Инстанс · ${esc(inst.mc_version)} · ${esc(loaderName(inst.loader))}</span>
    </div>
    <div class="inst-strip inst-view-strip">
      <div class="inst-thumb has-avatar">${instanceAvatarHtml(inst)}</div>
      <div class="inst-main">
        <div class="inst-title-line"><h2>${esc(inst.name)}</h2><div class="hero-badges">${badges}</div></div>
        <p class="hero-desc" title="${esc(inst.game_dir || '')}">${esc(inst.game_dir || '')}</p>
        <div class="hero-status">${icon('clock')}<span>Наиграно: ${esc(fmtPlayTime(inst.play_time_seconds))}${inst.last_played ? ' · последний запуск ' + esc(timeAgo(inst.last_played)) : ' · ещё не запускался'}</span></div>
      </div>
      <div class="hero-cta">${playBtn}</div>
    </div>
    ${tabsBar}
    ${filtersBar}
    <div class="context-line" title="${esc(context)}">${esc(context)}</div>
    ${notice}
    ${body}`;
}

async function loadInstanceView(force = false, tab = null) {
  const v = S.instanceView;
  if (!v) return;
  if (!force && v.data) return;
  const iid = v.id;
  const useTab = tab || v.tab || 'mods';
  v.loading = true;
  v.error = null;
  v.recognizing = false;
  v.recognizeError = null;
  if (force) v.data = null;
  if (S.page === 'instances') renderInstances();
  try {
    let res = await callApi('get_content', iid);
    if (!S.instanceView || S.instanceView.id !== iid) return;
    if (res.detectable_count > 0) {
      const cur = S.instanceView;
      cur.loading = true;
      cur.recognizing = true;
      cur.recognizeError = null;
      cur.data = null;
      if (S.page === 'instances') renderInstances();
      try {
        res = await callApi('recognize_content', iid);
        if (!S.instanceView || S.instanceView.id !== iid) return;
        if (res.recognized > 0) toast(`Распознано в Modrinth: ${res.recognized}`, 'success', 3200);
      } catch (e) {
        if (!S.instanceView || S.instanceView.id !== iid) return;
        S.instanceView.recognizeError = e.message || String(e);
      }
    }
    const cur = S.instanceView;
    if (!cur || cur.id !== iid) return;
    cur.tab = cur.tab || useTab;
    cur.data = res;
    cur.loading = false;
    cur.recognizing = false;
    cur.error = null;
    if (S.activeId === iid) {
      S.content.data = res;
      S.content.tab = cur.tab;
      setInstalledFromContent(res);
    }
  } catch (e) {
    if (S.instanceView && S.instanceView.id === iid) {
      S.instanceView.loading = false;
      S.instanceView.recognizing = false;
      S.instanceView.data = null;
      S.instanceView.error = e.message || String(e);
    }
  }
  if (S.page === 'instances') renderInstances();
}

function updatesModalHtml() {
  const u = S.updates;
  if (!u) return '';
  const depsOnly = u.mode === 'dependencies';
  const report = u.report;
  let body = '';
  let foot = '';
  if (u.loading) {
    const pct = u.progressNum == null ? null : Math.round(clampNum(Number(u.progressNum) * 100, 0, 100));
    body = `<div class="upd-loading">
      <span class="spinner" style="width:18px;height:18px;border-width:2px"></span>
      <div style="flex:1;min-width:0">
        <b id="updLoadingMsg">${esc(u.message || (depsOnly ? 'Проверяем зависимости…' : 'Проверяем обновления и зависимости…'))}</b>
        <div class="progress ${pct == null ? 'indeterminate' : ''}" style="margin-top:8px"><div id="updLoadingBar" style="width:${pct == null ? 35 : pct}%"></div></div>
      </div>
    </div>`;
    foot = `<button type="button" class="btn btn-secondary" data-close-modal>Закрыть</button>`;
  } else if (u.error) {
    body = `<div class="notice error">${icon('warning')}<div style="flex:1">Не удалось проверить обновления: ${esc(u.error)}</div></div>`;
    foot = `<button type="button" class="btn btn-secondary" data-close-modal>Закрыть</button><button type="button" class="btn btn-primary" data-upd-action="retry">${icon('refresh')}Повторить</button>`;
  } else if (report) {
    const updates = report.updates || [];
    const deps = report.missing_dependencies || [];
    const total = depsOnly ? deps.length : updates.length + deps.length;
    const selected = u.selectedUpdates.size + u.selectedDeps.size;
    let sections = '';
    if (total === 0) {
      sections += `<div class="notice ok" style="margin-top:0">${icon('check')}<div style="flex:1">${depsOnly ? 'Обязательные зависимости на месте.' : 'Все моды актуальны, обязательные зависимости на месте.'}</div></div>`;
    }
    if (!depsOnly && updates.length) {
      const rows = updates.map((x) => {
        const pid = String(x.project_id);
        const checked = u.selectedUpdates.has(pid) ? 'checked' : '';
        const badge = x.version_type && x.version_type !== 'release'
          ? `<span class="badge amber">${esc(versionTypeLabel(x.version_type))}</span>`
          : '';
        return `<label class="upd-row">
          <input type="checkbox" data-upd-kind="update" data-upd-pid="${esc(pid)}" ${checked}>
          ${itemIcon({ title: x.title, icon_url: x.icon_url }, 'upd-ic')}
          <span class="upd-info"><b>${esc(x.title)} ${badge}</b><small>${esc(x.current_version || '—')} → ${esc(x.version_number || '—')}</small></span>
        </label>`;
      }).join('');
      sections += `<div class="modal-section-title">Обновления модов · ${updates.length}</div><div class="upd-list">${rows}</div>`;
    }
    if (deps.length) {
      const rows = deps.map((x) => {
        const key = `${x.project_id}|${x.state || 'missing'}`;
        const checked = u.selectedDeps.has(key) ? 'checked' : '';
        const badge = x.state === 'disabled'
          ? '<span class="badge amber">отключена</span>'
          : '<span class="badge amber">не установлена</span>';
        const why = (x.required_by || []).slice(0, 3).join(', ') + ((x.required_by || []).length > 3 ? ' и др.' : '');
        return `<label class="upd-row">
          <input type="checkbox" data-upd-kind="dep" data-upd-pid="${esc(x.project_id)}" data-upd-state="${esc(x.state || 'missing')}" ${checked}>
          ${itemIcon({ title: x.title, icon_url: x.icon_url }, 'upd-ic')}
          <span class="upd-info"><b>${esc(x.title)} ${badge}</b><small>Требуется для: ${esc(why || '—')}</small></span>
        </label>`;
      }).join('');
      sections += `<div class="modal-section-title">Недостающие зависимости · ${deps.length}</div><div class="upd-list">${rows}</div>`;
    }
    const warnings = (report.warnings || []).map((w) => `<div>${esc(w)}</div>`).join('');
    const warnBlock = warnings ? `<div class="notice warn" style="margin-top:8px;margin-bottom:0">${icon('warning')}<div style="flex:1">${warnings}</div></div>` : '';
    const sum = depsOnly
      ? `<div class="upd-summary"><div><b>${Number(report.checked) || 0}</b><span>проверено модов</span></div><div><b>${deps.length}</b><span>зависимостей</span></div></div>`
      : `<div class="upd-summary">
      <div><b>${Number(report.checked) || 0}</b><span>проверено модов</span></div>
      <div><b>${updates.length}</b><span>обновлений</span></div>
      <div><b>${deps.length}</b><span>зависимостей</span></div>
    </div>`;
    body = `${sum}${sections}${warnBlock}`;
    foot = `<button type="button" class="btn btn-secondary" data-close-modal>Закрыть</button>
      <button type="button" class="btn btn-secondary" data-upd-action="retry">${icon('refresh')}Проверить снова</button>
      <button type="button" class="btn btn-primary" id="updInstall" data-upd-action="install" ${selected ? '' : 'disabled'}>${icon('download')}<span id="updInstallLabel">${selected ? `Установить выбранное (${selected})` : 'Установить выбранное'}</span></button>`;
  }
  return `<div class="overlay" data-overlay="1"><div class="modal modal-wide modal-updates" role="dialog" aria-modal="true" aria-label="${depsOnly ? 'Проверка зависимостей' : 'Обновления и зависимости'}">
    <div class="modal-head">
      <div><h3>${depsOnly ? 'Проверка зависимостей' : 'Обновления и зависимости'}</h3><p>${esc(u.instanceName || '')} · ${esc(u.mcVersion || '')} · ${esc(loaderName(u.loader || 'vanilla'))}</p></div>
      <button type="button" class="modal-close" data-close-modal title="Закрыть">${icon('close')}</button>
    </div>
    <div class="modal-body">${body}</div>
    <div class="modal-foot">${foot}</div>
  </div></div>`;
}

function renderUpdatesModal() {
  if (!S.updates) return;
  openModal(updatesModalHtml());
  const root = $('modalRoot');
  if (root) wireImages(root);
}

function updateInstallSummary() {
  const u = S.updates;
  if (!u) return;
  const btn = $('updInstall');
  const label = $('updInstallLabel');
  const total = u.selectedUpdates.size + u.selectedDeps.size;
  if (btn) btn.disabled = total === 0;
  if (label) label.textContent = total ? `Установить выбранное (${total})` : 'Установить выбранное';
}

async function startUpdatesCheck() {
  const u = S.updates;
  if (!u) return;
  u.seq = (u.seq || 0) + 1;
  const seq = u.seq;
  u.loading = true;
  u.error = null;
  u.report = null;
  u.progressNum = null;
  u.message = 'Подготовка к проверке…';
  u.selectedUpdates = new Set();
  u.selectedDeps = new Set();
  renderUpdatesModal();
  try {
    const res = await callApi('start_check_updates', u.instanceId);
    if (!S.updates || S.updates.instanceId !== u.instanceId || S.updates.seq !== seq) return;
    S.updates.taskId = res.task.id;
    watchTask(res.task, {
      onUpdate: (t) => {
        const cur = S.updates;
        if (!cur || cur.instanceId !== u.instanceId || cur.seq !== seq || !cur.loading) return;
        cur.message = t.message || cur.message;
        cur.progressNum = t.progress;
        const msg = $('updLoadingMsg');
        const bar = $('updLoadingBar');
        if (msg) msg.textContent = cur.message;
        if (bar && bar.parentElement) {
          if (t.progress == null) {
            bar.parentElement.classList.add('indeterminate');
            bar.style.width = '35%';
          } else {
            bar.parentElement.classList.remove('indeterminate');
            bar.style.width = `${Math.round(clampNum(Number(t.progress) * 100, 0, 100))}%`;
          }
        }
      },
      onDone: (t) => {
        const cur = S.updates;
        if (!cur || cur.instanceId !== u.instanceId || cur.seq !== seq) return;
        cur.loading = false;
        cur.error = null;
        cur.report = t.result || null;
        const ups = (cur.report && cur.report.updates) || [];
        const deps = (cur.report && cur.report.missing_dependencies) || [];
        cur.selectedUpdates = cur.mode === 'dependencies' ? new Set() : new Set(ups.map((x) => String(x.project_id)));
        cur.selectedDeps = new Set(deps.map((x) => `${x.project_id}|${x.state || 'missing'}`));
        renderUpdatesModal();
      },
      onError: (t) => {
        const cur = S.updates;
        if (!cur || cur.instanceId !== u.instanceId || cur.seq !== seq) return;
        cur.loading = false;
        cur.error = t.error || 'Неизвестная ошибка';
        cur.report = null;
        renderUpdatesModal();
      },
      onCancel: () => {
        const cur = S.updates;
        if (!cur || cur.instanceId !== u.instanceId || cur.seq !== seq) return;
        cur.loading = false;
        cur.error = 'Проверка отменена';
        cur.report = null;
        renderUpdatesModal();
      },
    });
  } catch (e) {
    if (S.updates && S.updates.instanceId === u.instanceId && S.updates.seq === seq) {
      S.updates.loading = false;
      S.updates.error = e.message || String(e);
      S.updates.report = null;
      renderUpdatesModal();
    }
  }
}

function openUpdatesModal(inst, mode = 'updates') {
  if (!inst) return;
  S.updates = {
    mode,
    instanceId: inst.id,
    instanceName: inst.name,
    mcVersion: inst.mc_version || '',
    loader: inst.loader || 'vanilla',
    loading: true,
    error: null,
    report: null,
    progressNum: null,
    message: 'Подготовка к проверке…',
    selectedUpdates: new Set(),
    selectedDeps: new Set(),
    seq: 0,
  };
  renderUpdatesModal();
  startUpdatesCheck();
}

async function applySelectedUpdates() {
  const u = S.updates;
  if (!u || !u.report) return;
  const updates = (u.report.updates || []).filter((x) => u.selectedUpdates.has(String(x.project_id)));
  const dependencies = (u.report.missing_dependencies || []).filter((x) => u.selectedDeps.has(`${x.project_id}|${x.state || 'missing'}`));
  if (!updates.length && !dependencies.length) {
    toast('Выберите обновления или зависимости', 'warn', 3000);
    return;
  }
  const iid = u.instanceId;
  closeModal();
  try {
    const res = await callApi('start_apply_updates', { instance_id: iid, updates, dependencies });
    watchTask(res.task, {
      onDone: async (t) => {
        const r = t.result || {};
        const n = (r.installed || []).length + (r.enabled || []).length;
        const errs = r.errors || [];
        await refreshState({ notify: false });
        if (S.activeId === iid) {
          S.installedLoadedFor = null;
          S.installedByKey = new Map();
          S.content.data = null;
        }
        if (S.instanceView && S.instanceView.id === iid) {
          await loadInstanceView(true, S.instanceView.tab);
        }
        if (n > 0) toast(`Установлено и обновлено: ${n}`, 'success', 3800);
        if (errs.length) toast(`Не всё удалось: ${errs[0]}${errs.length > 1 ? ` (ещё ${errs.length - 1})` : ''}`, 'error', 9000);
        else if (n === 0) toast('Изменения применены', 'info', 3000);
        (r.warnings || []).slice(0, 2).forEach((w) => toast(w, 'warn', 6000));
      },
      onError: (t) => toast(t.error || 'Не удалось применить изменения', 'error', 8500),
    });
  } catch (e) {
    toast(e.message || String(e), 'error', 6500);
  }
}

async function openInstanceView(iid, tab = 'mods') {
  const inst = getInstance(iid);
  if (!inst) return;
  if ($('modalRoot').innerHTML.trim()) closeModal();
  if (S.activeId !== iid) {
    try { await callApi('set_active_instance', iid); }
    catch (e) { toast(e.message || String(e), 'error', 5500); return; }
    S.activeId = iid;
    S.instances.forEach((i) => { i.active = i.id === iid; });
    S.installedLoadedFor = null;
    S.installedByKey = new Map();
    S.catalog.seq += 1;
    S.content.data = null;
  }
  S.instanceView = { id: iid, tab: ['mods', 'resourcepacks', 'shaderpacks'].includes(tab) ? tab : 'mods', data: null, loading: true, error: null, recognizing: false, recognizeError: null };
  renderSidebar();
  updateTopbar();
  if (S.page !== 'instances') navigate('instances'); else renderInstances();
  const scroller = $('pages');
  if (scroller) scroller.scrollTop = 0;
  await loadInstanceView(true);
}

function renderInstances() {
  const grid = $('instancesGrid');
  const empty = $('instancesEmpty');
  const listWrap = $('instancesListWrap');
  const listBar = $('instancesListBar');
  const view = $('instancesView');
  if (!grid || !empty) return;
  const viewMode = ['cards', 'compact', 'list'].includes(S.settings.instances_view) ? S.settings.instances_view : 'cards';
  grid.dataset.view = viewMode;
  document.querySelectorAll('#instancesViewSwitch [data-inst-view]').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.instView === viewMode);
    btn.setAttribute('aria-pressed', btn.dataset.instView === viewMode ? 'true' : 'false');
  });

  if (!S.instances.length) {
    S.instanceView = null;
    grid.innerHTML = '';
    if (listWrap) listWrap.classList.add('hidden');
    if (listBar) listBar.classList.add('hidden');
    if (view) { view.classList.add('hidden'); view.innerHTML = ''; }
    empty.classList.remove('hidden');
    return;
  }
  empty.classList.add('hidden');

  if (S.instanceView && !getInstance(S.instanceView.id)) S.instanceView = null;
  if (S.instanceView) {
    if (listWrap) listWrap.classList.add('hidden');
    if (listBar) listBar.classList.add('hidden');
    if (view) {
      view.classList.remove('hidden');
      view.innerHTML = renderInstanceView();
      wireImages(view);
    }
    const v = S.instanceView;
    if (v && !v.data && !v.loading && !v.error) loadInstanceView(true);
    return;
  }

  if (view) { view.classList.add('hidden'); view.innerHTML = ''; }
  if (listBar) listBar.classList.remove('hidden');
  if (listWrap) listWrap.classList.remove('hidden');
  grid.innerHTML = S.instances.map(instCardHtml).join('');
  wireImages(grid);
}

async function toggleViewContent(row, input) {
  const v = S.instanceView;
  if (!v) return;
  const iid = v.id;
  const kind = row.dataset.kind;
  const filename = row.dataset.filename;
  const title = row.dataset.title || filename;
  const enabled = input.checked;
  input.disabled = true;
  try {
    const res = await callApi('set_content_enabled', iid, kind, filename, enabled);
    if (!S.instanceView || S.instanceView.id !== iid) return;
    S.instanceView.data = res;
    S.instanceView.loading = false;
    S.instanceView.error = null;
    if (S.activeId === iid) {
      S.content.data = res;
      setInstalledFromContent(res);
    }
    renderInstances();
    toast(enabled ? `«${title}» включён` : `«${title}» отключён`, 'success', 2200);
  } catch (e) {
    input.checked = !enabled;
    input.disabled = false;
    toast(e.message || String(e), 'error', 6000);
  }
}

function deleteViewContent(item) {
  const v = S.instanceView;
  if (!v) return;
  const inst = getInstance(v.id);
  if (!inst) return;
  confirmAction({
    title: 'Удалить файл?',
    message: `<b>${esc(item.title)}</b><br><span style="color:var(--muted);font-size:11px">${esc(item.actual_name)}</span><br><br>Файл будет удалён из папки <b>${esc(item.kind)}</b> инстанса «${esc(inst.name)}».`,
    confirmLabel: 'Удалить файл',
    danger: true,
    onConfirm: async () => {
      const res = await callApi('delete_content', inst.id, item.kind, item.filename);
      if (S.instanceView && S.instanceView.id === inst.id) {
        S.instanceView.data = res;
        S.instanceView.loading = false;
        S.instanceView.error = null;
      }
      if (S.activeId === inst.id) {
        S.content.data = res;
        setInstalledFromContent(res);
      }
      await refreshState({ notify: false });
      if (S.page === 'instances') renderInstances();
      toast('Файл удалён', 'success', 2400);
    },
  });
}

function duplicateInstance(inst) {
  if (!inst) return;
  const defaultName = `${inst.name || 'Инстанс'} (копия)`.slice(0, 48);
  const options = [
    ['dupSettings', 'settings', 'Настройки инстанса', 'Память, Java, разрешение, аргументы запуска, сервер и ник'],
    ['dupMods', 'mods', 'Моды', 'Папка mods и coremods'],
    ['dupResourcepacks', 'resourcepacks', 'Ресурспаки', 'resourcepacks и texturepacks'],
    ['dupShaderpacks', 'shaderpacks', 'Шейдеры', 'shaderpacks'],
    ['dupSaves', 'saves', 'Миры и сохранения', 'Папка saves'],
    ['dupConfig', 'config', 'Конфиги модов', 'config и defaultconfigs'],
    ['dupOptions', 'options', 'Настройки Minecraft', 'options.txt, servers.dat и другие файлы в корне'],
    ['dupExtras', 'extras', 'Дополнительные файлы', 'Скриншоты, карты, настройки модов и прочая мелочь (без логов, кэша и бэкапов)'],
  ];
  closeModal();
  openModal(`<div class="overlay" data-overlay="1"><div class="modal dup-modal" role="dialog" aria-modal="true">
    <div class="modal-head"><div><h3>Копия инстанса</h3><p>${esc(inst.name || '')} · ${esc(inst.mc_version || '')} · ${esc(loaderName(inst.loader || 'vanilla'))}</p></div><button type="button" class="modal-close" data-close-modal title="Закрыть">${icon('close')}</button></div>
    <div class="modal-body">
      <div class="field dup-name"><label for="dupName">Название копии</label><input class="input" id="dupName" type="text" maxlength="48" value="${esc(defaultName)}" autocomplete="off" spellcheck="false"><small>Папка копии будет названа по этому имени.</small></div>
      <div class="modal-section-title">Что скопировать</div>
      <div class="dup-options">${options.map(([id, key, title, desc]) => `<label class="dup-option"><input type="checkbox" id="${id}" data-dup-key="${key}" checked><span><b>${esc(title)}</b><small>${esc(desc)}</small></span></label>`).join('')}</div>
      <div class="dup-note">Файлы игры Minecraft и Java в копию не переносятся — при первом запуске лаунчер скачает нужную версию. Выбранные категории копируются в папку копии.</div>
    </div>
    <div class="modal-foot"><button type="button" class="btn btn-secondary" data-close-modal>Отмена</button><button type="button" class="btn btn-primary" id="dupConfirm">${icon('layers')}<span>Создать копию</span></button></div>
  </div></div>`);
  const btn = $('dupConfirm');
  btn.addEventListener('click', async () => {
    const name = ($('dupName').value || '').trim();
    if (!name) { toast('Введите название копии', 'warn', 3200); return; }
    const payload = { name };
    $('modalRoot').querySelectorAll('.dup-option input[data-dup-key]').forEach((el) => { payload[el.dataset.dupKey] = !!el.checked; });
    const old = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner" style="width:13px;height:13px"></span><span>Копирование…</span>';
    try {
      const res = await callApi('duplicate_instance', inst.id, payload);
      await refreshState({ notify: false });
      closeModal();
      if (S.page === 'instances') renderInstances();
      const copiedNote = (res.copied || []).length ? ` Скопировано разделов: ${res.copied.length}.` : '';
      toast(`Создана копия «${res.instance.name}».${copiedNote}`, 'success', 5200);
    } catch (e) {
      toast(e.message || String(e), 'error', 6500);
      btn.disabled = false;
      btn.innerHTML = old;
    }
  });
}

function confirmDeleteInstance(inst) {
  confirmAction({
    title: 'Удалить инстанс?',
    message: `Инстанс <b>${esc(inst.name)}</b> и все его файлы — моды, ресурспаки, шейдеры, миры и логи — будут удалены безвозвратно.`,
    confirmLabel: 'Удалить навсегда',
    danger: true,
    onConfirm: async () => {
      if (S.running[inst.id]) throw new Error('Сначала остановите игру в этом инстансе');
      await callApi('delete_instance', inst.id);
      if (S.instanceView && S.instanceView.id === inst.id) S.instanceView = null;
      S.installedLoadedFor = null;
      S.installedByKey = new Map();
      S.content.data = null;
      await refreshState({ notify: false });
      if (S.page === 'instances') renderInstances();
      toast('Инстанс удалён', 'success', 2800);
    },
  });
}

async function openInstanceModal(inst = null) {
  const editing = !!inst;
  if (!S.mcVersions) {
    try {
      const res = await callApi('get_minecraft_versions');
      S.mcVersions = res.versions || [];
    } catch (e) {
      toast('Не удалось получить список версий Minecraft: ' + (e.message || String(e)), 'error', 6500);
      return;
    }
  }
  const versions = S.mcVersions || [];
  const defaultMc = versions.some((v) => v.id === '1.21.1') ? '1.21.1' : (versions[0] ? versions[0].id : '1.21.1');
  const maxMem = Math.max(calcMaxMem(), 2048);
  const def = inst || {
    name: '', mc_version: defaultMc, loader: 'vanilla', loader_version: '',
    memory_mb: Math.min(Number(S.settings.default_memory_mb) || 2048, maxMem),
    accent: '#9be564', profile_nickname: '', resolution_enabled: false,
    resolution_width: 1280, resolution_height: 720, fullscreen: false,
    java_path: '', server_host: '', server_port: '', jvm_args: '', game_args: '',
  };
  const memMax = Math.max(maxMem, Math.ceil(Number(def.memory_mb || 2048) / 256) * 256);
  let avatarData = def.avatar || '';
  const initialMc = def.mc_version || defaultMc;
  const initialLoader = def.loader || 'vanilla';
  const initialLv = def.loader_version || '';
  let loader = initialLoader;

  const versionIds = versions.map((v) => v.id);
  if (!versionIds.includes(initialMc)) versionIds.unshift(initialMc);
  const versionOptions = versionIds.map((id) => `<option value="${esc(id)}" ${id === initialMc ? 'selected' : ''}>${esc(id)}${id === defaultMc ? ' · рекомендуется' : ''}</option>`).join('');
  const loaders = [
    ['vanilla', 'Vanilla', 'Чистый Minecraft без модов'],
    ['fabric', 'Fabric', 'Лёгкие моды, шейдеры и оптимизация'],
    ['forge', 'Forge', 'Классические моды и модпаки'],
    ['neoforge', 'NeoForge', 'Новое поколение Forge'],
    ['quilt', 'Quilt', 'Альтернатива Fabric'],
  ];
  const loaderChips = loaders.map(([id, name, desc]) => `<button type="button" class="inst-loader-btn ${id === loader ? 'active' : ''}" data-loader="${id}"><b>${name}</b><small>${desc}</small></button>`).join('');

  const advanced = editing ? `
    <details class="adv-details" id="imAdvanced">
      <summary>Дополнительные настройки</summary>
      <div class="form-grid" style="margin-top:8px">
        <div class="field"><label for="imNickname">Никнейм для инстанса</label><input type="text" id="imNickname" class="input" maxlength="16" placeholder="Как в профиле (${esc(S.settings.nickname || 'Steve')})" value="${esc(def.profile_nickname || '')}" autocomplete="off" spellcheck="false"><small>Пусто — общий офлайн-никнейм</small></div>
        <div class="field full">
          <label>Окно игры</label>
          <div class="inline-controls" style="flex-wrap:wrap;gap:10px">
            <label class="check-line"><input type="checkbox" id="imFullscreen" ${def.fullscreen ? 'checked' : ''}><span>Полноэкранный режим</span></label>
            <span style="display:inline-flex;align-items:center;gap:6px"><label class="switch"><input type="checkbox" id="imResEnabled" ${def.resolution_enabled ? 'checked' : ''}><span></span></label><span style="font-size:11px;color:var(--text-2)">Своё разрешение</span></span>
            <input type="number" id="imResW" class="input input-mini" min="320" max="7680" value="${def.resolution_width || 1280}" ${def.resolution_enabled ? '' : 'disabled'}>
            <span class="times">×</span>
            <input type="number" id="imResH" class="input input-mini" min="240" max="4320" value="${def.resolution_height || 720}" ${def.resolution_enabled ? '' : 'disabled'}>
          </div>
        </div>
        <div class="field full"><label for="imJavaPath">Своя Java</label><input type="text" id="imJavaPath" class="input" placeholder="Авто — пусто" value="${esc(def.java_path || '')}" autocomplete="off" spellcheck="false"><small>Папка Java или путь к java.exe / javaw.exe</small></div>
        <div class="field"><label for="imServerHost">Сервер для автоподключения</label><input type="text" id="imServerHost" class="input" placeholder="Например, 26.12.34.56" value="${esc(def.server_host || '')}" autocomplete="off" spellcheck="false"><small>Адрес Radmin VPN или другого сервера</small></div>
        <div class="field"><label for="imServerPort">Порт</label><input type="text" id="imServerPort" class="input" placeholder="25565" value="${esc(def.server_port || '')}" maxlength="5" inputmode="numeric" autocomplete="off"></div>
        <div class="field full"><label for="imJvmArgs">Аргументы JVM</label><input type="text" id="imJvmArgs" class="input" placeholder="Например, -XX:+UseG1GC" value="${esc(def.jvm_args || '')}" autocomplete="off" spellcheck="false"></div>
        <div class="field full"><label for="imGameArgs">Аргументы игры</label><input type="text" id="imGameArgs" class="input" placeholder="Обычно не требуются" value="${esc(def.game_args || '')}" autocomplete="off" spellcheck="false"></div>
      </div>
    </details>` : '';

  const html = `<div class="overlay" data-overlay="1"><div class="modal modal-wide inst-editor-modal${editing ? '' : ' is-create'}" role="dialog" aria-modal="true" aria-label="${editing ? 'Настройки инстанса' : 'Новый инстанс'}">
    <div class="modal-head">
      <div><h3>${editing ? 'Настройки инстанса' : 'Новый инстанс'}</h3><p>${editing ? 'Основные параметры слева и справа; дополнительные настройки — в разделе ниже' : 'Слева загрузчик, справа — название, версия, аватарка и память'}</p></div>
      <button type="button" class="modal-close" data-close-modal title="Закрыть">${icon('close')}</button>
    </div>
    <div class="modal-body">
      <div class="inst-editor-layout">
        <aside class="inst-editor-loaders" aria-label="Загрузчик">
          <div class="inst-editor-aside-title">Загрузчик</div>
          <div class="inst-editor-loader-list" id="imLoaders">${loaderChips}</div>
          <div class="inst-editor-aside-note">Сначала выберите загрузчик — версии и настройки появятся справа.</div>
        </aside>
        <div class="inst-editor-main">
          <div class="form-grid">
            <div class="field full"><label for="imName">Название инстанса</label><input type="text" id="imName" class="input" maxlength="48" placeholder="Например, «Fabric 1.21.1 — моды»" value="${esc(def.name || '')}" autocomplete="off"></div>
            <div class="field full">
              <label>Аватарка</label>
              <div class="avatar-compact">
                <div class="im-avatar-preview" id="imAvatarPreview">${avatarData ? `<img src="${esc(avatarData)}" alt="">` : instanceAvatarHtml({ name: def.name || '', accent: LOADER_ACCENTS[loader] || '#e08a2e' })}</div>
                <div class="im-avatar-actions">
                  <input type="file" id="imAvatarFile" accept="image/png,image/jpeg,image/webp" class="hidden">
                  <button type="button" class="btn btn-secondary btn-sm" id="imAvatarPick">${icon('folder-open')}<span>${avatarData && avatarData.startsWith('data:') ? 'Заменить' : 'Загрузить свою'}</span></button>
                  <button type="button" class="btn btn-ghost btn-sm${avatarData ? '' : ' hidden'}" id="imAvatarClear">Убрать</button>
                  <small>Без своей картинки — буква или готовый значок ниже.</small>
                </div>
              </div>
              <div class="avatar-presets" id="imAvatarPresets">${AVATAR_PRESETS.map((item) => `<button type="button" class="avatar-preset${avatarData === item.path ? ' active' : ''}" data-avatar-preset="${esc(item.path)}" title="${esc(item.title)}" aria-label="${esc(item.title)}"><img src="${esc(item.path)}" alt="" loading="lazy"></button>`).join('')}</div>
            </div>
            <div class="field"><label for="imVersion">Версия Minecraft</label><select id="imVersion" class="select">${versionOptions}</select></div>
            <div class="field" id="imLoaderRow"><label for="imLoaderVersion">Версия загрузчика</label><select id="imLoaderVersion" class="select" disabled><option value="">Загрузка…</option></select><small id="imLoaderNote" class="form-hint">—</small></div>
            <div class="field full"><label for="imMemory">Оперативная память</label><div class="range-inline"><input type="range" id="imMemory" class="range" min="512" max="${memMax}" step="256" value="${clampNum(Number(def.memory_mb) || 2048, 512, memMax)}"><b id="imMemoryVal">${Number(def.memory_mb) || 2048} МБ</b></div><small class="form-hint">Java, папки, окно и остальное настроятся автоматически.</small></div>
          </div>
          ${advanced}
          <div class="form-hint warn ${editing && inst && inst.installed ? '' : 'hidden'}" id="imChangedHint" style="margin-top:9px">Версия или загрузчик изменены: файлы игры обновятся при следующем запуске, содержимое папок сохранится.</div>
        </div>
      </div>
    </div>
    <div class="modal-foot">
      <button type="button" class="btn btn-secondary" data-close-modal>Отмена</button>
      <button type="button" class="btn btn-primary" id="imSave">${editing ? 'Сохранить' : 'Создать инстанс'}</button>
    </div>
  </div></div>`;
  openModal(html);

  let loaderSeq = 0;
  const loaderRow = $('imLoaderRow');
  const selLoaderVersion = $('imLoaderVersion');
  const noteEl = $('imLoaderNote');

  function updateChangedHint() {
    const hint = $('imChangedHint');
    if (!hint) return;
    if (!editing || !inst || !inst.installed) { hint.classList.add('hidden'); return; }
    const mc = $('imVersion').value;
    const lv = loader !== 'vanilla' ? (selLoaderVersion.value || '') : '';
    const changed = mc !== initialMc || loader !== initialLoader || lv !== initialLv;
    hint.classList.toggle('hidden', !changed);
  }

  async function loadLoaderVersions(mc, ld, pref) {
    const my = ++loaderSeq;
    if (ld === 'vanilla') {
      loaderRow.classList.add('hidden');
      selLoaderVersion.innerHTML = '<option value="">Не требуется</option>';
      selLoaderVersion.disabled = true;
      noteEl.textContent = 'Чистый Minecraft без модов.';
      updateChangedHint();
      return;
    }
    loaderRow.classList.remove('hidden');
    selLoaderVersion.disabled = true;
    selLoaderVersion.innerHTML = '<option value="">Загрузка…</option>';
    noteEl.textContent = 'Получаем список версий…';
    noteEl.className = 'form-hint';
    try {
      const res = await callApi('get_loader_versions', ld, mc);
      if (my !== loaderSeq) return;
      let vs = res.versions || [];
      if (pref && !vs.includes(pref)) vs = [pref, ...vs];
      if (vs.length) {
        selLoaderVersion.innerHTML = vs.map((v) => `<option value="${esc(v)}">${esc(v)}</option>`).join('');
        selLoaderVersion.value = pref && vs.includes(pref) ? pref : vs[0];
        selLoaderVersion.disabled = false;
        noteEl.textContent = res.note || 'Последняя стабильная версия.';
        noteEl.className = 'form-hint' + (res.note ? ' warn' : '');
      } else {
        selLoaderVersion.innerHTML = '<option value="">Нет версий</option>';
        selLoaderVersion.disabled = true;
        noteEl.textContent = res.note || 'Для этой версии Minecraft загрузчик не найден.';
        noteEl.className = 'form-hint warn';
      }
    } catch (e) {
      if (my !== loaderSeq) return;
      selLoaderVersion.innerHTML = '<option value="">Ошибка загрузки</option>';
      selLoaderVersion.disabled = true;
      noteEl.textContent = e.message || String(e);
      noteEl.className = 'form-hint warn';
    }
    updateChangedHint();
  }

  function selectLoader(ld) {
    loader = ld;
    document.querySelectorAll('#imLoaders .inst-loader-btn').forEach((b) => b.classList.toggle('active', b.dataset.loader === ld));
    if (typeof renderAvatarPreview === 'function') renderAvatarPreview();
    const mc = $('imVersion').value;
    const pref = (editing && ld === initialLoader && mc === initialMc) ? initialLv : '';
    if (ld === 'vanilla') {
      loaderSeq += 1;
      loaderRow.classList.add('hidden');
      selLoaderVersion.innerHTML = '<option value="">Не требуется</option>';
      selLoaderVersion.disabled = true;
      noteEl.textContent = 'Чистый Minecraft без модов.';
      updateChangedHint();
    } else {
      loadLoaderVersions(mc, ld, pref);
    }
  }

  $('imVersion').addEventListener('change', () => {
    const mc = $('imVersion').value;
    if (loader !== 'vanilla') {
      const pref = (editing && loader === initialLoader && mc === initialMc) ? initialLv : '';
      loadLoaderVersions(mc, loader, pref);
    } else updateChangedHint();
  });
  selLoaderVersion.addEventListener('change', updateChangedHint);
  $('imLoaders').addEventListener('click', (e) => {
    const b = e.target.closest('[data-loader]');
    if (b && b.dataset.loader !== loader) selectLoader(b.dataset.loader);
  });
  $('imMemory').addEventListener('input', (e) => { $('imMemoryVal').textContent = `${e.target.value} МБ`; });

  function renderAvatarPreview() {
    const preview = $('imAvatarPreview');
    if (preview) preview.innerHTML = avatarData
      ? `<img src="${esc(avatarData)}" alt="">`
      : instanceAvatarHtml({ name: ($('imName') && $('imName').value.trim()) || 'Новый инстанс', accent: LOADER_ACCENTS[loader] || '#e08a2e' });
    const pick = $('imAvatarPick');
    if (pick) { const span = pick.querySelector('span'); if (span) span.textContent = avatarData && avatarData.startsWith('data:') ? 'Заменить' : 'Загрузить свою'; }
    const clear = $('imAvatarClear');
    if (clear) clear.classList.toggle('hidden', !avatarData);
    document.querySelectorAll('#imAvatarPresets .avatar-preset').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.avatarPreset === avatarData);
    });
  }
  const nameInputEl = $('imName');
  if (nameInputEl) nameInputEl.addEventListener('input', renderAvatarPreview);
  $('imAvatarPick').addEventListener('click', () => $('imAvatarFile').click());
  $('imAvatarClear').addEventListener('click', () => { avatarData = ''; renderAvatarPreview(); });
  $('imAvatarPresets').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-avatar-preset]');
    if (!btn) return;
    avatarData = btn.dataset.avatarPreset || '';
    renderAvatarPreview();
  });
  $('imAvatarFile').addEventListener('change', (e) => {
    const file = e.target.files && e.target.files[0];
    e.target.value = '';
    if (!file) return;
    if (!file.type || !file.type.startsWith('image/')) { toast('Выберите файл изображения', 'warn', 3200); return; }
    if (file.size > 8 * 1024 * 1024) { toast('Файл аватарки слишком большой (макс. 8 МБ)', 'warn', 3600); return; }
    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = () => {
        const size = 128;
        const canvas = document.createElement('canvas');
        canvas.width = size; canvas.height = size;
        const ctx = canvas.getContext('2d');
        const scale = Math.max(size / img.width, size / img.height);
        const w = img.width * scale, h = img.height * scale;
        ctx.drawImage(img, (size - w) / 2, (size - h) / 2, w, h);
        avatarData = canvas.toDataURL('image/png');
        renderAvatarPreview();
      };
      img.onerror = () => toast('Не удалось прочитать картинку', 'error', 3600);
      img.src = String(reader.result || '');
    };
    reader.onerror = () => toast('Не удалось прочитать файл', 'error', 3600);
    reader.readAsDataURL(file);
  });

  if (editing) {
    const resEl = $('imResEnabled');
    if (resEl) resEl.addEventListener('change', (e) => {
      $('imResW').disabled = !e.target.checked;
      $('imResH').disabled = !e.target.checked;
    });
  }

  if (loader !== 'vanilla') loadLoaderVersions(initialMc, loader, initialLv);
  else {
    loaderRow.classList.add('hidden');
    selLoaderVersion.innerHTML = '<option value="">Не требуется</option>';
    noteEl.textContent = 'Чистый Minecraft без модов.';
  }
  setTimeout(() => { const nameInput = $('imName'); if (nameInput) nameInput.focus(); }, 60);

  $('imSave').addEventListener('click', async () => {
    const saveBtn = $('imSave');
    if (saveBtn.disabled) return;
    const val = (id, fallback = '') => { const el = $(id); return el ? el.value : fallback; };
    const chk = (id, fallback = false) => { const el = $(id); return el ? !!el.checked : fallback; };
    const name = val('imName').trim();
    if (!name) { toast('Введите название инстанса', 'warn', 3200); $('imName').focus(); return; }
    const mc = val('imVersion');
    if (!mc) { toast('Выберите версию Minecraft', 'warn', 3200); return; }
    const lv = loader !== 'vanilla' ? (selLoaderVersion.value || '') : '';
    if (loader !== 'vanilla' && !lv) { toast('Выберите версию загрузчика (или дождитесь загрузки списка)', 'warn', 3800); return; }
    const mem = clampNum(parseInt(val('imMemory', '2048'), 10) || 2048, 512, 32768);
    const autoAccent = LOADER_ACCENTS[loader] || '#9be564';
    const payload = { name, mc_version: mc, loader, loader_version: lv, memory_mb: mem };
    if (editing) {
      const nick = val('imNickname').trim();
      if (nick && !/^[A-Za-z0-9_]{3,16}$/.test(nick)) { toast('Никнейм: 3–16 символов, латиница, цифры и «_»', 'warn', 4200); return; }
      const port = val('imServerPort').trim();
      if (port && !/^\d{1,5}$/.test(port)) { toast('Порт сервера должен быть числом от 1 до 65535', 'warn', 3800); return; }
      Object.assign(payload, {
        avatar: avatarData || '',
        profile_nickname: nick,
        resolution_enabled: chk('imResEnabled'),
        resolution_width: clampNum(parseInt(val('imResW', '1280'), 10) || 1280, 320, 7680),
        resolution_height: clampNum(parseInt(val('imResH', '720'), 10) || 720, 240, 4320),
        fullscreen: chk('imFullscreen'),
        java_path: val('imJavaPath').trim(),
        server_host: val('imServerHost').trim(),
        server_port: port,
        jvm_args: val('imJvmArgs').trim(),
        game_args: val('imGameArgs').trim(),
      });
    } else {
      payload.accent = autoAccent;
      payload.avatar = avatarData || '';
    }
    const old = saveBtn.innerHTML;
    saveBtn.disabled = true;
    saveBtn.innerHTML = '<span class="spinner" style="width:13px;height:13px"></span><span>Сохранение…</span>';
    try {
      if (editing) {
        const oldId = inst.id;
        const res = await callApi('update_instance', inst.id, payload);
        if (S.activeId === oldId) S.activeId = res.instance.id;
        if (S.instanceView && S.instanceView.id === oldId) S.instanceView.id = res.instance.id;
        if (S.installedLoadedFor === oldId) { S.installedLoadedFor = null; S.installedByKey = new Map(); }
        if (S.content && S.activeId === res.instance.id && oldId !== res.instance.id) S.content.data = S.content.data || null;
        const idx = S.instances.findIndex((i) => i.id === oldId || i.id === res.instance.id);
        if (idx >= 0) S.instances[idx] = res.instance;
        closeModal();
        renderSidebar();
        updateTopbar();
        if (S.page === 'instances') renderInstances();
        else if (S.page === 'home') renderHome();
        if (inst.installed && !res.instance.installed) {
          toast('Настройки сохранены. Версия или загрузчик изменены — файлы игры обновятся при следующем запуске.', 'warn', 6500);
        } else {
          toast('Настройки инстанса сохранены', 'success', 2600);
        }
      } else {
        const res = await callApi('create_instance', payload);
        await callApi('set_active_instance', res.instance.id);
        closeModal();
        S.installedLoadedFor = null;
        S.installedByKey = new Map();
        S.content.data = null;
        S.catalog.seq += 1;
        await refreshState({ notify: false });
        navigate('home');
        toast('Инстанс создан. Нажмите «Скачать и играть» — Minecraft и загрузчик скачаются автоматически.', 'success', 5400);
      }
    } catch (e) {
      toast(e.message || String(e), 'error', 6500);
      saveBtn.disabled = false;
      saveBtn.innerHTML = old;
    }
  });
}

function renderModpackListInto(list, items) {
  if (!items.length) {
    list.innerHTML = '<div class="modpack-empty">Сборки не найдены. Попробуйте другой запрос.</div>';
    return;
  }
  list.innerHTML = items.map((it) => `<div class="modpack-row" data-modpack-open="${esc(it.id)}" data-modpack-title="${esc(it.title)}" role="button" tabindex="0">
    ${it.icon_url ? `<img src="${esc(it.icon_url)}" alt="">` : `<div class="modpack-ic">${icon('layers')}</div>`}
    <div class="modpack-info"><b title="${esc(it.title)}">${esc(it.title)}</b><p title="${esc(it.summary || '')}">${esc(it.summary || 'Без описания')}</p><small>${esc(it.author || '')}${it.downloads ? ' · ' + fmtNum(it.downloads) + ' загрузок' : ''}</small></div>
    <button type="button" class="btn btn-primary btn-sm" data-modpack-install="${esc(it.id)}" data-modpack-title="${esc(it.title)}">${icon('download')}<span>Установить</span></button>
  </div>`).join('');
}

async function loadModpacks(query) {
  const list = $('modpackList');
  if (!list) return;
  list.innerHTML = '<div class="inline-status">Загружаем сборки…</div>';
  const searchBtn = $('modpackSearchBtn');
  if (searchBtn) searchBtn.disabled = true;
  try {
    const res = await callApi('search_modpacks', query || '', 0, 20);
    if (!document.getElementById('modpackList')) return;
    const items = (res && res.items) || [];
    modpackListState = { query: query || '', items, scrollTop: 0, loaded: true };
    renderModpackListInto(list, items);
    list.scrollTop = 0;
  } catch (e) {
    if (list) list.innerHTML = `<div class="inline-status err">Не удалось загрузить сборки: ${esc(e.message || String(e))}</div>`;
  } finally {
    const btn = $('modpackSearchBtn');
    if (btn) btn.disabled = false;
  }
}

async function installModpack(projectId, title, btn, versionId = '') {
  const old = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner" style="width:12px;height:12px"></span><span>Запуск…</span>';
  try {
    const res = await callApi('start_modpack_install', projectId, versionId || '');
    const task = res && res.task;
    if (!task) throw new Error('Не удалось запустить установку сборки');
    closeModal();
    watchTask(task, {
      onDone: async () => {
        await refreshState({ notify: false });
        if (S.page === 'instances') renderInstances();
        else if (S.page === 'home') renderHome();
        toast(`Сборка «${title}» установлена и выбрана активной. Запустите её — Minecraft и загрузчик скачаются при первом запуске.`, 'success', 6500);
      },
    });
    toast(`Начата установка сборки «${title}»`, 'info', 3000);
  } catch (e) {
    toast(e.message || String(e), 'error', 6500);
    btn.disabled = false;
    btn.innerHTML = old;
  }
}

function openModpacksModal(opts = {}) {
  const restore = !!(opts && opts.restore && modpackListState.loaded);
  modpackView = null;
  if (!restore) modpackListState = { query: '', items: [], scrollTop: 0, loaded: false };
  closeModal();
  openModal(`<div class="overlay" data-overlay="1"><div class="modal modal-wide modal-modpacks" role="dialog" aria-modal="true">
    <div class="modal-head"><div><h3>Сборки Modrinth</h3><p>Скачать готовую сборку как отдельный инстанс</p></div><button type="button" class="modal-close" data-close-modal title="Закрыть">${icon('close')}</button></div>
    <div class="modal-body">
      <div class="modpack-search"><input id="modpackQuery" class="input" type="search" placeholder="Название сборки, например Fabulously Optimized" autocomplete="off" spellcheck="false"><button type="button" class="btn btn-secondary btn-sm" id="modpackSearchBtn">${icon('search')}<span>Найти</span></button></div>
      <div class="modpack-note">Нажмите на сборку, чтобы открыть описание и состав, или «Установить» для быстрой установки. Minecraft и загрузчик скачаются при первом запуске.</div>
      <div class="modpack-list" id="modpackList"><div class="inline-status">Загружаем сборки…</div></div>
    </div>
    <div class="modal-foot"><button type="button" class="btn btn-secondary" data-close-modal>Закрыть</button></div>
  </div></div>`);
  const input = $('modpackQuery');
  const doSearch = () => loadModpacks(input ? input.value.trim() : '');
  const searchBtn = $('modpackSearchBtn');
  if (searchBtn) searchBtn.addEventListener('click', doSearch);
  if (input) input.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); doSearch(); } });
  const list = $('modpackList');
  const rememberScroll = () => { if (list) modpackListState.scrollTop = list.scrollTop; };
  if (list) list.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-modpack-install]');
    if (btn) {
      if (!btn.disabled) installModpack(btn.dataset.modpackInstall, btn.dataset.modpackTitle || 'сборка', btn);
      return;
    }
    const row = e.target.closest('[data-modpack-open]');
    if (row) { rememberScroll(); openModpackDetail(row.dataset.modpackOpen, row.dataset.modpackTitle || 'Сборка'); }
  });
  if (list) list.addEventListener('contextmenu', (e) => {
    const row = e.target.closest('[data-modpack-open]');
    if (!row) return;
    e.preventDefault();
    const btn = row.querySelector('[data-modpack-install]');
    openContextMenu(e.clientX, e.clientY, [
      { label: 'Открыть описание', icon: 'info', onClick: () => openModpackDetail(row.dataset.modpackOpen, row.dataset.modpackTitle || 'Сборка') },
      { label: 'Установить', icon: 'download', disabled: !btn || btn.disabled, onClick: () => { if (btn && !btn.disabled) btn.click(); } },
    ]);
  });
  if (list) list.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const row = e.target.closest('[data-modpack-open]');
    if (!row || e.target.closest('[data-modpack-install]')) return;
    e.preventDefault();
    rememberScroll();
    openModpackDetail(row.dataset.modpackOpen, row.dataset.modpackTitle || 'Сборка');
  });
  if (restore) {
    if (input) input.value = modpackListState.query || '';
    renderModpackListInto(list, modpackListState.items);
    setTimeout(() => { if (list) list.scrollTop = modpackListState.scrollTop || 0; }, 0);
  } else {
    loadModpacks('');
  }
}

function renderModpackContents(mv) {
  if (!mv) return '';
  if (mv.contentsLoading) return '<div class="inline-status">Загружаем состав сборки…</div>';
  if (mv.contentsError) return `<div class="inline-status err">Не удалось прочитать состав: ${esc(mv.contentsError)}</div>`;
  const c = mv.contents;
  if (!c) return '<div class="inline-status">Состав появится после загрузки.</div>';
  const rowFor = (it) => `<div class="mp-item">${it.icon_url ? `<img src="${esc(it.icon_url)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : `<span class="mp-ic">${icon('cube')}</span>`}<div class="mp-item-info"><b title="${esc(it.title)}">${esc(it.title)}</b><small title="${esc(it.filename)}">${esc(it.filename)}${it.version_number ? ' · ' + esc(it.version_number) : ''}</small></div></div>`;
  const group = (title, items) => items.length ? `<div class="mp-group"><div class="mp-group-title">${esc(title)} · ${items.length}</div><div class="mp-items">${items.map(rowFor).join('')}</div></div>` : '';
  let html = `<div class="mp-summary">Модов: ${c.mods.length} · Ресурспаков: ${c.resourcepacks.length} · Шейдеров: ${c.shaderpacks.length}${c.other_count ? ` · прочих файлов: ${c.other_count}` : ''}</div>`;
  html += group('Моды', c.mods) + group('Ресурспаки', c.resourcepacks) + group('Шейдеры', c.shaderpacks);
  if (c.other_count) html += `<div class="mp-note">Ещё ${c.other_count} файлов — конфиги, настройки и прочие дополнения сборки.</div>`;
  if (!c.mods.length && !c.resourcepacks.length && !c.shaderpacks.length && !c.other_count) html += '<div class="mp-note">В этой версии сборки нет дополнительных файлов.</div>';
  return html;
}

function bindModpackDetailEvents() {
  const root = $('modalRoot');
  if (!root) return;
  root.querySelectorAll('[data-modpack-back]').forEach((btn) => btn.addEventListener('click', () => openModpacksModal({ restore: true })));
  const gallery = (modpackView && modpackView.data && modpackView.data.gallery) || [];
  root.querySelectorAll('[data-modpack-gallery-idx]').forEach((b) => b.addEventListener('click', () => {
    if (!modpackView) return;
    modpackView.galleryIndex = Number(b.dataset.modpackGalleryIdx) || 0;
    renderModpackDetail();
  }));
  root.querySelectorAll('[data-modpack-gallery-step]').forEach((b) => b.addEventListener('click', () => {
    if (!modpackView || !gallery.length) return;
    const step = Number(b.dataset.modpackGalleryStep) || 0;
    modpackView.galleryIndex = ((Number(modpackView.galleryIndex) || 0) + step + gallery.length) % gallery.length;
    renderModpackDetail();
  }));
  const mainImg = root.querySelector('[data-modpack-gallery-main]');
  if (mainImg) mainImg.addEventListener('click', () => {
    if (modpackView && modpackView.data) openLightbox(mainImg.src, modpackView.data.title || 'Сборка');
  });
  const retry = $('modpackDetailRetry');
  if (retry) retry.addEventListener('click', () => { if (modpackView) openModpackDetail(modpackView.projectId, modpackView.title); });
  const sel = $('modpackVersion');
  if (sel) sel.addEventListener('change', () => {
    if (!modpackView) return;
    modpackView.selectedVersion = sel.value || null;
    modpackView.contents = null;
    modpackView.contentsError = null;
    renderModpackDetail();
    if (modpackView.selectedVersion) loadModpackContents(modpackView.projectId, modpackView.selectedVersion);
  });
  const inst = $('modpackInstallBtn');
  if (inst) inst.addEventListener('click', () => {
    if (!modpackView || !modpackView.data) return;
    installModpack(modpackView.projectId, modpackView.data.title, inst, modpackView.selectedVersion || '');
  });
}

function renderModpackDetail() {
  const mv = modpackView;
  if (!mv) return;
  const backBtn = `<button type="button" class="btn btn-ghost btn-sm modpack-detail-back" data-modpack-back>${icon('chevron-left')}<span>К сборкам</span></button>`;
  if (mv.loading) {
    openModal(`<div class="drawer-overlay" data-overlay="1"><aside class="drawer" role="dialog" aria-modal="true">
      <button type="button" class="drawer-close" data-modpack-back title="Закрыть">${icon('close')}</button>
      <div class="drawer-scroll"><div class="detail-body">${backBtn}<div class="detail-skeleton"><div class="sk-body"><div class="skeleton sk-line w60" style="height:18px;margin-bottom:10px"></div><div class="skeleton sk-line w40"></div><div class="skeleton sk-line" style="height:70px;border-radius:12px;margin-top:8px"></div><div class="skeleton sk-line w80"></div><div class="skeleton sk-line w60"></div></div></div></div></div>
    </aside></div>`);
    bindModpackDetailEvents();
    return;
  }
  if (mv.error) {
    openModal(`<div class="drawer-overlay" data-overlay="1"><aside class="drawer" role="dialog" aria-modal="true">
      <button type="button" class="drawer-close" data-modpack-back title="Закрыть">${icon('close')}</button>
      <div class="drawer-scroll"><div class="detail-body">${backBtn}<div class="empty" style="padding:50px 20px"><div class="empty-ic">${icon('warning')}</div><h3>Не удалось открыть сборку</h3><p>${esc(mv.error)}</p><div class="empty-actions"><button type="button" class="btn btn-primary btn-sm" id="modpackDetailRetry">${icon('refresh')}Повторить</button><button type="button" class="btn btn-secondary btn-sm" data-modpack-back>К сборкам</button></div></div></div></div>
    </aside></div>`);
    bindModpackDetailEvents();
    return;
  }
  const d = mv.data;
  const versions = d.versions || [];
  const selected = mv.selectedVersion || (versions[0] ? versions[0].version_id : '');
  mv.selectedVersion = selected || null;
  const v = versions.find((ver) => String(ver.version_id) === String(selected)) || null;
  const versionOpts = versions.length
    ? versions.map((ver) => `<option value="${esc(ver.version_id)}" ${String(ver.version_id) === String(selected) ? 'selected' : ''}>${ver.version_type !== 'release' ? '[' + versionTypeLabel(ver.version_type) + '] ' : ''}${esc(ver.name || ver.version_number)}${(ver.game_versions || []).length ? ' · ' + esc(ver.game_versions.slice(0, 2).join(', ')) : ''}${(ver.loaders || []).length ? ' · ' + esc(ver.loaders.join(', ')) : ''}</option>`).join('')
    : '<option value="">Нет доступных версий</option>';
  const tagsHtml = [
    `<span class="badge accent">Сборка</span>`,
    ...((d.categories || []).slice(0, 8).map((c) => `<span class="tag">${esc(c)}</span>`)),
  ].join('');
  const footNote = v ? `${v.filename} · ${fmtSize(v.size)} · ${versionTypeLabel(v.version_type)}` : 'Нет доступных файлов';
  const gallery = d.gallery || [];
  const gi = gallery.length ? clampNum(Number(mv.galleryIndex) || 0, 0, gallery.length - 1) : 0;
  mv.galleryIndex = gi;
  const gcur = gallery[gi] || null;
  let galleryHtml = '';
  if (gcur) {
    galleryHtml += `<img class="gallery-img" src="${esc(gcur.url)}" alt="${esc(gcur.title || d.title || '')}" data-modpack-gallery-main referrerpolicy="no-referrer">`;
    galleryHtml += '<div class="gallery-shade"></div>';
    if (gallery.length > 1) {
      galleryHtml += `<button type="button" class="gallery-nav prev" data-modpack-gallery-step="-1" title="Предыдущее изображение">${icon('chevron-left')}</button>
        <button type="button" class="gallery-nav next" data-modpack-gallery-step="1" title="Следующее изображение">${icon('chevron-right')}</button>
        <span class="gallery-dots">${gi + 1} / ${gallery.length}</span>`;
    }
    const cap = gcur.title || gcur.description || '';
    if (cap) galleryHtml += `<div class="gallery-caption">${esc(cap)}</div>`;
  } else {
    galleryHtml += `<div class="gallery-placeholder">${icon('catalog')}</div><div class="gallery-shade"></div>`;
  }
  const thumbsHtml = gallery.length > 1
    ? `<div class="thumbs">${gallery.map((g, idx) => `<button type="button" class="thumb ${idx === gi ? 'active' : ''}" data-modpack-gallery-idx="${idx}" title="${esc(g.title || '')}"><img src="${esc(g.thumbnail || g.url)}" alt="" loading="lazy" referrerpolicy="no-referrer"></button>`).join('')}</div>`
    : '';
  const body = `<div class="detail-body">
    ${backBtn}
    <div class="detail-head">${itemIcon({ title: d.title, icon_url: d.icon_url }, 'lg')}<div class="detail-title"><h2>${esc(d.title)}</h2><div class="detail-by">${esc(d.source_label || 'Modrinth')}${d.updated ? ' · обновлён ' + esc(fmtDate(d.updated)) : ''}${(d.loaders || []).length ? ' · ' + esc((d.loaders || []).join(', ')) : ''}</div></div></div>
    <div class="gallery modpack-gallery">${galleryHtml}</div>${thumbsHtml}
    <div class="detail-tags">${tagsHtml}</div>
    <div class="detail-stats">
      <div class="dstat"><small>Скачивания</small><b title="${fmtNum(d.downloads)}">${fmtCompact(d.downloads)}</b></div>
      <div class="dstat"><small>Версий</small><b>${esc(String(d.total_versions || versions.length))}</b></div>
      <div class="dstat"><small>Обновлён</small><b>${fmtDate(d.updated)}</b></div>
      <div class="dstat"><small>Лицензия</small><b title="${esc((d.license && d.license.name) || '—')}">${esc((d.license && d.license.name) || '—')}</b></div>
    </div>
    <div class="detail-section-title">Версия сборки</div>
    <div class="field"><select id="modpackVersion" class="select" ${versions.length ? '' : 'disabled'}>${versionOpts}</select></div>
    <div class="detail-section-title">Описание</div>
    <div class="detail-description">${sanitizeHtml(d.body_html) || '<p>Автор не добавил описание.</p>'}</div>
    <div class="detail-section-title">Состав сборки</div>
    <div id="modpackContents">${renderModpackContents(mv)}</div>
  </div>`;
  openModal(`<div class="drawer-overlay" data-overlay="1"><aside class="drawer" role="dialog" aria-modal="true" aria-label="${esc(d.title)}">
    <button type="button" class="drawer-close" data-modpack-back title="Закрыть">${icon('close')}</button>
    <div class="drawer-scroll">${body}</div>
    <div class="drawer-foot"><span class="foot-note">${esc(footNote)}</span><div class="foot-actions"><button type="button" class="btn btn-secondary btn-sm" data-modpack-back>${icon('chevron-left')}<span>К сборкам</span></button><button type="button" class="btn btn-primary btn-sm" id="modpackInstallBtn">${icon('download')}<span>Установить сборку</span></button></div></div>
  </aside></div>`);
  bindModpackDetailEvents();
}

async function loadModpackContents(projectId, versionId) {
  if (!modpackView || modpackView.projectId !== projectId) return;
  modpackView.contentsLoading = true;
  modpackView.contentsError = null;
  modpackView.contents = null;
  renderModpackDetail();
  try {
    const res = await callApi('modpack_contents', projectId, versionId || '');
    if (!modpackView || modpackView.projectId !== projectId || String(modpackView.selectedVersion || '') !== String(versionId || '')) return;
    modpackView.contents = res;
  } catch (e) {
    if (!modpackView || modpackView.projectId !== projectId || String(modpackView.selectedVersion || '') !== String(versionId || '')) return;
    modpackView.contentsError = e.message || String(e);
  } finally {
    if (modpackView && modpackView.projectId === projectId && String(modpackView.selectedVersion || '') === String(versionId || '')) {
      modpackView.contentsLoading = false;
      renderModpackDetail();
    }
  }
}

async function openModpackDetail(projectId, title) {
  if (!projectId) return;
  closeModal();
  modpackView = { projectId, title: title || 'Сборка', loading: true, error: null, data: null, selectedVersion: null, galleryIndex: 0, contents: null, contentsLoading: false, contentsError: null };
  renderModpackDetail();
  try {
    const res = await callApi('modpack_detail', projectId);
    if (!modpackView || modpackView.projectId !== projectId) return;
    modpackView.data = res.detail;
    const versions = res.detail.versions || [];
    modpackView.selectedVersion = versions.length ? versions[0].version_id : null;
    modpackView.loading = false;
    renderModpackDetail();
    if (modpackView.selectedVersion) loadModpackContents(projectId, modpackView.selectedVersion);
  } catch (e) {
    if (!modpackView || modpackView.projectId !== projectId) return;
    modpackView.loading = false;
    modpackView.error = e.message || String(e);
    renderModpackDetail();
  }
}

async function setInstancesView(view) {
  if (!['cards', 'compact', 'list'].includes(view)) view = 'cards';
  if (S.settings.instances_view === view) return;
  S.settings.instances_view = view;
  if (S.page === 'instances') renderInstances();
  try {
    const res = await callApi('save_settings', { instances_view: view });
    if (res && res.settings) S.settings = res.settings;
  } catch (e) {
    toast('Не удалось сохранить вид инстансов: ' + (e.message || String(e)), 'error', 4500);
  }
}

function instanceContextItems(inst) {
  const iid = inst.id;
  const running = !!S.running[iid];
  const launching = S.launching.has(iid);
  const items = [];
  if (running) items.push({ label: 'Остановить', icon: 'stop', danger: true, onClick: () => confirmStop(inst) });
  else items.push({
    label: launching ? 'Запуск…' : (inst.installed ? 'Играть' : 'Скачать и играть'),
    icon: 'play',
    disabled: launching,
    onClick: async () => {
      if (S.launching.has(iid)) return;
      await activateInstance(iid, { goHome: true });
      playInstance(iid);
    },
  });
  items.push({ label: 'Открыть', icon: 'chevron-right', onClick: () => openInstanceView(iid, 'mods') });
  items.push({ label: 'Настроить', icon: 'edit', onClick: () => openInstanceModal(inst) });
  items.push({ label: 'Дублировать', icon: 'layers', onClick: () => duplicateInstance(inst) });
  items.push({ label: 'Открыть папку', icon: 'folder-open', onClick: () => { callApi('open_folder', iid, '').catch((err) => toast(err.message || String(err), 'error', 5000)); } });
  items.push({ sep: true });
  items.push({ label: 'Удалить', icon: 'trash', danger: true, onClick: () => confirmDeleteInstance(inst) });
  return items;
}

function bindInstancesEvents() {
  $('btnNewInstance').addEventListener('click', () => openInstanceModal(null));
  const modpacksBtn = $('btnModpacks');
  if (modpacksBtn) modpacksBtn.addEventListener('click', openModpacksModal);
  const viewSwitch = $('instancesViewSwitch');
  if (viewSwitch) {
    viewSwitch.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-inst-view]');
      if (btn) setInstancesView(btn.dataset.instView);
    });
  }
  const grid = $('instancesGrid');
  grid.addEventListener('contextmenu', (e) => {
    const card = e.target.closest('.inst-card');
    if (!card) return;
    const inst = getInstance(card.dataset.inst);
    if (!inst) return;
    e.preventDefault();
    openContextMenu(e.clientX, e.clientY, instanceContextItems(inst));
  });
  const hero = $('hero');
  if (hero) hero.addEventListener('contextmenu', (e) => {
    const inst = getInstance(S.activeId);
    if (!inst) return;
    e.preventDefault();
    openContextMenu(e.clientX, e.clientY, instanceContextItems(inst));
  });

  grid.addEventListener('click', async (e) => {
    const card = e.target.closest('.inst-card');
    if (!card) return;
    const iid = card.dataset.inst;
    const inst = getInstance(iid);
    if (!inst) return;
    const action = e.target.closest('[data-action]');
    if (action) {
      e.stopPropagation();
      const a = action.dataset.action;
      if (a === 'stop') confirmStop(inst);
      else if (a === 'edit') openInstanceModal(inst);
      else if (a === 'duplicate') duplicateInstance(inst);
      else if (a === 'delete') confirmDeleteInstance(inst);
      else if (a === 'open') openInstanceView(iid, 'mods');
      else if (a === 'play') {
        if (S.launching.has(iid)) return;
        await activateInstance(iid, { goHome: true });
        playInstance(iid);
      }
      return;
    }
    openInstanceView(iid, 'mods');
  });

  grid.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const card = e.target.closest('.inst-card');
    if (!card || e.target.closest('button')) return;
    e.preventDefault();
    openInstanceView(card.dataset.inst, 'mods');
  });

  const view = $('instancesView');
  if (!view) return;

  view.addEventListener('click', async (e) => {
    const v = S.instanceView;
    if (!v) return;
    const inst = getInstance(v.id);
    if (!inst) return;

    const tabBtn = e.target.closest('[data-iv-tab]');
    if (tabBtn) {
      v.tab = tabBtn.dataset.ivTab;
      renderInstances();
      return;
    }
    const act = e.target.closest('[data-iv-action]');
    if (act) {
      const action = act.dataset.ivAction;
      const tab = act.dataset.kind || v.tab || 'mods';
      if (action === 'sort-dir') {
        S.content.sortDir = S.content.sortDir === 'desc' ? 'asc' : 'desc';
        renderInstances();
        return;
      }
      if (action === 'back') {
        S.instanceView = null;
        renderInstances();
      } else if (action === 'refresh') {
        loadInstanceView(true, tab);
      } else if (action === 'edit') {
        openInstanceModal(inst);
      } else if (action === 'log') {
        openLogModal();
      } else if (action === 'updates') {
        openUpdatesModal(inst);
      } else if (action === 'deps') {
        openUpdatesModal(inst, 'dependencies');
      } else if (action === 'clear-category') {
        S.content.category = 'all';
        renderInstances();
      } else if (action === 'recognize') {
        loadInstanceView(true, tab);
      } else if (action === 'folder') {
        try { await callApi('open_folder', inst.id, tab); }
        catch (err) { toast(err.message || String(err), 'error', 5000); }
      } else if (action === 'catalog') {
        S.catalog.type = KIND_TO_TYPE[tab] || 'mod';
        S.catalog.source = 'modrinth';
        navigate('catalog');
      } else if (action === 'stop') {
        confirmStop(inst);
      } else if (action === 'play') {
        if (!S.launching.has(inst.id)) playInstance(inst.id);
      }
      return;
    }

    const rowAct = e.target.closest('[data-c-action]');
    if (rowAct && rowAct.dataset.cAction !== 'toggle') {
      const row = rowAct.closest('.content-row');
      if (!row) return;
      const items = (v.data && v.data.groups && v.data.groups[v.tab || 'mods']) || [];
      const item = items.find((x) => x.filename === row.dataset.filename && x.kind === row.dataset.kind);
      if (!item) return;
      if (rowAct.dataset.cAction === 'delete') deleteViewContent(item);
      else if (rowAct.dataset.cAction === 'open' && item.url) openUrl(item.url);
    }
  });

  view.addEventListener('contextmenu', (e) => {
    const row = e.target.closest('.inst-view-list .content-row');
    const v = S.instanceView;
    if (!row || !v) return;
    const items = (v.data && v.data.groups && v.data.groups[v.tab || 'mods']) || [];
    const item = items.find((x) => x.filename === row.dataset.filename && x.kind === row.dataset.kind);
    if (!item) return;
    e.preventDefault();
    const menu = [];
    const cb = row.querySelector('input[data-c-action="toggle"]');
    if (cb) menu.push({ label: item.enabled ? 'Отключить' : 'Включить', icon: item.enabled ? 'close' : 'check', onClick: () => cb.click() });
    if (item.url) menu.push({ label: 'Открыть страницу проекта', icon: 'external', onClick: () => openUrl(item.url) });
    menu.push({ sep: true });
    menu.push({ label: 'Удалить', icon: 'trash', danger: true, onClick: () => deleteViewContent(item) });
    openContextMenu(e.clientX, e.clientY, menu);
  });

  view.addEventListener('change', (e) => {
    if (e.target.id === 'instCategoryFilter') { S.content.category = e.target.value || 'all'; renderInstances(); return; }
    if (e.target.id === 'instSort') { S.content.sort = e.target.value || 'name'; renderInstances(); return; }
    const input = e.target.closest('.inst-view-list input[data-c-action="toggle"]');
    if (!input) return;
    const row = input.closest('.content-row');
    if (!row) return;
    toggleViewContent(row, input);
  });

  const modalRoot = $('modalRoot');
  if (modalRoot) {
    modalRoot.addEventListener('click', (e) => {
      const act = e.target.closest('[data-upd-action]');
      if (!act) return;
      if (act.dataset.updAction === 'retry') startUpdatesCheck();
      else if (act.dataset.updAction === 'install') applySelectedUpdates();
    });
    modalRoot.addEventListener('change', (e) => {
      const cb = e.target.closest('input[data-upd-kind]');
      if (!cb || !S.updates) return;
      const kind = cb.dataset.updKind;
      const pid = cb.dataset.updPid || '';
      if (kind === 'update') {
        if (cb.checked) S.updates.selectedUpdates.add(pid);
        else S.updates.selectedUpdates.delete(pid);
      } else if (kind === 'dep') {
        const key = `${pid}|${cb.dataset.updState || 'missing'}`;
        if (cb.checked) S.updates.selectedDeps.add(key);
        else S.updates.selectedDeps.delete(key);
      }
      updateInstallSummary();
    });
  }
}
