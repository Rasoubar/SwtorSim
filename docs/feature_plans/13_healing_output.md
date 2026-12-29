# Plan 13: Healing Output (HPS)

Status: phase A done 2026-12-27 (`src/swtorsim/healing_math.py`, `tests/test_healing_math.py`); phase B engine part done 2026-12-27 (`events.py :: HealHit`, `tests/test_healing_engine.py`); the ally on the page moved to plan 10; phase C done 2026-12-27 (`effects.py :: ActiveEffect.absorb_pool`); phase D (absorbs on the player on the page) done 2026-12-27; phase E log comparison done 2026-12-27; its healing rotations wait for the ally (plan 10). Draft v1, 2026-12-26. Checked against the working tree and the live extracted data of that day. Size: L, five phases. Risk: medium (new action handler and cast targeting; no damage formula changes). Get a go-ahead before each phase.

## 1. Summary

The engine reads heals and absorbs from the game data and ignores them (`abilities.py`, no-op list). This plan makes them count: direct heals, heals over time, crits and absorb bubbles, cast on one ally who always needs healing. The result is healing per second (HPS) next to DPS.

What the user sees:
- A **Healing target** switch in the run setup, off by default.
- HPS, absorb per second and a healing breakdown per ability: total, casts, hits, average, crit %.
- Self-healing listed separately from healing on the ally.

### Decisions in this draft

| # | Decision | Why |
|---|---|---|
| D1 | One ally, always injured. Heals never change its health and never overheal. | Measures output only. Damage intake belongs to the survival plan. |
| D2 | Off by default. When off, no new code draws a random number. | Existing DPS results stay identical, seed by seed. |
| D3 | All healing math goes in a new module, `src/swtorsim/healing_math.py`. | The damage formulas are frozen (AGENTS.md rule 1). |
| D4 | Absorbs are counted in full when applied, in their own column, never mixed into HPS. | Nothing hits the ally, so what would really be absorbed is unknown. **[choice]** |
| D5 | Only heals the player casts or triggers. | No other players exist in the engine. |

Out of scope: overhealing, incoming damage, the player's own survival, health costs (`spend_health`), groups, smart heals, area heals on several allies (`docs/multi_player_features.md`), and any damage formula.

## 2. The formulas and how sure we are

```
bonus healing = (0.14 x Mastery + 0.17 x (Power + Force/Tech Power)) x (1 + healing power %)
heal          = (share x standard healing + coefficient x bonus healing) x multipliers
absorb        = share x standard healing + coefficient x bonus healing
```

- `Mastery` is the character sheet value, with the 5% class buff included. That is `player.stats["Mastery"]`.
- `standard healing` is `cbtStandardHealing.player[level]`: 77,045 at level 80, 140,160 at level 85. **Not** `cbtStandardDamage` (21,810 at 85), although the data field is called `standard_health_percent_*` for both.
- `share` is rolled evenly between `standard_health_percent_min` and `_max`. `coefficient` is `healing_power_coefficient`.
- `healing power %` is stat 218 (Tech) / 219 (Force).

| Claim | Evidence | Status |
|---|---|---|
| Healing table | Supercommando tooltip 2,947,944 = 21.032705 x 140,160 | Confirmed, exact |
| Heal formula | User test, log `combat_2026-12-26_22_35_35`, 22:55: 4,668 bonus healing, Revivification tick (0.008 / 0.16) predicted 1,868, seen 1,868 | Confirmed, exact |
| Rolled share | Ten level 85 Corruption logs: lowest Roaming Mend roll predicted from Revivification ticks, five within 0.7%, two 1.2-2.3% above, three with unexplained much lower hits | Good |
| Bonus healing | User's sheet: 13,382 / 10,464 / 4,666 gives 4,667.9, sheet says 4,668. The only fit among two-decimal weights | Exact, one gear set |
| Mastery : Power ratio | Relic jumps in a healer log: +354, +410, together +764; ratio 0.863, formula 0.865 | Good |
| The 5% | `Unnatural Might` carries +5% on stats 218 / 219. Only that one of the four class buff effects does | Data |
| Absorb coefficient part | Used-up shields in level 85 logs mostly give 8,285-8,620 bonus healing | Good, no tooltip checked |
| Crit | Crit ticks 1.6285 x normal in the user test | Measured, not compared with the sheet |
| Every heal of Corruption and Bodyguard | 21 level 85 logs, `docs/combat_math.md` section 9 | Good; Medicine only in level 80 logs |
| Rounding | 1,868.16 logged as 1,868; 1,886.84 as 1,886: rounds down | Good |

