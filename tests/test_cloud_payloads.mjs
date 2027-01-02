/** Leaderboard payload checks: nothing a submitter types may reach another user's browser as markup. */
import assert from "node:assert/strict";
import fs from "node:fs";
import { cleanRotation, cleanRunConfig } from "../functions/_lib/payload_schema.js";
import * as entries from "../functions/api/leaderboard/entries.js";
import * as entry from "../functions/api/leaderboard/entries/[id].js";
import { MOD, ROOT, USER_A, call, makeEnv, readText, runTests, submission } from "./cloud_harness.mjs";

const MARK = '<img src=x onerror="alert(1)">';
const post = (env, body, user = USER_A) => call(entries.onRequestPost, env, { method: "POST", user, body });
const step = (extra) => ({ steps: [{ type: "optional", ability_id: "thrash", ...extra }] });

/** Every variant of `value` with one string or number leaf replaced by the marker. */
function* poisoned(value) {
  if (typeof value === "string" || typeof value === "number") yield MARK;
  else if (Array.isArray(value)) {
    for (const [i, item] of value.entries()) for (const bad of poisoned(item)) yield value.with(i, bad);
  } else if (value && typeof value === "object") {
    for (const [k, item] of Object.entries(value)) for (const bad of poisoned(item)) yield { ...value, [k]: bad };
  }
}

const FULL_ROTATION = {
  pre_combat: [
    { ability: "recklessness", target: "self", wait_for_cooldown: true, max_wait: 5 },
    { swap_tactical: "itm.tac.x" },
    { wait: 1.5 },
    { wait_until: { caster_has_buff: "Stealth" }, max_wait: 3 },
  ],
  pull_conditions: { ability_cooldown: { name: "Death Field", value: 1, comparison: "lt" } },
  pull_max_wait: 60,
  default_lead_time: 0.2,
  weave: [{ ability_id: "recklessness", rules: { caster_energy: { value: 30, comparison: "gte" } }, lead_time: 0.1 }],
  steps: [
    { type: "fixed", ability_id: "thrash", lead_time: 0.1, clip: { channel_min_ticks: 2, channel_min_seconds: 1.5 } },
    { type: "loop_anchor" },
    { type: "optional", ability_id: "a", rules: { target_hp_above_pct: 0.3, target_hp_below_pct: 0.9 }, stop: { after_ticks: 2, rules: { caster_energy_above: 10 } } },
    {
      type: "priority_block",
      name: "HP < 30%",
      pool: [
        { ability_id: "b", rules: { all: [{ caster_buff_stacks: ["Static Charge", 3, "gte"] }, { target_debuff_stacks: { name: "X", stacks: 1 } }] } },
        { ability_id: "c", rules: { target_hp_pct: { pct: 0.3, comparison: "lte", bypass_if_buff_active: "Y" } } },
      ],
    },
  ],
};

