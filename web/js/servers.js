/* Мини-Лаунчер — серверы: несколько серверов, каталог, игроки, RCON-консоль */
'use strict';

const SV = {
  servers: [], loaded: false, selectedId: '', server: null,
  content: { items: [], active_resourcepack: '', mods_supported: true, counts: { mods: 0, resourcepacks: 0 } },
  tab: 'overview', busy: false, error: '', msg: '',
  catalog: {
    mods: { query: '', items: [], note: '', loaded: false, loading: false, total: 0, installing: '' },
    resourcepacks: { query: '', items: [], note: '', loaded: false, loading: false, total: 0, installing: '' },
  },
  moderation: null, modLoading: false, console: [], versions: null, logTimer: null,
  properties: null, propsLoading: false, propsSaving: false,
  backups: { items: [], dir: '', loading: false, creating: false, busyFile: '' },
  detail: null,
};
S.servers = SV;

const SV_TABS = ['overview', 'mods', 'resourcepacks', 'players', 'properties', 'backups', 'console'];
const SV_COMMON_PROPS = ['motd', 'server-port', 'gamemode', 'difficulty', 'max-players', 'view-distance', 'simulation-distance', 'spawn-protection', 'level-name', 'level-seed', 'pvp', 'online-mode', 'white-list', 'enforce-whitelist', 'allow-nether', 'allow-flight', 'enable-command-block', 'hardcore'];

function svSetMsg(text, type = '') {
  SV.msg = text || '';
  const el = $('srvMsg');
  if (el) { el.textContent = text || ''; el.className = `inline-status${type ? ' ' + type : ''}`; }
}

function svCurrentId() {
  return SV.selectedId || '';
}

function svCurrent() {
  return SV.servers.find((s) => s.id === SV.selectedId) || SV.server || null;
}

async function svCopy(text, okMessage) {
  const value = String(text || '');
  if (!value) { toast('Нечего копировать', 'warn'); return; }
  let ok = false;
  try { await navigator.clipboard.writeText(value); ok = true; } catch (_) { ok = false; }
  if (!ok) {
    try {
      const ta = document.createElement('textarea');
      ta.value = value; ta.style.position = 'fixed'; ta.style.left = '-9999px';
      document.body.appendChild(ta); ta.select(); ok = document.execCommand('copy'); ta.remove();
    } catch (_) { ok = false; }
  }
  toast(ok ? okMessage : 'Не удалось скопировать: ' + value, ok ? 'success' : 'warn', ok ? 3200 : 6000);
}

function svInviteText(s) {
  const lines = [
    'Заходи на мой локальный сервер Minecraft!',
    `Сервер: ${s.name}`,
    `Адрес: ${s.connect_address || '—'}`,
    `Версия: ${s.mc_version} · ${s.kind_label}`,
    'Сервер работает, пока включён мой ПК и лаунчер держит его запущенным.',
  ];
  if (s.kind_label === 'Fabric') lines.push('Нужен Fabric той же версии; моды сервера подгружаются с сервера.');
  if (s.active_resourcepack) lines.push(`Ресурспак: ${s.active_resourcepack} (скачается автоматически при входе, пока открыт лаунчер).`);
  if (s.radmin_found) lines.push('Подключение через Radmin VPN — установи Radmin VPN и войди в ту же сеть.');
  else lines.push('Подключение по локальной сети или через Radmin VPN; из интернета нужен Radmin VPN или проброс порта.');
  return lines.join('\n');
}

/* ---------- список серверов ---------- */
function svRenderList() {
  const list = $('srvList');
  if (!list) return;
  if (!SV.servers.length) {
    list.innerHTML = '';
    $('srvEmpty')?.classList.remove('hidden');
    $('srvDetail')?.classList.add('hidden');
    return;
  }
  $('srvEmpty')?.classList.add('hidden');
  list.innerHTML = SV.servers.map((s) => {
    const state = s.running ? 'running' : s.prepared ? 'ready' : 'idle';
    const stateText = s.running ? 'работает' : s.prepared ? 'готов' : 'не подготовлен';
    return `<button type="button" class="sv-srv-btn${s.id === SV.selectedId ? ' active' : ''}" data-srv-id="${esc(s.id)}" title="${esc(s.name)}">
      <span class="sv-srv-ic">${icon('server')}</span>
      <span class="sv-srv-btn-main"><b>${esc(s.name)}</b><small>${esc(s.mc_version)} · ${esc(s.kind_label)} · :${s.port}</small><em><i class="sv-dot ${state}"></i>${stateText}</em></span>
    </button>`;
  }).join('');
}

function svApplyOverview(s) {
  SV.server = s;
  const idx = SV.servers.findIndex((x) => x.id === s.id);
  if (idx >= 0) SV.servers[idx] = s; else SV.servers.push(s);
  svRenderHeader();
  if (SV.tab === 'overview') svFillOverview();
}

function svRenderHeader() {
  const s = svCurrent();
  if (!s) return;
  $('srvDetail')?.classList.remove('hidden');
  $('srvName').textContent = s.name;
  const badge = $('srvStateBadge');
  if (badge) {
    badge.textContent = s.running ? `работает · PID ${s.pid}` : s.prepared ? 'подготовлен' : 'не подготовлен';
    badge.className = `badge ${s.running ? 'accent' : s.prepared ? 'amber' : 'line'}`;
  }
  const meta = $('srvMeta');
  if (meta) meta.innerHTML = `<span class="badge line">${esc(s.kind_label)} · ${esc(s.mc_version)}</span><span>порт ${s.port}</span><span>${s.memory_mb} МБ</span><span>${s.connect_address ? esc(s.connect_address) : 'адрес не определён'}</span>`;
  const modsCount = $('srvModsCount'); if (modsCount) modsCount.textContent = String(SV.content.counts.mods || 0);
  const rpCount = $('srvRpCount'); if (rpCount) rpCount.textContent = String(SV.content.counts.resourcepacks || 0);
  document.querySelectorAll('#page-servers [data-srv-panel]').forEach((p) => p.classList.toggle('hidden', p.dataset.srvPanel !== SV.tab));
  document.querySelectorAll('#srvTabs .sv-tab').forEach((b) => b.classList.toggle('active', b.dataset.srvTab === SV.tab));
}

function svFillOverview() {
  const s = svCurrent();
  if (!s) return;
  const active = document.activeElement;
  const setVal = (id, val) => { const el = $(id); if (el && active !== el) el.value = val; };
  setVal('srvNameInput', s.name || '');
  setVal('srvPort', s.port || 25565);
  setVal('srvMemory', s.memory_mb || 2048);
  const eula = $('srvEula'); if (eula && active !== eula) eula.checked = !!s.eula_accepted;
  const kind = $('srvKindBadge'); if (kind) kind.textContent = `${s.kind_label} · ${s.mc_version}`;
  const sub = $('srvSub'); if (sub) sub.textContent = `${s.name} · Minecraft ${s.mc_version} · ${s.kind_label}`;
  const note = $('srvNote'); if (note) note.textContent = s.note || '';
  const dot = $('srvDot'); if (dot) dot.className = `sv-dot ${s.running ? 'running' : s.prepared ? 'ready' : 'idle'}`;
  const addr = $('srvAddress'); if (addr) addr.textContent = s.connect_address || '—';
  const addrStatus = $('srvAddrStatus');
  if (addrStatus) addrStatus.textContent = s.running ? `Работает локально на порту ${s.port} · пока включён ПК` : s.prepared ? 'Подготовлен — можно запускать на этом ПК' : 'Сначала подготовьте сервер';
  const addrNote = $('srvAddrNote');
  if (addrNote) {
    if (!s.connect_host) addrNote.textContent = 'Локальный сетевой адрес не найден. Включите локальную сеть или Radmin VPN и обновите страницу.';
    else if (!s.radmin_found) addrNote.textContent = `Radmin VPN не обнаружен — показан локальный IP ${s.connect_host}. Он работает только в вашей сети; для игры через интернет установите Radmin VPN или настройте проброс порта на роутере.`;
    else addrNote.textContent = `Адрес Radmin VPN: ${s.connect_host}:${s.port}. Друг должен быть в той же сети Radmin; это не публичный адрес. Сервер работает, пока включён этот ПК.`;
  }
  const disabled = SV.busy;
  if ($('btnSrvSave')) $('btnSrvSave').disabled = disabled || !s.id;
  if ($('btnSrvPrepare')) $('btnSrvPrepare').disabled = disabled || !s.id || s.running;
  if ($('btnSrvStart')) $('btnSrvStart').disabled = disabled || !s.id || s.running || !s.prepared;
  if ($('btnSrvStop')) { $('btnSrvStop').classList.toggle('hidden', !s.running); $('btnSrvStop').disabled = disabled || !s.running; }
  if ($('btnSrvCopy')) $('btnSrvCopy').disabled = !s.connect_address;
  if ($('btnSrvInvite')) $('btnSrvInvite').disabled = !s.connect_address;
  const logSub = $('srvLogSub'); if (logSub) logSub.textContent = s.log_path || 'Файл ещё не создан';
}

