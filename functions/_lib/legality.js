/**
 * In-game gear, stat-budget, item-slot, skill-tree, and fight-integrity validator
 * for SwtorSim DPS Leaderboard submissions.
 *
 * Uses exact k in [0..14] Mastery/Tertiary augment + crystal + stim feasibility checking
 * against the .tor-extracted rules in leaderboard_rules.generated.js.
 */

import { LEADERBOARD_RULES } from "./leaderboard_rules.generated.js";
import { VALID_DISCIPLINES, normalizeDisciplineId } from "./security.js";

const ALLOWED_STAT_KEYS = new Set([
  "Mastery",
  "Power",
  "Force-Tech Power",
  "Critical Rating",
  "Alacrity Rating",
  "Accuracy Rating",
]);

/**
 * Checks whether (mastery, power, tertiary) is achievable with <= 14 augments,
 * <= 2 crystals, and 1 stim (Versatile or Proficient) at the active patch's max IR.
 */
export function isStatCombinationFeasible(mastery, power, tertiary, budget = LEADERBOARD_RULES.stat_budget) {
  const tol = Number(budget.tolerance) || 0;
  const baseMst = Number(budget.gear_mastery) + Number(budget.base_mastery);
  const basePwr = Number(budget.gear_power) + Number(budget.base_power);
  const baseTert = Number(budget.gear_tertiary);
  const augSlots = Number(budget.augment_slots) || 14;
  const mstAug = budget.augments.mastery;
  const tertAug = budget.augments.tertiary;
  const cSlots = Number(budget.crystal_slots) || 2;
  const cVal = Number(budget.crystal_stat) || 41;
  const stims = Array.isArray(budget.stims) ? budget.stims : [{ mastery: 0, power: 0, tertiary: 0 }];

  for (const stim of stims) {
    for (let kMst = 0; kMst <= augSlots; kMst++) {
      const kTert = augSlots - kMst;
      const augMst = kMst * mstAug.mastery + kTert * tertAug.mastery;
      const augPwr = kMst * mstAug.power + kTert * tertAug.power;
      const augTert = kMst * mstAug.tertiary + kTert * tertAug.tertiary;

      for (let cTert = 0; cTert <= cSlots; cTert++) {
        for (let cMst = 0; cMst <= cSlots - cTert; cMst++) {
          const cPwr = cSlots - cTert - cMst;
          const maxMst = baseMst + augMst + stim.mastery + cMst * cVal + tol;
          const maxPwr = basePwr + augPwr + stim.power + cPwr * cVal + tol;
          const maxTert = baseTert + augTert + stim.tertiary + cTert * cVal + tol;
          if (mastery <= maxMst && power <= maxPwr && tertiary <= maxTert) {
            return true;
          }
        }
      }
    }
  }
  return false;
}

/** The abilities a rebuilt rotation uses: steps, extra blocks, priority rows, weaves and the pre-combat sequence. */
function rotationAbilities({ steps, blocks = [], weave = [], pre_combat = [] }) {
  const rows = [...steps, ...blocks.flatMap((block) => block.steps), ...weave].flatMap((row) => row.pool ?? [row]);
  return new Set([...rows.map((row) => row.ability_id), ...pre_combat.map((step) => step.ability)].filter(Boolean));
}

/** Stats that no gear in the game can give. */
function statViolations(stats, rules) {
  const violations = [];
  const mastery = Number(stats["Mastery"] || 0);
  const power = Number(stats["Power"] || 0);
  const ftp = Number(stats["Force-Tech Power"] || 0);
  const crit = Number(stats["Critical Rating"] || 0);
  const alac = Number(stats["Alacrity Rating"] || 0);
  const acc = Number(stats["Accuracy Rating"] || 0);
  const tertiary = crit + alac + acc;

  const budget = rules.stat_budget;
  if (ftp > budget.max_force_tech_power + (budget.tolerance || 0)) {
    violations.push(`Force-Tech Power (${ftp}) exceeds IR ${rules.max_item_rating} cap (${budget.max_force_tech_power}).`);
  }
  if (!isStatCombinationFeasible(mastery, power, tertiary, budget)) {
    violations.push(
      `Stats (Mastery=${mastery}, Power=${power}, Crit+Alac+Acc=${tertiary}) exceed in-game budget for IR ${rules.max_item_rating} + Aug ${rules.max_augment_rating}.`
    );
  }
  return violations;
}

