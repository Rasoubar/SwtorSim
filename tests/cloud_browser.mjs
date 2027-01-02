/** Simulated browser profiles: tabs run the real tools/web/pyodide_client.js against the real Pages Functions. */
import assert from "node:assert/strict";
import vm from "node:vm";
import { createSessionToken } from "../functions/_lib/session.js";
import * as logout from "../functions/api/auth/logout.js";
import * as me from "../functions/api/auth/me.js";
import * as cloud from "../functions/api/cloud/files.js";
import * as presets from "../functions/api/presets.js";
import { ORIGIN, readText } from "./cloud_harness.mjs";

const CLIENT = new vm.Script(readText("tools/web/pyodide_client.js"), { filename: "pyodide_client.js" });
const ROUTES = { "/api/auth/me": me, "/api/auth/logout": logout, "/api/cloud/files": cloud, "/api/presets": presets };
const nextTick = () => new Promise((resolve) => setImmediate(resolve));

class FakeElement {
  constructor() {
    Object.assign(this, { style: {}, children: [], listeners: {}, text: "", dataset: {}, classList: { add() {}, remove() {}, toggle() {} } });
  }
  set textContent(v) { this.text = v; this.children = []; }
  get textContent() { return this.text + this.children.map((c) => c.textContent).join(""); }
  append(...c) { this.children.push(...c); }
  appendChild(c) { this.children.push(c); return c; }
  prepend(c) { this.children.unshift(c); }
  insertBefore(c) { this.children.push(c); }
  addEventListener(type, fn) { this.listeners[type] = fn; }
  setAttribute() {}
  querySelector() { return null; }
  remove() {}
  click() {}
  *all() { yield this; for (const c of this.children) if (c.all) yield* c.all(); }
}

/**
 * One browser profile: cookie jar and localStorage shared by its tabs. `quota` limits the size of a stored value,
 * `clock` moves its time forward (ms), `onRequest(method, path)` runs while a request is on its way, and `pending`
 * counts the answers its pages are waiting for.
 */
export class Browser {
  constructor(env) {
    Object.assign(this, { env, store: new Map(), tabs: [], cookie: null, quota: Infinity, offline: false, clock: 0, pending: 0, onRequest: null });
  }
  async signIn(user) { this.cookie = await createSessionToken(user, this.env.SESSION_SECRET); }
  get files() { return JSON.parse(this.store.get("swtor_custom_files") || "{}"); }
  set files(v) { this.store.set("swtor_custom_files", JSON.stringify(v)); }

  async open({ confirm = () => true, search = "", pathname = "/index.html" } = {}) {
    const tab = new Tab(this, confirm, search, pathname);
    this.tabs.push(tab);
    await tab.fire("DOMContentLoaded");
    return tab;
  }

  async fetch(url, { method = "GET", body } = {}) {
    this.pending += 1;
    try {
      if (this.offline) throw new Error("offline");
      const headers = { Origin: ORIGIN };
      if (this.cookie) headers.Cookie = `swtor_session=${this.cookie}`;
      const request = new Request(new URL(url, ORIGIN), { method, body, headers });
      const { pathname } = new URL(request.url);
      const route = ROUTES[pathname];
      if (!route) return new Response("{}", { status: 404 });
      await this.onRequest?.(method, pathname);
      const res = await route[`onRequest${method[0]}${method.slice(1).toLowerCase()}`]({ request, env: this.env, params: {} });
      if (route === logout && res.ok) this.cookie = null;
      return res;
    } finally {
      this.pending -= 1;
    }
  }
}

