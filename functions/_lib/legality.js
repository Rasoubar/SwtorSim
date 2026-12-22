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

/**
 * Validates a DPS Leaderboard submission's stats, run_config, and rotation.
 * Returns { ok: boolean, violations: string[] }.
 */
export function validateLeaderboardLegality({ discipline, dummyHp, iterations, stats, runConfig, rotation }, rules = LEADERBOARD_RULES) {
  const violations = [];
  const disc = normalizeDisciplineId(discipline);
  const specInfo = VALID_DISCIPLINES[disc];
  if (!specInfo) {
    return { ok: false, violations: ["Invalid SWTOR discipline."] };
  }
  const cls = specInfo.combat_style;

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
  }

  // --- 2. RunConfig equipment, weapon, skill-tree, and fight integrity ---
  if (!runConfig || typeof runConfig !== "object" || Array.isArray(runConfig)) {
    violations.push("run_config must be a JSON object.");
  } else {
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
    const mhMin = Number(runConfig.main_hand_min || 0);
    const mhMax = Number(runConfig.main_hand_max || 0);
    const ohMin = Number(runConfig.off_hand_min || 0);
    const ohMax = Number(runConfig.off_hand_max || 0);
    if (mhMin < 0 || mhMax < mhMin || (maxAllowedMax > 0 && (mhMin > maxAllowedMin || mhMax > maxAllowedMax))) {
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

    // Skill tree choices
    const choices = runConfig.choices;
    const specTree = (rules.skill_trees && rules.skill_trees[disc]) || null;
    if (choices !== undefined && choices !== null) {
      if (typeof choices !== "object" || Array.isArray(choices)) {
        violations.push("run_config.choices must be an object mapping level tier -> choice.");
      } else if (specTree) {
        for (const [tier, picked] of Object.entries(choices)) {
          const validOpts = specTree[String(tier)];
          if (!validOpts) {
            violations.push(`Invalid skill-tree tier '${tier}' for discipline '${disc}'.`);
          } else if (!validOpts.includes(Number(picked))) {
            violations.push(`Invalid skill-tree choice '${picked}' at tier ${tier} (allowed: ${validOpts.join(", ")}).`);
          }
        }
      }
    }

    // Anti-cheese fight integrity
    const fr = rules.fight_rules || {};
    const startPct = runConfig.target_start_hp_pct !== undefined ? Number(runConfig.target_start_hp_pct) : 100;
    const endPct = runConfig.target_end_hp_pct !== undefined ? Number(runConfig.target_end_hp_pct) : 0;
    if (startPct !== (fr.require_start_hp_pct ?? 100)) {
      violations.push(`target_start_hp_pct must be 100 (got ${startPct}).`);
    }
    if (endPct !== (fr.require_end_hp_pct ?? 0)) {
      violations.push(`target_end_hp_pct must be 0 (got ${endPct}).`);
    }
    if (fr.require_empty_starting_buffs && runConfig.starting_buffs && Object.keys(runConfig.starting_buffs).length > 0) {
      violations.push("starting_buffs must be empty for leaderboard submissions.");
    }
    if (fr.require_empty_target_states && Array.isArray(runConfig.target_states) && runConfig.target_states.length > 0) {
      violations.push("target_states must be empty for leaderboard submissions.");
    }
    if (fr.require_frame_timing && runConfig.enable_frame_timing === false) {
      violations.push("enable_frame_timing must be enabled.");
    }
    if (fr.require_armor_debuff && runConfig.training_dummy_armor_debuff === false) {
      violations.push("training_dummy_armor_debuff must be enabled.");
    }
    if (fr.min_iterations && Number(iterations) < fr.min_iterations) {
      violations.push(`iterations must be at least ${fr.min_iterations} for leaderboard submissions.`);
    }
    if (Array.isArray(fr.allowed_dummy_hps) && !fr.allowed_dummy_hps.includes(Number(dummyHp))) {
      violations.push(`dummy_hp (${dummyHp}) must be a standard dummy preset (${fr.allowed_dummy_hps.join(", ")}).`);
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
    }
  }

  return { ok: violations.length === 0, violations };
}
