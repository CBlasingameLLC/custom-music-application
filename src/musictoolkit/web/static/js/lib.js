// Shared helpers: templating, hooks, API client, tiny store, formatting.
import { h, render, Fragment } from '../vendor/preact.js';
import { useState, useEffect, useRef, useMemo, useCallback, useLayoutEffect } from '../vendor/hooks.js';
import htm from '../vendor/htm.js';

export const html = htm.bind(h);
export { h, render, Fragment, useState, useEffect, useRef, useMemo, useCallback, useLayoutEffect };

// ---------------------------------------------------------------- API

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

export async function api(path, { method = 'GET', body, params } = {}) {
  const url = new URL('/api' + path, location.origin);
  for (const [key, value] of Object.entries(params || {})) {
    if (value !== undefined && value !== null && value !== '') url.searchParams.set(key, value);
  }
  const response = await fetch(url, {
    method,
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const data = await response.json();
      detail = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail);
    } catch {
      /* body was not JSON */
    }
    throw new ApiError(response.status, detail);
  }
  return response.status === 204 ? null : response.json();
}

/** What a person did to stop a file that was being sent (not an error to tell them about). */
export class SendStopped extends Error {}

/**
 * Sends one file as the body of a request and says how far it has got (`fetch` cannot say that). Returns { done, stop }: `done` is the promise of what the server answered
 * (an object) or of an ApiError; `stop()` ends it, and `done` is then rejected with a SendStopped.
 */
export function sendFile(path, file, { params, onProgress } = {}) {
  const request = new XMLHttpRequest();
  const url = new URL('/api' + path, location.origin);
  for (const [key, value] of Object.entries(params || {})) url.searchParams.set(key, value);
  const done = new Promise((resolve, reject) => {
    request.open('POST', url);
    request.setRequestHeader('Content-Type', 'application/octet-stream');
    request.upload.onprogress = (event) => { if (event.lengthComputable && onProgress) onProgress(event.loaded, event.total); };
    request.onload = () => {
      let data = null;
      try { data = JSON.parse(request.responseText); } catch { /* the answer was not JSON */ }
      if (request.status >= 200 && request.status < 300 && data) resolve(data);
      else reject(new ApiError(request.status, data && typeof data.detail === 'string' ? data.detail : request.statusText || 'The file was not accepted.'));
    };
    request.onerror = () => reject(new ApiError(0, 'The file did not get there: the connection to the server was lost. Try again.'));
    request.onabort = () => reject(new SendStopped());
    request.send(file);
  });
  return { done, stop: () => request.abort() };
}

// ---------------------------------------------------------------- store

export function createStore(initial) {
  let state = initial;
  const subscribers = new Set();
  return {
    get: () => state,
    set(patch) {
      state = typeof patch === 'function' ? patch(state) : { ...state, ...patch };
      subscribers.forEach((fn) => fn(state));
    },
    subscribe(fn) {
      subscribers.add(fn);
      return () => subscribers.delete(fn);
    },
  };
}

export function useStore(store, selector = (s) => s) {
  const [value, setValue] = useState(() => selector(store.get()));
  useEffect(() => {
    const update = () => setValue(selector(store.get()));
    update();
    return store.subscribe(update);
  }, [store]);
  return value;
}

// Run an async loader whenever `deps` change; returns { data, error, loading, reload }.
export function useAsync(loader, deps) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setState((s) => ({ ...s, loading: true, error: null }));
    Promise.resolve()
      .then(loader)
      .then(
        (data) => !cancelled && setState({ data, error: null, loading: false }),
        (error) => !cancelled && setState({ data: null, error, loading: false }),
      );
    return () => {
      cancelled = true;
    };
  }, [...deps, tick]);
  return { ...state, reload: () => setTick((n) => n + 1) };
}

export function useDebounced(value, ms = 250) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return debounced;
}

/** Does the person's system ask for less motion? (Windows: Settings, Accessibility, Visual effects, Animation effects off.) */
export const prefersReducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;

/** A touch screen and nothing that hovers: a tap is what plays and opens there, and what a pointer over a row shows is never seen. */
export const touchOnly = () => window.matchMedia?.('(hover: none) and (pointer: coarse)').matches ?? false;

/** An iPhone, an iPod or an iPad (an iPod's name has "iPhone OS" in it; an iPad's Safari says that it is a Mac: its touch screen tells them apart). */
export const IOS = /iPhone|iPad/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);

/** The value for `behavior` when scrolling with code: smooth, unless the person asked for less motion. */
export const scrollBehavior = () => (prefersReducedMotion() ? 'auto' : 'smooth');

/**
 * A swipe sideways across an element: it follows the finger a little, and one of a decent length, or a quick flick, is `onLeft` or `onRight`. A tap, and a drag up or down, are left to
 * whatever is under the finger (the element needs `touch-action: pan-y` for the browser to hand the sideways drags over). Returns the props to put on the element.
 */
