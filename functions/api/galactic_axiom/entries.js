import { isAxiomUploader } from "../../_lib/roles.js";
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

function rowToPublicEntry(row) {
  let loadout = null;
  if (row.loadout_json) {
    try {
      const parsed = JSON.parse(row.loadout_json);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        loadout = parsed;
      }
    } catch (_e) {}
  }
  const filename = String(row.r2_key || "").replace(/^axiom\//, "");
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
    uploaded_by: row.uploaded_by,
    source: "cloud",
  };
}

export async function onRequestGet(context) {
  const { env } = context;
  if (!env.DB) {
    return jsonResponse({ entries: [], cloud_available: false });
  }

  const { results } = await env.DB.prepare(
    `SELECT id, title, discipline, combat_style, faction, r2_key, author, loadout_json, notes, uploaded_by, updated_at
     FROM axiom_entries
     ORDER BY updated_at DESC`
  ).all();

  return jsonResponse({
    entries: (results || []).map(rowToPublicEntry),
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
  if (!isAxiomUploader(session.sub, env)) {
    return jsonResponse({ error: "Your Discord account is not authorized to upload Galactic Axiom images." }, 403);
  }
  if (!env.DB || !env.AXIOM_BUCKET) {
    return jsonResponse({ error: "Cloud storage bindings (DB / AXIOM_BUCKET) are not configured." }, 503);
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
    return jsonResponse({ error: `Image exceeds ${MAX_AXIOM_IMAGE_BYTES / (1024 * 1024)} MB limit.` }, 413);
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
  const filename = `${id}.${detected.ext}`;
  const r2Key = `axiom/${filename}`;
  const now = Date.now();

  // Write binary to R2 first, then insert metadata into D1 (rollback R2 on DB failure)
  await env.AXIOM_BUCKET.put(r2Key, bytes, {
    httpMetadata: {
      contentType: detected.contentType,
      cacheControl: "public, max-age=31536000, immutable",
    },
    customMetadata: {
      entryId: id,
      uploadedBy: session.sub,
    },
  });

  try {
    await env.DB.prepare(
      `INSERT INTO axiom_entries
       (id, title, discipline, combat_style, faction, r2_key, content_type, byte_size, author, loadout_json, notes, uploaded_by, created_at, updated_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
    )
      .bind(
        id,
        title,
        discipline,
        specInfo.combat_style,
        specInfo.faction,
        r2Key,
        detected.contentType,
        bytes.byteLength,
        author,
        loadoutJson,
        notes,
        session.sub,
        now,
        now
      )
      .run();
  } catch (err) {
    await env.AXIOM_BUCKET.delete(r2Key).catch(() => {});
    return jsonResponse({ error: "Failed to save entry metadata." }, 500);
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
        r2_key: r2Key,
        author,
        loadout_json: loadoutJson,
        notes,
        uploaded_by: session.sub,
        updated_at: now,
      }),
    },
    201
  );
}
