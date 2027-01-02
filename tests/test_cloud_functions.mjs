import assert from "node:assert/strict";
import {
  MAX_USER_FILES_BYTES,
  detectImageFormat,
  sanitizeReturnTo,
  validateCustomFilesMap,
  verifyOrigin,
} from "../functions/_lib/security.js";
import { parseDiscordIdList, resolveRoles } from "../functions/_lib/roles.js";
import {
  constantTimeEqual,
  createSessionToken,
  verifySessionToken,
} from "../functions/_lib/session.js";

async function run() {
  // 1. Origin verification (CSRF)
  assert.equal(
    verifyOrigin(new Request("https://swtorsim.pages.dev/api/cloud/files", { headers: { Origin: "https://swtorsim.pages.dev" } })),
    true
  );
  assert.equal(
    verifyOrigin(new Request("https://swtorsim.pages.dev/api/cloud/files", { headers: { Origin: "https://evil.example" } })),
    false
  );
  assert.equal(
    verifyOrigin(new Request("https://swtorsim.pages.dev/api/cloud/files")),
    false
  );
  assert.equal(
    verifyOrigin(
      new Request("https://swtorsim.pages.dev/api/cloud/files", { headers: { Origin: "http://localhost:8788" } }),
      { ALLOWED_ORIGINS: "http://localhost:8788" }
    ),
    true
  );

  // 2. Open-redirect sanitization
  assert.equal(sanitizeReturnTo("/rotation_builder.html?spec=hatred"), "/rotation_builder.html?spec=hatred");
  assert.equal(sanitizeReturnTo("//evil.com/phish"), "/");
  assert.equal(sanitizeReturnTo("https://evil.com"), "/");
  assert.equal(sanitizeReturnTo("/\\evil"), "/");

  // 3. Custom files validation (path allowlist, JSON check, XSS chars, 1 MB cap)
  const validFiles = {
    "data/rotations/custom/assassin/hatred/MyRot.json": JSON.stringify({ steps: [] }),
    "data/run_config/custom/my_cfg.json": JSON.stringify({ discipline: "hatred" }),
  };
  const okRes = validateCustomFilesMap(validFiles);
  assert.equal(okRes.ok, true);
  assert.ok(okRes.byteSize > 0 && okRes.byteSize < MAX_USER_FILES_BYTES);

  assert.equal(validateCustomFilesMap({ "../../etc/passwd.json": "{}" }).ok, false);
  assert.equal(validateCustomFilesMap({ "data/rotations/assassin/hatred/Preset.json": "{}" }).ok, false);
  assert.equal(validateCustomFilesMap({ "data/rotations/custom/<img src=x>.json": "{}" }).ok, false);
  assert.equal(validateCustomFilesMap({ "data/rotations/custom/bad.json": "not json" }).ok, false);
  const oversized = { "data/rotations/custom/huge.json": JSON.stringify({ pad: "a".repeat(MAX_USER_FILES_BYTES + 100) }) };
  assert.equal(validateCustomFilesMap(oversized).status, 413);

  // 4. Image magic-byte detection (PNG, JPEG, WebP allowed; SVG / text blocked)
  const pngBytes = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 0]);
  const jpgBytes = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0, 0, 0, 0, 0, 0, 0, 0]);
  const webpBytes = new Uint8Array([0x52, 0x49, 0x46, 0x46, 0, 0, 0, 0, 0x57, 0x45, 0x42, 0x50]);
  const svgBytes = new TextEncoder().encode('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>');

  assert.deepEqual(detectImageFormat(pngBytes), { ext: "png", contentType: "image/png" });
  assert.deepEqual(detectImageFormat(jpgBytes), { ext: "jpg", contentType: "image/jpeg" });
  assert.deepEqual(detectImageFormat(webpBytes), { ext: "webp", contentType: "image/webp" });
  assert.equal(detectImageFormat(svgBytes), null);

  // 5. Role allowlist
  const envRoles = { AXIOM_UPLOADERS: "123456789012345678, 987654321098765432, invalid_id" };
  assert.equal(parseDiscordIdList(envRoles.AXIOM_UPLOADERS).size, 2);
  assert.equal((await resolveRoles("123456789012345678", envRoles)).axiom, true);
  assert.equal((await resolveRoles("111111111111111111", envRoles)).axiom, false);

  // 6. Session token HMAC round-trip, tamper detection, and expiration
  const secret = "test-secret-with-at-least-32-characters-123456";
  const now = 1_700_000_000_000;
  const token = await createSessionToken({ id: "123456789012345678", username: "Tester", avatar: "abc123" }, secret, now);
  const verified = await verifySessionToken(token, secret, now + 1000);
  assert.equal(verified.sub, "123456789012345678");
  assert.equal(verified.username, "Tester");

  // Tampered token rejected
  const tampered = token.slice(0, -1) + (token.endsWith("A") ? "B" : "A");
  assert.equal(await verifySessionToken(tampered, secret, now + 1000), null);

  // Wrong secret rejected
  assert.equal(await verifySessionToken(token, "another-completely-different-secret-999", now + 1000), null);

  // Expired token rejected
  assert.equal(await verifySessionToken(token, secret, now + 31 * 24 * 60 * 60 * 1000), null);

  // Constant-time compare
  assert.equal(constantTimeEqual("abc", "abc"), true);
  assert.equal(constantTimeEqual("abc", "abd"), false);
  assert.equal(constantTimeEqual("abc", "ab"), false);

  console.log("[OK] All cloud function security & session tests passed.");
}

run().catch((err) => {
  console.error("[FAIL]", err);
  process.exit(1);
});
