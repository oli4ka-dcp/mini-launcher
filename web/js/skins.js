/* Мини-Лаунчер — скины Ely.by и настройка CustomSkinLoader */
'use strict';

function setSkinMessage(text, type = '') {
  const el = $('skinMsg');
  if (!el) return;
  el.textContent = text || '';
  el.className = `inline-status${type ? ' ' + type : ''}`;
}

function skinInstanceRowHtml(inst) {
  const badges = [];
  let action = '';
  if (!inst.compatible) {
    badges.push('<span class="badge line">Vanilla — не поддерживается</span>');
  } else {
    if (inst.mod_state.enabled) badges.push('<span class="badge accent">CustomSkinLoader</span>');
    else if (inst.mod_state.has_mod) badges.push('<span class="badge amber">мод отключён</span>');
    else badges.push('<span class="badge amber">нет CustomSkinLoader</span>');
    if (inst.config_state.ready) badges.push('<span class="badge accent">Ely.by настроен</span>');
    else if (inst.config_state.elyby) badges.push('<span class="badge amber">нужен приоритет Ely.by</span>');
    else badges.push('<span class="badge amber">конфиг не создан</span>');
    if (!inst.nickname_ok) badges.push(`<span class="badge amber">в игре ник: ${esc(inst.nickname)}</span>`);
    if (inst.ready) badges.push('<span class="badge cyan">готово</span>');
    if (inst.needs_setup) {
      action = `<button type="button" class="btn btn-secondary btn-sm" data-skin-setup="${esc(inst.id)}" ${S.skins.busy ? 'disabled' : ''}>Настроить</button>`;
    }
  }
  let detail = 'CustomSkinLoader не загружается в Vanilla-инстансе.';
  if (inst.compatible) {
    detail = inst.nickname_ok
      ? `Ник в игре: ${inst.nickname}`
      : `В инстансе указан ник «${inst.nickname}» — сохраните общий ник с галочкой синхронизации.`;
  }
  return `<div class="skin-inst-row">
    <div class="skin-inst-info">
      <div class="skin-inst-title"><b>${esc(inst.name)}</b><span>${esc(inst.mc_version)} · ${esc(inst.loader_name)}</span></div>
      <div class="skin-inst-badges">${badges.join('')}</div>
      <small>${esc(detail)}</small>
    </div>
    ${action}
  </div>`;
}

function renderSkinsPage() {
  const list = $('skinsInstancesList');
  const summary = $('skinsSummary');
  const setupAll = $('btnSkinsSetupAll');
  if (!list || !summary || !setupAll) return;
  const sk = S.skins;
  setupAll.disabled = true;
  if (sk.loading && !sk.state) {
    summary.textContent = 'Загрузка инстансов…';
    list.innerHTML = '<div class="skins-empty"><span class="spinner" style="width:14px;height:14px"></span><span>Проверяем инстансы…</span></div>';
    return;
  }
  if (sk.error && !sk.state) {
    summary.textContent = 'Не удалось получить список инстансов';
    list.innerHTML = `<div class="skins-empty skins-empty-error"><span>${esc(sk.error)}</span><button type="button" class="btn btn-secondary btn-sm" data-skin-retry>Повторить</button></div>`;
    return;
  }
  const state = sk.state;
  if (!state) return;
  const instances = state.instances || [];
  const needsNick = Math.max(0, (state.compatible_count || 0) - (state.ready_count || 0));
  summary.textContent = instances.length
    ? `Готово ${state.ready_count} из ${state.compatible_count} подходящих инстансов${!state.needs_setup_count && needsNick ? ' · есть другой ник' : ''}`
    : 'Инстансы не найдены';
  if (state.needs_setup_count > 0) {
    setupAll.disabled = !!sk.busy;
    const label = setupAll.querySelector('span');
    if (label) label.textContent = `Подготовить подходящие (${state.needs_setup_count})`;
  } else if (needsNick > 0) {
    setupAll.disabled = !!sk.busy;
    const label = setupAll.querySelector('span');
    if (label) label.textContent = `Синхронизировать ники (${needsNick})`;
  } else {
    const label = setupAll.querySelector('span');
    if (label) label.textContent = 'Всё готово';
  }
  if (!instances.length) {
    list.innerHTML = '<div class="skins-empty">Создайте инстанс с Fabric, Quilt, Forge или NeoForge — лаунчер установит CustomSkinLoader автоматически.</div>';
    return;
  }
  list.innerHTML = instances.map(skinInstanceRowHtml).join('');
}

