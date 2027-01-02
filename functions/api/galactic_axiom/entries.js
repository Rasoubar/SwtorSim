import { canManageAxiomEntry, resolveRoles, roleRefusal } from "../../_lib/roles.js";
import {
  MAX_AXIOM_IMAGE_BYTES,
  VALID_DISCIPLINES,
  detectImageFormat,
  jsonResponse,
  normalizeDisciplineId,
  verifyOrigin,
} from "../../_lib/security.js";
import { getSession } from "../../_lib/session.js";

function formatDateLabel(epochMs) {
  const d = new Date(Number(epochMs) || Date.now());
  return d.toISOString().slice(0, 10);
}

/** Statements that permanently remove entries deleted more than 30 days ago, with their images. */
export function purgeStatements(env, now = Date.now()) {
  const cutoff = now - 30 * 24 * 60 * 60 * 1000;
  return [
    env.DB.prepare(
      "DELETE FROM axiom_images WHERE image_key IN (SELECT image_key FROM axiom_entries WHERE deleted_at < ?)"
    ).bind(cutoff),
    env.DB.prepare("DELETE FROM axiom_entries WHERE deleted_at < ?").bind(cutoff),
  ];
}

function rowToPublicEntry(row, canManage = false) {
  let loadout = null;
  if (row.loadout_json) {
    try {
      const parsed = JSON.parse(row.loadout_json);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        loadout = parsed;
      }
    } catch (_e) {}
  }
  const filename = String(row.image_key || "").trim();
  return {
    id: row.id,
    title: row.title,
    discipline: row.discipline,
    combat_style: row.combat_style,
    faction: row.faction,
    image: `/api/galactic_axiom/image/${filename}`,
    author: row.author || "",
    updated: formatDateLabel(row.updated_at),
    loadout,
    notes: row.notes || "",
    source: "cloud",
    can_manage: canManage,
    ...(row.deleted_at ? { deleted: formatDateLabel(row.deleted_at) } : {}),
  };
}

export async function onRequestGet(context) {
  const { request, env } = context;
  if (!env.DB) {
    return jsonResponse({ entries: [], cloud_available: false });
  }
  const session = await getSession(request, env);
  const userId = session ? session.sub : "";
  const roles = await resolveRoles(userId, env);
  const showDeleted = new URL(request.url).searchParams.get("deleted") === "true";
  if (showDeleted && !roles.axiom) {
    const { status, error } = roleRefusal(roles, "Not authorized to view deleted entries.");
    return jsonResponse({ error }, status);
  }

  // Deleted entries are listed only to those who can restore them: the uploader, or an admin.
  const binds = [];
  let where = "deleted_at IS NULL";
  if (showDeleted) {
    where = "deleted_at IS NOT NULL";
    if (!roles.admin) {
      where += " AND uploaded_by = ?";
      binds.push(userId);
    }
  }

  const { results } = await env.DB.prepare(
    `SELECT id, title, discipline, combat_style, faction, image_key, author, loadout_json, notes, uploaded_by, updated_at, deleted_at
     FROM axiom_entries
     WHERE ${where}
     ORDER BY updated_at DESC`
  )
    .bind(...binds)
    .all();

  return jsonResponse({
    entries: (results || []).map((row) => rowToPublicEntry(row, canManageAxiomEntry(userId, row, roles))),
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
  const roles = await resolveRoles(session.sub, env);
  if (!roles.axiom) {
    const { status, error } = roleRefusal(roles, "Your Discord account is not authorized to upload Galactic Axiom images.");
    return jsonResponse({ error }, status);
  }
  if (!env.DB) {
    return jsonResponse({ error: "Cloud database binding (DB) is not configured." }, 503);
  }

  let formData;
  try {
    formData = await request.formData();
  } catch (_e) {
    return jsonResponse({ error: "Expected multipart/form-data upload." }, 400);
  }

  const file = formData.get("file");
  if (!file || typeof file.arrayBuffer !== "function") {
    return jsonResponse({ error: "Missing image file." }, 400);
  }

  const buffer = await file.arrayBuffer();
  const bytes = new Uint8Array(buffer);
  if (bytes.byteLength === 0) {
    return jsonResponse({ error: "Uploaded file is empty." }, 400);
  }
  if (bytes.byteLength > MAX_AXIOM_IMAGE_BYTES) {
    return jsonResponse(
      { error: `Image exceeds ${Math.round(MAX_AXIOM_IMAGE_BYTES / 1024)} KB limit (enable WebP compression).` },
      413
    );
  }

  const detected = detectImageFormat(bytes);
  if (!detected) {
    return jsonResponse(
      { error: "Unsupported image format. Only valid PNG, JPEG, and WebP images are allowed." },
      400
    );
  }

  const discipline = normalizeDisciplineId(formData.get("discipline"));
  const specInfo = VALID_DISCIPLINES[discipline];
  if (!specInfo) {
    return jsonResponse({ error: "Invalid SWTOR discipline selected." }, 400);
  }

  const title = String(formData.get("title") || "").trim().slice(0, 120);
  if (!title) {
    return jsonResponse({ error: "Title is required." }, 400);
  }

  const author = String(formData.get("author") || session.username || "").trim().slice(0, 80);
  const notes = String(formData.get("notes") || "").trim().slice(0, 2000);
  let loadoutJson = null;
  const rawLoadout = String(formData.get("loadout_json") || "").trim();
  if (rawLoadout) {
    try {
      const parsed = JSON.parse(rawLoadout);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        loadoutJson = JSON.stringify(parsed).slice(0, 2000);
      }
    } catch (_e) {
      return jsonResponse({ error: "loadout_json must be a valid JSON object." }, 400);
    }
  }

  const id = crypto.randomUUID();
  const imageKey = `${id}.${detected.ext}`;
  const now = Date.now();

  try {
    await env.DB.batch([
      env.DB.prepare(
        `INSERT INTO axiom_images (image_key, data, content_type, byte_size, created_at)
         VALUES (?, ?, ?, ?, ?)`
      ).bind(imageKey, bytes, detected.contentType, bytes.byteLength, now),
      env.DB.prepare(
        `INSERT INTO axiom_entries
         (id, title, discipline, combat_style, faction, image_key, content_type, byte_size, author, loadout_json, notes, uploaded_by, created_at, updated_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
      ).bind(
        id,
        title,
        discipline,
        specInfo.combat_style,
        specInfo.faction,
        imageKey,
        detected.contentType,
        bytes.byteLength,
        author,
        loadoutJson,
        notes,
        session.sub,
        now,
        now
      ),
      ...purgeStatements(env, now),
    ]);
  } catch (_err) {
    return jsonResponse({ error: "Failed to save image and entry metadata." }, 500);
  }

  return jsonResponse(
    {
      ok: true,
      entry: rowToPublicEntry({
        id,
        title,
        discipline,
        combat_style: specInfo.combat_style,
        faction: specInfo.faction,
        image_key: imageKey,
        author,
        loadout_json: loadoutJson,
        notes,
        updated_at: now,
      }),
    },
    201
  );
}
