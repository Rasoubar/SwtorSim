/**
 * Server-side role checks for Galactic Axiom members and DPS Leaderboard moderators.
 *
 * An Axiom member is someone with the Axiom role on the Discord server (asked through the site's bot), or someone on
 * the AXIOM_UPLOADERS list. Everything a role allows is decided here, in one object: resolveRoles() is async, and its
 * answer has to be awaited before any of its fields can be read.
 */

const ROLE_CACHE_MS = 5 * 60 * 1000; // a role that was given or taken away counts after at most this long
const ROLE_CACHE_SIZE = 1000;
const roleCache = new Map(); // "guild:role:user" -> { member, until }

export function parseDiscordIdList(raw) {
  const ids = new Set();
  for (const token of String(raw || "").split(/[\s,]+/)) {
    const trimmed = token.trim();
    if (/^\d{15,22}$/.test(trimmed)) {
      ids.add(trimmed);
    }
  }
  return ids;
}

/** true / false: has the Axiom role or not. null: Discord could not be asked, so nobody knows. */
async function hasDiscordRole(userId, env, now) {
  const [guild] = parseDiscordIdList(env.DISCORD_GUILD_ID);
  const [role] = parseDiscordIdList(env.DISCORD_AXIOM_ROLE_ID);
  if (!guild || !role || !env.DISCORD_BOT_TOKEN) return false; // not set up: only the lists count
  const key = `${guild}:${role}:${userId}`;
  const known = roleCache.get(key);
  if (known && known.until > now) return known.member;

  let member;
  try {
    const res = await fetch(`https://discord.com/api/v10/guilds/${guild}/members/${userId}`, {
      headers: { Authorization: `Bot ${env.DISCORD_BOT_TOKEN}` },
      signal: AbortSignal.timeout(4000),
    });
    const data = await res.json().catch(() => null);
    // 10007 / 10013: this person is not on the server. Any other failure says nothing about the person.
    if (res.status === 404 && data && (data.code === 10007 || data.code === 10013)) member = false;
    else if (res.ok && data && Array.isArray(data.roles)) member = data.roles.includes(role);
    else return null;
  } catch (_e) {
    return null;
  }
  if (roleCache.size >= ROLE_CACHE_SIZE) roleCache.clear();
  roleCache.set(key, { member, until: now + ROLE_CACHE_MS });
  return member;
}

/**
 * What this account may do:
 * - axiom: upload Galactic Axiom images and change the presets everyone gets
 * - admin: also manage other people's images, and delete presets that members added
 * - moderator: review leaderboard entries (Axiom members may, too)
 * - unverified: Discord could not be asked about the role, so the answers above may be too strict
 */
export async function resolveRoles(userId, env = {}, now = Date.now()) {
  if (typeof userId !== "string" || !/^\d{15,22}$/.test(userId)) {
    return { axiom: false, admin: false, moderator: false, unverified: false };
  }
  const admin = parseDiscordIdList(env.AXIOM_ADMINS).has(userId);
  const listed = parseDiscordIdList(env.AXIOM_UPLOADERS).has(userId);
  const role = listed ? true : await hasDiscordRole(userId, env, now);
  const member = role === true;
  return {
    axiom: member || admin,
    admin,
    moderator: member || parseDiscordIdList(env.LEADERBOARD_MODS).has(userId),
    unverified: role === null,
  };
}

/** Admins manage every Galactic Axiom image; other members only their own. */
export function canManageAxiomEntry(userId, row, roles) {
  return roles.admin || (roles.axiom && row.uploaded_by === userId);
}

/** The status and text for someone who is refused: a role that could not be checked is no reason to say "not allowed". */
export function roleRefusal(roles, message) {
  return roles.unverified
    ? { status: 503, error: "Discord could not be reached to check your role. Please try again in a moment." }
    : { status: 403, error: message };
}