async function svLoadList(opts = {}) {
  try {
    const res = await callApi('get_servers_state');
    SV.servers = res.servers || [];
    SV.loaded = true;
    if (SV.selectedId && !SV.servers.some((s) => s.id === SV.selectedId)) SV.selectedId = '';
    if (!SV.selectedId && SV.servers.length) SV.selectedId = SV.servers[0].id;
    svRenderList();
    if (SV.selectedId) await svLoadSelected({ keepTab: true });
    else { $('srvDetail')?.classList.add('hidden'); }
  } catch (e) {
    if (!opts.silent) toast(e.message || String(e), 'error');
  }
}

async function svLoadSelected(opts = {}) {
  const id = svCurrentId();
  if (!id) return;
  try {
    const res = await callApi('get_servers_state', id);
    if (res.server) svApplyOverview(res.server);
    await svLoadContent();
    svRenderHeader();
    svFillOverview();
    await svEnsureTabData(opts.keepTab ? null : SV.tab);
    svRenderList();
  } catch (e) {
    if (!opts.silent) toast(e.message || String(e), 'error');
  }
}

async function svLoadContent() {
  const id = svCurrentId();
  if (!id) return;
  try {
    const res = await callApi('list_server_content', id);
    SV.content = { items: res.items || [], active_resourcepack: res.active_resourcepack || '', mods_supported: !!res.mods_supported, counts: res.counts || { mods: 0, resourcepacks: 0 } };
  } catch (e) { SV.content = { items: [], active_resourcepack: '', mods_supported: true, counts: { mods: 0, resourcepacks: 0 } }; }
  const mc = $('srvModsCount'); if (mc) mc.textContent = String(SV.content.counts.mods || 0);
  const rc = $('srvRpCount'); if (rc) rc.textContent = String(SV.content.counts.resourcepacks || 0);
}

async function svEnsureTabData(tab) {
  const id = svCurrentId();
  if (!id) return;
  if (tab === 'overview' || tab === null && SV.tab === 'overview') await svLoadLog();
  if (tab === 'players' || tab === null && SV.tab === 'players') await svLoadModeration();
  if (tab === 'properties' || tab === null && SV.tab === 'properties') await svLoadProperties();
  if (tab === 'backups' || tab === null && SV.tab === 'backups') await svLoadBackups();
  if (tab === 'mods' || tab === 'resourcepacks') {
    svRenderCatalog(tab);
    const c = SV.catalog[tab];
    if (!c.loaded && !c.loading && (tab !== 'mods' || SV.content.mods_supported)) await svSearchCatalog(tab, true);
  } else if (tab === null && (SV.tab === 'mods' || SV.tab === 'resourcepacks')) {
    svRenderCatalog(SV.tab);
  }
}

async function refreshServersOverview(opts = {}) {
  if (S.page !== 'servers' || SV.busy) return;
  try {
    const res = await rawApi('get_servers_state');
    if (!res || res.ok === false) return;
    SV.servers = res.servers || [];
    if (SV.selectedId && !SV.servers.some((s) => s.id === SV.selectedId)) SV.selectedId = '';
    if (!SV.selectedId && SV.servers.length) SV.selectedId = SV.servers[0].id;
    svRenderList();
    if (!SV.selectedId) { $('srvDetail')?.classList.add('hidden'); return; }
    const one = await rawApi('get_servers_state', SV.selectedId);
    if (one && one.ok) { SV.server = one.server; const i = SV.servers.findIndex((s) => s.id === one.server.id); if (i >= 0) SV.servers[i] = one.server; }
    svRenderHeader();
    if (SV.tab === 'overview') { svFillOverview(); await svLoadLog(); }
    if (SV.tab === 'players') await svLoadModeration();
    if (SV.tab === 'console') svUpdateRconBadge();
  } catch (_) { /* тихо: следующий опрос повторит */ }
}

async function enterServers() {
  if (!SV.loaded) await svLoadList();
  else { svRenderList(); if (SV.selectedId) await svLoadSelected({ keepTab: true }); }
}

/* ---------- создание сервера ---------- */
async function svOpenCreateModal() {
  closeModal();
  let versions = [];
  try {
    if (!SV.versions) {
      const res = await callApi('get_minecraft_versions');
      SV.versions = res.versions || [];
    }
    versions = SV.versions.filter((v) => v.type === 'release').slice(0, 80);
  } catch (_) { versions = []; }
  const preferred = ['1.21.11', '1.21.1', '1.21', '1.20.4', '1.20.1', '1.19.4', '1.18.2', '1.16.5', '1.12.2'];
  const ids = new Set(versions.map((v) => v.id));
  const opts = [...preferred.filter((x) => ids.has(x)), ...versions.map((v) => v.id).filter((x) => !preferred.includes(x))];
  if (!opts.length) preferred.forEach((x) => opts.push(x));
  const defaultVersion = opts.includes('1.21.11') ? '1.21.11' : opts[0];
  openModal(`<div class="overlay" data-overlay="1"><div class="modal sv-create-modal" role="dialog" aria-modal="true">
    <div class="modal-head"><div><h3>Новый локальный сервер</h3><p>Сервер на этом ПК со своими модами, ресурспаками и игроками</p></div><button type="button" class="modal-close" data-close-modal>${icon('close')}</button></div>
    <div class="modal-body">
      <div class="field"><label for="svNewName">Название</label><input type="text" id="svNewName" class="input" maxlength="48" placeholder="Например, Сервер для друзей"></div>
      <div class="sv-grid">
        <div class="field"><label for="svNewVersion">Версия Minecraft</label><select id="svNewVersion" class="select">${opts.map((v) => `<option value="${esc(v)}"${v === defaultVersion ? ' selected' : ''}>${esc(v)}</option>`).join('')}</select></div>
        <div class="field"><label for="svNewLoader">Сервер</label><select id="svNewLoader" class="select"><option value="fabric">Fabric (с модами)</option><option value="vanilla">Vanilla (без модов)</option></select></div>
      </div>
      <div class="sv-grid">
        <div class="field"><label for="svNewPort">Порт (пусто — подобрать)</label><input type="number" id="svNewPort" class="input" min="1024" max="65535" step="1" placeholder="авто"></div>
        <div class="field"><label for="svNewMemory">Память, МБ</label><input type="number" id="svNewMemory" class="input" min="512" max="32768" step="256" value="2048"></div>
      </div>
      <div class="note-line">${icon('info')}<span>Сервер локальный: запускается на этом ПК, пока он включён, и не получает публичный адрес. Друзья заходят по локальной сети или Radmin VPN. Fabric-сервер позволяет добавлять моды и ресурспаки из каталога; пароль RCON и порт консоли лаунчер создаст сам.</span></div>
      <div id="svNewError" class="inline-status err"></div>
    </div>
    <div class="modal-foot"><button type="button" class="btn btn-secondary" data-close-modal>Отмена</button><button type="button" class="btn btn-primary" id="btnSvNewCreate">Создать сервер</button></div>
  </div></div>`);
  const btn = $('btnSvNewCreate');
  btn.addEventListener('click', async () => {
    if (btn.disabled) return;
    const payload = {
      name: $('svNewName').value.trim(),
      mc_version: $('svNewVersion').value,
      loader: $('svNewLoader').value,
      memory_mb: Number($('svNewMemory').value) || 2048,
    };
    const port = Number($('svNewPort').value);
    if (port) payload.port = port;
    const err = $('svNewError');
    if (!payload.name) { err.textContent = 'Укажите название сервера'; return; }
    btn.disabled = true; btn.textContent = 'Создаю…';
    try {
      const res = await callApi('create_server', payload);
      closeModal();
      SV.servers = res.servers || [];
      SV.selectedId = res.server.id;
      SV.tab = 'overview';
      await svLoadList();
      toast(`Сервер «${res.server.name}» создан`, 'success');
    } catch (e) {
      err.textContent = e.message || String(e);
      btn.disabled = false; btn.textContent = 'Создать сервер';
    }
  });
  setTimeout(() => $('svNewName')?.focus(), 30);
}

/* ---------- обзор ---------- */
async function svLoadLog() {
  const id = svCurrentId();
  if (!id || S.page !== 'servers') return;
  try {
    const res = await callApi('get_server_log', id, 160);
    const pre = $('srvLog');
    if (!pre) return;
    const text = res.text || '';
    pre.textContent = text || 'Сервер ещё не запускался.';
    if (res.path) { const sub = $('srvLogSub'); if (sub) sub.textContent = res.path; }
    if (text) pre.scrollTop = pre.scrollHeight;
  } catch (_) { /* не критично */ }
}

