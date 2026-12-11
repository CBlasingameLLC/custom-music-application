// The mini player's own page (mini.html): a pop-up window of a browser that has no picture-in-picture windows, or the desktop app's own small window, which can be kept on top of the others.
// What it shows and does is js/miniview.js; this page puts it on itself and follows the look chosen in the app.
import { mountMini } from './miniview.js';

// The page follows the look chosen in the app (the theme and the accent colour), also when it is changed while this window is open.
function follow() {
  try {
    const saved = JSON.parse(localStorage.getItem('mtk.ui.v1') || '{}');
    const root = document.documentElement;
    if (saved.theme === 'light' || saved.theme === 'dark') root.setAttribute('data-theme', saved.theme);
    const vars = saved.vars || {};
    for (const name of Object.keys(vars)) {
      const value = String(vars[name]);
      if (/^--(accent[a-z0-9-]*|on-accent)$/.test(name) && /^(#[0-9a-f]{3,8}|rgba?\([0-9., ]+\))$/i.test(value)) root.style.setProperty(name, value);
    }
  } catch {
    /* storage may be unavailable: the look stays as it is */
  }
}
window.addEventListener('storage', (event) => event.key === 'mtk.ui.v1' && follow());

// The page starts with a "Loading" line (shown until this script runs); the player replaces it.
mountMini(window, document.getElementById('mini'));
