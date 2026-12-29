# Plan 10: Multi-Target (Cleave and AoE) Simulations

Status: draft v3, 2026-12-27: areas also reach the player and the ally (user decision: one area rule for damage and heals). v2 was 2026-12-22, checked against `master` b78129f and the live extracted data; only the parts about friends were checked again for v3. Size: L, three phases. Risk: **high** (core branch execution path; no formulas). Get an explicit go-ahead before each phase.

## 1. Summary

Every simulation has one target, so an area ability hits once whatever its `max_targets` says. This plan adds N stacked dummies (1-8). Area abilities hit each living dummy up to their extracted cap, DoTs spread where the data spreads them, and results show total and primary-target DPS.

The same rule covers friends: an area for friends reaches the player and, in a healing run, the ally ([plan 13](13_healing_output.md)). Today it finds one of them at most, so area heals are too low and Volt Rush heals nobody (section 4.7).

What the user sees:
- A **Targets** input (1-8, default 1) next to the dummy HP.
- Total DPS, primary-target DPS, damage per target, and "Avg targets hit" per ability when N > 1.

### Decisions in this draft

| # | Decision | Why |
|---|---|---|
| D1 | All dummies are stacked: every enemy is inside every radius and cone. | The engine has no positions. Geometry can come later. |
| D2 | The fight ends on the primary's HP or `duration`, as today. No "until all targets die" option in v1. | After the primary dies the player would keep attacking a corpse; "all" needs target switching, which is out of scope. |
| D3 | The primary is always `sim.enemies[0]`, never `caster.current_target`. | A self-aimed cast sets `current_target` to the player. |
| D4 | With one dummy, an area that asks for an enemy never enters new fan-out code. Areas for friends, and those that do not say, do (4.7). | Keeps "identical" provable for 258 of the 376 areas (362 branches, 14 effects). The other 118 may change results and are compared one by one. |
| D5 | All hits of one area branch resolve from one snapshot (section 4.4). | Otherwise the first dummy's hit can consume a buff before the second dummy is hit. |

Out of scope: rotation target switching, multi-dotting by hand, geometry, more than one ally, or allies that act (`docs/multi_player_features.md`), any combat formula.

## 2. What the data says

Live extracted data, counted per branch:

| Fact | Count | Consequence |
|---|---|---|
| Branches with an area override | 376 (340 sphere, 20 cone, 2 cylinder, 14 `enemies_list`) | Main fan-out point: `Branch.execute`. |
| Effects with an area override | 14 | Second fan-out point: `Effect.execute` (Severing Slash, Flame Burst). |
| Areas (branch or effect) that ask `is_enemy` | 258 | Dummies only. |
| Areas that ask `is_friend` or `is_party_member` | 96 | The player and the ally. 7 of them exclude the caster. |
| Areas that ask neither | 22 | The conditions do not say who may be hit. See 4.7. |
| Order when more fit than the cap | 342 `closest`, 34 `least_health` | `least_health` needs the health of the player and the ally. |
| Area branches whose only action is `call_effect` | 201 | Most area damage happens one call deeper, so context and snapshot must carry through nested calls. |
| Conditions `if_primary_target`, all negated | 87 (85 on area branches) | "Everyone **except** the primary" splash (Force Scream, Flame Burst). See 4.3. |
| `max_targets` missing | 14, all `enemies_list` | No cap to invent: every sphere, cone and cylinder has one. |
| `enemies_list` branches | 14, none with a decoded action | Nothing to fan out; leave them as they are. |
| `max_targets` = 1 | 22 | Cap order matters. See 4.2. |
| Area branches that also call a caster-side effect | 20 calls | May wrongly run once per target. See 4.5. |
| Area branch calling an effect that itself has an area branch | 2 (Shatter / Plasma Brand) | Different triggers (`on_pre_remove`, `on_pre_death`), so no N x N hits from a single cast. |

## 3. Phase A: plumbing, no behavior change

1. `RunConfig.target_count: int = 1`, validated 1-8. A flat field, like `dummy_hp`. Pass it through the payload, `engine_settings` for batch workers, and `prepare_simulation(..., target_count=None)`.
2. In `prepare_simulation`, move the dummy setup into a helper and call it N times. Every dummy gets the same level, HP, start/end HP and its own deep copy of `debuff_module`. Names: `Target Dummy`, `Target Dummy 2`, ... (metrics are keyed by name, so names must be unique).
3. `sim.enemies = [primary, *extras]`. The return value stays `(sim, player, primary)`; about 50 files call it.
4. `run_timed` is unchanged (D2).

## 4. Phase B: fan-out

### 4.1 Where

```python
AREA_OVERRIDE_TYPES = frozenset({"aoe_sphere", "aoe_cone", "aoe_cylinder"})

def _area_override(overrides):
    """The last override if it is an area one, else None (overrides apply in order; the last one wins)."""

def _fan_out_targets(override, sim, ...):
    """Everyone this area reaches: living dummies (primary first), the player and the ally.
    Conditions first, then the order in the data, then max_targets."""
```

