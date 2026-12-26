function instCardHtml(inst) {
  const counts = inst.counts || { mods: 0, resourcepacks: 0, shaderpacks: 0 };
  const total = (counts.mods || 0) + (counts.resourcepacks || 0) + (counts.shaderpacks || 0);
  const running = !!S.running[inst.id];
  const launching = S.launching.has(inst.id);
  const active = inst.id === S.activeId;
  const expanded = S.expandedInst === inst.id;
  const ac = inst.accent || '#9be564';
  let btn;
  if (running) btn = `<button type="button" class="btn btn-secondary" data-action="stop">${icon('stop')}<span>Остановить</span></button>`;
  else if (launching) btn = `<button type="button" class="btn btn-primary" data-action="play" disabled><span class="spinner" style="width:12px;height:12px;border-color:rgba(13,27,10,.25);border-top-color:#0d1b0a"></span><span>Запуск…</span></button>`;
  else btn = `<button type="button" class="btn btn-primary" data-action="play">${icon('play')}<span>${inst.installed ? 'Играть' : 'Скачать'}</span></button>`;
  return `<article class="inst-card ${active ? 'active' : ''} ${expanded ? 'expanded' : ''}" data-inst="${esc(inst.id)}" style="--inst-accent:${esc(ac)}" tabindex="0">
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
      <button type="button" class="btn btn-secondary btn-sm btn-content ${expanded ? 'open' : ''}" data-action="content" title="Показать моды, ресурспаки и шейдеры этого инстанса">${icon('layers')}<span>Содержимое${total ? ' · ' + total : ''}</span>${icon('chevron', 'chev')}</button>
      <button type="button" class="icon-btn" data-action="edit" title="Изменить настройки инстанса">${icon('edit')}</button>
      <button type="button" class="icon-btn" data-action="duplicate" title="Создать копию настроек (без файлов)">${icon('layers')}</button>
      <button type="button" class="icon-btn" data-action="delete" title="Удалить инстанс">${icon('trash')}</button>
    </div>
    ${expanded ? renderInstContent(inst) : ''}
  </article>`;
}

function renderInstContent(inst) {
  const iid = inst.id;
  const st = S.instContent[iid] || { data: null, tab: 'mods', loading: false, error: null };
  const tab = ['mods', 'resourcepacks', 'shaderpacks'].includes(st.tab) ? st.tab : 'mods';
  const data = st.data;
  const counts = data && data.counts ? data.counts : { mods: 0, resourcepacks: 0, shaderpacks: 0 };
  const head = `<div class="inst-content-head">
      <div class="chips">
        <button type="button" class="chip ${tab === 'mods' ? 'active' : ''}" data-ic-tab="mods">Моды <b>${counts.mods || 0}</b></button>
        <button type="button" class="chip ${tab === 'resourcepacks' ? 'active' : ''}" data-ic-tab="resourcepacks">Ресурспаки <b>${counts.resourcepacks || 0}</b></button>
        <button type="button" class="chip ${tab === 'shaderpacks' ? 'active' : ''}" data-ic-tab="shaderpacks">Шейдеры <b>${counts.shaderpacks || 0}</b></button>
      </div>
      <div class="toolbar-actions">
        <button type="button" class="btn btn-ghost btn-sm icon-btn" data-ic-action="refresh" title="Обновить список">${icon('refresh')}</button>
        <button type="button" class="btn btn-secondary btn-sm" data-ic-action="folder" data-kind="${tab}">${icon('folder-open')}<span>Открыть папку</span></button>
        <button type="button" class="btn btn-primary btn-sm" data-ic-action="catalog" data-kind="${tab}">${icon('catalog')}<span>Каталог для инстанса</span></button>
      </div>
    </div>`;
  let body;
  if (st.loading) {
    body = `<div class="inst-content-body"><div class="content-row inst-content-skeleton"><div class="skeleton" style="width:26px;height:26px;border-radius:4px"></div><div style="flex:1"><div class="skeleton sk-line w60" style="margin-bottom:5px"></div><div class="skeleton sk-line w40"></div></div></div><div class="content-row inst-content-skeleton"><div class="skeleton" style="width:26px;height:26px;border-radius:4px"></div><div style="flex:1"><div class="skeleton sk-line w60" style="margin-bottom:5px"></div><div class="skeleton sk-line w40"></div></div></div></div>`;
  } else if (st.error) {
    body = `<div class="inst-content-empty"><b>Не удалось загрузить содержимое</b><span>${esc(st.error)}</span><div class="empty-actions"><button type="button" class="btn btn-secondary btn-sm" data-ic-action="refresh">${icon('refresh')}Повторить</button></div></div>`;
  } else if (!data) {
    body = `<div class="inst-content-empty"><span>Загрузка…</span></div>`;
  } else {
    const items = (data.groups && data.groups[tab]) || [];
    if (!items.length) {
      let text;
      if (tab === 'mods' && inst.loader === 'vanilla') text = '<b>Моды в Vanilla не загрузятся.</b><span>Создайте инстанс Fabric, Forge, NeoForge или Quilt — каталог подберёт совместимые версии.</span>';
      else if (tab === 'shaderpacks' && inst.loader === 'vanilla') text = '<b>Шейдеры требуют Iris.</b><span>Нужен инстанс Fabric или NeoForge — Iris установится автоматически.</span>';
      else text = `<b>Пока пусто.</b><span>${tab === 'mods' ? 'Установите мод из каталога — обязательные зависимости скачаются сами.' : tab === 'resourcepacks' ? 'Установите ресурспак из каталога или скопируйте .zip в папку resourcepacks.' : 'Установите шейдер из каталога — Iris и Sodium подтянутся автоматически.'}</span>`;
      body = `<div class="inst-content-empty">${text}<div class="empty-actions"><button type="button" class="btn btn-secondary btn-sm" data-ic-action="catalog" data-kind="${tab}">${icon('catalog')}Открыть каталог</button><button type="button" class="btn btn-ghost btn-sm" data-ic-action="folder" data-kind="${tab}">${icon('folder')}Папка</button></div></div>`;
    } else {
      body = `<div class="inst-content-body">${items.map((it) => contentRowHtml(it, tab)).join('')}</div>`;
    }
  }
  const notice = S.running[iid] ? `<div class="notice warn">${icon('warning')}<div style="flex:1">Minecraft запущен — изменения применятся после перезапуска игры.</div></div>` : '';
  return `<div class="inst-content" data-inst-content="${esc(iid)}">${head}${notice}${body}</div>`;
}

