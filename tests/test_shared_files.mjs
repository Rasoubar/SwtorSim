/** Rotations and charts are passed around as files. Whatever such a file contains, the pages may only show it. */
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { HOSTILE, loadPage, poisoned, runTests, runsCode } from "./page_harness.mjs";

const COMPARE = { name: "Voltage", value: 2, comparison: "lt" };
const STACKS = ["Harnessed Darkness", 3, "eq"];
const RULES = {
  caster_has_buff: ["Energize", "Voltage"],
  caster_does_not_have_buff: "Stealth",
  caster_buff_stacks: STACKS,
  caster_buff_remaining: COMPARE,
  target_has_debuff: "Taunt",
  target_doesnt_have_debuff: ["Taunt", "Trauma"],
  target_debuff_stacks: STACKS,
  target_debuff_remaining: COMPARE,
  target_hp_pct: { pct: 0.3, comparison: "lte", bypass_if_buff_active: "Reaper's Rush" },
  target_hp_below_pct: { pct: 0.3, bypass_if_buff_active: "Reaper's Rush" },
  target_hp_above_pct: 0.4,
  caster_energy: { value: 20, comparison: "lt" },
  caster_energy_above: 6,
  caster_energy_below: 10,
  proc_cooldown: COMPARE,
  proc_cooldown_above: COMPARE,
  ability_cooldown: COMPARE,
  ability_cooldown_above: COMPARE,
  ability_cooldown_under: COMPARE,
  ability_charges: COMPARE,
};
const TIMING = {
  lead_time: 0.3,
  clip: { channel_min_ticks: 2, channel_min_seconds: 1.5, rules: { caster_has_buff: "Voltage" } },
  stop: { after_ticks: 3, after_seconds: 1, after_gcds: 2, rules: { caster_has_buff: "Voltage" } },
};
const ROTATION = {
  steps: [
    { type: "fixed", ability_id: "discharge", ...TIMING },
    { type: "loop_anchor" },
    { type: "optional", ability_id: "maul", rules: RULES, ...TIMING },
    { type: "priority_block", name: "Fillers", lead_time: 0.2, pool: [{ ability_id: "thrash", rules: RULES, ...TIMING }] },
  ],
  pre_combat: [
    { ability: "stealth", target: "self", wait_for_cooldown: true, max_wait: 5 },
    { swap_tactical: "itm.tactical.x" },
    { wait: 1.5 },
    { wait_until: RULES, max_wait: 10 },
  ],
  weave: [{ ability_id: "recklessness", rules: RULES, ...TIMING }],
  pull_conditions: RULES,
  pull_max_wait: 30,
  default_lead_time: 0.1,
  warnings: ["Step #1: unknown step type 'x'."],
};
const CHART = {
  spec_name: "Hatred Assassin",
  faction: "imp",
  show_build: true,
  show_notes: true,
  build_info: { tactical: "T", implants: ["A / B", "C"], tree_choices: [{ level: 23, name: "Ruin" }] },
  notes: ["1: Use {Maul}"],
  phases: [{
    phase_name: "Opener",
    grid_title: "Title",
    display_mode: "grid_h",
    grid_data: [["Maul/Thrash+Recklessness^1", "M1"]],
    priority_sections: [["M1 Priority", [["1.", "Maul+Stealth^2", "with {Maul}"], ["2.", "", "Text only"]]]],
  }],
};

const read = (rel) => readFileSync(new URL(`../${rel}`, import.meta.url), "utf8");
const builder = (globals) => loadPage("rotation_builder_ui.html", ["rotation_rule_form.js"], globals);

function chart() {
  const page = loadPage("rotation_chart_ui.html");
  page.run("state.catalog = { disciplines: [], icon_index: {}, all_tacticals: [], all_implants: [] }");
  return page;
}

/** Loads every poisoned copy of `data` with `show(copy)` and lists the fields that ended up running code. */
function unsafeFields(page, data, show) {
  const unsafe = new Set();
  for (const [field, copy] of poisoned(data)) {
    page.html.length = 0;
    show(copy);
    assert.ok(page.html.length, "nothing was drawn");
    if (runsCode(page.html.join("\n")).length) unsafe.add(field);
  }
  return [...unsafe];
}

