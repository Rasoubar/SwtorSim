/** Presets for everyone: the Axiom role from Discord, saving and restoring presets, and what the pages do with them. */
import assert from "node:assert/strict";
import * as auth from "../functions/api/auth/me.js";
import * as axiom from "../functions/api/galactic_axiom/entries.js";
import * as cloud from "../functions/api/cloud/files.js";
import * as leaderboard from "../functions/api/leaderboard/entries.js";
import * as presets from "../functions/api/presets.js";
import { resolveRoles } from "../functions/_lib/roles.js";
import { SHIPPED_PRESETS, STANDARD_FIGHTS } from "../functions/_lib/shipped_presets.generated.js";
import { Browser } from "./cloud_browser.mjs";
import { createSessionToken } from "../functions/_lib/session.js";
import { MOD as ADMIN, ORIGIN, USER_A, USER_B, call, makeEnv, readText, runTests } from "./cloud_harness.mjs";

const VISITOR = { id: "100000000000000003", username: "visitor", global_name: "Visitor" };
const ROLE = "300000000000000001";
const CONFIG = "data/run_config/Hatred.json";
const ROTATION = "data/rotations/assassin/hatred/Hatred_Preset.json";
const readJson = (rel) => JSON.parse(readText(rel).replace(/^\uFEFF/, ""));

function setup() {
  return Object.assign(makeEnv(), { AXIOM_UPLOADERS: `${USER_A.id},${USER_B.id}`, AXIOM_ADMINS: ADMIN.id });
}

/** A shipped preset as the page sends it, with the changes of its stats_override worked in. */
function payload(name = "Hatred") {
  const config = readJson(`data/run_config/${name}.json`);
  return {
    name,
    base_version: 0,
    run_config: config,
    rotation: config.rotation_path ? readJson(config.rotation_path) : { steps: [{ type: "fixed", ability_id: "rail_shot" }] },
    stats: { ...readJson(config.stats_path), ...config.stats_override },
  };
}
const put = (env, user, body) => call(presets.onRequestPut, env, { method: "PUT", user, body });
const restore = (env, user, body) => call(presets.onRequestPost, env, { method: "POST", user, body });
const remove = (env, user, body) => call(presets.onRequestDelete, env, { method: "DELETE", user, body });
/** Uploads a chart image to the Galactic Axiom page; returns the status. */
async function uploadChart(env, user) {
  const form = new FormData();
  const png = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 1, 2, 3, 4]);
  for (const [key, value] of Object.entries({ title: "Opener", discipline: "hatred", file: new Blob([png]) })) form.set(key, value);
  const headers = { Origin: ORIGIN, Cookie: `swtor_session=${await createSessionToken(user, env.SESSION_SECRET)}` };
  return (await axiom.onRequestPost({ env, request: new Request(ORIGIN, { method: "POST", headers, body: form }) })).status;
}
const publicFiles = async (env) => (await call(presets.onRequestGet, env)).data.files;
const list = async (env, user) => (await call(presets.onRequestGet, env, { user, path: "/?list=1" })).data;
const listed = async (env, user, name) => (await list(env, user)).presets.find((p) => p.name === name);

let guilds = 0;
/** A Discord server of its own (the answers are remembered per server); `answer(userId)` is what Discord says. */
async function withDiscord(answer, test) {
  const env = Object.assign(makeEnv(), {
    DISCORD_GUILD_ID: `20000000000000000${++guilds}`, DISCORD_AXIOM_ROLE_ID: ROLE, DISCORD_BOT_TOKEN: "bot-token",
  });
  const calls = [];
  const realFetch = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    calls.push([url, options.headers.Authorization]);
    const [status, body] = answer(url.split("/").pop());
    return new Response(JSON.stringify(body), { status });
  };
  try {
    await test(env, calls);
  } finally {
    globalThis.fetch = realFetch;
  }
}

