/**
 * Presets that Axiom members changed for everyone: what a saved preset may contain and which files it becomes.
 *
 * A preset is a run config with its own rotation and stats. The files go to every visitor, so they are rebuilt from the
 * same allowlist as leaderboard submissions (payload_schema.js), and their paths are decided here, never by the page.
 */

import { setupViolations } from "./legality.js";
import { PayloadError, cleanRotation, cleanRunConfig, cleanStats } from "./payload_schema.js";
import { VALID_DISCIPLINES } from "./security.js";
import { SHIPPED_BUILDS, SHIPPED_PRESETS, STANDARD_FIGHTS } from "./shipped_presets.generated.js";

const NAME_RE = /^[A-Za-z0-9][A-Za-z0-9 _-]{0,59}$/;
const SPEC_PATH_RE = /^data\/extractor\/live\/disciplines\/([a-z_]+)\/([a-z_]+)\.json$/;

// Run config settings that leaderboard runs do not use, but presets do.
const EXTRA_NUMBERS = ["incoming_avoid_chance", "incoming_shield_chance"];
// Sent by the page, and decided or already worked in here.
const REPLACED_KEYS = ["class", "mode", "off_hand", "starting_buffs", "stats_path", "rotation_path", "stats_override"];

function fail(message) {
  throw new PayloadError(message);
}

/** The preset's name as it is stored: built-in presets keep their own spelling. Throws for a name that cannot be used. */
export function presetName(raw) {
  const name = String(raw ?? "").trim().replace(/\.json$/i, "");
  if (!NAME_RE.test(name)) fail("A preset name has 1 to 60 letters, numbers, spaces, - or _, and starts with a letter or number.");
  return Object.keys(SHIPPED_PRESETS).find((shipped) => shipped.toLowerCase() === name.toLowerCase()) ?? name;
}

export function shippedPreset(name) {
  return Object.hasOwn(SHIPPED_PRESETS, name) ? SHIPPED_PRESETS[name] : null;
}

const MAX_DISTANCE = 35; // as on the leaderboard

/** The fight that every preset of this discipline has, so that their DPS can be compared. */
export function standardFight(specPath) {
  return Object.hasOwn(STANDARD_FIGHTS, specPath) ? STANDARD_FIGHTS[specPath] : null;
}

/** False for a preset that was saved with other fight settings than the ones in force now. */
export function hasStandardFight(name, files) {
  const config = JSON.parse(files[`data/run_config/${name}.json`]);
  const fight = standardFight(config.spec_path);
  return Boolean(fight) && Object.entries(fight).every(([key, value]) => JSON.stringify(config[key] ?? null) === JSON.stringify(value));
}