function applySkin3DTransform() {
  const scene = $('skin3dScene');
  if (!scene) return;
  const sk = S.skins;
  const rx = Number.isFinite(sk.rotX) ? sk.rotX : -8;
  const ry = Number.isFinite(sk.rotY) ? sk.rotY : -25;
  scene.style.transform = `rotateX(${rx}deg) rotateY(${ry}deg)`;
}

function stopSkin3DSpin() {
  if (S.skins.spinRaf) {
    cancelAnimationFrame(S.skins.spinRaf);
    S.skins.spinRaf = null;
  }
}

function startSkin3DSpin() {
  stopSkin3DSpin();
  const sk = S.skins;
  let last = performance.now();
  const tick = (now) => {
    if (S.page !== 'skins' || !sk.preview || !sk.preview.found || !$('skin3dScene')) {
      sk.spinRaf = null;
      return;
    }
    const dt = Math.min(50, now - last);
    last = now;
    if (sk.autoSpin !== false && !sk.dragging3d) {
      sk.rotY += dt * 0.025;
      applySkin3DTransform();
    }
    sk.spinRaf = requestAnimationFrame(tick);
  };
  sk.spinRaf = requestAnimationFrame(tick);
}

function clearSkin3D() {
  stopSkin3DSpin();
  const scene = $('skin3dScene');
  if (scene) scene.innerHTML = '';
}

function skin3DFaceRects(w, h, d, x, y) {
  return {
    top: [x + d, y, w, d],
    bottom: [x + d + w, y, w, d],
    right: [x, y + d, d, h],
    front: [x + d, y + d, w, h],
    left: [x + d + w, y + d, d, h],
    back: [x + 2 * d + w, y + d, w, h],
  };
}

function addSkin3DBox(scene, dataUrl, u, w, h, d, baseX, baseY, overlayX, overlayY, cx, cy, outer = false) {
  const ox = outer ? overlayX : baseX;
  const oy = outer ? overlayY : baseY;
  const rects = skin3DFaceRects(w, h, d, ox, oy);
  const box = document.createElement('div');
  box.className = 'skin3d-box';
  box.style.width = `${w * u}px`;
  box.style.height = `${h * u}px`;
  let transform = `translate3d(${(cx - w / 2) * u}px, ${(cy - 2 - h / 2) * u}px, 0px)`;
  if (outer) transform += ' scale3d(1.035, 1.035, 1.035)';
  box.style.transform = transform;
  const faceDefs = [
    ['front', 'front', `translateZ(${(d * u) / 2}px)`],
    ['back', 'back', `rotateY(180deg) translateZ(${(d * u) / 2}px)`],
    ['right', 'left', `rotateY(90deg) translateZ(${(w * u) / 2}px)`],
    ['left', 'right', `rotateY(-90deg) translateZ(${(w * u) / 2}px)`],
    ['top', 'top', `rotateX(90deg) translateZ(${(h * u) / 2}px)`],
    ['bottom', 'bottom', `rotateX(-90deg) translateZ(${(h * u) / 2}px) rotateZ(180deg)`],
  ];
  for (const [, uvName, tf] of faceDefs) {
    const r = rects[uvName];
    const fw = r[2], fh = r[3];
    const face = document.createElement('div');
    face.className = 'skin3d-face';
    face.style.width = `${fw * u}px`;
    face.style.height = `${fh * u}px`;
    face.style.left = `${((w - fw) * u) / 2}px`;
    face.style.top = `${((h - fh) * u) / 2}px`;
    face.style.backgroundImage = `url("${dataUrl}")`;
    face.style.backgroundSize = `${64 * u}px ${64 * u}px`;
    face.style.backgroundPosition = `-${r[0] * u}px -${r[1] * u}px`;
    face.style.transform = tf;
    box.appendChild(face);
  }
  scene.appendChild(box);
}

