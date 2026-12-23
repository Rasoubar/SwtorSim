/**
 * Files people import or save: nothing is replaced without asking, every name is one the cloud accepts, and
 * leaderboard builds opened to look at never fill up the cloud saves. A save that did not last is never silent.
 * Runs the real tools/web/pyodide_client.js in simulated browsers against the real Pages Functions.
 */
import assert from "node:assert/strict";
import { validateCustomFilesMap } from "../functions/_lib/security.js";
import { Browser, cloudFiles } from "./cloud_browser.mjs";
import { USER_A, makeEnv, runTests } from "./cloud_harness.mjs";
import { loadPage } from "./page_harness.mjs";

const BUILDS = "data/builds/custom/";

async function openPage(files = {}) {
  const pc = new Browser(makeEnv());
  pc.files = files;
  return { pc, tab: await pc.open() };
}

await runTests({
  async "an import with a taken name asks, and each answer does what it says"() {
    const { pc, tab } = await openPage({ [`${BUILDS}a.json`]: "1" });
    const send = (content, on_conflict) => tab.importFile({ filename: "a.json", content, on_conflict });

    const question = await send(2);
    assert.deepEqual([question.exists, question.filename, question.free_filename], [true, "a.json", "a_2.json"]);
    assert.deepEqual(pc.files, { [`${BUILDS}a.json`]: "1" });

    assert.equal((await send(1)).filename, "a.json", "the same file again is no question");
    assert.equal((await send(2, "keep")).path, `${BUILDS}a_2.json`);
    assert.equal((await send(2, "keep")).path, `${BUILDS}a_2.json`, "no second copy of the same file");
    assert.deepEqual(pc.files, { [`${BUILDS}a.json`]: "1", [`${BUILDS}a_2.json`]: "2" });

    await send(3, "replace");
    assert.deepEqual(pc.files, { [`${BUILDS}a.json`]: "3", [`${BUILDS}a_2.json`]: "2" });
  },

  async "every imported name becomes one the cloud accepts"() {
    const names = {
      "MyRotation (1).json": "MyRotation 1.json",
      "Reaper's Rush.json": "Reapers Rush.json",
      "Fr\u00fchst\u00fcck.json": "Fruhstuck.json",
      "50%.JSON": "50.json",
      "a..b.json": "a.b.json",
      "C:\\x\\fine name-1_2.json": "fine name-1_2.json",
      "\u0420\u043e\u0442\u0430\u0446\u0438\u044f.json": "Build 1.json",
      "().json": "Build 1.json",
      ".json": "Build 1.json",
      [`${"long ".repeat(60)}.json`]: `${"long ".repeat(20).trim()}.json`,
    };
    for (const [name, expected] of Object.entries(names)) {
      const { pc, tab } = await openPage();
      const { filename } = await tab.importFile({ filename: name, content: {} });
      assert.equal(filename, expected, name);
      assert.deepEqual(Object.keys(pc.files), [BUILDS + expected]);
      assert.ok(validateCustomFilesMap(pc.files).ok, name);
    }
    const { pc, tab } = await openPage();
    await tab.importFile({ category: "choices", filename: "a.json", content: {}, class_folder: "x'y", spec_folder: "<b>" });
    assert.ok(validateCustomFilesMap(pc.files).ok, JSON.stringify(pc.files));
  },

  async "a save asks when its changed name belongs to another file, else it replaces as before"() {
    const { pc, tab } = await openPage({ [`${BUILDS}a 1.json`]: "{}" });
    const send = (filename, Power) => tab.request("/api/build_stats/save", { filename, stats: { Power } });
    const answer = await send("a (1)", 5);
    assert.equal(answer.exists, true, JSON.stringify(answer));
    assert.equal((await send("a 1", 6)).ok, true);
    assert.deepEqual(JSON.parse(pc.files[`${BUILDS}a 1.json`]), { Power: 6 });
  },

  async "files with names the cloud refuses are renamed once, told once, and everything syncs"() {
    const config = (rotation_path) => JSON.stringify({ rotation_path, stats_path: `${BUILDS}b!.json` });
    const rotations = "data/rotations/custom/assassin/hatred/";
    const pc = new Browser(makeEnv());
    pc.files = {
      [`${rotations}My (1).json`]: "[1]",
      [`${rotations}My 1.json`]: "[2]",
      [`${BUILDS}b!.json`]: "{}",
      "data/run_config/custom/c.json": config(`${rotations}My (1).json`),
      "data/run_config/custom/d.json": config(`${rotations}My 1.json`),
    };
    await pc.signIn(USER_A);
    const tab = await pc.open();
    const { files } = pc;
    assert.deepEqual(Object.keys(files).sort(), [
      `${BUILDS}b.json`, `${rotations}My 1.json`, `${rotations}My 1_2.json`,
      "data/run_config/custom/c.json", "data/run_config/custom/d.json",
    ].sort());
    assert.deepEqual([files[`${rotations}My 1.json`], files[`${rotations}My 1_2.json`]], ["[2]", "[1]"]);
    const paths = (name) => JSON.parse(files[`data/run_config/custom/${name}.json`]);
    assert.deepEqual(paths("c"), { rotation_path: `${rotations}My 1_2.json`, stats_path: `${BUILDS}b.json` });
    assert.deepEqual(paths("d"), { rotation_path: `${rotations}My 1.json`, stats_path: `${BUILDS}b.json` });
    assert.deepEqual(cloudFiles(pc.env, USER_A), files);
    assert.match(tab.header.textContent, /Synced/);
    const early = new Browser(makeEnv());
    early.files = { [`${BUILDS}x!.json`]: "{}" };
    const earlyTab = await early.open();
    assert.deepEqual(earlyTab.workerFiles, { [`${BUILDS}x.json`]: "{}" });
    const told = (page) => page.dialogs.filter((text) => text.includes("renamed"));
    assert.equal(told(tab).length, 1);
    assert.match(told(tab)[0], /My \(1\)\.json is now My 1_2\.json/);
    assert.deepEqual(told(await pc.open()), []);
  },

  async "opened leaderboard builds stay in the browser, and only the last five are kept"() {
    const pc = new Browser(makeEnv());
    const laptop = new Browser(pc.env);
    await pc.signIn(USER_A);
    await laptop.signIn(USER_A);
    const own = `${BUILDS}mine.json`;
    pc.files = { [own]: "{}" };
    const tab = await pc.open();
    const build = (n) => {
      const tag = String(n).padStart(8, "0");
      const rotation = `data/rotations/custom/assassin/hatred/lb_${tag}.json`;
      return { [rotation]: "[]", [`${BUILDS}lb_hatred_${tag}.json`]: "{}", [`data/run_config/custom/lb_hatred_${tag}.json`]: JSON.stringify({ rotation_path: rotation }) };
    };
    const openBuilds = async (...numbers) => {
      for (const n of numbers) pc.files = { ...pc.files, ...build(n) };
      await tab.fire("focus");
      await tab.click("Sync Now");
    };
    await openBuilds(1, 2, 3);
    assert.deepEqual(pc.files, { [own]: "{}", ...build(1), ...build(2), ...build(3) });
    assert.deepEqual(cloudFiles(pc.env, USER_A), { [own]: "{}" });

    // A config of the user's own that uses an opened rotation takes that rotation along, and keeps it.
    const mine = "data/run_config/custom/mine.json";
    const [rotation] = Object.keys(build(1));
    pc.files = { ...pc.files, [mine]: JSON.stringify({ rotation_path: rotation }) };
    await openBuilds(4, 5, 6, 7);
    const shared = { [own]: "{}", [mine]: pc.files[mine], [rotation]: "[]" };
    assert.deepEqual(cloudFiles(pc.env, USER_A), shared);
    assert.deepEqual(pc.files, { ...shared, ...build(3), ...build(4), ...build(5), ...build(6), ...build(7) });
    assert.match(tab.header.textContent, /Synced/);

    // Changes from another device leave them alone.
    const laptopTab = await laptop.open();
    assert.deepEqual(laptop.files, shared);
    await laptopTab.save("new.json", {});
    await laptopTab.settle();
    pc.clock += 60000;
    await tab.fire("focus");
    assert.deepEqual(pc.files, { ...shared, [`${BUILDS}new.json`]: "{}", ...build(3), ...build(4), ...build(5), ...build(6), ...build(7) });
  },

  async "leaderboard builds that were uploaded before leave the cloud"() {
    const pc = new Browser(makeEnv());
    await pc.signIn(USER_A);
    const lb = `${BUILDS}lb_hatred_0123abcd.json`;
    pc.files = { [`${BUILDS}mine.json`]: "{}" };
    const tab = await pc.open();
    pc.env.sqlite.prepare("UPDATE user_files SET files_json = ?, updated_at = updated_at + 1").run(JSON.stringify({ ...pc.files, [lb]: "{}" }));
    await tab.click("Sync Now");
    assert.deepEqual(cloudFiles(pc.env, USER_A), { [`${BUILDS}mine.json`]: "{}" });
    assert.match(tab.header.textContent, /Synced/);
  },

  async "work saved under an opened build's name becomes the user's own file"() {
    const { pc, tab } = await openPage();
    const { filename } = await tab.request("/api/build_stats/save", { filename: "lb_hatred_0123abcd.json", stats: { Power: 1 } });
    assert.equal(filename, "leaderboard_hatred_0123abcd.json");
    assert.deepEqual(Object.keys(pc.files), [BUILDS + filename]);
    assert.equal((await tab.importFile({ filename: "lb_notes.json", content: {} })).filename, "lb_notes.json");
  },

  async "a full browser storage is announced, blocks closing the page, and deleting files makes room"() {
    const big = "x".repeat(400);
    const { pc, tab } = await openPage({ [`${BUILDS}a.json`]: big, [`${BUILDS}b.json`]: big });
    const closing = () => {
      let stopped = false;
      for (const fn of tab.listeners.beforeunload) fn({ preventDefault() { stopped = true; } });
      return stopped;
    };
    assert.deepEqual([tab.notice, closing()], ["", false]);
    pc.quota = pc.store.get("swtor_custom_files").length + 100; // no room for a third file of this size
    await tab.save("c.json", { big });
    assert.match(tab.notice, /^Not saved: this browser's storage is full/);
    assert.equal(closing(), true);

    const saved = [];
    const create = tab.window.document.createElement;
    tab.window.document.createElement = () => {
      const el = create();
      el.click = () => saved.push(el.download);
      return el;
    };
    await tab.clickNotice("Download unsaved files");
    assert.deepEqual(saved, ["c.json"]);

    await tab.clickNotice("Close");
    assert.deepEqual([tab.notice, closing()], ["", true]);
    await tab.save("d.json", { big });
    assert.match(tab.notice, /^Not saved/);

    await tab.remove("a.json");
    assert.match(tab.notice, /^Not saved/);
    assert.deepEqual(Object.keys(pc.files), [`${BUILDS}b.json`]);
    await tab.remove("b.json");
    assert.deepEqual([tab.notice, closing()], ["", false]);
    assert.deepEqual(Object.keys(pc.files), [`${BUILDS}c.json`, `${BUILDS}d.json`]);
  },

  async "a full storage says so more calmly when the cloud has the files"() {
    const pc = new Browser(makeEnv());
    await pc.signIn(USER_A);
    const tab = await pc.open();
    pc.quota = 100;
    await tab.save("a.json", { big: "x".repeat(200) });
    assert.match(tab.notice, /^Not saved/);
    await tab.settle();
    assert.match(tab.header.textContent, /Synced/);
    assert.match(tab.notice, /saved in the cloud, but not in this browser/);
  },

  async "an expired sign-in is announced, signing out is not"() {
    const pc = new Browser(makeEnv());
    await pc.signIn(USER_A);
    let tab = await pc.open();
    assert.equal(tab.notice, "");

    pc.cookie = null; // expires while the page is open
    await tab.save("a.json", {});
    await tab.settle();
    assert.match(tab.notice, /sign-in has expired.*Sign in again/);
    tab = await pc.open();
    assert.match(tab.notice, /sign-in has expired/);
    await tab.clickNotice("Close");
    assert.equal(tab.notice, "");
    assert.equal((await pc.open()).notice, "");

    await pc.signIn(USER_A);
    tab = await pc.open();
    const other = await pc.open();
    await tab.click("Sign Out");
    pc.clock += 60000;
    await other.fire("focus");
    assert.deepEqual([tab.notice, other.notice, (await pc.open()).notice], ["", "", ""]);

    await pc.signIn(USER_A);
    await pc.open();
    pc.cookie = null;
    assert.match((await pc.open()).notice, /sign-in has expired/);
    assert.equal((await new Browser(makeEnv()).open()).notice, "", "someone who never signed in");
  },

  async "the page sends the user's answer, and nothing after Cancel"() {
    for (const [label, expected] of [["Keep both (save as a_2.json)", "keep"], ["Replace mine", "replace"], ["Cancel", null]]) {
      const sent = [];
      const fetch = async (_url, { body }) => {
        const { on_conflict } = JSON.parse(body);
        sent.push(on_conflict);
        const answer = on_conflict ? { ok: true } : { exists: true, filename: "a.json", free_filename: "a_2.json" };
        return new Response(JSON.stringify(answer), { status: on_conflict ? 200 : 409 });
      };
      const made = [];
      const element = () => {
        const el = { style: {}, listeners: {}, append() {}, remove() {}, showModal() {}, addEventListener(type, fn) { this.listeners[type] = fn; } };
        el.close = () => el.listeners.close();
        made.push(el);
        return el;
      };
      const page = loadPage("rotation_map_ui.html", ["save_file.js"], { fetch, Response });
      page.run("document.createElement = ELEMENT", { ELEMENT: element });
      const result = page.run("saveFile('/x', { filename: 'a.json' })");
      await new Promise((resolve) => setImmediate(resolve));
      await new Promise((resolve) => setImmediate(resolve));
      made.find((el) => el.textContent === label).listeners.click();
      assert.equal(Boolean(await result), expected !== null);
      assert.deepEqual(sent, expected ? [undefined, expected] : [undefined]);
    }
  },
});
