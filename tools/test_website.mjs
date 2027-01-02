/**
 * Test copy of the whole website on this computer: the built pages in dist/ with the real server code in functions/.
 * Start it with test_website.bat. Nothing here reaches Cloudflare, Discord or the live site:
 * - the database is a file in .wrangler/ (not in git) and stays until "Empty the test database" is pressed;
 * - "Sign in with Discord" opens a list of made-up people with different rights.
 */
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { makeEnv } from "../tests/cloud_harness.mjs";
import { sanitizeReturnTo } from "../functions/_lib/security.js";
import { buildSessionCookie, createSessionToken, generateRandomHex } from "../functions/_lib/session.js";

const ROOT = fileURLToPath(new URL("../", import.meta.url));
const DIST = path.join(ROOT, "dist");
const DATABASE = path.join(ROOT, ".wrangler", "test_website.sqlite");
// The pages use the engine in the browser only on port 8080; on other local ports they expect the Python server.
const PORT = 8080;
const ADDRESS = `http://localhost:${PORT}`;
const TYPES = {
  ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".json": "application/json", ".zip": "application/zip",
  ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp", ".svg": "image/svg+xml", ".md": "text/plain; charset=utf-8",
};
const PEOPLE = {
  admin: { id: "100000000000000001", username: "test_admin", global_name: "Test Admin", rights: "Admin and Axiom member, like you" },
  member: { id: "100000000000000002", username: "test_member", global_name: "Test Member", rights: "Axiom member" },
  visitor: { id: "100000000000000003", username: "test_visitor", global_name: "Test Visitor", rights: "Normal visitor, no special rights" },
  visitor2: { id: "100000000000000004", username: "test_visitor_2", global_name: "Test Visitor 2", rights: "Another normal visitor" },
};

fs.mkdirSync(path.dirname(DATABASE), { recursive: true });
const env = Object.assign(makeEnv(undefined, DATABASE), {
  SESSION_SECRET: generateRandomHex(),
  AXIOM_ADMINS: PEOPLE.admin.id,
  AXIOM_UPLOADERS: `${PEOPLE.admin.id},${PEOPLE.member.id}`,
  LEADERBOARD_MODS: "",
});

/** Like Cloudflare: functions/api/x.js answers /api/x, and a file named [id].js answers any last part. */
async function findFunction(pathname) {
  const parts = pathname.split("/").filter(Boolean);
  if (parts[0] !== "api" || !parts.every((part) => /^[\w.-]+$/.test(part) && !part.startsWith("."))) return null;
  const folder = path.join(ROOT, "functions", ...parts.slice(0, -1));
  const last = parts.at(-1);
  let file = path.join(folder, `${last}.js`);
  let params = {};
  if (!fs.existsSync(file)) {
    const dynamic = fs.existsSync(folder) && fs.readdirSync(folder).find((name) => /^\[\w+\]\.js$/.test(name));
    if (!dynamic) return null;
    file = path.join(folder, dynamic);
    params = { [dynamic.slice(1, -4)]: last };
  }
  return { module: await import(pathToFileURL(file)), params };
}

function signInPage(returnTo) {
  const links = Object.entries(PEOPLE).map(([key, person]) =>
    `<p><a href="/test/sign-in?as=${key}&return_to=${encodeURIComponent(returnTo)}">${person.global_name}</a> ${person.rights}</p>`);
  return new Response(`<!DOCTYPE html><meta charset="utf-8"><title>Test sign-in</title>
<style>body{font:16px system-ui;max-width:40rem;margin:3rem auto;padding:0 1rem}a{font-weight:600;margin-right:.5rem}</style>
<h1>Test sign-in</h1><p>This stands in for Discord on the test website. Who do you want to be?</p>${links.join("")}
<p>To be two people at once, open a private window for the second one.</p>
<form method="post" action="/test/empty"><button>Empty the test database</button></form>`, { headers: { "Content-Type": TYPES[".html"] } });
}

