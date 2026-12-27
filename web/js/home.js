/* Мини-Лаунчер — главный экран, быстрые настройки, запуск игры */
'use strict';

function calcMaxMem() {
  const ram = Number(S.system && S.system.ram_total_mb) || 8192;
  return clampNum(Math.floor((ram * 0.75) / 256) * 256, 2048, 16384);
}

function tipHtml(t) {
  return `<div class="tip ${t.cls || ''}">${icon(t.ic || 'info')}<div>${t.html}</div></div>`;
}

function renderHome() {
  const inst = activeInstance();
  $('homeEmpty').classList.toggle('hidden', !!inst);
  $('homeContent').classList.toggle('hidden', !inst);
  if (!inst) { renderSidebar(); updateTopbar(); return; }
  const running = !!S.running[inst.id];
  const counts = inst.counts || { mods: 0, resourcepacks: 0, shaderpacks: 0 };
  const ac = inst.accent || '#9be564';
  const nick = profileName(inst);

  $('hero').style.setProperty('--hero-accent', ac);
  const heroThumb = $('heroThumb');
  if (heroThumb) {
    heroThumb.classList.toggle('has-avatar', !!inst.avatar);
    heroThumb.innerHTML = inst.avatar ? `<img class="inst-avatar" src="${esc(inst.avatar)}" alt="">` : '<img src="assets/block.png" alt="">';
  }
  $('heroName').textContent = inst.name;
  $('heroBadges').innerHTML = [
    `<span class="badge accent">Minecraft ${esc(inst.mc_version)}</span>`,
    `<span class="badge ${LOADER_BADGE[inst.loader] || 'line'}">${esc(loaderName(inst.loader))}${inst.loader !== 'vanilla' && inst.loader_version ? ' ' + esc(inst.loader_version) : ''}</span>`,
    inst.installed ? '<span class="badge cyan">файлы готовы</span>' : '<span class="badge amber">нужна загрузка</span>',
    `<span class="badge line">${esc(nick)} · офлайн</span>`,
  ].join('');
  $('heroDesc').textContent = running
    ? `Minecraft запущен. Приятной игры, ${nick}! Окно консоли не открывается.`
    : inst.installed
      ? `Последний запуск: ${timeAgo(inst.last_played)}. Нажмите «Играть» — Minecraft откроется без консольного окна.`
      : `Первый запуск: лаунчер скачает Minecraft ${inst.mc_version}${inst.loader !== 'vanilla' ? ', ' + loaderName(inst.loader) : ''}, библиотеки и ресурсы. Затем игра запустится автоматически.`;

  $('homeStats').innerHTML = [
    { val: counts.mods || 0, label: 'моды' },
    { val: counts.resourcepacks || 0, label: 'ресурспаки' },
    { val: counts.shaderpacks || 0, label: 'шейдеры' },
    { val: fmtSize(inst.size_bytes), label: 'размер' },
  ].map((s) => `<div class="hstat"><b title="${esc(String(s.val))}">${esc(String(s.val))}</b><small>${esc(s.label)}</small></div>`).join('');

  // Быстрая память
  const qm = $('quickMemory');
  const maxMem = Math.max(calcMaxMem(), Math.ceil(Number(inst.memory_mb || 2048) / 256) * 256);
  qm.max = String(maxMem);
  qm.value = String(clampNum(Number(inst.memory_mb || 2048), 512, maxMem));
  $('quickMemoryVal').textContent = `${inst.memory_mb || 2048} МБ`;
  $('quickMemoryMax').textContent = `${Math.round(maxMem / 1024)} ГБ`;

  // Java
  const qj = $('quickJava');
  let javaOpts = '<option value="">Авто (рекомендуется)</option>';
  javaOpts += S.javas.map((j) => `<option value="${esc(j.path)}">Java ${j.major} · ${esc(j.name)}${j.source === 'launcher' ? ' · скачана' : ''}</option>`).join('');
  if (inst.java_path && !S.javas.some((j) => j.path === inst.java_path)) {
    javaOpts += `<option value="${esc(inst.java_path)}">Своя Java · ${esc(inst.java_path)}</option>`;
  }
  qj.innerHTML = javaOpts;
  qj.value = inst.java_path || '';
  if (qj.selectedIndex < 0) qj.value = '';
  $('quickJavaHint').textContent = inst.java_path ? 'Своя Java для этого инстанса' : 'Авто — подберём совместимую версию или скачаем JRE';

  // Разрешение и полноэкранный режим
  $('quickResEnabled').checked = !!inst.resolution_enabled;
  $('quickResW').value = inst.resolution_width || 1280;
  $('quickResH').value = inst.resolution_height || 720;
  $('quickResW').disabled = !inst.resolution_enabled;
  $('quickResH').disabled = !inst.resolution_enabled;
  $('quickFullscreen').checked = !!inst.fullscreen;

  // Одна короткая подсказка вместо блока карточек
  let tip;
  if (inst.loader === 'vanilla' && (counts.mods || 0) === 0) {
    tip = { ic: 'info', html: '<b>Vanilla.</b> Ресурспаки работают сразу; для модов и шейдеров создайте Fabric или NeoForge-инстанс.' };
  } else if ((counts.mods || 0) === 0) {
    tip = { ic: 'catalog', html: '<b>Начните с каталога.</b> Fabric API, Sodium или JEI — обязательные зависимости скачаются автоматически.' };
  } else if ((counts.shaderpacks || 0) === 0 && ['fabric', 'quilt', 'neoforge'].includes(inst.loader)) {
    tip = { ic: 'sparkle', html: '<b>Шейдеры.</b> Установите шейдер из каталога — Iris и Sodium подтянутся сами.' };
  } else if (!inst.installed) {
    tip = { ic: 'download', html: '<b>Первый запуск.</b> Minecraft, библиотеки и ресурсы скачаются автоматически, консоль не откроется.' };
  } else {
    tip = { ic: 'folder', html: '<b>Папки под рукой.</b> Кнопки «Моды», «Ресурспаки» и «Шейдеры» открывают нужную папку инстанса.' };
  }
  $('homeTips').innerHTML = tipHtml(tip);

  $('homeFolderPath').textContent = inst.game_dir || '';
  $('homeFolderPath').title = inst.game_dir || '';
  updateHomeRuntime();
}

