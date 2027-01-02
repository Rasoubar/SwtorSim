/**
 * /api/presets: presets that Axiom members changed for everyone.
 *
 * Every save is a new row in shared_presets; the newest row of a name is the one in use, and a row without files means
 * "as shipped with the site" (or, for a preset a member added, "deleted"). Earlier rows are the history.
 */

import { PayloadError } from "../_lib/payload_schema.js";
import { resolveRoles, roleRefusal } from "../_lib/roles.js";
import { jsonResponse, verifyOrigin } from "../_lib/security.js";
import { cleanDisplayName, getSession } from "../_lib/session.js";
import { PRESET_DPS } from "../_lib/preset_dps.generated.js";
import { presetDps, presetFiles, presetName, hasStandardFight, shippedPreset, standardFight, storedProblems } from "../_lib/shared_presets.js";
import { SHIPPED_PRESETS } from "../_lib/shipped_presets.generated.js";

const MAX_BODY_BYTES = 256 * 1024;
const MAX_ADDED_PRESETS = 200;
const VERSIONS_KEPT = 30;

// The newest row of each name (SQLite takes the other columns from the row that has the MAX).
const CURRENT = "SELECT MAX(id) AS id, name, files_json, shipped_hash, saved_by_name, saved_at FROM shared_presets GROUP BY name";

