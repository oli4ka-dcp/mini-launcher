/* Поддержка проекта: ссылки на площадки подставляются сюда после регистрации */
'use strict';

const DONATION_PLATFORMS = [
  { id: 'donationalerts', name: 'DonationAlerts', note: 'Карты РФ и СНГ', url: 'https://www.donationalerts.com/r/oli_4ka' },
  { id: 'kofi', name: 'Ko-fi', note: 'Зарубежные карты', url: '' },
];

function normalizeDonationUrl(raw) {
  try {
    const url = new URL(String(raw || '').trim());
    if (url.protocol === 'http:' || url.protocol === 'https:') return url.href;
  } catch (_) { /* пустая или некорректная ссылка */ }
  return '';
}

function donationOptionHtml(platform) {
  const ready = !!normalizeDonationUrl(platform.url);
  return `<button type="button" class="donate-option${ready ? '' : ' is-soon'}" data-donate-id="${esc(platform.id)}"${ready ? '' : ' disabled'}>
    <span class="donate-icon" aria-hidden="true">${icon('coffee')}</span>
    <span class="donate-text"><strong>${esc(platform.name)}</strong><small>${esc(platform.note)}</small></span>
    <span class="donate-action">${ready ? `Открыть ${icon('external')}` : 'Скоро'}</span>
  </button>`;
}

function openDonateModal() {
  const readyCount = DONATION_PLATFORMS.filter((p) => normalizeDonationUrl(p.url)).length;
  const note = readyCount
    ? (readyCount < DONATION_PLATFORMS.length ? 'Остальные способы поддержки появятся позже.' : 'Оплата откроется в браузере на странице выбранной площадки.')
    : 'Ссылки на поддержку скоро появятся — спасибо, что интересуешься проектом.';
  openModal(`<div class="overlay" data-overlay="1"><div class="modal donate-modal" role="dialog" aria-modal="true" aria-labelledby="donateTitle">
    <div class="modal-head"><div><h3 id="donateTitle">Автору на кофе</h3><p>Лаунчер бесплатный — спасибо за поддержку</p></div><button type="button" class="modal-close" data-close-modal title="Закрыть" aria-label="Закрыть">${icon('close')}</button></div>
    <div class="modal-body">
      <div class="donate-options">${DONATION_PLATFORMS.map(donationOptionHtml).join('')}</div>
      <p class="donate-note">${esc(note)}</p>
    </div>
  </div></div>`);
}

function bindDonateEvents() {
  const btn = $('btnDonate');
  if (!btn) return;
  if (!btn.dataset.donateBound) {
    btn.dataset.donateBound = '1';
    btn.addEventListener('click', openDonateModal);
  }
  const root = $('modalRoot');
  if (root && !root.dataset.donateBound) {
    root.dataset.donateBound = '1';
    root.addEventListener('click', (e) => {
      const option = e.target.closest('[data-donate-id]');
      if (!option || option.disabled) return;
      const platform = DONATION_PLATFORMS.find((p) => p.id === option.dataset.donateId);
      const url = platform ? normalizeDonationUrl(platform.url) : '';
      if (!url) return;
      openUrl(url);
      closeModal();
    });
  }
}

bindDonateEvents();
