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
    saved = localStorage.getItem(key) || '';
  } catch (e) {
    saved = '';
  }
  var theme = hrefs[saved] ? saved : 'cream';
  var link = document.getElementById('themeStyles');
  if (link) link.setAttribute('href', hrefs[theme]);
  document.documentElement.setAttribute('data-theme', theme);
})();
