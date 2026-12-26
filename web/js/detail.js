/* Мини-Лаунчер — карточка проекта (drawer) и установка из каталога */
'use strict';


function closeLightbox() {
  const root = $('lightboxRoot');
  if (root) root.innerHTML = '';
}

function openLightbox(url, title = '') {
  const root = $('lightboxRoot');
  if (!root || !url) return;
  root.innerHTML = `<div class="lightbox" role="dialog" aria-modal="true" aria-label="Просмотр изображения">
    <div class="lightbox-bar">
      <span class="lightbox-title">${esc(title || 'Изображение')} · клик по картинке — масштаб 1:1</span>
      <div class="lightbox-actions">
        <button type="button" class="btn btn-secondary btn-sm" id="lightboxOriginal">${icon('external')}<span>Открыть оригинал</span></button>
        <button type="button" class="btn btn-ghost btn-sm icon-btn" id="lightboxClose" title="Закрыть">${icon('close')}</button>
      </div>
    </div>
    <div class="lightbox-stage" id="lightboxStage"><img src="${esc(url)}" alt="${esc(title || '')}" referrerpolicy="no-referrer" data-fb></div>
  </div>`;
  wireImages(root);
  const close = $('lightboxClose');
  if (close) close.addEventListener('click', closeLightbox);
  const orig = $('lightboxOriginal');
  if (orig) orig.addEventListener('click', () => openUrl(url));
  const stage = $('lightboxStage');
  if (stage) stage.addEventListener('click', (e) => {
    if (e.target.closest('.lightbox-actions')) return;
    stage.classList.toggle('zoomed');
  });
}

function currentDetailVersion() {
  if (!S.detail || !S.detail.data) return null;
  const vs = S.detail.data.versions || [];
  return vs.find((v) => String(v.version_id) === String(S.detail.selectedVersion)) || null;
}

function depsHtml(v, autoDeps, autoNote) {
  if (!v) {
    return `<div class="auto-note">${icon('warning')}<span>Совместимого файла для этого инстанса нет. Измените версию Minecraft или загрузчик в настройках инстанса либо выберите другой проект.</span></div>`;
  }
  const parts = [];
  const deps = v.dependencies || [];
  const req = deps.filter((d) => d.type === 'required');
  const opt = deps.filter((d) => d.type === 'optional');
  if (req.length) {
    parts.push(`<div class="dep-line"><span>Обязательные зависимости:</span>${req.map((d) => `<span class="dep-chip required" title="Будет установлено автоматически">${esc(d.title || d.project_id)}</span>`).join('')}</div>`);
  }
  if (opt.length) {
    parts.push(`<div class="dep-line"><span>Необязательные:</span>${opt.map((d) => `<span class="dep-chip optional" title="Не устанавливается автоматически">${esc(d.title || d.project_id)}</span>`).join('')}</div>`);
  }
  const autos = autoDeps || [];
  if (autos.length) {
    parts.push(`<div class="dep-line"><span>Установится вместе с шейдером:</span>${autos.map((d) => `<span class="dep-chip auto">${esc(d.title || d.project_id)}</span>`).join('')}</div>`);
  }
  if (autoNote) {
    const ok = /^(Для шейдера автоматически|Iris уже выбран)/.test(autoNote);
    parts.push(`<div class="auto-note ${ok ? 'ok' : ''}">${icon(ok ? 'check' : 'info')}<span>${esc(autoNote)}</span></div>`);
  }
  if (!parts.length) {
    parts.push('<div class="dep-line"><span>Обязательных зависимостей нет — файл можно устанавливать сразу.</span></div>');
  }
  return parts.join('');
}

