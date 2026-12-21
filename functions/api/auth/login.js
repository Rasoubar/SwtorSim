import { jsonResponse, sanitizeReturnTo } from "../../_lib/security.js";
import {
  OAUTH_STATE_COOKIE_NAME,
  OAUTH_STATE_TTL_SECONDS,
  buildCookie,
  generateRandomHex,
  isHttpsRequest,
} from "../../_lib/session.js";

export async function onRequestGet(context) {
  const { request, env } = context;
  if (!env.DISCORD_CLIENT_ID || !env.SESSION_SECRET) {
    return jsonResponse({ error: "Discord OAuth is not configured on this server." }, 503);
  }

  const reqUrl = new URL(request.url);
  const returnTo = sanitizeReturnTo(reqUrl.searchParams.get("return_to") || "/");
  const redirectUri = `${reqUrl.origin}/api/auth/callback`;
  const nonce = generateRandomHex(24);
  const stateCookieVal = `${nonce}|${encodeURIComponent(returnTo)}`;

  const discordUrl = new URL("https://discord.com/oauth2/authorize");
  discordUrl.searchParams.set("client_id", env.DISCORD_CLIENT_ID);
  discordUrl.searchParams.set("redirect_uri", redirectUri);
  discordUrl.searchParams.set("response_type", "code");
  discordUrl.searchParams.set("scope", "identify");
  discordUrl.searchParams.set("state", nonce);
  discordUrl.searchParams.set("prompt", "none");

  const headers = new Headers();
  headers.set("Location", discordUrl.toString());
  headers.set("Cache-Control", "no-store");
  headers.append(
    "Set-Cookie",
    buildCookie(OAUTH_STATE_COOKIE_NAME, stateCookieVal, {
      maxAge: OAUTH_STATE_TTL_SECONDS,
      httpOnly: true,
      secure: isHttpsRequest(request),
      sameSite: "Lax",
      path: "/",
    })
  );

  return new Response(null, { status: 302, headers });
}
