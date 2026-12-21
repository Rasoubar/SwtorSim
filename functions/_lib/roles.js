/**
 * Server-side role / allowlist checks for Galactic Axiom contributors.
 */

export function parseUploaderAllowlist(env = {}) {
  const raw = String(env.AXIOM_UPLOADERS || "");
  const ids = new Set();
  for (const token of raw.split(/[\s,]+/)) {
    const trimmed = token.trim();
    if (/^\d{15,22}$/.test(trimmed)) {
      ids.add(trimmed);
    }
  }
  return ids;
}

export function isAxiomUploader(userId, env = {}) {
  if (!userId || typeof userId !== "string") return false;
  return parseUploaderAllowlist(env).has(userId);
}
