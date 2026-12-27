/* Мини-Лаунчер — содержимое инстанса: моды, ресурспаки, шейдеры */
'use strict';

const CONTENT_CATEGORY_LABELS = {
  optimization: 'Оптимизация', utility: 'Утилиты', library: 'Библиотеки', 'api-and-library': 'API и библиотеки',
  adventure: 'Приключения', decoration: 'Декор', worldgen: 'Генерация мира', equipment: 'Снаряжение',
  food: 'Еда', magic: 'Магия', technology: 'Технологии', storage: 'Хранилище', management: 'Управление',
  tweaks: 'Твики', 'vanilla-like': 'Vanilla-like', realistic: 'Реалистичные', simplistic: 'Простые',
  themed: 'Тематические', shaders: 'Шейдеры', 'data-packs': 'Датапаки', 'mod-support': 'Поддержка модов',
  'gui-replacement': 'Интерфейс', 'game-mechanics': 'Механики', 'mobs': 'Мобы', 'environment': 'Окружение',
};
function contentCategoryLabel(cat) {
  const raw = String(cat || '').trim();
  if (!raw) return 'Без категории';
  return CONTENT_CATEGORY_LABELS[raw.toLowerCase()] || raw.replace(/-/g, ' ').replace(/^./, (c) => c.toUpperCase());
}

function contentRowHtml(item, kind) {
  const badges = [];
  if (item.registered) badges.push(`<span class="badge ${item.source === 'modrinth' ? 'accent' : item.source === 'curseforge' ? 'amber' : ''}">${esc(sourceLabel(item.source))}</span>`);
  else badges.push('<span class="badge line">нет в Modrinth</span>');
  if (item.auto) badges.push('<span class="badge purple">зависимость</span>');
  if (!item.enabled) badges.push('<span class="badge line">выключен</span>');
  if (Array.isArray(item.categories) && item.categories.length) badges.push(`<span class="badge line">${esc(contentCategoryLabel(item.categories[0]))}</span>`);
  const version = item.version_number ? ` · ${esc(item.version_number)}` : '';
  const usefulTitle = item.version_name || item.title || item.filename;
  return `<div class="content-row ${item.enabled ? '' : 'disabled'}" data-kind="${esc(kind)}" data-filename="${esc(item.filename)}" data-title="${esc(item.title)}">
    ${itemIcon({ title: item.title, icon_url: item.icon_url })}
    <div class="content-info">
      <b title="${esc(item.title)}">${esc(item.title)}${badges.length ? `<span class="badges">${badges.join('')}</span>` : ''}</b>
      <small title="${esc(item.actual_name)} · ${esc(usefulTitle)}">${esc(item.actual_name)}${version} · ${item.is_dir ? 'папка' : 'файл'}${item.auto ? ' · установлен как зависимость' : ''}</small>
    </div>
    <span class="content-size" title="${fmtNum(item.size)} байт">${esc(item.size_h || fmtSize(item.size))}</span>
    <div class="content-actions">
      ${item.url ? `<button type="button" class="row-btn" data-c-action="open" title="Открыть страницу проекта">${icon('external')}</button>` : ''}
      <label class="switch" title="${item.enabled ? 'Отключить, не удаляя файл' : 'Включить обратно'}"><input type="checkbox" data-c-action="toggle" ${item.enabled ? 'checked' : ''} aria-label="Включить или отключить"><span></span></label>
      <button type="button" class="row-btn danger" data-c-action="delete" title="Удалить файл">${icon('trash')}</button>
    </div>
  </div>`;
}

