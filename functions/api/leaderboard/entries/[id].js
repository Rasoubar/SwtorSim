import { isLeaderboardMod } from "../../../_lib/roles.js";
import { jsonResponse, verifyOrigin } from "../../../_lib/security.js";
import { getSession } from "../../../_lib/session.js";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const VALID_REVIEW_STATUSES = new Set(["approved", "rejected", "pending"]);

export async function onRequestGet(context) {
  const { request, env, params } = context;
  if (!env.DB) {
    return jsonResponse({ error: "Cloud database binding (DB) is not configured." }, 503);
  }

  const id = String((params && params.id) || "").trim();
  if (!UUID_RE.test(id)) {
    return jsonResponse({ error: "Invalid entry ID." }, 400);
  }

  const row = await env.DB.prepare("SELECT * FROM dps_leaderboard WHERE id = ?")
    .bind(id)
    .first();
  if (!row) {
    return jsonResponse({ error: "Entry not found." }, 404);
  }

  if (row.status !== "approved") {
    const session = await getSession(request, env);
    const allowed = session && (session.sub === row.submitter_id || isLeaderboardMod(session.sub, env));
    if (!allowed) {
      return jsonResponse({ error: "Entry not found." }, 404);
    }
  }

  return jsonResponse({
    entry: {
      id: row.id,
      category: row.category,
      patch: row.patch,
      discipline: row.discipline,
      combat_style: row.combat_style,
      faction: row.faction,
      dummy_hp: Number(row.dummy_hp) || 0,
      dps: Number(row.dps) || 0,
      duration_sec: Number(row.duration_sec) || 0,
      iterations: Number(row.iterations) || 1,
      player_name: row.player_name || "",
      submitter_id: row.submitter_id,
      run_config_json: row.run_config_json || null,
      rotation_json: row.rotation_json || null,
      notes: row.notes || "",
      status: row.status,
      reviewed_by: row.reviewed_by || null,
      created_at: Number(row.created_at) || 0,
      updated_at: Number(row.updated_at) || 0,
    },
  });
}

export async function onRequestPatch(context) {
  const { request, env, params } = context;
  if (!verifyOrigin(request, env)) {
    return jsonResponse({ error: "Invalid request origin." }, 403);
  }
  const session = await getSession(request, env);
  if (!session) {
    return jsonResponse({ error: "Authentication required." }, 401);
  }
  if (!isLeaderboardMod(session.sub, env)) {
    return jsonResponse({ error: "Moderator authorization required." }, 403);
  }
  if (!env.DB) {
    return jsonResponse({ error: "Cloud database binding (DB) is not configured." }, 503);
  }

  const id = String((params && params.id) || "").trim();
  if (!UUID_RE.test(id)) {
    return jsonResponse({ error: "Invalid entry ID." }, 400);
  }

  let body;
  try {
    body = await request.json();
  } catch (_e) {
    return jsonResponse({ error: "Invalid JSON body." }, 400);
  }

  const status = String(body.status || "").trim().toLowerCase();
  if (!VALID_REVIEW_STATUSES.has(status)) {
    return jsonResponse({ error: "status must be 'approved', 'rejected', or 'pending'." }, 400);
  }

  const existing = await env.DB.prepare("SELECT id FROM dps_leaderboard WHERE id = ?").bind(id).first();
  if (!existing) {
    return jsonResponse({ error: "Entry not found." }, 404);
  }

  const now = Date.now();
  await env.DB.prepare(
    "UPDATE dps_leaderboard SET status = ?, reviewed_by = ?, updated_at = ? WHERE id = ?"
  )
    .bind(status, session.sub, now, id)
    .run();

  return jsonResponse({ ok: true, id, status, reviewed_by: session.sub });
}

export async function onRequestDelete(context) {
  const { request, env, params } = context;
  if (!verifyOrigin(request, env)) {
    return jsonResponse({ error: "Invalid request origin." }, 403);
  }
  const session = await getSession(request, env);
  if (!session) {
    return jsonResponse({ error: "Authentication required." }, 401);
  }
  if (!env.DB) {
    return jsonResponse({ error: "Cloud database binding (DB) is not configured." }, 503);
  }

  const id = String((params && params.id) || "").trim();
  if (!UUID_RE.test(id)) {
    return jsonResponse({ error: "Invalid entry ID." }, 400);
  }

  const existing = await env.DB.prepare(
    "SELECT id, submitter_id, proof_r2_key FROM dps_leaderboard WHERE id = ?"
  )
    .bind(id)
    .first();
  if (!existing) {
    return jsonResponse({ error: "Entry not found." }, 404);
  }

  const isOwner = existing.submitter_id === session.sub;
  const isMod = isLeaderboardMod(session.sub, env);
  if (!isOwner && !isMod) {
    return jsonResponse({ error: "Only the submitter or a moderator can delete this entry." }, 403);
  }

  await env.DB.prepare("DELETE FROM dps_leaderboard WHERE id = ?").bind(id).run();
  if (existing.proof_r2_key && env.AXIOM_BUCKET) {
    await env.AXIOM_BUCKET.delete(existing.proof_r2_key).catch(() => {});
  }

  return jsonResponse({ ok: true, id });
}
