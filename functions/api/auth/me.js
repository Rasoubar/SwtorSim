import { resolveRoles } from "../../_lib/roles.js";
import { jsonResponse } from "../../_lib/security.js";
import { buildDiscordAvatarUrl, getSession } from "../../_lib/session.js";

export async function onRequestGet(context) {
  const { request, env } = context;
  const session = await getSession(request, env);
  if (!session) {
    return jsonResponse({
      signed_in: false,
      oauth_configured: Boolean(env.DISCORD_CLIENT_ID && env.SESSION_SECRET),
    });
  }

  const roles = await resolveRoles(session.sub, env);
  return jsonResponse({
    signed_in: true,
    oauth_configured: true,
    user: {
      id: session.sub,
      username: session.username,
      avatar_url: buildDiscordAvatarUrl(session.sub, session.avatar),
      is_axiom_uploader: roles.axiom,
      is_leaderboard_mod: roles.moderator,
    },
  });
}