function renderContent() {
  const inst = activeInstance();
  const data = S.content.data;
  const tabs = $('contentTabs');
  const notice = $('contentNotice');
  const list = $('contentList');
  const empty = $('contentEmpty');

  if (!inst) {
    $('contentTitle').textContent = 'Содержимое';
    $('contentSub').textContent = 'Сначала создайте инстанс';
    $('tabCountMods').textContent = '0';
    $('tabCountResourcepacks').textContent = '0';
    $('tabCountShaderpacks').textContent = '0';
    tabs.classList.add('hidden');
    notice.className = 'notice hidden';
    notice.innerHTML = '';
    list.innerHTML = '';
    empty.classList.remove('hidden');
    empty.innerHTML = `<div class="empty-ic">${icon('layers')}</div><h3>Нет активного инстанса</h3>
      <p>Создайте инстанс — и здесь появится список его модов, ресурспаков и шейдеров с возможностью включать, отключать и удалять файлы.</p>
      <div class="empty-actions"><button type="button" class="btn btn-primary" data-new-instance>${icon('plus')}Создать инстанс</button></div>`;
    return;
  }
  tabs.classList.remove('hidden');
  $('contentTitle').textContent = inst.name;

  const validTabs = ['mods', 'resourcepacks', 'shaderpacks'];
  if (!validTabs.includes(S.content.tab)) S.content.tab = 'mods';
  const tab = S.content.tab;

  if (S.content.error) {
    $('contentSub').textContent = 'Не удалось прочитать содержимое папки';
    notice.className = 'notice hidden';
    notice.innerHTML = '';
    list.innerHTML = '';
    empty.classList.remove('hidden');
    empty.innerHTML = `<div class="empty-ic" style="background:rgba(255,107,122,.1);color:#ff9ba5">${icon('warning')}</div><h3>Не удалось загрузить содержимое</h3>
      <p>${esc(S.content.error)}</p>
      <div class="empty-actions"><button type="button" class="btn btn-primary btn-sm" data-content-retry>${icon('refresh')}Повторить</button></div>`;
    return;
  }

  if (!data) {
    $('contentSub').textContent = 'Загрузка…';
    empty.classList.add('hidden');
    if (!list.children.length) {
      list.innerHTML = `<div class="content-row"><div class="skeleton" style="width:38px;height:38px;border-radius:10px"></div><div style="flex:1"><div class="skeleton sk-line w60" style="margin-bottom:7px"></div><div class="skeleton sk-line w40"></div></div><div class="skeleton sk-line w40" style="width:54px"></div></div>`.repeat(3);
    }
    return;
  }

  const counts = data.counts || { mods: 0, resourcepacks: 0, shaderpacks: 0 };
  $('tabCountMods').textContent = String(counts.mods || 0);
  $('tabCountResourcepacks').textContent = String(counts.resourcepacks || 0);
  $('tabCountShaderpacks').textContent = String(counts.shaderpacks || 0);
  const total = (counts.mods || 0) + (counts.resourcepacks || 0) + (counts.shaderpacks || 0);
  $('contentSub').textContent = `${inst.game_dir} · всего файлов: ${total} · ${fmtSize(data.total_size || 0)}`;
  $('contentSub').title = inst.game_dir || '';
  $('btnContentFolder').querySelector('span').textContent = `Открыть папку ${KIND_ACC[tab]}`;
  tabs.querySelectorAll('.chip').forEach((b) => b.classList.toggle('active', b.dataset.kind === tab));

  const notices = [];
  if (S.running[inst.id]) notices.push({ type: 'warn', text: 'Minecraft запущен — включение, отключение и удаление файлов применятся только после перезапуска игры.' });
  if (tab === 'shaderpacks' && inst.loader === 'vanilla') notices.push({ type: 'info', text: 'Шейдеры не работают в Vanilla. Создайте Fabric или NeoForge-инстанс — Iris установится автоматически вместе с шейдером.' });
  else if (tab === 'shaderpacks' && inst.loader === 'forge') notices.push({ type: 'info', text: 'Для шейдеров на Forge нужен Oculus или OptiFine — установите его из каталога.' });
  if (tab === 'mods' && inst.loader === 'vanilla') notices.push({ type: 'warn', text: 'В Vanilla-инстансе моды не загружаются игрой. Установить их вручную можно, но работать они не будут.' });
  if (notices.length) {
    const type = notices.some((n) => n.type === 'warn') ? 'warn' : 'info';
    notice.className = `notice ${type}`;
    notice.innerHTML = `${icon(type === 'warn' ? 'warning' : 'info')}<div style="flex:1">${notices.map((n) => `<div style="margin:2px 0">${esc(n.text)}</div>`).join('')}</div>`;
  } else {
    notice.className = 'notice hidden';
    notice.innerHTML = '';
  }

  const items = (data.groups && data.groups[tab]) || [];
  if (!items.length) {
    list.innerHTML = '';
    empty.classList.remove('hidden');
    if (tab === 'mods' && inst.loader === 'vanilla') {
      empty.innerHTML = `<div class="empty-ic">${icon('cube')}</div><h3>Моды не загрузятся в Vanilla</h3>
        <p>Создайте инстанс Fabric, Forge, NeoForge или Quilt — каталог сам подберёт совместимые версии и обязательные зависимости.</p>
        <div class="empty-actions"><button type="button" class="btn btn-primary" data-new-instance>${icon('plus')}Создать инстанс</button><button type="button" class="btn btn-secondary" data-open-folder="mods">${icon('folder-open')}Открыть папку mods</button></div>`;
    } else if (tab === 'shaderpacks' && inst.loader === 'vanilla') {
      empty.innerHTML = `<div class="empty-ic">${icon('sparkle')}</div><h3>Шейдеры требуют Iris</h3>
        <p>Iris работает в Fabric и NeoForge-инстансах. Создайте такой инстанс — затем установите шейдер из каталога, и Iris с зависимостями скачается автоматически.</p>
        <div class="empty-actions"><button type="button" class="btn btn-primary" data-new-instance>${icon('plus')}Создать инстанс</button><button type="button" class="btn btn-secondary" data-open-folder="shaderpacks">${icon('folder-open')}Открыть папку shaderpacks</button></div>`;
    } else {
      const hints = {
        mods: 'Установите мод из каталога — совместимая версия и обязательные зависимости (например, Fabric API) скачаются автоматически.',
        resourcepacks: 'Установите ресурспак из каталога или скопируйте .zip в папку resourcepacks — файл сразу появится здесь.',
        shaderpacks: 'Установите шейдер из каталога: для Fabric/NeoForge лаунчер сам поставит Iris и его зависимости.',
      };
      empty.innerHTML = `<div class="empty-ic">${icon(tab === 'mods' ? 'cube' : tab === 'resourcepacks' ? 'layers' : 'sparkle')}</div><h3>Пока пусто</h3>
        <p>${esc(hints[tab])}</p>
        <div class="empty-actions"><button type="button" class="btn btn-primary" data-open-catalog="${KIND_TO_TYPE[tab]}">${icon('catalog')}Открыть каталог</button><button type="button" class="btn btn-secondary" data-open-folder="${tab}">${icon('folder-open')}Открыть папку</button></div>`;
    }
  } else {
    empty.classList.add('hidden');
    list.innerHTML = items.map((it) => contentRowHtml(it, tab)).join('');
    wireImages(list);
  }
}

