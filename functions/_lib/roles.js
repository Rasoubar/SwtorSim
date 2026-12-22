/**
 * Server-side role / allowlist checks for Galactic Axiom contributors and DPS Leaderboard moderators.
 */

function parseDiscordIdList(raw) {
  const ids = new Set();
  for (const token of String(raw || "").split(/[\s,]+/)) {
    const trimmed = token.trim();
    if (/^\d{15,22}$/.test(trimmed)) {
      ids.add(trimmed);
    }
  }
  return ids;
}

export function parseUploaderAllowlist(env = {}) {
  return parseDiscordIdList(env.AXIOM_UPLOADERS);
}

export function isAxiomUploader(userId, env = {}) {
  if (!userId || typeof userId !== "string") return false;
  return parseUploaderAllowlist(env).has(userId) || isAxiomAdmin(userId, env);
}

/** Admins manage every Galactic Axiom image; other uploaders only their own. */
export function isAxiomAdmin(userId, env = {}) {
  if (!userId || typeof userId !== "string") return false;
  return parseDiscordIdList(env.AXIOM_ADMINS).has(userId);
}

export function canManageAxiomEntry(userId, row, env = {}) {
  return isAxiomAdmin(userId, env) || (isAxiomUploader(userId, env) && row.uploaded_by === userId);
}

export function isLeaderboardMod(userId, env = {}) {
  if (!userId || typeof userId !== "string") return false;
  if (parseUploaderAllowlist(env).has(userId)) return true;
  return parseDiscordIdList(env.LEADERBOARD_MODS).has(userId);
}
