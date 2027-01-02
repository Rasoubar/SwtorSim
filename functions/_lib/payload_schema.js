/**
 * Rebuilds submitted leaderboard payloads (rotation, run_config, stats) from a strict allowlist.
 *
 * Other users open these files in the simulator and the Rotation Builder, so nothing a submitter
 * typed is stored as-is: known fields are copied with a checked type, everything else is refused.
 * The rule names and value types come from CONDITION_METADATA in src/swtorsim/rotation_builder.py
 * (written to LEADERBOARD_RULES.rotation_rules by tools/build_leaderboard_rules.py).
 */

import { LEADERBOARD_RULES } from "./leaderboard_rules.generated.js";

const MAX_NAME_LENGTH = 160;
const MAX_POOL_ROWS = 100;
const MAX_BLOCKS = 50;
const MAX_NESTED_RULE_DEPTH = 4;
const COMPARISONS = new Set(["lt", "lte", "eq", "gt", "gte", "<", "<=", "=", "==", ">", ">="]);
const CASTING_STEP_TYPES = ["fixed", "optional", "priority_block"];
const STEP_TYPES = new Set([...CASTING_STEP_TYPES, "loop_anchor", "opener_return", "block_enter", "block_return"]);

export class PayloadError extends Error {}

function fail(message) {
  throw new PayloadError(message);
}

