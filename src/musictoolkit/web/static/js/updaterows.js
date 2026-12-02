// What Settings, Update says: the card made from what the app knows (GET /api/system/update) and what this page has done since it was opened. All of the
// words are here, so that each can be tested under node. No imports.
//
// `info` is the answer of the server (see musictoolkit/updates.py, `Updates.view`); all its times are the server's own (`info.now` is its clock, so that a clock that is
// wrong on the phone changes nothing). `page` is what this page knows: `asked` (the server's time when its request was accepted, or null), `restarting` (the last time
// it asked for the card, the server did not answer while an update was going on), `saw` (it has seen an update going on).

export const FRESH_FOR = 6 * 3600; // seconds that how an update ended is still said on the card
export const WAITING_FOR = 30; // seconds a request may wait before the card says that the updater has not started
export const STARTING_FOR = 20; // seconds the updater has to say something after it has taken a request

/** How long ago, in words: "just now", "5 min ago", "2 h ago", "3 days ago". */
export function ago(seconds) {
  if (seconds < 90) return 'just now';
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  const days = Math.floor(seconds / 86400);
  return `${days} ${days === 1 ? 'day' : 'days'} ago`;
}

/** The commands that put the updater on a server, once: the same as in the Linux guide (a test sees to that), for the version this server is. */
export function setupCommands(version) {
  return `cd ~/custom-music-application 2>/dev/null || { cd ~ && git clone https://github.com/CBlasingameLLC/custom-music-application.git && cd custom-music-application; }
git fetch --tags && git checkout v${version}
sudo install -m 0755 packaging/linux/musictoolkit-update /usr/local/sbin/musictoolkit-update
sudo install -m 0644 packaging/linux/musictoolkit-update.service packaging/linux/musictoolkit-update.path /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now musictoolkit-update.path`;
}

const LOOK = 'On the server, `journalctl -u musictoolkit-update` says what it did (Linux guide, When something is wrong).';

/**
 * The card: `blocks` (what is said, each with a tone: ok, bad, busy or info, a headline and some lines), the bar, and which buttons there are. `active`: an update is
 * going on or about to, so the page should ask again every few seconds. `reload`: an update that this page waited for has worked, so the page it has is the old one.
 */
export function updateCard(info, page = {}) {
  const card = { show: false, blocks: [], progress: null, active: false, button: null, check: false, withdraw: false, setup: null, link: null, reload: false };
  if (!info || !info.supported) return card;
  card.show = true;
  const { report, now } = info;
  const latest = info.latest ? info.latest.version : null;
  const block = (tone, headline, lines = []) => card.blocks.push({ tone, headline, lines: lines.filter(Boolean) });

  if (!info.installed) {
    block('info', 'This server cannot update itself yet.', [
      info.newer ? `Version ${latest} is out (this server has ${info.version}).` : null,
      'It needs a small program, installed once with the commands below (they are also in the Linux guide, Update from the app). After that, the Update button does the whole update, and puts the old version back if the new one does not work.',
    ]);
    card.setup = setupCommands(info.version);
    card.check = true;
    card.active = Boolean(info.looking && !info.latest);  // (the line about a version that is out comes when the look is done)
    return card;
  }

  if (info.pending != null) {
    const waited = now - info.pending;
    block('busy', `Asked the server to update${latest ? ` to ${latest}` : ''}. Waiting for the updater to start…`, [
      waited >= WAITING_FOR ? 'The updater has not started. The system starts it when the request appears, so it may not be set up: on the server, `systemctl status musictoolkit-update.path` says (Linux guide, When something is wrong).' : null,
    ]);
    card.active = true;
    card.withdraw = waited >= WAITING_FOR;
    return card;
  }

  if (report && report.state === 'running') {
    const to = report.to ? ` to ${report.to}` : '';
    if (page.restarting) {
      block('busy', `Updating${to}: the server is restarting`, ['This page asks again every few seconds, and shows how it ended as soon as the server answers.', 'Do not switch the computer off.']);
    } else {
      block('busy', `Updating${to}${report.step_number ? `: step ${report.step_number} of ${report.steps || 8}` : ''}`, [report.step, 'The music stops for about a minute. Do not switch the computer off.']);
    }
    if (report.step_number && report.steps) card.progress = { done: report.step_number - 0.5, total: report.steps };
    card.active = true;
    return card;
  }

  if (report && report.state === 'silent') {
    block('bad', 'The updater has said nothing for a long time.', [
      `The last thing it said: ${report.step || 'nothing'}.`,
      `It may have been stopped, or the computer was switched off in the middle of an update. ${LOOK}`,
    ]);
    card.check = true;
    return card;
  }

  if (page.asked != null && (!report || (report.started ?? 0) < page.asked)) {
    if (now - page.asked < STARTING_FOR) {
      block('busy', `Asked the server to update${latest ? ` to ${latest}` : ''}. The updater is starting…`);
      card.active = true;
      return card;
    }
    block('bad', 'The updater took the request and has not said anything.', [LOOK]);
  } else if (report && report.state !== 'running') {
    const finished = report.finished ?? report.updated ?? null;
    const mine = page.asked != null && (report.started ?? 0) >= page.asked;
    if (mine || (finished != null && now - finished < FRESH_FOR) || (report.state === 'unknown' && page.asked != null)) {
      if (report.state === 'done' && report.to === info.version) {
        block('ok', `Updated from ${report.from || 'the version before'} to ${report.to}${finished != null ? ` (${ago(now - finished)})` : ''}.`, report.notes);
        card.reload = Boolean(page.saw || page.asked != null);
      } else if (report.state === 'refused') {
        block('bad', 'The update did not happen.', [report.message, ...report.detail]);
      } else if (report.state === 'rolled-back') {
        block('bad', 'The update did not work, and the old version was put back.', [report.message, ...report.detail, ...report.notes]);
      } else if (report.state === 'broken') {
        block('bad', 'The update failed, and the server may not be running.', [report.message, ...report.detail]);
      } else if (report.state === 'unknown') {
        block('info', "The updater's last report could not be read.", [report.message]);
      }
    }
  }

  card.check = true;
  if (info.looking && !info.latest) {
    block('busy', 'Looking for a new version…');
    card.active = true;
  } else if (info.problem && !info.latest) {
    block('info', 'Could not look for a new version.', [info.problem]);
  } else if (info.latest && info.newer) {
    const released = info.latest.published ? Date.parse(info.latest.published) / 1000 : null;
    block('info', `Version ${latest} is available (this server has ${info.version}).`, [
      released && now >= released ? `Released ${ago(now - released)}.` : null,
      'The music stops for about a minute while it updates. The database is copied first, and the old version is put back if the new one does not start.',
      info.problem ? `The last look for a new version did not work: ${info.problem}` : null,
    ]);
    card.button = { version: latest, label: `Update to ${latest}`, disabled: info.busy || null };
    card.link = info.latest.url;
  } else if (info.latest) {
    block('ok', `This server has the latest version (${info.version}).${info.looked ? ` Looked ${ago(now - info.looked)}.` : ''}`, [info.problem ? `The last look for a new version did not work: ${info.problem}` : null]);
  } else {
    block('info', 'Not looked for a new version yet.');
  }
  return card;
}
