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

function readCloud(env, session) {
  return env.DB.prepare("SELECT files_json, byte_size, updated_at, sync_enabled FROM user_files WHERE user_id = ?")
    .bind(session.sub)
    .first();
}

/**
 * Which version of the files the cloud has. The page bases its next save on `updated_at`; a new `sync_started_at`
 * tells it that the cloud saves were deleted and started again, so files missing here were not deleted one by one.
 */
function cloudVersion(row) {
  return {
    sync_enabled: !row || row.sync_enabled !== 0,
    sync_started_at: row ? row.sync_enabled : 0,
    byte_size: row ? row.byte_size : 0,
    max_bytes: MAX_USER_FILES_BYTES,
    updated_at: row ? row.updated_at : 0,
  };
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

  const row = await readCloud(env, session);
  const answer = { user_id: session.sub, ...cloudVersion(row) };
  // ?since=<updated_at>: the page already has that version, so there is no need to send the files again.
  if (row && Number(new URL(request.url).searchParams.get("since")) === row.updated_at) {
    return jsonResponse({ ...answer, unchanged: true });
  }
  return jsonResponse({ ...answer, files: row ? parseFiles(row) : {} });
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
  const enableSync = Boolean(body && body.enable_sync);

  // Accepted only when it is based on the version stored now. One conditional statement, so a delete or a newer save
  // on another device cannot slip in between a check and the write. updated_at always grows, even if clocks disagree.
  const now = Date.now();
  const saved = await env.DB.prepare(
    `INSERT INTO user_files (user_id, files_json, byte_size, updated_at, sync_enabled)
     VALUES (?, ?, ?, ?, ?)
     ON CONFLICT(user_id) DO UPDATE SET
       files_json = excluded.files_json,
       byte_size = excluded.byte_size,
       updated_at = MAX(excluded.updated_at, user_files.updated_at + 1),
       sync_enabled = CASE user_files.sync_enabled WHEN 0 THEN excluded.sync_enabled ELSE user_files.sync_enabled END
     WHERE (user_files.sync_enabled <> 0 OR ? = 1)
       AND user_files.updated_at = ?
     RETURNING byte_size, updated_at, sync_enabled`
  )
    .bind(session.sub, validation.serialized, validation.byteSize, now, now, enableSync ? 1 : 0, baseUpdatedAt)
    .first();
  if (saved) return jsonResponse({ ok: true, ...cloudVersion(saved) });

  const existing = await readCloud(env, session);
  if (existing && existing.sync_enabled === 0 && !enableSync) {
    return jsonResponse(
      { sync_disabled: true, error: "Cloud sync is off because you deleted your cloud data." },
      409
    );
  }
  return jsonResponse(
    {
      conflict: true,
      error: "Cloud files were updated on another device.",
      ...cloudVersion(existing),
      files: existing ? parseFiles(existing) : {},
    },
    409
  );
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
         files_json = '{}', byte_size = 0, updated_at = MAX(excluded.updated_at, user_files.updated_at + 1), sync_enabled = 0`
    ).bind(session.sub, now),
  ];
  const deleteAll = params.get("scope") === "all";
  if (deleteAll) {
    statements.push(
      env.DB.prepare("DELETE FROM dps_leaderboard WHERE submitter_id = ?").bind(session.sub),
      env.DB.prepare("UPDATE dps_leaderboard SET reviewed_by = NULL WHERE reviewed_by = ?").bind(session.sub),
      env.DB.prepare("UPDATE shared_presets SET saved_by = '', saved_by_name = '' WHERE saved_by = ?").bind(session.sub)
    );
  }
  const results = await env.DB.batch(statements);

  return jsonResponse({
    ok: true,
    sync_enabled: false,
    deleted_leaderboard_entries: deleteAll ? results[1].meta.changes : 0,
  });
}