class Tab {
  /** `frozen`: a page kept in the background gets no events, and its timers wait. */
  constructor(browser, confirm, search, pathname) {
    const header = new FakeElement();
    const listeners = {};
    const listen = (type, fn) => (listeners[type] ??= []).push(fn);
    const tab = Object.assign(this, { browser, header, listeners, dialogs: [], timers: [], frozen: false, workerFiles: {}, workers: 0 });
    this.window = {
      location: { protocol: "https:", hostname: "swtorsim.test", port: "", pathname, search, origin: ORIGIN, href: ORIGIN },
      localStorage: {
        getItem: (k) => browser.store.get(k) ?? null,
        setItem: (k, v) => {
          if (String(v).length > browser.quota) throw new Error("QuotaExceededError");
          if (browser.store.get(k) === String(v)) return;
          browser.store.set(k, String(v));
          for (const other of browser.tabs) if (other !== this && !other.frozen) for (const fn of other.listeners.storage ?? []) fn({ key: k });
        },
        removeItem: (k) => browser.store.delete(k),
      },
      document: {
        title: "", readyState: "loading", visibilityState: "visible", body: new FakeElement(), head: new FakeElement(),
        getElementById: (id) => [...header.all()].find((e) => e.id === id) ?? null,
        querySelector: () => header,
        querySelectorAll: () => [],
        createElement: () => new FakeElement(),
        addEventListener: listen,
      },
      navigator: { hardwareConcurrency: 1, userAgent: "test", get onLine() { return !browser.offline; } },
      // The engine's worker: ready at once, keeps the files it is given, and has nothing to report.
      Worker: class {
        constructor() { tab.workers += 1; }
        postMessage({ id, action, payload }) {
          browser.pending += 1;
          setImmediate(() => {
            if (action === "WRITE_VIRTUAL_FILE") tab.workerFiles[payload.path] = payload.content;
            if (action === "DELETE_VIRTUAL_FILE") delete tab.workerFiles[payload.path];
            const result = action === "READ_VIRTUAL_FILE" ? { content: tab.workerFiles[payload.path] ?? readText(payload.path) }
              : action === "CHECK_ROTATION_FILE" ? { content: JSON.stringify(payload.content), warnings: [] } : {};
            this.onmessage({ data: action === "INIT" ? { type: "READY" } : { id, result } });
            browser.pending -= 1;
          });
        }
        terminate() {}
      },
      Date: class extends Date { static now() { return Date.now() + browser.clock; } },
      fetch: (url, opts) => browser.fetch(url, opts),
      confirm: (msg) => { this.dialogs.push(msg); return confirm(msg); },
      alert: (msg) => void this.dialogs.push(msg),
      addEventListener: listen,
      setTimeout: (fn) => { this.timers.push(fn); return fn; },
      clearTimeout: (id) => { this.timers = this.timers.filter((fn) => fn !== id); },
      setInterval: () => 0, clearInterval() {}, console: { ...console, log() {}, info() {} },
      URL, URLSearchParams, Response, Request, Headers, TextEncoder, Blob,
    };
    this.window.window = this.window;
    CLIENT.runInNewContext(this.window);
  }

  /** Lets timers run out and waits until every request has been answered. `observe` can look at the page meanwhile. */
  async settle(observe) {
    do {
      for (const fn of this.timers.splice(0)) fn();
      do {
        await nextTick();
        observe?.();
      } while (this.browser.pending);
    } while (this.timers.length);
  }
  async fire(type) {
    for (const fn of this.listeners[type] ?? []) fn({});
    await this.settle();
  }
  async click(label) {
    const button = [...this.header.all()].find((e) => e.text === label && e.listeners.click);
    assert.ok(button, `no "${label}" button in: ${this.header.textContent}`);
    await button.listeners.click({ stopPropagation() {} });
    await this.settle();
  }
  /** Closes the page at once: whatever it had planned for later never happens. */
  close() {
    this.timers = [];
    this.browser.tabs = this.browser.tabs.filter((tab) => tab !== this);
  }

  /** The warning at the bottom of the page ("" when there is none), and its buttons. */
  get notice() { return this.window.document.body.textContent; }
  async clickNotice(label) {
    [...this.window.document.body.all()].find((e) => e.text === label).listeners.click();
    await this.settle();
  }

  async request(path, body) {
    const res = await this.window.fetch(path, body && { method: "POST", body: JSON.stringify(body) });
    return res.json();
  }
  /** Saves, opens or deletes data/builds/custom/<name> the way the pages do. The upload waits for settle(). */
  save(name, content) { return this.importFile({ filename: name, content, on_conflict: "replace" }); }
  importFile(file) { return this.request("/api/custom_file/import", { category: "builds", ...file }); }
  load(name) { return this.request(`/api/build_stats?path=data/builds/custom/${name}`); }
  remove(name) { return this.request("/api/custom_file/delete", { path: `data/builds/custom/${name}` }); }
}

/** What the account has in the cloud (null: never saved anything). */
export function cloudFiles(env, user) {
  const row = env.sqlite.prepare("SELECT files_json FROM user_files WHERE user_id = ?").get(user.id);
  return row ? JSON.parse(row.files_json) : null;
}
