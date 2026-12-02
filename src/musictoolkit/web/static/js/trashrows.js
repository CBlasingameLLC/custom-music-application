// What Add music says about the trash of the drive: what is in it, what emptying it does, and what it did. No imports, so that node can run it for the tests
// (tests/test_trashrows.py); `bytes` is the page's own way of saying a size.

const group = (n) => String(Number(n) || 0).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
const plural = (n, one, many = `${one}s`) => `${group(n)} ${Number(n) === 1 ? one : many}`;
const held = (trash, bytes) => `${bytes(trash.bytes)}${trash.partial ? ' or more' : ''} in ${plural(trash.files, 'file')}`;

/** Is there anything in the trash that is worth a line on the page? */
export const worthTelling = (trash) => Boolean(trash && trash.bytes > 0);

export function trashLine(trash, bytes) {
  return `The trash of this drive holds ${held(trash, bytes)}. A zip that was unpacked and moved there keeps taking that room until the trash is emptied.`;
}

/** The question asked before it is emptied: what goes, for good, and what does not. */
export function confirmText(trash, bytes) {
  return {
    title: 'Empty the trash?',
    message: `Everything in the trash of this drive (${held(trash, bytes)}) is deleted for good: it cannot be got back. Your music folders are not touched.`,
    confirm: 'Empty the trash',
  };
}

/** What it did, in a line. */
export function doneLine(result, bytes) {
  if (!result.removed && !result.problems_total) return 'The trash was already empty.';
  const done = `Emptied the trash: ${bytes(result.freed)} given back (${plural(result.removed, 'file')}).`;
  return result.problems_total ? `${done} ${plural(result.problems_total, 'thing')} could not be removed.` : done;
}

/** One thing that could not be removed, and why. */
export const problemLine = (problem) => `${problem.name}: ${problem.error}`;

/** The line of the task list. */
export function taskLine(result, bytes) {
  const left = result.problems_total ? ` · ${plural(result.problems_total, 'thing')} could not be removed` : '';
  return `${bytes(result.freed || 0)} given back${left}`;
}
