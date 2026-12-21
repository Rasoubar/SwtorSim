/**
 * Shared security, validation, and response helpers for SwtorSim Pages Functions.
 */

export const MAX_USER_FILES_BYTES = 1024 * 1024; // 1 MB UTF-8
export const MAX_USER_FILES_COUNT = 200;
export const MAX_USER_FILE_KEY_LENGTH = 220;
export const MAX_AXIOM_IMAGE_BYTES = 850 * 1024; // 850 KB (fits safely inside D1 BLOB row limit)

const CUSTOM_FILE_KEY_RE = /^data\/(Choices|builds|run_config|rotations)\/custom\/[a-zA-Z0-9 _\-./]+\.json$/;
const RETURN_TO_RE = /^\/[a-zA-Z0-9_.\-\/?=&%]*$/;

/**
 * Authoritative map of all 24 SWTOR disciplines (matches galactic_axiom_ui.html SPEC_BY_ID).
 */
export const VALID_DISCIPLINES = Object.freeze({
  hatred: { combat_style: "assassin", faction: "imp" },
  deception: { combat_style: "assassin", faction: "imp" },
  darkness: { combat_style: "assassin", faction: "imp" },
  serenity: { combat_style: "shadow", faction: "pub" },
  infiltration: { combat_style: "shadow", faction: "pub" },
  kinetic_combat: { combat_style: "shadow", faction: "pub" },

  madness: { combat_style: "sorcerer", faction: "imp" },
  lightning: { combat_style: "sorcerer", faction: "imp" },
  corruption: { combat_style: "sorcerer", faction: "imp" },
  balance: { combat_style: "sage", faction: "pub" },
  telekinetics: { combat_style: "sage", faction: "pub" },
  seer: { combat_style: "sage", faction: "pub" },

  vengeance: { combat_style: "juggernaut", faction: "imp" },
  rage: { combat_style: "juggernaut", faction: "imp" },
  immortal: { combat_style: "juggernaut", faction: "imp" },
  vigilance: { combat_style: "guardian", faction: "pub" },
  focus: { combat_style: "guardian", faction: "pub" },
  defense: { combat_style: "guardian", faction: "pub" },

  annihilation: { combat_style: "marauder", faction: "imp" },
  carnage: { combat_style: "marauder", faction: "imp" },
  fury: { combat_style: "marauder", faction: "imp" },
  watchman: { combat_style: "sentinel", faction: "pub" },
  combat: { combat_style: "sentinel", faction: "pub" },
  concentration: { combat_style: "sentinel", faction: "pub" },

  lethality: { combat_style: "operative", faction: "imp" },
  concealment: { combat_style: "operative", faction: "imp" },
  medicine: { combat_style: "operative", faction: "imp" },
  ruffian: { combat_style: "scoundrel", faction: "pub" },
  scrapper: { combat_style: "scoundrel", faction: "pub" },
  sawbones: { combat_style: "scoundrel", faction: "pub" },

  virulence: { combat_style: "sniper", faction: "imp" },
  engineering: { combat_style: "sniper", faction: "imp" },
  marksmanship: { combat_style: "sniper", faction: "imp" },
  dirty_fighting: { combat_style: "gunslinger", faction: "pub" },
  saboteur: { combat_style: "gunslinger", faction: "pub" },
  sharpshooter: { combat_style: "gunslinger", faction: "pub" },

  innovative_ordnance: { combat_style: "mercenary", faction: "imp" },
  arsenal: { combat_style: "mercenary", faction: "imp" },
  bodyguard: { combat_style: "mercenary", faction: "imp" },
  assault_specialist: { combat_style: "commando", faction: "pub" },
  gunnery: { combat_style: "commando", faction: "pub" },
  combat_medic: { combat_style: "commando", faction: "pub" },

  pyrotech: { combat_style: "powertech", faction: "imp" },
  advanced_prototype: { combat_style: "powertech", faction: "imp" },
  shield_tech: { combat_style: "powertech", faction: "imp" },
  plasmatech: { combat_style: "vanguard", faction: "pub" },
  tactics: { combat_style: "vanguard", faction: "pub" },
  shield_specialist: { combat_style: "vanguard", faction: "pub" },
});

export function jsonResponse(body, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
      ...extraHeaders,
    },
  });
}