async function signIn(url) {
  const person = Object.hasOwn(PEOPLE, url.searchParams.get("as")) ? PEOPLE[url.searchParams.get("as")] : null;
  if (!person) return new Response("Unknown test person", { status: 400 });
  const cookie = buildSessionCookie(await createSessionToken(person, env.SESSION_SECRET), false);
  return new Response(null, { status: 302, headers: { "Set-Cookie": cookie, Location: sanitizeReturnTo(url.searchParams.get("return_to")) } });
}

function emptyDatabase(request) {
  if (request.headers.get("Origin") !== ADDRESS) return new Response("Not allowed", { status: 403 });
  const tables = env.sqlite.prepare("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").all();
  for (const { name } of tables) env.sqlite.exec(`DELETE FROM "${name}"`);
  return new Response(null, { status: 303, headers: { Location: "/api/auth/login" } });
}

/** The extra headers in dist/_headers that apply to this address. */
function pageHeaders(pathname) {
  const headers = {};
  let applies = false;
  for (const line of fs.readFileSync(path.join(DIST, "_headers"), "utf8").split(/\r?\n/)) {
    if (/^\S/.test(line)) applies = line === pathname || (line.endsWith("*") && pathname.startsWith(line.slice(0, -1)));
    else if (applies && line.includes(":")) headers[line.slice(0, line.indexOf(":")).trim()] = line.slice(line.indexOf(":") + 1).trim();
  }
  return headers;
}

/** Like Cloudflare Pages: /privacy.html moves to /privacy, which shows privacy.html. */
function staticFile(url) {
  const pathname = decodeURIComponent(url.pathname);
  if (pathname.endsWith(".html")) {
    return new Response(null, { status: 308, headers: { Location: pathname.replace(/(index)?\.html$/, "") + url.search } });
  }
  const wanted = path.join(DIST, pathname === "/" ? "index.html" : pathname);
  const file = [wanted, `${wanted}.html`].find((name) => name.startsWith(DIST + path.sep) && fs.statSync(name, { throwIfNoEntry: false })?.isFile());
  if (!file) return new Response("Not found", { status: 404 });
  const type = TYPES[path.extname(file).toLowerCase()] ?? "application/octet-stream";
  return new Response(fs.readFileSync(file), { headers: { "Content-Type": type, "Cache-Control": "no-cache", ...pageHeaders(pathname) } });
}

async function answer(request) {
  const url = new URL(request.url);
  if (url.pathname === "/api/auth/login") return signInPage(sanitizeReturnTo(url.searchParams.get("return_to")));
  if (url.pathname === "/test/sign-in") return signIn(url);
  if (url.pathname === "/test/empty" && request.method === "POST") return emptyDatabase(request);
  const found = await findFunction(url.pathname);
  if (!found) return staticFile(url);
  const handler = found.module[`onRequest${request.method[0]}${request.method.slice(1).toLowerCase()}`] ?? found.module.onRequest;
  return handler ? handler({ request, env, params: found.params }) : new Response("Method not allowed", { status: 405 });
}

const server = http.createServer(async (incoming, outgoing) => {
  try {
    const chunks = [];
    for await (const chunk of incoming) chunks.push(chunk);
    const body = chunks.length ? Buffer.concat(chunks) : undefined;
    const response = await answer(new Request(new URL(incoming.url, ADDRESS), { method: incoming.method, headers: incoming.headers, body }));
    if (incoming.url.startsWith("/api/")) console.log(`${response.status} ${incoming.method} ${incoming.url.split("?")[0]}`);
    outgoing.writeHead(response.status, [...response.headers].flat());
    outgoing.end(Buffer.from(await response.arrayBuffer()));
  } catch (error) {
    console.error(`[FAIL] ${incoming.method} ${incoming.url}`, error);
    if (!outgoing.headersSent) outgoing.writeHead(500);
    outgoing.end("Error in the test website; see its window.");
  }
});
server.on("error", (error) => {
  console.error(error.code === "EADDRINUSE" ? `[FAIL] Port ${PORT} is in use. Is the test website already running?` : error);
  process.exit(1);
});
// Only this computer can open it, because anyone who could reach it could sign in as the admin.
server.listen(PORT, "localhost", () => {
  console.log(`[OK] Test website: ${ADDRESS}\nClose this window to stop it.\n`);
});
