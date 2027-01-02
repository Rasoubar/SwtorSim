/**
 * Cloud sync never loses work: whatever two devices or tabs do at the same time, every edit is still there afterwards.
 * Runs the real tools/web/pyodide_client.js in simulated browsers against the real Pages Functions.
 */
import assert from "node:assert/strict";
import * as cloud from "../functions/api/cloud/files.js";
import { Browser, cloudFiles } from "./cloud_browser.mjs";
import { USER_A, USER_B, call, makeEnv, runTests } from "./cloud_harness.mjs";

const FOLDER = "data/builds/custom/";
/** Stored files as { "name.json": version }. */
const versions = (files) =>
  Object.fromEntries(Object.entries(files).map(([path, content]) => [path.replace(FOLDER, ""), JSON.parse(content).v]));

/** A PC and a laptop signed in to the same account, each with an open tab and the same files. */
async function twoDevices(files) {
  const env = makeEnv();
  const pc = new Browser(env);
  const laptop = new Browser(env);
  await pc.signIn(USER_A);
  await laptop.signIn(USER_A);
  const pcTab = await pc.open();
  for (const [name, v] of Object.entries(files)) await pcTab.save(name, { v });
  await pcTab.settle();
  const laptopTab = await laptop.open();
  const allHave = (expected) => {
    assert.deepEqual(versions(cloudFiles(env, USER_A) ?? {}), expected, "cloud");
    assert.deepEqual(versions(pc.files), expected, "PC");
    assert.deepEqual(versions(laptop.files), expected, "laptop");
  };
  allHave(files);
  return { env, pc, laptop, pcTab, laptopTab, allHave };
}

async function save(tab, name, v) {
  await tab.save(name, { v });
  await tab.settle();
}
/** Opens the file (if there is one) before saving it, like someone who edits it. */
async function edit(tab, name, v) {
  if (name in versions(tab.browser.files)) await tab.load(name);
  await save(tab, name, v);
}

