// The DJ's voice in Settings: whether this server has one, a switch for this device, and a button that makes a clip of a made-up song here and now, shows how long each part took and plays it.
import { api, html, useEffect, useState, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { Button } from '../components.js';
import { loadVoice, setVoice, voice } from '../voice.js';

const CHECK_ICON = { true: 'check', false: 'alert', null: 'info' };
const seconds = (n) => (n == null ? null : `${Number(n).toFixed(1)} s`);

function Timings({ done }) {
  const { took = {}, seconds: length } = done;
  const parts = [];
  if (took.model != null) parts.push(`the model ${seconds(took.model)}`);
  parts.push(`the voice ${seconds(took.voice)}`);
  const speed = length && took.voice != null ? ` (${(took.voice / length).toFixed(2)} of the clip's own length${took.voice > length ? ': slower than speaking, which is fine, since clips are made songs ahead' : ''})` : '';
  return html`<span>${parts.join(', ')}${length ? ` for a clip of ${seconds(length)}` : ''}${speed}</span>`;
}

export function VoiceSettings() {
  const { available, on, every, checks } = useStore(voice);
  const [trying, setTrying] = useState(false);
  const [done, setDone] = useState(null); // what the server said of the try: { ok, text, took, ... } or { ok: false, error }
  useEffect(() => { loadVoice(); }, []);
  async function tryIt() {
    setTrying(true);
    setDone(null);
    try {
      setDone(await api('/voice/try', { method: 'POST' }));
    } catch (error) {
      setDone({ ok: false, error: error.message || 'It did not answer' });
    }
    setTrying(false);
    loadVoice();
  }
  if (available == null) return null;
  if (!available) {
    return html`<p class="note"><${Icon} name="info" size=${14} /><span>This server has no voice yet. [voice] speak_command in config.toml says which program makes it (Piper, for example); the Linux guide shows how.</span></p>`;
  }
  return html`<div>
    <ul class="diag-list" aria-label="What is known about the voice">${checks.map((c) => html`<li class="diag ${c.ok === true ? 'ok' : c.ok === false ? 'bad' : ''}" key=${c.id}>
      <${Icon} name=${CHECK_ICON[c.ok]} size=${15} /><strong>${c.label}</strong><span>${c.detail}${c.fix ? ` — ${c.fix}` : ''}</span></li>`)}</ul>
    <label class="switch"><input type="checkbox" checked=${on} onChange=${(e) => setVoice(e.target.checked)} /><span>Let the DJ speak on this device, before one song in ${every}</span></label>
    <div class="row-actions">
      <${Button} icon="play" disabled=${trying} onClick=${tryIt}>${trying ? 'Making it…' : 'Try it now'}<//>
    </div>
    ${done && (done.ok
      ? html`<div class="voice-try" role="status">
          <p class="test-result ok"><${Icon} name="check" size=${14} /><span>“${done.text}” <small>(${done.used_model ? 'the model’s sentence' : 'the DJ’s own sentence'}: ${done.model})</small></span></p>
          <p class="subtle"><${Timings} done=${done} /></p>
          <audio controls autoplay preload="auto" src=${`/api/voice/try/audio?made=${encodeURIComponent(done.bytes)}-${encodeURIComponent(done.seconds)}-${Date.now()}`} aria-label="The clip that was made"></audio>
        </div>`
      : html`<p class="test-result bad" role="alert"><${Icon} name="alert" size=${14} /><span>${done.error}</span></p>`)}
  </div>`;
}
