// The DJ's controls: the strip on Home, the switch above the queue, and the line that says why a song was chosen.
import { html, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { carryOn, dj, DJ_SOURCE, MIXES, setMix, startDj, stopDj } from '../dj.js';
import { player } from '../player.js';
import { isTrack } from '../items.js';

/** Familiar, Mixed or New to you: the share of songs played often, songs not played for months, and songs never played.
 *  `seg` draws the three as one segmented control (on Home); without it they are a row of pills (above the queue). */
export function MixChips({ value, onChange, label = 'How new the songs are', seg = false }) {
  return html`<div class="chip-row ${seg ? 'seg' : ''}" role="group" aria-label=${label}>
    ${MIXES.map((m) => html`<button type="button" key=${m.value} class="chip ${value === m.value ? 'on' : ''}" aria-pressed=${value === m.value} title=${m.hint} onClick=${() => onChange(m.value)}>${m.label}</button>`)}
  </div>`;
}

/** On Home, in the row of things to start: the DJ. The tile starts it (or stops it) with one tap, and says how new its songs should be. */
export function DjStrip() {
  const { on, mix, busy, error } = useStore(dj);
  const source = useStore(player, (s) => s.source); // (the selector is read as it was at the first draw: what it picks has to be a thing of the player alone)
  const queued = useStore(player, (s) => s.order.length > 0);
  const playing = on && source === DJ_SOURCE && queued;
  return html`<section class="launch dj-strip ${playing ? 'on' : ''}" aria-labelledby="dj-strip-title">
    <span class="launch-icon" aria-hidden="true"><${Icon} name="sparkles" size=${20} /></span>
    <div class="launch-text">
      <h2 class="launch-title" id="dj-strip-title">DJ</h2>
      <p class="launch-sub" id="dj-strip-sub">${busy ? 'Starting…' : playing ? html`<span class="live" aria-hidden="true"></span>On` : 'An endless queue from what you play'}</p>
      ${error && html`<p class="dj-error" role="alert"><${Icon} name="alert" size=${14} /> ${error}</p>`}
    </div>
    ${playing
      ? html`<button type="button" class="launch-go" aria-label="Stop the DJ" aria-describedby="dj-strip-sub" title="Stop the DJ" onClick=${stopDj}><${Icon} name="stop" size=${16} /></button>`
      : html`<button type="button" class="launch-go" aria-label="Start the DJ" aria-describedby="dj-strip-sub" title="Start the DJ: an endless queue from what you play, and the reason for every song" disabled=${busy} onClick=${() => startDj()}>${busy ? html`<span class="spinner" aria-hidden="true"></span>` : html`<${Icon} name="play" size=${16} />`}</button>`}
    <${MixChips} seg value=${mix} onChange=${setMix} />
  </section>`;
}

/** Above the queue: keep adding songs when it runs low, and how new they should be. */
export function DjSwitch() {
  const { on, mix, error } = useStore(dj);
  return html`<span class="dj-switch">
    <button type="button" class="chip-btn" aria-pressed=${on} title="Keep adding songs from your listening when the queue is nearly out" onClick=${() => (on ? stopDj() : carryOn())}><${Icon} name="sparkles" size=${14} /> DJ</button>
    ${on && html`<${MixChips} seg value=${mix} onChange=${setMix} label="How new the DJ's songs are" />`}
    ${on && error && html`<span class="dj-error" role="alert">${error}</span>`}
  </span>`;
}

/** Why the DJ chose a song, in what it counted. */
export function WhyLine({ track }) {
  if (!isTrack(track) || !track.dj?.why) return null;
  return html`<p class="np-why" title=${track.dj.reasons?.slice(1).join(' · ') || undefined}><${Icon} name="sparkles" size=${14} /><span>${track.dj.why}</span></p>`;
}