/** What every visitor's page loads: the files that replace or add to the built-in ones. */
async function publicFiles(request, env) {
  const newest = await env.DB.prepare("SELECT MAX(id) AS id FROM shared_presets").first();
  const etag = `"presets-${(newest && newest.id) || 0}"`;
  const headers = { "Cache-Control": "no-cache", ETag: etag };
  // Cloudflare marks the tag as weak (W/) when it compresses the answer.
  if ((request.headers.get("If-None-Match") || "").replace(/^W\//, "") === etag) {
    return new Response(null, { status: 304, headers });
  }
  const { results } = await env.DB.prepare(CURRENT).all();
  const files = {};
  for (const row of results || []) if (row.files_json) Object.assign(files, JSON.parse(row.files_json));
  return jsonResponse({ files }, 200, headers);
}

/** DPS of a built-in preset, as tools/measure_presets.py measured it; null when the preset has changed since. */
function shippedDps(name) {
  const measured = PRESET_DPS[name];
  return measured && measured.hash === SHIPPED_PRESETS[name].hash ? measured.dps : null;
}

/** All presets for the presets page. Who changed them, and what can be done about it, is for members only. */
async function listPresets(request, env) {
  const session = env.DB ? await getSession(request, env) : null;
  const roles = session ? await resolveRoles(session.sub, env) : { axiom: false, admin: false };
  const { results } = env.DB ? await env.DB.prepare(CURRENT).all() : { results: [] };
  const rows = new Map((results || []).map((row) => [row.name, row]));
  const names = [...new Set([...Object.keys(SHIPPED_PRESETS), ...rows.keys()])].sort((a, b) => a.localeCompare(b));
  const presets = [];
  for (const name of names) {
    const row = rows.get(name);
    const shipped = shippedPreset(name);
    const changed = Boolean(row && row.files_json);
    if (!shipped && !changed && !roles.axiom) continue; // deleted; members can bring it back
    const files = changed ? JSON.parse(row.files_json) : {};
    const config = changed ? JSON.parse(files[`data/run_config/${name}.json`]) : shipped || {};
    const preset = {
      name,
      class: config.class || "",
      spec: config.spec || "",
      spec_path: config.spec_path || "",
      built_in: Boolean(shipped),
      changed,
      dps: changed ? presetDps(name, files) : shipped ? shippedDps(name) : null,
      saved_at: row ? row.saved_at : 0,
      standard_fight: !changed || hasStandardFight(name, files),
    };
    if (roles.axiom) {
      Object.assign(preset, {
        version: row ? row.id : 0,
        // The site has since been updated with another built-in version, which the members' version still hides.
        built_in_is_newer: Boolean(changed && shipped && row.shipped_hash !== shipped.hash),
        can_remove: changed && (Boolean(shipped) || roles.admin),
        saved_by: row ? row.saved_by_name : "",
        problems: changed ? storedProblems(name, files) : [],
      });
    }
    presets.push(preset);
  }
  return jsonResponse({ can_edit: roles.axiom, role_unknown: Boolean(roles.unverified), presets });
}

async function history(env, name) {
  const { results } = await env.DB.prepare(
    "SELECT id, files_json, saved_by_name, saved_at FROM shared_presets WHERE name = ? ORDER BY id DESC"
  )
    .bind(name)
    .all();
  return jsonResponse({
    name,
    versions: (results || []).map((row) => ({
      id: row.id,
      removed: !row.files_json,
      dps: row.files_json ? presetDps(name, JSON.parse(row.files_json)) : null,
      saved_by: row.saved_by_name,
      saved_at: row.saved_at,
    })),
  });
}

/** { session, roles } of an Axiom member, or { refused } with the answer to send. */
async function requireMember(request, env) {
  const session = await getSession(request, env);
  if (!session) return { refused: jsonResponse({ error: "Authentication required." }, 401) };
  const roles = await resolveRoles(session.sub, env);
  if (!roles.axiom) {
    const { status, error } = roleRefusal(roles, "Only Axiom members can change the presets.");
    return { refused: jsonResponse({ error }, status) };
  }
  return { session, roles };
}

export async function onRequestGet(context) {
  const { request, env } = context;
  const params = new URL(request.url).searchParams;
  if (params.has("list")) return listPresets(request, env);
  if (!env.DB) return jsonResponse({ files: {} });
  if (!params.has("history")) return publicFiles(request, env);

  const { refused } = await requireMember(request, env);
  if (refused) return refused;
  try {
    return await history(env, presetName(params.get("history")));
  } catch (err) {
    if (err instanceof PayloadError) return jsonResponse({ error: err.message }, 400);
    throw err;
  }
}

/** Runs `change(body, member)` for an Axiom member; it returns { name, files } (files null: none) or { refused }. */
async function write(context, change) {
  const { request, env } = context;
  if (!verifyOrigin(request, env)) return jsonResponse({ error: "Invalid request origin." }, 403);
  const member = await requireMember(request, env);
  if (member.refused) return member.refused;
  if (!env.DB) return jsonResponse({ error: "Cloud database binding (DB) is not configured." }, 503);
  if (Number(request.headers.get("Content-Length") || 0) > MAX_BODY_BYTES) {
    return jsonResponse({ error: "The preset is too large." }, 413);
  }
  let body;
  try {
    const text = await request.text();
    if (text.length > MAX_BODY_BYTES) return jsonResponse({ error: "The preset is too large." }, 413);
    body = JSON.parse(text);
  } catch (_e) {
    return jsonResponse({ error: "Request body must be valid JSON." }, 400);
  }
  if (!body || typeof body !== "object" || Array.isArray(body)) {
    return jsonResponse({ error: "Request body must be a JSON object." }, 400);
  }

  let result;
  try {
    result = await change(body, member);
  } catch (err) {
    if (err instanceof PayloadError) return jsonResponse({ error: err.message }, 400);
    throw err;
  }
  if (result.refused) return result.refused;

  // One statement, so that of two members saving the same preset at once only one gets through. The other is told.
  const shipped = shippedPreset(result.name);
  const saved = await env.DB.prepare(
    `INSERT INTO shared_presets (name, files_json, shipped_hash, saved_by, saved_by_name, saved_at)
     SELECT ?, ?, ?, ?, ?, ?
     WHERE COALESCE((SELECT MAX(id) FROM shared_presets WHERE name = ?), 0) = ?
     RETURNING id`
  )
    .bind(
      result.name,
      result.files,
      shipped ? shipped.hash : "",
      member.session.sub,
      cleanDisplayName(member.session.username),
      Date.now(),
      result.name,
      Number(body.base_version) || 0
    )
    .first();
  if (!saved) {
    return jsonResponse(
      { conflict: true, error: `${result.name} was changed by someone else in the meantime. Look at their version first.` },
      409
    );
  }
  await env.DB.prepare(
    `DELETE FROM shared_presets WHERE name = ? AND id NOT IN
       (SELECT id FROM shared_presets WHERE name = ? ORDER BY id DESC LIMIT ${VERSIONS_KEPT})`
  )
    .bind(result.name, result.name)
    .run();
  return jsonResponse({ ok: true, name: result.name, version: saved.id });
}

/** The name as it is already stored, whatever the capitals typed now. */
async function storedName(env, raw) {
  const name = presetName(raw);
  const row = await env.DB.prepare("SELECT name FROM shared_presets WHERE name = ? LIMIT 1").bind(name).first();
  return row ? row.name : name;
}

/** Save a preset for everyone: { name, base_version, run_config, rotation, stats, dps }. With `check` it only says whether
 *  it could, and which fight settings the preset would get. */
export function onRequestPut(context) {
  const { env } = context;
  return write(context, async (body) => {
    const name = await storedName(env, body.name);
    const files = JSON.stringify(presetFiles(name, body));
    if (body.check) return { refused: jsonResponse({ ok: true, fight: standardFight(body.run_config.spec_path) }) };
    if (!shippedPreset(name)) {
      const { n } = await env.DB.prepare("SELECT COUNT(DISTINCT name) AS n FROM shared_presets WHERE name <> ?").bind(name).first();
      if (n >= MAX_ADDED_PRESETS) return { refused: jsonResponse({ error: "There are too many presets." }, 400) };
    }
    return { name, files };
  });
}

/** Bring back an earlier version: { name, base_version, restore: <version id> }. */
export function onRequestPost(context) {
  const { env } = context;
  return write(context, async (body, { roles }) => {
    const name = await storedName(env, body.name);
    const row = await env.DB.prepare("SELECT files_json FROM shared_presets WHERE name = ? AND id = ?")
      .bind(name, Number(body.restore) || 0)
      .first();
    if (!row) return { refused: jsonResponse({ error: "That version no longer exists." }, 404) };
    if (!row.files_json && !shippedPreset(name) && !roles.admin) {
      return { refused: jsonResponse({ error: "Only an admin can delete a preset." }, 403) };
    }
    const problems = row.files_json ? storedProblems(name, JSON.parse(row.files_json)) : [];
    if (problems.length) {
      return { refused: jsonResponse({ error: `This version is not possible in the game:\n${problems.join("\n")}` }, 400) };
    }
    return { name, files: row.files_json };
  });
}

/** Go back to the built-in version, or (admins only) delete a preset that a member added: { name, base_version }. */
export function onRequestDelete(context) {
  const { env } = context;
  return write(context, async (body, { roles }) => {
    const name = await storedName(env, body.name);
    if (!shippedPreset(name) && !roles.admin) {
      return { refused: jsonResponse({ error: "Only an admin can delete a preset." }, 403) };
    }
    const row = await env.DB.prepare("SELECT files_json FROM shared_presets WHERE name = ? ORDER BY id DESC LIMIT 1").bind(name).first();
    if (!row || !row.files_json) return { refused: jsonResponse({ error: "There is nothing to remove." }, 404) };
    return { name, files: null };
  });
}