function updateDetailInstallButton() {
  const btn = $('detailInstallBtn');
  if (!btn || !S.detail || !S.detail.data) return;
  const d = S.detail.data;
  const key = d.uid || `${d.source}:${d.id}`;
  const v = currentDetailVersion();
  if (S.installing.has(key)) {
    btn.disabled = true;
    btn.className = 'btn btn-secondary btn-sm';
    btn.innerHTML = '<span class="spinner" style="width:12px;height:12px"></span><span>Установка…</span>';
    btn.title = 'Идёт установка';
    return;
  }
  const can = canInstallItem(d);
  const targetInst = activeInstance();
  const targetName = targetInst ? targetInst.name : 'активный инстанс';
  if (!v) {
    btn.disabled = true;
    btn.className = 'btn btn-secondary btn-sm';
    btn.innerHTML = `${icon('warning')}<span>Нет версии</span>`;
    btn.title = 'Нет совместимого файла для активного инстанса';
    return;
  }
  if (!can.ok) {
    btn.disabled = true;
    btn.className = 'btn btn-secondary btn-sm';
    btn.innerHTML = `${icon('warning')}<span>Недоступно</span>`;
    btn.title = can.reason;
    return;
  }
  const entry = S.installedByKey.get(`${d.source}:${String(d.id)}`);
  btn.disabled = false;
  if (entry && String(entry.version_id) === String(v.version_id)) {
    btn.className = 'btn btn-installed btn-sm';
    btn.innerHTML = `${icon('check')}<span>Установлено</span>`;
    btn.title = 'Установить заново';
  } else if (entry) {
    btn.className = 'btn btn-primary btn-sm';
    btn.innerHTML = `${icon('refresh')}<span>Сменить версию</span>`;
    btn.title = `Установить выбранную версию в «${targetName}»`;
  } else {
    btn.className = 'btn btn-primary btn-sm';
    btn.innerHTML = `${icon('download')}<span>Установить</span>`;
    btn.title = `Скачать файл и зависимости в «${targetName}»`;
  }
}

function updateDetailVersionUI() {
  if (!S.detail || !S.detail.data) return;
  const d = S.detail.data;
  const v = currentDetailVersion();
  const deps = $('detailDeps');
  if (deps) deps.innerHTML = depsHtml(v, d.auto_dependencies, d.auto_note);
  const foot = $('detailFootNote');
  if (foot) foot.textContent = v ? `${v.filename} · ${fmtSize(v.size)} · ${versionTypeLabel(v.version_type)}` : 'Совместимых файлов нет';
  updateDetailInstallButton();
}

function detailSkeletonHtml() {
  return `<div class="drawer-overlay" data-overlay="1"><aside class="drawer" role="dialog" aria-modal="true">
    <button type="button" class="drawer-close" data-close-modal title="Закрыть">${icon('close')}</button>
    <div class="drawer-scroll"><div class="detail-skeleton"><div class="skeleton sk-gallery"></div><div class="sk-body">
      <div style="display:flex;gap:12px;align-items:center"><div class="skeleton" style="width:64px;height:64px;border-radius:16px"></div><div style="flex:1"><div class="skeleton sk-line w60" style="height:16px;margin-bottom:8px"></div><div class="skeleton sk-line w40"></div></div></div>
      <div class="skeleton sk-line" style="height:78px;border-radius:14px;margin-top:6px"></div>
      <div class="skeleton sk-line w80"></div><div class="skeleton sk-line"></div><div class="skeleton sk-line"></div><div class="skeleton sk-line w60"></div>
    </div></div></div>
  </aside></div>`;
}

