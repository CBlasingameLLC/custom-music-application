'use strict';

// The mini player's window: a small window of its own that can be made any size from a line to a card, and kept on top of the others (the page is /static/mini.html; what it shows and what it asks
// crosses between the two pages inside the browser engine, see src/musictoolkit/web/static/js/minirows.js: nothing of that passes through here). What is decided here is what needs no screen: how big
// it is, where it opens, what is remembered of it, and what opening, closing and keeping it on top do. The window and the file are given by the caller, so that all of it is tested without either
// (test/mini-window.test.js).

const { createSaver, fitToDisplays, loadState, saveState } = require('./window-state.js');

const MIN_SIZE = { width: 240, height: 72 }; // (the numbers of SIZE in src/musictoolkit/web/static/js/minirows.js: this side cannot read that file)
const START_SIZE = { width: 360, height: 132 };
const MARGIN = 24; // from the edges of the display it first opens on
const PATH = '/static/mini.html';

const isArea = (area) => Boolean(area) && [area.x, area.y, area.width, area.height].every((n) => typeof n === 'number' && Number.isFinite(n)) && area.width > 0 && area.height > 0;

/**
 * Where and how big the window opens. What was remembered is used while it is still on a display (see `fitToDisplays`); the first time (or when the display it was on is gone) it opens in the bottom
 * right corner of `home`, the usable area of the display the main window is on.
 */
function startBounds(state, workAreas, home) {
  const fitted = fitToDisplays(state, workAreas, START_SIZE, MIN_SIZE);
  if (typeof fitted.x === 'number') return fitted;
  const area = isArea(home) ? home : (Array.isArray(workAreas) ? workAreas.find(isArea) : undefined);
  if (!area) return fitted;
  const width = Math.min(fitted.width, area.width);
  const height = Math.min(fitted.height, area.height);
  return { x: area.x + area.width - width - MARGIN, y: area.y + area.height - height - MARGIN, width, height };
}

/**
 * The mini player's window. `create(options)` makes the window (options: the bounds, the least size, whether it is kept on top) and gives it back, with its page loading; `stateFile` is where its place,
 * size and whether it is kept on top are remembered (a path, or a function that gives it); `workAreas()` the usable areas of the displays now and `home()` that of the display the main window is on; `onChange(open)` is told when it opens
 * and when it is gone.
 */
function createMini({ create, stateFile, workAreas, home, onChange = () => {}, load = loadState, save = saveState, makeSaver = createSaver }) {
  let win = null;
  let saver = null;
  let kept = null; // what is remembered, read the first time it is needed
  const fileOf = () => (typeof stateFile === 'function' ? stateFile() : stateFile); // (the folder it lives in is known only once the app is running)
  const remembered = () => {
    if (kept === null) kept = load(fileOf());
    return kept;
  };
  const alive = () => win !== null && !win.isDestroyed();
  // Kept on top unless that was turned off: a mini player that goes behind the window it is beside is of little use.
  const pinned = () => remembered().pinned !== false;

  function open() {
    if (alive()) {
      if (win.isMinimized()) win.restore();
      win.show();
      win.focus();
      return true;
    }
    const made = create({ ...startBounds(remembered(), workAreas(), home()), minWidth: MIN_SIZE.width, minHeight: MIN_SIZE.height, alwaysOnTop: pinned() });
    const mine = makeSaver({
      file: fileOf(),
      read: () => {
        if (made.isDestroyed()) return null;
        kept = { ...remembered(), ...made.getBounds(), pinned: pinned() }; // (what is remembered is what was last saved: a choice made when the window is gone is saved with it)
        return { ...kept };
      },
    });
    win = made;
    saver = mine;
    made.on('resize', () => mine.schedule());
    made.on('move', () => mine.schedule());
    made.on('close', () => mine.flush());
    made.on('closed', () => {
      if (win === made) {
        win = null;
        saver = null;
      }
      onChange(false);
    });
    onChange(true);
    return true;
  }

  function close() {
    if (alive()) win.close();
    return false;
  }

  /** Open it, or put it away if it is open. Says whether it is open now. */
  function toggle() {
    if (alive()) return close();
    return open();
  }

  /** Keep the window on top of the others, or not (and remember the choice). Says what it is now. */
  function setPinned(on) {
    const state = remembered();
    state.pinned = Boolean(on);
    if (alive()) win.setAlwaysOnTop(state.pinned, 'floating');
    if (saver) saver.flush();
    else save(fileOf(), { ...state });
    return state.pinned;
  }

  return { open, close, toggle, setPinned, pinned, isOpen: alive };
}

module.exports = { MARGIN, MIN_SIZE, PATH, START_SIZE, createMini, startBounds };
