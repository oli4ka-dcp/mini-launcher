/* Мини-Лаунчер — настройки, Java, профиль, лог игры */
'use strict';

function updateCfModeBadge() {
  const el = $('cfMode');
  if (!el) return;
  const key = (S.settings.cf_api_key || '').trim();
  el.textContent = key ? 'свой ключ' : 'публичный прокси';
  el.className = `badge ${key ? 'accent' : 'amber'}`;
  el.title = key ? 'Запросы идут на api.curseforge.com с вашим ключом' : 'Запросы идут через публичный API-прокси без ключа';
}

function stopMsPolling() {
  if (S.msPollTimer) clearTimeout(S.msPollTimer);
  S.msPollTimer = null;
  S.msLoginActive = false;
}

function renderMsAuth() {
  const auth = S.auth || { configured: false, account: null, pending: null };
  const account = auth.account || null;
  const pending = auth.pending || null;
  const badge = $('msAuthBadge');
  const signedOut = $('msAuthSignedOut');
  const signedIn = $('msAuthSignedIn');
  const loginBox = $('msLoginBox');
  const msg = $('msAuthMsg');
  if (!badge || !signedOut || !signedIn || !loginBox) return auth;

  if (pending) {
    badge.textContent = 'ожидает входа';
    badge.className = 'badge amber';
  } else if (account) {
    badge.textContent = 'подключён';
    badge.className = 'badge accent';
  } else if (!auth.configured) {
    badge.textContent = 'не настроен';
    badge.className = 'badge line';
  } else {
    badge.textContent = 'не подключён';
    badge.className = 'badge line';
  }
  signedOut.classList.toggle('hidden', !!account || !!pending);
  signedIn.classList.toggle('hidden', !account || !!pending);
  loginBox.classList.toggle('hidden', !pending);

  if (account) {
    $('msAccountName').textContent = account.name || '—';
    $('msAccountId').textContent = account.id ? `UUID: ${account.id}` : '';
    $('msAccountAvatar').textContent = String(account.name || 'M').charAt(0).toUpperCase();
    const use = $('msAuthUse');
    if (use) {
      use.checked = S.settings.auth_mode === 'microsoft';
      use.disabled = false;
    }
  }
  const loginBtn = $('btnMsLogin');
  if (loginBtn) {
    loginBtn.disabled = !auth.configured;
    loginBtn.title = auth.configured ? 'Войти через Microsoft' : 'Сначала укажите Client ID приложения';
  }
  if (msg && !pending && !account) {
    msg.className = 'inline-status';
    msg.textContent = auth.configured ? '' : 'Для входа нужен Client ID приложения Microsoft — укажите его в настройке ниже.';
  }
  const details = document.querySelector('.ms-client-details');
  if (details && !auth.configured && !account && !details.open) details.open = true;
  const cid = $('msClientId');
  if (cid && document.activeElement !== cid) cid.value = S.settings.ms_client_id || '';
  if (pending) {
    $('msLoginCode').textContent = pending.user_code || '—';
    const ls = $('msLoginStatus');
    if (ls && !ls.dataset.locked) {
      ls.className = 'inline-status';
      ls.textContent = 'Ожидаем подтверждение в браузере…';
    }
  }
  return auth;
}

async function pollMsLoginOnce() {
  if (!S.msLoginActive) return;
  try {
    const res = await callApi('poll_ms_login');
    if (!S.msLoginActive) return;
    if (res.status === 'ok') {
      stopMsPolling();
      S.auth = res.auth || { configured: true, account: res.account || null, pending: null };
      if (res.settings) S.settings = res.settings;
      renderMsAuth();
      const m = $('msAuthMsg');
      if (m) { m.className = 'inline-status ok'; m.textContent = `Вход выполнен: ${(S.auth.account && S.auth.account.name) || ''}`; }
      renderSidebar();
      if (S.page === 'home') { try { renderHome(); } catch (_) { /* ignore */ } }
      toast(`Microsoft: выполнен вход${S.auth.account && S.auth.account.name ? ' · ' + S.auth.account.name : ''}`, 'success', 3200);
      return;
    }
    if (res.status === 'pending') {
      const st = $('msLoginStatus');
      if (st) { st.className = 'inline-status'; st.textContent = 'Ожидаем подтверждение в браузере…'; }
      S.msPollTimer = setTimeout(pollMsLoginOnce, Math.max(2, Math.min(15, Number(res.retry_after) || 5)) * 1000);
      return;
    }
    stopMsPolling();
    S.auth = Object.assign({}, S.auth, { pending: null });
    renderMsAuth();
    const m = $('msAuthMsg');
    if (m) { m.className = 'inline-status err'; m.textContent = res.error || 'Вход через Microsoft не завершён.'; }
    toast(res.error || 'Вход через Microsoft не завершён', 'error', 5000);
  } catch (e) {
    stopMsPolling();
    S.auth = Object.assign({}, S.auth, { pending: null });
    renderMsAuth();
    const m = $('msAuthMsg');
    if (m) { m.className = 'inline-status err'; m.textContent = e.message || String(e); }
    toast(e.message || String(e), 'error', 5000);
  }
}