`Branch.execute` and `Effect.execute` become a thin wrapper: when there is an area override and D4 allows it, run the current body once per target; otherwise run it exactly as now.

- The pre-combat rule stays: a sphere or cone during pre-combat hits nobody.
- A branch counts as run if it ran for **any** target (`run_if_none_ran` gates).
- `proc_chance` is rolled per target **[choice, check in logs]**.
- `aoe_cylinder` is not handled by `_resolve_target_overrides` today and falls through to the current target. Add it to the fan-out only; N = 1 stays as is.
- An override that is not an area one (`primary_target`, `trigger_target`, `caster`) never fans out. Force Choke has an area effect with a `primary_target` branch and must stay that way.

### 4.2 Cap after conditions

Filter in this order: alive, then branch conditions, then `max_targets`. If the cap came first, the primary would use a slot even in "not the primary" branches, and a `max_targets: 1` jump to a target *without* the DoT (Scorch, Plasmatize) would pick the primary, fail its condition and never jump. **[choice]**: the data does not state the order.

Conditions containing `random_chance` must be evaluated once per target, not once to filter and again to run.

### 4.3 Primary versus current target

Two different things need names in the context:

- `enemy_target`: the enemy this iteration acts on. Set per iteration, so nested calls and `actor_4` conditions see the right dummy. An iteration on the player or the ally leaves it alone.
- `primary_target`: the enemy the ability was aimed at. Set at the outermost fan-out and never overwritten by nested ones.

`requirements.py :: if_primary_target` is hardcoded to `True`. It becomes `target is primary_target`, falling back to `True` when there is no fan-out context. Without this change all 85 of those area branches (damage and heals) would stay silent at any N.

Events raised by an effect sitting on a dummy (`DotTick`, `EffectExpire`, timers) currently pass no `enemy_target`, so an area tick from dummy 3 would resolve to the player's current target. Set `enemy_target` to the effect's holder when the holder is an enemy. At N = 1 that is the same dummy.

### 4.4 One snapshot per area hit

`HitGroup` already parks post-hit triggers so main-hand and off-hand hits share one state, but each nested `Branch.execute` replaces it with its own group or `None`. With fan-out, dummy 1's hit would fire its procs before dummy 2 is hit.

Open one group around the whole fan-out and let nested branches join it instead of replacing it. Seal it after the last target. Procs then fire in hit order, primary first. This holds for N > 1 only. **[choice, check in logs]**: a buff consumed "on next hit" should apply to all targets of the same area hit.

### 4.5 Caster-side effects inside area branches

20 calls inside area branches give the *player* something: Chain Lightning and Telekinetic Wave (buff and cooldown change), Severing Slash and Cleaving Cut (stacking buff), Force in Balance. Running them per target may be correct (stacks per enemy hit) or wrong (cooldown reduced N times).

Default: once per target, because that is what the blueprint literally says. Before phase B is called done, list all 20 with their effect at N = 4 and check the damage-relevant ones against a log or in game.

### 4.6 Dead extras

`DotTick` and `DamageHit` have no death check, because until now the fight ended at the first death. When N > 1, skip hits and ticks on a dead dummy so corpses do not add DPS. `on_death` jumps (Bouncing Eradicate) still work: the dead dummy is filtered out and the next living one is chosen.

### 4.7 The player and the ally

**Who gets hit follows from the data.** The candidates of an area are the dummies, the player and, in a healing run, the ally. `is_enemy`, `is_friend`, `is_party_member` and `is_target_caster` ask about the target (since 2026-12-27) and sort them out. No list of abilities, no check whether an action is a heal. `_requires_friend` in `abilities.py`, which picks the ally today, is then not needed and goes.

What this fixes:
- **Area heals** (Revivification): the ally and the player are both healed, as in the user's log.
- **Volt Rush / Telekinetic Blitz, Roaming Mend / Wandering Mend:** the projectile searches for the closest target that carries the mark, cap 1. It finds the marked ally only if conditions come before the cap (4.2). Today it finds the dummy and heals nobody.
- **Aegis Shield:** the player gets their own party buff.

What needs care:
- **The 22 areas that ask neither.** Four are the two pairs above. The others include damage (Flame Burst, Ion Pulse, Plasma Flare, Shockstrike, Flaming Fist, Immolate) and taunts. The condition may sit one call deeper. Go through all 22 before writing the rule: none may damage the player or the ally.
- **"Primary first"** (4.1) is for enemies. Friends follow `sort_type`: with `least_health` the ally at 50% comes before a player with more health.
- **Positions:** D1 puts the player and the ally inside every area too **[choice]**. For a ranged player that is generous: Volt Rush looks for a friend within 2.1 m of the enemy.
- **`raid_members` (12 branches) and `party_members` (5)** are lists, not areas, but reach the same people. `raid_members` has no rule in the engine, `party_members` means the caster only. Use the same candidates.
- **Fight clock:** a heal or buff on the player must not start the fight. The first heal on the ally does, as today.
- **DPS can change with one dummy**, because more buffs and heals land on the player and relics can trigger on heals. Compare all saved configs with many seeds and explain each difference.

