import { validateLeaderboardLegality } from "../../_lib/legality.js";
import { isLeaderboardMod } from "../../_lib/roles.js";
import {
  VALID_DISCIPLINES,
  jsonResponse,
  normalizeDisciplineId,
  verifyOrigin,
} from "../../_lib/security.js";
import { getSession } from "../../_lib/session.js";

const MAX_ATTACHED_JSON_BYTES = 64 * 1024; // 64 KB combined for run_config + rotation
const VALID_STATUSES = new Set(["approved", "pending", "rejected"]);

function extractTacticalName(runConfigJson) {
  if (!runConfigJson || typeof runConfigJson !== "string") return "";
  try {
    const cfg = JSON.parse(runConfigJson);
    const fqn = String((cfg && cfg.tactical_fqn) || "").trim();
    if (!fqn) return "";
    const tail = fqn.split(".").pop() || "";
    return tail
      .replace(/_/g, " ")
      .replace(/\b\w/g, (c) => c.toUpperCase());
  } catch (_e) {
    return "";
  }
}

function rowToEntry(row, includePayloads = false, viewerSession = null, viewerIsMod = false) {
  const out = {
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
    tactical: extractTacticalName(row.run_config_json),
    can_delete: Boolean(viewerIsMod || (viewerSession && viewerSession.sub === row.submitter_id)),
    has_sim_payload: Boolean(row.run_config_json || row.rotation_json),
    notes: row.notes || "",
    status: row.status,
    created_at: Number(row.created_at) || 0,
    updated_at: Number(row.updated_at) || 0,
  };
  if (includePayloads) {
    out.run_config_json = row.run_config_json || null;
    out.rotation_json = row.rotation_json || null;
  }
  return out;
}

export async function onRequestGet(context) {
  const { request, env } = context;
  if (!env.DB) {
    return jsonResponse({ entries: [], cloud_available: false });
  }

  const url = new URL(request.url);
  const patch = (url.searchParams.get("patch") || "").trim();
  const discipline = normalizeDisciplineId(url.searchParams.get("discipline"));
  const faction = (url.searchParams.get("faction") || "").trim().toLowerCase();
  const dummyHp = Number(url.searchParams.get("dummy_hp") || 0);
  const bestOnly = url.searchParams.get("best_only") === "true";
  const includePayloads = url.searchParams.get("include_payloads") === "true";
  let requestedStatus = (url.searchParams.get("status") || "approved").trim().toLowerCase();

  if (!VALID_STATUSES.has(requestedStatus)) {
    requestedStatus = "approved";
  }

  const viewerSession = await getSession(request, env);
  const viewerIsMod = Boolean(viewerSession && isLeaderboardMod(viewerSession.sub, env));

  // Non-moderators can only query approved entries
  if (requestedStatus !== "approved" && !viewerIsMod) {
    return jsonResponse({ error: "Moderator authorization required to view non-approved entries." }, 403);
  }

  const where = ["status = ?"];
  const binds = [requestedStatus];

  if (patch && patch.length <= 24) {
    where.push("patch = ?");
    binds.push(patch);
  }
  if (discipline && VALID_DISCIPLINES[discipline]) {
    where.push("discipline = ?");
    binds.push(discipline);
  }
  if (faction === "imp" || faction === "pub") {
    where.push("faction = ?");
    binds.push(faction);
  }
  if (Number.isFinite(dummyHp) && dummyHp > 0) {
    where.push("dummy_hp = ?");
    binds.push(Math.round(dummyHp));
  }

  const cols = includePayloads
    ? "id, patch, discipline, combat_style, faction, dummy_hp, dps, duration_sec, iterations, player_name, submitter_id, run_config_json, rotation_json, notes, status, reviewed_by, created_at, updated_at"
    : "id, patch, discipline, combat_style, faction, dummy_hp, dps, duration_sec, iterations, player_name, submitter_id, run_config_json, (rotation_json IS NOT NULL) AS rotation_json, notes, status, reviewed_by, created_at, updated_at";

  const sql = `SELECT ${cols} FROM dps_leaderboard WHERE ${where.join(" AND ")} ORDER BY dps DESC LIMIT 250`;
  const { results } = await env.DB.prepare(sql).bind(...binds).all();

  let rows = results || [];
  if (bestOnly) {
    const seen = new Set();
    const deduped = [];
    for (const r of rows) {
      const k = `${r.submitter_id}|${r.discipline}|${r.patch}|${r.dummy_hp}`;
      if (!seen.has(k)) {
        seen.add(k);
        deduped.push(r);
      }
    }
    rows = deduped;
  }

  return jsonResponse({
    entries: rows.map((r) => rowToEntry(r, includePayloads, viewerSession, viewerIsMod)),
    cloud_available: true,
  });
}