/** Weapons, tactical, implants, relics and skill tree that the class cannot have. */
function equipmentViolations(cls, disc, spec, runConfig, rules) {
  const violations = [];
  // Weapon damage caps
  const allowedWTypes = (rules.class_weapon_types && rules.class_weapon_types[cls]) || [];
  const wCaps = rules.weapon_damage_caps || {};
  let maxAllowedMin = 0;
  let maxAllowedMax = 0;
  for (const wt of allowedWTypes) {
    const cap = wCaps[wt];
    if (cap) {
      maxAllowedMin = Math.max(maxAllowedMin, Number(cap.min) || 0);
      maxAllowedMax = Math.max(maxAllowedMax, Number(cap.max) || 0);
    }
  }
  const { min: mhMin, max: mhMax } = runConfig.main_hand ?? { min: 0, max: 0 };
  const { min: ohMin, max: ohMax } = runConfig.off_hand ?? { min: 0, max: 0 };
  if (mhMax === 0) {
    violations.push("Main-hand weapon damage is missing.");
  } else if (mhMin < 0 || mhMax < mhMin || (maxAllowedMax > 0 && (mhMin > maxAllowedMin || mhMax > maxAllowedMax))) {
    violations.push(`Main-hand weapon range (${mhMin}-${mhMax}) exceeds IR ${rules.max_item_rating} cap (${maxAllowedMin}-${maxAllowedMax}) for ${cls}.`);
  }
  const isDualWield = Array.isArray(rules.dual_wield_classes) && rules.dual_wield_classes.includes(cls);
  if (!isDualWield && (ohMin > 0 || ohMax > 0)) {
    violations.push(`Off-hand weapon damage must be 0 for single-weapon class '${cls}'.`);
  } else if (isDualWield && (ohMin < 0 || ohMax < ohMin || (maxAllowedMax > 0 && (ohMin > maxAllowedMin || ohMax > maxAllowedMax)))) {
    violations.push(`Off-hand weapon range (${ohMin}-${ohMax}) exceeds IR ${rules.max_item_rating} cap for ${cls}.`);
  }

  // Tactical
  const tac = String(runConfig.tactical_fqn || "").trim();
  const legalTacs = new Set((rules.tacticals_by_class && rules.tacticals_by_class[cls]) || []);
  if (tac && legalTacs.size > 0 && !legalTacs.has(tac)) {
    violations.push(`Tactical '${tac}' is not legal for class '${cls}'.`);
  }

  // Legendary implants
  const legs = Array.isArray(runConfig.legendary_fqns) ? runConfig.legendary_fqns.filter(Boolean) : [];
  const legalLegs = new Set((rules.legendaries_by_class && rules.legendaries_by_class[cls]) || []);
  if (legs.length > 2) {
    violations.push(`At most 2 Legendary Implants are allowed (got ${legs.length}).`);
  }
  if (new Set(legs).size !== legs.length) {
    violations.push("Duplicate Legendary Implants are not allowed.");
  }
  for (const l of legs) {
    if (legalLegs.size > 0 && !legalLegs.has(l)) {
      violations.push(`Legendary Implant '${l}' is not legal for class '${cls}'.`);
    }
  }

  // Relics
  const rels = Array.isArray(runConfig.relic_fqns) ? runConfig.relic_fqns.filter(Boolean) : [];
  const legalRels = new Set(rules.legal_relics || []);
  if (rels.length > 2) {
    violations.push(`At most 2 Relics are allowed (got ${rels.length}).`);
  }
  if (new Set(rels).size !== rels.length) {
    violations.push("Duplicate Relics are not allowed.");
  }
  for (const r of rels) {
    if (legalRels.size > 0 && !legalRels.has(r)) {
      violations.push(`Relic '${r}' is not a valid in-game relic.`);
    }
  }

  // Skill tree choices: one in every tier
  const choices = runConfig.choices ?? {};
  for (const tier of new Set([...Object.keys(spec.skill_tree), ...Object.keys(choices)])) {
    const validOpts = spec.skill_tree[tier];
    if (!validOpts) {
      violations.push(`Invalid skill-tree tier '${tier}' for discipline '${disc}'.`);
    } else if (!validOpts.includes(choices[tier])) {
      violations.push(`Invalid skill-tree choice '${choices[tier] ?? "none"}' at tier ${tier} (allowed: ${validOpts.join(", ")}).`);
    }
  }
  return violations;
}

/** Abilities and tacticals in a rebuilt rotation that the discipline does not have. */
function rotationViolations(cls, spec, rotation, rules) {
  const violations = [];
  const known = new Set([...spec.abilities, ...rules.relic_abilities]);
  for (const ability of rotationAbilities(rotation)) {
    if (!known.has(ability)) violations.push(`The rotation uses '${ability}', which is not a ${spec.spec} ability.`);
  }
  for (const { swap_tactical: tactical } of rotation.pre_combat ?? []) {
    if (tactical && !rules.tacticals_by_class[cls].includes(tactical)) {
      violations.push(`Tactical '${tactical}' is not legal for class '${cls}'.`);
    }
  }
  return violations;
}

/**
 * What a player of this discipline cannot have in the game: stats, gear, skill tree and abilities, as a list of texts.
 * For presets, whose fight settings are free. The parts have been rebuilt by payload_schema.js.
 */
export function setupViolations({ stats, runConfig, rotation }, rules = LEADERBOARD_RULES) {
  const disc = Object.keys(rules.disciplines).find((id) => rules.disciplines[id].spec_path === runConfig.spec_path);
  if (!disc) return ["This discipline is not in the game data."];
  const spec = rules.disciplines[disc];
  const cls = VALID_DISCIPLINES[disc].combat_style;
  return [
    ...statViolations(stats, rules),
    ...equipmentViolations(cls, disc, spec, runConfig, rules),
    ...rotationViolations(cls, spec, rotation, rules),
  ];
}

