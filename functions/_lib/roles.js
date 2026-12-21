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
  return parseUploaderAllowlist(env).has(userId);
}

export function isLeaderboardMod(userId, env = {}) {
  if (!userId || typeof userId !== "string") return false;
  if (parseUploaderAllowlist(env).has(userId)) return true;
  return parseDiscordIdList(env.LEADERBOARD_MODS).has(userId);
}
