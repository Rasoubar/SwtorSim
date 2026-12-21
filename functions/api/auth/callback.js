import { jsonResponse, sanitizeReturnTo } from "../../_lib/security.js";
import {
  OAUTH_STATE_COOKIE_NAME,
  buildCookie,
  buildSessionCookie,
  constantTimeEqual,
  createSessionToken,
  isHttpsRequest,
  parseCookies,
} from "../../_lib/session.js";

function clearStateCookie(secure) {
  return buildCookie(OAUTH_STATE_COOKIE_NAME, "", {
    maxAge: 0,
    httpOnly: true,
    secure,
    sameSite: "Lax",
    path: "/",
  });
}

export async function onRequestGet(context) {
  const { request, env } = context;
  const secure = isHttpsRequest(request);

  if (!env.DISCORD_CLIENT_ID || !env.DISCORD_CLIENT_SECRET || !env.SESSION_SECRET) {
    return jsonResponse({ error: "Discord OAuth is not configured on this server." }, 503);
  }

  const reqUrl = new URL(request.url);
  const oauthError = reqUrl.searchParams.get("error");
  if (oauthError) {
    const headers = new Headers({ Location: "/", "Cache-Control": "no-store" });
    headers.append("Set-Cookie", clearStateCookie(secure));
    return new Response(null, { status: 302, headers });
  }

  const code = reqUrl.searchParams.get("code") || "";
  const stateParam = reqUrl.searchParams.get("state") || "";
  const cookies = parseCookies(request);
  const rawStateCookie = cookies[OAUTH_STATE_COOKIE_NAME] || "";
  const sepIdx = rawStateCookie.indexOf("|");
  const expectedNonce = sepIdx >= 0 ? rawStateCookie.slice(0, sepIdx) : "";
  let returnTo = "/";
  if (sepIdx >= 0) {
    try {
      returnTo = sanitizeReturnTo(decodeURIComponent(rawStateCookie.slice(sepIdx + 1)));
    } catch (_e) {
      returnTo = "/";
    }
  }

  if (!code || !stateParam || !expectedNonce || !constantTimeEqual(stateParam, expectedNonce)) {
    return jsonResponse(
      { error: "Invalid or expired OAuth state. Please try signing in again." },
      400,
      { "Set-Cookie": clearStateCookie(secure) }
    );
  }

  const redirectUri = `${reqUrl.origin}/api/auth/callback`;
  const tokenBody = new URLSearchParams({
    client_id: env.DISCORD_CLIENT_ID,
    client_secret: env.DISCORD_CLIENT_SECRET,
    grant_type: "authorization_code",
    code,
    redirect_uri: redirectUri,
  });

  const tokenRes = await fetch("https://discord.com/api/oauth2/token", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: tokenBody.toString(),
  });

  if (!tokenRes.ok) {
    return jsonResponse(
      { error: "Failed to complete Discord sign-in." },
      502,
      { "Set-Cookie": clearStateCookie(secure) }
    );
  }

  const tokenData = await tokenRes.json();
  const accessToken = tokenData && tokenData.access_token;
  const grantedScope = String((tokenData && tokenData.scope) || "").trim();
  if (!accessToken) {
    return jsonResponse(
      { error: "Discord did not return an access token." },
      502,
      { "Set-Cookie": clearStateCookie(secure) }
    );
  }

  // Fail closed if Discord returned anything other than the minimal `identify` scope.
  if (grantedScope !== "identify") {
    await fetch("https://discord.com/api/oauth2/token/revoke", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({
        client_id: env.DISCORD_CLIENT_ID,
        client_secret: env.DISCORD_CLIENT_SECRET,
        token: accessToken,
      }).toString(),
    }).catch(() => {});
    return jsonResponse(
      { error: "Unexpected OAuth scope returned by Discord." },
      400,
      { "Set-Cookie": clearStateCookie(secure) }
    );
  }

  const userRes = await fetch("https://discord.com/api/users/@me", {
    headers: { Authorization: `Bearer ${accessToken}` },
  });

  // Immediately revoke Discord's access token so it is dead on Discord's servers within milliseconds.
  await fetch("https://discord.com/api/oauth2/token/revoke", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      client_id: env.DISCORD_CLIENT_ID,
      client_secret: env.DISCORD_CLIENT_SECRET,
      token: accessToken,
    }).toString(),
  }).catch(() => {});

  if (!userRes.ok) {
    return jsonResponse(
      { error: "Failed to fetch Discord user profile." },
      502,
      { "Set-Cookie": clearStateCookie(secure) }
    );
  }

  const discordUser = await userRes.json();
  if (!discordUser || !discordUser.id) {
    return jsonResponse(
      { error: "Discord profile response was incomplete." },
      502,
      { "Set-Cookie": clearStateCookie(secure) }
    );
  }

  // Discard Discord access/refresh tokens immediately; issue our own signed session cookie.
  const sessionToken = await createSessionToken(discordUser, env.SESSION_SECRET);

  const headers = new Headers();
  headers.set("Location", returnTo);
  headers.set("Cache-Control", "no-store");
  headers.append("Set-Cookie", clearStateCookie(secure));
  headers.append("Set-Cookie", buildSessionCookie(sessionToken, secure));

  return new Response(null, { status: 302, headers });
}