Open facts from phase A:
- **+1% on players: settled.** Every player receives 1.01 x healing, whoever casts it; a companion does not. Built in. The ally of phase B counts as a player (`is_ally`).
- **How healing bonuses combine: settled.** Bonuses to healing done add up, bonuses to healing received add up (the 1% of players too), and the two sums multiply. Resurgence's x1.15 is the talent Secrets of the Dark Side.
- The saved tank build gives 6,932 bonus healing while its logs suggest about 5,750. Possibly other gear.

## 3. What the data says

Counts over both factions in live `parsed/`:

| Fact | Count | Consequence |
|---|---|---|
| `heal` actions | 211 | One new handler. |
| ... with share and coefficient | 121 | The formula above. |
| ... with `amount_percent` only | 89 | A share of the target's max health. Needs a max health for ally and player. Never crits and ignores its coefficient (logs). |
| ... with `standard_rating_percent_*` | 1 | Log `[WARN]` once, heal 0. |
| `absorb_damage` actions | 35 | Pools (share and coefficient) and percentages of a hit. Only pools count here. |
| Triggers on heal branches | `on_apply` 96, `on_tick` 58, others | HoTs already tick through `DotTick`. |
| Files with `on_healing_dealt` / `on_healing_taken` | 46 / 13 | Never fired today. Some are DPS abilities, see 5.3. |
| Healing done / received modifiers | 20 / 29 | Stats 83 and 44. |
| `target_rule` of abilities that heal | self 40, friendly 40, ground 12, ground_self 6, attackable 6, any 2, companion 1 | Cast targeting, see 5.1. |

Values sit in `action["floats"]`, unlike damage actions (`coeff`, `shp_min`, `shp_max` on the action). `ints.spell_type`: 2 = Tech, 3 = Force.

## 4. Phase A: healing math, not wired in

New `src/swtorsim/healing_math.py`:

- `standard_healing(level, env=None)`: reads `cbtStandardHealing`, clamped to the table's levels like the damage table.
- `bonus_healing(caster, spell_type)`: from `caster.stats` plus active modifiers on 218 / 219. Reads stats; does not touch `recalculate_stats`.
- `healing_multiplier(caster, target, tags)`: healing done (83) on the caster, healing received (44) on the target.
- `calculate_heal(caster, target, action, tags, stack_multiplier)`: returns amount and crit. Rolls the share only when min and max differ.
- `calculate_absorb(caster, action)`.

Rules:
- Honor `Modifier.is_percent`. No magnitude guessing (AGENTS.md rule 2).
- Read a modifier's tag and ability limits the way damage modifiers are read. Do not apply a limited bonus to every heal.
- Crit chance and multiplier: `Critical Chance` and `Critical Modifier` plus Force / Tech crit modifiers that match the heal, with the same overflow rule as `calculate_crit`. **[choice]** until checked against a sheet.

Tests, `tests/test_healing_math.py`:
- Bonus healing from the user's sheet = 4,668 rounded.
- Revivification tick = 1,868; crit at 1.6285 = 3,042.
- Supercommando pool = 2,947,944 rounded.
- Roaming Mend on a player with 6,890 bonus healing rolls between about 16,680 and 22,342 (7,029 before the 1% on players was known).
- Level 80 uses 77,045.

Phase A changes no simulation result.

## 5. Phase B: heals in the engine