function startMsPolling(delay = 2500) {
  stopMsPolling();
  S.msLoginActive = true;
  S.msPollTimer = setTimeout(pollMsLoginOnce, delay);
}

function renderJavaList() {
  const el = $('javaList');
  if (!el) return;
  const javas = S.javas || [];
  if (!javas.length) {
    el.innerHTML = '<div class="inline-status">Java не найдена. При первом запуске лаунчер скачает Temurin JRE автоматически, если включена автозагрузка.</div>';
    return;
  }
  el.innerHTML = javas.map((j) => {
    const source = j.source === 'launcher' ? 'скачана' : j.source === 'custom' ? 'своя' : 'системная';
    const badge = j.source === 'launcher' ? 'accent' : j.source === 'custom' ? 'cyan' : '';
    return `<div class="java-row">
      <span class="java-major">Java ${j.major}</span>
      <div class="java-meta"><b>${esc(j.name)}</b><small title="${esc(j.path)}">${esc(j.path)}</small></div>
      <span class="badge ${badge}">${source}</span>
      <button type="button" class="btn btn-secondary btn-sm" data-java-path="${esc(j.path)}" data-java-label="${esc('Java ' + j.major + ' · ' + j.name)}">Использовать</button>
    </div>`;
  }).join('');
}

function renderSettings() {
  if (!S.settings) return;
  $('setNickname').value = S.settings.nickname || 'Steve';
  const memMax = Math.max(calcMaxMem(), Number(S.settings.default_memory_mb) || 2048);
  const mem = clampNum(Number(S.settings.default_memory_mb) || 2048, 512, memMax);
  $('setMemory').max = String(memMax);
  $('setMemory').value = String(mem);
  $('setMemoryVal').textContent = `${mem} МБ`;
  const ramGb = Math.round((Number(S.system.ram_total_mb) || 8192) / 1024);
  $('setMemoryHint').textContent = `В системе ${ramGb} ГБ ОЗУ; комфортный максимум — около ${fmtNum(calcMaxMem())} МБ. Память можно переопределить для каждого инстанса отдельно.`;
  $('setJavaPath').value = S.settings.java_path || '';
  $('setAutoJava').checked = S.settings.auto_download_java !== false;
  $('setMinimizeOnLaunch').checked = !!S.settings.minimize_on_launch || S.settings.keep_launcher_open === false;
  const notif = $('setNotifications');
  if (notif) notif.checked = S.settings.notifications_enabled !== false;
  $('setCfKey').value = S.settings.cf_api_key || '';
  $('setCfProxy').value = S.settings.cf_proxy_url || '';
  const js = $('javaStatus');
  js.textContent = S.settings.java_path ? `Своя Java: ${S.settings.java_path} — нажмите «Проверить»` : 'Авто — подбираем совместимую версию для каждого инстанса';
  js.className = 'inline-status';
  const cf = $('cfStatus');
  cf.textContent = '';
  cf.className = 'inline-status';
  renderJavaList();
  updateCfModeBadge();
  applyTheme(S.settings.theme || 'cream');
  renderMsAuth();
  if (S.auth && S.auth.pending && !S.msLoginActive) startMsPolling(2000);
  const app = S.app || {};
  $('aboutVersion').textContent = app.version || '1.0.0';
  $('aboutSize').textContent = app.frozen
    ? `Вес EXE: ${String(app.exe_size_mb).replace('.', ',')} МБ · WebView2 · Python ${app.python || ''}`
    : `Запуск из исходников · WebView2 · Python ${app.python || ''}`;
  $('aboutData').textContent = app.data_dir || '';
  $('aboutData').title = app.data_dir || '';
  const updUrl = $('setUpdateUrl');
  if (updUrl) updUrl.value = S.settings.update_url || '';
  if (typeof renderUpdatePanel === 'function') renderUpdatePanel();
}

