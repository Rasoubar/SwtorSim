/** Runs the Pages Functions against an in-memory SQLite database that mimics the Cloudflare D1 API. */
import fs from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { createSessionToken } from "../functions/_lib/session.js";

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

export function makeEnv(schema = readText("cloudflare/schema.sql")) {
  const sqlite = new DatabaseSync(":memory:");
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

/** A submission that passes every legality rule. */
export function submission(overrides = {}) {
  const stats = JSON.parse(readText("data/builds/L85_14gcd_red.json"));
  return {
    patch: "8.0",
    discipline: "hatred",
    dummy_hp: 6500000,
    dps: 50000,
    duration_sec: 130,
    iterations: 1000,
    notes: "",
    stats: Object.fromEntries(
      ["Mastery", "Power", "Force-Tech Power", "Critical Rating", "Alacrity Rating", "Accuracy Rating"].map((k) => [k, stats[k] ?? 0])
    ),
    run_config: {
      spec_path: "data/extractor/live/disciplines/assassin/hatred.json",
      spec: "Hatred",
      class_name: "Assassin",
      tactical_fqn: "",
      legendary_fqns: [],
      relic_fqns: [],
      choices: {},
      main_hand_min: 0,
      main_hand_max: 0,
      training_dummy_debuffs: null,
      target_states: [],
      starting_buffs: {},
      apm: 45.5,
    },
    rotation: { path: "data/rotations/custom/x.json", steps: [{ type: "fixed", ability_id: "thrash" }], warnings: [] },
    ...overrides,
  };
}

export async function runTests(tests) {
  let failed = 0;
  for (const [name, fn] of Object.entries(tests)) {
    try {
      await fn();
      console.log(`[OK] ${name}`);
    } catch (err) {
      failed += 1;
      console.error(`[FAIL] ${name}\n`, err);
    }
  }
  console.log(`${Object.keys(tests).length - failed}/${Object.keys(tests).length} passed`);
  if (failed) process.exit(1);
}
