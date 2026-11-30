// Settings, Update this server: look for a newer version, install it, and follow it to the end (the work is the server's: musictoolkit/updates.py asks, and
// packaging/linux/musictoolkit-update does it, as root). What the card says is made by updaterows.js from what the server answers.
import { api, html, useCallback, useEffect, useRef, useState } from '../lib.js';
import { Icon } from '../icons.js';
import { Button } from '../components.js';
import { notifyError, toast } from '../state.js';
import { updateCard } from '../updaterows.js';

const QUICK = 2000; // milliseconds between two looks while an update is going on or about to
const RELOAD_AFTER = 1800; // milliseconds that an update that worked is shown before the page is loaded again (it is the old page)
const ICON = { ok: 'check', bad: 'alert', busy: 'refresh', info: 'info' };

/** The state of the card: what the server says (looked at again every two seconds while an update is on), what this page has done, and the buttons. */
export function useServerUpdate() {
  const [info, setInfo] = useState(null);
  const [, redraw] = useState(0);
  const page = useRef({ asked: null, restarting: false, saw: false });
  const reloading = useRef(false);

  /** Ask the server. A look that gets no answer is not an error to show: while an update is on, it is how the restart looks. (A look that is answered after the page has
   * gone to another view changes nothing: Preact does not draw a component that is not there.) */
  const look = useCallback(async (path = '', options = undefined, { quiet = false } = {}) => {
    try {
      const next = await api(`/system/update${path}`, options);
      page.current.restarting = false;
      setInfo(next);
      return next;
    } catch (error) {
      if (!quiet) throw error;
      page.current.restarting = true;
      redraw((n) => n + 1);
      return null;
    }
  }, []);

  useEffect(() => { look('', undefined, { quiet: true }); }, [look]);

  const card = updateCard(info, { ...page.current });

  useEffect(() => {
    if (!card.active) return undefined;
    page.current.saw = true;
    const timer = setInterval(() => look('', undefined, { quiet: true }), QUICK);
    return () => clearInterval(timer);
  }, [card.active, look]);

  useEffect(() => {
    if (!card.reload || reloading.current) return undefined;
    reloading.current = true;
    toast(`Updated to ${info.version}. Loading the new version of this page…`, 'success', RELOAD_AFTER + 1000);
    const timer = setTimeout(() => location.reload(), RELOAD_AFTER);
    return () => clearTimeout(timer);
  }, [card.reload]);

  const check = async () => {
    try { await look('/check', { method: 'POST' }); } catch (error) { notifyError(error); }
  };
  const start = async (version) => {
    try {
      const next = await look('', { method: 'POST', body: { version } });
      if (next) page.current.asked = next.now;
    } catch (error) {
      notifyError(error);
      look('', undefined, { quiet: true }); // (what the server says now: another page may have asked, or a newer version came out)
    }
  };
  const withdraw = async () => {
    try {
      await look('', { method: 'DELETE' });
      page.current.asked = null;
    } catch (error) { notifyError(error); }
  };
  return { info, card, check, start, withdraw };
}

/** What is said, and the buttons. */
export function ServerUpdate({ update }) {
  const { card, check, start, withdraw } = update;
  const copy = () => navigator.clipboard?.writeText(card.setup).then(() => toast('Commands copied', 'success', 1800), () => toast('Select the commands and copy them', 'info'));
  return html`<div class="server-update">
    ${card.blocks.map((block, index) => html`<div class="update-block ${block.tone}" role=${block.tone === 'bad' ? 'alert' : 'status'} key=${index}>
      <p class="update-head"><${Icon} name=${ICON[block.tone]} size=${16} /><span>${block.headline}</span></p>
      ${block.lines.map((line, i) => html`<p class="update-line" key=${i}>${line}</p>`)}
    </div>`)}
    ${card.progress && html`<div class="progress update-progress" role="progressbar" aria-label="How far the update is" aria-valuemin="0" aria-valuemax=${card.progress.total} aria-valuenow=${card.progress.done}>
      <div style=${{ width: `${Math.min(100, (card.progress.done / card.progress.total) * 100)}%` }}></div>
    </div>`}
    ${card.setup && html`<pre class="line">${card.setup}</pre>
      <div class="row-actions"><${Button} icon="copy" onClick=${copy}>Copy the commands<//></div>`}
    <div class="row-actions">
      ${card.button && html`<${Button} kind="primary" icon="download" disabled=${Boolean(card.button.disabled)} onClick=${() => start(card.button.version)}>${card.button.label}<//>`}
      ${card.check && html`<${Button} icon="refresh" onClick=${check}>Check for updates<//>`}
      ${card.withdraw && html`<${Button} icon="x" onClick=${withdraw}>Take the request back<//>`}
      ${card.link && html`<a class="btn" href=${card.link} target="_blank" rel="noopener noreferrer">What is in it <${Icon} name="external" size=${14} /></a>`}
    </div>
    ${card.button && card.button.disabled && html`<p class="note warn" role="status"><${Icon} name="info" size=${14} /><span>${card.button.disabled}</span></p>`}
  </div>`;
}