function renderSkin3D(dataUrl, model = 'classic') {
  const scene = $('skin3dScene');
  if (!scene) return;
  stopSkin3DSpin();
  scene.innerHTML = '';
  const sk = S.skins;
  sk.rotX = -8;
  sk.rotY = -25;
  sk.autoSpin = true;
  sk.dragging3d = false;
  const u = 5;
  const slim = String(model || '').toLowerCase() === 'slim';
  const aw = slim ? 3 : 4;
  const armX = 4 + aw / 2;
  const parts = [
    [8, 8, 8, 0, 0, 32, 0, 0, -12, 0],          // голова
    [8, 12, 4, 16, 16, 16, 32, 0, -2, 0],       // корпус
    [aw, 12, 4, 40, 16, 40, 32, -armX, -2, 0],  // правая рука
    [aw, 12, 4, 32, 48, 48, 48, armX, -2, 0],   // левая рука
    [4, 12, 4, 0, 16, 0, 32, -2, 10, 0],        // правая нога
    [4, 12, 4, 16, 48, 0, 48, 2, 10, 0],        // левая нога
  ];
  for (const p of parts) {
    addSkin3DBox(scene, dataUrl, u, p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7], p[8], false);
  }
  for (const p of parts) {
    addSkin3DBox(scene, dataUrl, u, p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7], p[8], true);
  }
  applySkin3DTransform();
  startSkin3DSpin();
}

function renderSkinPreview() {
  const sk = S.skins;
  const loader = $('skinPreviewLoader');
  const empty = $('skinPreviewEmpty');
  const sub = $('skinPreviewSub');
  const stage3d = $('skin3dStage');
  const capeBox = $('skinCapeBox');
  if (!loader || !empty || !sub || !stage3d || !capeBox) return;
  if (sk.previewLoading) {
    loader.classList.remove('hidden');
    empty.classList.add('hidden');
    sub.textContent = 'Проверка Ely.by…';
    stage3d.style.opacity = '0.25';
    capeBox.innerHTML = '<span class="skin-cape-empty">проверяем…</span>';
    return;
  }
  loader.classList.add('hidden');
  stage3d.style.opacity = '1';
  const p = sk.preview;
  if (!p) {
    clearSkin3D();
    empty.textContent = 'Введите ник и нажмите «Проверить»';
    empty.title = '';
    empty.classList.remove('hidden');
    sub.textContent = 'Проверка Ely.by';
    capeBox.innerHTML = '<span class="skin-cape-empty">нет данных</span>';
    return;
  }
  if (p.found) {
    empty.classList.add('hidden');
    sub.textContent = `@${p.nickname} · ${p.model === 'slim' ? 'тонкая модель' : 'классическая модель'}${p.has_cape ? ' · плащ есть' : ' · без плаща'}`;
    sub.title = p.message || '';
    renderSkin3D(p.skin_data_url, p.model);
    if (p.cape_data_url) {
      capeBox.innerHTML = `<img src="${esc(p.cape_data_url)}" alt="Плащ Ely.by">`;
    } else {
      capeBox.innerHTML = '<span class="skin-cape-empty">плаща нет</span>';
    }
    return;
  }
  clearSkin3D();
  empty.textContent = p.status === 'unavailable' ? 'Ely.by недоступен' : 'Скин не найден';
  empty.title = p.message || '';
  empty.classList.remove('hidden');
  sub.textContent = p.status === 'unavailable' ? 'Нет связи с Ely.by' : 'Скина для этого ника нет';
  sub.title = p.message || '';
  capeBox.innerHTML = '<span class="skin-cape-empty">—</span>';
}

async function lookupSkin(nickname, fromLoad = false) {
  const sk = S.skins;
  const nick = String(nickname || '').trim();
  if (!/^[A-Za-z0-9_]{3,16}$/.test(nick)) {
    if (!fromLoad) {
      setSkinMessage('Никнейм: 3–16 символов, латиница, цифры и «_».', 'err');
      toast('Никнейм: 3–16 символов, латиница, цифры и «_»', 'warn', 3600);
    }
    sk.preview = null;
    sk.previewLoading = false;
    renderSkinPreview();
    return;
  }
  sk.previewLoading = true;
  sk.preview = null;
  sk.previewError = null;
  renderSkinPreview();
  try {
    const res = await callApi('lookup_skin', nick);
    sk.previewLoading = false;
    sk.preview = res;
    if (!fromLoad) {
      if (res.found) setSkinMessage('Скин найден на Ely.by.', 'ok');
      else if (res.status === 'unavailable') setSkinMessage(res.message || 'Ely.by недоступен', 'err');
      else setSkinMessage(res.message || 'Скин не найден на Ely.by', '');
    }
    renderSkinPreview();
  } catch (e) {
    sk.previewLoading = false;
    sk.preview = { nickname: nick, found: false, status: 'unavailable', message: e.message || String(e), has_cape: false, skin_data_url: '', cape_data_url: '' };
    if (!fromLoad) setSkinMessage(e.message || String(e), 'err');
    renderSkinPreview();
  }
}

