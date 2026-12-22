/**
 * Cloud saves stay with their account, and deleted data stays deleted.
 * Runs the real tools/web/pyodide_client.js in simulated browsers against the real Pages Functions.
 */
import assert from "node:assert/strict";
import vm from "node:vm";
import { createSessionToken } from "../functions/_lib/session.js";
import * as logout from "../functions/api/auth/logout.js";
import * as me from "../functions/api/auth/me.js";
import * as cloud from "../functions/api/cloud/files.js";
import * as entries from "../functions/api/leaderboard/entries.js";
import { MOD, ORIGIN, USER_A, USER_B, call, makeEnv, readText, runTests, submission } from "./cloud_harness.mjs";

const CLIENT = readText("tools/web/pyodide_client.js");
const FILE_A = "data/rotations/custom/assassin/hatred/a.json";
const FILE_B = "data/rotations/custom/assassin/hatred/b.json";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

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
  *all() { yield this; for (const c of this.children) if (c.all) yield* c.all(); }
}

/** One browser profile: cookie jar and localStorage shared by its tabs. */
class Browser {
  constructor(env) {
    Object.assign(this, { env, store: new Map(), cookie: null, quota: Infinity, offline: false });
  }
  async signIn(user) { this.cookie = await createSessionToken(user, this.env.SESSION_SECRET); }
  get files() { return JSON.parse(this.store.get("swtor_custom_files") || "{}"); }
  set files(v) { this.store.set("swtor_custom_files", JSON.stringify(v)); }

  async open({ confirm = () => true, search = "" } = {}) {
    const browser = this;
    const header = new FakeElement();
    const listeners = {};
    const tab = { dialogs: [], header };
    const listen = (type, fn) => (listeners[type] ??= []).push(fn);
    const window = {
      location: { protocol: "https:", hostname: "swtorsim.test", port: "", pathname: "/index.html", search, origin: ORIGIN, href: ORIGIN },
      localStorage: {
        getItem: (k) => browser.store.get(k) ?? null,
        setItem(k, v) {
          if (String(v).length > browser.quota) throw new Error("QuotaExceededError");
          browser.store.set(k, String(v));
        },
        removeItem: (k) => browser.store.delete(k),
      },
      document: {
        title: "", readyState: "loading", body: new FakeElement(), head: new FakeElement(),
        getElementById: (id) => [...header.all()].find((e) => e.id === id) ?? null,
        querySelector: () => header,
        querySelectorAll: () => [],
        createElement: () => new FakeElement(),
        addEventListener: listen,
      },
      navigator: { hardwareConcurrency: 1, userAgent: "test", onLine: true },
      Worker: class { postMessage() {} terminate() {} addEventListener() {} },
      fetch: (url, opts) => browser.fetch(url, opts),
      confirm: (msg) => { tab.dialogs.push(msg); return confirm(msg); },
      alert: (msg) => tab.dialogs.push(msg),
      addEventListener: listen,
      setTimeout: (fn, ms) => setTimeout(fn, ms / 50),
      clearTimeout, setInterval: () => 0, clearInterval() {}, console: { ...console, log() {}, info() {} },
      URL, URLSearchParams, Response, Request, Headers, TextEncoder,
    };
    window.window = window;
    vm.runInNewContext(CLIENT, window);
    tab.fire = async (type, ev = {}) => { for (const fn of listeners[type] ?? []) fn(ev); await sleep(40); };
    tab.click = async (label) => {
      const btn = [...header.all()].find((e) => e.text === label && e.listeners.click);
      assert.ok(btn, `no "${label}" button in: ${header.textContent}`);
      await btn.listeners.click({ stopPropagation() {} });
      await sleep(20);
    };
    await tab.fire("DOMContentLoaded");
    return tab;
  }

  async fetch(url, { method = "GET", body } = {}) {
    if (this.offline) throw new Error("offline");
    const headers = { Origin: ORIGIN };
    if (this.cookie) headers.Cookie = `swtor_session=${this.cookie}`;
    const request = new Request(new URL(url, ORIGIN), { method, body, headers });
    const mod = { "/api/auth/me": me, "/api/auth/logout": logout, "/api/cloud/files": cloud }[new URL(request.url).pathname];
    if (!mod) return new Response("{}", { status: 404 });
    const res = await mod[`onRequest${method[0]}${method.slice(1).toLowerCase()}`]({ request, env: this.env, params: {} });
    if (mod === logout && res.ok) this.cookie = null;
    return res;
  }
}

const cloudFiles = (env, user) => {
  const row = env.sqlite.prepare("SELECT files_json FROM user_files WHERE user_id = ?").get(user.id);
  return row ? JSON.parse(row.files_json) : null;
};
const put = (env, user, body) => call(cloud.onRequestPut, env, { method: "PUT", user, body: { user_id: user.id, files: {}, ...body } });
const del = (env, user, scope = "saves", id = user.id) =>
  call(cloud.onRequestDelete, env, { method: "DELETE", user, path: `/?user_id=${id}&scope=${scope}` });

