/* Мини-Лаунчер — проверка обновлений и самообновление EXE */
'use strict';

const APP_UPDATE = {
  info: null,
  checking: false,
  notifiedVersion: '',
  taskId: '',
  timer: null,
  pollMs: 30 * 60 * 1000,
  lastAutoCheck: 0,
  focusBound: false,
};

function appVersionText() {
  return String((S.app && S.app.version) || '3.13.32');
}

function renderUpdateHistory() {
  const box = $('updateHistoryList');
  if (!box) return;
  const history = (APP_UPDATE.info && Array.isArray(APP_UPDATE.info.history)) ? APP_UPDATE.info.history : [];
  const details = $('updateHistoryDetails');
  if (details) {
    const summary = details.querySelector('summary');
    if (summary) summary.textContent = history.length ? `История версий · ${history.length}` : 'История версий';
  }
  if (!history.length) {
    box.innerHTML = '<div class="inline-status">История версий появится после проверки обновлений.</div>';
    return;
  }
  const current = appVersionText();
  box.innerHTML = history.map((entry) => {
    const changes = Array.isArray(entry.changes) ? entry.changes : [];
    const isCurrent = String(entry.version) === current;
    return `<article class="update-history-item${isCurrent ? ' current' : ''}">
      <div class="update-history-head"><b>Версия ${esc(entry.version)}</b>${isCurrent ? '<span class="badge accent">установлена</span>' : ''}<span class="update-history-date">${esc(entry.date || '')}</span></div>
      ${entry.title ? `<div class="update-history-title">${esc(entry.title)}</div>` : ''}
      ${changes.length ? `<ul>${changes.map((c) => `<li>${esc(c)}</li>`).join('')}</ul>` : ''}
    </article>`;
  }).join('');
}

function renderUpdatePanel() {
  const info = APP_UPDATE.info;
  const current = appVersionText();
  const badge = $('appUpdateBadge');
  if (badge) {
    badge.textContent = info && info.available ? `доступна ${info.latest}` : current;
    badge.className = `badge ${info && info.available ? 'amber' : (info && info.configured && !info.error ? 'accent' : 'line')}`;
  }
  const status = $('appUpdateStatus');
  if (status) {
    status.className = 'inline-status';
    if (APP_UPDATE.checking) {
      status.textContent = 'Проверяем обновления…';
    } else if (!info) {
      status.textContent = 'Проверка ещё не выполнялась';
    } else if (!info.configured) {
      status.textContent = 'Источник обновлений не настроен — укажите ссылку на latest.json ниже.';
    } else if (info.error) {
      status.className = 'inline-status err';
      status.textContent = `Не удалось проверить обновления: ${info.error}`;
    } else if (info.available) {
      status.className = 'inline-status ok';
      const date = info.release_date ? ` · ${info.release_date}` : '';
      status.textContent = `Доступна версия ${info.latest}${date}. Сейчас установлена ${info.current}.`;
    } else {
      status.className = 'inline-status ok';
      status.textContent = `Установлена последняя версия (${info.current}).`;
    }
  }
  const install = $('btnInstallUpdate');
  if (install) install.classList.toggle('hidden', !(info && info.available));
  const check = $('btnCheckUpdate');
  if (check) {
    check.disabled = APP_UPDATE.checking;
    const label = check.querySelector('span');
    if (label) label.textContent = APP_UPDATE.checking ? 'Проверяем…' : 'Проверить обновления';
  }
  const top = $('btnAppUpdate');
  if (top) {
    const available = !!(info && info.available);
    top.classList.toggle('hidden', !available);
    const label = $('btnAppUpdateLabel');
    if (label && available) label.textContent = `Обновление ${info.latest}`;
  }
  renderUpdateHistory();
}

function applyUpdateInfo(info, opts = {}) {
  APP_UPDATE.info = info || null;
  renderUpdatePanel();
  const notify = opts.notify === true;
  if (notify && info && info.available && APP_UPDATE.notifiedVersion !== info.latest) {
    APP_UPDATE.notifiedVersion = info.latest;
    toast(`Доступно обновление лаунчера ${info.latest}`, 'info', 5000);
  }
}

async function checkAppUpdate(force = false, silent = false) {
  if (APP_UPDATE.checking) return APP_UPDATE.info;
  APP_UPDATE.checking = true;
  APP_UPDATE.lastAutoCheck = Date.now();
  renderUpdatePanel();
  try {
    const res = await callApi('check_app_update', !!force);
    if (res && res.ok === false) throw new Error(res.error || 'Ошибка проверки обновлений');
    applyUpdateInfo(res, { notify: !!(res && res.available) });
    if (force && !silent) {
      if (res && res.configured && !res.error && !res.available) {
        toast(`Установлена последняя версия (${res.current})`, 'success', 3400);
      } else if (res && !res.configured) {
        toast('Источник обновлений не настроен — укажите ссылку на latest.json', 'warn', 5000);
      } else if (res && res.error) {
        toast(`Не удалось проверить обновления: ${res.error}`, 'error', 6000);
      }
    }
    return res;
  } catch (e) {
    if (silent && APP_UPDATE.info && APP_UPDATE.info.available) return APP_UPDATE.info;
    const info = {
      configured: true,
      available: false,
      current: appVersionText(),
      latest: '',
      error: e.message || String(e),
    };
    applyUpdateInfo(info, { notify: false });
    if (!silent) toast(`Не удалось проверить обновления: ${info.error}`, 'error', 6000);
    return info;
  } finally {
    APP_UPDATE.checking = false;
    renderUpdatePanel();
  }
}

