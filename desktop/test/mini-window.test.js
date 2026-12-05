'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { MARGIN, MIN_SIZE, PATH, START_SIZE, createMini, startBounds } = require('../src/main/mini-window.js');

const SCREEN = { x: 0, y: 0, width: 1920, height: 1040 };
const SECOND = { x: 1920, y: 0, width: 1280, height: 1024 };

/** A window that does what the mini player's window is asked to do, and remembers it. */
function fakeWindow(bounds = { x: 0, y: 0, width: 360, height: 132 }) {
  const handlers = {};
  const window = {
    bounds,
    destroyed: false,
    minimized: false,
    calls: [],
    onTop: [],
    on(name, handler) {
      handlers[name] = handler;
    },
    emit(name) {
      if (handlers[name]) handlers[name]();
    },
    isDestroyed: () => window.destroyed,
    isMinimized: () => window.minimized,
    restore() {
      window.minimized = false;
      window.calls.push('restore');
    },
    show: () => window.calls.push('show'),
    focus: () => window.calls.push('focus'),
    close() {
      window.calls.push('close');
      window.emit('close');
      window.destroyed = true;
      window.emit('closed');
    },
    setAlwaysOnTop: (on, level) => window.onTop.push([on, level]),
    getBounds: () => {
      if (window.destroyed) throw new Error('Object has been destroyed');
      return window.bounds;
    },
  };
  return window;
}

/** A mini player whose file is a dictionary and whose saving is kept in step with it. */
function setup({ state = {}, areas = [SCREEN], home = SCREEN } = {}) {
  const made = [];
  const files = { 'mini.json': state };
  const changes = [];
  const saved = [];
  const timers = [];
  const savers = [];
  const mini = createMini({
    create: (options) => {
      const window = fakeWindow({ x: options.x, y: options.y, width: options.width, height: options.height });
      made.push({ window, options });
      return window;
    },
    stateFile: 'mini.json',
    workAreas: () => areas,
    home: () => home,
    onChange: (open) => changes.push(open),
    load: (file) => ({ ...files[file] }),
    save: (file, value) => {
      files[file] = value;
      saved.push(value);
      return true;
    },
    makeSaver: ({ file, read }) => {
      const saver = {
        schedule: () => timers.push('scheduled'),
        flush: () => {
          const value = read();
          if (value) {
            files[file] = value;
            saved.push(value);
          }
        },
      };
      savers.push(saver);
      return saver;
    },
  });
  return { mini, made, files, changes, saved, timers, savers };
}

test('the first time it opens in the bottom right corner of the display the main window is on, small and kept on top', () => {
  const { mini, made, changes } = setup();
  assert.equal(mini.open(), true);
  assert.equal(made.length, 1);
  assert.deepEqual(made[0].options, {
    x: SCREEN.width - START_SIZE.width - MARGIN,
    y: SCREEN.height - START_SIZE.height - MARGIN,
    width: START_SIZE.width,
    height: START_SIZE.height,
    minWidth: MIN_SIZE.width,
    minHeight: MIN_SIZE.height,
    alwaysOnTop: true,
  });
  assert.deepEqual(changes, [true]);
  assert.equal(mini.isOpen(), true);
});

test('its page and its sizes are the ones the page itself is made for', () => {
  assert.equal(PATH, '/static/mini.html');
  assert.deepEqual(MIN_SIZE, { width: 240, height: 72 });
  assert.deepEqual(START_SIZE, { width: 360, height: 132 });
  assert.equal(MARGIN, 24);
});

test('on a second display it opens in the corner of that one', () => {
  const { mini, made } = setup({ areas: [SCREEN, SECOND], home: SECOND });
  mini.open();
  assert.equal(made[0].options.x, SECOND.x + SECOND.width - 360 - 24);
  assert.equal(made[0].options.y, SECOND.y + SECOND.height - 132 - 24);
});

test('opening it again brings the window that is open to the front, and does not make another', () => {
  const { mini, made, changes } = setup();
  mini.open();
  made[0].window.minimized = true;
  assert.equal(mini.open(), true);
  assert.equal(made.length, 1);
  assert.deepEqual(made[0].window.calls, ['restore', 'show', 'focus']);
  mini.open();
  assert.deepEqual(made[0].window.calls, ['restore', 'show', 'focus', 'show', 'focus'], 'not restored again when it is not minimized');
  assert.deepEqual(changes, [true], 'it was opened once');
});

