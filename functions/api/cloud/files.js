import {
  MAX_USER_FILES_BYTES,
  jsonResponse,
  validateCustomFilesMap,
  verifyOrigin,
} from "../../_lib/security.js";
import { getSession } from "../../_lib/session.js";

/** The page says whose files it is handling; refuse when another tab has signed in as someone else since. */
function accountMismatch(claimedId, session) {
  if (claimedId === session.sub) return null;
  return jsonResponse(
    { account_mismatch: true, error: "You are signed in with a different Discord account. Reload the page." },
    409
  );
}

function parseFiles(row) {
  try {
    const parsed = JSON.parse(row.files_json);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed;
  } catch (_e) {}
  return {};
}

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
    "SELECT files_json, byte_size, updated_at, sync_enabled FROM user_files WHERE user_id = ?"
  )
    .bind(session.sub)
    .first();

  if (!row) {
    return jsonResponse({
      user_id: session.sub,
      sync_enabled: true,
      files: {},
      byte_size: 0,
      max_bytes: MAX_USER_FILES_BYTES,
      updated_at: 0,
    });
  }

  return jsonResponse({
    user_id: session.sub,
    sync_enabled: Boolean(row.sync_enabled),
    files: parseFiles(row),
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

  const mismatch = accountMismatch(body && body.user_id, session);
  if (mismatch) return mismatch;

  const validation = validateCustomFilesMap(body && body.files);
  if (!validation.ok) {
    return jsonResponse({ error: validation.error }, validation.status);
  }

  const baseUpdatedAt = Number(body && body.base_updated_at) || 0;
  const force = Boolean(body && body.force);
  const enableSync = Boolean(body && body.enable_sync);

  // One conditional statement, so a delete or a newer save on another device cannot slip in between
  // a check and the write.
  const now = Date.now();
  const result = await env.DB.prepare(
    `INSERT INTO user_files (user_id, files_json, byte_size, updated_at, sync_enabled)
     VALUES (?, ?, ?, ?, 1)
     ON CONFLICT(user_id) DO UPDATE SET
       files_json = excluded.files_json,
       byte_size = excluded.byte_size,
       updated_at = excluded.updated_at,
       sync_enabled = 1
     WHERE (user_files.sync_enabled = 1 OR ? = 1)
       AND (? = 1 OR user_files.updated_at <= ?)`
  )
    .bind(session.sub, validation.serialized, validation.byteSize, now, enableSync ? 1 : 0, force ? 1 : 0, baseUpdatedAt)
    .run();

  if (!result.meta.changes) {
    const existing = await env.DB.prepare(
      "SELECT files_json, byte_size, updated_at, sync_enabled FROM user_files WHERE user_id = ?"
    )
      .bind(session.sub)
      .first();
    if (existing && !existing.sync_enabled && !enableSync) {
      return jsonResponse(
        { sync_disabled: true, error: "Cloud sync is off because you deleted your cloud data." },
        409
      );
    }
    return jsonResponse(
      {
        conflict: true,
        error: "Cloud files were updated on another device.",
        files: existing ? parseFiles(existing) : {},
        byte_size: Number(existing && existing.byte_size) || 0,
        updated_at: Number(existing && existing.updated_at) || 0,
      },
      409
    );
  }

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

  const params = new URL(request.url).searchParams;
  const mismatch = accountMismatch(params.get("user_id"), session);
  if (mismatch) return mismatch;

  // Keep an empty row that says "sync is off": without it the user's other devices would upload everything again.
  const now = Date.now();
  const statements = [
    env.DB.prepare(
      `INSERT INTO user_files (user_id, files_json, byte_size, updated_at, sync_enabled)
       VALUES (?, '{}', 0, ?, 0)
       ON CONFLICT(user_id) DO UPDATE SET
         files_json = '{}', byte_size = 0, updated_at = excluded.updated_at, sync_enabled = 0`
    ).bind(session.sub, now),
  ];
  const deleteAll = params.get("scope") === "all";
  if (deleteAll) {
    statements.push(
      env.DB.prepare("DELETE FROM dps_leaderboard WHERE submitter_id = ?").bind(session.sub),
      env.DB.prepare("UPDATE dps_leaderboard SET reviewed_by = NULL WHERE reviewed_by = ?").bind(session.sub)
    );
  }
  const results = await env.DB.batch(statements);

  return jsonResponse({
    ok: true,
    sync_enabled: false,
    updated_at: now,
    deleted_leaderboard_entries: deleteAll ? results[1].meta.changes : 0,
  });
}