Built 2026-12-27, kept to one more action type next to `DamageHit` at the user's request. Differences from the text below:
- The switch is `prepare_simulation(healing_target=True)` only. No run config field, payload or UI yet: phase D.
- The ally is `player.ally` (`entities.py :: Ally`), 50% health, 282,291 max health. The player gets the same max health in a healing run, for self heals that are a share of it.
- `ground` and `any` abilities need no list: their heals reach the ally through areas that ask for a friend.
- Roaming Mend and Kolto Shell heal when their target takes damage. Nothing hits the ally, so they heal 0. Needs a decision before healer rotations.
- Who can be hit follows the game's own `IsEnemy` condition (kept by the extractor since 2026-12-27), not a guard in the engine. `IsAlive` is still dropped (user decision): once the ally takes damage, Roaming Mend and Wandering Mend would run their "target died" branch on a living target too.
- Leech heals (a hit heals its caster for a share of the damage) were added 2026-12-27: `docs/combat_math.md` section 9. Showing self-healing is [plan 14](14_self_healing.md).
- `is_friend` / `is_party_member` ask about the target since 2026-12-27, so they no longer pass on the dummy.
- Open, belongs to [plan 10](10_multi_target.md) section 4.7: an area finds one target only. Volt Rush marks the ally, but its projectile searches again, finds the dummy and heals nobody.
- Open: `raid_members` overrides have no rule and `party_members` means the caster only.
- DPS with the option on, 12 seeds on seven specs: no difference beyond noise (largest +0.53% +- 0.71%).

### 5.1 The ally and who gets cast on

- `RunConfig.healing_target: bool = False`, `healing_target_hp_pct` (default 50) and `healing_target_max_hp`. Flat fields, passed through the payload, batch workers and `prepare_simulation`.
- `sim.ally`: an entity that can hold effects. It is neither the player nor an enemy, so it needs its own flag. `None` when the option is off.
- In `Ability.cast` the target is the enemy or the player today. With an ally present: `friendly` goes to the ally, `self` and `ground_self` stay on the player, `attackable` stays on the enemy. `companion` does nothing. `ground` and `any`: list the 14 abilities and decide each by rule from the data, never by name.
- `requirements.py :: is_friend / is_party_member` is `actor is caster` today. It becomes "caster or ally". `is_target_caster` must stay false for the ally.
- An `aoe_sphere` on a **healing** branch resolves to the enemy today. For a branch gated by `is_friend` it must resolve to the ally. Without this, area heals silently do nothing.
- The ally sits at `healing_target_hp_pct` for `if_health` conditions.

### 5.2 The handler

- `handle_heal_action` beside `handle_damage_action`; remove `heal` from the no-op list. With no ally it returns at once and draws no random number, also for self-heals (D2).
- No accuracy roll, no armor, no stealth break, no `start_combat`.
- `stack_multiplier` from the context applies as it does for damage.
- HoTs run through `DotTick` on the ally. Check that it does not treat the holder as an enemy (combat start, execute phase, debuff metrics).

### 5.3 Triggers

Fire `on_pre_healing_dealt`, `on_pre_healing_taken`, then `on_healing_taken` and `on_healing_dealt`, in the order the damage events use. **[choice]**

These can change damage (`tracer_lock` listens to one), so with the option on, a DPS spec's DPS may move. Report by how much on every saved config; do not hide it.

### 5.4 When the fight starts

The clock starts when damage lands or a lasting debuff hits the enemy (`events.py :: start_combat`). A rotation that only heals would never start it. With the option on, the first heal on the ally also starts the clock. **[choice]**, to be revisited with the dummy question in section 11.

## 6. Phase C: absorbs (built 2026-12-27)

As built (`effects.py :: ActiveEffect.absorb_pool`, `entities.py :: Entity._count_absorb`, `metrics.py :: log_absorb`):
- The live effect holds the size of its bubble. Counted when it goes up, not when its action runs: `absorb_damage` runs on every hit on the owner, and never without hits.
- Totals: `total_absorb` / `absorb_breakdown` (ally), `total_self_absorb` / `self_absorb_breakdown` (player), each row with `count` and `replaced`. The player's are on the page (phase D).
- Bubbles that share a tag replace each other (Static Barrier, Resilient Powerbase) **[data]**. One replaced in the moment it went up is not counted.
- Bubbles before the fight are not counted, on the ally too, and a bubble does not start the fight **[choice]**.
- Kolto Shell and Trauma Probe give their small shield when the target is hit, so it stays 0. Mini Shield looks for others in an area and needs [plan 10](10_multi_target.md).
- What waits for a bubble to end happens at its full time, in a real fight often earlier: Static Barrier / Force Armor (blind of Backlash / Kinetic Collapse, end of Sustaining Darkness), Shield Probe / Defense Screen (heal of Med Shield / Med Screen, Toxic Regulators / Concussion).