async function svSave() {
  const id = svCurrentId();
  if (!id) return;
  const payload = {
    name: $('srvNameInput').value.trim(),
    port: Number($('srvPort').value),
    memory_mb: Number($('srvMemory').value),
    eula_accepted: $('srvEula').checked,
  };
  svSetMsg('Сохранение…');
  try {
    const res = await callApi('update_server', id, payload);
    svApplyOverview(res.server);
    await svLoadList();
    svSetMsg('Настройки сохранены', 'ok');
  } catch (e) { svSetMsg(e.message || String(e), 'err'); }
}

async function svPrepare() {
  const id = svCurrentId();
  if (!id) return;
  if (!$('srvEula').checked) { svSetMsg('Отметьте согласие с EULA, чтобы подготовить сервер', 'err'); return; }
  SV.busy = true; svSetMsg('Подготовка сервера…'); svFillOverview();
  try {
    const res = await callApi('prepare_server', id, { accept_eula: true, port: Number($('srvPort').value), memory_mb: Number($('srvMemory').value) });
    watchTask(res.task, {
      onUpdate: (t) => svSetMsg(t.message || 'Подготовка…'),
      onDone: async () => { SV.busy = false; await svLoadList(); svSetMsg('Локальный сервер подготовлен — можно запускать', 'ok'); toast('Локальный сервер подготовлен', 'success'); },
      onError: async (t) => { SV.busy = false; await svLoadList(); svSetMsg(t.error || 'Не удалось подготовить сервер', 'err'); },
      onCancel: async () => { SV.busy = false; await svLoadList(); svSetMsg('Подготовка отменена', 'warn'); },
    });
  } catch (e) { SV.busy = false; svSetMsg(e.message || String(e), 'err'); svFillOverview(); }
}

async function svStart() {
  const id = svCurrentId();
  if (!id) return;
  SV.busy = true; svSetMsg('Запуск сервера…'); svFillOverview();
  try {
    const res = await callApi('start_server', id);
    watchTask(res.task, {
      onUpdate: (t) => svSetMsg(t.message || 'Запуск…'),
      onDone: async () => { SV.busy = false; await svLoadList(); svSetMsg('Локальный сервер запущен — пока включён этот ПК', 'ok'); toast('Локальный сервер запущен', 'success'); if (SV.tab === 'players') await svLoadModeration(); },
      onError: async (t) => { SV.busy = false; await svLoadList(); svSetMsg(t.error || 'Не удалось запустить сервер', 'err'); },
      onCancel: async () => { SV.busy = false; await svLoadList(); svSetMsg('Запуск отменён', 'warn'); },
    });
  } catch (e) { SV.busy = false; svSetMsg(e.message || String(e), 'err'); svFillOverview(); }
}

async function svStop() {
  const id = svCurrentId();
  if (!id) return;
  SV.busy = true; svSetMsg('Остановка сервера…'); svFillOverview();
  try {
    const res = await callApi('stop_server', id);
    SV.busy = false;
    if (res.overview) svApplyOverview(res.overview);
    await svLoadList();
    svSetMsg(res.message || 'Сервер остановлен', 'ok');
    toast('Сервер остановлен', 'info');
  } catch (e) { SV.busy = false; svSetMsg(e.message || String(e), 'err'); await svLoadList(); }
}

async function svDelete() {
  const s = svCurrent();
  if (!s) return;
  confirmAction({
    title: 'Удалить сервер?',
    message: `Сервер «${esc(s.name)}», его мир, моды и ресурспаки будут удалены без возможности восстановления.`,
    confirmLabel: 'Удалить навсегда', danger: true,
    onConfirm: async () => {
      const res = await callApi('delete_server', s.id);
      SV.servers = res.servers || [];
      SV.selectedId = SV.servers.length ? SV.servers[0].id : '';
      SV.tab = 'overview';
      SV.loaded = true;
      await svLoadList();
      toast('Сервер удалён', 'info');
    },
  });
}

/* ---------- каталог контента ---------- */
function svCatalogState(kind) { return SV.catalog[kind]; }
function svCatalogContainer(kind) { return $(kind === 'mods' ? 'srvCatalogMods' : 'srvCatalogRp'); }

function svContentIcon(item) {
  const letter = esc(String((item && item.title) || '?').trim().charAt(0).toUpperCase() || '?');
  if (item && item.icon_url) return `<div class="sv-cat-icon"><img src="${esc(item.icon_url)}" alt="" loading="lazy" onerror="this.style.display='none'"></div>`;
  return `<div class="sv-cat-icon"><span>${letter}</span></div>`;
}

function svRenderCatalog(kind) {
  const box = svCatalogContainer(kind);
  const s = svCurrent();
  if (!box || !s) return;
  const st = svCatalogState(kind);
  const isMods = kind === 'mods';
  const installed = SV.content.items.filter((x) => x.kind === kind);
  const supported = !isMods || SV.content.mods_supported;
  const installedHtml = installed.length ? installed.map((x) => `<div class="sv-inst-row${x.project_id ? ' has-detail' : ''}" data-sv-project="${esc(x.project_id || '')}" data-sv-kind="${esc(kind)}"${x.project_id ? ' role="button" tabindex="0" title="Открыть подробную информацию"' : ''}>
      ${svContentIcon(x)}
      <div class="sv-inst-info"><b>${esc(x.title || x.filename)}</b><small>${esc(x.filename)}${x.version_number ? ' · ' + esc(x.version_number) : ''}</small></div>
      ${x.project_id ? `<button type="button" class="icon-btn sv-info-btn" data-srv-detail="${esc(x.project_id)}" data-kind="${kind}" title="Подробная информация">${icon('info')}</button>` : ''}
      ${!isMods ? `<button type="button" class="btn btn-${x.active ? 'primary' : 'secondary'} btn-xs" data-srv-rp-toggle="${esc(x.key)}" title="${x.active ? 'Сейчас раздаётся друзьям' : 'Сделать активным ресурспаком'}">${x.active ? 'Активен' : 'Сделать активным'}</button>` : ''}
      <button type="button" class="icon-btn sv-del-btn" data-srv-content-del="${esc(x.key)}" title="Удалить с сервера">${icon('trash')}</button>
    </div>`).join('') : `<div class="sv-empty-line">${isMods ? 'Модов на сервере пока нет.' : 'Ресурспаков на сервере пока нет.'}</div>`;

  let catalogBlock = '';
  if (!supported) {
    catalogBlock = `<div class="note-line">${icon('info')}<span>${esc(st.note || 'Моды доступны только для Fabric-серверов. Создайте Fabric-сервер или установите ресурспак.')}</span></div>`;
  } else {
    const results = st.items || [];
    catalogBlock = `<div class="sv-search-row">
        <div class="search-box sv-search"><svg class="ic"><use href="#i-search"></use></svg><input type="text" class="input" id="svSearch-${kind}" placeholder="${isMods ? 'Найти мод для сервера…' : 'Найти ресурспак…'}" value="${esc(st.query)}" autocomplete="off" spellcheck="false"></div>
        <button type="button" class="btn btn-secondary btn-sm" data-srv-search="${kind}">Найти</button>
      </div>
      <div class="sv-cat-hint">Каталог Modrinth · Minecraft ${esc(s.mc_version)}${isMods ? ' · Fabric' : ''} · показаны только совместимые версии. Зависимости модов ставятся автоматически.</div>
      <div class="sv-cat-results">${st.loading && !results.length ? '<div class="sv-empty-line"><span class="spinner" style="width:13px;height:13px"></span> Загрузка каталога…</div>' : results.length ? results.map((it) => `<div class="sv-res-row has-detail" data-sv-project="${esc(it.project_id || '')}" data-sv-kind="${esc(kind)}" role="button" tabindex="0" title="Открыть подробную информацию">
          ${svContentIcon(it)}
          <div class="sv-res-info"><b>${esc(it.title || '')}</b><small>${esc(it.description || '')}</small><em>${esc(it.author || '')} · ${fmtCompact(it.downloads || 0)} загрузок</em></div>
          <button type="button" class="icon-btn sv-info-btn" data-srv-detail="${esc(it.project_id)}" data-kind="${kind}" title="Подробная информация">${icon('info')}</button>
          <button type="button" class="btn btn-primary btn-xs" data-srv-install="${esc(it.project_id)}" data-kind="${kind}" ${st.installing === it.project_id ? 'disabled' : ''}>${st.installing === it.project_id ? 'Установка…' : 'Установить'}</button>
        </div>`).join('') : `<div class="sv-empty-line">Ничего не найдено. Попробуйте другой запрос.</div>`}</div>`;
  }
  const title = isMods ? 'Моды сервера' : 'Ресурспаки сервера';
  const desc = isMods ? 'Fabric-моды, которые загружает сервер' : 'Ресурспаки раздаются друзьям при входе; активным может быть один';
  box.innerHTML = `<div class="panel sv-catalog-card">
    <div class="panel-head"><div><h3>${title}</h3><p>${desc}</p></div><span class="badge line">установлено ${installed.length}</span></div>
    <div class="sv-inst-list">${installedHtml}</div>
    ${installed.length && !isMods && SV.content.active_resourcepack ? `<div class="note-line">${icon('info')}<span>Активный ресурспак: <b>${esc((installed.find((x) => x.key === SV.content.active_resourcepack) || {}).title || '')}</b>. Если сервер уже запущен, перезапустите его, чтобы новый ресурспак применился.</span></div>` : ''}
    ${catalogBlock}
  </div>`;
}