export async function onRequestPost(context) {
  const { request, env } = context;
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

  let body;
  try {
    body = await request.json();
  } catch (_e) {
    return jsonResponse({ error: "Request body must be valid JSON." }, 400);
  }

  const discipline = normalizeDisciplineId(body.discipline);
  const specInfo = VALID_DISCIPLINES[discipline];
  if (!specInfo) {
    return jsonResponse({ error: "Invalid SWTOR discipline." }, 400);
  }

  const patch = String(body.patch || "7.6").trim().slice(0, 24);
  if (!/^[a-zA-Z0-9._\- ]+$/.test(patch)) {
    return jsonResponse({ error: "Invalid patch label." }, 400);
  }

  const dummyHp = Math.round(Number(body.dummy_hp));
  const dps = Number(body.dps);
  const durationSec = Number(body.duration_sec);
  const iterations = Math.max(1, Math.min(100000, Math.round(Number(body.iterations) || 1)));

  if (!Number.isFinite(dummyHp) || dummyHp < 100000 || dummyHp > 50000000) {
    return jsonResponse({ error: "dummy_hp must be between 100,000 and 50,000,000." }, 400);
  }
  if (!Number.isFinite(dps) || dps <= 0 || dps > 250000) {
    return jsonResponse({ error: "dps must be a realistic positive number." }, 400);
  }
  if (!Number.isFinite(durationSec) || durationSec < 1 || durationSec > 7200) {
    return jsonResponse({ error: "duration_sec must be between 1 and 7200 seconds." }, 400);
  }

  let runConfigObj = null;
  let rotationObj = null;
  let statsObj = null;
  let runConfigJson = null;
  let rotationJson = null;
  let statsJson = null;

  if (body.run_config !== undefined && body.run_config !== null) {
    runConfigJson = typeof body.run_config === "string" ? body.run_config : JSON.stringify(body.run_config);
    try {
      runConfigObj = JSON.parse(runConfigJson);
    } catch (_e) {
      return jsonResponse({ error: "run_config must be valid JSON." }, 400);
    }
  }
  if (body.rotation !== undefined && body.rotation !== null) {
    rotationJson = typeof body.rotation === "string" ? body.rotation : JSON.stringify(body.rotation);
    try {
      rotationObj = JSON.parse(rotationJson);
    } catch (_e) {
      return jsonResponse({ error: "rotation must be valid JSON." }, 400);
    }
  }
  if (body.stats !== undefined && body.stats !== null) {
    statsJson = typeof body.stats === "string" ? body.stats : JSON.stringify(body.stats);
    try {
      statsObj = JSON.parse(statsJson);
    } catch (_e) {
      return jsonResponse({ error: "stats must be valid JSON." }, 400);
    }
  }

  if (!runConfigJson || !rotationJson || !statsJson) {
    return jsonResponse(
      { error: "Leaderboard entries must include run_config, rotation, and stats JSON for verification." },
      400
    );
  }

  const payloadBytes = new TextEncoder().encode(runConfigJson + rotationJson + statsJson).byteLength;
  if (payloadBytes > MAX_ATTACHED_JSON_BYTES) {
    return jsonResponse({ error: "Attached run_config + rotation + stats JSON exceeds 64 KB limit." }, 413);
  }

  const legality = validateLeaderboardLegality({
    discipline,
    dummyHp,
    iterations,
    stats: statsObj,
    runConfig: runConfigObj,
    rotation: rotationObj,
  });
  if (!legality.ok) {
    return jsonResponse(
      {
        error: legality.violations[0] || "Submission violates in-game gear or fight legality rules.",
        violations: legality.violations,
      },
      400
    );
  }

  const playerName = String(body.player_name || session.username || "Player").trim().slice(0, 64);
  const notes = String(body.notes || "").trim().slice(0, 1000);
  const isMod = isLeaderboardMod(session.sub, env);
  const status = isMod ? "approved" : "pending";
  const reviewedBy = isMod ? session.sub : null;
  const id = crypto.randomUUID();
  const now = Date.now();

  await env.DB.prepare(
    `INSERT INTO dps_leaderboard
     (id, patch, discipline, combat_style, faction, dummy_hp, dps, duration_sec, iterations, player_name, submitter_id, run_config_json, rotation_json, stats_json, notes, status, reviewed_by, created_at, updated_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
  )
    .bind(
      id,
      patch,
      discipline,
      specInfo.combat_style,
      specInfo.faction,
      dummyHp,
      Math.round(dps * 100) / 100,
      Math.round(durationSec * 100) / 100,
      iterations,
      playerName,
      session.sub,
      runConfigJson,
      rotationJson,
      statsJson,
      notes,
      status,
      reviewedBy,
      now,
      now
    )
    .run();

  return jsonResponse({ ok: true, id, status }, 201);
}