function detailErrorHtml(error) {
  const item = S.detail && S.detail.item;
  return `<div class="drawer-overlay" data-overlay="1"><aside class="drawer" role="dialog" aria-modal="true">
    <button type="button" class="drawer-close" data-close-modal title="Закрыть">${icon('close')}</button>
    <div class="drawer-scroll"><div class="empty" style="padding:70px 26px">
      <div class="empty-ic" style="background:rgba(255,107,122,.1);color:#ff9ba5">${icon('warning')}</div>
      <h3>Не удалось открыть карточку</h3>
      <p>${esc(error || 'Неизвестная ошибка')}</p>
      <div class="empty-actions"><button type="button" class="btn btn-primary btn-sm" id="detailRetry">${icon('refresh')}Повторить</button><button type="button" class="btn btn-secondary btn-sm" data-close-modal>Закрыть</button></div>
      ${item && item.url ? `<a class="btn btn-ghost btn-sm" href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">${icon('external')}Открыть на сайте</a>` : ''}
    </div></div>
  </aside></div>`;
}

function renderDetail() {
  if (!S.detail) return;
  if (S.detail.loading) { openModal(detailSkeletonHtml()); return; }
  if (S.detail.error) { openModal(detailErrorHtml(S.detail.error)); bindDetailRetry(); return; }
  const d = S.detail.data;
  if (!d) return;

  const gallery = d.gallery || [];
  let gi = gallery.length ? clampNum(Number(S.detail.galleryIndex) || 0, 0, gallery.length - 1) : 0;
  S.detail.galleryIndex = gi;
  const cur = gallery[gi];
  let galleryHtml = '';
  if (cur) {
    galleryHtml += `<img class="gallery-img" src="${esc(cur.url)}" alt="${esc(cur.title || '')}" data-gallery-main data-fb referrerpolicy="no-referrer">`;
    galleryHtml += '<div class="gallery-shade"></div>';
    if (gallery.length > 1) {
      galleryHtml += `<button type="button" class="gallery-nav prev" data-gallery-step="-1" title="Предыдущее изображение">${icon('chevron-left')}</button>
        <button type="button" class="gallery-nav next" data-gallery-step="1" title="Следующее изображение">${icon('chevron-right')}</button>
        <span class="gallery-dots">${gi + 1} / ${gallery.length}</span>`;
    }
    const cap = [cur.title, cur.description].filter(Boolean).join(' — ');
    if (cap) galleryHtml += `<div class="gallery-caption">${esc(cap)}</div>`;
  } else {
    galleryHtml += `<div class="gallery-placeholder">${icon('catalog')}</div><div class="gallery-shade"></div>`;
  }

  const author = d.author || (S.detail.item && S.detail.item.author) || '';
  const versions = d.versions || [];
  const selected = S.detail.selectedVersion || (versions[0] ? versions[0].version_id : '');
  S.detail.selectedVersion = selected || null;
  const v = currentDetailVersion();
  const inst = activeInstance();
  const optionHtml = versions.length
    ? versions.map((ver) => `<option value="${esc(ver.version_id)}" ${String(ver.version_id) === String(selected) ? 'selected' : ''} title="${esc(ver.filename)}">${ver.version_type !== 'release' ? '[' + versionTypeLabel(ver.version_type) + '] ' : ''}${esc(ver.name || ver.version_number)} · ${esc(fmtSize(ver.size))}</option>`).join('')
    : '<option value="">Нет совместимых версий</option>';
  const tagsHtml = [
    `<span class="badge accent">${esc(TYPE_NAMES[d.project_type] || d.project_type)}</span>`,
    ...(d.categories || []).slice(0, 8).map((c) => `<span class="tag">${esc(c)}</span>`),
  ].join('');
  const loaders = (d.loaders || []).slice(0, 3).join(', ');

  const body = `<div class="gallery">${galleryHtml}</div>
    <div class="detail-body">
      <div class="detail-head">
        ${itemIcon({ title: d.title, icon_url: d.icon_url }, 'lg')}
        <div class="detail-title">
          <h2>${esc(d.title)}</h2>
          <div class="detail-by">${author ? `автор <b>${esc(author)}</b> · ` : ''}${esc(d.source_label || sourceLabel(d.source))}${d.updated ? ' · обновлён ' + esc(fmtDate(d.updated)) : ''}${loaders ? ' · ' + esc(loaders) : ''}</div>
        </div>
      </div>
      ${gallery.length > 1 ? `<div class="thumbs">${gallery.map((g, idx) => `<button type="button" class="thumb ${idx === gi ? 'active' : ''}" data-gallery-idx="${idx}" title="${esc(g.title || '')}"><img src="${esc(g.thumbnail || g.url)}" alt="" loading="lazy" data-fb referrerpolicy="no-referrer"></button>`).join('')}</div>` : ''}
      <div class="detail-tags">${tagsHtml}</div>
      <div class="detail-stats">
        <div class="dstat"><small>Скачивания</small><b title="${fmtNum(d.downloads)}">${fmtCompact(d.downloads)}</b></div>
        <div class="dstat"><small>${d.source === 'curseforge' ? 'Лайки' : 'Подписчики'}</small><b title="${fmtNum(d.follows)}">${fmtCompact(d.follows)}</b></div>
        <div class="dstat"><small>Обновлён</small><b>${fmtDate(d.updated)}</b></div>
        <div class="dstat"><small>Лицензия</small><b title="${esc((d.license && d.license.name) || '—')}">${esc((d.license && d.license.name) || '—')}</b></div>
      </div>
      <div class="install-panel">
        <div class="install-row">
          <div class="field">
            <label for="detailVersion">Версия для Minecraft ${esc(d.mc_version)} · ${esc(loaderName(d.loader))}</label>
            <select id="detailVersion" class="select" ${versions.length ? '' : 'disabled'}>${optionHtml}</select>
          </div>
          <span class="badge ${inst ? 'cyan' : 'red'}" title="Активный инстанс">${inst ? esc(inst.name) : 'нет инстанса'}</span>
        </div>
        <div id="detailDeps">${depsHtml(v, d.auto_dependencies, d.auto_note)}</div>
      </div>
      <div class="detail-section-title">Описание</div>
      <div class="detail-description">${sanitizeHtml(d.body_html) || '<p>Автор не добавил описание.</p>'}</div>
    </div>`;

  const footNote = v ? `${v.filename} · ${fmtSize(v.size)} · ${versionTypeLabel(v.version_type)}` : 'Совместимых файлов нет';
  openModal(`<div class="drawer-overlay" data-overlay="1"><aside class="drawer" role="dialog" aria-modal="true" aria-label="${esc(d.title)}">
    <button type="button" class="drawer-close" data-close-modal title="Закрыть">${icon('close')}</button>
    <div class="drawer-scroll">${body}</div>
    <div class="drawer-foot">
      <span class="foot-note" id="detailFootNote">${esc(footNote)}</span>
      <div class="foot-actions">
        <a class="btn btn-secondary btn-sm" href="${esc(d.url)}" target="_blank" rel="noopener noreferrer">${icon('external')}<span>${esc(d.source_label || sourceLabel(d.source))}</span></a>
        <button type="button" class="btn btn-primary btn-sm" id="detailInstallBtn"></button>
      </div>
    </div>
  </aside></div>`);

  const root = $('modalRoot');
  wireImages(root);
  root.querySelectorAll('[data-gallery-idx]').forEach((b) => b.addEventListener('click', () => {
    if (!S.detail) return;
    S.detail.galleryIndex = Number(b.dataset.galleryIdx) || 0;
    renderDetail();
  }));
  root.querySelectorAll('[data-gallery-step]').forEach((b) => b.addEventListener('click', () => {
    if (!S.detail || !gallery.length) return;
    const step = Number(b.dataset.galleryStep) || 0;
    S.detail.galleryIndex = (S.detail.galleryIndex + step + gallery.length) % gallery.length;
    renderDetail();
  }));
  const mainImg = root.querySelector('[data-gallery-main]');
  if (mainImg && cur) mainImg.addEventListener('click', () => openLightbox(cur.url, d.title));
  root.querySelectorAll('.detail-description img').forEach((im) => im.addEventListener('click', () => openLightbox(im.currentSrc || im.src, im.alt || d.title)));
  const sel = $('detailVersion');
  if (sel) sel.addEventListener('change', () => {
    if (!S.detail) return;
    S.detail.selectedVersion = sel.value || null;
    updateDetailVersionUI();
  });
  const installBtn = $('detailInstallBtn');
  if (installBtn) installBtn.addEventListener('click', () => {
    if (!S.detail || !S.detail.data) return;
    const item = S.detail.item;
    const versionId = S.detail.selectedVersion;
    installCatalogItem(item, { version_id: versionId, meta: S.detail.data, fromDetail: true });
  });
  updateDetailInstallButton();
}

function bindDetailRetry() {
  const btn = $('detailRetry');
  if (!btn) return;
  btn.addEventListener('click', () => {
    const item = S.detail && S.detail.item;
    if (item) openDetail(item);
  });
}

async function openDetail(item) {
  const inst = activeInstance();
  if (!inst) { toast('Сначала создайте инстанс', 'warn'); return; }
  if (!item) return;
  closeModal();
  S.detail = { open: true, item, data: null, loading: true, error: null, galleryIndex: 0, selectedVersion: null };
  renderDetail();
  try {
    const res = await callApi('catalog_detail', inst.id, item.source, item.id);
    if (!S.detail || S.detail.item.uid !== item.uid) return;
    S.detail.data = res.detail;
    S.detail.loading = false;
    S.detail.error = null;
    S.detail.galleryIndex = 0;
    const vs = res.detail.versions || [];
    S.detail.selectedVersion = vs.length ? vs[0].version_id : null;
    try { await ensureInstalledKeys(false); } catch (_) { /* ignore */ }
    if (!S.detail || S.detail.item.uid !== item.uid) return;
    renderDetail();
  } catch (e) {
    if (!S.detail || S.detail.item.uid !== item.uid) return;
    S.detail.loading = false;
    S.detail.error = e.message || String(e);
    renderDetail();
  }
}

async function installCatalogItem(item, opts = {}) {
  const inst = activeInstance();
  if (!inst) { toast('Сначала создайте инстанс', 'warn'); return; }
  if (!item) return;
  const key = item.uid || `${item.source}:${item.id}`;
  if (S.installing.has(key)) return;
  const can = canInstallItem(item);
  if (!can.ok) { toast(can.reason, 'warn', 4200); return; }
  const meta = opts.meta || item;
  if (opts.fromDetail && !opts.version_id) { toast('Для этого инстанса нет совместимой версии', 'warn'); return; }

  S.installing.add(key);
  if (S.detail && S.detail.item && S.detail.item.uid === key) updateDetailInstallButton();
  if (S.page === 'catalog') renderCatalogResults();

  try {
    const res = await callApi('start_project_install', {
      instance_id: inst.id,
      source: item.source,
      project_id: String(item.id),
      project_type: meta.project_type || item.project_type || 'mod',
      version_id: opts.version_id || null,
      title: meta.title || item.title || '',
      slug: meta.slug || item.slug || '',
      icon_url: meta.icon_url || item.icon_url || '',
      author: meta.author || item.author || '',
      url: meta.url || item.url || '',
    });
    watchTask(res.task, {
      onDone: async (task) => {
        S.installing.delete(key);
        const r = task.result || {};
        const list = r.installed || [];
        const warns = r.warnings || [];
        try {
          const content = await callApi('get_content', inst.id);
          if (S.activeId === inst.id) { setInstalledFromContent(content); S.content.data = content; }
          if (S.instanceView && S.instanceView.id === inst.id) {
            S.instanceView.data = content;
            S.instanceView.loading = false;
            S.instanceView.error = null;
          }
        } catch (_) { /* ignore */ }
        if (S.page === 'catalog') renderCatalogResults();
        if (S.detail && S.detail.item && S.detail.item.uid === key) updateDetailInstallButton();
        if (list.length) {
          const names = list.map((x) => x.title).filter(Boolean);
          const head = names.length <= 2 ? names.join(', ') : `${names[0]} и ещё ${names.length - 1}`;
          toast(`Установлено в «${inst.name}»: ${head}`, warns.length ? 'warn' : 'success', 5200);
        } else {
          toast(`Установка в «${inst.name}» завершена`, 'success', 3200);
        }
        warns.forEach((w) => toast(w, 'warn', 6500));
        if ((r.optional || []).length) {
          const names = (r.optional || []).map((o) => o.title).filter(Boolean);
          if (names.length) toast(`Необязательные зависимости: ${names.join(', ')}`, 'info', 5200);
        }
        await refreshState({ notify: false });
      },
      onError: async () => {
        S.installing.delete(key);
        if (S.page === 'catalog') renderCatalogResults();
        if (S.detail && S.detail.item && S.detail.item.uid === key) updateDetailInstallButton();
      },
      onCancel: async () => {
        S.installing.delete(key);
        if (S.page === 'catalog') renderCatalogResults();
        if (S.detail && S.detail.item && S.detail.item.uid === key) updateDetailInstallButton();
      },
    });
  } catch (e) {
    S.installing.delete(key);
    if (S.page === 'catalog') renderCatalogResults();
    if (S.detail && S.detail.item && S.detail.item.uid === key) updateDetailInstallButton();
    toast(e.message || String(e), 'error', 7000);
  }
}
