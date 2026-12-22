/** Leaderboard submission limits, and paging of the public list. */
import assert from "node:assert/strict";
import * as entries from "../functions/api/leaderboard/entries.js";
import * as entry from "../functions/api/leaderboard/entries/[id].js";
import { MOD, USER_A, USER_B, call, makeEnv, runTests, submission } from "./cloud_harness.mjs";

const post = (env, user = USER_A, body = submission()) => call(entries.onRequestPost, env, { method: "POST", user, body });
const list = (env, query = "", user = null) => call(entries.onRequestGet, env, { user, path: `/?${query}` });
const count = (env) => env.sqlite.prepare("SELECT COUNT(*) AS n FROM dps_leaderboard").get().n;

/** Copies one real entry `total` times as approved, with DPS 1..total. */
async function fill(env, total) {
  const { data } = await post(env);
  const row = env.sqlite.prepare("SELECT * FROM dps_leaderboard WHERE id = ?").get(data.id);
  env.sqlite.exec("DELETE FROM dps_leaderboard");
  const cols = Object.keys(row);
  const insert = env.sqlite.prepare(`INSERT INTO dps_leaderboard (${cols}) VALUES (${cols.map(() => "?")})`);
  for (let i = 1; i <= total; i++) {
    const copy = { ...row, id: `id-${i}`, dps: i, status: "approved", submitter_id: `user-${i}`, discipline: i <= 10 ? "madness" : "hatred" };
    insert.run(...cols.map((c) => copy[c]));
  }
}

await runTests({
  async "five entries can wait for review, even when sent at once"() {
    const env = makeEnv();
    const results = await Promise.all(Array.from({ length: 9 }, () => post(env)));
    assert.equal(results.filter((r) => r.status === 201).length, 5);
    assert.equal(results.filter((r) => r.status === 429).length, 4);
    assert.equal(count(env), 5);
    assert.equal((await post(env, USER_B)).status, 201, "other accounts are not affected");
  },
  async "a review frees a slot"() {
    const env = makeEnv();
    const sent = [];
    for (let i = 0; i < 5; i++) sent.push((await post(env)).data.id);
    assert.equal((await post(env)).status, 429);
    await call(entry.onRequestPatch, env, { method: "PATCH", user: MOD, params: { id: sent[0] }, body: { status: "approved" } });
    assert.equal((await post(env)).status, 201);
  },
  async "twenty submissions a day, moderators included"() {
    const env = makeEnv();
    for (let i = 0; i < 20; i++) assert.equal((await post(env, MOD)).status, 201);
    assert.equal((await post(env, MOD)).status, 429);
    env.sqlite.exec("UPDATE dps_leaderboard SET created_at = created_at - 90000000");
    assert.equal((await post(env, MOD)).status, 201, "allowed again a day later");
  },
  async "the list is paged without gaps or repeats, and never contains builds"() {
    const env = makeEnv();
    await fill(env, 230);
    const pages = [];
    for (const page of [0, 1, 2]) pages.push((await list(env, `page=${page}&include_payloads=true`)).data);
    assert.deepEqual(pages.map((p) => p.entries.length), [100, 100, 30]);
    assert.deepEqual(pages.map((p) => p.has_more), [true, true, false]);
    const dps = pages.flatMap((p) => p.entries.map((e) => e.dps));
    assert.deepEqual(dps, Array.from({ length: 230 }, (_, i) => 230 - i));
    assert.doesNotMatch(JSON.stringify(pages), /run_config_json|rotation_json|stats_json/);
  },
  async "a discipline filter finds entries below the first page, and the summary covers every discipline"() {
    const env = makeEnv();
    await fill(env, 230);
    const res = await list(env, "discipline=madness,balance,constructor");
    assert.equal(res.data.entries.length, 10);
    assert.deepEqual(res.data.best.sort((a, b) => a.dps - b.dps), [
      { discipline: "madness", dps: 10 },
      { discipline: "hatred", dps: 230 },
    ]);
  },
  async "best only keeps each player's top entry"() {
    const env = makeEnv();
    await fill(env, 30);
    env.sqlite.exec("UPDATE dps_leaderboard SET submitter_id = 'same'");
    const res = await list(env, "best_only=true");
    assert.deepEqual(res.data.entries.map((e) => e.dps), [30, 10]);
  },
  async "odd page values are harmless"() {
    const env = makeEnv();
    await fill(env, 3);
    for (const page of ["-1", "abc", "1.5", "1e99", "Infinity"]) assert.equal((await list(env, `page=${page}`)).status, 200);
  },
});
