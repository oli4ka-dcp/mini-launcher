'use strict';

(function () {
  var hrefs = {
    cream: 'themes/cream-graphite.css',
    graphite: 'themes/graphite-ice.css',
    night: 'themes/night-blue.css',
    forest: 'themes/forest.css',
    sunset: 'themes/sunset.css',
    neon: 'themes/neon.css'
  };
  var key = 'mini-launcher-theme';
  var saved = '';
  try {
    var fromUrl = new URLSearchParams(location.search).get('theme') || '';
    if (hrefs[fromUrl]) saved = fromUrl;
  } catch (e) {
    saved = '';
  }
  if (!hrefs[saved]) {
    try {
      saved = localStorage.getItem(key) || '';
    } catch (e) {
      saved = '';
    }
  }
  var theme = hrefs[saved] ? saved : 'cream';
  var link = document.getElementById('themeStyles');
  if (!link) {
    link = document.createElement('link');
    link.id = 'themeStyles';
    link.rel = 'stylesheet';
    document.head.appendChild(link);
  }
  link.setAttribute('href', hrefs[theme]);
  document.documentElement.setAttribute('data-theme', theme);
})();
