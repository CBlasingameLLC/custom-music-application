// Year in review: one calendar year of listening as a few big facts, the year's top songs to play or keep as a
// playlist, and a way through to the full Stats for that year. Everything comes from the play history.
import { api, fmt, html, useAsync, useState, viewerOffset } from '../lib.js';
import { Icon } from '../icons.js';
import { Button, Empty, Spinner } from '../components.js';
import { playQueue } from '../player.js';
import { enc, go, href, loadPlaylists, notifyError, toast } from '../state.js';
import { listened, playTrack } from './stats.js';

const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']; // Monday first, as the figures count them
const DECEMBER = 11;
const JANUARY = 0;

const inUtc = (date, options) => date.toLocaleDateString(undefined, { ...options, timeZone: 'UTC' });
const monthName = (key) => { const [y, m] = key.split('-').map(Number); return inUtc(new Date(Date.UTC(y, m - 1, 1)), { month: 'long' }); };
const hourText = (hour) => new Date(Date.UTC(2000, 0, 1, hour)).toLocaleTimeString(undefined, { hour: 'numeric', timeZone: 'UTC' });
const dayText = (iso) => { const [y, m, d] = iso.split('-').map(Number); return inUtc(new Date(Date.UTC(y, m - 1, d)), { month: 'long', day: 'numeric' }); };

/** Which year Home offers a review of: this year from December on, last year through January, else none.
 *  Only a year that has plays is offered. */
export function reviewYearFor(now, years) {
  const month = now.getMonth();
  const year = month === DECEMBER ? now.getFullYear() : month === JANUARY ? now.getFullYear() - 1 : null;
  return year !== null && years.some((y) => y.year === year && y.plays > 0) ? year : null;
}

/** "12% more than 2024" / "8% less than 2024" / "the same as 2024", or nothing to compare. */
export function changeText(change, year) {
  if (!change) return '';
  if (change.percent === 0) return `about the same as ${year - 1}`;
  return `${Math.abs(change.percent).toLocaleString()}% ${change.percent > 0 ? 'more' : 'less'} than ${year - 1}`;
}

/** The years either side of this one that have plays, for the arrows. */
export function neighbours(years, year) {
  const known = years.map((y) => y.year).sort((a, b) => a - b);
  return { previous: known.filter((y) => y < year).pop() ?? null, next: known.find((y) => y > year) ?? null };
}

async function playIds(ids, source) {
  try {
    const { items } = await api('/tracks/by-ids', { method: 'POST', body: { ids } });
    if (!items.length) return toast('None of these songs is in your library any more');
    await playQueue(items, null, { source });
  } catch (error) {
    notifyError(error);
  }
}

// ------------------------------------------------------------ Home

/** The Home card in December and January. Asks only for the list of years, which is cheap. */
export function ReviewCard() {
  const now = new Date();
  const season = now.getMonth() === DECEMBER || now.getMonth() === JANUARY;
  const { data } = useAsync(() => (season ? api('/stats/years', { params: { tz: viewerOffset() } }).catch(() => ({ items: [] })) : null), [season]);
  const year = data ? reviewYearFor(now, data.items) : null;
  if (year === null) return null;
  return html`<a class="review-card" href=${href(`/review/${year}`)}>
    <span class="review-card-year" aria-hidden="true">${year}</span>
    <span class="review-card-text"><strong>Your ${year} in review</strong>
      <span class="subtle">${now.getFullYear() === year ? 'The year so far: ' : ''}your artists, songs and listening habits</span></span>
    <${Icon} name="chevron-right" size=${18} />
  </a>`;
}

// ------------------------------------------------------------ the page

export function ReviewView({ year }) {
  const wanted = Number(year);
  const offset = viewerOffset();
  const { data, error } = useAsync(() => api('/stats/review', { params: { year: wanted, tz: offset } }), [wanted]);
  const { data: years } = useAsync(() => api('/stats/years', { params: { tz: offset } }).catch(() => ({ items: [] })), []);
  const around = neighbours(years?.items || [], wanted);

  const nav = html`<nav class="review-nav" aria-label="Other years">
    ${around.previous !== null ? html`<a class="btn" href=${href(`/review/${around.previous}`)}><${Icon} name="chevron-left" size=${16} /> ${around.previous}</a>` : html`<span />`}
    ${around.next !== null ? html`<a class="btn" href=${href(`/review/${around.next}`)}>${around.next} <${Icon} name="chevron-right" size=${16} /></a>` : html`<span />`}
  </nav>`;

  if (error) {
    const none = error.status === 404;
    return html`<${Empty} icon="chart" title=${none ? `No plays in ${wanted}` : 'The review could not be worked out'} level=${1}>
      <p>${none ? 'A year in review needs a year with music in it.' : error.message}</p>
      <a class="btn" href=${href('/stats')}>Open Stats</a>
    <//>${nav}`;
  }
  if (!data) return html`<${Spinner} />`;
  return html`<article class="review" aria-labelledby="review-title">${nav}<${Review} data=${data} /></article>`;
}

function Fact({ label, value, note }) {
  return html`<div class="review-fact"><dt>${label}</dt><dd>${value}</dd>${note && html`<dd class="note subtle">${note}</dd>`}</div>`;
}

