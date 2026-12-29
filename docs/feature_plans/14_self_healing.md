# Plan 14: Healing on the caster (self-healing)

Status: all four phases built 2026-12-27. Sections 2 and 3 describe the state before them. Size: M, four phases. Risk: low to medium (no damage formula changes). Get a go-ahead before each phase.

Related: [plan 13](13_healing_output.md) covers healing on an ally. This plan covers what a DPS or tank spec heals on itself. It can be built first, and takes the self-healing part out of plan 13, phase D.

## 1. What the user sees

- Next to DPS: **self-healing per second**.
- A **Healing** tab: per ability the total, share, heals, average, crit %, and what kind of heal it is (leech, share of max health, normal heal).
- Heals in the combat log, in green.
- BATCH runs: average and spread, like DPS.

## 2. What already works

| Part | Where |
|---|---|
| Heals the game stores as a heal | `events.py :: HealHit`, `healing_math.py :: calculate_heal` |
| Leech: a hit heals for a share of its damage | `events.py :: DamageHit.resolve`, `healing_math.py :: calculate_leech` |
| Self-heals counted apart from heals on the ally | `metrics.py :: log_heal` (`total_self_healing`, `self_healing_breakdown`) |

Measured with the saved configs, one 100 s fight each, healing run on:

| Spec | Self-healing per second | Mostly from |
|---|---|---|
| Hatred | 11,838 | Leeching Strike |
| Annihilation | 11,733 | Force Rend, Berserk, Thirst for Rage, DoTs |
| Madness | 5,740 | Force Leech |
| Deception | 828 | Lightning Engine |
| Concealment | 428 | Revitalizers |
| Darkness, Immortal | 0 | They heal through defensive abilities their rotations never press |
| Pyrotech | 0 | Kolto Overload only heals at low health, and the player is always at full health. Energy Shield is not checked yet |

## 3. What is missing

1. **It needs an ally.** Every heal asks for `player.ally`, so self-healing only counts in a healing run. A DPS run needs it without an ally.
2. **Max health is wrong.** The player gets a fixed 282,291 (one Sorcerer of the user). Raiders in level 85 logs have about 615,000 to 785,000, so heals that are a share of max health come out at less than half. Leech heals do not depend on it.
3. **Nothing leaves the engine.** The results, the batch workers and the page do not read the healing totals.
4. **Nobody hurts the player.** Heals that need damage taken (Saber Ward, Close and Personal, Enraged Defense) give 0, and there is no overhealing.

## 4. Phase A: count self-heals without an ally

- Always on, no switch (user, 2026-12-27).
- The two `ally is None` checks go (`abilities.py :: handle_heal_action`, `events.py :: DamageHit.resolve`): heals on the player always count, heals on the ally need an ally.
- `Ability.cast_target` is unchanged: without an ally a `friendly` cast already lands on the caster.
- Heals now fire triggers and draw random numbers in every run, so the same seed gives another fight than before. Averages should hold; check them, see section 8.
- Check whether Energy Shield (Pyrotech) should heal when it ends; it gives 0 today.

DPS can move, for two reasons to keep apart:
- Relics can also trigger on a heal, which gives them more chances **[data]**.
- Hungering Force (Hatred) restores 2 Force for every heal received **[data]**. Today that talent gives no Force at all, so its DPS value is understated.

Measured on 30 seeds: Hatred -0.12% +- 0.56%, Madness -0.31% +- 0.51%, Annihilation +0.44% +- 0.37%: nothing beyond noise. The Hatred config does not use Hungering Force.

Tests: a self-heal and a leech heal count without an ally; a friendly heal without an ally lands on the caster.

## 5. Phase B: max health

- New run config field `player_max_health`.
- Default **[choice]**: a typical value per role, taken from level 85 logs. The build files have no Endurance, so max health cannot follow from the gear today.
- `Ally.MAX_HP` stays the ally's value only.

Check: Thirst for Rage heals 1.010% of max health in the logs. The sim must give the same for the same max health.

## 6. Phase C: results

- Result fields of `web_gui.py :: _run_single_test_detailed`: `self_hps`, `total_self_healing`, `self_healing_breakdown`.
- `_batch_worker_task` returns the same totals; `_aggregate_batch_results` gives mean, spread and the merged breakdown.
- Self-healing per second divides by the same fight length as DPS.
- `metrics.py :: log_heal` also stores the kind of heal.
- Never added to `total_damage`, and never added to healing on an ally.
- Path of `player_max_health`, same as `incoming_attack_interval`: `run_config.py` (field, load, check, save), payload reader in `web_gui.py`, `settings_dict`, the pool key, `tester.py`, `diminishing_returns/runner.py`.

## 7. Phase D: page and docs

- `tools/simulator_ui.html`: the max health field, the tile, the Healing tab (next to `tabBuffs`), heals in the combat log.
- Help text: "How much you would heal if you were always hurt. No overhealing."
- Must also work in the browser build (`pyodide_bridge.py`).
- `docs/engine_mechanics.md`, `docs/user_guide.md`, `ARCHITECTURE.md`, `CHANGELOG.md`.

## 8. Checks

1. Test suite: no new failures.
2. DPS before and after, on at least 30 seeds for every saved config: no difference beyond noise, or explained. `tools/dps_baseline.py --compare` will differ, because it uses one seed.
3. Against logs: self-healing divided by damage dealt, per ability, for Hatred, Madness and Annihilation. This does not depend on gear for leech heals.
4. BATCH run time before and after, on the desktop and in the browser.

## 9. Left out

- Damage on the player, and with it overhealing, survival, and heals that need damage taken. That is a plan of its own.
- Absorb bubbles (plan 13, phase C).
- Shields on the enemy. If the engine ever gets them, leech must use the damage that got through **[log]**.

## 10. Decisions

- **Self-healing is always on** (user, 2026-12-27). No switch, no run config field for it. The leaderboard needs no rule for it, because every run has it.

- **Max health is a value you can change** (user, 2026-12-27), 700,000 by default. It does not follow from the gear.
- **As built:** heals before the first hit are not counted, because healing per second uses the length of the fight **[choice]**.
- **Tile and tab are never hidden** (user, 2026-12-27). A spec without self-heals shows 0.
- **BATCH:** the tile is all healing divided by all fight time, so the rows add up to it; the spread is between fights.