async function svSearchCatalog(kind, initial = false) {
  const st = svCatalogState(kind);
  const id = svCurrentId();
  if (!id || st.loading) return;
  if (kind === 'mods' && !SV.content.mods_supported) { st.loaded = true; svRenderCatalog(kind); return; }
  const input = $('svSearch-' + kind);
  if (!initial && input) st.query = input.value.trim();
  st.loading = true;
  if (SV.tab === kind) svRenderCatalog(kind);
  try {
    const res = await callApi('search_server_content', id, kind, st.query || '', 0);
    st.items = res.items || [];
    st.note = res.note || '';
    st.total = res.total || st.items.length;
    st.loaded = true;
  } catch (e) {
    st.items = [];
    st.note = e.message || String(e);
    toast(st.note, 'error', 6000);
  } finally {
    st.loading = false;
    if (SV.tab === kind) svRenderCatalog(kind);
  }
}

async function svInstall(kind, projectId) {
  const st = svCatalogState(kind);
  const id = svCurrentId();
  if (!id || !projectId || st.installing) return;
  st.installing = projectId;
  if (SV.tab === kind) svRenderCatalog(kind);
  try {
    const res = await callApi('install_server_content', id, projectId, kind);
    watchTask(res.task, {
      onDone: async (t) => {
        st.installing = '';
        const inst = ((t.result || {}).installed || []).map((x) => x.title).filter(Boolean);
        toast(inst.length ? `Установлено: ${inst.join(', ')}` : 'Установлено', 'success', 5000);
        await svLoadContent();
        if (SV.tab === kind) svRenderCatalog(kind);
        await svLoadSelected({ keepTab: true });
      },
      onError: async (t) => { st.installing = ''; toast(t.error || 'Не удалось установить', 'error', 6500); if (SV.tab === kind) svRenderCatalog(kind); },
      onCancel: async () => { st.installing = ''; if (SV.tab === kind) svRenderCatalog(kind); },
    });
  } catch (e) {
    st.installing = '';
    toast(e.message || String(e), 'error', 6000);
    if (SV.tab === kind) svRenderCatalog(kind);
  }
}

async function svDeleteContent(key) {
  const id = svCurrentId();
  if (!id) return;
  const item = SV.content.items.find((x) => x.key === key);
  confirmAction({
    title: 'Удалить с сервера?',
    message: `Файл «${esc((item && item.title) || key)}» будет удалён с сервера.`,
    confirmLabel: 'Удалить', danger: true,
    onConfirm: async () => {
      const res = await callApi('delete_server_content', id, key);
      SV.content = { items: res.items || [], active_resourcepack: res.active_resourcepack || '', mods_supported: res.mods_supported !== false, counts: res.counts || { mods: 0, resourcepacks: 0 } };
      toast('Удалено с сервера', 'info');
      if (SV.tab === 'mods' || SV.tab === 'resourcepacks') svRenderCatalog(SV.tab);
      svRenderHeader();
    },
  });
}

async function svToggleResourcepack(key) {
  const id = svCurrentId();
  if (!id) return;
  try {
    const res = await callApi('set_server_resourcepack', id, key);
    SV.content = { items: res.items || [], active_resourcepack: res.active_resourcepack || '', mods_supported: res.mods_supported !== false, counts: res.counts || { mods: 0, resourcepacks: 0 } };
    if (res.note) toast(res.note, 'info', 5000);
    svRenderCatalog('resourcepacks');
    svRenderHeader();
    await svLoadList();
  } catch (e) { toast(e.message || String(e), 'error'); }
}

/* ---------- игроки и администрирование ---------- */
async function svLoadModeration() {
  const id = svCurrentId();
  if (!id || S.page !== 'servers') return;
  SV.modLoading = true;
  try {
    const res = await callApi('get_server_moderation', id);
    SV.moderation = res;
  } catch (e) {
    SV.moderation = { running: !!(svCurrent() || {}).running, online: [], banned: [], kicks: [], ops: [], whitelist: [], online_error: e.message || String(e) };
  } finally {
    SV.modLoading = false;
    if (SV.tab === 'players') svRenderPlayers();
    if (SV.tab === 'console') svUpdateRconBadge();
  }
}

