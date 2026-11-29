// The DJ's controls: the strip on Home, the switch above the queue, and the line that says why a song was chosen.
import { html, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { Button } from '../components.js';
import { carryOn, dj, DJ_SOURCE, MIXES, setMix, startDj, stopDj } from '../dj.js';
import { player } from '../player.js';
import { isTrack } from '../items.js';

/** Familiar, Mixed or New to you: the share of songs played often, songs not played for months, and songs never played. */
export function MixChips({ value, onChange, label = 'How new the songs are' }) {
  return html`<div class="chip-row" role="group" aria-label=${label}>
    ${MIXES.map((m) => html`<button type="button" key=${m.value} class="chip ${value === m.value ? 'on' : ''}" aria-pressed=${value === m.value} title=${m.hint} onClick=${() => onChange(m.value)}>${m.label}</button>`)}
  </div>`;
}

/** On Home: start the DJ, and say how new its songs should be. */
export function DjStrip() {
  const { on, mix, busy, error } = useStore(dj);
  const source = useStore(player, (s) => s.source); // (the selector is read as it was at the first draw: what it picks has to be a thing of the player alone)
  const queued = useStore(player, (s) => s.order.length > 0);
  const playing = on && source === DJ_SOURCE && queued;
  return html`<section class="dj-strip" aria-labelledby="dj-strip-title">
    <span class="dj-art" aria-hidden="true"><${Icon} name="sparkles" size=${26} /></span>
    <div class="dj-body">
      <h2 id="dj-strip-title">DJ</h2>
      <p class="subtle">An endless queue from what you play, and the reason for every song.</p>
      <${MixChips} value=${mix} onChange=${setMix} />
    </div>
    <div class="dj-actions">
      ${playing
        ? html`<${Button} icon="stop" onClick=${stopDj}>Stop the DJ<//>`
        : html`<${Button} kind="primary" icon="play" disabled=${busy} onClick=${() => startDj()}>${busy ? 'Starting…' : 'Start the DJ'}<//>`}
    </div>
    ${error && html`<p class="dj-error" role="alert"><${Icon} name="alert" size=${14} /> ${error}</p>`}
  </section>`;
}

/** Above the queue: keep adding songs when it runs low, and how new they should be. */
export function DjSwitch() {
  const { on, mix, error } = useStore(dj);
  return html`<span class="dj-switch">
    <button type="button" class="chip-btn" aria-pressed=${on} title="Keep adding songs from your listening when the queue is nearly out" onClick=${() => (on ? stopDj() : carryOn())}><${Icon} name="sparkles" size=${14} /> DJ</button>
    ${on && html`<${MixChips} value=${mix} onChange=${setMix} label="How new the DJ's songs are" />`}
    ${on && error && html`<span class="dj-error" role="alert">${error}</span>`}
  </span>`;
}

/** Why the DJ chose a song, in what it counted. */
export function WhyLine({ track }) {
  if (!isTrack(track) || !track.dj?.why) return null;
  return html`<p class="np-why" title=${track.dj.reasons?.slice(1).join(' · ') || undefined}><${Icon} name="sparkles" size=${14} /><span>${track.dj.why}</span></p>`;
}