/**
 * Verifies Origin header on state-changing requests (POST/PUT/PATCH/DELETE) to prevent CSRF.
 */
export function verifyOrigin(request, env = {}) {
  const origin = request.headers.get("Origin");
  if (!origin) return false;

  const reqOrigin = new URL(request.url).origin;
  if (origin === reqOrigin) return true;

  const extra = String(env.ALLOWED_ORIGINS || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  return extra.includes(origin);
}

/**
 * Prevents open-redirect attacks on OAuth return_to parameters.
 */
export function sanitizeReturnTo(raw) {
  const val = String(raw || "/").trim();
  if (!val || !val.startsWith("/") || val.startsWith("//") || val.includes("\\")) {
    return "/";
  }
  if (!RETURN_TO_RE.test(val)) {
    return "/";
  }
  return val;
}

/**
 * Validates the user's swtor_custom_files map before writing to D1.
 * Returns { ok: true, serialized, byteSize } or { ok: false, error, status }.
 */
export function validateCustomFilesMap(files) {
  if (!files || typeof files !== "object" || Array.isArray(files)) {
    return { ok: false, status: 400, error: "files must be a JSON object." };
  }

  const entries = Object.entries(files);
  if (entries.length > MAX_USER_FILES_COUNT) {
    return {
      ok: false,
      status: 400,
      error: `Too many custom files (max ${MAX_USER_FILES_COUNT}).`,
    };
  }

  const clean = {};
  for (const [key, value] of entries) {
    if (typeof key !== "string" || key.length === 0 || key.length > MAX_USER_FILE_KEY_LENGTH) {
      return { ok: false, status: 400, error: "Invalid custom file path length." };
    }
    if (key.includes("..") || key.includes("\\") || key.includes("\0") || /[<>"']/.test(key)) {
      return { ok: false, status: 400, error: `Unsafe characters in path: ${key}` };
    }
    if (!CUSTOM_FILE_KEY_RE.test(key)) {
      return {
        ok: false,
        status: 400,
        error: `Path is outside allowed custom folders: ${key}`,
      };
    }
    if (typeof value !== "string") {
      return { ok: false, status: 400, error: `File content must be a string for: ${key}` };
    }
    // Verify each file's content is valid JSON
    try {
      JSON.parse(value);
    } catch (_e) {
      return { ok: false, status: 400, error: `File content is not valid JSON: ${key}` };
    }
    clean[key] = value;
  }

  const serialized = JSON.stringify(clean);
  const byteSize = new TextEncoder().encode(serialized).byteLength;
  if (byteSize > MAX_USER_FILES_BYTES) {
    return {
      ok: false,
      status: 413,
      error: `Cloud storage limit exceeded (${byteSize} bytes > ${MAX_USER_FILES_BYTES} byte max).`,
    };
  }

  return { ok: true, clean, serialized, byteSize };
}

/**
 * Inspects leading magic bytes to strictly allow PNG, JPEG, and WebP images.
 * Blocks SVG (XSS risk) and disguised non-image files.
 */
export function detectImageFormat(bytes) {
  if (!(bytes instanceof Uint8Array) || bytes.byteLength < 12) {
    return null;
  }
  // PNG: 89 50 4E 47 0D 0A 1A 0A
  if (
    bytes[0] === 0x89 &&
    bytes[1] === 0x50 &&
    bytes[2] === 0x4e &&
    bytes[3] === 0x47 &&
    bytes[4] === 0x0d &&
    bytes[5] === 0x0a &&
    bytes[6] === 0x1a &&
    bytes[7] === 0x0a
  ) {
    return { ext: "png", contentType: "image/png" };
  }
  // JPEG: FF D8 FF
  if (bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) {
    return { ext: "jpg", contentType: "image/jpeg" };
  }
  // WebP: "RIFF" .... "WEBP"
  if (
    bytes[0] === 0x52 &&
    bytes[1] === 0x49 &&
    bytes[2] === 0x46 &&
    bytes[3] === 0x46 &&
    bytes[8] === 0x57 &&
    bytes[9] === 0x45 &&
    bytes[10] === 0x42 &&
    bytes[11] === 0x50
  ) {
    return { ext: "webp", contentType: "image/webp" };
  }
  return null;
}

export function normalizeDisciplineId(raw) {
  return String(raw || "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_|_$/g, "");
}
