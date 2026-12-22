/**
 * Stateless HMAC-SHA256 signed session cookies using Web Crypto.
 * Discord access/refresh tokens are never stored.
 */

export const SESSION_COOKIE_NAME = "swtor_session";
export const OAUTH_STATE_COOKIE_NAME = "swtor_oauth_state";
export const SESSION_TTL_SECONDS = 60 * 60 * 24 * 14; // 14 days
export const OAUTH_STATE_TTL_SECONDS = 60 * 10; // 10 minutes

function toBase64Url(bytes) {
  let binary = "";
  for (let i = 0; i < bytes.length; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function fromBase64Url(str) {
  const padded = str.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((str.length + 3) % 4);
  const binary = atob(padded);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

async function importHmacKey(secret) {
  const keyBytes = new TextEncoder().encode(String(secret || ""));
  if (keyBytes.byteLength < 16) {
    throw new Error("SESSION_SECRET must be at least 16 bytes.");
  }
  return crypto.subtle.importKey(
    "raw",
    keyBytes,
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign", "verify"]
  );
}

export function parseCookies(request) {
  const header = request.headers.get("Cookie") || "";
  const out = {};
  for (const part of header.split(";")) {
    const idx = part.indexOf("=");
    if (idx < 0) continue;
    const name = part.slice(0, idx).trim();
    const val = part.slice(idx + 1).trim();
    if (name) out[name] = val;
  }
  return out;
}

/** Display names are the user's own text: drop invisible and direction-changing characters used to fake a name. */
export function cleanDisplayName(raw) {
  return String(raw || "").replace(/[\p{Cc}\p{Cf}]/gu, "").trim().slice(0, 64);
}

export async function createSessionToken(user, secret, nowMs = Date.now()) {
  const iat = Math.floor(nowMs / 1000);
  const payload = {
    sub: String(user.id),
    username: cleanDisplayName(user.global_name) || cleanDisplayName(user.username) || "Discord User",
    // Unique Discord username (global_name is a free-form display name that anyone can copy)
    handle: String(user.username || "").slice(0, 64),
    avatar: user.avatar ? String(user.avatar).slice(0, 64) : null,
    iat,
    exp: iat + SESSION_TTL_SECONDS,
  };
  const payloadB64 = toBase64Url(new TextEncoder().encode(JSON.stringify(payload)));
  const key = await importHmacKey(secret);
  const sig = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(payloadB64));
  const sigB64 = toBase64Url(new Uint8Array(sig));
  return `${payloadB64}.${sigB64}`;
}

export async function verifySessionToken(token, secret, nowMs = Date.now()) {
  if (!token || typeof token !== "string") return null;
  const parts = token.split(".");
  if (parts.length !== 2) return null;
  const [payloadB64, sigB64] = parts;
  if (!payloadB64 || !sigB64) return null;

  try {
    const key = await importHmacKey(secret);
    const sigBytes = fromBase64Url(sigB64);
    const valid = await crypto.subtle.verify(
      "HMAC",
      key,
      sigBytes,
      new TextEncoder().encode(payloadB64)
    );
    if (!valid) return null;

    const payload = JSON.parse(new TextDecoder().decode(fromBase64Url(payloadB64)));
    if (!payload || typeof payload.sub !== "string" || !/^\d{15,22}$/.test(payload.sub)) {
      return null;
    }
    const nowSec = Math.floor(nowMs / 1000);
    if (typeof payload.exp !== "number" || payload.exp <= nowSec) {
      return null;
    }
    return payload;
  } catch (_e) {
    return null;
  }
}

export async function getSession(request, env) {
  if (!env || !env.SESSION_SECRET) return null;
  const cookies = parseCookies(request);
  const token = cookies[SESSION_COOKIE_NAME];
  if (!token) return null;
  return verifySessionToken(token, env.SESSION_SECRET);
}

export function isHttpsRequest(request) {
  return new URL(request.url).protocol === "https:";
}

export function buildCookie(name, value, { maxAge, httpOnly = true, secure = true, sameSite = "Lax", path = "/" }) {
  const parts = [`${name}=${value}`, `Path=${path}`, `SameSite=${sameSite}`];
  if (typeof maxAge === "number") parts.push(`Max-Age=${maxAge}`);
  if (httpOnly) parts.push("HttpOnly");
  if (secure) parts.push("Secure");
  return parts.join("; ");
}

export function buildSessionCookie(token, secure) {
  return buildCookie(SESSION_COOKIE_NAME, token, {
    maxAge: SESSION_TTL_SECONDS,
    httpOnly: true,
    secure,
    sameSite: "Lax",
    path: "/",
  });
}

export function buildClearSessionCookie(secure) {
  return buildCookie(SESSION_COOKIE_NAME, "", {
    maxAge: 0,
    httpOnly: true,
    secure,
    sameSite: "Lax",
    path: "/",
  });
}

export function buildDiscordAvatarUrl(sub, avatar) {
  if (sub && avatar && /^[a-zA-Z0-9_-]+$/.test(avatar)) {
    return `https://cdn.discordapp.com/avatars/${sub}/${avatar}.png?size=64`;
  }
  return null;
}

export function generateRandomHex(byteLength = 32) {
  const bytes = new Uint8Array(byteLength);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export function constantTimeEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) {
    return false;
  }
  let diff = 0;
  for (let i = 0; i < a.length; i++) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}
