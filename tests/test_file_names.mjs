/**
 * Files people import or save: nothing is replaced without asking.
 * Runs the real tools/web/pyodide_client.js in simulated browsers against the real Pages Functions.
 */
import assert from "node:assert/strict";
import { Browser } from "./cloud_browser.mjs";
import { makeEnv, runTests } from "./cloud_harness.mjs";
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
