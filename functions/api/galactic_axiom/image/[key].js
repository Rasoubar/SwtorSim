const SAFE_IMAGE_KEY_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.(png|jpg|webp)$/i;

const EXT_TO_CONTENT_TYPE = {
  png: "image/png",
  jpg: "image/jpeg",
  webp: "image/webp",
};

export async function onRequestGet(context) {
  const { env, params } = context;
  if (!env.DB) {
    return new Response("Storage unavailable", { status: 503 });
  }

  const key = String((params && params.key) || "").trim();
  const match = SAFE_IMAGE_KEY_RE.exec(key);
  if (!match) {
    return new Response("Invalid image key", { status: 400 });
  }

  const row = await env.DB.prepare(
    `SELECT i.data, i.content_type FROM axiom_images i
     JOIN axiom_entries e ON e.image_key = i.image_key
     WHERE i.image_key = ? AND e.deleted_at IS NULL`
  )
    .bind(key)
    .first();
  if (!row || !row.data) {
    return new Response("Not found", { status: 404 });
  }

  const ext = match[1].toLowerCase();
  const bytes = row.data instanceof Uint8Array ? row.data : new Uint8Array(row.data);

  return new Response(bytes, {
    status: 200,
    headers: {
      "Content-Type": EXT_TO_CONTENT_TYPE[ext] || "application/octet-stream",
      "Cache-Control": "public, max-age=31536000, immutable",
      "X-Content-Type-Options": "nosniff",
    },
  });
}
