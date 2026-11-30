// What Settings, Diagnostics says of the computer the server runs on: the report's `host`, `storage` and `tailscale` as rows ({ ok: true | false | null, label, detail }; null is
// "just so you know"). What a person would otherwise ask a terminal for: uptime, free, vcgencmd get_throttled, df, tailscale status.
// No imports, so that its tests can run it under node. `fmt` is the page's own (bytes, plural).

const HOT = 80; // a Raspberry Pi slows itself down from about here
const WARM = 70;

/** How long a computer has been up, in words: "25 min", "5 h 12 min", "1 day 3 h", "12 days 4 h". */
export function upFor(seconds) {
  if (seconds < 60) return `${Math.floor(seconds)} s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ${Math.floor((seconds % 3600) / 60)} min`;
  const days = Math.floor(seconds / 86400);
  return `${days} ${days === 1 ? 'day' : 'days'} ${Math.floor((seconds % 86400) / 3600)} h`;
}

/** The computer: what it is, how long it has been up, how busy it is, how much memory it uses, how warm it is, whether a Raspberry Pi gets the power it needs. */
export function computerRows(host, fmt) {
  const rows = [];
  const what = [host.model, host.os, host.uptime != null ? `up ${upFor(host.uptime)}` : null, host.cpus ? fmt.plural(host.cpus, 'core') : null].filter(Boolean);
  if (what.length) rows.push({ ok: null, label: 'This computer', detail: what.join(' · ') });

  const { load, memory } = host;
  if (load || memory) {
    const busy = load && host.cpus ? load[0] > host.cpus * 2 : false;
    const short = memory ? memory.available / memory.total < 0.1 : false;
    const parts = [];
    if (load) parts.push(`load ${load.map((n) => n.toFixed(2)).join(' ')}${host.cpus ? ` on ${fmt.plural(host.cpus, 'core')}` : ''}${busy ? ' (more than it can do at once)' : ''}`);
    if (memory) {
      parts.push(`memory ${fmt.bytes(memory.total - memory.available)} in use of ${fmt.bytes(memory.total)}${short ? ' (almost all of it)' : ''}`);
      if (memory.swap_total > 0) parts.push(`swap ${fmt.bytes(memory.swap_total - memory.swap_free)} in use of ${fmt.bytes(memory.swap_total)}`);
    }
    rows.push({ ok: !busy && !short, label: 'Load and memory', detail: parts.join(' · ') });
  }

  if (host.temperature != null) {
    const t = host.temperature;
    rows.push({
      ok: t >= HOT ? false : t >= WARM ? null : true,
      label: 'Temperature',
      detail: `${t.toFixed(1)} °C${t >= HOT ? '. A Raspberry Pi slows itself down from about 80 °C: give it air, a heat sink or a fan' : t >= WARM ? ' (warm)' : ''}`,
    });
  }

  const power = host.power;
  if (power) {
    const weak = (words) => words.includes('under-voltage');
    if (power.unavailable) {
      rows.push({ ok: null, label: 'Power supply', detail: `could not be asked: ${power.unavailable}${power.video ? '. The account the server runs as has to be in the group “video” (see the Linux guide)' : ''}` });
    } else if (power.now.length) {
      rows.push({ ok: false, label: 'Power supply', detail: `right now: ${power.now.join(', ')}${weak(power.now) ? '. The Pi is not getting enough power: use the official power supply and a short cable' : ''}` });
    } else if (power.since_boot.length) {
      rows.push({
        ok: weak(power.since_boot) ? false : null,
        label: 'Power supply',
        detail: `fine now, but since it started: ${power.since_boot.join(', ')}${weak(power.since_boot) ? '. A weak power supply can make a drive disconnect' : ''}`,
      });
    } else {
      rows.push({ ok: true, label: 'Power supply', detail: 'no under-voltage and no throttling since the Pi started' });
    }
  }
  return rows;
}

/** The drive of each library folder: its file system, whether it has fallen back to read-only, how full it is, and what its trash holds (it takes room until it is emptied). */
export function driveRows(storage, fmt) {
  const rows = [];
  for (const d of storage) {
    if (!d.available || !d.mount) continue;
    const full = d.total ? d.free / d.total < 0.05 : false;
    const parts = [`${d.mount} · ${d.fs} on ${d.device}`];
    if (d.read_only) parts.push('mounted read-only: nothing can be written to it. A drive that hits an error is put back that way: look at its cable and power, then restart the server');
    if (full) parts.push('almost full');
    if (d.trash && d.trash.bytes > 0) parts.push(`the trash holds ${fmt.bytes(d.trash.bytes)}${d.trash.partial ? ' or more' : ''} in ${fmt.plural(d.trash.files, 'file')}, and it takes that room until it is emptied`);
    rows.push({ ok: !d.read_only && !full, label: 'Drive of a music folder', detail: parts.join(' · ') });
  }
  return rows;
}

/** Tailscale: whether it runs and is online, how many of the other devices are, and what it warns of. */
export function tailscaleRows(t) {
  if (t.error) return [{ ok: false, label: 'Tailscale', detail: `${t.error}${t.fix ? `. ${t.fix}` : ''}` }];
  const running = t.state === 'Running' && t.online;
  const parts = [t.state || 'no state', t.online ? 'online' : 'offline', `${t.peers_online} of ${t.peers} other ${t.peers === 1 ? 'device' : 'devices'} online`];
  if (t.health_total) parts.push(`${t.health_total} ${t.health_total === 1 ? 'warning' : 'warnings'}: ${t.health.join('; ')}${t.health_total > t.health.length ? '; …' : ''}`);
  if (t.version) parts.push(`version ${t.version}`);
  return [{ ok: running ? (t.health_total ? null : true) : false, label: 'Tailscale', detail: parts.join(' · ') }];
}