The plan was:

- `absorb_damage` with a pool puts the bubble on its target and adds the full pool to the absorb total.
- Every application counts in full, also when it replaces a bubble that was still up. Show how many were replaced early, because that part would be wasted in a real fight.
- Bubbles on the player (Supercommando: 2.9 million) are listed separately from bubbles on the ally, like self-heals.
- Percentage absorbs (Saber Ward, Ballistic Dampers) are skipped, with a line in the docs.
- The pool never runs out in v1, so "bubble broke" procs do not fire. Bubbles end by time only. List the abilities this affects.

## 7. Phase D: absorbs on the player, on the page (built 2026-12-27)

User decision 2026-12-27: the ally waits for [plan 10](10_multi_target.md) (section 5.1 there), because an area reaches one target only and its numbers would be wrong. Its engine part stays, off by default. This phase only shows the absorbs on the player:

- Results: `self_aps` (absorb per second), `total_self_absorb` and `self_absorb_breakdown`, in TEST and BATCH.
- Healing tab: an own table under the self-heals. No tile, because the number is the most the bubbles could absorb. Never added to healing.
- Combat log: a line for each bubble, with its own filter.
- Works in the browser build too, which uses the same functions.

## 8. Phase E: check against logs (done 2026-12-27), then rotations

Results: `docs/combat_math.md` section 9. Still to do: Medicine at level 85 (no log), step 4, and a Static Barrier tooltip.

1. Rebuild the user's Revivification test in the sim: every tick must match to the point.
2. For each healer spec, compare the size of every heal with level 85 logs (from 2026-12-18 on; older ones are level 80). Same player, same buffs, normal hits only.
3. Settle the open facts in section 2. Bodyguard is best for stacked healing bonuses (Supercharge, Supercharged Kolto Gas, Combat Support Cylinder).
4. After the ally is on the page (plan 10): write one healing rotation per healer spec: Corruption, Bodyguard, Medicine. The saved ones deal damage. New files only; do not edit the user's.

## 9. Tests and verification

`tests/test_healing_engine.py`: option off equals today event for event; friendly cast reaches the ally; self heal stays on the player; HoT tick count and size; area heal reaches the ally; triggers fire once per heal; a heal-only rotation starts and ends the fight; absorbs never enter HPS or DPS.

After phases B and C:
1. Full suite at 100%.
2. Option off: `tools/dps_baseline.py --save` / `--compare` over all configs must be identical.
3. Option on: the same table, to see what heal triggers do to DPS.
4. `tools/gen_debug_engine.py --check`. The debugger uses generated copies of engine functions, so they will need regenerating.
5. Batch run time with the option on, native and in the browser.

## 10. Risks

| Risk | Guard |
|---|---|
| DPS results change with the option off | D2 and the baseline check |
| Healing bonuses combined wrongly | Phase E step 3 before any HPS is called accurate |
| Ally treated as player or enemy somewhere | Search every `is_player` and `target.name` check in phase B |
| Users read HPS as real raid healing | Say in the UI help: no overhealing, one target |

## 11. Open questions for the user

1. **Damage on the ally:** should it take hits, so that Roaming Mend and Kolto Shell heal?

Decided by the user (2026-12-26):
- Heals and absorbs stay separate. No combined total anywhere.
- No "first spec": the rules come from the game data and are built for all specs at once. Logs of any spec are only used to check them.
- 2026-12-27: go-ahead for phase B with the ally at 50% health and the fight starting at the first heal; heals are simply another action type like `DamageHit`.
- What a healing run fights (perhaps a different dummy) is decided later. Do not build around the current dummy more than needed.
