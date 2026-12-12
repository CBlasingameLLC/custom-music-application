// Mixes: ready-made queues from your library and your listening. They are drawn fresh each day and kept for the day,
// so a card keeps its cover and opening it twice gives the same songs.
import { api, fmt, html, useAsync, useCallback, useStore, viewerOffset } from '../lib.js';
import { Icon } from '../icons.js';
import { Button, Cover, Empty, PageHeader, Spinner } from '../components.js';
import { promptText } from '../dialogs.js';
import { playQueue } from '../player.js';
import { go, href, library, loadPlaylists, notifyError, toast } from '../state.js';
import { staticFetch, TrackTable } from '../tracks.js';
import { improveLine, whyLine } from '../mixrows.js';

/** Queue a mix from its card. One with an order of its own (what you keep coming back to, what is new) is played in it. One that is only the day's draw has no order that means anything,
 *  and is played shuffled, so that it does not open with the same song all day. */
export async function playMix(id) {
  try {
    const mix = await api(`/mixes/${id}`, { params: { tz: viewerOffset() } });
    await playQueue(mix.tracks, null, { shuffle: !mix.ordered, source: `Mix: ${mix.title}` });
  } catch (error) {
    notifyError(error);
  }
}

export function MixCard({ mix, onPlay }) {
  return html`<a class="card mix-card" href=${href(`/mix/${mix.id}`)} title=${mix.subtitle}>
    <div class="card-art">
      <${Cover} trackId=${mix.cover_track_id} name=${mix.title} size=200 />
      <span class="mix-badge">Mix</span>
      <button class="card-play" aria-label="Play ${mix.title}" onClick=${(e) => { e.preventDefault(); e.stopPropagation(); onPlay(mix); }}>
        <${Icon} name="play" size=${22} />
      </button>
    </div>
    <div class="card-title">${mix.title}</div>
    <div class="card-sub">${fmt.plural(mix.count, 'song')} · ${mix.subtitle}</div>
  </a>`;
}

export function MixesView() {
  const rev = useStore(library, (s) => s.rev);
  const { data, error } = useAsync(() => api('/mixes', { params: { tz: viewerOffset() } }), [rev]);
  const { data: better } = useAsync(() => api('/tools/mixes/info').catch(() => null), [rev]); // (what MusicBrainz could be asked, so that more songs are in a mix of their kind)
  const more = data?.more || [];
  const improve = improveLine(better);
  return html`
    <${PageHeader} title="Made for you" subtitle="Mixes drawn from your library and your listening. They change every day." />
    ${error ? html`<${Empty} icon="alert" title="The mixes could not be made">${error.message}<//>`
      : !data ? html`<${Spinner} />`
      : data.items.length === 0 // (the other mixes are of kinds and decades of which the shelf shows some: with none on the shelf there are none to show)
        ? html`<${Empty} icon="sparkles" title="No mixes yet">
            <p>Mixes appear once there is enough to draw from: a library of a few dozen songs, and some listening. Songs you play here are logged, and your Spotify history can be imported.</p>
            <${Button} icon="upload" onClick=${() => go('/history/import')}>Import Spotify history<//>
          <//>`
        : html`<div class="grid">${data.items.map((m) => html`<${MixCard} key=${m.id} mix=${m} onPlay=${() => playMix(m.id)} />`)}</div>
            ${data.this_is?.length > 0 && html`<h2 class="section-title">This Is</h2>
              <p class="subtle">The songs you care for most of each of the artists you play most, each song once: the ones you starred first, then the most played.</p>
              <div class="grid">${data.this_is.map((m) => html`<${MixCard} key=${m.id} mix=${m} onPlay=${() => playMix(m.id)} />`)}</div>`}
            ${more.length > 0 && html`<h2 class="section-title">More mixes</h2>
              <p class="subtle">Each kind of music and each decade in your library has a mix, and a few of them are on the shelf each day. The rest are here, and each holds only songs that are known to be of it.</p>
              <div class="grid">${more.map((m) => html`<${MixCard} key=${m.id} mix=${m} onPlay=${() => playMix(m.id)} />`)}</div>`}
            ${improve && html`<p class="hint-card"><${Icon} name="sparkles" size=${14} /><span>${improve} <a href=${href('/tools/mixes')}>Open Better mixes</a></span></p>`}`}`;
}

export function MixView({ id }) {
  const rev = useStore(library, (s) => s.rev);
  const { data: mix, error } = useAsync(() => api(`/mixes/${id}`, { params: { tz: viewerOffset() } }), [id, rev]);
  const fetchPage = useCallback(staticFetch(mix?.tracks || []), [mix]);
  if (error) return html`<${Empty} icon="sparkles" title="That mix is empty today" level=${1}>
    <p>${error.message}</p><a class="btn" href=${href('/mixes')}>See the other mixes</a><//>`;
  if (!mix) return html`<${Spinner} />`;

  const seconds = mix.tracks.reduce((sum, t) => sum + (t.duration || 0), 0);
  const play = (index, shuffle = false) => playQueue(mix.tracks, index, { shuffle, source: `Mix: ${mix.title}` }); // (the page shows the list: Play plays it as it shows, and `null` is no song in particular)

  async function saveAsPlaylist() {
    const name = await promptText({ title: 'Save as playlist', label: 'Name', value: mix.title, confirm: 'Save' });
    if (!name) return;
    try {
      const playlist = await api('/playlists', { method: 'POST', body: { name } });
      await api(`/playlists/${playlist.id}/tracks`, { method: 'POST', body: { ids: mix.tracks.map((t) => t.id) } });
      await loadPlaylists();
      toast(`Saved "${name}" with ${fmt.plural(mix.tracks.length, 'song')}`, 'success');
      go(`/playlist/${playlist.id}`);
    } catch (error) {
      notifyError(error);
    }
  }

  return html`
    <div class="hero">
      <${Cover} trackId=${mix.tracks[0]?.id} name=${mix.title} size=232 class="hero-art" />
      <div class="hero-text">
        <span class="eyebrow">Mix · new every day</span>
        <h1>${mix.title}</h1>
        <p>${mix.subtitle}</p>
        <p class="subtle">${fmt.plural(mix.tracks.length, 'song')}, ${fmt.duration(seconds)}</p>
        ${whyLine(mix) && html`<p class="subtle mix-why">${whyLine(mix)}</p>`}
        <div class="hero-actions">
          <${Button} kind="primary" icon="play" onClick=${() => play(null)}>Play<//>
          <${Button} icon="shuffle" onClick=${() => play(null, true)}>Shuffle<//>
          <${Button} icon="plus" onClick=${saveAsPlaylist}>Save as playlist<//>
        </div>
      </div>
    </div>
    <${TrackTable} fetchPage=${fetchPage} resetKey=${`mix:${id}:${mix.tracks.length}:${rev}`}
      columns=${['num', 'title', 'artist', 'album', 'year', 'rating', 'time', 'heart', 'more']} onPlay=${(index) => play(index)} />`;
}