async function openNicknameModal() {
  const inst = activeInstance();
  const current = (inst && inst.profile_nickname) || S.settings.nickname || 'Steve';
  openModal(`<div class="overlay" data-overlay="1"><div class="modal" role="dialog" aria-modal="true" style="width:min(480px,94vw)">
    <div class="modal-head"><div><h3>Офлайн-профиль</h3><p>Никнейм для одиночной игры и серверов с online-mode=false</p></div><button type="button" class="modal-close" data-close-modal>${icon('close')}</button></div>
    <div class="modal-body">
      <div class="field"><label for="nickInput">Никнейм</label><input type="text" id="nickInput" class="input" maxlength="16" value="${esc(S.settings.nickname || 'Steve')}" autocomplete="off" spellcheck="false"><small>3–16 символов: латинские буквы, цифры и «_».</small></div>
      <div class="note-line">${icon('info')}<span>Офлайн-режим подходит для одиночной игры и серверов с <code>online-mode=false</code>. Для официальных серверов нужен вход Microsoft (бета) — настройте его в «Настройках → Аккаунт Microsoft».</span></div>
    </div>
    <div class="modal-foot"><button type="button" class="btn btn-secondary" data-close-modal>Отмена</button><button type="button" class="btn btn-primary" id="nickSave">Сохранить</button></div>
  </div></div>`);
  const input = $('nickInput');
  setTimeout(() => { if (input) { input.focus(); input.select(); } }, 60);
  const doSave = async () => {
    const nick = input.value.trim();
    if (!/^[A-Za-z0-9_]{3,16}$/.test(nick)) { toast('Никнейм: 3–16 символов, латиница, цифры и «_»', 'warn', 4000); input.focus(); return; }
    const btn = $('nickSave');
    btn.disabled = true;
    try {
      const res = await callApi('save_settings', { nickname: nick });
      S.settings = res.settings;
      closeModal();
      renderSidebar();
      if (S.page === 'settings') $('setNickname').value = S.settings.nickname || nick;
      if (S.page === 'home') renderHome();
      toast('Никнейм сохранён', 'success', 2400);
    } catch (e) {
      toast(e.message || String(e), 'error', 5000);
      btn.disabled = false;
    }
  };
  $('nickSave').addEventListener('click', doSave);
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); doSave(); } });
}

async function openLogModal() {
  const inst = activeInstance();
  if (!inst) { toast('Сначала создайте инстанс', 'warn'); return; }
  let res;
  try { res = await callApi('get_game_log', inst.id, 260); }
  catch (e) { toast(e.message || String(e), 'error', 5000); return; }
  const text = res.text || '';
  openModal(`<div class="overlay" data-overlay="1"><div class="modal modal-log" role="dialog" aria-modal="true">
    <div class="modal-head"><div><h3>Лог игры · ${esc(inst.name)}</h3><p>Вывод Minecraft сохраняется в файл — консольное окно при запуске не открывается</p></div><button type="button" class="modal-close" data-close-modal>${icon('close')}</button></div>
    <div class="modal-body">
      ${text ? `<pre class="log-pre">${esc(text)}</pre>` : '<div class="log-empty">Лог пока пуст — запустите игру, и здесь появится её вывод.</div>'}
      <div class="log-path">${esc(res.path || '')}</div>
    </div>
    <div class="modal-foot">
      <button type="button" class="btn btn-ghost btn-sm" id="logOpenFolder">${icon('folder-open')}<span>Открыть папку логов</span></button>
      <button type="button" class="btn btn-secondary btn-sm" id="logRefresh">${icon('refresh')}<span>Обновить</span></button>
      <button type="button" class="btn btn-primary btn-sm" data-close-modal>Закрыть</button>
    </div>
  </div></div>`);
  const refresh = $('logRefresh');
  if (refresh) refresh.addEventListener('click', () => openLogModal());
  const of = $('logOpenFolder');
  if (of) of.addEventListener('click', () => openFolder('logs'));
}

