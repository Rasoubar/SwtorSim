import { validateLeaderboardLegality } from "../../_lib/legality.js";
import {
  PayloadError,
  cleanRotation,
  cleanRunConfig,
  cleanStats,
} from "../../_lib/payload_schema.js";
import { isLeaderboardMod } from "../../_lib/roles.js";
import {
  VALID_DISCIPLINES,
  jsonResponse,
  normalizeDisciplineId,
  verifyOrigin,
} from "../../_lib/security.js";
import { cleanDisplayName, getSession } from "../../_lib/session.js";
import { GEAR_FQN_TO_NAME } from "../../_lib/tacticals.generated.js";

const MAX_PENDING_PER_USER = 5;
const MAX_SUBMISSIONS_PER_DAY = 20;
const DAY_MS = 24 * 60 * 60 * 1000;
const PAGE_SIZE = 100;
const MAX_ATTACHED_JSON_BYTES = 64 * 1024; // 64 KB combined for run_config + rotation
const VALID_STATUSES = new Set(["approved", "pending", "rejected"]);

function extractTacticalName(runConfigJson) {
  if (!runConfigJson || typeof runConfigJson !== "string") return "";
  try {
    const cfg = JSON.parse(runConfigJson);
    const fqn = String((cfg && cfg.tactical_fqn) || "").trim();
    if (!fqn) return "";
    const mapped = GEAR_FQN_TO_NAME[fqn.toLowerCase()];
    if (mapped) return mapped;
    const tail = fqn.split(".").pop() || "";
    return tail
      .replace(/_/g, " ")
      .replace(/\b\w/g, (c) => c.toUpperCase());
  } catch (_e) {
    return "";
  }
}

function countRuleClauses(rules) {
  if (!rules || typeof rules !== "object") return 0;
  if (Array.isArray(rules)) {
    return rules.reduce((sum, item) => sum + Math.max(1, countRuleClauses(item)), 0);
  }
  let count = 0;
  for (const [k, v] of Object.entries(rules)) {
    if (v === null || v === undefined || v === "") continue;
    if ((k === "and" || k === "or" || k === "all" || k === "any") && Array.isArray(v)) {
      count += v.reduce((sum, item) => sum + Math.max(1, countRuleClauses(item)), 0);
    } else {
      count += 1;
    }
  }
  return count;
}

function extractApm(runConfigJson) {
  if (!runConfigJson || typeof runConfigJson !== "string") return null;
  try {
    const cfg = JSON.parse(runConfigJson);
    const val = Number(cfg && cfg.apm);
    if (Number.isFinite(val) && val > 0 && val < 300) {
      return Math.round(val * 100) / 100;
    }
    return null;
  } catch (_e) {
    return null;
  }
}

function analyzeRotation(rotationJson) {
  if (!rotationJson || typeof rotationJson !== "string") return null;
  try {
    const parsed = JSON.parse(rotationJson);
    const steps = Array.isArray(parsed)
      ? parsed
      : Array.isArray(parsed && parsed.sequence)
        ? parsed.sequence
        : Array.isArray(parsed && parsed.steps)
          ? parsed.steps
          : Array.isArray(parsed && parsed.rotation)
            ? parsed.rotation
            : Array.isArray(parsed && parsed.entries)
              ? parsed.entries
              : null;
    if (!steps) return null;

    const weaves = (parsed && !Array.isArray(parsed) && Array.isArray(parsed.weave)) ? parsed.weave : [];
    let fixedSteps = 0;
    let optionalSteps = 0;
    let priorityBlocks = 0;
    let rules = 0;
    const abilities = new Set();

    for (const w of weaves) {
      if (!w || typeof w !== "object") continue;
      if (w.ability_id) abilities.add(String(w.ability_id));
      rules += countRuleClauses(w.rules);
    }

    for (const step of steps) {
      if (!step || typeof step !== "object") continue;
      const t = String(step.type || "").toLowerCase();
      if (t === "loop_anchor") continue;

      if (step.ability_id) abilities.add(String(step.ability_id));
      rules += countRuleClauses(step.rules);

      if (t === "priority_block") {
        priorityBlocks += 1;
        if (Array.isArray(step.pool)) {
          for (const item of step.pool) {
            if (!item || typeof item !== "object") continue;
            if (item.ability_id) abilities.add(String(item.ability_id));
            rules += countRuleClauses(item.rules);
          }
        }
      } else if (t === "optional") {
        optionalSteps += 1;
      } else {
        fixedSteps += 1;
      }
    }

    const totalSteps = fixedSteps + optionalSteps + priorityBlocks;
    return {
      rules,
      weaves: weaves.length,
      priority_blocks: priorityBlocks,
      fixed_steps: fixedSteps,
      optional_steps: optionalSteps,
      total_steps: totalSteps,
      unique_abilities: abilities.size,
    };
  } catch (_e) {
    return null;
  }
}

