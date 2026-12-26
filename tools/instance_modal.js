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
  const initialMc = def.mc_version || defaultMc;
  const initialLoader = def.loader || 'vanilla';
  const initialLv = def.loader_version || '';
  let loader = initialLoader;

  const versionIds = versions.map((v) => v.id);
  if (!versionIds.includes(initialMc)) versionIds.unshift(initialMc);
  const versionOptions = versionIds.map((id) => `<option value="${esc(id)}" ${id === initialMc ? 'selected' : ''}>${esc(id)}${id === defaultMc ? ' · рекомендуется' : ''}</option>`).join('');
  const loaders = [['vanilla', 'Vanilla'], ['fabric', 'Fabric'], ['forge', 'Forge'], ['neoforge', 'NeoForge'], ['quilt', 'Quilt']];
  const loaderChips = loaders.map(([id, name]) => `<button type="button" class="loader-chip ${id === loader ? 'active' : ''}" data-loader="${id}">${name}</button>`).join('');
  const accents = S.accents || ['#9be564', '#6ee7d8', '#8fb8ff', '#f6b45c', '#f58ea8', '#c39bff'];
  const swatches = accents.map((c) => `<button type="button" class="swatch ${c === def.accent ? 'active' : ''}" data-color="${esc(c)}" style="background:${esc(c)}" title="${esc(c)}" aria-label="Цвет ${esc(c)}"></button>`).join('');

  const presets = !editing ? `<div class="quick-presets">
      <span class="presets-label">Быстрый выбор:</span>
      <button type="button" class="preset-btn" data-preset="vanilla" data-name="Чистый 1.21.1">Vanilla 1.21.1</button>
      <button type="button" class="preset-btn" data-preset="fabric" data-name="Fabric 1.21.1">Fabric 1.21.1</button>
      <button type="button" class="preset-btn" data-preset="forge" data-name="Forge 1.21.1">Forge 1.21.1</button>
      <button type="button" class="preset-btn" data-preset="neoforge" data-name="NeoForge 1.21.1">NeoForge 1.21.1</button>
    </div>` : '';

  const advanced = editing ? `
    <details class="adv-details" id="imAdvanced">
      <summary>Дополнительные настройки</summary>
      <div class="form-grid" style="margin-top:8px">
        <div class="field"><label>Цвет инстанса</label><div class="swatches" id="imAccents">${swatches}</div></div>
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

  const html = `<div class="overlay" data-overlay="1"><div class="modal ${editing ? 'modal-wide' : ''}" role="dialog" aria-modal="true" aria-label="${editing ? 'Настройки инстанса' : 'Новый инстанс'}">
    <div class="modal-head">
      <div><h3>${editing ? 'Настройки инстанса' : 'Новый инстанс'}</h3><p>${editing ? 'Основные параметры; дополнительные настройки — в разделе ниже' : 'Название, версия, загрузчик и память — остальное по умолчанию'}</p></div>
      <button type="button" class="modal-close" data-close-modal title="Закрыть">${icon('close')}</button>
    </div>
    <div class="modal-body">
      ${presets}
      <div class="form-grid">
        <div class="field full"><label for="imName">Название инстанса</label><input type="text" id="imName" class="input" maxlength="48" placeholder="Например, «Fabric 1.21.1 — моды»" value="${esc(def.name || '')}" autocomplete="off"></div>
        <div class="field"><label for="imVersion">Версия Minecraft</label><select id="imVersion" class="select">${versionOptions}</select></div>
        <div class="field" id="imLoaderRow"><label for="imLoaderVersion">Версия загрузчика</label><select id="imLoaderVersion" class="select" disabled><option value="">Загрузка…</option></select><small id="imLoaderNote" class="form-hint">—</small></div>
        <div class="field full"><label>Загрузчик</label><div class="loader-chips" id="imLoaders">${loaderChips}</div></div>
        <div class="field full"><label for="imMemory">Оперативная память</label><div class="range-inline"><input type="range" id="imMemory" class="range" min="512" max="${memMax}" step="256" value="${clampNum(Number(def.memory_mb) || 2048, 512, memMax)}"><b id="imMemoryVal">${Number(def.memory_mb) || 2048} МБ</b></div><small class="form-hint">Java, папки, окно и остальное настроятся автоматически.</small></div>
      </div>
      ${advanced}
      <div class="form-hint warn ${editing && inst && inst.installed ? '' : 'hidden'}" id="imChangedHint" style="margin-top:9px">Версия или загрузчик изменены: файлы игры обновятся при следующем запуске, содержимое папок сохранится.</div>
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
    document.querySelectorAll('#imLoaders .loader-chip').forEach((b) => b.classList.toggle('active', b.dataset.loader === ld));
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

  if (editing) {
    const accentsEl = $('imAccents');
    if (accentsEl) accentsEl.addEventListener('click', (e) => {
      const b = e.target.closest('.swatch');
      if (!b) return;
      accentsEl.querySelectorAll('.swatch').forEach((s) => s.classList.toggle('active', s === b));
    });
    const resEl = $('imResEnabled');
    if (resEl) resEl.addEventListener('change', (e) => {
      $('imResW').disabled = !e.target.checked;
      $('imResH').disabled = !e.target.checked;
    });
  }

  document.querySelectorAll('.preset-btn').forEach((b) => b.addEventListener('click', () => {
    if (versionIds.includes('1.21.1')) $('imVersion').value = '1.21.1';
    if (!$('imName').value.trim()) $('imName').value = b.dataset.name || '';
    selectLoader(b.dataset.preset || 'vanilla');
  }));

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
    const autoAccent = { vanilla: '#6ee7d8', fabric: '#9be564', forge: '#f6b45c', neoforge: '#8fb8ff', quilt: '#c39bff' }[loader] || '#9be564';
    const payload = { name, mc_version: mc, loader, loader_version: lv, memory_mb: mem };
    if (editing) {
      const nick = val('imNickname').trim();
      if (nick && !/^[A-Za-z0-9_]{3,16}$/.test(nick)) { toast('Никнейм: 3–16 символов, латиница, цифры и «_»', 'warn', 4200); return; }
      const port = val('imServerPort').trim();
      if (port && !/^\d{1,5}$/.test(port)) { toast('Порт сервера должен быть числом от 1 до 65535', 'warn', 3800); return; }
      const activeSwatch = $('imAccents') ? $('imAccents').querySelector('.swatch.active') : null;
      Object.assign(payload, {
        accent: activeSwatch ? activeSwatch.dataset.color : (def.accent || '#9be564'),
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
    }
    const old = saveBtn.innerHTML;
    saveBtn.disabled = true;
    saveBtn.innerHTML = '<span class="spinner" style="width:13px;height:13px"></span><span>Сохранение…</span>';
    try {
      if (editing) {
        const res = await callApi('update_instance', inst.id, payload);
        const idx = S.instances.findIndex((i) => i.id === inst.id);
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