await runTests({
  "every text and number field of a rotation refuses or neutralizes markup"() {
    cleanRotation(FULL_ROTATION);
    let count = 0;
    for (const bad of poisoned(FULL_ROTATION)) {
      count += 1;
      try {
        assert.doesNotMatch(JSON.stringify(cleanRotation(bad)), /[<>`]|\\"/);
      } catch (err) {
        if (err.name === "AssertionError") throw err;
      }
    }
    assert.ok(count >= 40, `only ${count} fields were tried`);
  },
  "block titles stay readable"() {
    assert.equal(cleanRotation(FULL_ROTATION).steps[3].name, "HP \u2039 30%");
  },
  "unknown rules, step types and extra fields are refused"() {
    for (const bad of [
      step({ rules: { [MARK]: 1 } }),
      step({ rules: { constructor: 1 } }),
      step({ rules: { list: [], logic: {} } }),
      step({ rules: { caster_energy: { value: 1, [MARK]: 1 } } }),
      step({ html: MARK }),
      { steps: [{ type: MARK }] },
      { steps: [] },
      [],
    ]) assert.throws(() => cleanRotation(bad));
  },
  "extra blocks and optional priority blocks are kept as they are"() {
    const fixed = { type: "fixed", ability_id: "thrash" };
    const rotation = {
      steps: [
        fixed,
        { type: "loop_anchor" },
        { type: "opener_return" },
        { type: "block_enter", block: "Execute", used: "maul", rules: { target_hp_below_pct: 30 } },
        { type: "priority_block", name: "Filler", pool: [{ ability_id: "maul", rules: {} }], optional: true },
        { type: "block_return", block: "Execute" },
      ],
      blocks: [{ name: "Execute", steps: [fixed], leave: { used: "maul", rules: { caster_has_buff: "Dark Embrace" } } }],
    };
    assert.deepEqual(cleanRotation(rotation), rotation);
    const withBlock = (block) => ({ steps: [fixed], blocks: [block] });
    for (const bad of [
      { steps: [fixed], blocks: MARK },
      { steps: [{ type: "block_enter", block: "A", html: MARK }] },
      { steps: [fixed], blocks: [{ name: "A", steps: [] }, { name: "A", steps: [] }] },
      withBlock({ name: "", steps: [fixed] }),
      withBlock({ name: "A", steps: [{ type: "loop_anchor" }] }),
      withBlock({ name: "A", steps: [fixed], html: MARK }),
      withBlock({ name: "A", steps: [fixed], leave: { rules: { [MARK]: 1 } } }),
      withBlock({ name: "A", steps: [{ type: "fixed", ability_id: MARK }] }),
      withBlock({ name: "A", steps: Array(300).fill(fixed) }),
    ]) assert.throws(() => cleanRotation(bad));
    for (const bad of poisoned(rotation)) {
      let clean = "";
      try { clean = JSON.stringify(cleanRotation(bad)); } catch (_e) { /* refused */ }
      assert.doesNotMatch(clean, /[<>`]|\\"/);
    }
  },
  async "an ability of another class inside a block is refused"() {
    const steps = [{ type: "fixed", ability_id: "thrash" }, { type: "block_enter", block: "A" }];
    const send = (ability_id) => post(makeEnv(), submission({ rotation: { steps, blocks: [{ name: "A", steps: [{ type: "fixed", ability_id }] }] } }));
    assert.equal((await send("thrash")).status, 201);
    assert.equal((await send("rail_shot")).status, 400);
  },
  "all shipped rotations are accepted without losing a step or rule"() {
    const dir = new URL("data/rotations/", ROOT);
    const files = fs.readdirSync(dir, { recursive: true }).filter((f) => f.endsWith(".json"));
    assert.ok(files.length > 15);
    for (const file of files) {
      const raw = JSON.parse(readText(`data/rotations/${file.replaceAll("\\", "/")}`).replace(/^\uFEFF/, ""));
      const steps = Array.isArray(raw) ? raw : raw.sequence || raw.steps;
      const clean = cleanRotation(Array.isArray(raw) ? { steps: raw } : raw);
      assert.equal(clean.steps.length, steps.length, file);
      steps.forEach((s, i) => {
        if (s.type === "optional") assert.deepEqual(clean.steps[i].rules, s.rules ?? {}, file);
        if (s.type === "priority_block") {
          assert.deepEqual(clean.steps[i].pool.map((r) => r.rules), s.pool.map((r) => r.rules ?? {}), file);
        }
      });
    }
  },
  "run configs keep known fields only"() {
    const clean = cleanRunConfig({ ...submission().run_config, extra: MARK, notes: MARK });
    assert.equal(clean.spec, "Hatred");
    assert.doesNotMatch(JSON.stringify(clean), /</);
    assert.throws(() => cleanRunConfig({ spec: MARK }));
    assert.throws(() => cleanRunConfig({ apm: MARK }));
  },
  async "a hidden 'sequence' cannot replace the checked 'steps'"() {
    const env = makeEnv();
    const good = [{ type: "fixed", ability_id: "thrash" }];
    const other = [{ type: "fixed", ability_id: "lacerate" }];
    const bad = await post(env, submission({ rotation: { steps: good, sequence: step({ rules: { target_hp_above_pct: MARK } }).steps } }));
    assert.equal(bad.status, 400);
    const ok = await post(env, submission({ rotation: { steps: good, sequence: other } }));
    assert.equal(ok.status, 201);
    const stored = JSON.parse(env.sqlite.prepare("SELECT rotation_json FROM dps_leaderboard").get().rotation_json);
    assert.deepEqual(stored, { steps: other });
  },
  async "submissions are stored rebuilt and bad bodies get a 400"() {
    const env = makeEnv();
    const steps = [{ type: "fixed", ability_id: "thrash" }];
    const res = await post(env, submission({ rotation: { path: "data/rotations/custom/x.json", steps, warnings: [MARK] } }));
    assert.equal(res.status, 201, JSON.stringify(res.data));
    const row = env.sqlite.prepare("SELECT * FROM dps_leaderboard").get();
    assert.deepEqual(JSON.parse(row.rotation_json), { steps });
    for (const body of [null, [], submission({ discipline: "constructor" }), submission({ stats: { Mastery: MARK } })]) {
      assert.equal((await post(env, body)).status, 400);
    }
  },
  async "entries stored before the check are returned without their payload"() {
    const env = makeEnv();
    const { data } = await post(env, submission(), MOD);
    env.sqlite.prepare("UPDATE dps_leaderboard SET rotation_json = ?").run(JSON.stringify(step({ rules: { target_hp_above_pct: MARK } })));
    const one = await call(entry.onRequestGet, env, { params: { id: data.id } });
    assert.equal(one.status, 200);
    assert.equal(one.data.entry.rotation_json, null);
    const list = await call(entries.onRequestGet, env, { path: "/?include_payloads=true" });
    assert.equal(list.data.entries.length, 1);
    assert.doesNotMatch(JSON.stringify(list.data), /onerror/);
  },
  "the builder escapes the target-HP rule pills"() {
    const html = readText("tools/rotation_builder_ui.html").replaceAll("\r\n", "\n");
    const grab = (name) => html.match(new RegExp(`^function ${name}\\([\\s\\S]*?^}`, "m"))[0];
    const pill = new Function(`${["escapeHtml", "comparisonHtml", "formatRulePillText"].map(grab).join("\n")}; return formatRulePillText;`)();
    const keys = Object.keys(JSON.parse(readText("functions/_lib/leaderboard_rules.generated.js").replace(/^[\s\S]*?=/, "").replace(/;\s*$/, "")).rotation_rules);
    for (const key of keys) {
      for (const val of [MARK, [MARK, MARK, MARK], { name: MARK, value: MARK, pct: MARK, comparison: MARK, bypass_if_buff_active: MARK, stacks: MARK }]) {
        assert.doesNotMatch(pill(key, val), /<img/, key);
      }
    }
  },
});