await runTests({
  async "server: a save or delete for another account is refused"() {
    const env = makeEnv();
    await put(env, USER_B, { files: { [FILE_B]: "{}" } });
    for (const user_id of [USER_A.id, undefined, null]) {
      const res = await put(env, USER_B, { user_id, files: { [FILE_A]: "{}" }, force: true });
      assert.equal(res.status, 409);
      assert.equal(res.data.account_mismatch, true);
    }
    assert.equal((await del(env, USER_B, "all", USER_A.id)).status, 409);
    assert.deepEqual(cloudFiles(env, USER_B), { [FILE_B]: "{}" });
  },
  async "server: newer saves are not overwritten, unless forced"() {
    const env = makeEnv();
    const first = await put(env, USER_A, { files: { [FILE_A]: "1" } });
    const stale = await put(env, USER_A, { files: { [FILE_A]: "2" }, base_updated_at: first.data.updated_at - 1 });
    assert.equal(stale.data.conflict, true);
    assert.deepEqual(stale.data.files, { [FILE_A]: "1" });
    assert.equal((await put(env, USER_A, { files: { [FILE_A]: "2" }, base_updated_at: first.data.updated_at })).status, 200);
    assert.equal((await put(env, USER_A, { files: { [FILE_A]: "3" }, force: true })).status, 200);
  },
  async "server: after a delete, uploads are refused until sync is turned on"() {
    const env = makeEnv();
    await put(env, USER_A, { files: { [FILE_A]: "1" } });
    assert.equal((await del(env, USER_A)).status, 200);
    const refused = await put(env, USER_A, { files: { [FILE_A]: "1" }, force: true, base_updated_at: Date.now() + 1e6 });
    assert.equal(refused.data.sync_disabled, true);
    assert.deepEqual(cloudFiles(env, USER_A), {});
    assert.equal((await put(env, USER_A, { files: { [FILE_A]: "1" }, enable_sync: true, base_updated_at: Date.now() })).status, 200);
    assert.equal((await put(env, USER_A, { files: { [FILE_A]: "2" }, force: true })).status, 200);
  },
  async "server: 'delete all' removes only the user's own leaderboard entries"() {
    const env = makeEnv();
    for (const user of [USER_A, USER_A, USER_B, MOD]) {
      assert.equal((await call(entries.onRequestPost, env, { method: "POST", user, body: submission() })).status, 201);
    }
    assert.equal((await del(env, USER_A, "saves")).data.deleted_leaderboard_entries, 0);
    assert.equal((await del(env, USER_A, "all")).data.deleted_leaderboard_entries, 2);
    const left = env.sqlite.prepare("SELECT submitter_id AS id FROM dps_leaderboard ORDER BY id").all().map((r) => r.id);
    assert.deepEqual(left, [USER_B.id, MOD.id]);
  },
  async "server: the migrations bring an older database to the current schema"() {
    const env = makeEnv(`CREATE TABLE user_files (user_id TEXT PRIMARY KEY, files_json TEXT NOT NULL, byte_size INTEGER NOT NULL, updated_at INTEGER NOT NULL);
      INSERT INTO user_files VALUES ('${USER_A.id}', '{"x":"1"}', 9, 5);`);
    env.sqlite.exec(readText("cloudflare/migrations/0002_sync_enabled.sql"));
    const got = await call(cloud.onRequestGet, env, { user: USER_A });
    assert.deepEqual([got.data.sync_enabled, got.data.files], [true, { x: "1" }]);
  },

  async "browser: the next account never receives the previous account's files"() {
    const env = makeEnv();
    const pc = new Browser(env);
    pc.files = { [FILE_A]: '"A"' };
    await pc.signIn(USER_A);
    let tab = await pc.open();
    assert.match(tab.dialogs[0], /not linked to an account/);
    assert.deepEqual(cloudFiles(env, USER_A), { [FILE_A]: '"A"' });
    await tab.click("Sign Out");

    await pc.signIn(USER_B);
    tab = await pc.open();
    assert.deepEqual(pc.files, {});
    assert.ok(!Object.keys(cloudFiles(env, USER_B) ?? {}).length);
    pc.files = { [FILE_B]: '"B"' };
    await tab.fire("focus");
    await tab.click("Sync Now");
    assert.deepEqual(cloudFiles(env, USER_B), { [FILE_B]: '"B"' });

    await pc.signIn(USER_A);
    await pc.open();
    assert.deepEqual(pc.files, { [FILE_A]: '"A"' });
    assert.deepEqual(cloudFiles(env, USER_A), { [FILE_A]: '"A"' });
  },
  async "browser: edits that were never uploaded survive another account's visit"() {
    const env = makeEnv();
    const pc = new Browser(env);
    await pc.signIn(USER_A);
    await pc.open();
    pc.files = { [FILE_A]: '"unsynced"' };
    await pc.signIn(USER_B);
    await pc.open();
    assert.deepEqual(pc.files, {});
    await pc.signIn(USER_A);
    await pc.open();
    assert.deepEqual(cloudFiles(env, USER_A), { [FILE_A]: '"unsynced"' });
  },
  async "browser: declining keeps unlinked files out of the account and gives them back"() {
    const env = makeEnv();
    const pc = new Browser(env);
    pc.files = { [FILE_A]: '"local"' };
    await pc.signIn(USER_A);
    let tab = await pc.open({ confirm: () => false });
    assert.deepEqual(pc.files, {});
    assert.equal(cloudFiles(env, USER_A), null);
    tab = await pc.open();
    await tab.click("Sign Out & Remove My Files");
    assert.deepEqual(pc.files, { [FILE_A]: '"local"' });
  },
  async "browser: a tab left open as another user cannot write to the new account"() {
    const env = makeEnv();
    const pc = new Browser(env);
    pc.files = { [FILE_A]: '"A"' };
    await pc.signIn(USER_A);
    const oldTab = await pc.open();
    await pc.signIn(USER_B); // signed in elsewhere; this tab has not noticed
    await oldTab.click("Sync Now");
    assert.ok(!(FILE_A in (cloudFiles(env, USER_B) ?? {})));
    assert.deepEqual(pc.files, {});
    assert.match(oldTab.header.textContent, /Bob/);
  },
  async "browser: sign out and remove clears the files only after they are saved"() {
    const env = makeEnv();
    const pc = new Browser(env);
    pc.files = { [FILE_A]: '"A"' };
    await pc.signIn(USER_A);
    const tab = await pc.open();
    pc.files = { [FILE_A]: '"A2"' };
    await tab.fire("focus");
    pc.offline = true;
    await tab.click("Sign Out & Remove My Files");
    assert.deepEqual(pc.files, { [FILE_A]: '"A2"' });
    assert.ok(pc.cookie);
    pc.offline = false;
    await tab.click("Sign Out & Remove My Files");
    assert.deepEqual(cloudFiles(env, USER_A), { [FILE_A]: '"A2"' });
    assert.equal(pc.cookie, null);
    assert.ok(![...pc.store].some(([k, v]) => k.includes(USER_A.id) || v.includes("A2") || v === USER_A.id));
  },
  async "browser: full storage pauses sync instead of mixing or losing files"() {
    const env = makeEnv();
    const pc = new Browser(env);
    pc.files = { [FILE_A]: '"A"' };
    await pc.signIn(USER_A);
    await pc.open();
    await pc.signIn(USER_B);
    pc.quota = 10;
    const tab = await pc.open();
    assert.deepEqual(pc.files, { [FILE_A]: '"A"' });
    assert.equal(cloudFiles(env, USER_B), null);
    assert.match(tab.header.textContent, /Sync Error/);
  },
  async "browser: a leaderboard build opened before the account check stays with the reader"() {
    const env = makeEnv();
    const pc = new Browser(env);
    pc.files = { [FILE_A]: '"A"' };
    await pc.signIn(USER_A);
    await pc.open();
    const cfg = "data/run_config/custom/lb_hatred_0123abcd.json";
    const opened = { [cfg]: "{}", "data/rotations/custom/assassin/hatred/lb_0123abcd.json": "{}" };
    pc.files = { ...pc.files, ...opened };
    await pc.signIn(USER_B);
    await pc.open({ search: `?config=${encodeURIComponent(cfg)}` });
    assert.deepEqual(pc.files, opened);
  },
  async "browser: deleted cloud data stays deleted after a reload and on a second device"() {
    const env = makeEnv();
    const pc = new Browser(env);
    const laptop = new Browser(env);
    pc.files = { [FILE_A]: '"A"' };
    await pc.signIn(USER_A);
    await laptop.signIn(USER_A);
    let tab = await pc.open();
    const laptopTab = await laptop.open();
    assert.deepEqual(laptop.files, { [FILE_A]: '"A"' });

    await tab.click("Delete Cloud Saves");
    assert.match(tab.header.textContent, /Sync Off/);
    await laptopTab.click("Sync Now");
    assert.match(laptopTab.header.textContent, /Sync Off/);
    await laptop.open();
    tab = await pc.open();
    assert.deepEqual(cloudFiles(env, USER_A), {});
    assert.deepEqual(pc.files, { [FILE_A]: '"A"' });

    await tab.click("Turn Cloud Sync On");
    assert.deepEqual(cloudFiles(env, USER_A), { [FILE_A]: '"A"' });
    assert.match((await laptop.open()).header.textContent, /Synced/);
  },
});