await runTests({
  "the check itself notices text that would run"() {
    const spots = [(t) => `<b>${t}</b>`, (t) => `<i title="${t}">x</i>`, (t) => `<i title='${t}'>x</i>`, (t) => `<i onclick="go('${t}')">x</i>`, (t) => `<a href="${t}">x</a>`];
    for (const spot of spots) assert.ok(HOSTILE.some((text) => runsCode(spot(text)).length), spot("..."));
    assert.deepEqual(runsCode(`<b title="&lt;img onerror=RUN()&gt;" onclick="go('\\');RUN()')">&lt;img src=x onerror=RUN()&gt;</b>`), []);
  },

  "Rotation Builder: no field of a rotation can run code"() {
    const page = builder();
    const unsafe = unsafeFields(page, ROTATION, (data) => {
      for (const editing of [false, true]) {
        page.run("applyLoadedRotation(DATA); timingEditMode = clipEditMode = stopEditMode = EDITING; renderTimeline()", { DATA: data, EDITING: editing });
        for (const tab of ["lint", "preview", "json"]) page.run("rightTab = TAB; renderRightPanel()", { TAB: tab });
      }
    });
    assert.deepEqual(unsafe, []);
  },

  "Rotation Map: no field of a rotation can run code"() {
    const source = builder();
    const page = loadPage("rotation_map_ui.html", ["rotation_rule_form.js"], { BroadcastChannel: class { postMessage() {} } });
    const unsafe = unsafeFields(page, ROTATION, (data) => {
      const message = source.run("applyLoadedRotation(DATA); vizMapPayload()", { DATA: data });
      page.run("channel.onmessage({ data: MESSAGE })", { MESSAGE: structuredClone(message) });
    });
    assert.deepEqual(unsafe, []);
  },

  "Cast Timeline: no field of a rotation can run code"() {
    const page = loadPage("rotation_timeline_ui.html", [], { BroadcastChannel: class { postMessage() {} } });
    const casts = [1, 2, 3].map((n) => ({ ability: "Maul", slug: "maul", step_index: n, step_label: "Maul", time: n, combat_time: n, damage: 10, phase: "loop" }));
    const state = { rotation: ROTATION.steps, names: { maul: "Maul" }, slugs: { maul: "maul" }, icons: { maul: "abl_maul" }, loadoutLabel: "Hatred" };
    const unsafe = unsafeFields(page, state, (data) => {
      for (const selected of [1, 2, 3]) page.run("channel.onmessage({ data: MESSAGE })", { MESSAGE: { ...data, type: "state", selected, result: { duration: 5, dps: 10, total_damage: 30, casts } } });
    });
    assert.deepEqual(unsafe, []);
  },

  "Rotation Chart: no field of a chart can run code"() {
    const page = chart();
    assert.deepEqual(unsafeFields(page, CHART, (data) => page.run("applyLoadedSpec(DATA)", { DATA: data })), []);
  },

  "Rotation Chart: a damaged file loads as an ordinary chart"() {
    const page = chart();
    const load = (data) => JSON.parse(page.run("applyLoadedSpec(DATA); JSON.stringify(state.spec)", { DATA: data }));
    const empty = load({});
    assert.deepEqual(load({ faction: {}, phases: "x", notes: 5, build_info: [] }), empty);
    const spec = load({ notes: [{}, 7], build_info: { tree_choices: [{ level: "<b>", name: [] }, "Ruin"] }, phases: [null, { grid_data: [null, ["Maul", {}]], priority_sections: [null, ["List", [null, ["1."]]]] }] });
    assert.deepEqual(spec.notes, ["", "7"]);
    assert.deepEqual(spec.build_info.tree_choices, [{ level: "", name: "" }, { level: "", name: "Ruin" }]);
    assert.deepEqual(spec.phases, [
      { phase_name: "", grid_title: "", grid_data: [], priority_sections: [] },
      { phase_name: "", grid_title: "", grid_data: [[], ["Maul", ""]], priority_sections: [["", []], ["List", [["", "", ""], ["1.", "", ""]]]] },
    ]);
  },

  "Rotation Chart: the shipped presets load unchanged"() {
    const page = chart();
    const files = readdirSync(new URL("../data/chart_presets/", import.meta.url)).filter((name) => name !== "index.json");
    assert.ok(files.length);
    for (const file of files) {
      const preset = JSON.parse(read(`data/chart_presets/${file}`));
      page.run("applyLoadedSpec(DATA)", { DATA: preset });
      assert.deepEqual(JSON.parse(page.run("JSON.stringify(state.spec)")), preset, file);
    }
  },

  "Combat Simulator: the rotation name in the run history is shown as text"() {
    const page = loadPage("simulator_ui.html");
    for (const label of HOSTILE) {
      const run = { mode: "TEST", class_name: "Assassin", spec: "Hatred", dummy_hp: 6500000, dps: 50000, overall_crit_pct: 40, _timestamp: "12:00", _rotationLabel: label };
      page.html.length = 0;
      page.run("RUN_HISTORY = [RUN]; renderHistoryAndComparison()", { RUN: run });
      assert.ok(page.html.join().includes("Assassin / Hatred"));
      assert.deepEqual(runsCode(page.html.join("\n")), [], label);
    }
  },

  async "imported files and edited JSON go through the engine's check first"() {
    const sent = [];
    const checked = { steps: [{ type: "fixed", ability_id: "checked" }], warnings: [] };
    const page = builder({ fetch: async (url, options) => (sent.push([url, JSON.parse(options.body).content]), { json: async () => structuredClone(checked) }) });
    const raw = [{ type: "fixed", ability_id: "raw" }];

    page.run("handleLocalFileImport({ target: { files: [FILE] } })", { FILE: { name: "a.json", text: JSON.stringify(raw) } });
    await new Promise(setImmediate);
    assert.deepEqual(JSON.parse(page.run("JSON.stringify(rotationSteps)")), checked.steps);

    page.run("rotationSteps = []");
    page.element("rawJsonEditor").value = JSON.stringify({ sequence: raw });
    await page.run("applyEditedJson()");
    assert.deepEqual(JSON.parse(page.run("JSON.stringify(rotationSteps)")), checked.steps);
    assert.deepEqual(sent, [["/api/rotation/parse", raw], ["/api/rotation/parse", { sequence: raw }]]);

    page.element("rawJsonEditor").value = '{"not": "a rotation"}';
    await page.run("applyEditedJson()");
    assert.equal(sent.length, 2);
    assert.match(page.element("toastBanner").textContent, /must be an array of steps/);
  },

  async "hosted site: an imported rotation is stored as the engine's check returned it, inside its own folder"() {
    let answer = { content: '["checked"]', warnings: ["changed"] };
    const Worker = class {
      postMessage({ id, action }) {
        const reply = action === "INIT" ? { type: "READY" } : { id, result: action === "CHECK_ROTATION_FILE" ? answer : {} };
        setImmediate(() => this.onmessage({ data: reply }));
      }
    };
    const stored = {};
    const localStorage = { getItem: (key) => stored[key] ?? null, setItem: (key, value) => void (stored[key] = value), removeItem: (key) => delete stored[key] };
    const page = loadPage("rotation_map_ui.html", ["web/pyodide_client.js"], {
      Worker, localStorage, Response,
      fetch: async () => new Response("{}", { status: 404 }), // no shared presets here
    });
    const send = async (body) => {
      const response = await page.run("fetch('/api/custom_file/import', { method: 'POST', body: BODY })", { BODY: JSON.stringify(body) });
      return [response.status, await response.json()];
    };
    const file = { category: "rotations", filename: "../a.json", class_folder: "../..", spec_folder: "x/hatred", content: ["raw"] };

    assert.deepEqual(await send(file), [200, { ok: true, path: "data/rotations/custom/a.json", filename: "a.json", warnings: ["changed"] }]);
    assert.deepEqual(JSON.parse(stored.swtor_custom_files), { "data/rotations/custom/a.json": '["checked"]' });

    answer = { error: "not a rotation" };
    assert.deepEqual(await send({ ...file, filename: "b.json" }), [400, { error: "not a rotation" }]);
    assert.deepEqual(Object.keys(JSON.parse(stored.swtor_custom_files)), ["data/rotations/custom/a.json"]);
  },
});