function isPlainObject(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function cleanNumber(value, label) {
  const isNumericText = typeof value === "string" && value.trim() !== "" && value.length <= 32;
  const num = typeof value === "number" || isNumericText ? Number(value) : NaN;
  if (!Number.isFinite(num)) fail(`${label} must be a number.`);
  return num;
}

function cleanNonNegative(value, label) {
  const num = cleanNumber(value, label);
  if (num < 0) fail(`${label} must not be negative.`);
  return num;
}

/** Ability, effect and item names. Markup, quotes and invisible characters never occur in game names. */
function cleanName(value, label) {
  if (typeof value !== "string" || !value.trim() || value.length > MAX_NAME_LENGTH) {
    fail(`${label} must be a name of 1 to ${MAX_NAME_LENGTH} characters.`);
  }
  if (/[<>"`\\\p{Cc}\p{Cf}]/u.test(value)) fail(`${label} contains characters that are not allowed.`);
  return value;
}

function cleanNameOrList(value, label) {
  if (!Array.isArray(value)) return cleanName(value, label);
  if (!value.length || value.length > 20) fail(`${label} must list 1 to 20 names.`);
  return value.map((item) => cleanName(item, label));
}

function cleanComparison(value, label) {
  if (!COMPARISONS.has(value)) fail(`${label} has an unknown comparison.`);
  return value;
}

/** Block titles are the user's own words ("HP < 30%"): keep them readable, but without markup characters. */
function cleanTitle(value) {
  return String(value ?? "")
    .replace(/[\p{Cc}\p{Cf}]/gu, "")
    .replace(/</g, "\u2039")
    .replace(/>/g, "\u203a")
    .replace(/["`]/g, "'")
    .trim()
    .slice(0, MAX_NAME_LENGTH);
}

const RULE_FIELD_CLEANERS = {
  name: cleanName,
  buff: cleanName,
  debuff: cleanName,
  bypass_if_buff_active: cleanNameOrList,
  value: cleanNumber,
  threshold: cleanNumber,
  pct: cleanNumber,
  stacks: cleanNumber,
  count: cleanNumber,
  comparison: cleanComparison,
  operator: cleanComparison,
};

function cleanRuleObject(value, label) {
  const out = {};
  for (const [field, item] of Object.entries(value)) {
    if (!Object.hasOwn(RULE_FIELD_CLEANERS, field)) fail(`${label} has an unknown field.`);
    out[field] = RULE_FIELD_CLEANERS[field](item, label);
  }
  return out;
}

function cleanRuleValue(valueType, value, label) {
  switch (valueType) {
    case "buff_name":
    case "debuff_name":
      return cleanNameOrList(value, label);
    case "hp_above":
    case "resource_number":
      return cleanNumber(value, label);
    case "hp_below":
    case "hp_compare":
    case "resource_compare":
      return isPlainObject(value) ? cleanRuleObject(value, label) : cleanNumber(value, label);
    case "buff_stacks":
    case "debuff_stacks":
      if (Array.isArray(value)) {
        if (value.length < 2 || value.length > 3) fail(`${label} must be [name, stacks, comparison].`);
        const out = [cleanName(value[0], label), cleanNumber(value[1], label)];
        if (value.length === 3) out.push(cleanComparison(value[2], label));
        return out;
      }
      return isPlainObject(value) ? cleanRuleObject(value, label) : cleanName(value, label);
    case "buff_remaining":
    case "debuff_remaining":
    case "proc_cooldown":
    case "ability_cooldown":
    case "ability_charges":
      if (!isPlainObject(value)) fail(`${label} must be an object.`);
      return cleanRuleObject(value, label);
    default:
      return fail(`${label} is not supported on the leaderboard.`);
  }
}

function cleanRules(raw, where, depth = 0) {
  if (raw === undefined || raw === null) return {};
  if (!isPlainObject(raw)) fail(`${where}: rules must be an object.`);
  if (depth > MAX_NESTED_RULE_DEPTH) fail(`${where}: rules are nested too deeply.`);
  const valueTypes = LEADERBOARD_RULES.rotation_rules;
  const out = {};
  for (const [key, value] of Object.entries(raw)) {
    if (key === "all") {
      if (!Array.isArray(value)) fail(`${where}: 'all' must be a list of rules.`);
      out.all = value.map((sub) => cleanRules(sub, where, depth + 1));
    } else if (Object.hasOwn(valueTypes, key)) {
      out[key] = cleanRuleValue(valueTypes[key], value, `${where}: ${key}`);
    } else {
      fail(`${where}: unknown rule.`);
    }
  }
  return out;
}

/** Copies the optional timing fields shared by steps, pool rows and weaves. */
function cleanTiming(raw, out, where) {
  const lead = raw.lead_time ?? raw.pre_cast_offset;
  if (lead !== undefined && lead !== null) out.lead_time = cleanNonNegative(lead, `${where}: lead_time`);
  const policies = [
    ["clip", ["channel_min_ticks", "channel_min_seconds"]],
    ["stop", ["after_ticks", "after_seconds", "after_gcds"]],
  ];
  for (const [name, fields] of policies) {
    const policy = raw[name];
    if (policy === undefined || policy === null) continue;
    if (!isPlainObject(policy)) fail(`${where}: ${name} must be an object.`);
    rejectUnknownKeys(policy, [...fields, "rules"], `${where}: ${name}`);
    const clean = {};
    for (const field of fields) {
      if (policy[field] !== undefined && policy[field] !== null) {
        clean[field] = cleanNonNegative(policy[field], `${where}: ${field}`);
      }
    }
    if (policy.rules) clean.rules = cleanRules(policy.rules, where);
    out[name] = clean;
  }
  return out;
}

const TIMING_KEYS = ["lead_time", "pre_cast_offset", "clip", "stop"];

function rejectUnknownKeys(raw, allowed, where) {
  if (Object.keys(raw).some((key) => !allowed.includes(key))) fail(`${where}: unknown field.`);
}

function cleanAbilityRow(raw, where) {
  if (!isPlainObject(raw)) fail(`${where} must be an object.`);
  rejectUnknownKeys(raw, ["ability_id", "rules", ...TIMING_KEYS], where);
  const out = { ability_id: cleanName(raw.ability_id, `${where}: ability_id`), rules: cleanRules(raw.rules, where) };
  return cleanTiming(raw, out, where);
}

/** When an extra block is entered or left: an ability that was `used`, and `rules`. */
function cleanBlockCondition(raw, where) {
  const out = {};
  if (raw.used) out.used = cleanName(raw.used, `${where}: used`);
  const rules = cleanRules(raw.rules, where);
  if (Object.keys(rules).length) out.rules = rules;
  return out;
}

/** An extra block: steps outside the loop that the block_enter and block_return markers point to by name. */
function cleanBlock(raw, index) {
  const where = `Block ${index + 1}`;
  if (!isPlainObject(raw)) fail(`${where} must be an object.`);
  rejectUnknownKeys(raw, ["name", "steps", "leave"], where);
  const name = cleanTitle(raw.name);
  if (!name) fail(`${where} needs a name.`);
  if (!Array.isArray(raw.steps)) fail(`${where}: steps must be a list.`);
  const steps = raw.steps.map((step, i) => cleanStep(step, i, where));
  if (steps.some((step) => !CASTING_STEP_TYPES.includes(step.type))) fail(`${where}: markers cannot be inside a block.`);
  const out = { name, steps };
  if (raw.leave !== undefined && raw.leave !== null) {
    if (!isPlainObject(raw.leave)) fail(`${where}: leave must be an object.`);
    rejectUnknownKeys(raw.leave, ["used", "rules"], `${where}: leave`);
    const leave = cleanBlockCondition(raw.leave, `${where}: leave`);
    if (Object.keys(leave).length) out.leave = leave;
  }
  return out;
}

function cleanStep(raw, index, block = "") {
  const where = `${block ? `${block}, step` : "Step"} ${index + 1}`;
  if (!isPlainObject(raw)) fail(`${where} must be an object.`);
  const type = raw.type ?? "fixed";
  if (!STEP_TYPES.has(type)) fail(`${where}: unknown step type.`);
  if (type === "loop_anchor" || type === "opener_return") return { type };
  if (type === "block_enter" || type === "block_return") {
    rejectUnknownKeys(raw, type === "block_enter" ? ["type", "block", "used", "rules"] : ["type", "block"], where);
    return { type, block: cleanTitle(raw.block), ...cleanBlockCondition(raw, where) };
  }
  if (type === "priority_block") {
    rejectUnknownKeys(raw, ["type", "name", "pool", "optional", "lead_time", "pre_cast_offset"], where);
    if (raw.optional !== undefined && typeof raw.optional !== "boolean") fail(`${where}: optional must be true or false.`);
    if (!Array.isArray(raw.pool) || raw.pool.length > MAX_POOL_ROWS) {
      fail(`${where}: pool must be a list of at most ${MAX_POOL_ROWS} abilities.`);
    }
    const pool = raw.pool.map((row, i) => cleanAbilityRow(row, `${where}, row ${i + 1}`));
    const block = { type, name: cleanTitle(raw.name) || where, pool, ...(raw.optional ? { optional: true } : {}) };
    return cleanTiming(raw, block, where);
  }
  const { type: _type, ...row } = raw;
  if (type === "fixed") {
    if (row.rules && Object.keys(row.rules).length) fail(`${where}: fixed steps cannot have rules.`);
    const { rules: _rules, ...fixed } = cleanAbilityRow(row, where);
    return { type, ...fixed };
  }
  return { type, ...cleanAbilityRow(row, where) };
}

function cleanPreCombatStep(raw, index) {
  const where = `Pre-combat step ${index + 1}`;
  if (!isPlainObject(raw)) fail(`${where} must be an object.`);
  const out = {};
  if (raw.swap_tactical !== undefined) {
    rejectUnknownKeys(raw, ["swap_tactical"], where);
    return { swap_tactical: cleanName(raw.swap_tactical, where) };
  }
  if (raw.wait_until !== undefined) {
    rejectUnknownKeys(raw, ["wait_until", "max_wait"], where);
    out.wait_until = cleanRules(raw.wait_until, where);
  } else if (raw.wait !== undefined) {
    rejectUnknownKeys(raw, ["wait"], where);
    return { wait: cleanNonNegative(raw.wait, where) };
  } else {
    rejectUnknownKeys(raw, ["ability", "target", "wait_for_cooldown", "max_wait"], where);
    out.ability = cleanName(raw.ability, where);
    if (raw.target !== undefined) {
      if (raw.target !== "self" && raw.target !== "target") fail(`${where}: unknown target.`);
      out.target = raw.target;
    }
    if (raw.wait_for_cooldown) out.wait_for_cooldown = true;
  }
  if (raw.max_wait !== undefined && raw.max_wait !== null) out.max_wait = cleanNonNegative(raw.max_wait, where);
  return out;
}

/**
 * Returns a rebuilt rotation file. Reads `sequence` before `steps`, exactly like the engine and the
 * builder, so the checked steps are the ones that later run. File metadata (path, warnings) is dropped.
 */
export function cleanRotation(raw) {
  if (!isPlainObject(raw)) fail("rotation must be a JSON object.");
  const nonEmptySequence = Array.isArray(raw.sequence) ? raw.sequence.length > 0 : Boolean(raw.sequence);
  const steps = nonEmptySequence ? raw.sequence : raw.steps;
  const maxSteps = LEADERBOARD_RULES.fight_rules.max_rotation_steps;
  if (!Array.isArray(steps) || steps.length === 0) fail("rotation must contain a non-empty 'steps' array.");
  if (steps.length > maxSteps) fail(`rotation has too many steps (${steps.length} > ${maxSteps}).`);

  const out = { steps: steps.map((step, i) => cleanStep(step, i)) };
  if (raw.blocks !== undefined && raw.blocks !== null) {
    if (!Array.isArray(raw.blocks) || raw.blocks.length > MAX_BLOCKS) fail(`blocks must be a list of at most ${MAX_BLOCKS}.`);
    const blocks = raw.blocks.map(cleanBlock);
    if (new Set(blocks.map((block) => block.name)).size < blocks.length) fail("Two blocks have the same name.");
    const total = steps.length + blocks.reduce((sum, block) => sum + block.steps.length, 0);
    if (total > maxSteps) fail(`rotation has too many steps (${total} > ${maxSteps}).`);
    if (blocks.length) out.blocks = blocks;
  }
  for (const [key, clean] of [["pre_combat", cleanPreCombatStep], ["weave", (w, i) => cleanAbilityRow(w, `Weave ${i + 1}`)]]) {
    if (raw[key] === undefined || raw[key] === null) continue;
    if (!Array.isArray(raw[key]) || raw[key].length > MAX_POOL_ROWS) fail(`${key} must be a short list.`);
    if (raw[key].length) out[key] = raw[key].map(clean);
  }
  if (raw.pull_conditions !== undefined && raw.pull_conditions !== null) {
    const gate = cleanRules(raw.pull_conditions, "Pull conditions");
    if (Object.keys(gate).length) out.pull_conditions = gate;
  }
  for (const key of ["pull_max_wait", "default_lead_time"]) {
    if (raw[key] !== undefined && raw[key] !== null) out[key] = cleanNonNegative(raw[key], key);
  }
  return out;
}

// Everything that shapes a run, under the names load_run_config in src/swtorsim/run_config.py reads: a moderator's re-run
// then gives exactly the submitted DPS. (apm is a result; the leaderboard shows it.)
const RUN_CONFIG_NAMES = ["environment", "spec_path", "class_name", "spec", "tactical_fqn"];
const RUN_CONFIG_NAME_LISTS = ["legendary_fqns", "relic_fqns", "target_states"];
const RUN_CONFIG_WEAPONS = ["main_hand", "off_hand"];
const RUN_CONFIG_NUMBERS = [
  "level",
  "seed",
  "iterations",
  "duration",
  "dummy_hp",
  "target_start_hp_pct",
  "target_end_hp_pct",
  "combat_distance",
  "gcd_stall",
  "unlock_delay",
  "player_max_health",
  "incoming_attack_interval",
  "apm",
];
const RUN_CONFIG_FLAGS = ["training_dummy_armor_debuff", "enable_frame_timing", "enable_channel_early_end", "enable_stem_matching", "in_flashpoint_operation"];

function cleanNameList(value, label) {
  if (!Array.isArray(value) || value.length > 20) fail(`${label} must be a list of at most 20 names.`);
  return value.filter((item) => item !== "" && item !== null).map((item) => cleanName(item, label));
}

/** Returns a rebuilt run config holding only the fields the simulator submits. */
export function cleanRunConfig(raw) {
  if (!isPlainObject(raw)) fail("run_config must be a JSON object.");
  const has = (key) => raw[key] !== undefined && raw[key] !== null;
  const out = {};
  for (const key of RUN_CONFIG_NAMES) if (has(key)) out[key] = raw[key] === "" ? "" : cleanName(raw[key], key);
  for (const key of RUN_CONFIG_NAME_LISTS) if (has(key)) out[key] = cleanNameList(raw[key], key);
  for (const key of RUN_CONFIG_WEAPONS) {
    if (!has(key)) continue;
    const { min, max } = raw[key];
    out[key] = { min: cleanNonNegative(min, `${key} min`), max: cleanNonNegative(max, `${key} max`) };
  }
  for (const key of RUN_CONFIG_NUMBERS) if (has(key)) out[key] = cleanNumber(raw[key], key);
  for (const key of RUN_CONFIG_FLAGS) {
    if (!has(key)) continue;
    if (typeof raw[key] !== "boolean") fail(`${key} must be true or false.`);
    out[key] = raw[key];
  }
  if (raw.training_dummy_debuffs !== undefined) {
    out.training_dummy_debuffs =
      raw.training_dummy_debuffs === null ? null : cleanNameList(raw.training_dummy_debuffs, "training_dummy_debuffs");
  }
  if (has("choices")) {
    if (!isPlainObject(raw.choices)) fail("choices must be an object.");
    out.choices = {};
    for (const [tier, pick] of Object.entries(raw.choices)) {
      if (!/^\d{1,3}$/.test(tier)) fail("choices has an invalid level tier.");
      out.choices[tier] = cleanNumber(pick, "choices");
    }
  }
  if (has("starting_buffs")) {
    if (!isPlainObject(raw.starting_buffs) || Object.keys(raw.starting_buffs).length > 0) {
      fail("starting_buffs must be empty for leaderboard submissions.");
    }
    out.starting_buffs = {};
  }
  return out;
}

const STAT_KEYS = ["Mastery", "Power", "Force-Tech Power", "Critical Rating", "Alacrity Rating", "Accuracy Rating"];

export function cleanStats(raw) {
  if (!isPlainObject(raw)) fail("stats must be a JSON object.");
  const out = {};
  for (const [key, value] of Object.entries(raw)) {
    if (!STAT_KEYS.includes(key)) fail("stats contains an unknown stat.");
    out[key] = cleanNonNegative(value, key);
  }
  return out;
}

/**
 * Payload columns of a stored row, re-checked on the way out. Rows saved before these checks existed
 * (or edited by hand) come back without a payload instead of reaching another user's browser.
 */
export function cleanStoredPayloads(row) {
  try {
    return {
      run_config_json: JSON.stringify(cleanRunConfig(JSON.parse(row.run_config_json))),
      rotation_json: JSON.stringify(cleanRotation(JSON.parse(row.rotation_json))),
      stats_json: JSON.stringify(cleanStats(JSON.parse(row.stats_json))),
    };
  } catch (_e) {
    return { run_config_json: null, rotation_json: null, stats_json: null };
  }
}
