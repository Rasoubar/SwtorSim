import {
  MAX_USER_FILES_BYTES,
  jsonResponse,
  validateCustomFilesMap,
  verifyOrigin,
} from "../../_lib/security.js";
import { getSession } from "../../_lib/session.js";

export async function onRequestGet(context) {
  const { request, env } = context;
  const session = await getSession(request, env);
  if (!session) {
    return jsonResponse({ error: "Authentication required." }, 401);
  }
  if (!env.DB) {
    return jsonResponse({ error: "Cloud database binding (DB) is not configured." }, 503);
  }

  const row = await env.DB.prepare(
    "SELECT files_json, byte_size, updated_at FROM user_files WHERE user_id = ?"
  )
    .bind(session.sub)
    .first();

  if (!row) {
    return jsonResponse({
      files: {},
      byte_size: 0,
      max_bytes: MAX_USER_FILES_BYTES,
      updated_at: 0,
    });
  }

  let files = {};
  try {
    const parsed = JSON.parse(row.files_json);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      files = parsed;
    }
  } catch (_e) {
    files = {};
  }

  return jsonResponse({
    files,
    byte_size: Number(row.byte_size) || 0,
    max_bytes: MAX_USER_FILES_BYTES,
    updated_at: Number(row.updated_at) || 0,
  });
}

export async function onRequestPut(context) {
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

  // Early guard against oversized request bodies before JSON parsing
  const contentLength = Number(request.headers.get("Content-Length") || 0);
  if (contentLength > MAX_USER_FILES_BYTES + 65536) {
    return jsonResponse({ error: "Payload exceeds 1 MB cloud storage limit." }, 413);
  }

  let body;
  try {
    body = await request.json();
  } catch (_e) {
    return jsonResponse({ error: "Request body must be valid JSON." }, 400);
  }

  const validation = validateCustomFilesMap(body && body.files);
  if (!validation.ok) {
    return jsonResponse({ error: validation.error }, validation.status);
  }

  const baseUpdatedAt = Number(body && body.base_updated_at) || 0;
  const force = Boolean(body && body.force);

  if (!force) {
    const existing = await env.DB.prepare(
      "SELECT files_json, byte_size, updated_at FROM user_files WHERE user_id = ?"
    )
      .bind(session.sub)
      .first();

    if (existing && Number(existing.updated_at) > baseUpdatedAt) {
      let serverFiles = {};
      try {
        serverFiles = JSON.parse(existing.files_json);
      } catch (_e) {}
      return jsonResponse(
        {
          conflict: true,
          error: "Cloud files were updated on another device.",
          files: serverFiles,
          byte_size: Number(existing.byte_size) || 0,
          updated_at: Number(existing.updated_at) || 0,
        },
        409
      );
    }
  }

  const now = Date.now();
  await env.DB.prepare(
    `INSERT INTO user_files (user_id, files_json, byte_size, updated_at)
     VALUES (?, ?, ?, ?)
     ON CONFLICT(user_id) DO UPDATE SET
       files_json = excluded.files_json,
       byte_size = excluded.byte_size,
       updated_at = excluded.updated_at`
  )
    .bind(session.sub, validation.serialized, validation.byteSize, now)
    .run();

  return jsonResponse({
    ok: true,
    byte_size: validation.byteSize,
    max_bytes: MAX_USER_FILES_BYTES,
    updated_at: now,
  });
}

export async function onRequestDelete(context) {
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

  await env.DB.prepare("DELETE FROM user_files WHERE user_id = ?")
    .bind(session.sub)
    .run();

  return jsonResponse({ ok: true });
}