async function loadSkinsState(fillInput = false) {
  const sk = S.skins;
  if (sk.loading) return;
  sk.loading = true;
  sk.error = null;
  renderSkinsPage();
  try {
    const res = await callApi('get_skins_state');
    sk.state = res;
    sk.loading = false;
    if (fillInput) {
      const input = $('skinNickname');
      if (input) input.value = res.nickname || '';
    }
    renderSkinsPage();
  } catch (e) {
    sk.loading = false;
    sk.error = e.message || String(e);
    renderSkinsPage();
  }
}

async function enterSkins() {
  const sk = S.skins;
  const input = $('skinNickname');
  if (input) input.value = S.settings.nickname || '';
  sk.preview = null;
  sk.previewError = null;
  sk.previewLoading = false;
  renderSkinPreview();
  renderSkinsPage();
  await loadSkinsState(true);
  const state = S.skins.state;
  if (state && state.nickname) lookupSkin(state.nickname, true);
}

async function saveSkinProfile() {
  const input = $('skinNickname');
  const btn = $('btnSkinSave');
  if (!input || !btn) return;
  const nick = input.value.trim();
  if (!/^[A-Za-z0-9_]{3,16}$/.test(nick)) {
    setSkinMessage('Никнейм: 3–16 символов, латиница, цифры и «_».', 'err');
    toast('Никнейм: 3–16 символов, латиница, цифры и «_»', 'warn', 3600);
    input.focus();
    return;
  }
  btn.disabled = true;
  const old = btn.textContent;
  btn.textContent = 'Сохранение…';
  setSkinMessage('Сохраняем ник…', '');
  try {
    const sync = $('skinSyncInstances') ? $('skinSyncInstances').checked : false;
    const res = await callApi('save_skin_profile', { nickname: nick, sync_instances: sync });
    S.settings = res.settings || S.settings;
    S.skins.state = res.overview || S.skins.state;
    input.value = (S.skins.state && S.skins.state.nickname) || nick;
    await refreshState({ notify: false });
    renderSidebar();
    renderSkinsPage();
    setSkinMessage('Ник сохранён. Он используется в офлайн-профиле.', 'ok');
    toast('Ник скина сохранён', 'success', 2400);
    lookupSkin(nick);
    const auto = $('skinAutoSetup') ? $('skinAutoSetup').checked : true;
    if (auto && S.skins.state && S.skins.state.needs_setup_count > 0) {
      startSkinsSetup(null);
    }
  } catch (e) {
    setSkinMessage(e.message || String(e), 'err');
    toast(e.message || String(e), 'error', 6000);
  } finally {
    btn.disabled = false;
    btn.textContent = old;
  }
}

async function syncSkinNicknames() {
  const state = S.skins.state;
  if (!state) return;
  try {
    const res = await callApi('save_skin_profile', { nickname: state.nickname || S.settings.nickname || '', sync_instances: true });
    S.settings = res.settings || S.settings;
    S.skins.state = res.overview || S.skins.state;
    await refreshState({ notify: false });
    renderSidebar();
    renderSkinsPage();
    setSkinMessage('Ники инстансов синхронизированы.', 'ok');
    toast('Ники инстансов синхронизированы', 'success', 2600);
  } catch (e) {
    setSkinMessage(e.message || String(e), 'err');
    toast(e.message || String(e), 'error', 6000);
  }
}