function bindSettingsEvents() {
  $('setMemory').addEventListener('input', (e) => { $('setMemoryVal').textContent = `${e.target.value} МБ`; });

  const themeWrap = $('themeOptions');
  if (themeWrap) {
    themeWrap.addEventListener('click', async (e) => {
      const btn = e.target.closest('.theme-option');
      if (!btn || btn.disabled) return;
      const theme = normalizeTheme(btn.dataset.theme);
      const prev = normalizeTheme(S.settings.theme || S.theme || 'cream');
      if (theme === prev && S.settings.theme === theme) return;
      const status = $('themeStatus');
      applyTheme(theme);
      if (status) { status.textContent = `Применяем тему «${THEMES[theme].label}»…`; status.className = 'inline-status'; }
      try {
        const res = await callApi('save_settings', { theme });
        S.settings = res.settings || S.settings;
        const savedTheme = applyTheme(S.settings.theme || theme);
        if (status) { status.textContent = `Тема «${THEMES[savedTheme].label}» применена и сохранена`; status.className = 'inline-status ok'; }
        toast(`Тема: ${THEMES[savedTheme].label}`, 'success', 2200);
      } catch (err) {
        applyTheme(prev);
        if (status) { status.textContent = 'Не удалось сохранить тему: ' + (err.message || err); status.className = 'inline-status err'; }
        toast('Не удалось сохранить тему', 'error', 4200);
      }
    });
  }

  const msLoginBtn = $('btnMsLogin');
  if (msLoginBtn) msLoginBtn.addEventListener('click', async () => {
    const auth = renderMsAuth();
    if (!auth.configured) {
      const m = $('msAuthMsg');
      if (m) { m.className = 'inline-status err'; m.textContent = 'Сначала укажите Client ID приложения Microsoft в настройке ниже.'; }
      return;
    }
    msLoginBtn.disabled = true;
    const msg = $('msAuthMsg');
    if (msg) { msg.className = 'inline-status'; msg.textContent = 'Запрашиваем код входа Microsoft…'; }
    try {
      const res = await callApi('start_ms_login');
      S.auth = Object.assign({}, S.auth, {
        pending: {
          user_code: res.user_code,
          verification_uri: res.verification_uri,
          expires_in: res.expires_in,
          message: res.message,
        },
      });
      renderMsAuth();
      const boxMsg = $('msLoginStatus');
      if (boxMsg) { boxMsg.className = 'inline-status'; boxMsg.textContent = 'Открываем страницу Microsoft…'; }
      if (res.verification_uri) {
        try { await callApi('open_url', res.verification_uri); } catch (_) { /* ссылка всё равно показана в окне */ }
      }
      startMsPolling(2500);
    } catch (e) {
      if (msg) { msg.className = 'inline-status err'; msg.textContent = e.message || String(e); }
      toast(e.message || String(e), 'error', 5000);
    } finally {
      msLoginBtn.disabled = !(S.auth && S.auth.configured);
    }
  });

  const msOpenBtn = $('btnMsOpen');
  if (msOpenBtn) msOpenBtn.addEventListener('click', async () => {
    const pending = S.auth && S.auth.pending;
    if (!pending || !pending.verification_uri) return;
    try { await callApi('open_url', pending.verification_uri); }
    catch (e) { toast(e.message || String(e), 'error', 4200); }
  });

  const msCopyBtn = $('btnMsCopy');
  if (msCopyBtn) msCopyBtn.addEventListener('click', async () => {
    const pending = S.auth && S.auth.pending;
    if (!pending || !pending.user_code) return;
    let ok = false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(pending.user_code);
        ok = true;
      }
    } catch (_) { ok = false; }
    if (!ok) {
      const ta = document.createElement('textarea');
      ta.value = pending.user_code;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      try { ok = document.execCommand('copy'); } catch (_) { ok = false; }
      ta.remove();
    }
    const st = $('msLoginStatus');
    if (st) { st.className = 'inline-status ' + (ok ? 'ok' : ''); st.textContent = ok ? 'Код скопирован.' : 'Не удалось скопировать код — выделите его вручную.'; }
  });

  const msCancelBtn = $('btnMsCancel');
  if (msCancelBtn) msCancelBtn.addEventListener('click', async () => {
    stopMsPolling();
    try { await callApi('cancel_ms_login'); } catch (_) { /* ignore */ }
    S.auth = Object.assign({}, S.auth, { pending: null });
    renderMsAuth();
    const msg = $('msAuthMsg');
    if (msg) { msg.className = 'inline-status'; msg.textContent = 'Вход через Microsoft отменён.'; }
  });

  const msLogoutBtn = $('btnMsLogout');
  if (msLogoutBtn) msLogoutBtn.addEventListener('click', async () => {
    msLogoutBtn.disabled = true;
    try {
      const res = await callApi('logout_ms_account');
      stopMsPolling();
      S.auth = res.auth || { configured: !!(S.settings && S.settings.ms_client_id), account: null, pending: null };
      if (res.settings) S.settings = res.settings;
      renderMsAuth();
      renderSidebar();
      if (S.page === 'home') { try { renderHome(); } catch (_) { /* ignore */ } }
      const msg = $('msAuthMsg');
      if (msg) { msg.className = 'inline-status'; msg.textContent = 'Вы вышли из аккаунта Microsoft. Используется офлайн-профиль.'; }
      toast('Выход из Microsoft выполнен', 'success', 2600);
    } catch (e) {
      toast(e.message || String(e), 'error', 5000);
    } finally {
      msLogoutBtn.disabled = false;
    }
  });

  const msUse = $('msAuthUse');
  if (msUse) msUse.addEventListener('change', async () => {
    const mode = msUse.checked ? 'microsoft' : 'offline';
    if (mode === 'microsoft' && !(S.auth && S.auth.account)) { msUse.checked = false; return; }
    msUse.disabled = true;
    try {
      const res = await callApi('save_settings', { auth_mode: mode });
      S.settings = res.settings || S.settings;
      renderSidebar();
      if (S.page === 'home') { try { renderHome(); } catch (_) { /* ignore */ } }
      const msg = $('msAuthMsg');
      if (msg) {
        msg.className = 'inline-status ok';
        msg.textContent = mode === 'microsoft' ? 'Игры будут запускаться через аккаунт Microsoft.' : 'Игры будут запускаться через офлайн-профиль.';
      }
    } catch (e) {
      msUse.checked = !msUse.checked;
      toast(e.message || String(e), 'error', 4200);
    } finally {
      msUse.disabled = false;
    }
  });

  const msSaveClient = $('btnMsSaveClient');
  if (msSaveClient) msSaveClient.addEventListener('click', async () => {
    const val = ($('msClientId').value || '').trim();
    const st = $('msClientStatus');
    msSaveClient.disabled = true;
    if (st) { st.className = 'inline-status'; st.textContent = 'Сохраняем Client ID…'; }
    try {
      const res = await callApi('save_settings', { ms_client_id: val });
      S.settings = res.settings || S.settings;
      const authRes = await callApi('ms_auth_state');
      S.auth = { configured: authRes.configured, account: authRes.account || null, pending: authRes.pending || null };
      renderMsAuth();
      if (st) { st.className = 'inline-status ' + (val ? 'ok' : ''); st.textContent = val ? 'Client ID сохранён. Теперь можно войти через Microsoft.' : 'Client ID очищен.'; }
      toast(val ? 'Client ID сохранён' : 'Client ID очищен', 'success', 2600);
    } catch (e) {
      if (st) { st.className = 'inline-status err'; st.textContent = e.message || String(e); }
    } finally {
      msSaveClient.disabled = false;
    }
  });

  $('javaList').addEventListener('click', (e) => {
    const b = e.target.closest('[data-java-path]');
    if (!b) return;
    $('setJavaPath').value = b.dataset.javaPath || '';
    const js = $('javaStatus');
    js.textContent = `Выбрана: ${b.dataset.javaLabel || b.dataset.javaPath}. Нажмите «Сохранить настройки».`;
    js.className = 'inline-status ok';
  });

  $('btnTestJava').addEventListener('click', async () => {
    const path = $('setJavaPath').value.trim();
    const js = $('javaStatus');
    if (!path) { js.textContent = 'Пусто — используется автоподбор Java для каждого инстанса.'; js.className = 'inline-status'; return; }
    const btn = $('btnTestJava');
    btn.disabled = true;
    js.textContent = 'Проверяем Java…';
    js.className = 'inline-status';
    try {
      const res = await rawApi('test_java_path', path);
      if (res && res.ok) {
        js.textContent = `Java ${res.java.major} · ${res.java.name} (${res.java.version}) — подходит`;
        js.className = 'inline-status ok';
      } else {
        js.textContent = (res && res.error) || 'Java не найдена или не запускается';
        js.className = 'inline-status err';
      }
    } catch (e) {
      js.textContent = e.message || String(e);
      js.className = 'inline-status err';
    } finally { btn.disabled = false; }
  });

  $('btnFindJava').addEventListener('click', async () => {
    const btn = $('btnFindJava');
    btn.disabled = true;
    const js = $('javaStatus');
    js.textContent = 'Ищем установленные Java…';
    js.className = 'inline-status';
    try {
      const res = await callApi('get_java_list', true);
      S.javas = res.javas || [];
      renderJavaList();
      js.textContent = S.javas.length ? `Найдено установок Java: ${S.javas.length}` : 'Java не найдена — можно включить автозагрузку JRE';
      js.className = 'inline-status ' + (S.javas.length ? 'ok' : '');
    } catch (e) {
      js.textContent = e.message || String(e);
      js.className = 'inline-status err';
    } finally { btn.disabled = false; }
  });

  $('btnTestCf').addEventListener('click', async () => {
    const btn = $('btnTestCf');
    const st = $('cfStatus');
    btn.disabled = true;
    st.textContent = 'Проверяем сохранённые настройки…';
    st.className = 'inline-status';
    try {
      const saved = await callApi('save_settings', { cf_api_key: $('setCfKey').value.trim(), cf_proxy_url: $('setCfProxy').value.trim() });
      S.settings = saved.settings;
      $('setCfKey').value = S.settings.cf_api_key || '';
      $('setCfProxy').value = S.settings.cf_proxy_url || '';
      S.catalogInfo = Object.assign({}, S.catalogInfo, { using_proxy: !(S.settings.cf_api_key || ''), proxy_url: S.settings.cf_proxy_url || '' });
      updateCfModeBadge();
      const res = await rawApi('test_curseforge');
      if (res && res.ok) {
        st.textContent = `${res.message} · ${res.latency_ms} мс`;
        st.className = 'inline-status ok';
      } else {
        st.textContent = (res && (res.error || res.message)) || 'CurseForge не ответил';
        st.className = 'inline-status err';
      }
    } catch (e) {
      st.textContent = e.message || String(e);
      st.className = 'inline-status err';
    } finally { btn.disabled = false; }
  });

  $('btnSaveSettings').addEventListener('click', async () => {
    const btn = $('btnSaveSettings');
    const nick = $('setNickname').value.trim();
    if (!/^[A-Za-z0-9_]{3,16}$/.test(nick)) { toast('Никнейм: 3–16 символов, латиница, цифры и «_»', 'warn', 4200); $('setNickname').focus(); return; }
    const payload = {
      nickname: nick,
      default_memory_mb: clampNum(parseInt($('setMemory').value, 10) || 2048, 512, 32768),
      java_path: $('setJavaPath').value.trim(),
      auto_download_java: $('setAutoJava').checked,
      minimize_on_launch: $('setMinimizeOnLaunch').checked,
      notifications_enabled: $('setNotifications') ? $('setNotifications').checked : true,
      theme: normalizeTheme(S.theme || S.settings.theme || 'cream'),
      cf_api_key: $('setCfKey').value.trim(),
      cf_proxy_url: $('setCfProxy').value.trim(),
      update_url: $('setUpdateUrl') ? $('setUpdateUrl').value.trim() : '',
    };
    btn.disabled = true;
    const old = btn.innerHTML;
    btn.innerHTML = '<span class="spinner" style="width:13px;height:13px"></span><span>Сохранение…</span>';
    try {
      const res = await callApi('save_settings', payload);
      S.settings = res.settings;
      applyTheme(S.settings.theme || normalizeTheme(S.theme || 'cream'));
      S.catalogInfo = Object.assign({}, S.catalogInfo, { using_proxy: !(S.settings.cf_api_key || ''), proxy_url: S.settings.cf_proxy_url || '' });
      $('setMinimizeOnLaunch').checked = !!S.settings.minimize_on_launch;
      if ($('setNotifications')) $('setNotifications').checked = S.settings.notifications_enabled !== false;
      $('setJavaPath').value = S.settings.java_path || '';
      $('setCfKey').value = S.settings.cf_api_key || '';
      $('setCfProxy').value = S.settings.cf_proxy_url || '';
      if ($('setUpdateUrl')) $('setUpdateUrl').value = S.settings.update_url || '';
      updateCfModeBadge();
      if (typeof renderUpdatePanel === 'function') renderUpdatePanel();
      renderSidebar();
      if (S.page === 'home') updateHomeRuntime();
      toast('Настройки сохранены', 'success', 2600);
      try {
        const jr = await callApi('get_java_list', true);
        S.javas = jr.javas || [];
        renderJavaList();
      } catch (_) { /* ignore */ }
    } catch (e) {
      toast(e.message || String(e), 'error', 6000);
    } finally {
      btn.disabled = false;
      btn.innerHTML = old;
    }
  });

  $('btnOpenData').addEventListener('click', async () => {
    try { await callApi('open_data_folder'); }
    catch (e) { toast(e.message || String(e), 'error', 5000); }
  });
}