function Review({ data }) {
  const { year, totals } = data;
  const time = listened(totals.minutes);
  const change = changeText(data.change, year);
  const [saving, setSaving] = useState(false);
  const ids = data.playlist.track_ids;

  async function savePlaylist() {
    setSaving(true);
    try {
      const playlist = await api('/playlists', { method: 'POST', body: { name: data.playlist.name, track_ids: ids } });
      await loadPlaylists();
      toast(`Saved "${data.playlist.name}" with ${fmt.plural(ids.length, 'song')}`, 'success');
      go(`/playlist/${playlist.id}`);
    } catch (error) {
      notifyError(error);
    } finally {
      setSaving(false);
    }
  }

  const facts = [
    data.top_genre && ['Top genre', data.top_genre.genre, fmt.plural(data.top_genre.plays, 'play')],
    data.busiest_month && ['Biggest month', monthName(data.busiest_month.month), fmt.plural(data.busiest_month.plays, 'play')],
    ['Favourite day', WEEKDAYS[data.busiest_weekday]],
    ['Favourite hour', hourText(data.favourite_hour)],
    data.streak.days > 1 && ['Longest streak', fmt.plural(data.streak.days, 'day'), `${dayText(data.streak.from)} to ${dayText(data.streak.to)}`],
    data.discoveries.count > 0 && ['New artists', fmt.number(data.discoveries.count), 'not played before'],
  ].filter(Boolean);

  return html`
    <section class="review-slide review-hero">
      <p class="eyebrow">${data.in_progress ? 'Your year so far' : 'Your year in music'}</p>
      <h1 id="review-title">${year}</h1>
      <p class="big-figure"><span class="big">${time.value}</span> <span class="big-unit">${time.unit} of music</span></p>
      <p class="subtle">${fmt.plural(totals.plays, 'play')} of ${fmt.plural(totals.tracks, 'song')} by ${fmt.plural(totals.artists, 'artist')}, on ${fmt.plural(totals.active_days, 'day')}</p>
      ${change && html`<p class="review-change ${data.change.percent >= 0 ? 'up' : 'down'}">${change}</p>`}
    </section>

    ${data.top_artist && html`<section class="review-slide" aria-label="Your top artist">
      <p class="eyebrow">Your top artist</p>
      <h2 class="review-name"><a href=${href(`/search/${enc(data.top_artist.name)}`)}>${data.top_artist.name}</a></h2>
      <p class="subtle">${fmt.plural(data.top_artist.plays, 'play')}, ${data.top_artist.share}% of everything you played</p>
      ${data.top_artists.length > 1 && html`<ol class="review-list" aria-label="Top artists">${data.top_artists.map((a) => html`<li key=${a.name}>
        <a href=${href(`/search/${enc(a.name)}`)}>${a.name}</a><span class="subtle">${fmt.plural(a.plays, 'play')}</span></li>`)}</ol>`}
    </section>`}

    ${data.top_tracks.length > 0 && html`<section class="review-slide" aria-label="Your top songs">
      <p class="eyebrow">Your top songs</p>
      <h2 class="review-name">${data.top_tracks[0].title}</h2>
      <ol class="review-list" aria-label="Top songs">${data.top_tracks.map((t, i) => html`<li key=${`${i}-${t.title}`}>
        ${t.track_id ? html`<button type="button" class="rk-play" onClick=${() => playTrack(t.track_id)} title=${`Play ${t.title}`}>${t.title}</button>` : html`<span>${t.title}</span>`}
        <span class="subtle">${t.artist ? `${t.artist} · ` : ''}${fmt.plural(t.plays, 'play')}</span></li>`)}</ol>
      <div class="hero-actions">
        <${Button} kind="primary" icon="play" disabled=${!ids.length} onClick=${() => playIds(ids, `Your Top Songs ${year}`)}>Play your top songs<//>
        <${Button} icon="plus" disabled=${!ids.length || saving} onClick=${savePlaylist}>Save as playlist<//>
      </div>
      <p class="subtle review-note">${ids.length
        ? `"${data.playlist.name}": the ${fmt.plural(ids.length, 'most played song')} of ${year} that are in your library.`
        : `None of ${year}'s most played songs is in your library, so there is no playlist to make.`}</p>
    </section>`}

    ${facts.length > 0 && html`<section class="review-slide" aria-label="How you listened">
      <p class="eyebrow">How you listened</p>
      <dl class="review-facts">${facts.map(([label, value, note]) => html`<${Fact} key=${label} label=${label} value=${value} note=${note} />`)}</dl>
      ${data.discoveries.items.length > 0 && html`<p class="subtle review-note">New to you: ${data.discoveries.items.map((a) => a.name).join(', ')}${data.discoveries.count > data.discoveries.items.length ? ' and more' : ''}.</p>`}
    </section>`}

    ${data.first_song && html`<section class="review-slide" aria-label="Where it started">
      <p class="eyebrow">Where it started</p>
      <h2 class="review-name">${data.first_song.title}</h2>
      <p class="subtle">${data.first_song.artist ? `${data.first_song.artist}, ` : ''}the first song you played in ${year}, on ${fmt.date(new Date(data.first_song.played_at * 1000).toISOString())}</p>
      ${data.first_song.track_id && html`<${Button} icon="play" onClick=${() => playTrack(data.first_song.track_id)}>Play it again<//>`}
    </section>`}

    <p class="review-more"><a class="btn" href=${href(`/stats?range=year:${year}`)}><${Icon} name="chart" size=${16} /> Every figure for ${year}</a></p>`;
}