function updateHomeRuntime() {
  if (S.page !== 'home') return;
  const inst = activeInstance();
  if (!inst) return;
  const running = !!S.running[inst.id];
  const launching = S.launching.has(inst.id);
  const play = $('btnPlay');
  const stop = $('btnStop');
  const status = $('heroStatus');
  if (!play || !stop || !status) return;

  play.disabled = running || launching;
  let iconHtml;
  if (launching) iconHtml = '<span class="spinner" style="width:15px;height:15px;border-color:rgba(13,27,10,.25);border-top-color:#0d1b0a"></span>';
  else iconHtml = icon('play');
  const label = launching
    ? (inst.installed ? 'Запуск…' : 'Установка…')
    : running ? 'Игра запущена' : inst.installed ? 'Играть' : 'Скачать и играть';
  play.innerHTML = `<span class="play-ic">${iconHtml}</span><span id="btnPlayLabel">${esc(label)}</span>`;
  stop.classList.toggle('hidden', !running);

  if (launching) {
    status.className = 'hero-status';
    status.innerHTML = `<span class="spinner" style="width:13px;height:13px"></span><span>${inst.installed ? 'Запускаем Minecraft…' : 'Скачиваем и готовим Minecraft…'} Прогресс — в панели внизу справа.</span>`;
  } else if (running) {
    const r = S.running[inst.id] || {};
    status.className = 'hero-status running';
    status.innerHTML = `<i class="pulse-dot"></i><span>Minecraft запущен · PID ${esc(String(r.pid || '—'))} · профиль ${esc(r.username || profileName(inst))}</span>`;
  } else {
    status.className = 'hero-status';
    status.innerHTML = `${icon('clock')}<span>Наиграно: ${esc(fmtPlayTime(inst.play_time_seconds))}${inst.last_played ? ' · последний запуск ' + esc(timeAgo(inst.last_played)) : ''}</span>`;
  }
}

async function patchInstance(id, patch, opts = {}) {
  try {
    const res = await callApi('update_instance', id, patch);
    const idx = S.instances.findIndex((i) => i.id === id);
    if (idx >= 0) S.instances[idx] = res.instance; else S.instances.push(res.instance);
    renderSidebar();
    updateTopbar();
    if (!opts.silent) toast('Сохранено', 'success', 1800);
    return res.instance;
  } catch (e) {
    toast(e.message || String(e), 'error', 5500);
    throw e;
  }
}

async function playInstance(id) {
  const inst = getInstance(id);
  if (!inst || S.launching.has(id)) return;
  if (S.running[id]) { toast('Minecraft в этом инстансе уже запущен', 'info', 2600); return; }
  S.launching.add(id);
  updateHomeRuntime();
  if (S.page === 'instances') renderInstances();
  try {
    const res = await callApi('start_launch', id);
    watchTask(res.task, {
      onUpdate: () => {
        if (S.page === 'home') updateHomeRuntime();
        if (S.page === 'instances') {
          const btn = document.querySelector(`.inst-card[data-inst="${id}"] [data-action="play"]`);
          if (btn) { btn.disabled = true; btn.innerHTML = `<span class="spinner" style="width:12px;height:12px"></span>Запуск…`; }
        }
      },
      onDone: async (task) => {
        S.launching.delete(id);
        await refreshState({ notify: true });
        updateHomeRuntime();
        if (S.page === 'instances') renderInstances();
        const prefs = S.settings || {};
        if (prefs.minimize_on_launch) {
          S.launcherMinimizedForGame = true;
          setTimeout(() => { callApi('minimize_window').catch(() => {}); }, 350);
        }
      },
      onError: async () => {
        S.launching.delete(id);
        await refreshState({ notify: false });
        updateHomeRuntime();
        if (S.page === 'instances') renderInstances();
      },
      onCancel: async () => {
        S.launching.delete(id);
        updateHomeRuntime();
        if (S.page === 'instances') renderInstances();
      },
    });
  } catch (e) {
    S.launching.delete(id);
    updateHomeRuntime();
    if (S.page === 'instances') renderInstances();
    toast(e.message || String(e), 'error', 7000);
  }
}