/** Random work on several devices, with the expectation of what must survive tracked alongside. */
async function randomWork(seed, { wipes }) {
  let state = seed;
  const random = (n) => {
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) % n;
  };
  const pick = (list) => list[random(list.length)];
  const log = [];
  const env = makeEnv();
  const names = ["a.json", "b.json", "c.json"];
  const written = [];
  const replaced = new Set(); // versions someone saw and then overwrote or deleted
  const devices = [0, 1, 2].map((id) => Object.assign(new Browser(env), { id }));
  for (const device of devices) await device.signIn(USER_A);
  const stored = (device, name) => versions(device.files)[name];

  async function open(device) {
    const shown = versions(device.files);
    const opening = device.open();
    device.tabs.at(-1).shown = shown;
    return opening;
  }
  const actions = {
    async save(device, tab) {
      const name = pick(names);
      const v = `${written.length}:${name}`;
      const before = stored(device, name);
      if (before !== undefined && before === tab.shown[name]) replaced.add(before);
      written.push(v);
      tab.shown[name] = v;
      log.push(`device ${device.id} saves ${v} over ${before}`);
      await tab.save(name, { v });
    },
    async remove(device, tab) {
      const name = pick(names);
      const before = stored(device, name);
      if (before === undefined) return;
      replaced.add(before);
      log.push(`device ${device.id} deletes ${before}`);
      await tab.remove(name);
    },
    async load(device, tab) {
      const name = pick(names);
      const { stats } = await tab.load(name);
      if (stats) tab.shown[name] = stats.v;
    },
    async settle(device, tab) {
      await tab.settle();
    },
    async focus(device, tab) {
      device.clock += 60000;
      await tab.fire("focus");
    },
    async network(device) {
      device.offline = !device.offline;
      log.push(`device ${device.id} ${device.offline ? "offline" : "online"}`);
    },
    async close(device, tab) {
      log.push(`device ${device.id} closes a tab`);
      tab.close();
    },
    async freeze(device, tab) {
      tab.frozen = true;
    },
    async wipe(device, tab) {
      if (!wipes || device.offline || random(4) || !tab.header.textContent.includes("Delete Cloud Saves")) return;
      log.push(`device ${device.id} deletes the cloud saves`);
      await tab.click("Delete Cloud Saves");
      if (random(2)) return;
      log.push(`device ${device.id} turns sync on again`);
      await tab.click("Turn Cloud Sync On");
    },
  };
  let nested = false;
  async function act() {
    const device = pick(devices);
    const tab = pick(device.tabs) ?? (await open(device));
    if (device.tabs.length < 2 && !random(6)) return void (await open(device));
    if (tab.frozen) return void (tab.frozen = Boolean(random(2)));
    const kinds = ["save", "save", "save", "remove", "load", "settle", "settle", "focus", "network", "close", "freeze", "wipe"];
    await actions[pick(kinds)](device, tab);
  }
  for (const device of devices) {
    device.onRequest = async () => {
      await null;
      if (nested || random(3)) return;
      nested = true; // something else happens while this request is on its way
      const other = pick(devices);
      const tab = pick(other.tabs);
      if (tab && !tab.frozen) {
        log.push("(during a request)");
        await actions[pick(["save", "remove"])](other, tab);
        if (other !== device) await tab.settle();
      }
      nested = false;
    };
  }
  for (let i = 0; i < 40; i++) await act();

  for (const device of devices) {
    device.onRequest = null;
    for (const tab of device.tabs) tab.frozen = false;
    for (const tab of [...device.tabs]) {
      await tab.fire("focus");
      assert.deepEqual(tab.workerFiles, device.files, `the simulator works with other files, seed ${seed}\n${log.join("\n")}`);
    }
    device.offline = false;
    for (const tab of [...device.tabs]) tab.close();
  }
  for (let round = 0; round < 3; round++) {
    for (const device of devices) {
      const tab = await open(device);
      if (/Sync Off/.test(tab.header.textContent)) await tab.click("Turn Cloud Sync On");
      assert.match(tab.header.textContent, /Synced/, `seed ${seed}`);
      tab.close();
    }
  }
  const final = versions(cloudFiles(env, USER_A) ?? {});
  const explain = () => `seed ${seed}: ${JSON.stringify(final)}\n${log.join("\n")}`;
  for (const device of devices) assert.deepEqual(versions(device.files), final, explain());
  const kept = new Set(Object.values(final));
  assert.deepEqual(written.filter((v) => !replaced.has(v) && !kept.has(v)), [], `lost, ${explain()}`);
  if (!wipes) assert.deepEqual(names.filter((name) => replaced.has(final[name])), [], `came back, ${explain()}`);
}