async function loadContent(showSkeleton = false) {
  const inst = activeInstance();
  S.content.error = null;
  if (!inst) { S.content.data = null; S.content.loading = false; renderContent(); return; }
  S.content.loading = true;
  if (showSkeleton) {
    S.content.data = null;
    const list = $('contentList');
    $('contentEmpty').classList.add('hidden');
    $('contentNotice').className = 'notice hidden';
    list.innerHTML = `<div class="content-row"><div class="skeleton" style="width:38px;height:38px;border-radius:10px"></div><div style="flex:1"><div class="skeleton sk-line w60" style="margin-bottom:7px"></div><div class="skeleton sk-line w40"></div></div><div class="skeleton sk-line w40" style="width:54px"></div></div>`.repeat(4);
    $('contentSub').textContent = 'Загрузка содержимого…';
  }
  try {
    const res = await callApi('get_content', inst.id);
    if (S.activeId !== inst.id) return;
    S.content.data = res;
    S.content.loading = false;
    setInstalledFromContent(res);
    renderContent();
  } catch (e) {
    if (S.activeId !== inst.id) return;
    S.content.loading = false;
    S.content.data = null;
    S.content.error = e.message || String(e);
    renderContent();
  }
}

async function enterContent() {
  renderContent();
  await loadContent(true);
}

