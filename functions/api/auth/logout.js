import { jsonResponse, verifyOrigin } from "../../_lib/security.js";
import { buildClearSessionCookie, isHttpsRequest } from "../../_lib/session.js";

export async function onRequestPost(context) {
  const { request, env } = context;
  if (!verifyOrigin(request, env)) {
    return jsonResponse({ error: "Invalid request origin." }, 403);
  }
  return jsonResponse(
    { ok: true },
    200,
    { "Set-Cookie": buildClearSessionCookie(isHttpsRequest(request)) }
  );
}