async function startSkinsSetup(instanceIds = null) {
  const sk = S.skins;
  if (sk.busy) return;
  sk.busy = true;
  renderSkinsPage();
  setSkinMessage('Запускаем установку CustomSkinLoader…', '');
  try {
    const payload = instanceIds && instanceIds.length ? { instance_ids: instanceIds } : {};
    const res = await callApi('start_skins_setup', payload);
    watchTask(res.task, {
      onDone: async (t) => {
        const r = t.result || {};
        S.skins.busy = false;
        await loadSkinsState(false);
        const errors = (r.results || []).filter((x) => x.error);
        if (r.ok_count > 0) {
          toast(`Скины готовы в инстансах: ${r.ok_count}`, 'success', 3400);
          setSkinMessage('CustomSkinLoader установлен и настроен.', 'ok');
        } else if (r.failed_count > 0) {
          const first = errors[0] ? ` — ${errors[0].message}` : '';
          toast(`Не удалось подготовить инстансов: ${r.failed_count}${first}`, 'error', 8000);
          setSkinMessage(`Не удалось подготовить инстансов: ${r.failed_count}`, 'err');
        } else {
          toast('Все подходящие инстансы уже готовы', 'info', 2800);
          setSkinMessage('Все подходящие инстансы уже готовы.', 'ok');
        }
      },
      onError: (t) => {
        S.skins.busy = false;
        renderSkinsPage();
        setSkinMessage(t.error || 'Не удалось подготовить скины', 'err');
      },
      onCancel: () => {
        S.skins.busy = false;
        renderSkinsPage();
        setSkinMessage('Установка отменена', '');
      },
    });
  } catch (e) {
    S.skins.busy = false;
    renderSkinsPage();
    setSkinMessage(e.message || String(e), 'err');
    toast(e.message || String(e), 'error', 6000);
  }
}

function bindSkinsEvents() {
  const page = $('page-skins');
  if (!page) return;
  const save = $('btnSkinSave');
  const lookup = $('btnSkinLookup');
  const openEly = $('btnSkinOpenEly');
  const setupAll = $('btnSkinsSetupAll');
  const input = $('skinNickname');
  const list = $('skinsInstancesList');
  if (save) save.addEventListener('click', saveSkinProfile);
  if (input) input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); saveSkinProfile(); }
  });
  if (lookup) lookup.addEventListener('click', () => lookupSkin(input ? input.value.trim() : '', false));
  if (openEly) openEly.addEventListener('click', () => openUrl((S.skins.state && S.skins.state.elyby_url) || 'https://ely.by/authorization/login'));
  if (setupAll) setupAll.addEventListener('click', () => {
    const st = S.skins.state;
    if (st && st.needs_setup_count > 0) startSkinsSetup(null);
    else if (st && st.ready_count < st.compatible_count) syncSkinNicknames();
  });
  if (list) list.addEventListener('click', (e) => {
    const retry = e.target.closest('[data-skin-retry]');
    if (retry) { loadSkinsState(true).then(() => { if (S.skins.state) lookupSkin(S.skins.state.nickname, true); }); return; }
    const btn = e.target.closest('[data-skin-setup]');
    if (!btn) return;
    startSkinsSetup([btn.dataset.skinSetup]);
  });
  const stage = $('skin3dStage');
  if (stage) {
    let drag = null;
    stage.addEventListener('pointerdown', (e) => {
      const sk = S.skins;
      if (!sk.preview || !sk.preview.found) return;
      drag = { id: e.pointerId, x: e.clientX, y: e.clientY };
      sk.autoSpin = false;
      sk.dragging3d = true;
      stage.classList.add('dragging');
      try { stage.setPointerCapture(e.pointerId); } catch (_) { /* ignore */ }
      e.preventDefault();
    });
    stage.addEventListener('pointermove', (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const sk = S.skins;
      sk.rotY += (e.clientX - drag.x) * 0.6;
      sk.rotX = clampNum((Number.isFinite(sk.rotX) ? sk.rotX : -8) - (e.clientY - drag.y) * 0.45, -70, 70);
      drag.x = e.clientX;
      drag.y = e.clientY;
      applySkin3DTransform();
    });
    const end = () => {
      if (!drag) return;
      drag = null;
      S.skins.dragging3d = false;
      stage.classList.remove('dragging');
      setTimeout(() => {
        if (S.skins.preview && S.skins.preview.found) S.skins.autoSpin = true;
      }, 2500);
    };
    stage.addEventListener('pointerup', end);
    stage.addEventListener('pointercancel', end);
  }
}