function autoCheckAppUpdate() {
  if (APP_UPDATE.taskId || APP_UPDATE.checking) return;
  APP_UPDATE.lastAutoCheck = Date.now();
  checkAppUpdate(false, true);
}

function startAppUpdatePolling() {
  if (APP_UPDATE.timer) clearInterval(APP_UPDATE.timer);
  APP_UPDATE.timer = setInterval(autoCheckAppUpdate, APP_UPDATE.pollMs);
  APP_UPDATE.lastAutoCheck = Date.now();
  if (!APP_UPDATE.focusBound) {
    APP_UPDATE.focusBound = true;
    window.addEventListener('focus', () => {
      if (Date.now() - APP_UPDATE.lastAutoCheck > 10 * 60 * 1000) autoCheckAppUpdate();
    });
  }
}

function openUpdateModal(info) {
  if (!info || !info.available) {
    checkAppUpdate(true).then((res) => {
      if (res && res.available) openUpdateModal(res);
    });
    return;
  }
  let changes = Array.isArray(info.changes) ? info.changes.slice() : [];
  if (!changes.length && info.notes) changes = String(info.notes).split(/\r?\n/).map((x) => x.replace(/^[•\-*\s]+/, '').trim()).filter(Boolean);
  const notes = changes.length
    ? `<ul class="update-changes-list">${changes.map((c) => `<li>${esc(c)}</li>`).join('')}</ul>`
    : '<div class="update-notes">Новая версия лаунчера с улучшениями и исправлениями.</div>';
  const date = info.release_date ? `<div class="update-date">Дата релиза: ${esc(info.release_date)}</div>` : '';
  const size = info.size ? `<div class="update-meta">Размер загрузки: ${esc(fmtSize(info.size))}${info.sha256 ? ' · SHA-256 проверяется после скачивания' : ''}</div>` : '';
  openModal(`<div class="overlay" data-overlay="1"><div class="modal" role="dialog" aria-modal="true" style="width:min(520px,94vw)">
    <div class="modal-head"><div><h3>Доступно обновление ${esc(info.latest)}</h3><p>Сейчас установлена версия ${esc(info.current)}${info.title ? ` · ${esc(info.title)}` : ''}</p></div><button type="button" class="modal-close" data-close-modal>${icon('close')}</button></div>
    <div class="modal-body">
      <div class="update-notes"><b>Что нового:</b>${notes}</div>
      ${date}${size}
      <div class="note-line">${icon('info')}<span>Лаунчер скачает новый EXE, проверит контрольную сумму, закроется, заменит файл и запустится заново. Инстансы, миры и настройки сохранятся.</span></div>
    </div>
    <div class="modal-foot"><button type="button" class="btn btn-secondary" data-close-modal>Позже</button><button type="button" class="btn btn-primary" id="updateNowBtn">${icon('download')}<span>Скачать и обновить</span></button></div>
  </div></div>`);
  const btn = $('updateNowBtn');
  if (btn) btn.addEventListener('click', () => startAppUpdate());
}

async function startAppUpdate() {
  if (APP_UPDATE.taskId) return;
  let info = APP_UPDATE.info;
  if (!info || !info.available) info = await checkAppUpdate(true);
  if (!info || !info.available) return;
  if (info.error) { toast(info.error, 'error', 6000); return; }
  closeModal();
  try {
    const res = await callApi('start_app_update');
    const task = res && res.task;
    if (!task) throw new Error('Не удалось запустить скачивание обновления');
    APP_UPDATE.taskId = task.id;
    watchTask(task, {
      onDone: async (doneTask) => {
        APP_UPDATE.taskId = '';
        if (!doneTask || doneTask.status !== 'done') return;
        try {
          await callApi('apply_app_update');
          toast('Обновление установлено. Лаунчер перезапускается…', 'success', 6000);
        } catch (e) {
          toast(`Не удалось установить обновление: ${e.message || String(e)}`, 'error', 8000);
        }
      },
      onError: () => { APP_UPDATE.taskId = ''; },
      onCancel: () => { APP_UPDATE.taskId = ''; },
    });
    // Показываем задачу сразу, не дожидаясь первого опроса
    APP_UPDATE.taskId = task.id;
  } catch (e) {
    APP_UPDATE.taskId = '';
    toast(e.message || String(e), 'error', 7000);
  }
}

function bindUpdateEvents() {
  const top = $('btnAppUpdate');
  if (top) top.addEventListener('click', () => openUpdateModal(APP_UPDATE.info));
  const check = $('btnCheckUpdate');
  if (check) check.addEventListener('click', () => checkAppUpdate(true));
  const install = $('btnInstallUpdate');
  if (install) install.addEventListener('click', () => openUpdateModal(APP_UPDATE.info));
  renderUpdatePanel();
  startAppUpdatePolling();
}