export function useSwipe({ onLeft, onRight, distance = 56 }) {
  const start = useRef(null);
  const swiped = useRef(false);
  const settle = (el) => {
    el.style.transition = 'transform 0.18s ease-out';
    el.style.transform = '';
  };
  function finish(event) {
    const s = start.current;
    start.current = null;
    if (!s || event.pointerId !== s.id) return;
    const el = event.currentTarget;
    settle(el);
    if (!s.moved || event.type === 'pointercancel') return;
    const dx = event.clientX - s.x;
    const quick = Math.abs(dx) > 28 && Math.abs(dx) / Math.max(1, Date.now() - s.t) > 0.5;
    if (Math.abs(dx) < distance && !quick) return;
    swiped.current = true; // (the click that follows a drag is not a tap)
    (dx < 0 ? onLeft : onRight)?.();
  }
  return {
    onPointerDown(event) {
      if (event.pointerType === 'mouse' && event.button !== 0) return;
      swiped.current = false;
      event.currentTarget.style.transition = '';
      start.current = { id: event.pointerId, x: event.clientX, y: event.clientY, t: Date.now(), moved: false };
    },
    onPointerMove(event) {
      const s = start.current;
      if (!s || event.pointerId !== s.id) return;
      const dx = event.clientX - s.x;
      if (!s.moved && Math.abs(dx) > 10 && Math.abs(dx) > Math.abs(event.clientY - s.y) * 1.5) {
        s.moved = true;
        event.currentTarget.setPointerCapture?.(event.pointerId);
      }
      if (s.moved) event.currentTarget.style.transform = `translateX(${Math.max(-90, Math.min(90, dx)) * 0.6}px)`;
    },
    onPointerUp: finish,
    onPointerCancel: finish,
    onClickCapture(event) {
      if (!swiped.current) return;
      swiped.current = false;
      event.preventDefault();
      event.stopPropagation();
    },
  };
}

/**
 * Brings `el` into view inside `box`, and moves nothing else: scrollIntoView also moves every scroller around the element (the page, a row of pages that snap), and a page
 * that is not showing would be brought to the front by it.
 */
export function revealWithin(box, el) {
  if (!box || !el) return;
  const room = box.getBoundingClientRect();
  const at = el.getBoundingClientRect();
  if (at.top < room.top) box.scrollTop += at.top - room.top;
  else if (at.bottom > room.bottom) box.scrollTop += at.bottom - room.bottom;
}

/** The viewer's offset from UTC in minutes, east positive: what the server needs to know which day a play was on. */
export const viewerOffset = () => -new Date().getTimezoneOffset();

// ---------------------------------------------------------------- formatting

export const fmt = {
  time(seconds) {
    if (!Number.isFinite(seconds) || seconds < 0) return '0:00';
    const total = Math.floor(seconds);
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const secs = String(total % 60).padStart(2, '0');
    return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${secs}` : `${minutes}:${secs}`;
  },
  duration(seconds) {
    const minutes = Math.round((seconds || 0) / 60);
    if (minutes < 60) return `${minutes} min`;
    const hours = Math.floor(minutes / 60);
    return `${hours} hr ${minutes % 60} min`;
  },
  /** How long an episode is: in seconds when it is short, otherwise as `duration` says it ("" when it is not known). */
  length(seconds) {
    if (!Number.isFinite(seconds) || seconds <= 0) return '';
    return seconds < 60 ? `${Math.round(seconds)} sec` : fmt.duration(seconds);
  },
  number: (n) => (n ?? 0).toLocaleString(),
  plural: (n, one, many = one + 's') => `${(n ?? 0).toLocaleString()} ${n === 1 ? one : many}`,
  bytes(n) {
    if (!n) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    const i = Math.min(units.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
    return `${(n / 1024 ** i).toFixed(i ? 1 : 0)} ${units[i]}`;
  },
  ago(epochSeconds) {
    if (!epochSeconds) return '';
    const seconds = Math.max(0, Date.now() / 1000 - epochSeconds);
    if (seconds < 90) return 'just now';
    const units = [[31536000, 'year'], [2592000, 'month'], [604800, 'week'], [86400, 'day'], [3600, 'hour'], [60, 'minute']];
    for (const [size, name] of units) {
      if (seconds >= size) {
        const n = Math.floor(seconds / size);
        return `${n} ${name}${n === 1 ? '' : 's'} ago`;
      }
    }
    return 'just now';
  },
  date(iso) {
    if (!iso) return '';
    const date = new Date(iso);
    return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
  },
  kbps: (bitrate) => (bitrate ? `${Math.round(bitrate / 1000)} kbps` : ''),
};

export function hashHue(text) {
  let hash = 0;
  for (let i = 0; i < text.length; i++) hash = (hash * 31 + text.charCodeAt(i)) >>> 0;
  return hash % 360;
}

export const debounce = (fn, ms) => {
  let id;
  return (...args) => {
    clearTimeout(id);
    id = setTimeout(() => fn(...args), ms);
  };
};