/**
 * Checks a submission whose parts payload_schema.js has rebuilt: gear that exists in the game, the settings every
 * leaderboard run uses, and a score, spec and rotation that belong together.
 * It cannot tell a made-up DPS with a matching time from a real one. A re-run can: it gives exactly the same DPS.
 * Returns { ok: boolean, violations: string[] }.
 */
export function validateLeaderboardLegality({ patch, discipline, dps, durationSec, stats, runConfig, rotation }, rules = LEADERBOARD_RULES) {
  const violations = [];
  const disc = normalizeDisciplineId(discipline);
  const specInfo = VALID_DISCIPLINES[disc];
  const spec = rules.disciplines[disc];
  if (!specInfo || !spec) {
    return { ok: false, violations: ["Invalid SWTOR discipline."] };
  }
  const cls = specInfo.combat_style;
  const fr = rules.fight_rules;

  // --- 0. The score fits the fight ---
  if (patch !== rules.patch) {
    violations.push(`This run is from patch ${patch}. The leaderboard takes runs of patch ${rules.patch}: reload the simulator and run it again.`);
  }
  // Every fight runs until the dummy dies, so DPS x time is its health plus what the last hits deal beyond that.
  const dummyHp = runConfig.dummy_hp;
  if (!fr.allowed_dummy_hps.includes(dummyHp)) {
    violations.push(`dummy_hp (${dummyHp}) must be a standard dummy preset (${fr.allowed_dummy_hps.join(", ")}).`);
  } else if (dps * durationSec < dummyHp * 0.99 || dps * durationSec > dummyHp * 1.01 + fr.max_overkill) {
    violations.push(`${dps} DPS for ${durationSec} seconds does not add up to a dummy with ${dummyHp} health.`);
  }

  // --- 1. Stats validation ---
  if (!stats || typeof stats !== "object" || Array.isArray(stats)) {
    violations.push("stats must be a JSON object.");
  } else {
    for (const [k, v] of Object.entries(stats)) {
      if (!ALLOWED_STAT_KEYS.has(k)) {
        violations.push(`Disallowed stat key in stats JSON: ${k}`);
        continue;
      }
      const num = Number(v);
      if (!Number.isFinite(num) || num < 0) {
        violations.push(`Stat '${k}' must be a non-negative finite number.`);
      }
    }
    // A stat left out would come from the player's own build file, unseen by the checks below.
    for (const k of ALLOWED_STAT_KEYS) {
      if (!Object.hasOwn(stats, k)) violations.push(`Stat '${k}' is missing.`);
    }

    violations.push(...statViolations(stats, rules));
  }

  // --- 2. RunConfig equipment, weapon, skill-tree, and fight integrity ---
  if (!runConfig || typeof runConfig !== "object" || Array.isArray(runConfig)) {
    violations.push("run_config must be a JSON object.");
  } else {
    violations.push(...equipmentViolations(cls, disc, spec, runConfig, rules));

    // Fight settings, and the spec the entry is listed under
    const required = { ...fr.settings, spec_path: spec.spec_path, class_name: spec.class_name, spec: spec.spec };
    for (const [key, value] of Object.entries(required)) {
      if (runConfig[key] !== value) violations.push(`${key} must be ${value} (got ${runConfig[key] ?? "nothing"}).`);
    }
    for (const [key, [min, max]] of Object.entries(fr.limits)) {
      const value = runConfig[key];
      if (!(value >= min && value <= max)) violations.push(`${key} must be ${min} to ${max} (got ${value ?? "nothing"}).`);
    }
    for (const key of ["seed", "iterations"]) {
      if (!Number.isSafeInteger(runConfig[key])) violations.push(`${key} must be a whole number.`);
    }
    if (runConfig.target_states?.length > 0) violations.push("target_states must be empty for leaderboard submissions.");
    if (runConfig.training_dummy_debuffs?.some((id) => !fr.dummy_debuffs.includes(id))) {
      violations.push(`training_dummy_debuffs can only list ${fr.dummy_debuffs.join(", ")}.`);
    }
  }

  // --- 3. Rotation sanity ---
  if (!rotation || typeof rotation !== "object" || Array.isArray(rotation)) {
    violations.push("rotation must be a JSON object.");
  } else {
    const steps = Array.isArray(rotation.steps) ? rotation.steps : (Array.isArray(rotation.rotation) ? rotation.rotation : null);
    const maxSteps = (rules.fight_rules && rules.fight_rules.max_rotation_steps) || 250;
    if (!steps || steps.length === 0) {
      violations.push("rotation must contain a non-empty 'steps' array.");
    } else if (steps.length > maxSteps) {
      violations.push(`rotation has too many steps (${steps.length} > ${maxSteps}).`);
    } else {
      violations.push(...rotationViolations(cls, spec, rotation, rules));
    }
  }

  return { ok: violations.length === 0, violations };
}
