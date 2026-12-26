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
      <div class="inst-ic">${icon('cube')}</div>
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
      <button type="button" class="btn btn-secondary btn-sm" data-action="open">${icon('arrow')}<span>Открыть</span></button>
      <button type="button" class="icon-btn" data-action="edit" title="Изменить настройки инстанса">${icon('edit')}</button>
      <button type="button" class="icon-btn" data-action="duplicate" title="Создать копию настроек (без файлов)">${icon('layers')}</button>
      <button type="button" class="icon-btn" data-action="delete" title="Удалить инстанс">${icon('trash')}</button>
    </div>
  </article>`;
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
      <div class="toolbar-actions">
        <button type="button" class="btn btn-ghost btn-sm icon-btn" data-iv-action="refresh" title="Обновить список">${icon('refresh')}</button>
        <button type="button" class="btn btn-ghost btn-sm icon-btn" data-iv-action="edit" title="Изменить настройки инстанса">${icon('edit')}</button>
        <button type="button" class="btn btn-ghost btn-sm icon-btn" data-iv-action="log" title="Лог игры">${icon('terminal')}</button>
        <button type="button" class="btn btn-secondary btn-sm" data-iv-action="folder" data-kind="${tab}">${icon('folder-open')}<span>Открыть папку</span></button>
        <button type="button" class="btn btn-primary btn-sm" data-iv-action="catalog" data-kind="${tab}">${icon('catalog')}<span>Каталог</span></button>
      </div>
    </div>`;

  const notice = running ? `<div class="notice warn">${icon('warning')}<div style="flex:1">Minecraft запущен — включение, отключение и удаление файлов применятся после перезапуска игры.</div></div>` : '';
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
    } else {
      body = `<div class="content-list inst-view-list">${items.map((it) => contentRowHtml(it, tab)).join('')}</div>`;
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
      <div class="inst-thumb"><img src="assets/block.png" alt=""></div>
      <div class="inst-main">
        <div class="inst-title-line"><h2>${esc(inst.name)}</h2><div class="hero-badges">${badges}</div></div>
        <p class="hero-desc">${esc(inst.game_dir || '')}</p>
        <div class="hero-status">${icon('clock')}<span>Наиграно: ${esc(fmtPlayTime(inst.play_time_seconds))}${inst.last_played ? ' · последний запуск ' + esc(timeAgo(inst.last_played)) : ' · ещё не запускался'}</span></div>
      </div>
      <div class="hero-cta">${playBtn}</div>
    </div>
    ${tabsBar}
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
  if (force) v.data = null;
  if (S.page === 'instances') renderInstances();
  try {
    const res = await callApi('get_content', iid);
    if (!S.instanceView || S.instanceView.id !== iid) return;
    S.instanceView = { id: iid, tab: S.instanceView.tab || useTab, data: res, loading: false, error: null };
    if (S.activeId === iid) {
      S.content.data = res;
      S.content.tab = S.instanceView.tab;
      setInstalledFromContent(res);
    }
  } catch (e) {
    if (S.instanceView && S.instanceView.id === iid) {
      S.instanceView.loading = false;
      S.instanceView.data = null;
      S.instanceView.error = e.message || String(e);
    }
  }
  if (S.page === 'instances') renderInstances();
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
  S.instanceView = { id: iid, tab: ['mods', 'resourcepacks', 'shaderpacks'].includes(tab) ? tab : 'mods', data: null, loading: true, error: null };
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