function cleanStartingBuffs(raw) {
  const entries = Object.entries(raw);
  if (Array.isArray(raw) || typeof raw !== "object" || entries.length > 20) fail("starting_buffs must be a short list of buffs.");
  for (const [name, stacks] of entries) {
    if (!/^[\w .:'()-]{1,160}$/.test(name) || !Number.isInteger(stacks) || stacks < 1) fail("starting_buffs has an invalid entry.");
  }
  return Object.fromEntries(entries);
}

function cleanPresetConfig(raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) fail("run_config must be a JSON object.");
  const config = cleanRunConfig({ ...raw, off_hand: raw.off_hand ?? undefined, starting_buffs: undefined });
  for (const key of EXTRA_NUMBERS) {
    if (raw[key] === undefined || raw[key] === null) continue;
    if (typeof raw[key] !== "number" || !Number.isFinite(raw[key]) || raw[key] < 0) fail(`${key} must be a number.`);
    config[key] = raw[key];
  }
  if (raw.starting_buffs && Object.keys(raw.starting_buffs).length) config.starting_buffs = cleanStartingBuffs(raw.starting_buffs);
  // Dropping a setting without a word would publish a preset that runs differently from the one that was tested.
  const unknown = Object.keys(raw).filter((key) => !(key in config) && !REPLACED_KEYS.includes(key) && raw[key] !== null);
  if (unknown.length) fail(`The setup has a setting that presets cannot have: ${unknown[0].slice(0, 60)}.`);
  delete config.apm; // a result, not a setting
  return { ...config, mode: raw.mode === "TEST" ? "TEST" : "BATCH", off_hand: config.off_hand ?? null };
}

// The DPS travels as a small file of its own, so that every version in the history keeps the one it was saved with.
const infoPath = (name) => `data/preset_info/${name}.json`;

/** The DPS saved with a preset's files, or null. */
export function presetDps(name, files) {
  return files[infoPath(name)] ? JSON.parse(files[infoPath(name)]).dps : null;
}

function infoFile(name, dps) {
  if (dps === undefined || dps === null) return {};
  if (typeof dps !== "number" || !(dps > 0 && dps < 1e6)) fail("The DPS must be a number below 1,000,000.");
  return { [infoPath(name)]: JSON.stringify({ dps: Math.round(dps * 10) / 10 }) };
}

/** What is no longer possible in the game about a stored preset: it may be older than the rules or the game patch. */
export function storedProblems(name, files) {
  try {
    const config = JSON.parse(files[`data/run_config/${name}.json`]);
    const stats = files[config.stats_path] ? JSON.parse(files[config.stats_path]) : SHIPPED_BUILDS[config.stats_path];
    if (!stats) return ["Its stats are missing."];
    return setupViolations({ stats, runConfig: config, rotation: JSON.parse(files[config.rotation_path]) });
  } catch (_e) {
    return ["Its files are damaged."];
  }
}

const sameStats = (a, b) => JSON.stringify(Object.entries(a).sort()) === JSON.stringify(Object.entries(b).sort());

/** Checks a preset sent by an Axiom member and returns its files as { path: content }. Throws PayloadError. */
export function presetFiles(name, body) {
  const config = cleanPresetConfig(body.run_config);
  const spec = SPEC_PATH_RE.exec(config.spec_path || "");
  // Some files have an older name than the discipline (Pyrotech is firebug.json); the built-in presets know them.
  const sameSpec = Object.values(SHIPPED_PRESETS).find((preset) => preset.spec_path === config.spec_path);
  const isDiscipline = spec && (sameSpec || VALID_DISCIPLINES[spec[2]]?.combat_style === spec[1]);
  if (config.environment !== "live" || !isDiscipline) {
    fail("Presets must use a discipline of the live game.");
  }
  const shipped = shippedPreset(name);
  if (shipped && shipped.spec_path !== config.spec_path) fail(`${name} is a preset for another discipline.`);

  const fight = standardFight(config.spec_path);
  if (!fight) fail("There is no standard fight for this discipline.");
  Object.assign(config, fight);
  if (!(config.combat_distance >= 0 && config.combat_distance <= MAX_DISTANCE)) fail(`Combat Distance must be 0 to ${MAX_DISTANCE} meters.`);

  const rotation = cleanRotation(Array.isArray(body.rotation) ? { steps: body.rotation } : body.rotation);
  const stats = cleanStats(body.stats);
  if (!Object.keys(stats).length) fail("The preset has no stats.");
  const problems = setupViolations({ stats, runConfig: config, rotation });
  if (problems.length) fail(`This setup is not possible in the game:\n${problems.join("\n")}`);

  // Files of its own (no built-in one ends in "_Preset"): the built-in rotation and builds stay as they are, because
  // other presets and the setups that players saved use them too.
  const rotationPath = `data/rotations/${spec[1]}/${spec[2]}/${name}_Preset.json`;
  const builtInStats = Object.keys(SHIPPED_BUILDS).find((path) => sameStats(SHIPPED_BUILDS[path], stats));
  const statsPath = builtInStats || `data/builds/${name}_Preset.json`;

  const title = (id) => id.split("_").map((word) => word.charAt(0).toUpperCase() + word.slice(1)).join(" ");
  const json = (value) => JSON.stringify(value, null, 2);
  return {
    [`data/run_config/${name}.json`]: json({
      class: sameSpec ? sameSpec.class : title(spec[1]),
      spec: sameSpec ? sameSpec.spec : title(spec[2]),
      ...config,
      stats_path: statsPath,
      rotation_path: rotationPath,
    }),
    [rotationPath]: json(rotation),
    ...(builtInStats ? {} : { [statsPath]: json(stats) }),
    ...infoFile(name, body.dps),
  };
}
