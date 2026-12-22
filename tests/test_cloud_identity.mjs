/** Leaderboard names come from the signed-in Discord account, and moderators can see which account it is. */
import assert from "node:assert/strict";
import { createSessionToken, verifySessionToken } from "../functions/_lib/session.js";
import * as entries from "../functions/api/leaderboard/entries.js";
import * as entry from "../functions/api/leaderboard/entries/[id].js";
import { MOD, USER_A, USER_B, call, makeEnv, readText, runTests, submission } from "./cloud_harness.mjs";

const post = (env, body, user = USER_A) => call(entries.onRequestPost, env, { method: "POST", user, body });
const approve = (env, id) => call(entry.onRequestPatch, env, { method: "PATCH", user: MOD, params: { id }, body: { status: "approved" } });

await runTests({
  async "a typed name is ignored"() {
    const env = makeEnv();
    const { data } = await post(env, submission({ player_name: "Famous Player" }));
    await approve(env, data.id);
    const list = await call(entries.onRequestGet, env);
    assert.equal(list.data.entries[0].player_name, "Alice");
  },
  async "only moderators see the account behind an entry"() {
    const env = makeEnv();
    const { data } = await post(env, submission(), { ...USER_B, global_name: "Alice" });
    const pending = await call(entries.onRequestGet, env, { user: MOD, path: "/?status=pending" });
    assert.deepEqual(pending.data.entries[0].submitter, { id: USER_B.id, username: "bob" });
    await approve(env, data.id);
    for (const user of [null, USER_A, USER_B]) {
      const list = await call(entries.onRequestGet, env, { user });
      const one = await call(entry.onRequestGet, env, { user, params: { id: data.id } });
      assert.equal(list.data.entries.length, 1);
      assert.doesNotMatch(JSON.stringify([list.data, one.data]), new RegExp(`${USER_B.id}|"bob"`));
    }
    const asMod = await call(entry.onRequestGet, env, { user: MOD, params: { id: data.id } });
    assert.equal(asMod.data.entry.submitter.username, "bob");
  },
  async "a session without the unique username must sign in again"() {
    const env = makeEnv();
    const token = await createSessionToken({ id: USER_A.id, global_name: "Alice" }, env.SESSION_SECRET);
    const res = await post(env, submission(), token);
    assert.equal(res.status, 401);
    assert.equal(res.data.reauth_required, true);
  },
  async "invisible and direction-changing characters are removed from names"() {
    const token = await createSessionToken({ id: USER_A.id, username: "x", global_name: "\u202eAl\u200bice\u0000" }, "s".repeat(32));
    assert.equal((await verifySessionToken(token, "s".repeat(32))).username, "Alice");
  },
  async "the migration brings an older database to the current schema"() {
    const old = readText("cloudflare/schema.sql").replace(/^ {2}submitter_username.*\r?\n/m, "");
    assert.doesNotMatch(old, /submitter_username/);
    const env = makeEnv(old);
    env.sqlite.exec(readText("cloudflare/migrations/0001_submitter_username.sql"));
    assert.equal((await post(env, submission())).status, 201);
  },
});
