import { isAxiomUploader } from "../../../_lib/roles.js";
import {
  MAX_AXIOM_IMAGE_BYTES,
  VALID_DISCIPLINES,
  detectImageFormat,
  jsonResponse,
  normalizeDisciplineId,
  verifyOrigin,
} from "../../../_lib/security.js";
import { getSession } from "../../../_lib/session.js";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export async function onRequestPatch(context) {
  const { request, env, params } = context;
  if (!verifyOrigin(request, env)) {
    return jsonResponse({ error: "Invalid request origin." }, 403);
  }
  const session = await getSession(request, env);
  if (!session) {
    return jsonResponse({ error: "Authentication required." }, 401);
  }
  if (!isAxiomUploader(session.sub, env)) {
    return jsonResponse({ error: "Not authorized to edit Galactic Axiom entries." }, 403);
  }
  if (!env.DB) {
    return jsonResponse({ error: "Cloud database binding (DB) is not configured." }, 503);
  }

  const id = String((params && params.id) || "").trim();
  if (!UUID_RE.test(id)) {
    return jsonResponse({ error: "Invalid entry ID." }, 400);
  }

  const existing = await env.DB.prepare("SELECT * FROM axiom_entries WHERE id = ?")
    .bind(id)
    .first();
  if (!existing) {
    return jsonResponse({ error: "Entry not found." }, 404);
  }

  let title = existing.title;
  let discipline = existing.discipline;
  let combatStyle = existing.combat_style;
  let faction = existing.faction;
  let author = existing.author;
  let notes = existing.notes;
  let loadoutJson = existing.loadout_json;
  let imageKey = existing.image_key;
  let contentType = existing.content_type;
  let byteSize = existing.byte_size;
  let newImageBytes = null;
  let oldImageKeyToDelete = null;

  const reqContentType = request.headers.get("Content-Type") || "";
  if (reqContentType.includes("multipart/form-data")) {
    const formData = await request.formData();
    if (formData.has("title")) {
      const t = String(formData.get("title") || "").trim().slice(0, 120);
      if (!t) return jsonResponse({ error: "Title cannot be empty." }, 400);
      title = t;
    }
    if (formData.has("discipline")) {
      const disc = normalizeDisciplineId(formData.get("discipline"));
      const specInfo = VALID_DISCIPLINES[disc];
      if (!specInfo) return jsonResponse({ error: "Invalid discipline." }, 400);
      discipline = disc;
      combatStyle = specInfo.combat_style;
      faction = specInfo.faction;
    }
    if (formData.has("author")) author = String(formData.get("author") || "").trim().slice(0, 80);
    if (formData.has("notes")) notes = String(formData.get("notes") || "").trim().slice(0, 2000);
    if (formData.has("loadout_json")) {
      const raw = String(formData.get("loadout_json") || "").trim();
      if (!raw) {
        loadoutJson = null;
      } else {
        try {
          const parsed = JSON.parse(raw);
          if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
            loadoutJson = JSON.stringify(parsed).slice(0, 2000);
          }
        } catch (_e) {
          return jsonResponse({ error: "loadout_json must be valid JSON." }, 400);
        }
      }
    }

    const file = formData.get("file");
    if (file && typeof file.arrayBuffer === "function" && file.size > 0) {
      const bytes = new Uint8Array(await file.arrayBuffer());
      if (bytes.byteLength > MAX_AXIOM_IMAGE_BYTES) {
        return jsonResponse(
          { error: `Image exceeds ${Math.round(MAX_AXIOM_IMAGE_BYTES / 1024)} KB limit.` },
          413
        );
      }
      const detected = detectImageFormat(bytes);
      if (!detected) {
        return jsonResponse({ error: "Only valid PNG, JPEG, and WebP images are allowed." }, 400);
      }
      oldImageKeyToDelete = existing.image_key;
      imageKey = `${crypto.randomUUID()}.${detected.ext}`;
      contentType = detected.contentType;
      byteSize = bytes.byteLength;
      newImageBytes = bytes;
    }
  } else {
    let body;
    try {
      body = await request.json();
    } catch (_e) {
      return jsonResponse({ error: "Invalid JSON body." }, 400);
    }
    if (body.title !== undefined) {
      const t = String(body.title || "").trim().slice(0, 120);
      if (!t) return jsonResponse({ error: "Title cannot be empty." }, 400);
      title = t;
    }
    if (body.discipline !== undefined) {
      const disc = normalizeDisciplineId(body.discipline);
      const specInfo = VALID_DISCIPLINES[disc];
      if (!specInfo) return jsonResponse({ error: "Invalid discipline." }, 400);
      discipline = disc;
      combatStyle = specInfo.combat_style;
      faction = specInfo.faction;
    }
    if (body.author !== undefined) author = String(body.author || "").trim().slice(0, 80);
    if (body.notes !== undefined) notes = String(body.notes || "").trim().slice(0, 2000);
  }

  const now = Date.now();
  const stmts = [];
  if (newImageBytes) {
    stmts.push(
      env.DB.prepare(
        `INSERT INTO axiom_images (image_key, data, content_type, byte_size, created_at)
         VALUES (?, ?, ?, ?, ?)`
      ).bind(imageKey, newImageBytes, contentType, byteSize, now)
    );
  }
  stmts.push(
    env.DB.prepare(
      `UPDATE axiom_entries
       SET title = ?, discipline = ?, combat_style = ?, faction = ?, image_key = ?, content_type = ?, byte_size = ?, author = ?, loadout_json = ?, notes = ?, updated_at = ?
       WHERE id = ?`
    ).bind(
      title,
      discipline,
      combatStyle,
      faction,
      imageKey,
      contentType,
      byteSize,
      author,
      loadoutJson,
      notes,
      now,
      id
    )
  );
  if (oldImageKeyToDelete && oldImageKeyToDelete !== imageKey) {
    stmts.push(env.DB.prepare("DELETE FROM axiom_images WHERE image_key = ?").bind(oldImageKeyToDelete));
  }

  try {
    await env.DB.batch(stmts);
  } catch (_err) {
    return jsonResponse({ error: "Failed to update entry." }, 500);
  }

  return jsonResponse({
    ok: true,
    id,
    image: `/api/galactic_axiom/image/${imageKey}`,
    updated: new Date(now).toISOString().slice(0, 10),
  });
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
  if (!isAxiomUploader(session.sub, env)) {
    return jsonResponse({ error: "Not authorized to delete Galactic Axiom entries." }, 403);
  }
  if (!env.DB) {
    return jsonResponse({ error: "Cloud database binding (DB) is not configured." }, 503);
  }

  const id = String((params && params.id) || "").trim();
  if (!UUID_RE.test(id)) {
    return jsonResponse({ error: "Invalid entry ID." }, 400);
  }

  const existing = await env.DB.prepare("SELECT image_key FROM axiom_entries WHERE id = ?")
    .bind(id)
    .first();
  if (!existing) {
    return jsonResponse({ error: "Entry not found." }, 404);
  }

  const stmts = [env.DB.prepare("DELETE FROM axiom_entries WHERE id = ?").bind(id)];
  if (existing.image_key) {
    stmts.push(env.DB.prepare("DELETE FROM axiom_images WHERE image_key = ?").bind(existing.image_key));
  }
  await env.DB.batch(stmts);

  return jsonResponse({ ok: true, id });
}
