/* Мини-Лаунчер — окно поддержки: Telegram */
'use strict';

const SUPPORT_TELEGRAM_URL = 'https://t.me/MiniLauncher_support_bot';

async function openSupportUrl(url, label) {
  try {
    await callApi('open_url', url);
  } catch (e) {
    toast(`Не удалось открыть ${label}: ` + (e.message || String(e)), 'error', 5000);
  }
}

function openSupportTelegram() {
  return openSupportUrl(SUPPORT_TELEGRAM_URL, 'Telegram');
}

function enterSupport() {
  /* Вкладка поддержки статична: общение идёт в Telegram. */
}

function stopSupportPolling() {
  /* Опрос не используется. */
}

function bindSupportEvents() {
  const top = $('btnSupport');
  if (top) top.addEventListener('click', () => navigate('support'));
  const telegram = $('btnSupportTelegram');
  if (telegram) telegram.addEventListener('click', openSupportTelegram);
}
