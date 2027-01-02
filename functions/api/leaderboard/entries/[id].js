import { cleanStoredPayloads } from "../../../_lib/payload_schema.js";
import { resolveRoles, roleRefusal } from "../../../_lib/roles.js";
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

  const session = await getSession(request, env);
  const isMod = Boolean(session && (await resolveRoles(session.sub, env)).moderator);

  if (row.status !== "approved") {
    const allowed = Boolean(session && (session.sub === row.submitter_id || isMod));
    if (!allowed) {
      return jsonResponse({ error: "Entry not found." }, 404);
    }
  }

  return jsonResponse({
    entry: {
      id: row.id,
      patch: row.patch,
      discipline: row.discipline,
      combat_style: row.combat_style,
      faction: row.faction,
      dummy_hp: Number(row.dummy_hp) || 0,
      dps: Number(row.dps) || 0,
      duration_sec: Number(row.duration_sec) || 0,
      iterations: Number(row.iterations) || 1,
      player_name: row.player_name || "",
      ...(isMod ? { submitter: { id: row.submitter_id, username: row.submitter_username || "" } } : {}),
      can_delete: Boolean(isMod || (session && session.sub === row.submitter_id)),
      ...cleanStoredPayloads(row),
      notes: row.notes || "",
      status: row.status,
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
  const roles = await resolveRoles(session.sub, env);
  if (!roles.moderator) {
    const { status, error } = roleRefusal(roles, "Moderator authorization required.");
    return jsonResponse({ error }, status);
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
    "SELECT id, submitter_id FROM dps_leaderboard WHERE id = ?"
  )
    .bind(id)
    .first();
  if (!existing) {
    return jsonResponse({ error: "Entry not found." }, 404);
  }

  const isOwner = existing.submitter_id === session.sub;
  const isMod = (await resolveRoles(session.sub, env)).moderator;
  if (!isOwner && !isMod) {
    return jsonResponse({ error: "Only the submitter or a moderator can delete this entry." }, 403);
  }

  await env.DB.prepare("DELETE FROM dps_leaderboard WHERE id = ?").bind(id).run();

  return jsonResponse({ ok: true, id });
}
