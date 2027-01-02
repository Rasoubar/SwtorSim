/** Runs the Pages Functions against an in-memory SQLite database that mimics the Cloudflare D1 API. */
import fs from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { LEADERBOARD_RULES } from "../functions/_lib/leaderboard_rules.generated.js";
import { createSessionToken } from "../functions/_lib/session.js";

export { runTests } from "./page_harness.mjs";

export const ORIGIN = "https://swtorsim.test";
export const ROOT = new URL("../", import.meta.url);
export const readText = (rel) => fs.readFileSync(new URL(rel, ROOT), "utf8");

export const USER_A = { id: "100000000000000001", username: "alice", global_name: "Alice" };
export const USER_B = { id: "100000000000000002", username: "bob", global_name: "Bob" };
export const MOD = { id: "100000000000000009", username: "moddy", global_name: "Mod" };

class Statement {
  constructor(db, sql, args = []) {
    Object.assign(this, { db, sql, args });
  }
  bind(...args) {
    if (args.some((a) => a === undefined)) throw new TypeError("D1 does not accept undefined");
    return new Statement(this.db, this.sql, args);
  }
  async first() {
    return this.db.prepare(this.sql).get(...this.args) ?? null;
  }
  async all() {
    return { results: this.db.prepare(this.sql).all(...this.args) };
  }
  async run() {
    return { success: true, meta: { changes: Number(this.db.prepare(this.sql).run(...this.args).changes) } };
  }
}

/** `file` keeps the database on disk, for tools/test_website.mjs. */
export function makeEnv(schema = readText("cloudflare/schema.sql"), file = ":memory:") {
  const sqlite = new DatabaseSync(file);
  sqlite.exec(schema);
  return {
    sqlite,
    SESSION_SECRET: "test-secret-with-at-least-32-characters-123456",
    DISCORD_CLIENT_ID: "client",
    LEADERBOARD_MODS: MOD.id,
    DB: {
      prepare: (sql) => new Statement(sqlite, sql),
      async batch(statements) {
        sqlite.exec("BEGIN");
        try {
          const out = [];
          for (const s of statements) out.push(await s.run());
          sqlite.exec("COMMIT");
          return out;
        } catch (err) {
          sqlite.exec("ROLLBACK");
          throw err;
        }
      },
    },
  };
}

/** Calls a handler as `user` (a Discord profile, a raw cookie token, or null) and returns { status, data }. */
export async function call(handler, env, { method = "GET", path = "/", user = null, body, params = {} } = {}) {
  const headers = { Origin: ORIGIN };
  if (user) {
    const token = typeof user === "string" ? user : await createSessionToken(user, env.SESSION_SECRET);
    headers.Cookie = `swtor_session=${token}`;
  }
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const request = new Request(ORIGIN + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  const res = await handler({ request, env, params });
  return { status: res.status, data: await res.json() };
}

const readJson = (rel) => JSON.parse(readText(rel).replace(/^\uFEFF/, ""));

/** A shipped setup: its run config, stats and rotation, the last in the form the engine loads it. */
export function preset(name) {
  const config = { target_end_hp_pct: 0, enable_channel_early_end: true, unlock_delay: 0.2, ...readJson(`data/run_config/${name}.json`) };
  const file = config.rotation_path ? readJson(config.rotation_path) : { steps: null };
  const { sequence, ...rotation } = Array.isArray(file) ? { steps: file } : file;
  return { config, stats: readJson(config.stats_path), rotation: { ...rotation, steps: sequence ?? rotation.steps } };
}

/** A submission that passes every legality rule: the shipped Hatred setup on the 6.5M dummy. */
export function submission(overrides = {}) {
  const { config, stats, rotation } = preset("Hatred");
  return {
    patch: LEADERBOARD_RULES.patch,
    discipline: "hatred",
    dps: 50000,
    duration_sec: 130,
    notes: "",
    stats,
    run_config: { ...config, class_name: config.class, dummy_hp: 6500000, iterations: 1000, apm: 45.5 },
    rotation: { path: "data/rotations/custom/x.json", ...rotation, warnings: [] },
    ...overrides,
  };
}