await runTests({
  async "the Axiom role on Discord gives presets, chart uploads and leaderboard review"() {
    const members = { [USER_A.id]: [200, { roles: ["300000000000000009", ROLE] }], [USER_B.id]: [200, { roles: ["300000000000000009"] }] };
    await withDiscord((id) => members[id] ?? [404, { code: 10007 }], async (env, calls) => {
      const { user } = (await call(auth.onRequestGet, env, { user: USER_A })).data;
      assert.deepEqual([user.is_axiom_uploader, user.is_leaderboard_mod], [true, true]);
      assert.deepEqual(calls[0], [`https://discord.com/api/v10/guilds/${env.DISCORD_GUILD_ID}/members/${USER_A.id}`, "Bot bot-token"]);
      assert.equal((await put(env, USER_A, payload())).status, 200);
      assert.equal(await uploadChart(env, USER_A), 201);
      assert.equal((await call(leaderboard.onRequestGet, env, { user: USER_A, path: "/?status=pending" })).status, 200);
      assert.equal(calls.length, 1, "the answer is remembered");
      for (const other of [USER_B, VISITOR]) {
        const me = (await call(auth.onRequestGet, env, { user: other })).data.user;
        assert.deepEqual([me.is_axiom_uploader, me.is_leaderboard_mod], [false, false]);
        assert.equal((await put(env, other, payload())).status, 403);
        assert.equal(await uploadChart(env, other), 403);
        assert.equal((await call(leaderboard.onRequestGet, env, { user: other, path: "/?status=pending" })).status, 403);
      }
    });
  },
  async "a role that was taken away stops counting after five minutes"() {
    let roles = [ROLE];
    await withDiscord(() => [200, { roles }], async (env) => {
      const now = Date.now();
      assert.equal((await resolveRoles(USER_A.id, env, now)).axiom, true);
      roles = [];
      assert.equal((await resolveRoles(USER_A.id, env, now + 60_000)).axiom, true);
      assert.equal((await resolveRoles(USER_A.id, env, now + 301_000)).axiom, false);
    });
  },
  async "when Discord cannot be asked nobody gets in, and the failure is not remembered"() {
    for (const broken of [[500, {}], [429, {}], [401, {}], [404, { code: 10004 }], [200, {}]]) {
      let answer = broken;
      await withDiscord(() => answer, async (env) => {
        const res = await put(env, USER_A, payload());
        assert.equal(res.status, 503);
        assert.match(res.data.error, /Discord could not be reached/);
        answer = [200, { roles: [ROLE] }];
        assert.equal((await put(env, USER_A, payload())).status, 200);
      });
    }
  },
  async "people on the lists need no Discord server"() {
    const env = setup();
    assert.deepEqual(await resolveRoles(USER_A.id, env), { axiom: true, admin: false, moderator: true, unverified: false });
    assert.deepEqual(await resolveRoles(ADMIN.id, env), { axiom: true, admin: true, moderator: true, unverified: false });
    assert.deepEqual(await resolveRoles(VISITOR.id, env), { axiom: false, admin: false, moderator: false, unverified: false });
  },
  async "every shipped preset can be saved and keeps its meaning"() {
    const env = setup();
    for (const name of Object.keys(SHIPPED_PRESETS)) {
      const sent = payload(name);
      const res = await put(env, USER_A, sent);
      assert.equal(res.status, 200, `${name}: ${res.data.error}`);
      const files = await publicFiles(env);
      const config = JSON.parse(files[`data/run_config/${name}.json`]);
      const { stats_override, stats_path, rotation_path, ...settings } = sent.run_config;
      const { stats_path: newStats, rotation_path: newRotation, ...newSettings } = config;
      assert.deepEqual(newSettings, { ...STANDARD_FIGHTS[settings.spec_path], ...settings }, `${name} already has its standard fight`);
      assert.notEqual(newRotation, rotation_path, "the built-in rotation stays as it is for setups that use it");
      assert.deepEqual(files[newStats] ? JSON.parse(files[newStats]) : readJson(newStats), sent.stats, name);
      if (!stats_override) assert.equal(newStats, stats_path, "unchanged built-in stats are not copied");
      const steps = (r) => (Array.isArray(r) ? r : r.sequence ?? r.steps).map((s) => [s.type ?? "fixed", s.ability_id, s.pool?.map((p) => [p.ability_id, p.rules ?? {}]), s.rules && Object.keys(s.rules).length ? s.rules : undefined]);
      assert.deepEqual(steps(JSON.parse(files[newRotation])), steps(sent.rotation), name);
      for (const key of ["pre_combat", "weave", "pull_conditions", "pull_max_wait", "default_lead_time"]) {
        const value = sent.rotation[key];
        const empty = value === undefined || value === null || (typeof value === "object" && !Object.keys(value).length);
        if (!empty && key !== "weave") assert.deepEqual(JSON.parse(files[newRotation])[key], value, `${name}: ${key}`);
      }
    }
  },
  async "changed stats get their own file and leave the shared build alone"() {
    const env = setup();
    const body = payload();
    body.stats.Mastery += 1;
    await put(env, USER_A, body);
    const files = await publicFiles(env);
    assert.deepEqual(Object.keys(files).sort(), ["data/builds/Hatred_Preset.json", ROTATION, CONFIG].sort());
    assert.equal(JSON.parse(files[CONFIG]).stats_path, "data/builds/Hatred_Preset.json");
  },
  async "only Axiom members can change or look behind the presets"() {
    const env = setup();
    const { version } = (await put(env, USER_A, payload())).data;
    for (const [user, status] of [[null, 401], [VISITOR, 403]]) {
      assert.equal((await put(env, user, payload())).status, status);
      assert.equal((await restore(env, user, { name: "Hatred", base_version: version, restore: version })).status, status);
      assert.equal((await remove(env, user, { name: "Hatred", base_version: version })).status, status);
      assert.equal((await call(presets.onRequestGet, env, { user, path: "/?history=Hatred" })).status, status);
    }
    for (const user of [null, VISITOR]) {
      for (const path of ["/", "/?list=1"]) {
        assert.doesNotMatch(JSON.stringify((await call(presets.onRequestGet, env, { user, path })).data), /Alice|100000000000000001/);
      }
      assert.equal((await list(env, user)).can_edit, false);
    }
    const foreign = new Request(ORIGIN, { method: "PUT", headers: { Origin: "https://evil.example" }, body: "{}" });
    assert.equal((await presets.onRequestPut({ request: foreign, env })).status, 403);
  },
  async "bad presets are refused"() {
    const env = setup();
    const bad = [
      ["name", (b) => { b.name = "../Hatred"; }],
      ["name", (b) => { b.name = "<img>"; }],
      ["another discipline", (b) => { b.name = "Deception"; }],
      ["live game", (b) => { b.name = "Mine"; b.run_config.spec_path = "data/extractor/live/disciplines/assassin/x/../../y.json"; }],
      ["live game", (b) => { b.run_config.environment = "pts"; }],
      ["cannot have: surprise", (b) => { b.run_config.surprise = 1; }],
      ["not allowed", (b) => { b.run_config.tactical_fqn = "<script>"; }],
      ["non-empty", (b) => { b.rotation = { steps: [] }; }],
      ["JSON object", (b) => { delete b.rotation; }],
      ["unknown stat", (b) => { b.stats.Luck = 1; }],
      ["no stats", (b) => { b.stats = {}; }],
      ["starting_buffs", (b) => { b.run_config.starting_buffs = { "<b>": 1 }; }],
    ];
    for (const [reason, change] of bad) {
      const body = payload();
      change(body);
      const res = await put(env, USER_A, body);
      assert.equal(res.status, 400, reason);
      assert.match(res.data.error, new RegExp(reason));
    }
    assert.equal((await put(env, USER_A, { ...payload(), pad: "a".repeat(300_000) })).status, 413);
    assert.deepEqual(await publicFiles(env), {});
  },
  async "a setup that is not possible in the game is refused"() {
    const env = setup();
    const other = readJson("data/run_config/Arsenal.json");
    const bad = [
      ["exceed in-game budget", (b) => { b.stats.Mastery = 99999; }],
      ["Force-Tech Power", (b) => { b.stats["Force-Tech Power"] = 20000; }],
      ["Tactical 'abl.itm.tactical.none' is not legal", (b) => { b.run_config.tactical_fqn = "abl.itm.tactical.none"; }],
      ["Tactical .* is not legal", (b) => { b.run_config.tactical_fqn = other.tactical_fqn; }],
      ["Duplicate Legendary", (b) => { b.run_config.legendary_fqns = Array(2).fill(b.run_config.legendary_fqns[0]); }],
      ["At most 2 Relics", (b) => { b.run_config.relic_fqns.push("abl.itm.relic.onuse.dps_power.scales_with_item_rating"); }],
      ["Main-hand weapon range", (b) => { b.run_config.main_hand = { min: 50000, max: 90000 }; }],
      ["Off-hand weapon damage", (b) => { b.run_config.off_hand = { min: 100, max: 200 }; }],
      ["skill-tree choice '9'", (b) => { b.run_config.choices["23"] = 9; }],
      ["'rail_shot', which is not a Hatred ability", (b) => { b.rotation = { steps: [{ type: "fixed", ability_id: "rail_shot" }] }; }],
    ];
    for (const [reason, change] of bad) {
      const body = payload();
      change(body);
      const res = await put(env, USER_A, body);
      assert.equal(res.status, 400, reason);
      assert.match(res.data.error, new RegExp(reason));
    }
    assert.equal((await put(env, USER_A, { ...payload(), check: true })).status, 200);
    assert.deepEqual(await publicFiles(env), {}, "nothing was saved, not by a check either");
  },
  async "every preset gets the standard fight of its discipline"() {
    const env = setup();
    const easy = payload();
    Object.assign(easy.run_config, {
      dummy_hp: 1000000, target_start_hp_pct: 30, gcd_stall: 0, seed: 7, iterations: 1, incoming_attack_interval: 0.5,
      target_states: ["damage_over_time"], starting_buffs: { "Dark Embrace": 1 }, unlock_delay: 0, duration: 20,
    });
    const check = await put(env, USER_A, { ...easy, check: true });
    assert.equal(check.data.fight.dummy_hp, 10000000);
    await put(env, USER_A, easy);
    const stored = JSON.parse((await publicFiles(env))[CONFIG]);
    for (const [key, value] of Object.entries(STANDARD_FIGHTS[stored.spec_path])) assert.deepEqual(stored[key], value, key);
    assert.equal(stored.combat_distance, 4, "the distance belongs to the rotation");
    assert.equal((await listed(env, VISITOR, "Hatred")).standard_fight, true);
    env.sqlite.exec("UPDATE shared_presets SET files_json = replace(files_json, '10000000', '2500000')");
    assert.equal((await listed(env, VISITOR, "Hatred")).standard_fight, false, "saved before the rule, or the standard has changed since");
    easy.run_config.combat_distance = 60;
    assert.match((await put(env, USER_A, { ...easy, name: "Far" })).data.error, /Combat Distance/);
  },
  "both factions have a standard fight for every discipline, and twins have the same one"() {
    const fight = (path) => STANDARD_FIGHTS[`data/extractor/live/disciplines/${path}.json`];
    assert.equal(Object.keys(STANDARD_FIGHTS).length, 48);
    assert.deepEqual(fight("shadow/balance") ?? fight("shadow/serenity"), fight("assassin/hatred"));
    assert.deepEqual([fight("guardian/defense").incoming_attack_interval, fight("guardian/defense").dummy_hp], [1.5, 6000000]);
    assert.deepEqual(fight("commando/combat_medic").target_states, ["damage_over_time"]);
  },
  async "a stored preset that is not possible any more is marked and cannot be restored"() {
    const env = setup();
    const first = (await put(env, USER_A, payload())).data.version;
    assert.deepEqual((await listed(env, USER_A, "Hatred")).problems, []);
    const files = JSON.parse(env.sqlite.prepare("SELECT files_json FROM shared_presets").get().files_json);
    files[CONFIG] = files[CONFIG].replace(readJson(CONFIG).tactical_fqn, "abl.itm.tactical.gone");
    env.sqlite.prepare("UPDATE shared_presets SET files_json = ?").run(JSON.stringify(files));
    assert.match((await listed(env, USER_A, "Hatred")).problems[0], /abl\.itm\.tactical\.gone/);
    assert.ok(!("problems" in (await listed(env, VISITOR, "Hatred"))));
    const second = (await put(env, USER_A, { ...payload(), base_version: first })).data.version;
    const res = await restore(env, USER_A, { name: "Hatred", base_version: second, restore: first });
    assert.equal(res.status, 400);
    assert.match(res.data.error, /not possible in the game/);
  },
  async "two members saving the same version: the second is told"() {
    const env = setup();
    const answers = await Promise.all([put(env, USER_A, payload()), put(env, USER_B, payload())]);
    assert.deepEqual(answers.map((a) => a.status).sort(), [200, 409]);
    const again = await put(env, USER_B, { ...payload(), base_version: (await listed(env, USER_B, "Hatred")).version });
    assert.equal(again.status, 200);
  },
  async "history, restore and going back to the built-in version"() {
    const env = setup();
    const first = (await put(env, USER_A, payload())).data.version;
    const changed = payload();
    changed.run_config.combat_distance = 7;
    const second = (await put(env, USER_B, { ...changed, base_version: first })).data.version;
    assert.equal(JSON.parse((await publicFiles(env))[CONFIG]).combat_distance, 7);
    const back = (await restore(env, USER_A, { name: "hatred", base_version: second, restore: first })).data.version;
    assert.equal(JSON.parse((await publicFiles(env))[CONFIG]).combat_distance, 4);
    const removed = (await remove(env, USER_B, { name: "Hatred", base_version: back })).data.version;
    assert.deepEqual(await publicFiles(env), {});
    assert.equal((await remove(env, USER_B, { name: "Hatred", base_version: removed })).status, 404);
    const { versions } = (await call(presets.onRequestGet, env, { user: USER_A, path: "/?history=Hatred" })).data;
    assert.deepEqual(versions.map((v) => [v.id, v.removed, v.saved_by]), [[removed, true, "Bob"], [back, false, "Alice"], [second, false, "Bob"], [first, false, "Alice"]]);
    assert.equal((await restore(env, USER_A, { name: "Hatred", base_version: removed, restore: 999 })).status, 404);
  },
  async "members can add presets, only admins delete those"() {
    const env = setup();
    const body = { ...payload(), name: "Hatred AoE" };
    const { version } = (await put(env, USER_A, body)).data;
    assert.ok("data/rotations/assassin/hatred/Hatred AoE_Preset.json" in (await publicFiles(env)));
    assert.equal((await listed(env, USER_A, "Hatred AoE")).can_remove, false);
    assert.equal((await listed(env, ADMIN, "Hatred AoE")).can_remove, true);
    assert.equal((await remove(env, USER_A, { name: "Hatred AoE", base_version: version })).status, 403);
    assert.equal((await put(env, USER_B, { ...body, name: "hatred aoe", base_version: version })).data.name, "Hatred AoE");
    const now = (await listed(env, ADMIN, "Hatred AoE")).version;
    const gone = (await remove(env, ADMIN, { name: "Hatred AoE", base_version: now })).data.version;
    assert.deepEqual(await publicFiles(env), {});
    const back = (await restore(env, USER_A, { name: "Hatred AoE", base_version: gone, restore: version })).data.version;
    // Restoring the deleted state is deleting.
    assert.equal((await restore(env, USER_A, { name: "Hatred AoE", base_version: back, restore: gone })).status, 403);
  },
  async "members see that the site has a newer built-in version"() {
    const env = setup();
    await put(env, USER_A, payload());
    assert.equal((await listed(env, USER_A, "Hatred")).built_in_is_newer, false);
    env.sqlite.exec("UPDATE shared_presets SET shipped_hash = 'older'");
    assert.equal((await listed(env, USER_A, "Hatred")).built_in_is_newer, true);
  },
  async "only the last 30 versions are kept, and the page's copy is reused until something changes"() {
    const env = setup();
    let version = 0;
    for (let i = 0; i < 32; i++) version = (await put(env, USER_A, { ...payload(), base_version: version })).data.version;
    assert.equal(env.sqlite.prepare("SELECT COUNT(*) AS n FROM shared_presets").get().n, 30);
    const get = (tag) => presets.onRequestGet({ env, request: new Request(ORIGIN, { headers: tag ? { "If-None-Match": tag } : {} }) });
    const tag = (await get()).headers.get("ETag");
    assert.equal((await get(tag)).status, 304);
    assert.equal((await get(`W/${tag}`)).status, 304);
    await remove(env, USER_A, { name: "Hatred", base_version: version });
    assert.equal((await get(tag)).status, 200);
  },
  async "Delete All My Data takes the name off saved presets, which stay"() {
    const env = setup();
    await put(env, USER_A, payload());
    await call(cloud.onRequestDelete, env, { method: "DELETE", user: USER_A, path: `/?scope=all&user_id=${USER_A.id}` });
    assert.deepEqual({ ...env.sqlite.prepare("SELECT saved_by, saved_by_name FROM shared_presets").get() }, { saved_by: "", saved_by_name: "" });
    assert.ok((await publicFiles(env))[CONFIG]);
  },
  async "the migration creates the same table as the schema"() {
    const table = (sql) => /CREATE TABLE IF NOT EXISTS shared_presets[\s\S]*$/.exec(sql)[0].replace(/\r/g, "").trim();
    assert.equal(table(readText("cloudflare/migrations/0004_shared_presets.sql")), table(readText("cloudflare/schema.sql")));
  },
  async "every visitor's simulator gets the changed presets, and the user's own files stay out of them"() {
    const env = setup();
    await put(env, USER_A, payload());
    const visitor = new Browser(env);
    visitor.files = { "data/builds/custom/mine.json": "{}" };
    const tab = await visitor.open();
    assert.ok(tab.workerFiles[CONFIG] && tab.workerFiles[ROTATION] && tab.workerFiles["data/builds/custom/mine.json"]);
    assert.deepEqual(Object.keys(visitor.files), ["data/builds/custom/mine.json"]);
    await visitor.signIn(VISITOR);
    const signedIn = await visitor.open();
    assert.deepEqual([...signedIn.header.all()].filter((e) => /^Presets/.test(e.text)).map((e) => e.text), ["Presets"]);
  },
  async "a saved setup does not change or break when its preset does"() {
    const env = setup();
    const changed = payload();
    changed.stats.Mastery -= 1;
    const { version } = (await put(env, USER_A, changed)).data;
    const player = new Browser(env);
    await player.signIn(VISITOR);
    const tab = await player.open();
    const online = JSON.parse(tab.workerFiles[CONFIG]);
    const save = (url, body) => tab.request(url, { filename: "My Hatred.json", ...body });
    const saved = await save("/api/run_config/save", { run_config: online });
    const mine = JSON.parse(player.files[saved.path]);
    assert.equal(mine.rotation_path, "data/rotations/custom/assassin/hatred/My Hatred_rotation.json");
    assert.equal(mine.stats_path, "data/builds/custom/My Hatred_stats.json");
    assert.equal(player.files[mine.rotation_path], tab.workerFiles[ROTATION]);
    assert.equal(JSON.parse(player.files[mine.stats_path]).Mastery, changed.stats.Mastery);
    await save("/api/run_config/save", { run_config: online });
    assert.equal(Object.keys(player.files).length, 3, "saving again makes no more copies");

    await remove(env, USER_A, { name: "Hatred", base_version: version });
    const later = await player.open();
    assert.equal(later.workerFiles[ROTATION], undefined);
    assert.ok(later.workerFiles[mine.rotation_path] && later.workerFiles[mine.stats_path]);

    await tab.request("/api/custom_file/import", { category: "run_config", filename: "Other.json", content: online });
    assert.match(JSON.parse(player.files["data/run_config/custom/Other.json"]).rotation_path, /custom\/assassin\/hatred\/Other_rotation/);
    const builtIn = await save("/api/run_config/save", { filename: "Plain.json", run_config: readJson("data/run_config/Deception.json") });
    assert.equal(JSON.parse(player.files[builtIn.path]).rotation_path, readJson("data/run_config/Deception.json").rotation_path);
  },
  async "a site without server functions works with the built-in presets"() {
    const browser = new Browser(setup());
    browser.offline = true;
    const tab = await browser.open();
    assert.deepEqual(tab.workerFiles, {});
    assert.ok((await tab.load("x")).error === undefined);
  },
  async "the list shows every preset with its DPS and last change"() {
    const env = setup();
    const before = await list(env, null);
    assert.deepEqual(before.presets.map((p) => p.name).sort(), Object.keys(SHIPPED_PRESETS).sort());
    for (const preset of before.presets) {
      if (SHIPPED_PRESETS[preset.name].rotation_path) assert.ok(preset.dps > 1000, `${preset.name}: run tools/measure_presets.py`);
    }
    await put(env, USER_A, { ...payload(), dps: 56420.04 });
    await put(env, USER_A, { ...payload(), name: "Hatred AoE", dps: 90000 });
    const hatred = await listed(env, VISITOR, "Hatred");
    assert.deepEqual([hatred.dps, hatred.changed, hatred.built_in, hatred.class], [56420, true, true, "Assassin"]);
    assert.ok(hatred.saved_at > 0 && !("saved_by" in hatred) && !("version" in hatred));
    assert.equal((await listed(env, USER_B, "Hatred")).saved_by, "Alice");
    const added = await listed(env, null, "Hatred AoE");
    assert.deepEqual([added.dps, added.built_in, added.spec], [90000, false, "Hatred"], "one discipline can have several presets");
    await remove(env, ADMIN, { name: "Hatred AoE", base_version: (await listed(env, ADMIN, "Hatred AoE")).version });
    assert.equal(await listed(env, VISITOR, "Hatred AoE"), undefined, "visitors do not see deleted presets");
    assert.equal((await listed(env, USER_A, "Hatred AoE")).changed, false, "members can bring them back");
    for (const dps of ["1", -1, 0, 1e7, {}]) assert.equal((await put(env, USER_B, { ...payload("Deception"), dps })).status, 400);
  },
  async "every version in the history keeps its DPS"() {
    const env = setup();
    const first = (await put(env, USER_A, { ...payload(), dps: 50000 })).data.version;
    const second = (await put(env, USER_A, { ...payload(), dps: 51000, base_version: first })).data.version;
    const { versions } = (await call(presets.onRequestGet, env, { user: USER_A, path: "/?history=Hatred" })).data;
    assert.deepEqual(versions.map((v) => v.dps), [51000, 50000]);
    await restore(env, USER_A, { name: "Hatred", base_version: second, restore: first });
    assert.equal((await listed(env, null, "Hatred")).dps, 50000);
  },
  async "the list works without a database"() {
    const { DB: _DB, ...env } = setup();
    const { presets: all, can_edit } = await list(env, USER_A);
    assert.deepEqual([all.length, can_edit], [Object.keys(SHIPPED_PRESETS).length, false]);
  },
  async "a member reads a setup and publishes it; the engine waits until then"() {
    const env = setup();
    const browser = new Browser(env);
    await browser.signIn(USER_A);
    const mine = "data/run_config/custom/mine.json";
    browser.files = { [mine]: JSON.stringify({ ...readJson(CONFIG), combat_distance: 9, stats_override: { Mastery: 12345 } }), "data/builds/custom/x.json": "{}" };
    const tab = await browser.open({ pathname: "/presets" });
    assert.equal(tab.workers, 0, "looking at the page starts no engine");
    const page = tab.window.SwtorPresets;
    assert.deepEqual(JSON.parse(JSON.stringify(page.mine())), [{ path: mine, name: "mine", spec_path: readJson(CONFIG).spec_path }]);
    const key = page.filesKey();
    const reading = page.read(mine);
    await tab.settle();
    const setupRead = await reading;
    assert.ok(tab.workers > 0);
    assert.equal(setupRead.content.stats.Mastery, 12345);
    await page.request("PUT", { name: "Hatred", base_version: 0, ...setupRead.content, dps: 50000 });
    await tab.settle();
    const saved = JSON.parse((await publicFiles(env))[CONFIG]);
    assert.equal(saved.combat_distance, 9);
    assert.equal(JSON.parse((await publicFiles(env))[saved.stats_path]).Mastery, 12345);
    assert.equal(tab.workerFiles[CONFIG], (await publicFiles(env))[CONFIG], "the member's own page has it at once");
    await assert.rejects(page.request("PUT", { name: "Hatred", base_version: 0, ...setupRead.content }), /changed by someone else/);
    const { version } = await listed(env, USER_A, "Hatred");
    await page.request("DELETE", { name: "Hatred", base_version: version });
    await tab.settle();
    assert.equal(tab.workerFiles[CONFIG], undefined);
    assert.equal(page.filesKey(), key);
    browser.files = { ...browser.files, "data/builds/custom/x.json": "[]" };
    assert.notEqual(page.filesKey(), key, "the page notices that a file was saved in another tab");
  },
});