test('toggling opens it and then puts it away, and says whether it is open', () => {
  const { mini, made, changes } = setup();
  assert.equal(mini.toggle(), true);
  assert.equal(mini.isOpen(), true);
  assert.equal(mini.toggle(), false);
  assert.equal(mini.isOpen(), false);
  assert.deepEqual(made[0].window.calls, ['close']);
  assert.deepEqual(changes, [true, false]);
  assert.equal(mini.toggle(), true, 'and it opens again');
  assert.equal(made.length, 2, 'as a new window');
});

test('close does nothing when it is not open', () => {
  const { mini, changes } = setup();
  assert.equal(mini.close(), false);
  assert.deepEqual(changes, []);
});

test('a window that was closed behind its back can be opened again', () => {
  const { mini, made } = setup();
  mini.open();
  made[0].window.destroyed = true;
  assert.equal(mini.isOpen(), false);
  mini.open();
  assert.equal(made.length, 2);
  assert.equal(mini.isOpen(), true);
});

test('where it was left is where it opens, as long as that is on a display', () => {
  const { mini, made } = setup({ state: { x: 100, y: 80, width: 480, height: 200, pinned: false } });
  mini.open();
  assert.deepEqual(made[0].options, { x: 100, y: 80, width: 480, height: 200, minWidth: 240, minHeight: 72, alwaysOnTop: false });
});

test('a place on a display that has gone is given up, and the size kept', () => {
  const { mini, made } = setup({ state: { x: 2300, y: 100, width: 500, height: 160 } });
  mini.open();
  assert.deepEqual(made[0].options, { x: SCREEN.width - 500 - MARGIN, y: SCREEN.height - 160 - MARGIN, width: 500, height: 160, minWidth: 240, minHeight: 72, alwaysOnTop: true });
});

test('a size below the least is raised to it', () => {
  const { mini, made } = setup({ state: { x: 10, y: 10, width: 100, height: 20 } });
  mini.open();
  assert.equal(made[0].options.width, 240);
  assert.equal(made[0].options.height, 72);
});

test('the corner is the corner of the room there is when the display is smaller than the window', () => {
  const tiny = { x: 0, y: 0, width: 300, height: 100 };
  assert.deepEqual(startBounds({}, [tiny], tiny), { x: 300 - 300 - 24, y: 100 - 100 - 24, width: 300, height: 100 });
});

test('a display of no size, or of a size that is no number, is passed over', () => {
  const corner = { x: 1920 - 360 - 24, y: 1040 - 132 - 24, width: 360, height: 132 };
  assert.deepEqual(startBounds({}, [SCREEN], { x: 0, y: 0, width: 0, height: 100 }), corner, 'no width');
  assert.deepEqual(startBounds({}, [SCREEN], { x: 0, y: 0, width: 100, height: 0 }), corner, 'no height');
  assert.deepEqual(startBounds({}, [SCREEN], { x: 0, y: 0, width: -50, height: 100 }), corner, 'less than none');
  assert.deepEqual(startBounds({}, [SCREEN], { x: NaN, y: 0, width: 800, height: 600 }), corner, 'a place that is not a number');
  assert.deepEqual(startBounds({}, [SCREEN], { x: 0, y: Infinity, width: 800, height: 600 }), corner, 'a place that goes on for ever');
  assert.deepEqual(startBounds({}, [SCREEN], { x: 0, y: 0, width: 800, height: NaN }), corner, 'a height that is not a number');
  assert.deepEqual(startBounds({}, [{ x: 0, y: 0, width: 0, height: 0 }, { x: 0, y: 0, width: 800, height: 600 }], null), { x: 800 - 360 - 24, y: 600 - 132 - 24, width: 360, height: 132 }, 'the first display that can be used');
});