function applyInstContent(iid, res) {
  const prev = S.instContent[iid] || { tab: 'mods' };
  S.instContent[iid] = { data: res, tab: prev.tab || 'mods', loading: false, error: null };
  if (S.activeId === iid) {
    S.content.data = res;
    setInstalledFromContent(res);
  }
}

async function loadInstContent(iid, force = false, tabOverride = null) {
  const prev = S.instContent[iid] || { data: null, tab: 'mods', loading: false, error: null };
  if (!force && prev.data) return;
  const tab = tabOverride || prev.tab || 'mods';
  S.instContent[iid] = { data: prev.data || null, tab, loading: true, error: null };
  if (S.expandedInst === iid && S.page === 'instances') renderInstances();
  try {
    const res = await callApi('get_content', iid);
    S.instContent[iid] = { data: res, tab, loading: false, error: null };
    if (S.activeId === iid) {
      S.content.data = res;
      S.content.tab = tab;
      setInstalledFromContent(res);
    }
  } catch (e) {
    S.instContent[iid] = { data: null, tab, loading: false, error: e.message || String(e) };
  }
  if (S.expandedInst === iid && S.page === 'instances') renderInstances();
}

async function openInstanceContent(iid, tab = null) {
  if (!iid || !getInstance(iid)) return;
  const prev = S.instContent[iid] || {};
  S.expandedInst = iid;
  S.instContent[iid] = { data: null, tab: tab || prev.tab || 'mods', loading: true, error: null };
  if (S.page !== 'instances') navigate('instances'); else renderInstances();
  await loadInstContent(iid, true, tab || prev.tab || 'mods');
  if (S.page === 'instances') {
    const card = document.querySelector(`.inst-card[data-inst="${iid}"]`);
    if (card && card.scrollIntoView) card.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }
}

async function toggleInstContent(iid, row, input) {
  const kind = row.dataset.kind;
  const filename = row.dataset.filename;
  const title = row.dataset.title || filename;
  const enabled = input.checked;
  input.disabled = true;
  try {
    const res = await callApi('set_content_enabled', iid, kind, filename, enabled);
    applyInstContent(iid, res);
    renderInstances();
    toast(enabled ? `«${title}» включён` : `«${title}» отключён`, 'success', 2200);
  } catch (e) {
    input.checked = !enabled;
    input.disabled = false;
    toast(e.message || String(e), 'error', 6000);
  }
}

function deleteInstContent(iid, item) {
  const inst = getInstance(iid);
  if (!inst) return;
  confirmAction({
    title: 'Удалить файл?',
    message: `<b>${esc(item.title)}</b><br><span style="color:var(--muted);font-size:11px">${esc(item.actual_name)}</span><br><br>Файл будет удалён из папки <b>${esc(item.kind)}</b> инстанса «${esc(inst.name)}».`,
    confirmLabel: 'Удалить файл',
    danger: true,
    onConfirm: async () => {
      const res = await callApi('delete_content', iid, item.kind, item.filename);
      applyInstContent(iid, res);
      await refreshState({ notify: false });
      if (S.page === 'instances') renderInstances();
      toast('Файл удалён', 'success', 2400);
    },
  });
}

function renderInstances() {
  const grid = $('instancesGrid');
  const empty = $('instancesEmpty');
  if (!grid || !empty) return;
  if (!S.instances.length) {
    grid.innerHTML = '';
    empty.classList.remove('hidden');
    S.expandedInst = null;
    S.instContent = {};
    return;
  }
  empty.classList.add('hidden');
  if (S.expandedInst && !S.instances.some((i) => i.id === S.expandedInst)) {
    S.expandedInst = null;
  }
  grid.innerHTML = S.instances.map(instCardHtml).join('');
  wireImages(grid);
  if (S.expandedInst && !S.instContent[S.expandedInst]) {
    const iid = S.expandedInst;
    S.instContent[iid] = { data: null, tab: 'mods', loading: false, error: null };
    loadInstContent(iid, true);
  }
}

