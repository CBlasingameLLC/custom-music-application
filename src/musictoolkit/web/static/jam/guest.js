// The guests' page of a Jam. It knows one thing, the code in its own address, and it talks to one place, the same address: what is playing, what is next, a search, an add, a vote.
// Everything that comes from the server (a title, a guest's name) is put on the page as text and never as markup.
//
// The page is drawn in three parts that are drawn separately: the top (what is playing, what is next, your songs), the search (a box that is made once, so that a phone's keyboard is left
// alone while a poll arrives), and a line that says what has just happened.
'use strict';
(() => {
  const code = location.pathname.split('/').filter(Boolean)[1] || '';
  const KEY = `mtk.jam.${code}`;
  const app = document.getElementById('app');

  let session = null; // { token, name }: this phone, in this Jam
  let state = null; // what the server last said
  let results = []; // what the last search found
  let ended = '';
  let pollTimer = 0;
  let searchTimer = 0;
  let query = '';
  let arrived = 0; // when the last state arrived, so that the bar can move between polls
  let shown = ''; // what the top was last drawn from
  let misses = 0; // asks in a row that got no answer at all (this phone is offline, or the Jam is over and its page has gone: the two look the same from here)
  let left = false; // this guest chose to leave (and may join again)

  try {
    session = JSON.parse(localStorage.getItem(KEY) || 'null');
  } catch {
    session = null;
  }
  const forget = () => {
    session = null;
    try {
      localStorage.removeItem(KEY);
    } catch {
      /* nothing to remove */
    }
  };

  function h(tag, attrs, ...kids) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attrs || {})) {
      if (value === false || value == null) continue;
      if (name.startsWith('on')) node.addEventListener(name.slice(2), value);
      else if (name === 'text') node.textContent = value;
      else node.setAttribute(name, value === true ? '' : value);
    }
    for (const kid of kids.flat()) if (kid != null && kid !== false) node.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    return node;
  }

  async function call(path, { method = 'GET', body } = {}) {
    let response;
    try {
      response = await fetch(`/j/${code}${path}`, {
        method,
        cache: 'no-store',
        headers: { ...(body ? { 'Content-Type': 'application/json' } : {}), ...(session ? { 'X-Jam-Token': session.token } : {}) },
        body: body ? JSON.stringify(body) : undefined,
      });
    } catch {
      throw Object.assign(new Error('No answer'), { status: 0, reason: 'offline' });
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw Object.assign(new Error(data.detail || 'Something went wrong'), { status: response.status, reason: data.reason || '' });
    return data;
  }

  // ---------------------------------------------------------------- the three parts

  let top;
  let found;
  let line;
  let box;

  function say(text, kind = '') {
    if (!line) return;
    line.textContent = text;
    line.className = `status ${kind}`;
  }

  const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;
  const label = { pending: 'Waiting for the host', approved: 'In the queue', queued: 'In the queue', playing: 'Playing now', played: 'Played' };

  function drawNow() {
    const now = state.now;
    const votes = state.votes;
    return h('section', { class: 'card now', 'aria-labelledby': 'now-h' },
      h('h2', { id: 'now-h', text: 'Playing now' }),
      now
        ? [h('p', { class: 'title', text: now.title || 'A song' }),
           h('p', { class: 'dim', text: [now.artist, now.album].filter(Boolean).join(' · ') }),
           now.duration ? h('div', { id: 'bar', class: 'progress', role: 'progressbar', 'aria-label': 'Where the song has got to', 'aria-valuemin': '0', 'aria-valuemax': String(Math.round(now.duration)) }, h('span', { id: 'fill' })) : null,
           h('p', { class: 'dim', id: 'time' })]
        : h('p', { class: 'dim', text: 'No song is playing right now.' }),
      !state.host_here && now ? h('p', { class: 'warn', text: 'The music is not answering at the moment. It will catch up.' }) : null,
      now ? h('div', { class: 'vote' },
        h('button', { type: 'button', 'aria-pressed': votes.mine ? 'true' : 'false', onclick: skip, text: votes.mine ? 'You voted to skip' : 'Vote to skip' }),
        h('span', { class: 'dim', text: votes.count ? `${votes.count} of ${votes.needed} needed` : `${votes.needed} of ${state.guests} needed` })) : null);
  }

  function drawTop() {
    document.title = `${state.jam} · Jam`;
    top.replaceChildren(...[
      h('div', { class: 'bar' }, h('h1', { text: state.jam }), h('button', { class: 'link', type: 'button', onclick: leave, text: 'Leave' })),
      h('p', { class: 'dim', text: `You are ${state.you.name}.${state.mode === 'ask' ? ' The host says yes to each song first.' : ''}` }),
      drawNow(),
      state.upcoming.length
        ? h('section', { class: 'card', 'aria-labelledby': 'next-h' }, h('h2', { id: 'next-h', text: 'Up next' }),
            h('ul', {}, state.upcoming.map((u) => h('li', {}, h('span', { class: 'what' }, h('b', { text: u.title }), `${u.artist}${u.by ? ` · added by ${u.by}` : ''}`)))))
        : null,
      state.mine.length || state.declined.length
        ? h('section', { class: 'card', 'aria-labelledby': 'mine-h' }, h('h2', { id: 'mine-h', text: 'Your songs' }),
            h('ul', {}, state.mine.map((m) => h('li', {}, h('span', { class: 'what' }, h('b', { text: m.title }), m.artist), h('span', { class: 'state', text: label[m.status] || m.status })))),
            state.declined.length ? h('p', { class: 'dim', text: `The host passed on: ${state.declined.map((d) => d.title).join(', ')}` }) : null)
        : null,
    ].filter(Boolean)); // (replaceChildren would write a null as the word "null")
    tick();
  }

  /** The bar and the time move between polls, on this phone's own clock. */
  function tick() {
    const now = state && state.now;
    const bar = document.getElementById('bar');
    if (!now || !bar) return;
    const position = Math.min(now.position + (now.playing ? (Date.now() - arrived) / 1000 : 0), now.duration || now.position);
    document.getElementById('fill').style.width = `${Math.min(100, (100 * position) / now.duration).toFixed(1)}%`;
    bar.setAttribute('aria-valuenow', String(Math.round(position)));
    document.getElementById('time').textContent = `${clock(position)} of ${clock(now.duration)} · ${now.playing ? 'Playing' : 'Paused'}`;
  }

  function drawFound() {
    found.replaceChildren(...results.map((r) => h('li', {}, h('span', { class: 'what' }, h('b', { text: r.title }), [r.artist, r.album].filter(Boolean).join(' · ')),
      h('button', { type: 'button', disabled: r.in_queue, 'aria-label': `Add ${r.title}`, onclick: () => add(r), text: r.in_queue ? 'In the queue' : 'Add' }))));
  }

  function buildMain() {
    top = h('div', {});
    found = h('ul', {});
    line = h('p', { class: 'status', role: 'status' });
    box = h('input', { id: 'q', type: 'search', 'aria-label': 'Search songs, artists or albums', placeholder: 'Search songs, artists or albums', autocomplete: 'off' });
    box.addEventListener('input', () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => look(box.value), 300);
    });
    app.replaceChildren(top,
      h('section', { class: 'card', 'aria-labelledby': 'add-h' }, h('h2', { id: 'add-h', text: 'Add a song' }),
        h('form', { role: 'search', onsubmit: (event) => { event.preventDefault(); look(box.value); } }, box),
        h('p', { class: 'dim', id: 'limit' }), found),
      line);
  }

  function drawJoin() {
    const name = h('input', { id: 'name', type: 'text', maxlength: '24', autocomplete: 'nickname', placeholder: 'Your name (so friends see who added what)' });
    line = h('p', { class: 'status', role: 'status' });
    app.replaceChildren(
      h('h1', { text: 'Join the Jam' }),
      h('p', { class: 'dim', text: 'Add songs to the music in this car from your own phone.' }),
      h('form', { class: 'card', onsubmit: (event) => { event.preventDefault(); join(name.value); } },
        h('label', { for: 'name', text: 'Your name' }), name,
        h('p', {}, h('button', { class: 'primary', type: 'submit', text: 'Join' }))),
      line);
    top = null;
    shown = '';
  }

  function drawEnded() {
    clearTimeout(pollTimer);
    app.replaceChildren(h('h1', { text: 'Jam' }), h('p', { class: 'card', role: 'status', text: ended }),
      left ? h('p', {}, h('button', { class: 'primary', type: 'button', text: 'Join again', onclick: () => { ended = ''; left = false; show(); } })) : null);
    top = null;
  }

  function show() {
    if (ended) return drawEnded();
    if (!session) return drawJoin();
    if (!state) { // this phone is in the Jam already (it remembers), and the first answer has not come yet
      line = h('p', { class: 'status', role: 'status' });
      app.replaceChildren(h('h1', { text: 'Jam' }), h('p', { class: 'dim', text: 'Connecting…' }), line);
      top = null;
      return;
    }
    if (!top) buildMain();
    const signature = JSON.stringify({ ...state, now: state.now && { ...state.now, position: 0 } });
    if (signature !== shown) {
      shown = signature;
      drawTop();
      document.getElementById('limit').textContent = `You can have ${state.limit} songs waiting at once.`;
    }
  }

  // ---------------------------------------------------------------- talking to the Jam

  function failed(error) {
    if (error.reason === 'offline') {
      misses += 1;
      return say(misses < 3 ? 'Trying to reach the Jam…' : "Can't reach the Jam. If the host has ended it, you can close this page. Still trying…", 'bad');
    }
    if (error.reason === 'ended') ended = 'This Jam has ended. Thanks for listening!';
    else if (error.reason === 'removed') ended = 'You were taken out of this Jam.';
    else if (error.reason === 'unknown') ended = 'That code is not right, or the Jam has ended.';
    else if (error.reason === 'unknown_guest') {
      forget();
      return show();
    } else {
      return say(error.status === 429 ? 'Slow down for a moment…' : error.message, 'bad');
    }
    show();
  }

  async function poll() {
    clearTimeout(pollTimer);
    if (!session || ended) return;
    try {
      state = await call('/state');
      arrived = Date.now();
      show();
      if (misses) {
        misses = 0;
        say('');
      }
    } catch (error) {
      failed(error);
    }
    pollTimer = setTimeout(poll, document.hidden ? 12000 : misses ? 6000 : 3000);
  }

  async function join(name) {
    try {
      const joined = await call('/join', { method: 'POST', body: { name } });
      session = { token: joined.token, name: joined.name };
      try {
        localStorage.setItem(KEY, JSON.stringify(session));
      } catch {
        /* a phone that does not keep things: this visit still works */
      }
      await poll();
    } catch (error) {
      failed(error);
    }
  }

  async function look(text) {
    query = text;
    if (text.trim().length < 2) {
      results = [];
      drawFound();
      return say('');
    }
    try {
      const answer = await call(`/search?q=${encodeURIComponent(text)}`);
      if (text !== query) return;
      results = answer.results;
      drawFound();
      say(results.length ? '' : 'Nothing found. Try another word.');
    } catch (error) {
      failed(error);
    }
  }

  async function add(song) {
    try {
      const done = await call('/add', { method: 'POST', body: { track_id: song.id } });
      song.in_queue = true;
      drawFound();
      say(done.status === 'pending' ? `“${song.title}” is waiting for the host to say yes.` : `Added “${song.title}”.`, 'ok');
      await poll();
    } catch (error) {
      if (error.reason === 'limit' || error.reason === 'duplicate') say(error.message, 'bad');
      else failed(error);
    }
  }

  async function skip() {
    try {
      const votes = await call('/skip', { method: 'POST' });
      say(votes.count >= votes.needed ? 'Skipping…' : `Your vote is in: ${votes.count} of ${votes.needed} needed.`, 'ok');
      await poll();
    } catch (error) {
      failed(error);
    }
  }

  async function leave() {
    try {
      await call('/leave', { method: 'POST' });
    } catch {
      /* leaving a Jam that has gone is still leaving it */
    }
    forget();
    state = null;
    left = true;
    ended = 'You left the Jam.';
    show();
  }

  document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
  setInterval(() => { if (state && session && !ended && !document.hidden) tick(); }, 1000);
  show();
  poll();
})();