await runTests({
  async "files are marked as in the cloud only while their latest version is there"() {
    const env = makeEnv();
    const browser = new Browser(env);
    const mine = "data/builds/custom/mine.json";
    const opened = "data/builds/custom/lb_hatred_0123abcd.json";
    browser.files = { [mine]: "{}", [opened]: "{}" };
    const inCloud = (tab) => [...tab.window.SwtorFiles.cloudPaths()];
    const visitor = await browser.open();
    assert.deepEqual(inCloud(visitor), [], "signed out: only on this device");
    visitor.close();
    await browser.signIn(USER_A);
    const tab = await browser.open();
    let told = 0;
    tab.window.onSwtorCloudChanged = () => { told += 1; };
    assert.deepEqual(inCloud(tab), [mine], "an opened leaderboard build is never uploaded");
    browser.offline = true;
    await tab.save("mine.json", { Mastery: 1 });
    assert.deepEqual(inCloud(tab), [], "the edit is only here so far");
    browser.offline = false;
    await tab.fire("online");
    assert.deepEqual(inCloud(tab), [mine]);
    assert.ok(told > 0, "the page is told, so that it can show it");
  },
  async "an edit made on the laptop survives a save from a PC tab left open"() {
    const { pcTab, laptopTab, allHave, laptop } = await twoDevices({ "rot.json": "old" });
    await edit(laptopTab, "rot.json", "laptop");
    await edit(pcTab, "other.json", "pc");
    laptopTab.close();
    await laptop.open();
    allHave({ "rot.json": "laptop", "other.json": "pc" });
    assert.deepEqual(pcTab.dialogs, []);
  },

  async "work done offline survives changes to other files"() {
    const { pc, laptop, pcTab, laptopTab, allHave } = await twoDevices({ "rot.json": "old" });
    pc.offline = true;
    await edit(pcTab, "rot.json", "offline work");
    assert.match(pcTab.header.textContent, /Offline/);
    pcTab.close();
    await edit(laptopTab, "other.json", "laptop");
    pc.offline = false;
    await pc.open();
    await laptop.open();
    allHave({ "rot.json": "offline work", "other.json": "laptop" });
  },

  async "coming back online uploads what was saved offline"() {
    const { env, pc, pcTab } = await twoDevices({});
    pc.offline = true;
    await edit(pcTab, "rot.json", "offline work");
    pc.offline = false;
    await pcTab.fire("online");
    assert.deepEqual(versions(cloudFiles(env, USER_A)), { "rot.json": "offline work" });
    assert.match(pcTab.header.textContent, /Synced/);
  },

  async "a deleted file is gone everywhere and stays gone"() {
    const { pc, laptop, pcTab, allHave } = await twoDevices({ "rot.json": "old", "keep.json": "k" });
    await pcTab.remove("rot.json");
    pcTab.close(); // before the upload
    await laptop.open();
    await pc.open();
    await laptop.open();
    await pc.open();
    allHave({ "keep.json": "k" });
  },

  async "a file edited on both devices is kept in both versions, and the user is told"() {
    const { pc, laptop, pcTab, laptopTab, allHave } = await twoDevices({ "rot.json": "old" });
    pc.offline = true;
    await edit(pcTab, "rot.json", "pc");
    await edit(laptopTab, "rot.json", "laptop");
    pc.offline = false;
    await pcTab.fire("online");
    await laptop.open();
    allHave({ "rot.json": "pc", "rot_cloud.json": "laptop" });
    assert.equal(pcTab.dialogs.length, 1);
    assert.match(pcTab.dialogs[0], /rot\.json.*rot_cloud\.json/s);

    // A second conflict on the same file must not replace the first copy.
    pc.offline = true;
    await edit(pcTab, "rot.json", "pc 2");
    await edit(await laptop.open(), "rot.json", "laptop 2");
    pc.offline = false;
    await pcTab.fire("online");
    await laptop.open();
    allHave({ "rot.json": "pc 2", "rot_cloud.json": "laptop", "rot_cloud_2.json": "laptop 2" });
  },

  async "an edit beats a deletion made without knowing about it"() {
    for (const editor of ["pc", "laptop"]) {
      const devices = await twoDevices({ "rot.json": "old" });
      const { pc, laptop, pcTab, laptopTab, allHave } = devices;
      pc.offline = true;
      if (editor === "pc") {
        await edit(pcTab, "rot.json", "edited");
        await laptopTab.remove("rot.json");
      } else {
        await pcTab.remove("rot.json");
        await edit(laptopTab, "rot.json", "edited");
      }
      await laptopTab.settle();
      pc.offline = false;
      await pcTab.fire("online");
      await laptop.open();
      allHave({ "rot.json": "edited" });
    }
  },

  async "a file saved while another is uploading is uploaded too before 'Synced' shows"() {
    const { env, pc, pcTab } = await twoDevices({});
    pc.onRequest = async (method) => {
      if (method !== "PUT") return;
      pc.onRequest = null;
      await pcTab.save("second.json", { v: 2 });
    };
    await pcTab.save("first.json", { v: 1 });
    const inCloudWhenSynced = new Set();
    await pcTab.settle(() => {
      if (/Synced/.test(pcTab.header.textContent)) inCloudWhenSynced.add(Object.keys(cloudFiles(env, USER_A)).join());
    });
    assert.deepEqual([...inCloudWhenSynced], [`${FOLDER}first.json,${FOLDER}second.json`]);
  },

  async "a file deleted while it is uploading for the first time stays deleted"() {
    const { pc, pcTab, allHave } = await twoDevices({ "keep.json": "k" });
    pc.onRequest = async () => {
      pc.onRequest = null;
      await pcTab.remove("new.json");
    };
    await save(pcTab, "new.json", "n");
    await pcTab.click("Sync Now");
    allHave({ "keep.json": "k" });
  },

  async "a page still showing an older version does not silently replace the newer one"() {
    const { pcTab, laptopTab, laptop, pc, allHave } = await twoDevices({ "rot.json": "old" });
    await pcTab.load("rot.json");
    await edit(laptopTab, "rot.json", "laptop");
    await pcTab.click("Sync Now"); // the newer version is on the PC now, but the page still shows "old"
    await save(pcTab, "rot.json", "pc, based on old");
    await laptop.open();
    allHave({ "rot.json": "pc, based on old", "rot_cloud.json": "laptop" });
    assert.match(pcTab.dialogs[0], /rot_cloud\.json/);

    // Once it has been opened again, saving replaces it as usual.
    await edit(await laptop.open(), "rot.json", "laptop 2");
    await pcTab.click("Sync Now");
    assert.deepEqual((await pcTab.load("rot.json")).stats, { v: "laptop 2" });
    await edit(pcTab, "rot.json", "pc, based on laptop 2");
    assert.deepEqual(versions(pc.files), { "rot.json": "pc, based on laptop 2", "rot_cloud.json": "laptop" });
  },

  async "the simulator works with exactly the stored files after a save, a deletion and a change elsewhere"() {
    const { pc, laptop, pcTab, laptopTab } = await twoDevices({ "a.json": "1", "b.json": "1" });
    const check = () => {
      assert.deepEqual(pcTab.workerFiles, pc.files);
      assert.deepEqual(laptopTab.workerFiles, laptop.files);
    };
    check();
    await edit(pcTab, "a.json", "2");
    await pcTab.remove("b.json");
    check();
    await pcTab.settle();
    await laptopTab.click("Sync Now");
    assert.deepEqual(versions(laptop.files), { "a.json": "2" });
    check();
  },

  async "a page that missed another tab's save does not undo it"() {
    const { env, pc, pcTab } = await twoDevices({ "rot.json": "old" });
    pcTab.frozen = true;
    const second = await pc.open();
    await edit(second, "rot.json", "second tab");
    await edit(second, "new.json", "second tab");
    pcTab.frozen = false; // for example the browser's Back button: the page returns without an event
    await edit(pcTab, "other.json", "first tab");
    const expected = { "rot.json": "second tab", "new.json": "second tab", "other.json": "first tab" };
    assert.deepEqual(versions(pc.files), expected);
    assert.deepEqual(versions(cloudFiles(env, USER_A)), expected);
  },

  async "returning to a tab fetches what other devices changed, but not on every click"() {
    const { pc, pcTab, laptopTab, allHave } = await twoDevices({ "rot.json": "old", "gone.json": "x" });
    let requests = 0;
    pc.onRequest = async () => void (requests += 1);
    await pcTab.fire("focus");
    assert.equal(requests, 0);
    await edit(laptopTab, "rot.json", "laptop");
    await laptopTab.remove("gone.json");
    await laptopTab.settle();
    pc.clock += 60000;
    await pcTab.fire("focus");
    allHave({ "rot.json": "laptop" });
    pc.clock += 60000;
    await pcTab.fire("visibilitychange");
    assert.equal(requests, 2);
    assert.deepEqual(pcTab.dialogs, []);
  },

  async "starting over in the cloud deletes nothing on other devices"() {
    const { env, laptop, pcTab, allHave } = await twoDevices({ "rot.json": "old" });
    const expected = { "rot.json": "old" };
    for (const name of ["first.json", "second.json"]) {
      await edit(await laptop.open(), name, "laptop"); // the PC has not seen this one yet
      await pcTab.click("Delete Cloud Saves");
      await pcTab.click("Turn Cloud Sync On");
      assert.deepEqual(versions(cloudFiles(env, USER_A)), expected);
      expected[name] = "laptop";
      await laptop.open();
      await pcTab.click("Sync Now");
      allHave(expected);
    }
  },

  async "another account's visit in between changes nothing about what is synced"() {
    const { pc, laptop, pcTab, laptopTab, allHave } = await twoDevices({ "rot.json": "old", "gone.json": "x", "gone too.json": "y" });
    pc.offline = true;
    await pcTab.remove("gone too.json");
    pcTab.close();
    pc.offline = false;
    await pc.signIn(USER_B);
    (await pc.open()).close();
    assert.deepEqual(pc.files, {});

    await edit(laptopTab, "rot.json", "laptop");
    await laptopTab.remove("gone.json");
    await laptopTab.settle();
    await pc.signIn(USER_A);
    const back = await pc.open();
    await laptop.open();
    allHave({ "rot.json": "laptop" });
    assert.deepEqual(back.dialogs, []);
  },

  async "files that disappear from the browser without being deleted come back from the cloud"() {
    for (const damage of ["{}", "not json", null]) {
      const { env, pc, pcTab } = await twoDevices({ "rot.json": "old", "b.json": "b" });
      pcTab.close();
      if (damage === null) pc.store.delete("swtor_custom_files");
      else pc.store.set("swtor_custom_files", damage);
      await edit(await pc.open(), "new.json", "n");
      const expected = { "rot.json": "old", "b.json": "b", "new.json": "n" };
      assert.deepEqual(versions(cloudFiles(env, USER_A)), expected);
      assert.deepEqual(versions(pc.files), expected);
    }
  },

  async "a full browser storage still gets the files to the cloud and never sends old ones back"() {
    const old = "old ".repeat(100);
    const long = "new ".repeat(200);
    const { env, pc, pcTab, laptop } = await twoDevices({ "rot.json": old });
    pc.quota = pc.store.get("swtor_custom_files").length + 10;
    await edit(pcTab, "rot.json", long);
    assert.deepEqual(versions(pc.files), { "rot.json": old });
    assert.deepEqual(versions(cloudFiles(env, USER_A)), { "rot.json": long });
    pcTab.close();
    const reopened = await pc.open();
    assert.ok(Object.values(versions(cloudFiles(env, USER_A))).includes(long));
    await laptop.open();
    assert.ok(Object.values(versions(laptop.files)).includes(long));
    assert.match(reopened.header.textContent, /Synced/);
  },

  async "a file the cloud refuses does not keep other devices' changes away"() {
    const { pc, pcTab, laptopTab } = await twoDevices({ "rot.json": "old" });
    await edit(laptopTab, "rot.json", "laptop");
    const tooBig = "x".repeat(1100000);
    await edit(pcTab, "big.json", tooBig);
    assert.deepEqual(versions(pc.files), { "rot.json": "laptop", "big.json": tooBig });
    assert.match(pcTab.header.textContent, /Sync Error/);
  },

  async "a check in the background leaves the account menu alone"() {
    const { pc, pcTab } = await twoDevices({ "rot.json": "old" });
    const button = () => [...pcTab.header.all()].find((e) => e.text === "Sync Now");
    const before = button();
    let requests = 0;
    pc.onRequest = async () => void (requests += 1);
    pc.clock += 60000;
    await pcTab.fire("focus");
    assert.equal(requests, 1);
    assert.equal(button(), before);
  },

  async "server: only a save based on the current version is accepted, whatever the clocks say"() {
    const env = makeEnv();
    const put = (v, base) =>
      call(cloud.onRequestPut, env, { method: "PUT", user: USER_A, body: { user_id: USER_A.id, files: { [`${FOLDER}a.json`]: JSON.stringify({ v }) }, base_updated_at: base } });
    const realNow = Date.now;
    try {
      const first = await put(1, 0);
      Date.now = () => realNow() - 3600000; // the next request is answered by a server whose clock is behind
      const second = await put(2, first.data.updated_at);
      assert.equal(second.status, 200);
      assert.ok(second.data.updated_at > first.data.updated_at);
      for (const base of [first.data.updated_at, second.data.updated_at + 1, 0, undefined]) {
        const refused = await put(3, base);
        assert.equal(refused.status, 409);
        assert.deepEqual([versions(refused.data.files), refused.data.updated_at], [{ "a.json": 2 }, second.data.updated_at]);
      }
      const get = (since) => call(cloud.onRequestGet, env, { user: USER_A, path: `/?since=${since}` });
      assert.deepEqual((await get(first.data.updated_at)).data.files, { [`${FOLDER}a.json`]: '{"v":2}' });
      const same = (await get(second.data.updated_at)).data;
      assert.deepEqual([same.unchanged, same.files], [true, undefined]);
    } finally {
      Date.now = realNow;
    }
  },

  async "random work on three devices: no edit is lost and nothing replaced comes back"() {
    const [first = 1, count = 60] = process.argv.slice(2).map(Number);
    for (let seed = first; seed < first + count; seed++) await randomWork(seed, { wipes: seed % 4 === 0 });
  },
});
