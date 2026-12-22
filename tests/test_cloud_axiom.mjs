/** Galactic Axiom images: uploaders manage their own, admins manage all, and deletion can be undone. */
import assert from "node:assert/strict";
import { createSessionToken } from "../functions/_lib/session.js";
import * as entries from "../functions/api/galactic_axiom/entries.js";
import * as entry from "../functions/api/galactic_axiom/entries/[id].js";
import * as image from "../functions/api/galactic_axiom/image/[key].js";
import { MOD as ADMIN, ORIGIN, USER_A, USER_B, call, makeEnv, readText, runTests } from "./cloud_harness.mjs";

const PNG = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 1, 2, 3, 4]);
const VISITOR = { id: "100000000000000003", username: "visitor", global_name: "Visitor" };

function setup(schema) {
  return Object.assign(makeEnv(schema), { AXIOM_UPLOADERS: `${USER_A.id},${USER_B.id}`, AXIOM_ADMINS: ADMIN.id });
}
async function form(handler, env, user, method, fields, params = {}) {
  const fd = new FormData();
  for (const [k, v] of Object.entries(fields)) fd.set(k, v);
  const headers = { Origin: ORIGIN, Cookie: `swtor_session=${await createSessionToken(user, env.SESSION_SECRET)}` };
  const res = await handler({ request: new Request(ORIGIN, { method, headers, body: fd }), env, params });
  return { status: res.status, data: await res.json() };
}
async function upload(env, user, title = "Opener") {
  const res = await form(entries.onRequestPost, env, user, "POST", { title, discipline: "hatred", file: new Blob([PNG]) });
  assert.equal(res.status, 201, JSON.stringify(res.data));
  return res.data.entry;
}
const list = (env, user = null, query = "") => call(entries.onRequestGet, env, { user, path: `/?${query}` });
const patch = (env, user, id, body) => call(entry.onRequestPatch, env, { method: "PATCH", user, params: { id }, body });
const del = (env, user, id) => call(entry.onRequestDelete, env, { method: "DELETE", user, params: { id } });
const imageStatus = async (env, e) => (await image.onRequestGet({ env, params: { key: e.image.split("/").pop() } })).status;

await runTests({
  async "an uploader cannot change, replace or delete someone else's image"() {
    const env = setup();
    const e = await upload(env, USER_A);
    for (const user of [USER_B, VISITOR]) {
      assert.equal((await patch(env, user, e.id, { title: "Hacked" })).status, 403);
      assert.equal((await form(entry.onRequestPatch, env, user, "PATCH", { file: new Blob([PNG]) }, { id: e.id })).status, 403);
      assert.equal((await del(env, user, e.id)).status, 403);
    }
    assert.equal((await list(env)).data.entries[0].title, "Opener");
    assert.equal((await patch(env, USER_A, e.id, { title: "Mine" })).status, 200);
    assert.equal((await patch(env, ADMIN, e.id, { title: "Tidied" })).status, 200);
  },
  async "the page is told which images the viewer can manage, and nobody's account ID"() {
    const env = setup();
    await upload(env, USER_A);
    for (const [user, expected] of [[null, false], [VISITOR, false], [USER_B, false], [USER_A, true], [ADMIN, true]]) {
      const { data } = await list(env, user);
      assert.equal(data.entries[0].can_manage, expected);
      assert.doesNotMatch(JSON.stringify(data), new RegExp(USER_A.id));
    }
  },
  async "a deleted image is hidden, and can be restored by its uploader or an admin"() {
    const env = setup();
    const e = await upload(env, USER_A);
    assert.equal((await del(env, USER_A, e.id)).status, 200);
    assert.equal((await list(env, USER_A)).data.entries.length, 0);
    assert.equal(await imageStatus(env, e), 404);
    assert.equal((await list(env, null, "deleted=true")).status, 403);
    assert.equal((await list(env, VISITOR, "deleted=true")).status, 403);
    assert.equal((await list(env, USER_B, "deleted=true")).data.entries.length, 0);
    assert.equal((await list(env, ADMIN, "deleted=true")).data.entries.length, 1);
    assert.equal((await patch(env, USER_A, e.id, { title: "x" })).status, 409);
    assert.equal((await patch(env, USER_B, e.id, { restore: true })).status, 403);
    assert.equal((await patch(env, USER_A, e.id, { restore: true })).status, 200);
    assert.equal((await list(env)).data.entries.length, 1);
    assert.equal(await imageStatus(env, e), 200);
  },
  async "only images deleted over 30 days ago are removed for good"() {
    const env = setup();
    const [old, recent, kept] = [await upload(env, USER_A), await upload(env, USER_A), await upload(env, USER_A)];
    await del(env, USER_A, old.id);
    env.sqlite.prepare("UPDATE axiom_entries SET deleted_at = deleted_at - ? WHERE id = ?").run(31 * 86400000, old.id);
    await del(env, USER_A, recent.id);
    const ids = env.sqlite.prepare("SELECT id FROM axiom_entries").all().map((r) => r.id).sort();
    assert.deepEqual(ids, [recent.id, kept.id].sort());
    assert.equal(env.sqlite.prepare("SELECT COUNT(*) AS n FROM axiom_images").get().n, 2);
  },
  async "bad bodies get a 400"() {
    const env = setup();
    const e = await upload(env, USER_A);
    for (const body of [null, [], "x"]) assert.equal((await patch(env, USER_A, e.id, body)).status, 400);
  },
  async "the migration brings an older database to the current schema"() {
    const old = readText("cloudflare/schema.sql").replace(/^ {2}updated_at INTEGER NOT NULL,\r?\n {2}deleted_at.*$/m, "  updated_at INTEGER NOT NULL");
    assert.doesNotMatch(old, /deleted_at/);
    const env = setup(old);
    env.sqlite.exec(readText("cloudflare/migrations/0003_axiom_deleted_at.sql"));
    await upload(env, USER_A);
    assert.equal((await list(env)).data.entries.length, 1);
  },
});