test('with no display to say, only the size is given and the system places it', () => {
  assert.deepEqual(startBounds({}, [], null), { width: 360, height: 132 });
  assert.deepEqual(startBounds({}, undefined, undefined), { width: 360, height: 132 });
  assert.deepEqual(startBounds({}, [{ x: 'a' }, SCREEN], { x: NaN }), { x: 1920 - 360 - 24, y: 1040 - 132 - 24, width: 360, height: 132 }, 'a display that cannot be used is passed over');
});

test('moving and resizing it are saved a moment later, and closing saves at once', () => {
  const { mini, made, files, timers } = setup();
  mini.open();
  const window = made[0].window;
  window.bounds = { x: 50, y: 60, width: 420, height: 150 };
  window.emit('move');
  window.emit('resize');
  assert.deepEqual(timers, ['scheduled', 'scheduled']);
  assert.deepEqual(files['mini.json'], {}, 'nothing is written for every pixel');
  window.bounds = { x: 70, y: 80, width: 440, height: 170 };
  window.close();
  assert.deepEqual(files['mini.json'], { x: 70, y: 80, width: 440, height: 170, pinned: true });
});

test('keeping it on top is chosen, applied to the window at once, and remembered', () => {
  const { mini, made, files, saved } = setup();
  mini.open();
  assert.equal(mini.pinned(), true);
  assert.equal(mini.setPinned(false), false);
  assert.deepEqual(made[0].window.onTop, [[false, 'floating']]);
  assert.equal(mini.pinned(), false);
  assert.equal(files['mini.json'].pinned, false);
  assert.equal(saved.length, 1);
  assert.equal(mini.setPinned(true), true);
  assert.deepEqual(made[0].window.onTop, [[false, 'floating'], [true, 'floating']]);
  assert.equal(files['mini.json'].pinned, true);
  // Anything that is not a yes is a no, as the page's own button says it.
  assert.equal(mini.setPinned(0), false);
  assert.equal(mini.setPinned('yes'), true);
});

test('what was chosen about keeping it on top holds the next time it opens', () => {
  const { mini, made } = setup();
  mini.open();
  mini.setPinned(false);
  mini.close();
  mini.open();
  assert.equal(made[1].options.alwaysOnTop, false);
});

test('the choice can be made before the window is open, and is saved', () => {
  const { mini, files, saved } = setup({ state: { x: 5, y: 5, width: 300, height: 100 } });
  assert.equal(mini.pinned(), true, 'on top unless it was turned off');
  assert.equal(mini.setPinned(false), false);
  assert.deepEqual(files['mini.json'], { x: 5, y: 5, width: 300, height: 100, pinned: false });
  assert.equal(saved.length, 1);
});

test('the file can be named by a function (the folder is known only once the app runs), and is asked for when it is needed', () => {
  const asked = [];
  const kept = {};
  const mini = createMini({
    create: () => fakeWindow(),
    stateFile: () => {
      asked.push('asked');
      return 'later.json';
    },
    workAreas: () => [SCREEN],
    home: () => SCREEN,
    load: (file) => ({ file, pinned: true }),
    save: (file, value) => {
      kept[file] = value;
    },
  });
  assert.deepEqual(asked, [], 'not when the mini player is made');
  assert.equal(mini.setPinned(false), false);
  assert.deepEqual(kept, { 'later.json': { file: 'later.json', pinned: false } });
});

test('a choice made after the window was put away is saved too, as the window is no longer there to be read', () => {
  const { mini, made, files } = setup();
  mini.open();
  made[0].window.bounds = { x: 70, y: 80, width: 440, height: 170 };
  mini.close();
  assert.deepEqual(files['mini.json'], { x: 70, y: 80, width: 440, height: 170, pinned: true });
  assert.equal(mini.setPinned(false), false);
  assert.deepEqual(files['mini.json'], { x: 70, y: 80, width: 440, height: 170, pinned: false }, 'what it was is kept, and what was chosen added');
});

test('a save that comes after the window is gone reads nothing from it and writes nothing', () => {
  const { mini, made, savers, saved } = setup();
  mini.open();
  made[0].window.destroyed = true; // (a timer that was waiting for the last move when the window went)
  assert.doesNotThrow(() => savers[0].flush());
  assert.deepEqual(saved, []);
});
