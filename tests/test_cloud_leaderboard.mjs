/**
 * Which runs the leaderboard takes. Uses the simulator page's own code to submit to the real server code, so that the two
 * cannot ask for different things.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import { LEADERBOARD_RULES as RULES } from "../functions/_lib/leaderboard_rules.generated.js";
import { VALID_DISCIPLINES } from "../functions/_lib/security.js";
import * as entries from "../functions/api/leaderboard/entries.js";
import { MOD, ROOT, USER_A, call, makeEnv, preset, readText, runTests, submission } from "./cloud_harness.mjs";
import { loadPage } from "./page_harness.mjs";

// What a player has to change in these shipped setups first
const CHANGES = {
  Darkness: { incoming_attack_interval: 0 },
  Immortal: { incoming_attack_interval: 0 },
  Bodyguard: { target_states: [] },
};
const PRESETS = fs.readdirSync(new URL("data/run_config/", ROOT)).filter((f) => f.endsWith(".json")).map((f) => f.slice(0, -5));
const plain = (value) => JSON.parse(JSON.stringify(value)); // objects made inside the page have their own prototypes
const post = (body, env = makeEnv(), user = USER_A) => call(entries.onRequestPost, env, { method: "POST", user, body });

/** The simulator page, signed in, with its leaderboard requests answered by the server code. */
function simulator(env) {
  const sent = [];
  const alerts = [];
  const page = loadPage("simulator_ui.html", [], {
    confirm: () => true,
    prompt: () => "",
    open() {},
    alert: (text) => alerts.push(text),
    async fetch(url, options) {
      const json = (status, data) => ({ ok: status < 400, status, headers: new Headers({ "Content-Type": "application/json" }), json: async () => data });
      if (url === "/api/auth/me") return json(200, { signed_in: true, user: { username: "Alice" } });
      assert.equal(url, "/api/leaderboard/entries");
      const { rotation, ...rest } = JSON.parse(options.body);
      sent.push({ ...rest, rotation });
      const res = await post(sent.at(-1), env);
      return json(res.status, res.data);
    },
  });
  page.element("submitLeaderboardBtn").textContent = "Submit to Leaderboard";
  page.run("document.querySelector = (selector) => (selector === '.brand-patch-sub' ? LABEL : null)", { LABEL: { textContent: `Patch ${RULES.patch}` } });
  return { page, sent, alerts };
}

/** What the page holds after a finished batch of a shipped setup. */
function finishedRun(page, name, settings = {}, result = {}) {
  const { config, stats, rotation } = preset(name);
  const _simPayload = { ...plain(page.run("buildPayloadFromForm()")), ...config, stats_override: stats, dummy_hp: 6500000, iterations: 1000, ...settings };
  const spec = RULES.disciplines[config.spec.toLowerCase().replaceAll(" ", "_")];
  return {
    mode: "BATCH", iterations: 1000, dps: 50000.4, duration: 130.52, apm: 45.5, class_name: spec.class_name, spec: spec.spec,
    _simPayload, _rotation: rotation, ...result,
  };
}

const eligibility = (page, RUN) => plain(page.run("getLeaderboardEligibility(RUN)", { RUN }));

