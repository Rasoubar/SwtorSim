/**
 * Runs a tool page's script without a browser and collects the HTML it builds, so tests can check that text from files
 * other people shared is only ever shown, never run. No packages needed (Node 20 or newer).
 */
import { readFileSync } from "node:fs";
import vm from "node:vm";

const read = (rel) => readFileSync(new URL(`../${rel}`, import.meta.url), "utf8");

/** Stands in for any element or browser object: every property exists, can be called, and `innerHTML` is recorded. */
function fakeNode(html) {
  const props = { value: "", textContent: "", length: 0 };
  return new Proxy(function () {}, {
    get(_, key) {
      if (key === Symbol.toPrimitive) return () => "";
      if (key === Symbol.iterator) return [][Symbol.iterator].bind([]);
      if (key === "then") return undefined; // not a promise
      if (key === "insertAdjacentHTML") return (_where, text) => void html.push(String(text));
      return (props[key] ??= fakeNode(html));
    },
    set(_, key, value) {
      if (key === "innerHTML" || key === "outerHTML") html.push(String(value));
      props[key] = value;
      return true;
    },
    apply: () => fakeNode(html),
    construct: () => fakeNode(html),
  });
}

/**
 * Loads `tools/<page>` with the given scripts of the same folder.
 * Returns `run(code, vars)`, which runs code in the page, and `html`, the pieces of HTML the page has built so far.
 */
export function loadPage(page, scripts = [], globals = {}) {
  const html = [];
  const byId = new Map();
  const context = {
    console: { ...console, log() {}, warn() {}, error() {} },
    document: new Proxy(fakeNode(html), {
      get(target, key) {
        if (key !== "getElementById") return target[key];
        return (id) => byId.get(id) ?? byId.set(id, fakeNode(html)).get(id);
      },
    }),
    location: { search: "", pathname: "/", port: "", hostname: "localhost", href: "http://localhost/", origin: "http://localhost", protocol: "http:" },
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    navigator: { userAgent: "test", onLine: true },
    fetch: () => new Promise(() => {}),
    addEventListener() {},
    setTimeout: () => 0,
    clearTimeout() {},
    setInterval: () => 0,
    clearInterval() {},
    requestAnimationFrame: () => 0,
    queueMicrotask() {},
    matchMedia: () => ({ matches: false, addEventListener() {} }),
    getComputedStyle: () => fakeNode(html),
    FileReader: class {
      readAsText(file) {
        this.done = this.onload({ target: { result: file.text } });
      }
    },
    Image: class {},
    MutationObserver: fakeNode(html),
    ResizeObserver: fakeNode(html),
    URL,
    URLSearchParams,
    ...globals,
  };
  context.window = context;
  vm.createContext(context);
  for (const script of scripts) vm.runInContext(read(`tools/${script}`), context, { filename: script });
  const inline = [...read(`tools/${page}`).matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]).join("\n;\n");
  vm.runInContext(inline, context, { filename: page });
  return { html, element: (id) => context.document.getElementById(id), run: (code, vars = {}) => vm.runInContext(code, Object.assign(context, vars)) };
}

/** File text that tries to act as HTML or script. `RUN()` stands for the attacker's code. */
export const HOSTILE = [
  '"><img src=x onerror=RUN()>',
  '" onfocus=RUN() x="',
  "' onfocus=RUN() x='",
  "');RUN();('",
  "\\');RUN();//",
  "javascript:RUN()",
];

const decode = (text) =>
  text.replace(/&(?:quot|#39|lt|gt|amp);/g, (e) => ({ "&quot;": '"', "&#39;": "'", "&lt;": "<", "&gt;": ">", "&amp;": "&" })[e]);

/** The attributes in `html` through which `RUN()` would execute, as `name=value`. */
export function runsCode(html) {
  const found = [];
  for (const [tag, attributes] of html.matchAll(/<[a-z][^\s>/]*((?:"[^"]*"|'[^']*'|[^"'>])*)>/gi)) {
    if (!tag.includes("RUN")) continue;
    for (const [, name, raw] of attributes.matchAll(/([^\s=>"'/]+)\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)/g)) {
      const value = decode(raw.replace(/^(["'])([\s\S]*)\1$/, "$2"));
      const code = value.replace(/'(?:\\[\s\S]|[^'\\])*'|"(?:\\[\s\S]|[^"\\])*"/g, "''"); // text in quotes does not run
      const isLink = /^(href|src|action|formaction)$/i.test(name) && /^\s*javascript:/i.test(value);
      if ((/^on/i.test(name) && code.includes("RUN(")) || isLink) found.push(`${name}=${value}`);
    }
  }
  return found;
}

/** Yields `[field path, copy of data]` with one value replaced by, or one unknown field named, each hostile text. */
export function* poisoned(data) {
  const paths = [];
  const walk = (value, path) => {
    if (!value || typeof value !== "object") return void paths.push(path);
    if (!Array.isArray(value)) paths.push([...path, null]);
    for (const key of Object.keys(value)) walk(value[key], [...path, key]);
  };
  walk(data, []);
  for (const path of paths) {
    for (const text of HOSTILE) {
      const copy = structuredClone(data);
      path.slice(0, -1).reduce((at, key) => at[key], copy)[path.at(-1) ?? text] = text;
      yield [path.map((key) => key ?? "(unknown field)").join("."), copy];
    }
  }
}

export async function runTests(tests) {
  let failed = 0;
  for (const [name, fn] of Object.entries(tests)) {
    try {
      await fn();
      console.log(`[OK] ${name}`);
    } catch (err) {
      failed += 1;
      console.error(`[FAIL] ${name}\n`, err);
    }
  }
  console.log(`${Object.keys(tests).length - failed}/${Object.keys(tests).length} passed`);
  if (failed) process.exit(1);
}