function confirmStop(inst) {
  if (!inst) return;
  confirmAction({
    title: 'Остановить Minecraft?',
    message: `Игра в инстансе <b>${esc(inst.name)}</b> будет закрыта. Лаунчер сначала попробует закрыть Minecraft штатно, чтобы сохранить мир, а если игра не ответит — завершит процесс принудительно.`,
    confirmLabel: 'Остановить игру',
    danger: true,
    onConfirm: async () => {
      const res = await callApi('stop_instance', inst.id);
      toast(res.message || 'Игра остановлена', 'success', 2800);
      await refreshState({ notify: false });
      updateHomeRuntime();
      if (S.page === 'instances') renderInstances();
    },
  });
}

async function createFabricQuick() {
  try {
    const mem = Math.min(Number(S.settings.default_memory_mb) || 2048, calcMaxMem());
    const res = await callApi('create_instance', { name: 'Fabric 1.21.1', mc_version: '1.21.1', loader: 'fabric', loader_version: '', memory_mb: mem });
    await callApi('set_active_instance', res.instance.id);
    S.activeId = res.instance.id;
    await refreshState({ notify: false });
    navigate('home');
    toast('Fabric-инстанс создан. Нажмите «Скачать и играть» — всё скачается автоматически.', 'success', 5200);
  } catch (e) {
    toast(e.message || String(e), 'error', 6000);
  }
}

function bindHomeEvents() {
  $('btnEmptyCreate').addEventListener('click', () => openInstanceModal(null));
  $('btnEmptyCreate2').addEventListener('click', () => openInstanceModal(null));
  $('btnEmptyFabric').addEventListener('click', createFabricQuick);

  $('btnPlay').addEventListener('click', () => { const inst = activeInstance(); if (inst) playInstance(inst.id); });
  $('btnStop').addEventListener('click', () => { const inst = activeInstance(); if (inst) confirmStop(inst); });
  $('btnQuickAdvanced').addEventListener('click', () => { const inst = activeInstance(); if (inst) openInstanceModal(inst); });
  $('btnHomeCatalog').addEventListener('click', () => navigate('catalog'));
  $('btnHomeContent').addEventListener('click', () => { if (S.activeId) openInstanceView(S.activeId, 'mods'); });
  $('btnHomeLog').addEventListener('click', () => openLogModal());
  $('btnHomeCloseFolders').addEventListener('click', closeFolders);
  $('homeFolders').addEventListener('click', (e) => {
    const b = e.target.closest('[data-folder]');
    if (b) openFolder(b.dataset.folder || '');
  });

  const qm = $('quickMemory');
  qm.addEventListener('input', () => { $('quickMemoryVal').textContent = `${qm.value} МБ`; });
  qm.addEventListener('change', async () => {
    const inst = activeInstance();
    if (!inst) return;
    try { await patchInstance(inst.id, { memory_mb: Number(qm.value) }, { silent: true }); }
    catch (_) { renderHome(); }
  });

  $('quickJava').addEventListener('change', async (e) => {
    const inst = activeInstance();
    if (!inst) return;
    const value = e.target.value || '';
    try {
      await patchInstance(inst.id, { java_path: value }, { silent: true });
      $('quickJavaHint').textContent = value ? 'Своя Java для этого инстанса' : 'Авто — подберём совместимую версию или скачаем JRE';
    } catch (_) { renderHome(); }
  });

  const applyResolution = async () => {
    const inst = activeInstance();
    if (!inst) return;
    const enabled = $('quickResEnabled').checked;
    const w = clampNum(parseInt($('quickResW').value, 10) || 1280, 320, 7680);
    const h = clampNum(parseInt($('quickResH').value, 10) || 720, 240, 4320);
    $('quickResW').value = w;
    $('quickResH').value = h;
    $('quickResW').disabled = !enabled;
    $('quickResH').disabled = !enabled;
    try {
      await patchInstance(inst.id, { resolution_enabled: enabled, resolution_width: w, resolution_height: h }, { silent: true });
    } catch (_) { renderHome(); }
  };
  $('quickResEnabled').addEventListener('change', applyResolution);
  $('quickResW').addEventListener('change', () => { if ($('quickResEnabled').checked) applyResolution(); });
  $('quickResH').addEventListener('change', () => { if ($('quickResEnabled').checked) applyResolution(); });

  $('quickFullscreen').addEventListener('change', async (e) => {
    const inst = activeInstance();
    if (!inst) return;
    try { await patchInstance(inst.id, { fullscreen: e.target.checked }, { silent: true }); }
    catch (_) { renderHome(); }
  });
}