await runTests({
  async "every shipped setup can be submitted from the simulator, and is stored with all its settings"() {
    // Not stored: the player's file names, values the page sends twice, and what only matters when attacked.
    const left = ["env", "pts", "class", "mode", "stats_path", "stats_override", "rotation_path", "choices_override"];
    left.push("incoming_avoid_chance", "incoming_shield_chance", "off_hand");
    let count = 0;
    for (const name of PRESETS) {
      const env = makeEnv();
      const { page, sent, alerts } = simulator(env);
      const run = finishedRun(page, name, CHANGES[name]);
      if (!run._rotation.steps) continue; // Shieldtech names no rotation
      if (CHANGES[name]) assert.equal(eligibility(page, finishedRun(page, name)).ok, false, name);
      await page.run("ACTIVE_RESULT = RUN; openLeaderboardSubmit()", { RUN: run });
      assert.deepEqual(alerts, [], name);
      assert.doesNotMatch(JSON.stringify(sent), /rotation_path|stats_path/);
      const row = env.sqlite.prepare("SELECT * FROM dps_leaderboard").get();
      const stored = JSON.parse(row.run_config_json);
      for (const key of Object.keys(run._simPayload)) {
        if (!left.includes(key) && run._simPayload[key] !== undefined) assert.deepEqual(stored[key], run._simPayload[key], `${name}: ${key}`);
      }
      assert.deepEqual(stored.off_hand ?? null, run._simPayload.off_hand, name);
      assert.deepEqual(JSON.parse(row.stats_json), run._simPayload.stats_override, name);
      assert.deepEqual([row.dps, row.duration_sec, row.dummy_hp, row.iterations], [50000.4, 130.52, 6500000, 1000]);
      count += 1;
    }
    assert.ok(count >= 23, `only ${count} setups were submitted`);
  },

  "the stored settings have the names the engine reads"() {
    const engine = readText("src/swtorsim/run_config.py");
    const { run_config: config } = submission();
    const RESULTS = ["apm", "class_name", "spec"]; // a result; and the engine takes class and spec from the spec file
    const env = makeEnv();
    return post(submission(), env).then(() => {
      const stored = JSON.parse(env.sqlite.prepare("SELECT run_config_json FROM dps_leaderboard").get().run_config_json);
      assert.ok(Object.keys(stored).length > 20);
      for (const key of Object.keys(stored)) {
        if (RESULTS.includes(key)) continue;
        assert.ok(engine.includes(`"${key}"`), `${key} is not read by the engine`);
        assert.deepEqual(stored[key], config[key], key);
      }
    });
  },

  async "page and server refuse the same settings"() {
    const { page } = simulator(makeEnv());
    const other = { environment: "pts", level: 80, gcd_stall: 0, target_start_hp_pct: 90, target_end_hp_pct: 30 };
    const checks = Object.entries(RULES.fight_rules.settings).map(([key, value]) => [key, other[key] ?? (typeof value === "boolean" ? !value : value + 5)]);
    checks.push(["dummy_hp", 6000001], ["duration", 15], ["combat_distance", 36], ["target_states", ["burn"]]);
    checks.push(["starting_buffs", { Recklessness: 1 }], ["main_hand", { min: 0, max: 0 }]);
    for (const [key, value] of checks) {
      const { ok, reason } = eligibility(page, finishedRun(page, "Hatred", { [key]: value }));
      assert.equal(ok, false, `the page accepts ${key} = ${value}`);
      assert.equal(reason.split("\n").length, 2, reason); // names the one thing to change
      const { status } = await post(submission({ run_config: { ...submission().run_config, [key]: value } }));
      assert.equal(status, 400, `the server accepts ${key} = ${value}`);
    }
    for (const stat of Object.keys(submission().stats)) {
      const { [stat]: _gone, ...stats } = submission().stats;
      assert.match(eligibility(page, finishedRun(page, "Hatred", { stats_override: stats })).reason, new RegExp(`Fill in ${stat}`));
      assert.equal((await post(submission({ stats }))).status, 400, stat);
    }
    assert.equal(eligibility(page, finishedRun(page, "Hatred")).ok, true);
  },

  "a run that needs several changes is told all of them at once"() {
    const { page } = simulator(makeEnv());
    const run = finishedRun(page, "Hatred", { gcd_stall: 0, level: 80, duration: 15 }, { iterations: 100 });
    assert.deepEqual(eligibility(page, run).reason.split("\n").slice(1), [
      "Char Level must be 85.",
      "GCD Stall must be 15%, as in the presets.",
      "Runs must be at least 1,000.",
      "Max Time must be at least 1,000 seconds.",
    ]);
  },

  "changing the skill tree after a run does not change what the run says it used"() {
    const { page } = simulator(makeEnv());
    const picks = plain(page.run("CURRENT_CHOICES = { 23: 1 }; PAYLOAD = buildPayloadFromForm(); CURRENT_CHOICES[23] = 3; [PAYLOAD.choices, PAYLOAD.choices_override]", { PAYLOAD: null }));
    assert.deepEqual(picks, [{ 23: 1 }, { 23: 1 }]);
  },

  async "entries that cannot come from a leaderboard run are refused"() {
    const refused = async (label, reason, { run_config = {}, ...overrides }) => {
      const res = await post(submission({ ...overrides, run_config: { ...submission().run_config, ...run_config } }), makeEnv(), MOD);
      assert.equal(res.status, 400, `accepted: ${label}`);
      assert.match(res.data.violations.join("\n"), reason, label);
    };
    const spec = (path) => ({ run_config: { spec_path: `data/extractor/${path}.json` } });
    const steps = (...ids) => ({ rotation: { steps: ids.map((ability_id) => ({ type: "fixed", ability_id })) } });
    await refused("a fight cut off after 15 seconds", /does not add up/, { dps: 71600, duration_sec: 15 });
    await refused("more damage than the dummy has health", /does not add up/, { dps: 250000 });
    await refused("another dummy than the one in the settings", /does not add up/, { run_config: { dummy_hp: 1000000 } });
    await refused("a dummy size nobody else uses", /standard dummy preset/, { run_config: { dummy_hp: 6400000 } });
    await refused("a tank entry with a DPS build", /spec must be Darkness \(got Hatred\)/, { discipline: "darkness" });
    await refused("the spec file of another class", /spec_path must be/, spec("live/disciplines/sniper/marksmanship"));
    await refused("a test server build", /spec_path must be/, spec("pts/disciplines/assassin/hatred"));
    await refused("no spec file", /spec_path must be/, { run_config: { spec_path: "" } });
    await refused("another patch", /reload the simulator/, { patch: "99.9 best" });
    await refused("no stats", /'Mastery' is missing/, { stats: {} });
    await refused("one stat", /'Power' is missing/, { stats: { Mastery: 0 } });
    await refused("no weapon", /weapon damage is missing/, { run_config: { main_hand: null } });
    await refused("an off-hand weapon Assassins cannot use", /Off-hand/, { run_config: { off_hand: { min: 1, max: 2 } } });
    await refused("a skill tree tier left out", /tier 23/, { run_config: { choices: {} } });
    await refused("an ability of another class", /'ambush', which is not a Hatred ability/, steps("thrash", "ambush"));
    await refused("a made-up ability in a priority row", /'zzz'/, { rotation: { steps: [{ type: "priority_block", pool: [{ ability_id: "zzz" }] }] } });
    await refused("a made-up ability before the pull", /'zzz'/, { rotation: { ...steps("thrash").rotation, pre_combat: [{ ability: "zzz" }] } });
    await refused("a made-up weave", /'zzz'/, { rotation: { ...steps("thrash").rotation, weave: [{ ability_id: "zzz" }] } });
    await refused("swapping to a tactical of another class", /Tactical 'zzz'/, { rotation: { ...steps("thrash").rotation, pre_combat: [{ swap_tactical: "zzz" }] } });
    await refused("a debuff that does not exist", /training_dummy_debuffs/, { run_config: { training_dummy_debuffs: ["sundered", "zzz"] } });
    await refused("too many runs", /iterations must be 1000 to 10000/, { run_config: { iterations: 1e15 } });
    await refused("half a run", /iterations must be a whole number/, { run_config: { iterations: 1000.5 } });
    await refused("impossible APM", /apm must be/, { run_config: { apm: 299 } });
    await refused("a negative distance", /combat_distance must be/, { run_config: { combat_distance: -5 } });
    for (const key of ["seed", "duration", "combat_distance", "apm", ...Object.keys(RULES.fight_rules.settings)]) {
      await refused(`${key} not given`, new RegExp(`${key} must be`), { run_config: { [key]: undefined } });
    }
    await refused("half the relics", /relic/i, { run_config: { relic_fqns: ["zzz"] } });
  },

  async "the last hits may overshoot the dummy's health, most of all on the smallest dummy"() {
    // Measured with the shipped setups: up to 25% on the 1M dummy (Engineering), 3.5% at 6.5M.
    for (const [dummy_hp, dps, duration_sec, status] of [
      [1000000, 63351, 18.2, 201], [1000000, 67500, 18.5, 201], [6500000, 58343, 115, 201], [10000000, 58753, 172.3, 201],
      [1000000, 72000, 18.5, 400], [6500000, 63000, 115, 400], [10000000, 57000, 172.3, 400],
    ]) {
      const res = await post(submission({ dps, duration_sec, run_config: { ...submission().run_config, dummy_hp } }));
      assert.equal(res.status, status, `${dps} x ${duration_sec} on ${dummy_hp}: ${JSON.stringify(res.data)}`);
    }
  },

  "the rules know every discipline"() {
    assert.deepEqual(Object.keys(RULES.disciplines).sort(), Object.keys(VALID_DISCIPLINES).sort());
    for (const [id, d] of Object.entries(RULES.disciplines)) {
      assert.equal(d.class_name.toLowerCase(), VALID_DISCIPLINES[id].combat_style, id);
      assert.match(d.spec_path, /^data\/extractor\/live\/disciplines\/[a-z]+\/[a-z_]+\.json$/, id);
      assert.ok(d.abilities.length > 20, id);
      assert.ok(Object.keys(d.skill_tree).length >= 7, id);
    }
  },
});