function svFmtTime(ts) {
  const n = Number(ts);
  if (!n) return '';
  const d = new Date(n > 1e12 ? n : n * 1000);
  try { return d.toLocaleString('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }); } catch (_) { return ''; }
}

function svRenderPlayers() {
  const box = $('srvPlayers');
  const s = svCurrent();
  if (!box || !s) return;
  const m = SV.moderation || { running: s.running, online: [], banned: [], kicks: [], ops: [], whitelist: [], online_error: '' };
  const running = s.running;
  let onlineHtml = '';
  if (!running) onlineHtml = `<div class="sv-empty-line">Сервер остановлен. Запустите его, чтобы увидеть игроков онлайн.</div>`;
  else if (m.online_error) onlineHtml = `<div class="sv-empty-line err">${esc(m.online_error)}</div>`;
  else if (!(m.online || []).length) onlineHtml = `<div class="sv-empty-line">Сейчас на сервере никого нет.</div>`;
  else onlineHtml = (m.online || []).map((name) => `<div class="sv-player-row">
      <span class="sv-player-avatar">${esc(name.charAt(0).toUpperCase())}</span>
      <div class="sv-player-name"><b>${esc(name)}</b><small>${(m.ops || []).includes(name) ? 'оператор' : 'игрок онлайн'}</small></div>
      <div class="sv-player-actions">
        <button type="button" class="btn btn-secondary btn-xs" data-srv-player="kick" data-player="${esc(name)}">Кикнуть</button>
        <button type="button" class="btn btn-danger btn-xs" data-srv-player="ban" data-player="${esc(name)}">Забанить</button>
        <button type="button" class="btn btn-ghost btn-xs" data-srv-player="${(m.ops || []).includes(name) ? 'deop' : 'op'}" data-player="${esc(name)}">${(m.ops || []).includes(name) ? 'Снять OP' : 'Выдать OP'}</button>
      </div>
    </div>`).join('');

  const banned = m.banned || [];
  const bannedHtml = banned.length ? banned.map((b) => `<div class="sv-player-row">
      <span class="sv-player-avatar banned">!</span>
      <div class="sv-player-name"><b>${esc(b.name || '—')}</b><small>${esc(b.reason || 'Без причины')}${b.source ? ' · ' + esc(b.source) : ''}${b.created ? ' · ' + esc(b.created) : ''}</small></div>
      <div class="sv-player-actions"><button type="button" class="btn btn-secondary btn-xs" data-srv-player="unban" data-player="${esc(b.name || '')}">Разбанить</button></div>
    </div>`).join('') : `<div class="sv-empty-line">Забаненных игроков нет.</div>`;

  const kicks = m.kicks || [];
  const kicksHtml = kicks.length ? kicks.slice(0, 12).map((k) => `<div class="sv-kick-row"><b>${esc(k.name || '—')}</b><span>${esc(k.reason || 'без причины')}</span><small>${esc(svFmtTime(k.at))}</small></div>`).join('') : `<div class="sv-empty-line">Киков ещё не было.</div>`;

  box.innerHTML = `<div class="sv-admin-grid">
    <div class="panel sv-card">
      <div class="panel-head"><div><h3>Игроки онлайн</h3><p>${running ? `${m.online_count || (m.online || []).length} из ${m.max_players || 20}` : 'сервер остановлен'}</p></div><button type="button" class="btn btn-ghost btn-xs" id="btnSrvPlayersRefresh">${icon('refresh')} Обновить</button></div>
      <div class="sv-player-list">${onlineHtml}</div>
      <div class="sv-admin-summary"><span>OP: ${(m.ops || []).length ? esc(m.ops.join(', ')) : 'нет'}</span><span>Whitelist: ${(m.whitelist || []).length ? esc(m.whitelist.join(', ')) : 'не задан'}</span></div>
    </div>
    <div class="panel sv-card">
      <div class="panel-head"><div><h3>Забаненные</h3><p>Список из banned-players.json</p></div><span class="badge line">${banned.length}</span></div>
      <div class="sv-player-list">${bannedHtml}</div>
    </div>
  </div>
  <div class="panel sv-card sv-kicks-panel">
    <div class="panel-head"><div><h3>История киков</h3><p>Minecraft не хранит общий список кикнутых, поэтому здесь показаны кики через лаунчер и его консоль</p></div><span class="badge line">${kicks.length}</span></div>
    <div class="sv-kick-list">${kicksHtml}</div>
  </div>`;
}

function svOpenPlayerActionModal(action, player) {
  const titles = { kick: `Кикнуть ${player}`, ban: `Забанить ${player}` };
  openModal(`<div class="overlay" data-overlay="1"><div class="modal" role="dialog" aria-modal="true" style="width:min(470px,95vw)">
    <div class="modal-head"><div><h3>${esc(titles[action] || action)}</h3><p>${action === 'ban' ? 'Игрок не сможет зайти, пока вы его не разбаните.' : 'Игрок будет отключён от сервера и сможет зайти снова.'}</p></div><button type="button" class="modal-close" data-close-modal>${icon('close')}</button></div>
    <div class="modal-body"><div class="field"><label for="svActionReason">Причина (необязательно)</label><input type="text" id="svActionReason" class="input" maxlength="80" placeholder="${action === 'ban' ? 'Например, гриферство' : 'Например, нарушение правил'}"></div><div id="svActionError" class="inline-status err"></div></div>
    <div class="modal-foot"><button type="button" class="btn btn-secondary" data-close-modal>Отмена</button><button type="button" class="btn ${action === 'ban' ? 'btn-danger' : 'btn-primary'}" id="btnSvActionGo">${action === 'ban' ? 'Забанить' : 'Кикнуть'}</button></div>
  </div></div>`);
  const go = $('btnSvActionGo');
  go.addEventListener('click', async () => {
    if (go.disabled) return;
    go.disabled = true;
    try {
      await svPlayerAction(action, player, $('svActionReason').value.trim());
      closeModal();
    } catch (e) { $('svActionError').textContent = e.message || String(e); go.disabled = false; }
  });
  setTimeout(() => $('svActionReason')?.focus(), 30);
}

async function svPlayerAction(action, player, reason = '') {
  const id = svCurrentId();
  if (!id) return;
  const res = await callApi('server_player_action', id, action, player, reason || '');
  if (res.moderation) SV.moderation = res.moderation;
  svRenderPlayers();
  const labels = { kick: 'Игрок кикнут', ban: 'Игрок забанен', unban: 'Игрок разбанен', op: 'Права оператора выданы', deop: 'Права оператора сняты' };
  toast(labels[action] || res.message || 'Готово', 'success');
}

/* ---------- консоль ---------- */
function svUpdateRconBadge() {
  const b = $('srvRconBadge');
  if (!b) return;
  const s = svCurrent();
  const m = SV.moderation;
  if (s && s.running && m && m.rcon_ready) { b.textContent = 'RCON подключён'; b.className = 'badge accent'; }
  else if (s && s.running) { b.textContent = 'RCON запускается…'; b.className = 'badge amber'; }
  else { b.textContent = 'сервер остановлен'; b.className = 'badge line'; }
  const out = $('srvConsoleOut');
  if (out) out.textContent = SV.console.length ? SV.console.join('\n') : 'Здесь появится ответ сервера.';
}

function svConsoleAppend(text) { SV.console.push(String(text)); if (SV.console.length > 200) SV.console = SV.console.slice(-200); svUpdateRconBadge(); }

async function svSendConsole(raw) {
  const id = svCurrentId();
  const cmd = String(raw || '').trim();
  if (!id || !cmd) return;
  svConsoleAppend('> ' + cmd);
  try {
    const res = await callApi('server_console_command', id, cmd);
    svConsoleAppend(res.output || 'Команда отправлена');
    if (res.moderation) SV.moderation = res.moderation;
    if (res.overview) svApplyOverview(res.overview);
    if (cmd.toLowerCase() === 'stop') {
      setTimeout(async () => { await svLoadList(); if (SV.tab === 'console') svUpdateRconBadge(); }, 1800);
    }
  } catch (e) {
    svConsoleAppend('Ошибка: ' + (e.message || String(e)));
    toast(e.message || String(e), 'error', 6000);
  }
}

/* ---------- настройки server.properties ---------- */
const SV_PROP_DEFS = [
  { key: 'motd', type: 'text', label: 'MOTD — сообщение в списке серверов', wide: true },
  { key: 'server-port', type: 'number', label: 'Порт сервера', min: 1024, max: 65535 },
  { key: 'gamemode', type: 'select', label: 'Режим игры', options: [['survival', 'Выживание'], ['creative', 'Творчество'], ['adventure', 'Приключение'], ['spectator', 'Наблюдатель']] },
  { key: 'difficulty', type: 'select', label: 'Сложность', options: [['peaceful', 'Мирная'], ['easy', 'Лёгкая'], ['normal', 'Обычная'], ['hard', 'Сложная']] },
  { key: 'max-players', type: 'number', label: 'Максимум игроков', min: 1, max: 1000 },
  { key: 'view-distance', type: 'number', label: 'Дистанция прорисовки', min: 3, max: 32 },
  { key: 'simulation-distance', type: 'number', label: 'Дистанция симуляции', min: 3, max: 32 },
  { key: 'spawn-protection', type: 'number', label: 'Защита спавна (радиус)', min: 0, max: 1000 },
  { key: 'level-name', type: 'text', label: 'Папка мира (level-name)' },
  { key: 'level-seed', type: 'text', label: 'Сид мира (для новых миров)' },
  { key: 'pvp', type: 'bool', label: 'PvP между игроками' },
  { key: 'online-mode', type: 'bool', label: 'Проверка лицензии (online-mode)' },
  { key: 'white-list', type: 'bool', label: 'Whitelist включён' },
  { key: 'enforce-whitelist', type: 'bool', label: 'Кикать не входящих в whitelist' },
  { key: 'allow-nether', type: 'bool', label: 'Разрешить Нижний мир' },
  { key: 'allow-flight', type: 'bool', label: 'Разрешить полёт' },
  { key: 'enable-command-block', type: 'bool', label: 'Блоки команд' },
  { key: 'hardcore', type: 'bool', label: 'Хардкор' },
];

function svPropBool(v) { return String(v || '').trim().toLowerCase() === 'true'; }

async function svLoadProperties() {
  const id = svCurrentId();
  if (!id) return;
  SV.propsLoading = true;
  try {
    SV.properties = await callApi('get_server_properties', id);
  } catch (e) {
    SV.properties = { properties: {}, note: e.message || String(e), error: true };
  } finally {
    SV.propsLoading = false;
    if (SV.tab === 'properties') svRenderProperties();
  }
}

function svRenderProperties() {
  const box = $('srvProperties');
  const s = svCurrent();
  if (!box || !s) return;
  const p = SV.properties;
  if (!p) { box.innerHTML = `<div class="panel sv-card"><div class="sv-empty-line"><span class="spinner" style="width:13px;height:13px"></span> Загрузка параметров сервера…</div></div>`; return; }
  const props = p.properties || {};
  const common = new Set(SV_PROP_DEFS.map((d) => d.key));
  const extra = Object.keys(props).filter((k) => !common.has(k)).map((k) => `${k}=${props[k]}`).join('\n');
  const fields = SV_PROP_DEFS.map((d) => {
    const val = props[d.key] != null ? String(props[d.key]) : '';
    const cls = d.wide ? ' field sv-prop-wide' : ' field';
    if (d.type === 'bool') {
      return `<label class="check-line tiny sv-prop-check"><input type="checkbox" data-sv-prop="${esc(d.key)}" data-sv-type="bool" ${svPropBool(val) ? 'checked' : ''}><span>${esc(d.label)}</span></label>`;
    }
    if (d.type === 'select') {
      return `<div class="${cls}"><label for="svProp-${esc(d.key)}">${esc(d.label)}</label><select id="svProp-${esc(d.key)}" class="select" data-sv-prop="${esc(d.key)}">${d.options.map(([v, t]) => `<option value="${esc(v)}"${val === v ? ' selected' : ''}>${esc(t)}</option>`).join('')}</select></div>`;
    }
    const min = d.min != null ? ` min="${d.min}"` : '';
    const max = d.max != null ? ` max="${d.max}"` : '';
    return `<div class="${cls}"><label for="svProp-${esc(d.key)}">${esc(d.label)}</label><input type="${d.type === 'number' ? 'number' : 'text'}" id="svProp-${esc(d.key)}" class="input" data-sv-prop="${esc(d.key)}" value="${esc(val)}"${min}${max} autocomplete="off"></div>`;
  }).join('');
  box.innerHTML = `<div class="panel sv-card sv-props-card">
    <div class="panel-head"><div><h3>server.properties</h3><p>${esc(s.name)} · ${esc(s.mc_version)} · изменения применяются после перезапуска сервера</p></div><button type="button" class="btn btn-ghost btn-xs" data-srv-props-refresh>${icon('refresh')} Обновить</button></div>
    ${p.error ? `<div class="sv-empty-line err">${esc(p.note || 'Не удалось прочитать server.properties')}</div>` : `
    <div class="note-line">${icon('info')}<span>${esc(p.note || '')}</span></div>
    <div class="sv-props-grid">${fields}</div>
    <div class="field sv-props-extra"><label for="svPropsExtra">Дополнительные параметры (каждый с новой строки, формат <code>ключ=значение</code>)</label><textarea id="svPropsExtra" class="input sv-props-raw" spellcheck="false" rows="5">${esc(extra)}</textarea><small>Можно добавить любые другие параметры server.properties, например <code>max-world-size</code> или <code>network-compression-threshold</code>. Служебные ключи RCON, server-ip и resource-pack скрыты и управляются лаунчером.</small></div>
    <div class="sv-actions"><button type="button" class="btn btn-primary btn-sm" data-srv-props-save ${SV.propsSaving ? 'disabled' : ''}>${SV.propsSaving ? 'Сохранение…' : 'Сохранить параметры'}</button></div>
    <div id="svPropsMsg" class="inline-status"></div>`}
  </div>`;
}

async function svSaveProperties() {
  const id = svCurrentId();
  const box = $('srvProperties');
  if (!id || !box || SV.propsSaving) return;
  const values = {};
  box.querySelectorAll('[data-sv-prop]').forEach((el) => {
    const key = el.dataset.svProp;
    values[key] = el.dataset.svType === 'bool' ? (el.checked ? 'true' : 'false') : el.value.trim();
  });
  const extraEl = $('svPropsExtra');
  if (extraEl) {
    for (const line of extraEl.value.split(/\r?\n/)) {
      const raw = line.trim();
      if (!raw || raw.startsWith('#') || !raw.includes('=')) continue;
      const idx = raw.indexOf('=');
      const k = raw.slice(0, idx).trim();
      const v = raw.slice(idx + 1).trim();
      if (k) values[k] = v;
    }
  }
  SV.propsSaving = true;
  svRenderProperties();
  const msg = $('svPropsMsg'); if (msg) { msg.textContent = 'Сохранение параметров…'; msg.className = 'inline-status'; }
  try {
    const res = await callApi('save_server_properties', id, values);
    SV.properties = res;
    SV.propsSaving = false;
    if (res.note) toast(res.note, 'info', 5200);
    await svLoadList();
    svRenderProperties();
    const okMsg = $('svPropsMsg'); if (okMsg) { okMsg.textContent = 'Параметры сохранены'; okMsg.className = 'inline-status ok'; }
    if (SV.tab === 'properties') svRenderProperties();
  } catch (e) {
    SV.propsSaving = false;
    SV.properties = { ...(SV.properties || { properties: values }), error: true, note: e.message || String(e) };
    svRenderProperties();
    toast(e.message || String(e), 'error', 6500);
  }
}

/* ---------- бекапы ---------- */
async function svLoadBackups() {
  const id = svCurrentId();
  if (!id) return;
  SV.backups.loading = true;
  try {
    const res = await callApi('list_server_backups', id);
    SV.backups.items = res.items || [];
    SV.backups.dir = res.dir || '';
  } catch (e) {
    SV.backups.items = [];
    toast(e.message || String(e), 'error', 5000);
  } finally {
    SV.backups.loading = false;
    if (SV.tab === 'backups') svRenderBackups();
  }
}

function svRenderBackups() {
  const box = $('srvBackups');
  const s = svCurrent();
  if (!box || !s) return;
  const b = SV.backups;
  const items = b.items || [];
  const rows = items.length ? items.map((it) => `<div class="sv-backup-row">
      <div class="sv-backup-info"><b>${esc(it.filename)}</b><small>${esc(svFmtTime(it.created_at))} · ${fmtSize(it.size || 0)}</small></div>
      <div class="sv-backup-actions">
        <button type="button" class="btn btn-secondary btn-xs" data-srv-backup-restore="${esc(it.filename)}" ${b.busyFile ? 'disabled' : ''}>Восстановить</button>
        <button type="button" class="btn btn-danger btn-xs" data-srv-backup-del="${esc(it.filename)}" ${b.busyFile ? 'disabled' : ''}>Удалить</button>
      </div>
    </div>`).join('') : `<div class="sv-empty-line">${b.loading ? 'Загрузка списка бекапов…' : 'Бекапов пока нет. Создайте первый — в архив попадут мир, моды, ресурспаки, конфиги и права игроков.'}</div>`;
  box.innerHTML = `<div class="panel sv-card sv-backups-card">
    <div class="panel-head"><div><h3>Бекапы сервера</h3><p>Мир, моды, ресурспаки, <code>server.properties</code>, права и бан-листы в ZIP-архивах</p></div><div class="sv-backup-top-actions"><button type="button" class="btn btn-primary btn-sm" data-srv-backup-create ${b.creating ? 'disabled' : ''}><svg class="ic"><use href="#i-download"></use></svg><span>${b.creating ? 'Создаю бекап…' : 'Создать бекап'}</span></button><button type="button" class="btn btn-ghost btn-sm" data-srv-backup-open>${icon('folder-open')} Папка</button></div></div>
    <div class="note-line">${icon('info')}<span>Бекап можно создать и при запущенном сервере: лаунчер на время остановит сохранение мира, соберёт архив и включит сохранение обратно. Восстановление и удаление — только при остановленном сервере. Архивы лежат в <code>servers\\&lt;id&gt;\\backups</code>.</span></div>
    <div class="sv-backup-list">${rows}</div>
    <div id="svBackupMsg" class="inline-status"></div>
  </div>`;
}

async function svCreateBackup() {
  const id = svCurrentId();
  if (!id || SV.backups.creating) return;
  SV.backups.creating = true;
  svRenderBackups();
  try {
    const res = await callApi('create_server_backup', id);
    watchTask(res.task, {
      onUpdate: (t) => { const m = $('svBackupMsg'); if (m) { m.textContent = t.message || 'Создание бекапа…'; m.className = 'inline-status'; } },
      onDone: async (t) => {
        SV.backups.creating = false;
        await svLoadBackups();
        const r = t.result || {};
        toast(`Бекап ${r.filename || ''} создан${r.size ? ' · ' + fmtSize(r.size) : ''}`, 'success', 5000);
      },
      onError: async (t) => { SV.backups.creating = false; svRenderBackups(); toast(t.error || 'Не удалось создать бекап', 'error', 7000); },
      onCancel: async () => { SV.backups.creating = false; svRenderBackups(); toast('Создание бекапа отменено', 'warn'); },
    });
  } catch (e) { SV.backups.creating = false; svRenderBackups(); toast(e.message || String(e), 'error', 6500); }
}

function svRestoreBackup(filename) {
  const s = svCurrent();
  if (!s) return;
  if (s.running) { toast('Сначала остановите сервер, затем восстанавливайте бекап', 'warn', 5000); return; }
  confirmAction({
    title: 'Восстановить бекап?',
    message: `Текущий мир, моды, ресурспаки и конфиги сервера «${esc(s.name)}» будут заменены содержимым архива <b>${esc(filename)}</b>. Это действие нельзя отменить.`,
    confirmLabel: 'Восстановить', danger: true,
    onConfirm: async () => {
      SV.backups.busyFile = filename;
      svRenderBackups();
      const res = await callApi('restore_server_backup', s.id, filename);
      watchTask(res.task, {
        onUpdate: (t) => { const m = $('svBackupMsg'); if (m) { m.textContent = t.message || 'Восстановление…'; m.className = 'inline-status'; } },
        onDone: async () => { SV.backups.busyFile = ''; await svLoadList(); await svLoadBackups(); await svLoadContent(); toast('Бекап восстановлен', 'success'); },
        onError: async (t) => { SV.backups.busyFile = ''; svRenderBackups(); toast(t.error || 'Не удалось восстановить бекап', 'error', 7000); },
      });
    },
  });
}

function svDeleteBackup(filename) {
  confirmAction({
    title: 'Удалить бекап?',
    message: `Архив <b>${esc(filename)}</b> будет удалён без возможности восстановления.`,
    confirmLabel: 'Удалить', danger: true,
    onConfirm: async () => {
      const id = svCurrentId();
      if (!id) return;
      SV.backups.busyFile = filename;
      try {
        const res = await callApi('delete_server_backup', id, filename);
        SV.backups.items = res.items || [];
        SV.backups.dir = res.dir || SV.backups.dir;
        toast('Бекап удалён', 'info');
      } finally { SV.backups.busyFile = ''; svRenderBackups(); }
    },
  });
}

/* ---------- подробная информация о моде/ресурспаке сервера ---------- */
function svInstalledProject(projectId, kind) {
  return SV.content.items.find((x) => String(x.project_id || '') === String(projectId) && x.kind === kind) || null;
}

function svRenderContentDetail() {
  const state = SV.detail;
  if (!state) return;
  const kindTitle = state.kind === 'mods' ? 'Мод сервера' : 'Ресурспак сервера';
  if (state.loading) {
    openModal(`<div class="drawer-overlay" data-overlay="1"><aside class="drawer" role="dialog" aria-modal="true">
      <button type="button" class="drawer-close" data-close-modal title="Закрыть">${icon('close')}</button>
      <div class="drawer-scroll"><div class="detail-skeleton"><div class="skeleton sk-gallery"></div><div class="sk-body">
        <div style="display:flex;gap:12px;align-items:center"><div class="skeleton" style="width:64px;height:64px;border-radius:16px"></div><div style="flex:1"><div class="skeleton sk-line w60" style="height:16px;margin-bottom:8px"></div><div class="skeleton sk-line w40"></div></div></div>
        <div class="skeleton sk-line" style="height:78px;border-radius:14px;margin-top:6px"></div>
        <div class="skeleton sk-line w80"></div><div class="skeleton sk-line"></div><div class="skeleton sk-line"></div><div class="skeleton sk-line w60"></div>
      </div></div></div>
    </aside></div>`);
    return;
  }
  if (state.error) {
    openModal(`<div class="drawer-overlay" data-overlay="1"><aside class="drawer" role="dialog" aria-modal="true">
      <button type="button" class="drawer-close" data-close-modal title="Закрыть">${icon('close')}</button>
      <div class="drawer-scroll"><div class="empty" style="padding:70px 26px">
        <div class="empty-ic" style="background:rgba(255,107,122,.1);color:#ff9ba5">${icon('warning')}</div>
        <h3>Не удалось открыть информацию</h3>
        <p>${esc(state.error)}</p>
        <div class="empty-actions"><button type="button" class="btn btn-primary btn-sm" id="svDetailRetry">${icon('refresh')}Повторить</button><button type="button" class="btn btn-secondary btn-sm" data-close-modal>Закрыть</button></div>
      </div></div>
    </aside></div>`);
    const retry = $('svDetailRetry');
    if (retry) retry.addEventListener('click', () => svOpenContentDetail(state.projectId, state.kind));
    return;
  }
  const d = state.data;
  if (!d) return;
  const gallery = d.gallery || [];
  const gi = gallery.length ? clampNum(Number(state.galleryIndex) || 0, 0, gallery.length - 1) : 0;
  state.galleryIndex = gi;
  const cur = gallery[gi];
  let galleryHtml = '';
  if (cur) {
    galleryHtml += `<img class="gallery-img" src="${esc(cur.url)}" alt="${esc(cur.title || '')}" data-sv-gallery-main referrerpolicy="no-referrer">`;
    galleryHtml += '<div class="gallery-shade"></div>';
    if (gallery.length > 1) {
      galleryHtml += `<button type="button" class="gallery-nav prev" data-sv-gallery-step="-1" title="Предыдущее изображение">${icon('chevron-left')}</button>
        <button type="button" class="gallery-nav next" data-sv-gallery-step="1" title="Следующее изображение">${icon('chevron-right')}</button>
        <span class="gallery-dots">${gi + 1} / ${gallery.length}</span>`;
    }
    const cap = [cur.title, cur.description].filter(Boolean).join(' — ');
    if (cap) galleryHtml += `<div class="gallery-caption">${esc(cap)}</div>`;
  } else {
    galleryHtml += `<div class="gallery-placeholder">${icon('catalog')}</div><div class="gallery-shade"></div>`;
  }
  const thumbsHtml = gallery.length > 1
    ? `<div class="thumbs">${gallery.map((g, idx) => `<button type="button" class="thumb ${idx === gi ? 'active' : ''}" data-sv-gallery-idx="${idx}" title="${esc(g.title || '')}"><img src="${esc(g.thumbnail || g.url)}" alt="" loading="lazy" referrerpolicy="no-referrer"></button>`).join('')}</div>`
    : '';
  const versions = d.versions || [];
  const latest = versions[0] || null;
  const installed = svInstalledProject(state.projectId, state.kind);
  const tagsHtml = [
    `<span class="badge accent">${esc(state.kind === 'mods' ? 'Мод' : 'Ресурспак')}</span>`,
    ...((d.categories || []).slice(0, 8).map((c) => `<span class="tag">${esc(c)}</span>`)),
  ].join('');
  const compatBits = [
    `Minecraft ${esc(d.mc_version || '')}`,
    state.kind === 'mods' ? 'Fabric' : 'Ресурспаки',
    versions.length ? `совместимых версий: ${d.total_versions || versions.length}` : 'совместимых версий нет',
  ].join(' · ');
  const compatNote = latest
    ? `Последняя совместимая: ${esc(latest.name || latest.version_number || '')} · ${esc(latest.filename)} · ${fmtSize(latest.size)}`
    : 'Для этого сервера нет подходящей версии файла.';
  const canInstall = !installed && versions.length > 0;
  const installLabel = installed ? 'Установлено' : 'Установить на сервер';
  const installBtn = installed
    ? `<button type="button" class="btn btn-installed btn-sm" disabled title="Уже установлено на сервер">${icon('check')}<span>${installLabel}</span></button>`
    : `<button type="button" class="btn btn-primary btn-sm" id="svDetailInstall"${canInstall ? '' : ' disabled'} title="${canInstall ? 'Установить совместимую версию на сервер' : 'Нет совместимой версии для этого сервера'}">${icon('download')}<span>${installLabel}</span></button>`;
  const body = `<div class="gallery">${galleryHtml}</div>
    <div class="detail-body">
      <div class="detail-head">
        ${itemIcon({ title: d.title, icon_url: d.icon_url }, 'lg')}
        <div class="detail-title">
          <h2>${esc(d.title)}</h2>
          <div class="detail-by">${d.author ? `автор <b>${esc(d.author)}</b> · ` : ''}${esc(d.source_label || 'Modrinth')}${d.updated ? ' · обновлён ' + esc(fmtDate(d.updated)) : ''}${(d.loaders || []).length ? ' · ' + esc((d.loaders || []).slice(0, 3).join(', ')) : ''}</div>
        </div>
      </div>
      ${thumbsHtml}
      <div class="detail-tags">${tagsHtml}</div>
      <div class="detail-stats">
        <div class="dstat"><small>Скачивания</small><b title="${fmtNum(d.downloads)}">${fmtCompact(d.downloads)}</b></div>
        <div class="dstat"><small>Подписчики</small><b title="${fmtNum(d.follows)}">${fmtCompact(d.follows)}</b></div>
        <div class="dstat"><small>Обновлён</small><b>${fmtDate(d.updated)}</b></div>
        <div class="dstat"><small>Лицензия</small><b title="${esc((d.license && d.license.name) || '—')}">${esc((d.license && d.license.name) || '—')}</b></div>
      </div>
      <div class="sv-detail-compat">
        <div class="sv-detail-compat-head">${icon('server')}<span>${esc(kindTitle)} · ${esc(compatBits)}</span></div>
        <div class="sv-detail-compat-note">${esc(compatNote)}</div>
        ${installed ? `<div class="sv-detail-installed">${icon('check')}<span>Установлено на сервер: <b>${esc(installed.filename || installed.title || '')}</b>${installed.version_number ? ' · ' + esc(installed.version_number) : ''}</span></div>` : ''}
      </div>
      <div class="detail-section-title">Описание</div>
      <div class="detail-description">${sanitizeHtml(d.body_html) || '<p>Автор не добавил описание.</p>'}</div>
    </div>`;
  const footNote = latest ? `${latest.filename} · ${fmtSize(latest.size)}` : (installed ? `${installed.filename} · установлено` : 'Совместимых файлов нет');
  openModal(`<div class="drawer-overlay" data-overlay="1"><aside class="drawer" role="dialog" aria-modal="true" aria-label="${esc(d.title)}">
    <button type="button" class="drawer-close" data-close-modal title="Закрыть">${icon('close')}</button>
    <div class="drawer-scroll">${body}</div>
    <div class="drawer-foot">
      <span class="foot-note">${esc(footNote)}</span>
      <div class="foot-actions">
        ${d.url ? `<a class="btn btn-secondary btn-sm" href="${esc(d.url)}" target="_blank" rel="noopener noreferrer">${icon('external')}<span>Modrinth</span></a>` : ''}
        ${installBtn}
      </div>
    </div>
  </aside></div>`);
  const root = $('modalRoot');
  wireImages(root);
  root.querySelectorAll('[data-sv-gallery-idx]').forEach((b) => b.addEventListener('click', () => {
    if (!SV.detail) return;
    SV.detail.galleryIndex = Number(b.dataset.svGalleryIdx) || 0;
    svRenderContentDetail();
  }));
  root.querySelectorAll('[data-sv-gallery-step]').forEach((b) => b.addEventListener('click', () => {
    if (!SV.detail || !gallery.length) return;
    const step = Number(b.dataset.svGalleryStep) || 0;
    SV.detail.galleryIndex = ((Number(SV.detail.galleryIndex) || 0) + step + gallery.length) % gallery.length;
    svRenderContentDetail();
  }));
  const mainImg = root.querySelector('[data-sv-gallery-main]');
  if (mainImg && cur) mainImg.addEventListener('click', () => openLightbox(cur.url, d.title));
  const install = $('svDetailInstall');
  if (install) install.addEventListener('click', () => {
    const kind = state.kind;
    const pid = state.projectId;
    closeModal();
    svInstall(kind, pid);
  });
}

async function svOpenContentDetail(projectId, kind = 'mods') {
  const id = svCurrentId();
  if (!id || !projectId) return;
  if (kind !== 'mods' && kind !== 'resourcepacks') kind = 'mods';
  closeModal();
  SV.detail = { serverId: id, projectId: String(projectId), kind, loading: true, error: null, data: null, galleryIndex: 0 };
  svRenderContentDetail();
  try {
    const res = await callApi('server_content_detail', id, String(projectId), kind);
    if (!SV.detail || SV.detail.projectId !== String(projectId) || SV.detail.serverId !== id || SV.detail.kind !== kind) return;
    SV.detail.data = res.detail;
    SV.detail.loading = false;
    SV.detail.error = null;
    SV.detail.galleryIndex = 0;
    svRenderContentDetail();
  } catch (e) {
    if (!SV.detail || SV.detail.projectId !== String(projectId) || SV.detail.serverId !== id || SV.detail.kind !== kind) return;
    SV.detail.loading = false;
    SV.detail.error = e.message || String(e);
    svRenderContentDetail();
  }
}

/* ---------- вкладки и события ---------- */
function svShowTab(tab) {
  if (!SV_TABS.includes(tab)) tab = 'overview';
  SV.tab = tab;
  svRenderHeader();
  if (tab === 'overview') { svFillOverview(); svLoadLog(); }
  else if (tab === 'mods' || tab === 'resourcepacks') { svRenderCatalog(tab); const c = SV.catalog[tab]; if (!c.loaded && !c.loading && (tab !== 'mods' || SV.content.mods_supported)) svSearchCatalog(tab, true); }
  else if (tab === 'players') { svLoadModeration(); }
  else if (tab === 'properties') { svLoadProperties(); }
  else if (tab === 'backups') { svLoadBackups(); }
  else if (tab === 'console') { svUpdateRconBadge(); svLoadModeration(); setTimeout(() => $('srvConsoleInput')?.focus(), 30); }
}

function bindServersEvents() {
  const page = $('page-servers');
  if (!page) return;
  $('btnSrvNew')?.addEventListener('click', svOpenCreateModal);
  $('btnSrvEmptyNew')?.addEventListener('click', svOpenCreateModal);
  $('btnSrvSave')?.addEventListener('click', svSave);
  $('btnSrvPrepare')?.addEventListener('click', svPrepare);
  $('btnSrvStart')?.addEventListener('click', svStart);
  $('btnSrvStop')?.addEventListener('click', svStop);
  $('btnSrvDelete')?.addEventListener('click', svDelete);
  $('btnSrvFolder')?.addEventListener('click', async () => { const id = svCurrentId(); if (!id) return; try { await callApi('open_server_folder', id); } catch (e) { toast(e.message || String(e), 'error'); } });
  $('btnSrvCopy')?.addEventListener('click', () => { const s = svCurrent(); if (s) svCopy(s.connect_address, 'Адрес скопирован: ' + s.connect_address); });
  $('btnSrvInvite')?.addEventListener('click', () => { const s = svCurrent(); if (s) svCopy(svInviteText(s), 'Приглашение для друзей скопировано'); });
  $('btnSrvLogRefresh')?.addEventListener('click', svLoadLog);
  $('btnSrvConsoleSend')?.addEventListener('click', () => { const inp = $('srvConsoleInput'); const v = inp.value; inp.value = ''; svSendConsole(v); });
  $('srvConsoleInput')?.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); const inp = e.target; const v = inp.value; inp.value = ''; svSendConsole(v); } });

  page.addEventListener('click', async (e) => {
    const srvBtn = e.target.closest('[data-srv-id]');
    if (srvBtn) {
      const id = srvBtn.dataset.srvId;
      if (id && id !== SV.selectedId) {
        SV.selectedId = id; SV.tab = 'overview';
        SV.catalog.mods.loaded = false; SV.catalog.resourcepacks.loaded = false;
        SV.moderation = null; SV.console = [];
        svRenderList();
        await svLoadSelected();
      }
      return;
    }
    const tabBtn = e.target.closest('[data-srv-tab]');
    if (tabBtn) { svShowTab(tabBtn.dataset.srvTab); return; }
    const searchBtn = e.target.closest('[data-srv-search]');
    if (searchBtn) { svSearchCatalog(searchBtn.dataset.srvSearch); return; }
    const instBtn = e.target.closest('[data-srv-install]');
    if (instBtn) { svInstall(instBtn.dataset.kind, instBtn.dataset.srvInstall); return; }
    const delBtn = e.target.closest('[data-srv-content-del]');
    if (delBtn) { svDeleteContent(delBtn.dataset.srvContentDel); return; }
    const rpBtn = e.target.closest('[data-srv-rp-toggle]');
    if (rpBtn) { svToggleResourcepack(rpBtn.dataset.srvRpToggle); return; }
    const refreshPlayers = e.target.closest('#btnSrvPlayersRefresh');
    if (refreshPlayers) { await svLoadModeration(); return; }
    const playerBtn = e.target.closest('[data-srv-player]');
    if (playerBtn) {
      const action = playerBtn.dataset.srvPlayer; const player = playerBtn.dataset.player;
      if (action === 'kick' || action === 'ban') { svOpenPlayerActionModal(action, player); return; }
      playerBtn.disabled = true;
      try { await svPlayerAction(action, player, ''); }
      catch (err) { toast(err.message || String(err), 'error', 6000); }
      finally { playerBtn.disabled = false; }
      return;
    }
    const quick = e.target.closest('[data-srv-cmd]');
    if (quick) { svSendConsole(quick.dataset.srvCmd); return; }
    const propsSave = e.target.closest('[data-srv-props-save]');
    if (propsSave) { svSaveProperties(); return; }
    const propsRefresh = e.target.closest('[data-srv-props-refresh]');
    if (propsRefresh) { svLoadProperties(); return; }
    const backupCreate = e.target.closest('[data-srv-backup-create]');
    if (backupCreate) { svCreateBackup(); return; }
    const backupOpen = e.target.closest('[data-srv-backup-open]');
    if (backupOpen) { const id = svCurrentId(); if (id) { try { await callApi('open_server_backups_folder', id); } catch (err) { toast(err.message || String(err), 'error'); } } return; }
    const backupRestore = e.target.closest('[data-srv-backup-restore]');
    if (backupRestore) { svRestoreBackup(backupRestore.dataset.srvBackupRestore); return; }
    const backupDel = e.target.closest('[data-srv-backup-del]');
    if (backupDel) { svDeleteBackup(backupDel.dataset.srvBackupDel); return; }
    const infoBtn = e.target.closest('[data-srv-detail]');
    if (infoBtn) { svOpenContentDetail(infoBtn.dataset.srvDetail, infoBtn.dataset.kind || 'mods'); return; }
    const detailRow = e.target.closest('.sv-inst-row.has-detail, .sv-res-row.has-detail');
    if (detailRow && !e.target.closest('button, input, label, a')) {
      svOpenContentDetail(detailRow.dataset.svProject, detailRow.dataset.svKind || 'mods');
    }
  });
  page.addEventListener('keydown', (e) => {
    const row = e.target.closest && e.target.closest('.sv-inst-row.has-detail, .sv-res-row.has-detail');
    if (row && (e.key === 'Enter' || e.key === ' ') && !e.target.closest('button, input, label, a')) {
      e.preventDefault();
      svOpenContentDetail(row.dataset.svProject, row.dataset.svKind || 'mods');
      return;
    }
    if (e.key !== 'Enter') return;
    const inp = e.target;
    if (inp && inp.id === 'svSearch-mods') { e.preventDefault(); svSearchCatalog('mods'); }
    if (inp && inp.id === 'svSearch-resourcepacks') { e.preventDefault(); svSearchCatalog('resourcepacks'); }
  });
  clearInterval(SV.logTimer);
  SV.logTimer = setInterval(() => {
    if (S.page === 'servers' && SV.tab === 'overview' && SV.selectedId && !SV.busy) svLoadLog();
  }, 3000);
}
