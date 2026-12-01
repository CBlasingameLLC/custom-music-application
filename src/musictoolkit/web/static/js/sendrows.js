// What the page says while a file is on its way to the server (Import Spotify history). No imports, so that its tests run under node.

/** `bytes` turns a number of bytes into words (fmt.bytes). A file that has been sent whole is being looked at by the server: that is said instead of 100%. */
export function sendingLine(name, done, total, bytes) {
  if (!(total > 0) || done >= total) return `Checking ${name}…`;
  const share = Math.max(0, Math.floor((done / total) * 100)); // (under 100: a file that has all been sent is not told this way)
  return `Sending ${name}: ${share}% (${bytes(done)} of ${bytes(total)})`;
}

/** How full the bar is, 0 to 100. */
export function sendingShare(done, total) {
  return total > 0 ? Math.max(0, Math.min(100, (done / total) * 100)) : 0;
}
