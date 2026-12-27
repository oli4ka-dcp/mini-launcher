(function () {
  var c = window.MINI_LAUNCHER_CONFIG || {};
  var version = c.version || '3.13.12';
  var bind = function (id, url) {
    var el = document.getElementById(id);
    if (el && url) el.setAttribute('href', url);
  };
  bind('nav-download', c.downloadUrl);
  bind('hero-download', c.downloadUrl);
  bind('bottom-download', c.downloadUrl);
  bind('portable-download', c.portableUrl);
  bind('nav-support', c.supportUrl);
  bind('hero-support', c.supportUrl);
  bind('bottom-support', c.supportUrl);
  bind('server-support', c.supportUrl);
  bind('footer-support', c.supportUrl);
  bind('footer-channel', c.channelUrl);
  var v1 = document.getElementById('version-label');
  var v2 = document.getElementById('version-label-2');
  if (v1) v1.textContent = version;
  if (v2) v2.textContent = version;
  var y = document.getElementById('year');
  if (y) y.textContent = String(new Date().getFullYear());
})();