Roaming Mend still needs the ally to take damage before it heals. That is not part of this plan.

## 5. Phase C: metrics, UI, docs

- `Metrics.damage_by_target`, and targets hit per area activation.
- **Execute phase:** `log_damage` uses the *hit* target's HP. For N > 1 use the primary's HP, or the split mixes phases. The damage math keeps using the hit target's own HP.
- **Buff table:** `build_buff_rows` treats any entity other than `target.name` as the player, so debuffs on dummy 2 would be listed as player buffs. Pass the set of enemy names and label rows by dummy.
- **Combat log:** add the target name to each row. HP columns follow the primary.
- **Batch runs:** return the per-target totals from workers.
- **Leaderboard** (`feature/cloud-sync-discord` only): add "`target_count` must be 1" to `tools/build_leaderboard_rules.py` and `functions/_lib/legality.js`. Otherwise an 8-target run can be submitted as single-target DPS. This must ship no later than the Targets input.
- Docs: `docs/engine_mechanics.md` sections 1, 8.3 and the `if_primary_target` row; `ARCHITECTURE.md`; user guide; `CHANGELOG.md`.

### 5.1 The ally on the page (moved here from plan 13, user decision 2026-12-27)

- The switch *Healing target* with the ally's health (default 50%): run config fields `healing_target`, `healing_target_hp_pct`, passed through the payload, batch workers and `prepare_simulation`.
- Results `hps` and `aps` for the ally, a healing tile and sections in the Healing tab, all hidden when the switch is off. Heals and absorbs stay separate.
- Combat log rows for heals and bubbles on the ally. `build_buff_rows` must label the ally's buffs as the ally's.
- Leaderboard: runs with a healing target must not be accepted as DPS runs. The rule must be there no later than the switch.
- Still open: what a healing run fights, and whether the ally takes damage (Roaming Mend and Kolto Shell need it).

## 6. Tests and verification

`tests/test_multi_target.py`:

- A: `target_count=1` equals the default event for event; extras have independent debuffs and unique names.
- B: cap respected, primary first; condition filter before cap; dead extra skipped; `primary_target` never fans out; "not primary" splash hits N - 1; nested call hits the iteration's dummy; DoT on dummy 3 ticks dummy 3; a consumed buff applies to every target of the hit; effect-level area.
- B, friends: an area heal reaches the ally and the player, in the order of the data; "not the caster" skips the player; Volt Rush heals the marked ally; no area damages the player or the ally; Aegis Shield lands on the player.
- C: per-target damage sums to the total; execute split follows the primary; dummy 2 debuffs are not player buffs.

After phases A and B:

1. Full suite at 100%.
2. N = 1 identity on four configs x three seeds: every damage event, the event count and the final RNG state. After phase B this holds only for configs where no area for friends runs; for the others see 4.7. `tools/dps_baseline.py --save` / `--compare` across all presets as the wider check (it compares results, not events).
3. `tools/gen_debug_engine.py --check`. The debugger uses a generated copy of `Branch.execute`, so phase B **will** need its patches updated and the copy regenerated.
4. N = 2 and N = 4 runs on one splash spec, one DoT-spread spec and one plain AoE rotation. Single-target abilities must still hit only the primary.
5. Run time at N = 8 in a batch and in the browser build.

N > 1 draws more random numbers, so its results are not comparable seed by seed with N = 1.

## 7. Risks

| Risk | Guard |
|---|---|
| Single-target results change | D4 and the identity check |
| Procs or stacks multiply wrongly with N | 4.4, 4.5 and log checks |
| Area damage lands on the player or the ally | Review of the 22 areas (4.7), with a test over all live abilities |
| Spread DoTs land on the wrong dummy | `enemy_target` from the effect's holder, with a test |
| Rotations look weak on many targets | Expected: saved rotations are single-target. Say so in the UI help. |

## 8. Open questions

1. Is ending on the primary's death (D2) enough for v1?
2. Do you have combat logs on two or more dummies? They would settle 4.2, 4.4 and 4.5, which are assumptions until then.
3. Which specs should be validated first?
4. Is the player always inside their own area heals and party buffs, or should that be a setting?

## 9. Done when

- [ ] N = 1 is identical after phase A. After phase B every difference comes from an area for friends and is explained.
- [ ] Area heals and party buffs reach the player and the ally; Volt Rush heals.
- [ ] Area branches and effects hit living targets up to their cap; splash skips the primary.
- [ ] The 20 caster-side calls are reviewed and recorded.
- [ ] Per-target results and UI; leaderboard rejects N > 1.
- [ ] Tests, docs and CHANGELOG are complete.