function extractGearRating(statsJson) {
  if (statsJson && typeof statsJson === "string") {
    try {
      const s = JSON.parse(statsJson);
      const ir = Number((s && (s.item_rating || s.gear_rating)) || 0);
      if (Number.isFinite(ir) && ir >= 100 && ir <= 500) return Math.round(ir);
    } catch (_e) {}
  }
  return 380;
}

function rowToEntry(row, viewerSession = null, viewerIsMod = false) {
  const rotSummary = analyzeRotation(row.rotation_json);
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
    gear_rating: extractGearRating(row.stats_json),
    apm: extractApm(row.run_config_json),
    rotation_summary: rotSummary,
    can_delete: Boolean(viewerIsMod || (viewerSession && viewerSession.sub === row.submitter_id)),
    has_sim_payload: Boolean(row.run_config_json || row.rotation_json),
    notes: row.notes || "",
    status: row.status,
    created_at: Number(row.created_at) || 0,
    updated_at: Number(row.updated_at) || 0,
  };
  if (viewerIsMod) {
    out.submitter = { id: row.submitter_id, username: row.submitter_username || "" };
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
  const disciplines = [...new Set((url.searchParams.get("discipline") || "").slice(0, 2000).split(",").map(normalizeDisciplineId))].filter((d) =>
    Object.hasOwn(VALID_DISCIPLINES, d)
  );
  const faction = (url.searchParams.get("faction") || "").trim().toLowerCase();
  const dummyHp = Number(url.searchParams.get("dummy_hp") || 0);
  const bestOnly = url.searchParams.get("best_only") === "true";
  const page = Math.min(1000, Math.max(0, Math.floor(Number(url.searchParams.get("page")) || 0)));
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
  if (faction === "imp" || faction === "pub") {
    where.push("faction = ?");
    binds.push(faction);
  }
  if (Number.isFinite(dummyHp) && dummyHp > 0) {
    where.push("dummy_hp = ?");
    binds.push(Math.round(dummyHp));
  }

  // Highest DPS per discipline under the same filters, so the summary does not depend on the page loaded.
  let best = null;
  if (page === 0) {
    const top = await env.DB.prepare(
      `SELECT discipline, MAX(dps) AS dps FROM dps_leaderboard WHERE ${where.join(" AND ")} GROUP BY discipline`
    )
      .bind(...binds)
      .all();
    best = (top.results || []).map((r) => ({ discipline: r.discipline, dps: Number(r.dps) || 0 }));
  }

  if (disciplines.length > 0) {
    where.push(`discipline IN (${disciplines.map(() => "?").join(", ")})`);
    binds.push(...disciplines);
  }
  const filter = where.join(" AND ");
  const source = bestOnly
    ? `(SELECT *, ROW_NUMBER() OVER (
         PARTITION BY submitter_id, discipline, patch, dummy_hp ORDER BY dps DESC, id
       ) AS place FROM dps_leaderboard WHERE ${filter}) WHERE place = 1`
    : `dps_leaderboard WHERE ${filter}`;
  const cols =
    "id, patch, discipline, combat_style, faction, dummy_hp, dps, duration_sec, iterations, player_name, submitter_id, submitter_username, run_config_json, rotation_json, stats_json, notes, status, reviewed_by, created_at, updated_at";
  // One extra row tells the page whether there is more to load.
  const { results } = await env.DB.prepare(
    `SELECT ${cols} FROM ${source} ORDER BY dps DESC, id LIMIT ${PAGE_SIZE + 1} OFFSET ${page * PAGE_SIZE}`
  )
    .bind(...binds)
    .all();
  const rows = results || [];

  return jsonResponse({
    entries: rows.slice(0, PAGE_SIZE).map((r) => rowToEntry(r, viewerSession, viewerIsMod)),
    has_more: rows.length > PAGE_SIZE,
    ...(best ? { best } : {}),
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
  if (!session.handle) {
    // Sessions from before the unique username was recorded
    return jsonResponse(
      { error: "Please sign out and sign in with Discord again before submitting.", reauth_required: true },
      401
    );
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

  if (!body || typeof body !== "object" || Array.isArray(body)) {
    return jsonResponse({ error: "Request body must be a JSON object." }, 400);
  }

  const discipline = normalizeDisciplineId(body.discipline);
  const specInfo = Object.hasOwn(VALID_DISCIPLINES, discipline) ? VALID_DISCIPLINES[discipline] : null;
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

  // Store a rebuilt copy, never the submitted text: other users open these files.
  try {
    runConfigObj = cleanRunConfig(runConfigObj);
    rotationObj = cleanRotation(rotationObj);
    statsObj = cleanStats(statsObj);
  } catch (err) {
    if (!(err instanceof PayloadError)) throw err;
    return jsonResponse({ error: err.message, violations: [err.message] }, 400);
  }
  runConfigJson = JSON.stringify(runConfigObj);
  rotationJson = JSON.stringify(rotationObj);
  statsJson = JSON.stringify(statsObj);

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

  // Always the signed-in Discord account's name: a name typed by the submitter could impersonate someone.
  const playerName = cleanDisplayName(session.username) || session.handle;
  const notes = String(body.notes || "").trim().slice(0, 1000);
  const isMod = isLeaderboardMod(session.sub, env);
  const status = isMod ? "approved" : "pending";
  const reviewedBy = isMod ? session.sub : null;
  const id = crypto.randomUUID();
  const now = Date.now();

  // The limits are part of the insert, so sending many submissions at once cannot get around them.
  const saved = await env.DB.prepare(
    `INSERT INTO dps_leaderboard
     (id, patch, discipline, combat_style, faction, dummy_hp, dps, duration_sec, iterations, player_name, submitter_id, submitter_username, run_config_json, rotation_json, stats_json, notes, status, reviewed_by, created_at, updated_at)
     SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
     WHERE (SELECT COUNT(*) FROM dps_leaderboard WHERE submitter_id = ? AND created_at > ?) < ?
       AND (? = 'approved' OR (SELECT COUNT(*) FROM dps_leaderboard WHERE submitter_id = ? AND status = 'pending') < ?)`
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
      session.handle,
      runConfigJson,
      rotationJson,
      statsJson,
      notes,
      status,
      reviewedBy,
      now,
      now,
      session.sub,
      now - DAY_MS,
      MAX_SUBMISSIONS_PER_DAY,
      status,
      session.sub,
      MAX_PENDING_PER_USER
    )
    .run();
  if (!saved.meta.changes) {
    return jsonResponse(
      {
        error: `Submission limit reached: up to ${MAX_PENDING_PER_USER} entries waiting for review and ${MAX_SUBMISSIONS_PER_DAY} per day. Please try again later.`,
      },
      429
    );
  }

  return jsonResponse({ ok: true, id, status }, 201);
}