function confirmDeleteContent(item) {
  const inst = activeInstance();
  if (!inst) return;
  confirmAction({
    title: 'Удалить файл?',
    message: `<b>${esc(item.title)}</b><br><span style="color:var(--muted);font-size:12px">${esc(item.actual_name)}</span><br><br>Файл будет удалён из папки <b>${esc(item.kind)}</b> инстанса «${esc(inst.name)}». Это действие нельзя отменить.`,
    confirmLabel: 'Удалить файл',
    danger: true,
    onConfirm: async () => {
      const res = await callApi('delete_content', inst.id, item.kind, item.filename);
      if (S.activeId === inst.id) {
        S.content.data = res;
        setInstalledFromContent(res);
        renderContent();
      }
      await refreshState({ notify: false });
      toast('Файл удалён', 'success', 2600);
    },
  });
}

async function onToggleContent(row, input) {
  const inst = activeInstance();
  if (!inst) return;
  const kind = row.dataset.kind;
  const filename = row.dataset.filename;
  const title = row.dataset.title || filename;
  const enabled = input.checked;
  input.disabled = true;
  try {
    const res = await callApi('set_content_enabled', inst.id, kind, filename, enabled);
    if (S.activeId === inst.id) {
      S.content.data = res;
      setInstalledFromContent(res);
      renderContent();
    }
    toast(enabled ? `«${title}» включён` : `«${title}» отключён`, 'success', 2200);
  } catch (e) {
    input.checked = !enabled;
    input.disabled = false;
    toast(e.message || String(e), 'error', 6000);
  }
}

function bindContentEvents() {
  if (!$('contentTabs')) return;
  $('contentTabs').addEventListener('click', (e) => {
    const b = e.target.closest('[data-kind]');
    if (!b) return;
    S.content.tab = b.dataset.kind;
    renderContent();
  });
  $('btnContentRefresh').addEventListener('click', () => loadContent(true));
  $('btnContentFolder').addEventListener('click', () => openFolder(S.content.tab));
  $('btnContentCloseFolders').addEventListener('click', closeFolders);
  $('btnContentCatalog').addEventListener('click', () => {
    S.catalog.type = KIND_TO_TYPE[S.content.tab] || 'mod';
    S.catalog.source = 'modrinth';
    navigate('catalog');
  });
  $('contentNotice').addEventListener('click', (e) => {
    if (e.target.closest('[data-content-retry]')) loadContent(true);
  });
  $('contentEmpty').addEventListener('click', (e) => {
    if (e.target.closest('[data-content-retry]')) loadContent(true);
  });
  $('contentList').addEventListener('change', (e) => {
    const input = e.target.closest('input[data-c-action="toggle"]');
    if (!input) return;
    const row = input.closest('.content-row');
    if (row) onToggleContent(row, input);
  });
  $('contentList').addEventListener('click', (e) => {
    const action = e.target.closest('[data-c-action]');
    if (!action || action.dataset.cAction === 'toggle') return;
    const row = action.closest('.content-row');
    if (!row) return;
    const filename = row.dataset.filename;
    const data = S.content.data;
    if (!data) return;
    const items = (data.groups && data.groups[S.content.tab]) || [];
    const item = items.find((x) => x.filename === filename && x.kind === row.dataset.kind);
    if (!item) return;
    if (action.dataset.cAction === 'delete') confirmDeleteContent(item);
    else if (action.dataset.cAction === 'open' && item.url) openUrl(item.url);
  });
}
