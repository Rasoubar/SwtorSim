/** The presets page: what it says about two versions of a preset, and that shared text stays text. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { loadPage, runTests } from "./page_harness.mjs";

const page = loadPage("presets_ui.html");
const plain = (value) => JSON.parse(JSON.stringify(value));
const json = (rel) => JSON.parse(readFileSync(new URL(`../${rel}`, import.meta.url), "utf8").replace(/^\uFEFF/, ""));

const CONFIG = json("data/run_config/Hatred.json");
const ROTATION = json(CONFIG.rotation_path);
const GEAR = {
  tacticals: [{ name: "Quick Escalation", fqn: CONFIG.tactical_fqn }, { name: "Other", fqn: "abl.itm.tactical.other" }],
  legendaries: CONFIG.legendary_fqns.map((fqn, i) => ({ name: `Implant ${i + 1}`, fqn })),
  skill_tree: { 23: { 1: [{ name: "First" }], 2: [{ name: "Second" }] } },
};
/** A setup as SwtorPresets.read gives it, after `change(config, stats)`. */
function setup(change = () => {}, rotation = ROTATION) {
  const content = structuredClone({ run_config: CONFIG, rotation, stats: json(CONFIG.stats_path) });
  change(content.run_config, content.stats);
  return { content, warnings: [], checked_rotation: structuredClone(rotation), gear: GEAR };
}
const compare = (now, next) => plain(page.run("compareSetups(A, B, {})", { A: now, B: next }));
const row = (result, label) => result.rows.find(([name]) => name === label);
const steps = Array.isArray(ROTATION) ? ROTATION : ROTATION.sequence;

await runTests({
  "the same setup has no differences"() {
    const result = compare(setup(), setup());
    assert.deepEqual(result.rows, []);
    assert.ok(result.same.includes("rotation") && result.same.includes("fight settings"));
  },
  "a setting that only names the usual value is no difference"() {
    assert.deepEqual(compare(setup(), setup((c) => Object.assign(c, { unlock_delay: 0.2, enable_channel_early_end: true, player_max_health: 700000, target_end_hp_pct: 0 }))).rows, []);
  },
  "the full list of dummy debuffs is the same as none named"() {
    const all = ["a", "b", "c", "d", "e", "f", "g"];
    assert.deepEqual(compare(setup(), setup((c) => { c.training_dummy_debuffs = all; })).rows, []);
    assert.equal(row(compare(setup(), setup((c) => { c.training_dummy_debuffs = ["a"]; })), "Fight settings")[1], "Training dummy debuffs: all");
  },
  "gear, skill tree, stats, weapons and fight settings are named"() {
    const result = compare(setup(), setup((config, stats) => {
      config.tactical_fqn = "abl.itm.tactical.other";
      config.choices["23"] = 1;
      config.main_hand = { min: 1, max: 2 };
      config.dummy_hp = 6500000;
      stats.Mastery = 100;
    }));
    assert.deepEqual(row(result, "Tactical"), ["Tactical", "Quick Escalation", "Other"]);
    assert.deepEqual(row(result, "Skill tree"), ["Skill tree", "23: Second", "23: First"]);
    assert.equal(row(result, "Weapon damage")[2], "1-2 / none");
    assert.deepEqual(row(result, "Fight settings"), ["Fight settings", "Dummy HP: 10,000,000", "Dummy HP: 6,500,000"]);
    assert.match(row(result, "Stats")[2], /^Mastery 100$/);
    assert.equal(result.rows.length, 5);
  },
  "the order of implants and relics does not matter"() {
    assert.deepEqual(compare(setup(), setup((c) => { c.legendary_fqns.reverse(); c.relic_fqns.reverse(); })).rows, []);
  },
  "changed rotation steps are counted once"() {
    const extra = { type: "fixed", ability_id: "thrash" };
    const now = setup(undefined, { sequence: steps });
    const count = (sequence, more = {}) => row(compare(now, setup(undefined, { sequence, ...more })), "Rotation")?.[2];
    assert.equal(count([extra, ...steps]), `${steps.length + 1} steps (1 changed)`);
    assert.equal(count([extra, ...steps.slice(1)]), `${steps.length} steps (1 changed)`);
    assert.equal(count(steps, { weave: [extra] }), `${steps.length} steps (use on cooldown)`);
    assert.equal(count(steps, { blocks: [{ name: "X", steps: [extra] }] }), `${steps.length + 2} steps (2 changed)`);
    assert.equal(count(steps, { notes: "only a remark" }), undefined);
  },
  "a DPS difference within the margin has no winner"() {
    const verdict = (now, next) => plain(page.run("dpsVerdict(A, B)", { A: now, B: next }));
    assert.match(verdict({ dps: 50000, margin: 200 }, { dps: 50100, margin: 200 })[0], /\+0\.2%, too close to call/);
    assert.deepEqual(verdict({ dps: 50000, margin: 200 }, { dps: 51000, margin: 200 }), ["51,000 ± 200 (+2.0%)", "good"]);
    assert.equal(verdict({ dps: 50000, margin: 200 }, { dps: 49000, margin: 200 })[1], "warn");
    assert.equal(verdict(null, { dps: 50000, margin: 200 })[0], "50,000 ± 200");
  },
  "presets of one discipline stay together, the built-in one first"() {
    const preset = (name, spec, cls, built_in = false) => ({ name, spec, class: cls, built_in });
    const all = [preset("A Hatred", "Hatred", "Assassin"), preset("Hatred", "Hatred", "Assassin", true), preset("Deception", "Deception", "Assassin", true), preset("Old", "", ""), preset("Rage", "Rage", "Juggernaut", true)];
    const grouped = plain(page.run("groups(A, B)", { A: all, B: "" }));
    assert.deepEqual(grouped.map(([name, list]) => [name, list.map((p) => p.name)]), [["Assassin", ["Deception", "Hatred", "A Hatred"]], ["Juggernaut", ["Rage"]], ["Deleted", ["Old"]]]);
    assert.equal(page.run("groups(A, B)", { A: all, B: "assassin" }).length, 1);
  },
  "the page never builds HTML from text"() {
    const source = readFileSync(new URL("../tools/presets_ui.html", import.meta.url), "utf8");
    assert.doesNotMatch(source, /innerHTML|outerHTML|insertAdjacentHTML|document\.write/);
  },
});
