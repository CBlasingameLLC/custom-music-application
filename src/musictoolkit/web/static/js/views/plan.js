// What to get next: the albums that would bring the most of what you play into your library, from your listening history (and what you saved on Spotify). Links only: nothing here downloads music.
import { api, fmt, html, useAsync, useState, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { Button, Empty, Spinner } from '../components.js';
import { confirmDialog } from '../dialogs.js';
import { go, layout, library, notifyError, toast } from '../state.js';

const ORDERS = [['broad', 'Broad', 'An artist’s further albums count for less, so the list reaches more of what you play'], ['plays', 'Most played', 'The albums that cover the most plays, whoever they are by']];
const PERIODS = [['all', 'All time'], ['3y', 'Last 3 years'], ['1y', 'Last year']];
const LIST_LENGTH = 100;

/** 41.7% as "42%", 3.4% as "3.4%", and a sliver as "<0.1%". */
export function percent(share) {
  const value = (share || 0) * 100;
  if (value >= 10) return `${Math.round(value)}%`;
  if (value >= 0.1) return `${value.toFixed(1)}%`;
  return value > 0 ? '<0.1%' : '0%';
}

function Chips({ label, options, value, onChange }) {
  return html`<div class="chip-row" role="group" aria-label=${label}>
    ${options.map(([id, text, hint]) => html`<button type="button" key=${id} class="chip ${value === id ? 'on' : ''}" aria-pressed=${value === id} title=${hint} onClick=${() => onChange(id)}>${text}</button>`)}
  </div>`;
}

/** One line for a phone: what the first few dozen albums would do to the share. */
export function headline(summary) {
  const point = summary.curve.find((p) => p.albums >= 25) || summary.curve[summary.curve.length - 1];
  return `The top ${fmt.number(point.albums)} albums take you from ${percent(summary.covered)} to ${percent(point.coverage)} of what you play`;
}

/** How much of what is played the library would hold with the top few albums: the reason to stop somewhere. */
function Curve({ summary }) {
  const rows = [{ label: 'Now', share: summary.covered }, ...summary.curve.map((p) => ({ label: `Top ${fmt.number(p.albums)}`, share: p.coverage }))];
  return html`<div class="plan-curve" role="list" aria-label="Share of your plays that are songs you have">
    ${rows.map((row) => html`<div class="plan-curve-row" role="listitem" key=${row.label}>
      <span class="plan-curve-label">${row.label}</span>
      <div class="bar-track"><div class="bar-fill" style=${{ width: `${Math.max(1, row.share * 100)}%` }}></div></div>
      <span class="bar-value">${percent(row.share)}</span>
    </div>`)}
  </div>`;
}

function Item({ item, onSetAside }) {
  const facts = item.songs > 0
    ? [
        fmt.plural(item.plays, 'play'),
        item.hours ? `${item.hours} h` : null,
        item.first_year ? (item.first_year === item.last_year ? `${item.first_year}` : `${item.first_year}–${item.last_year}`) : null,
        `you have ${item.owned} of the ${fmt.plural(item.songs, 'song')} you play`,
        item.gain > 0 ? html`adds <strong>${percent(item.share)}</strong> of your listening` : null,
      ].filter(Boolean)
    : ['Not played in this period'];
  return html`<article class="plan-item">
    <div class="plan-rank" aria-hidden="true">${item.rank}</div>
    <div class="plan-main">
      <h2>${item.artist} <span class="dash">-</span> ${item.album}</h2>
      <p class="plan-badges">
        ${item.saved && html`<span class="badge">Saved on Spotify</span>`}
        ${item.liked > 0 && html`<span class="badge"><${Icon} name="heart" size=${11} /> ${fmt.plural(item.liked, 'liked song')}</span>`}
        ${item.followed && html`<span class="badge">You follow ${item.artist}</span>`}
      </p>
      <p class="subtle plan-facts">${facts.map((piece, i) => html`<span key=${i}>${i ? ' · ' : ''}${piece}</span>`)}</p>
      ${item.missing.length > 0 && html`<p class="plan-missing"><span class="subtle">Songs you would get:</span> ${item.missing.map((song, i) => html`<span key=${song.title}>${i ? ', ' : ''}${song.title}${song.plays ? html` <span class="subtle">(${fmt.number(song.plays)})</span>` : ''}</span>`)}</p>`}
      <div class="reco-links">${item.links.map((l) => html`<a class="pill" key=${l.label} href=${l.url} target="_blank" rel="noopener noreferrer"><${Icon} name="external" size=${12} /> ${l.label}</a>`)}</div>
    </div>
    <div class="reco-actions plan-actions">
      <${Button} small icon="check" onClick=${() => onSetAside(item, 'have')} title="I have this somewhere else: leave it out of the list">I have this<//>
      <${Button} small icon="x" onClick=${() => onSetAside(item, 'skip')} title="Not interested: leave it out of the list">Not interested<//>
    </div>
  </article>`;
}

function Hidden({ entries, onRestore }) {
  if (!entries) return html`<${Spinner} />`;
  if (entries.length === 0) return html`<p class="subtle pad">Nothing is set aside. Albums you mark “I have this” or “Not interested” are kept here, so they can come back.</p>`;
  return html`<div class="batch-list">${entries.map((entry) => html`<div class="batch-row" key=${entry.artist + entry.album}>
    <span>${entry.artist} <span class="dash">-</span> ${entry.album}</span>
    <span class="subtle">${entry.reason === 'have' ? 'I have this' : 'Not interested'}</span>
    <span class="spacer"></span>
    <${Button} small icon="undo" onClick=${() => onRestore(entry)}>Bring back<//>
  </div>`)}</div>`;
}

function exportUrl(format, mode, period) {
  const url = new URL('/api/plan/export', location.origin);
  url.search = new URLSearchParams({ format, mode, period, limit: 200 }).toString();
  return url;
}

/** The tab on Discover. */
export function PlanTab() {
  const rev = useStore(library, (s) => s.rev);
  const phone = useStore(layout, (s) => s.phone);
  const [mode, setMode] = useState('broad');
  const [period, setPeriod] = useState('all');
  const [version, setVersion] = useState(0);
  const [showHidden, setShowHidden] = useState(false);
  const { data, error } = useAsync(() => api('/plan', { params: { mode, period, limit: LIST_LENGTH } }), [mode, period, rev, version]);
  const { data: hidden } = useAsync(() => (showHidden ? api('/plan/hidden') : Promise.resolve(null)), [showHidden, version]);
  const reload = () => setVersion((v) => v + 1);

  async function setAside(item, reason) {
    try {
      await api('/plan/hide', { method: 'POST', body: { artist: item.artist, album: item.album, reason } });
      toast(reason === 'have' ? `${item.album} is left out: you have it.` : `${item.album} is left out.`, 'success');
      reload();
    } catch (e) { notifyError(e); }
  }
  async function bringBack(entry) {
    try {
      await api('/plan/unhide', { method: 'POST', body: { artist: entry.artist, album: entry.album } });
      reload();
    } catch (e) { notifyError(e); }
  }
  async function copyList() {
    try {
      const text = await (await fetch(exportUrl('md', mode, period))).text();
      await navigator.clipboard.writeText(text);
      toast('Copied. Paste it into a message to share the list.', 'success');
    } catch {
      toast('Could not copy it here, so it is downloading instead.', 'info');
      location.assign(exportUrl('md', mode, period));
    }
  }
  async function forgetSaved() {
    const ok = await confirmDialog({ title: 'Forget what you saved on Spotify?', message: 'The albums you saved, the songs you liked and the artists you follow are removed from here. Your listening history is not touched.', confirm: 'Forget it', danger: true });
    if (!ok) return;
    try { await api('/plan/saved', { method: 'DELETE' }); reload(); } catch (e) { notifyError(e); }
  }

  if (error) return html`<${Empty} icon="alert" title="Could not work out the list">${error.message}<//>`;
  if (!data) return html`<${Spinner} />`;
  const { summary, items } = data;
  const saved = summary.saved;
  const savedAny = saved.albums + saved.songs + saved.artists > 0;

  if (!summary.history && !savedAny) {
    return html`<${Empty} icon="compass" title="Your listening history comes first">
      <p>This list is worked out from what you play: it finds the albums that would bring the most of your listening into your library. Import your Spotify history and it starts with years of it.</p>
      <p class="subtle">Ask Spotify for <strong>Extended streaming history</strong> (every play) and <strong>Account data</strong> (the albums you saved and the songs you liked). Both can be requested at once.</p>
      <${Button} kind="primary" icon="upload" onClick=${() => go('/history/import')}>Import Spotify data<//>
    <//>`;
  }

  return html`
    <div class="stat-row plan-stats">
      <div class="stat"><strong>${percent(summary.covered)}</strong><span>of what you play is in your library already</span></div>
      <div class="stat"><strong>${fmt.number(summary.songs_owned)} <small>of ${fmt.number(summary.songs)}</small></strong><span>songs you play are here</span></div>
      <div class="stat"><strong>${fmt.number(summary.candidates)}</strong><span>${summary.candidates === 1 ? 'album' : 'albums'} would add something</span></div>
    </div>
    ${summary.curve.length > 0 && (phone
      ? html`<details class="plan-section plan-curve-details"><summary>${headline(summary)}</summary><${Curve} summary=${summary} /></details>`
      : html`<section class="plan-section"><h2 class="section-title small">How much of what you play you would have</h2><${Curve} summary=${summary} /></section>`)}
    <div class="plan-controls">
      <span class="plan-label subtle" aria-hidden="true">Order</span><${Chips} label="Order" options=${ORDERS} value=${mode} onChange=${setMode} />
      <span class="plan-label subtle" aria-hidden="true">Period</span><${Chips} label="Period" options=${PERIODS} value=${period} onChange=${setPeriod} />
      <span class="spacer"></span>
      <${Button} small icon="copy" onClick=${copyList} title="Copy the list as text, to paste into a message">Copy the list<//>
      <a class="btn small" href=${exportUrl('csv', mode, period)} download="what-to-get-next.csv"><${Icon} name="download" size=${15} /><span>Spreadsheet</span></a>
    </div>
    ${items.length === 0
      ? html`<${Empty} icon="check" title="Nothing to get">
          <p>${summary.plays > 0 ? 'Your library already has the songs you play (or what is left is too little to be worth a line). Try a longer period.' : 'Nothing was played in this period.'}</p>
        <//>`
      : html`<div class="plan-list">${items.map((item) => html`<${Item} key=${item.artist + '|' + item.album} item=${item} onSetAside=${setAside} />`)}</div>`}
    <p class="radar-foot subtle">
      <button type="button" class="link-btn" aria-expanded=${showHidden} onClick=${() => setShowHidden((v) => !v)}>${showHidden ? 'Hide the ones set aside' : `Set aside${summary.hidden ? ` (${summary.hidden})` : ''}`}</button>
      ${savedAny && html`${' · '}<span>From Spotify: ${[saved.albums && fmt.plural(saved.albums, 'saved album'), saved.songs && fmt.plural(saved.songs, 'liked song'), saved.artists && fmt.plural(saved.artists, 'followed artist')].filter(Boolean).join(', ')} ·
        <button type="button" class="link-btn" onClick=${forgetSaved}>Forget</button></span>`}
    </p>
    ${showHidden && html`<${Hidden} entries=${hidden?.items} onRestore=${bringBack} />`}
    <details class="plan-how">
      <summary>How this is worked out</summary>
      <ul>
        <li>Every play of ${summary.weights.seconds} seconds or more counts as a song played; a skipped song does not. ${fmt.number(summary.plays)} plays are counted${summary.unnamed ? `, and ${fmt.number(summary.unnamed)} more had no artist or song name to go by` : ''}.</li>
        <li>An album brings in all of its songs at once, so the list takes the album that adds the most plays that are not in your library, then the one that adds the most of what is then left, and so on. A song counts as yours when your library has a song of that name by that artist, on any album.</li>
        <li>A liked song counts as ${summary.weights.liked} more plays and a saved album as ${summary.weights.saved}.${summary.weights.broad ? ` In the broad order, an artist’s second album counts for ${Math.round(summary.weights.broad * 100)}% of its worth, the third for ${Math.round(summary.weights.broad ** 2 * 100)}%.` : ''}</li>
        <li>Music Toolkit never downloads music. The links open MusicBrainz, Bandcamp or YouTube in your browser, so you can listen first and buy what you love.</li>
      </ul>
    </details>`;
}
