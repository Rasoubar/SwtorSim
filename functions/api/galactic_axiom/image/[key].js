const SAFE_IMAGE_KEY_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.(png|jpg|webp)$/i;

const EXT_TO_CONTENT_TYPE = {
  png: "image/png",
  jpg: "image/jpeg",
  webp: "image/webp",
};

export async function onRequestGet(context) {
  const { env, params } = context;
  if (!env.AXIOM_BUCKET) {
    return new Response("Storage unavailable", { status: 503 });
  }

  const key = String(params && params.key || "").trim();
  const match = SAFE_IMAGE_KEY_RE.exec(key);
  if (!match) {
    return new Response("Invalid image key", { status: 400 });
  }

  const obj = await env.AXIOM_BUCKET.get(`axiom/${key}`);
  if (!obj) {
    return new Response("Not found", { status: 404 });
  }

  const ext = match[1].toLowerCase();
  const headers = new Headers();
  headers.set("Content-Type", EXT_TO_CONTENT_TYPE[ext] || "application/octet-stream");
  headers.set("Cache-Control", "public, max-age=31536000, immutable");
  headers.set("X-Content-Type-Options", "nosniff");
  if (obj.httpEtag) {
    headers.set("ETag", obj.httpEtag);
  }

  return new Response(obj.body, { status: 200, headers });
}
