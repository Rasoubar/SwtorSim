# How SwtorSim Assumes SWTOR Combat Works

This document describes the game mechanics the engine assumes, in the order the engine applies them. It was written from the code as it stood on 2026-11-21 and is updated as the engine changes (last update 2026-12-16: listeners subscribed during a dispatch hear it, section 11.2), from the CHANGELOG, `TODO.md` and earlier sessions. It describes behavior; it does not change it.

Where to find the code for each part: `ARCHITECTURE.md`. The damage formulas are frozen (`AGENTS.md` rule 1); this document only describes them.

**Evidence labels.** Many rules carry a label saying where they come from:

- **[log]** checked against a combat log (Parsely, raw game log) or tested in game by the user.
- **[data]** follows directly from the extracted game data (the GOM blueprints).
- **[choice]** an engine decision with no recorded game evidence. These are the first places to look when the sim and the game disagree.

Rules without a label are plain engine mechanics (how the clock or the event queue works).

**Evidence.** For the rules in sections 6.5 to 6.7, the tests and log counts are in [`findings.md`](findings.md), under IDs such as `CHANNEL-3`. The other sections still carry their evidence inline. New to the engine? Start with [`start_here.md`](start_here.md).

---

## Contents

1. [Scope: what is simulated](#1-scope-what-is-simulated)
2. [The clock and the event queue](#2-the-clock-and-the-event-queue)
3. [How game data becomes abilities, effects and branches](#3-how-game-data-becomes-abilities-effects-and-branches)
4. [Setup: the order the character is built](#4-setup-the-order-the-character-is-built)
5. [The decision loop and the rotation](#5-the-decision-loop-and-the-rotation)
6. [Casting an ability](#6-casting-an-ability)
7. [Effects: application, refresh, ticks, expiry](#7-effects-application-refresh-ticks-expiry)
8. [Branches: how they are selected and run](#8-branches-how-they-are-selected-and-run)
9. [Actions](#9-actions)
10. [Damage: from action to landed hit](#10-damage-from-action-to-landed-hit)
11. [Procs: triggers on the event bus](#11-procs-triggers-on-the-event-bus)
12. [Conditions](#12-conditions)
13. [Resources](#13-resources)
14. [Stats, Alacrity and time scaling](#14-stats-alacrity-and-time-scaling)
15. [Combat state, stealth, immunity, death](#15-combat-state-stealth-immunity-death)
16. [Pre-combat (pre-pull)](#16-pre-combat-pre-pull)
17. [Simplifications and toggles](#17-simplifications-and-toggles)
18. [Open questions and points that look inconsistent](#18-open-questions-and-points-that-look-inconsistent)
19. [Older docs](#19-older-docs)

---

## 1. Scope: what is simulated

- **One player against one training dummy.** The dummy never moves and never deals health damage. Optionally, when `incoming_attack_interval > 0`, it swings a 0-damage AoE melee attack (`events.py :: IncomingAttack`, starting one interval after T0) that dispatches `on_pre_damage_taken` and `on_damage_taken` on the player so reactive/retaliation procs can fire **[choice]**. Until a real defense/shield roll is built (`TODO.md`), `incoming_avoid_chance` % of swings resolve as avoided (`effResultParry`) and `incoming_shield_chance` % of landed swings as shielded (`effResultGlance`) (`events.py :: incoming_attack_result`) **[choice]**. There are no other players, companions or adds.
- **Heals on the player always count** (user decision 2026-12-27; `events.py :: HealHit`), apart from the damage: `metrics.py :: total_self_healing`. The player is always at full health, so overhealing is not known and heals that need low health or damage taken do nothing. Heals before the fight starts fire their events but are not counted, and nothing heals while the character is loaded **[choice]**. Heals that are a share of max health use `player_max_health` from the run config, 700,000 unless set **[choice]**: geared raiders in level 85 logs have about 640,000 to 790,000 **[log]**.
- **There is no companion:** a branch aimed only at a companion does nothing (`abilities.py :: _resolve_target_overrides`). Before 2026-12-27 it landed on the caster, so Berserk healed twice.
- **A healing run** (`prepare_simulation(healing_target=True)`, off by default) adds one ally at 50% health **[choice]** whose health never changes. `friendly` casts and areas that ask for a friend land on it; the first heal on it starts the fight **[choice]**. Without an ally they land on the player or do nothing. Nothing hits the ally, so heals that need damage taken (Roaming Mend, Kolto Shell) do nothing.
- **Heal events:** `on_pre_healing_dealt`, `on_pre_healing_taken`, `on_healing_taken`, `on_healing_dealt`, in that order **[choice]**. A hit that leeches heals its caster just before the damage lands (`DamageHit.resolve`, `healing_math.py :: calculate_leech`) **[log]** and fires the same four events, never as a crit; relics that react to heals can trigger on it **[data]**.
- **Otherwise damage only.** Absorbs, threat, movement, knockbacks, stuns and similar actions are read from the data but do nothing (see section 9).
- **Position is fixed.** The player is always behind the target (`if_caster_positioning` is always true) at a fixed distance: the run config's `combat_distance` (default 30 m), set on the player and the dummy when they are created, on every run path (CLI, batch, debugger, web GUI); the debugger and the rotation builder's preview also set it on both after building the fight, from the fight's own run config (the builder: its Distance field when filled, else the run config it takes the build from, else the 30 m default), so a distance another run left in the global default does not carry over **[choice: nothing moves, so one distance holds for the whole fight]**.
- **The fight is an Operation/Flashpoint encounter** by default (`in_flashpoint_operation = true`), which matters for abilities gated by `cnd.global.is_in_flashpoint_operation`.
- **The dummy** has 10% defense against every attack, base armor 19,054 at level 85 and 17,225 at level 80 (`entities.py :: DUMMY_ARMOR_BY_LEVEL`), toughness 5, creature type 1, resolve immunity, and is always in combat. It is immune to effects tagged banish, knockdown, physics, root, snare, sleep, stun, blind, fear, lift or hindered (`tag.abl.debuff.*`; the Grant Immunity tags of the game's training dummy), so slows, roots and stuns never land on it (`entities.py :: DUMMY_IMMUNITY_TAGS`) **[data]**. With `training_dummy_armor_debuff` on it carries the 7 raid debuffs for the whole fight (Sundered -20% armor, Beat Down +5% melee, Marked +5% ranged, Vulnerable +5% Force, Susceptible +5% Tech, Assailable +7% elemental/internal, Overwhelmed +10% AoE), built from the game's own training-dummy debuff blueprint **[data]**.
- **Raid states on the dummy (`target_states`).** Each listed state (`damage_over_time`, `bleed`, `burn`, `accuracy_reduced`; `run_config.py :: TARGET_STATES`) puts a permanent effect on the dummy that carries only that state's `tag.abl.debuff.*` tag: no stat changes, no ticks, no damage (`config_load.py :: load_target_state_effects`) **[choice: stands in for the same state kept up by other raid members; off by default, so a training-dummy run stays as in game]**. Its applier is a stand-in raid ally, never the player, so conditions limited to the caster's own effects (`from_actor: caster`) do not see it, while conditions on any applier do (`from_actor: actor_1`, e.g. Rail Shot / High Impact Bolt's has_effect on DoT, stun, knockdown and others). It is never replaced by a by-tag effect sharing its tag (section 7.2, step 5), so the player's own effect cannot take over its permanence **[choice]**. Stun is not offered: the dummy is immune to it.
- **Dummy HP at the fight start (`target_start_hp_pct`).** The dummy's max HP is `dummy_hp`; it starts the fight at `target_start_hp_pct` % of that, rounded down so it is never above the chosen fraction, at least 1 HP (`setup.py :: apply_target_start_hp`, on every run path that builds the fight through `prepare_simulation`) **[choice: lets a run study the sub-30% phase alone; 100 (full HP) by default, so a normal run is unchanged]**. Max HP is not changed, so every check on the target's HP share (the `sub_30` damage bucket, the execute split in the results, `target_hp` conditions) sees the lowered share from the first hit; 30 puts every hit in the sub-30% phase. The fight ends as usual: at the kill or at `duration`.
- **Level** comes from the build: 80 on Live, 85 on PTS, each with its own curves (`combat_curves.json`).

---

## 2. The clock and the event queue

The engine is a discrete-event simulation. Nothing happens between events; time jumps from one event to the next.

**Ordering.** Events sit in a min-heap keyed by `(time, sequence number)`. Two events at the same time resolve in the order they were scheduled (first scheduled, first resolved). Several mechanics depend on this order; for example a DoT's last tick and an `EffectExpire` at the same timestamp would resolve expiry-first if the expiry was scheduled first (section 7.6).

**Same-time order with step timing** (run config `enable_frame_timing`, on by default; `engine.py :: Simulation._queue_order`). Events that land on the same step resolve in the order they were **exactly due**, before rounding up to the step **[log]**. DoT ticks, channel ticks, effect expiries and effect timers carry that time (`Event.exact_due`); everything else (presses, projectile hits, cast ends) counts as due on the step itself. When two are due at the same moment (`Event.same_due_rank`): ticks, then other events, then expiries and timers, so an effect covers everything up to and including the moment it ends; then scheduling order.

- *Ticks against effects ending* (149 raw logs, 227 cases on one step): the tick is logged first in 0% when due 80-130 ms after the end, 8% at 40-80 ms, 30% at 15-40 ms, 58% about the same time, 86% at 15-40 ms before it, 100% beyond. Log stamps scatter by about 15 ms, which blurs the middle. DoT ticks against each other agree in 12 of 12 cases 40 ms or more apart.
- *Virulence dummy test:* Cull pressed 9.1 s after Weakening Blast ticks at about 9.96 s, on the 10.0 s step; the 10 s debuff still echoes it (5 of 5).
- *Lethality parse:* Corrosive Dart_3 is due exactly on the step of a queued Toxic Blast, so Blast consumes the Dart first and Dart_3's end re-applies it (10 of 11 Blasts; the 11th had no Haze tick due).
- *Presses* **[choice]**: counting a press as due on its step is not proven. Ticks go first in the logs even when the press was due 15-40 ms earlier by the end of its GCD (19 of 19), and the Hatred parses agree (Crushed keeps its last tick when Eradicate is pressed on that step; Raze procs are never closer than its 8.40 s lockout). Beyond 40 ms there are only 14 cases (press first in 10).

Queued times are rounded to 9 decimals so that two events on one step compare equal. With the switch off, scheduling order decides, as above.

**Nested resolution.** Much of the work does not go through the queue at all. An instant ability executes its effects inside the cast call. An undelayed hit is calculated, lands and fires its procs inside the action that created it, and those procs can deal damage and fire further procs, all at the same timestamp, depth first. Only things with a real delay (cast bars, channel ticks, DoT ticks, expiries, projectiles, delayed actions, charge recharges, resource ticks, the next decision) are queued.

**Time precision.** Timers that the player reads (`next_gcd`, cooldown end times, recharge end times) are rounded to 4 decimals. Decision times are rounded first and then clamped to "not earlier than now", so the clock never moves backwards.

**T0 is the start of combat.** The fight clock (`combat_start_time`) starts at the first damage that lands on the dummy or the first lasting debuff-slot effect (`conSlotEffectNegative`, hidden or not) the player puts on it, whichever comes first (`events.py :: start_combat`, `abilities.py :: Effect._starts_combat`). Every log line and report time is relative to it; pre-combat times are negative. This is the game's `EnterCombat` **[log]** (Advanced Prototype openers, 2026-12-22): Rail Shot enters combat at the press, 0.56 s before its damage (its 0.5 s timer effect is a hidden debuff-slot effect); Thermal Detonator when the bomb attaches, about 3.4 s before its damage; Shoulder Cannon on the hit. Internal carriers (`conSlotEffectOther`: Shoulder Cannon missiles, Dual Saber Throw) do not start combat, their damage does (Dual Saber Throw: user, in game). Debuff-slot effects without a duration do not count **[choice: no log covers them yet; `TODO.md`]**.

**End of the fight.** The run stops at the first of:
- `duration` seconds after T0 (events later than that are not resolved);
- the dummy reaching 0 HP (the event that kills it finishes resolving, then the run stops).

Before T0 the end is open while pre-combat is running (with a hard cap of 600 s + duration as a deadlock guard).

**DPS** is total damage divided by the time from T0 to the end. The **execute phase** is every hit landed while the dummy is at or below 30% HP.

**Randomness.** One seeded random stream drives everything: accuracy rolls, the damage roll, crit rolls, proc chances, `random_chance` conditions, action `chance` fields, the GCD stall model, and the phases of the first resource tick and of periodic procs. The same seed and the same inputs reproduce the same fight.

---

## 3. How game data becomes abilities, effects and branches

The extractor turns the game's GOM nodes into JSON blueprints. The engine assumes the following structure and meanings.

### 3.1 The hierarchy

```
Ability (abl.*)                cost, GCD, cooldown, charges, activation, target rule, conditions
  Effect 1..N (numbered)       duration, tick interval, tags, stack charge, conditions, target overrides
    Branch (sub-effect 2..M)   triggers, conditions, target overrides, actions, "else" gate
      Action                   damage, apply effect, resource, cooldown, stack change, ...
```

- **Ability.** Missing `type` means passive. An active ability without data uses a 1.5 s base GCD and triggers the GCD; a passive uses neither.
- **Effect.** Each GOM effect node is one numbered effect. Effect 0 is skipped.
  - **Entry vs called.** An effect is an *entry* effect (runs when the ability activates) unless one of its sub-effects carries `IfCalledByEffect`; called effects run only when another action names them (`call_effect`, `apply_effect`) **[data]**.
  - **Persistent vs instant.** An effect with a duration above 0, or flagged passive by its `SetPassive` initializer, lives on an actor. Anything else is instant: its branches run once and nothing is stored.
  - **Alacrity flag.** `effIgnoreAlacrity` defaults to *false* for effects that tick and *true* for effects that only have a duration, when the node does not say **[data]** (extractor default).
- **Sub-effect 1 is the header.** Its conditions, target overrides and initializers become the effect's own conditions, overrides and initializers. Sub-effects 2 and up become the branches.
- **Branches with no trigger** are given `on_apply`, so they run when the effect is applied (or, for an instant effect, when it executes).

### 3.2 Conditions the extractor removes

These GOM conditions are dropped and treated as always true: `IfCalledByEffect`, `IsAlive`, `IfWeaponType`. (`IsChanneling` was dropped until 2026-12-05, `InRange` until 2026-12-11 and `IsEnemy` until 2026-12-27; all three are now kept, see the condition table.) A dropped condition inside an **AND** simply disappears; inside an **OR** it makes the whole OR true (so `IsAlive OR (InRange AND HasAbility)` becomes "always true", not "HasAbility"). A gate that reduces to always true is removed.

### 3.3 If / else chains

`effCondition_Else` on a sub-effect chains backwards through any consecutive earlier sub-effects that also carry `effCondition_Else` up to the starting branch (`if` -> `else if` -> `else`), so the branch runs only if none of those earlier branches ran **[data] [log]** (confirmed in-game on Obliterate's 3-branch chain and Energy Burst's 4-branch chain). `effCondition_IfElseBlock` means "run only if no earlier member of the same block ran" and does not join a following `effCondition_Else` chain **[data] [log]** (Creeping Terror and Sever Force mix `IfElseBlock(1)` on sub-effects 2 and 3 with `Else` on sub-effect 4, so sub-effect 4 only checks sub-effect 3 and double-hits in-game when sub-effect 2 runs). The extractor writes both as `run_if_none_ran: [indices]` on the branch **[data]**.

### 3.4 Actions removed or reshaped by the extractor

- Dropped entirely: `PlayAppearance`, `ModifyThreat`, `Immobilize`, `ModifyMovementSpeed`. An effect made only of these is dropped unless it has a duration; then it is kept with its tags, duration and stacking but without those actions, because it still sits on its target and `has_effect` checks on its ability or tags see it **[data] [log]** (Rabid Projection's 15 s Effect 2, whose only action is `PlayAppearance`, is checked by Raging Burst, Obliterate, Furious Strike and Force Crush; the PTS Fury parse shows it lasting 15 s from Berserk). Kept snares and roots never land on the dummy (section 1 immunity); kept speed buffs land on the player and change nothing the sim models.
- `WeaponDamage` becomes a `damage` action with `hand` and `attack_type` read from the equipment slots: slot 5 = melee main hand, 3 = melee off hand, 2 = ranged main hand, 4 = ranged off hand **[data]**. Flurry blow counts are kept.
- `SpellDamage` becomes a `damage` action with the GOM damage type (1 kinetic, 2 energy, 3 elemental, 4 internal).
- `ModifyStat` amounts that scale with item rating (relics, adrenals) are resolved at extraction time with the standard rating of the chosen item rating **[log]** (relic surge values matched the in-game tooltip and PTS parse). Extractor defaults are Live 380 and PTS 380 **[choice]** (user request 2026-12-15).
- Trigger delays: `on_pre_remove` / `on_timer_expired` / `on_remove` triggers get `delay = effect duration`; `on_tick` triggers with a tick number get `delay = tick number x tick interval`.

### 3.5 Ability targeting from the data

The game's `ablTargetRule` is extracted as `target_rule` **[data]**:

| Rule | Who the cast is aimed at |
|---|---|
| `attackable` | the enemy |
| `self`, `friendly`, `friendly_dead`, `companion`, `grouped`, `ground_self`, `cover_object` | the caster |
| `ground`, `any`, missing | the enemy if the ability's own conditions require a target that is not the caster (a negated `is_target_caster` in the top-level AND: Holotraverse) **[data]**; otherwise a heuristic: the enemy if the ability is tagged aggressive or basic attack, or has any damaging branch; else the caster **[choice]** (kept as the fallback for these rules when `target_rule` was extracted, CHANGELOG 97; why the heuristic itself was chosen is not recorded) |

An `attackable` ability aimed at the caster or the ally is refused (`Ability.aimed_at_wrong_target`) **[data]**.

A self-aimed ability can still damage the enemy through its own AoE target overrides (Sweeping Slash, Force Wave). Aiming at the enemy only because the conditions exclude the caster does not make a cast aggressive: Holotraverse does not enter combat or break stealth **[choice]** (keeps `is_aggressive` unchanged for every other ability; CHANGELOG 2026-11-30). Section 6.3 explains how "aimed at" differs from "aggressive".

---

## 4. Setup: the order the character is built

`prepare_simulation` builds a fight in this order. The order matters because later steps read state the earlier ones created.

1. **Split the loadout.** The loadout is the discipline's `active_abilities`, the picked skill-tree slots, the tactical, legendaries and relics. An ability the class base package lists but the discipline's skill tree also offers (e.g. Furious Power, Force Clarity, Mad Dash, Whirlwind) is a tree choice only: the extractor leaves it out of `active_abilities`, so it is loaded only when its slot is picked **[log]** (user check in live 2026-12-16: Furious Power is not on a Marauder's ability list when not picked). The class base package adds only its talents, none of its `abl.*` abilities (`extractor/disciplines.py :: _class_base_entries`): every ability the game still gives is also granted by the combat style package, the discipline package or the utility package, and what the class base package alone lists is gone: Thermal Sensor Override, Reserve Powercell, the class buff actives (their `_passive` copies stay and `class_buffs.py` applies them), Sprint, and ones a combat style lost or has its own copy of (Evasion on Sniper, Hydraulic Overrides on Powertech, which has `hydraulic_overrides_powertech` in its tree) **[log]** (user check in live 2026-12-21: every ability this drops is missing in game). Active abilities (not `tal.*`) become castable `Ability` objects. Everything else (passives, talents, tactical, legendary implants, relics) is a passive blueprint. Abilities that another loaded ability triggers by name (`execute_ability`, the programmatic `custom` hook) are loaded too; they are indexed first so the selected ability wins a name clash. A loadout with Take Cover or Crouch also gets the engine-made Leave Cover ability (section 15) **[choice]**.
2. **Player base stats** from the build (a shared `Force-Tech Power` key fills both Force Power and Tech Power; one attack only ever reads one of them). Standard health comes from the level curve. Stats are recalculated.
3. **The dummy**, with its permanent debuffs.
4. **Seed the random stream.**
5. **Load passives in two passes** (with `sim.loading` set, see section 14):
   - Pass 1: register every passive and apply its root `stat_changes` as a permanent effect. This happens for all passives first, so a `has_ability` check in one passive sees every other passive regardless of order.
   - Pass 2: run each passive's entry effects with the player as caster and target. Persistent passive effects are applied to the player and their triggers are subscribed to the event bus.
   - A passive that another loaded ability calls by name (`execute_ability` or the programmatic `custom` hook; `config_load.py :: called_ability_fqns`) is skipped in Pass 2: it is registered in Pass 1, so the call finds it, and its entry effects run only when it is called **[data]**. This holds whether the passive is selected (Arsenal's and Gunnery's discipline lists name theirs) or loaded only as a dependency. In current data that is 7 passives: the 6 PTS Mercenary / Commando "Supercharged" payloads of Explosive Ventilation / Recharge Cells, and The Life Warden's 600 s lockout (live and PTS). Before, each was applied at load, so the 6 s buff (or the lockout) started before the first cast. The Player 11 Arsenal parse shows the buff only after Explosive Ventilation **[log]**. The parse cannot tell "applied when learned, long expired" from "never applied at learn"; both match the game at the pull.
6. **Class buffs.** Every player gets all four class buffs (Unnatural Might, Mark of Power, Coordination, Hunter's Boon), built from their extracted passive blueprints, skipping any the player already has (or its mirror from the other faction). Legacy unlocks are assumed. Plus a hidden permanent bonus: +1% accuracy, +1% crit chance, +1% crit multiplier.
7. Stats are recalculated and `sim.loading` is cleared.
8. **Charge modifiers** are applied to every active ability (bonus max charges from talents).
9. **Rotation** is built; pre-combat steps and the pull gate are read from the rotation file. Every rotation ability id (fixed and optional steps, priority-pool options, weave) that is not in the loadout is reported once with a `[WARN]`: at run time such a step or option is skipped silently **[choice: a stale or misspelled id otherwise goes unnoticed]**.
10. **First events:** either the pre-combat runner at t = 0, or the first `PlayerReady` at t = 0. The first `ResourceTick` is placed at a random time within one tick interval, then repeats (section 13).

---

## 5. The decision loop and the rotation

### 5.1 One decision chain

The player makes decisions through `PlayerReady` events. There is exactly one live chain per player: every hand-off (`schedule_next_decision`) starts a new generation, and any older `PlayerReady` still in the queue does nothing when it fires.

A `PlayerReady`:
1. does nothing while pre-combat owns the player;
2. asks the rotation to act;
3. if something was cast, hands off to the next decision time;
4. if nothing was cast: if the GCD is still running it wakes at the next remaining lead-time window before `next_gcd` (if any), else waits for the GCD end; otherwise it polls again 0.1 s later and, unless a cast or channel is in progress, records a **rotation stall** until something casts. A full loop pass in which every step was skipped (`optional` steps, optional blocks) counts as nothing cast: it stalls and polls again 0.1 s later (`Rotation.idle_pass`) **[choice: skipping takes no time, so the loop would otherwise repeat forever at the same moment]**.

**Next decision time** = the GCD end (`next_gcd`), or earlier by the largest lead time among unresolved off-GCD `weave` entries and the steps that could be next: the upcoming step and, past `optional` steps and blocks, the ones behind it up to and including the first step that can't be skipped. A step without its own `lead_time` uses the rotation file's `default_lead_time` (set in the Rotation Builder toolbar), else 0.1 s. A step with an on-GCD ability, or a priority block whose first viable option is on the GCD, gets no lead (an early wake-up would only let a lower-priority off-GCD option jump ahead).

Cast and channel completions also hand off, so the decision after a 2 s cast happens at the end of the cast, not at the GCD end.

### 5.2 Rotation structure

A rotation is an ordered `sequence` of steps, an optional `loop_anchor`, and an optional `weave` list.

- Steps before the `loop_anchor` are the **opener** and run once. After the last step the pointer goes back to the anchor; the steps from the anchor on loop forever.
- The rotation evaluates **only the current step**, with one exception: the early press.
- **Early press (`Rotation._evaluate_early`):** before the GCD ends, the rotation looks past `optional` steps and blocks that won't be cast when the GCD ends, and casts the first off-GCD ability behind them whose lead window is open. The steps it looked past are then skipped. **[choice: a player who sees that a step can't be used presses the next one.]**
  - Cooldowns, buffs and rules of the skippable steps are read as of the GCD end. A step that will be cast then keeps its place, and nothing behind it goes first. A proc in the last 0.1 s isn't foreseen.
  - It stops at the first step that can't be skipped, and does not look ahead while a cast or channel is running.

| Step | Behavior |
|---|---|
| `fixed` | Blocks until its ability casts. Before the GCD ends (lead-time wake-up) it can only cast an off-GCD ability. |
| `priority_block` | Tries its options top to bottom; casts the first whose rules pass and whose cast succeeds. Blocks until one casts. Before the GCD ends only off-GCD options are considered. A missing ability is skipped (traced as "not found in loadout"). |
| `priority_block` with `"optional": true` | Same, but when no option casts and the player is free (GCD over, no cast or channel running) the block is skipped and the next step is evaluated at the same moment. While the GCD, a cast or a channel is running it waits, like an `optional` step **[choice: an unusable window should not hold the rotation; off by default, so rotations without the flag run as before]**. It does not wait for an ability that is about to come off cooldown. |
| `optional` | Tries once (before the GCD ends, only an off-GCD ability can cast). If the player is free (GCD over, no cast or channel running) the step resolves whether it cast or not. If the GCD is still running, or a cast/channel is in progress, it waits instead of being skipped. |
| `weave` entries | Loop only. Each entry behaves like an `optional` step placed before every loop step, in list order, and resets when the loop step resolves. Before `next_gcd`, unresolved off-GCD weave entries (and an off-GCD sequence step behind them) each wake at their own `lead_time`; an uncast weave entry stays unresolved for later wakes and `next_gcd` instead of blocking later entries' lead windows **[choice: lets distinct weave lead times and loop off-GCD steps fire at their configured leads without skipping entries whose rules flip mid-GCD]**. |

Rotation rules (`rules`) are ANDed. They are evaluated against the enemy as target, regardless of who the ability is aimed at. An unknown rule key stops the run with an error.

### 5.3 Busy states

While a cast bar or a channel is running, no ability can be cast, on-GCD or off-GCD (`can_cast` refuses), unless the current step has a **clip policy** that allows it. Without a `clip` field the rotation never clips its own channels or casts **[choice]** (clipping is opt-in, so rotations without `clip` run exactly as before; CHANGELOG 2026-11-28).

**Clip policy** (`rotation.py :: parse_clip_policy, clip_allowed, clip_wake_time`). Any step (fixed, optional, a priority-block option, a weave entry) may carry `"clip": {"channel_min_ticks": N, "channel_min_seconds": S, "rules": {...}}`. Omitted thresholds are 0.
- **When it may clip:** channels only **[choice]** (timed casts are never cancelled by a clip policy, since cancelling a timed cast loses the whole ability with no refund). A channel may be clipped once at least `N` ticks have landed (`N` capped at the channel's total ticks) **and** at least `S` seconds have passed since the channel started (`started_at + S >= ends_at`: never). The `rules` must also pass (same rules as a step).
- **What clipping does:** the step casts with `allow_clip`, which ends the channel in flight (section 6.2 step 2). Ticks already dealt stay, the rest are dropped. No GCD, cooldown or charge is refunded, and clipping never moves the GCD: an on-GCD clipper still waits for the GCD end.
- **Weave entries:** while a channel or cast bar is running, a step whose clip window is open is tried before the loop's unresolved weave entries (`rotation.py :: _clip_step_open`, `Rotation.evaluate`). Without this the entries wait out the channel (an optional step returns "wait" while busy) and hold the rotation until it ends, so a clip step after a weave could never clip **[choice: the clip is the author's explicit request; the skipped entries are not retried on that step]**.
- **Timing:** exact, no input delay. `Rotation.next_clip_wake` gives the moment the window opens (the later of the tick gate `started_at + N x tick interval` and the time gate `started_at + S`; not before the GCD end for an on-GCD ability), and the decision wakes then instead of at the next 0.1 s poll. A window that depends only on `rules` is polled every 0.1 s.

**Stop policy** (`rotation.py :: parse_stop_policy, channel_stop_time, arm_channel_stop`; `events.py :: ChannelStopEvent`). Set on the channel's own step, unlike a clip policy, which sits on the step that cuts in. Any step (fixed, optional, a priority-block option, a weave entry) may carry `"stop": {"after_ticks": N, "after_seconds": S, "after_gcds": G, "rules": {...}}`. Omitted thresholds are 0; a policy with no threshold and no rules is ignored. Pre-combat steps have no stop.
- **When it stops:** once every threshold that is set has been reached (the latest wins): tick `N` (on its 0.1 s step with step timing), `started_at + S`, and `started_at + G` GCDs. One GCD is the GCD the channel's own cast started, Alacrity included, so `after_gcds: 1` stops the channel at `player.next_gcd`, the moment the next GCD ability is ready; for an off-GCD channel it is `Player.calculate_gcd()` at the cast. A stop at or after the channel's own end (`N` >= its ticks, or a time at or beyond `ends_at`) does nothing: the channel runs out. With `rules`, the stop waits until they pass, checked every 0.1 s from the threshold until the channel's end.
- **What stopping does:** exact and free **[choice: user decision 2026-12-12; in game a stop is a key press]**: a tick due at that moment lands first, then the channel ends unsuccessfully through `finish_channel` (`on_channeling_ended` with `is_successful = false`, channel effects removed) and the next decision is scheduled at once. Ticks already dealt stay, the rest are dropped. No GCD, cooldown or charge is refunded and the GCD does not move. The stop is not a press, so it never pulls the last tick early (section 6.6). A channel already ended by a clip, cancel or interrupt makes the stop a no-op; the cast timeline row ends at the stop (`ActiveChannel.stopped_at`).

---

## 6. Casting an ability

### 6.1 Can it be cast? (checked in this order)

1. Refresh max charges from talents.
2. On-GCD ability and the GCD is running: no. (Exact comparison: a GCD that ends 1e-14 s from now is still running.)
3. A channel or cast bar is running: no (unless the rotation step's clip policy allows clipping it, section 5.3).
4. Charge ability with 0 charges: no.
5. Cooldown has more than 0.0001 s left: no.
6. The resource cost (after cost modifiers) cannot be paid: no.
7. The ability is aimed at the enemy (section 6.3) and the target is farther than the ability's own max range: no (`Ability.in_cast_range`). The range is the extracted `ablMaxRange` (`max_range`, decameters as in `in_range`, so 0.4 = 4 m) **[data]**, plus active modifiers on stat 71 (`STAT_abl_range_max`) that apply to the ability, flat in decameters (Lightning Swarm: +0.5 to Force attacks = +5 m) **[data]**; a percent one scales the base first, `base x (1 + %) + flat` **[choice: no percent range modifier was found to check against; same form as cooldown modifiers]**. The distance is the target's `combat_distance` (else the caster's, else the global default), with the same `1e-5` m float32 tolerance as `in_range` (Backstab 0.4f = 4 m passes at 4 m). No `max_range`, or 0, is no limit. The min range (`ablMinRange`, extracted as `min_range`, 10 m on Force Charge / Force Leap) is **not** checked **[choice: the sim has no movement and a player steps back to cast a gap closer; checked at a fixed 4 m it stalls Fury, Immortal and Carnage on their opening Force Charge]**; `range_limits_m` still returns it, with stat 72 modifiers. A ground-targeted ability is taken as placed on the target **[choice: the sim has no ground positions]**. Abilities aimed at the caster skip the check (they are at 0 m). The diagnostic reason is "Out of range (min-max m, target at d m)".
8. The ability's own conditions fail (checked against the enemy if the ability is aimed at the enemy, else against the caster): no.

### 6.2 What a cast does (in this order)

1. Re-check `can_cast`.
2. Clear any channel or cast bar (only possible with `allow_clip`, which a step's clip policy passes, section 5.3; a clipped channel fires `on_channeling_ended` with `is_successful = false` on the event bus, before its channel-bound effects are cleaned up, so the channel's own effect 1 hears it).
3. Work out the activation: instant, cast bar (scaled cast time > 0), or channel.
4. **Pay the cost now** for instant abilities and channels. **Timed casts pay at the end of the cast bar** (section 6.5).
5. **Lock timers:** set the GCD (on-GCD abilities) and either start the cooldown or spend a charge. Off-GCD abilities leave the GCD untouched.
6. Dispatch **`on_ability_activate`** on the event bus (not for the engine-made Leave Cover, which also skips `on_ability_post_activate`; section 15).
7. Set the player's current target.
8. If the ability is **aggressive**: break stealth (a channel or cast bar only; see step 10). The press itself does not enter combat (section 15).
9. Start an **activation token** (section 11.5).
10. Route:
    - **Instant:** dispatch **`on_ability_post_activate`**, then execute every entry effect now **[data] [log]**. What the post-activate spends or grants is settled before the cast's hits are calculated and their damage triggers fire (damage triggers still fire per branch, section 10.5). Data that only works in this order: Energize grants Energize_3 (+50% Force crit damage on Shock, 1s) at Shock's post-activate while Shock's own hit removes Energize; War Machine marks Adrenaline Rush at its post-activate and Adrenaline Rush's entry effect reads the mark; Corrosive Return / Brutal Return refund the Tactical Advantage / Upper Hand the cast spends at post-activate when the hit lands with none left (user report: a Corrosive Assault at 1 stack ends at 1). Both consequences are confirmed in game **[log]**: buffs granted at an instant's post-activate apply to that cast (`Shock Trooper` +10% on the granting `Flaming Fist`, `Flame Dissipation` Eff 3 +10% on the granting `Searing Wave`, `Player 12` Pyrotech parse), and spending the last stack of `Tactical Advantage` strips its bonus before that cast's hit lands (2026-12-06 `Player 6` Lethality log: `Toxic Haze` at 1 TA deals `4,663` / `7,851*` on Hit 1, identical to its later no-TA ticks `4,663` / `7,851*`, vs `4,959` / `7,834*` = `1.0333x` with TA still up at 2 -> 1 TA).
    - **Cast reduced to 0s:** execute the entry effects now, then dispatch `on_ability_post_activate` (the cast-finish order; Convection's +10% on Lightning Bolt is removed at the bolt's post-activate).
    - **Channel:** start the channel (entry effects run immediately), then dispatch `on_ability_post_activate`.
    - **Timed cast:** set the cast bar and schedule the cast finish. `on_ability_post_activate` waits for the finish. The finish belongs to that one cast (its start time): the finish of a cancelled cast never completes a later cast of the same ability **[choice: one cast bar, one completion]**.
    - **Stealth on an instant or 0 s cast:** an aggressive one breaks stealth after its entry effects, so its branches see the stealth it was pressed from **[log]** (user, in game: Backstab opened from Stealth takes its stealth branch). Branches that test `tag.abl.buff.stealth` on the caster (PTS): Backstab and Back Blast (2.83 against 2.26), Lethal Strike and Point Blank Shot (1.574 / 1.22 against 1.31 / 1.02), the Lethal Haze tactical. A non-periodic hit that lands inside the cast still breaks stealth when it lands (section 10.4), and Backstab / Lethal Strike dispel Stealth in their own stealth branch before the hit.
11. Count the cast (for the casts column of the breakdown).

Cooldown and GCD lengths are snapshotted at cast time: Alacrity gained later does not shorten a running cooldown.

### 6.3 Aimed at the enemy vs aggressive

Two separate questions:
- **Aimed at the enemy** (`targets_enemy`): who the ability's conditions are checked on and who the entry effects receive as their target. From `target_rule` (section 3.5).
- **Aggressive** (`is_aggressive`): whether casting it breaks stealth. True if its rule is `attackable` **or** the tag/damage heuristic flags it (Holotraverse is aimed at the enemy but is neither, so it is not aggressive). A self-centered damaging AoE (rule `self`) is aimed at the caster but still aggressive.

### 6.4 GCD, cooldowns and charges

- **GCD** = `(base x (1 + %mods) + flat mods) / (1 + Alacrity + instant-reduction bonus)`, **rounded up to the next 0.1 s** (stat 66 for GCD mods, stat 274 for the instant-reduction bonus). `ablIgnoreAlacrity` skips the Alacrity division.
- **Cast turned instant.** When an effect cuts a cast ability's cast time to 0 (`act_type == "cast"`, raw `act_dur > 0`, `scaled_cast_time <= 0`, e.g. Convection on Lightning Bolt, Power Surge / Tracer Beacon on Tracer Missile, Lightning Storm on Chain Lightning / Halted Offensive), `Player.calculate_gcd` takes the **shorter of the ordinary GCD and the multiplicatively scaled cast term** **[log]** (2026-12-01, finalized 2026-12-03):
  1. **Ordinary GCD:** `G_ord = G_base / (1 + Alacrity + stat 274)` where `G_base = max(0, base_gcd x (1 + %stat66) + flat_stat66)`.
  2. **Cast-speed term:** `G_cast = data_cast_time / ((1 + Alacrity + stat 274) x (1 + stat 256))` (skipped if `ablIgnoreAlacrity`).
  3. **Final GCD:** `ceil(round(min(G_ord, G_cast) * 10, 6)) / 10` (rounding unchanged).
  - The raw `data_cast_time` ignores all cast-time modifiers (including Proficient Tracing's `-0.2 s` on stat 62). Channels turned instant do not take this path (`act_type != "cast"`).
  - **Measured live-log evidence (Level 80, 2026-12-01 to 2026-12-03):**

    | Character & Setup | Ability (`cast` / `G_base`) | Speed bonus (`256`/`274`) | `G_ord` | `G_cast` | Rule | Measured in log |
    |---|---|---:|---:|---:|---:|---|
    | `Mudk'ip` `0%` Alacrity | Convection `Lightning Bolt` (`1.5 / 1.5`) | `0.00` | `1.500` | `1.500` | **`1.5`** | `1.5 s` |
    | `Mudk'ip` `0%` Alacrity | Convection `Lightning Bolt` (`1.5 / 1.5`) | `+0.20` (Polarity) | `1.250` | `1.042` | **`1.1`** | `1.1 s` |
    | `Mudk'ip` `10.52%` (`3259`) | Convection `Lightning Bolt` (`1.5 / 1.5`) | `0.00` | `1.357` | `1.357` | **`1.4`** | `1.4 s` (14/16 runs ~`2.90 s` across 2 GCDs) |
    | `Mudk'ip` `10.52%` (`3259`) | Convection `Lightning Bolt` (`1.5 / 1.5`) | `+0.05` (5 Focal) | `1.299` | `1.237` | **`1.3`** | `1.3 s` (`Shock -> 2 Bolts -> FL = 3.89 s`) |
    | `Mudk'ip` `10.52%` (`3259`) | Convection `Lightning Bolt` (`1.5 / 1.5`) | `+0.20` (Polarity) | `1.149` | `0.958` | **`1.0`** | `1.0 s` (6 runs, `1.875-2.073 s` across 2 GCDs) |
    | `Mudk'ip` `10.52%` (`3259`) | Convection `Lightning Bolt` (`1.5 / 1.5`) | `+0.25` (Pol + 5 Focal) | `1.107` | `0.886` | **`0.9`** | `0.9 s` (`1.803 s` for 2 Bolts; Player 8 `0.871-0.900 s`) |
    | `Mudk'ip` `10.52%` (`3259`) | Lightning Storm `Chain Lightning` (`2.5 / 1.5`) | `+0.20` (Polarity) | `1.149` | `1.596` | **`1.2`** | `1.2 s` (`1.185 s` to Shock) |
    | `Player 8` (`~10.5%`) | Lightning Storm `Halted Offensive` (`3.0 / 1.5`) | `+0.25` (Pol + 5 Focal) | `1.107` | `1.771` | **`1.2`** | `1.2 s` (`1.16-1.19 s`) |
    | `Swampert` `9.32%` (`2811`) | Beacon `Tracer Missile` (`1.5 / 1.5`, no PT) | `+0.03` (HVGC only) | `1.336` | `1.297` | **`1.3`** | `1.3 s` (twice in `06_56` log; old additive gave `1.301 -> 1.4`) |
    | `Swampert` `9.32%` (`2811`) | Power Surge `Tracer Missile` (`1.5 / 1.5`, no PT) | `+0.13` (HVGC + Cel) | `1.226` | `1.085` | **`1.1`** | `1.1 s` (`RS -> Tracer -> RS = 2.39 s`) |
    | `Swampert` `9.32%` (`2811`) | Power Surge `Concussion Missile` (`2.0 / 1.5`) | `+0.13` (HVGC + Cel) | `1.226` | `1.447` | **`1.3`** | `1.3 s` (`RS -> Concussion -> RS = 2.59 s`) |
    | `Swampert` `9.32%` (`2811`) | Power Surge `Concussion Missile` (`2.0 / 1.5`) | `+0.23` (HVGC + Cel + Vents) | `1.134` | `1.229` | **`1.2`** | `1.2 s` (`Concussion -> RS = 1.17 s`) |
    | `Swampert` `9.32%` (`2811`) | Beacon `Tracer Missile` (`1.5 / 1.3`, with PT) | `+0.03` (HVGC only) | `1.157` | `1.297` | **`1.2`** | `1.2 s` (`06_56` log, `07:07`) |
    | `Swampert` `9.32%` (`2811`) | Beacon `Tracer Missile` (`1.5 / 1.3`, with PT) | `+0.13` (HVGC + Cel) | `1.063` | `1.085` | **`1.1`** | `1.1 s` (`2.208 s` across 2 Tracers) |
    | `Swampert` `5.08%` (`1401`) | Power Surge `Tracer Missile` (`1.5 / 1.5`, no PT) | `+0.23` (HVGC + Cel + Vents) | `1.171` | `0.952` | **`1.0`** | `1.0 s` (`RS -> Tracer -> Tracer = 2.21 s`) |
    | `Swampert` `5.08%` (`1401`) | Power Surge `Tracer Missile` (`1.5 / 1.3`, with PT) | `+0.23` (HVGC + Cel + Vents) | `1.015` | `0.952` | **`1.0`** | `1.0 s` (`RS -> Tracer -> Priming Shot = 2.21 s`) |

  - **Alternative rules tested and ruled out:**

    | Ruled-out candidate | Falsifying measurement(s) |
    |---|---|
    | Ordinary GCD only (`G_base / (1 + A + 274)`) | Fails every speed-buffed 1.5 s cast: `Mudk'ip` `10.52%` Pol (`1.2` vs `1.0`), `0%` Pol (`1.3` vs `1.1`), Pol+5F (`1.2` vs `0.9`), `Swampert` `+0.13` (`1.3` vs `1.1`). |
    | Alacrity `A` counted twice | Fails `Mudk'ip` `10.52%`, no bonus: predicts `1.3 s`, measured `1.4 s` across 16 runs. |
    | Always double-dip `G_base` (no `min` / no `data_cast_time`) | Fails every long cast (`Concussion Missile` `2.0 s`: `1.2`/`1.0` vs `1.3`/`1.2`; `Chain Lightning` `2.5 s`: `1.0` vs `1.2`; `Halted Offensive` `3.0 s`: `0.9` vs `1.2`) and `Proficient Tracing` at `9.32% + 0.13` (`1.0` vs `1.1`). |
    | Replace `G_base` with `data_cast_time` outright (no `min`) | Fails every long cast (`Concussion Missile` `1.5` vs `1.3`; `Chain Lightning` `1.6` vs `1.2`; `Halted Offensive` `1.8` vs `1.2`). |
    | Additive denominator `1 + A + 274 + 256` | Fails `Mudk'ip` `10.52%` Pol+5F (`0.935 -> 1.0` vs `0.9`, `1.803 s` for 2 Bolts) and `Swampert` `9.32% + 0.13` (`1.109 -> 1.2` vs `1.1`, `2.39 s` span). |
    | Multiplicative `(1 + A) x (1 + 274) x (1 + 256)` | Fails **ordinary** GCDs: at `10.52%` + `+0.25`, `(1.1052 x 1.25)` predicts `1.086 -> 1.1 s`, but `Mudk'ip` `Shock` (`1.192 s`) and `Player 8`'s Polarity instants (`1.20 s`) are `1.2 s`. |
    | `(1 + A) x (1 + 274 + 256)` | Fails `Mudk'ip` `10.52%` Pol+5F (`0.905 -> 1.0` vs `0.9`). |
    | `(1 - 256) / (1 + A + 274)` | Fails `Mudk'ip` `0%` Pol (`1.000 -> 1.0` vs `1.1`). |
    | `data_cast_time <= G_base` gate instead of `min` | Fails `Swampert` `5.08%` (`1401`) + Proficient Tracing + `+0.23`: predicts `1.1 s` (`2.3 s` span), measured `1.0 s` (`RS 0:48.01 -> Tracer 0:49.22 -> Priming Shot 0:50.22 = 2.21 s`). |

  - *Log-reading note:* In raw logs a cast turned instant is often stamped `0-0.2 s` after its GCD starts (and a hard-cast up to `0.1 s` early), so single gaps around it can shift by `0.1 s`; always verify using 2-3 GCD spans anchored on ordinary instants (`Shock`, `Rapid Shots`, `Priming Shot`).
- **Timed cast shorter than the ordinary GCD.** When a timed cast (`act_type == "cast"`, `scaled_cast_time > 0`) is shorter than `G_ord` (e.g. `Orbital Strike` with `Sector Ranger` or `Bombing Run` with `Spacer`: `2.0 s - 1.0 s = 1.0 s` base cast, `0.934 s` scaled at `~7.1%` Alacrity), `Player.calculate_gcd` takes `min(G_ord, scaled_cast_time)` before rounding up to `0.1 s` **[log]** (2026-12-05, `Player 9` Engineering parse: all 6/6 `Orbital Strike` casts activate the next ability in `0.998-1.008 s`, with 2-GCD spans `Plasma Probe -> Orbital Strike -> Fragmentation Grenade` of `2.467-2.506 s`, vs `2.80 s` at a `1.4 s` GCD; sub-`1.0 s` scaling such as `0.9 s` at `15.4%` Alacrity is **[choice]** matching the no-`1.0 s`-floor rule above, not directly observed on a timed cast).
- **GCD stall (lag model).** With `gcd_stall = p`, a fraction p of GCDs is 0.1 s longer **[choice]** (calibrated to about 30% of 1.4 s GCDs on PTS). Default 0: no random draw.
- **Cooldown** = `(base x (1 + %mods) + flat mods) / (1 + Alacrity + instant-reduction bonus)`, rounded up to 0.1 s (stat 64). `ablIgnoreAlacrity` skips the Alacrity division (Thermal Yield keeps its 60 s).
- **Charges.** Spending a charge while at full charges starts a recharge. The recharge length (stat 423 mods if an effect carries one for this ability, otherwise its stat 64 mods, never both from one effect **[data]**; divided by `1 + total Alacrity` (the Alacrity stat plus the unconditional stat 274 bonus; `ablIgnoreAlacrity` skips both), rounded up to 0.1 s) is snapshotted when it starts. When a recharge finishes and the ability is still not full, the next recharge starts. A granted charge does not restart a running recharge, unless the grant sets `reset_current_recharge`: then, if the ability is still not full after the grant, its recharge starts over from now and the pending restore is dropped **[log]** (user check in live 2026-12-09: Energizing Speed's Force Speed grant, 2 Volt Rush charges at 0, the third came back one full recharge after Force Speed). That grant is the only one in the data with the flag. The stat 274 bonus counts **[log]** (2026-12-02, Sorcerer at 2212 rating = 7.62% Alacrity under Polarity Shift, +0.20 on stat 274: Volt Rush, 10 s recharge, 3 charges, cast at 0.02, 1.30, 2.50, 8.22 and 16.11 s; two full recharges fit in 16.09 s, so one is at most 8.04 s. The stat alone gives 9.3 s, the total 7.9 s, with each later cast ~0.3 s after its charge came back). A recharge already running does not follow a later Alacrity change: its length is fixed when it starts **[log]** (tested in game by the user, 2026-12-03: Polarity Shift popped during a running Volt Rush recharge).
- **Max charges change** (talent or tactical swap): a rising max adds the difference to the current charges; a falling max caps the current charges at the new max and never hands back a spent charge **[log]** (confirmed in game 2026-12-06 for tactical swaps: spending 1 of 2 charges and swapping off a +1 charge tactical leaves `1/1`, spending 2 of 2 leaves `0/1`; swapping a skill-tree choice instead — e.g. 2-charge `Death Field` to a 1-charge choice — keeps 2 charges in game, not modeled because the sim only swaps tacticals).
- A charge ability has no entry in the cooldown map; cooldown rules read its recharge end time when it has 0 charges.

### 6.5 Cast bars

How we know these rules: `CAST-1` to `CAST-3` in [`findings.md`](findings.md).

**Length.** `(base x (1 + %mods) + flat mods) / (1 + Alacrity + cast-speed bonus)`, rounded to 4 decimals.
- Cast-time mods are stat 62 and the cast-speed bonus is stat 256. The instant-reduction bonus (274) does not apply.
- The bonus counts as extra Alacrity **[log]**, but that evidence is unclear and needs a retest (`CAST-3`).
- `ablIgnoreAlacrity` skips the division, bonus included.

**During the bar** the player can do nothing else.

**The bar ends** on the first 0.1 s step at or after its exact cast time, counted from its start **[log]** (`CAST-2`;
`events.py :: cast_finish_time`). Only the finish moves. The GCD still uses the exact cast time.

**When the bar finishes**, in this order (`events.py :: CastFinishEvent`):
1. The cost is worked out again, with the modifiers of that moment, and paid. If it can't be paid, the cast fails: no effects, no
   cooldown, no post-activate, and the next decision is scheduled.
2. The cooldown starts **[log]** (`CAST-1`; `abilities.py :: Ability.start_cooldown`). It comes before the effects, so an effect
   that changes cooldowns also changes this one **[choice: no log shows the order]**.
3. The entry effects run.
4. `on_ability_post_activate` fires.
5. The next decision is scheduled.

**A cancelled cast** (`ability_cancel`) does nothing at the end of the bar. Its GCD was spent at the press. Its cooldown is not
spent **[log]** (`CAST-1`).

**Not measured:**
- Abilities with charges spend the charge at the press **[choice]**.
- Channels start their cooldown at the press **[choice]**.
- A cast bar that cuts a channel short starts at the press here. In the logs it mostly starts inside the next step (`CHANNEL-4`;
  open in `TODO.md`).

### 6.6 Channels

How we know these rules: `STEP-1` and `CHANNEL-1` to `CHANNEL-8` in [`findings.md`](findings.md).

#### What a channel is

- **A channel is only a timer [data].** The ability gives the length (`ablChannelingTime`). The ticks belong to effects.
- **Length:** `(base x (1 + %mods) + flat mods) / (1 + Alacrity + channel-speed bonus)`, rounded to 4 decimals. Channel mods are stat
  63 and the channel-speed bonus is stat 257. The bonus counts as extra Alacrity **[log]**, as for cast bars and with the same doubt
  (`CHANNEL-8`).
- **At the start** the entry effects run at once. This is the first hit, usually the `on_apply` branch that the ticks repeat. If they
  cancel the channel, nothing more follows.
- **"During channel" effects** are passive (`effIsPassive`) and have no duration. They last exactly as long as the channel **[data]**:
  every channel effect without a duration is passive, and no passive one has a duration. Effects with their own duration, such as
  Force Lightning's Immobilized, keep their own clock.
- **No cost per tick.**

#### Ticks

- **Which effect ticks:** the passive channel effect with a tick interval (`events.py :: ChannelEffectTick`). The first tick comes one
  interval after the start. Ticks go on while the effect is on its holder and the channel is active.
- **Interval:** the effect's tick after stat 67 mods, divided by `1 + Alacrity + channel-speed bonus` (not divided if the ability
  ignores Alacrity). So a speed bonus shortens the ticks together with the channel **[log]** (`CHANNEL-8`). Lightning Barrage, for
  example, has -33% on both and gives 3 ticks in 2.01 s.
- **Fixed at the start:** length and interval are read when the cast starts, before the entry effects. Nothing the channel causes
  changes them **[log]** (`CHANNEL-8`).
- **What a tick does:** it runs only that effect's `on_tick` branches, with the tick number. A branch with `tick_number` n runs only on
  tick n, and 0 means every tick.
- **Who it hits:** the channel's target. Ground channels keep the effect on the caster but hit the enemy.
- **Channel ticks are not periodic damage** (no `is_periodic`).
- **Channels without a ticking effect** (Force Choke, Force Stasis) have no channel ticks. Their DoTs tick as DoTs.

#### Step timing

Run config `enable_frame_timing`, on by default (`events.py :: frame_ceil, channel_frame_time`).

- **Ticks:** tick k lands at `start + ceil(k x interval / 0.1) x 0.1` **[log]** (`CHANNEL-1`).
- **End:** the channel ends at `start + ceil(length / 0.1) x 0.1` **[log]** (`CHANNEL-2`), so a tick that counts never lands after the
  end.
- **Only the moment moves.** Length, interval and number of ticks come from the same formulas. A tick counts when its *exact* time
  fits in the *exact* length.
- **Steps count from the channel's own start [choice]:** the logs don't show when the server's steps fall (`STEP-1`).
- **Rounding margin:** the length is rounded and the tick time is not, so the last tick can come out up to 0.00005 s after the end. A
  tick within 0.0001 s of the end still counts and runs first.
- **Proc rate limits stay on exact time** (section 11.2, step 8). A 0.9 s gap therefore fails a 0.93 s limit, and Blazing Bolts
  triggers Burning on about 3 of 4 ticks, as in the Arsenal logs.
- **Not covered here:** DoT and buff ticks and effects ending (section 7.5), and cast bars (section 6.5). Presses and cooldowns stay
  on exact times.
- **With step timing off,** the last tick can run up to 0.00005 s *before* its exact time. That is enough to fail a rate limit equal to
  the tick, and costs the Arsenal run config about 12 Burning procs per fight.

#### Cutting a channel short

- **A tick due at that same moment** (within 0.0001 s) lands first, then the channel ends. All later ticks are lost **[log]**
  (`CHANNEL-7`; `abilities.py :: finish_channel`).
- **Early end [log]** (`CHANNEL-3`): a press from one step (`EARLY_END_FRAMES`) before the step of the last tick ends the channel
  and fires that tick at once. This holds for a cast that cuts the channel (`Ability.cast`) and for a replayed cancel. An interrupt
  or `ability_cancel` does not do it. An earlier press loses the tick.
- **It counts as completed [choice]** (`CHANNEL-6`): `on_channeling_ended` fires with `is_successful = true`, so branches that need a
  full channel run. On PTS these are Maddening Torrent's Deathmark hit, the Force from Force Torrent and Force Channel, the next-hit
  buff from Lightning Torrent and Kinetic Channel, and Psychokinetic Channel's end hit. An earlier press, a cancel that is not a
  press, and an interrupt stay unsuccessful.
- **The press is checked again after that last tick [choice]:** the tick can spend resource the press needed (Depredating Volts, 10
  Force). If the press can no longer be cast, the channel stays ended and the rotation decides again at once. A priority block tries
  its next option, an optional step moves on, and a fixed step retries 0.1 s later.
- **Timers after an early end** (`CHANNEL-4`):
  - *GCD of an instant* **[log]**: counts from the press or the last tick's exact due time, whichever is later. It ends on the first
    step of that channel at or after that time plus the unrounded GCD (`events.py :: channel_exact_end`; `abilities.py ::
    early_end_gcd_start`; `Player.calculate_gcd(unrounded=True)`).
  - *GCD of a cast bar* **[log]**, *cooldowns and recharges* **[choice: no evidence]**: count from the step the channel would have
    ended on (`events.py :: channel_normal_end`; `abilities.py :: early_end_clock_start`).
  - The pressed ability's own cast bar or channel starts at the press.

#### What the rotation does with it

- **Early end:** from that moment on, a step with an on-GCD ability may cut the channel without a `clip` policy
  (`rotation.py :: early_end_open`). The rotation wakes exactly then (`Rotation.next_clip_wake`), so it presses at the earliest moment
  that keeps the tick. It does this every time it can.
- **Off-GCD abilities** never end a channel early **[choice: no log shows one doing it]**.
- **Recasting the same channel [log]** (`CHANNEL-5`; `rotation.py :: recast_waits_for_end`) waits for the full length. A priority block
  holds the press for it instead of giving it to a lower option. A step's own clip policy still cuts the channel, and inside the
  early-end window it still fires the last tick **[choice]**.
- **An optional step** treats the player as ready at the early-end moment (`early_end_reached`). It casts if it can and is skipped if
  its rules fail or its ability could not be cast anyway. It waits for the channel's end only when its off-GCD ability could be cast
  then **[choice: before, it held up the rotation even when it was going to be skipped]**.
- **Switch:** run config `enable_channel_early_end` (on by default). Off means every channel runs its full length.

#### Every ending

All endings go through `abilities.py :: finish_channel`: time up, cut by a cast, `ability_cancel`, or interrupt.
1. `on_channeling_ended` fires on the event bus, with `is_successful = true` when the time ran out or after an early end. The channel's
   own effect is still on and listening, so its channel-end branches run once.
2. The channel's passive effects are removed, and their `on_pre_remove` runs once.
3. The next decision is scheduled, but only when the time ran out or a tick cancelled the channel.

#### A channel-time cap of 0 means no channel

Force Grip (Force Choke) and Stasis Mastery (Force Stasis) have a channel-time talent entry of type `modStatType_LimitMax` without a
value. We read it as a cap of 0. These are the only `LimitMax` entries in the game data, and the same talents turn off the ability's
"during channel" effect 1 and turn on effect 2, a 4 s DoT that ticks every 2 s **[data]**. `Ability.cast` then casts the ability as an
instant: post-activate, then entry effects, with no channel and no `on_channeling_ended`. A cap above 0 is not modelled (`[WARN]`;
there is none in the data).

---

### 6.7 Unlock delay

An on-GCD ability that something has just unlocked can often be cast only `unlock_delay` (0.2 s) later **[log]**
(`src/swtorsim/unlocks.py`; run config `unlock_delay`, 0 = off). How we know: `UNLOCK-1` and `UNLOCK-2` in
[`findings.md`](findings.md), and the full story in `docs/unlock_delay_case.md`.

| What unlocked it | Wait |
|---|---|
| A buff it needed | Always, from the moment the buff is gained, also during the GCD or as a cast bar ends |
| Its cooldown was reset or cut to zero | Only if that comes after the GCD and any cast bar have ended (`gcd_ends_at`, `cast_finished_at`). Never past the moment the cooldown would have ended by itself |
| Its cooldown ran out by itself | None |

- **A buff that unlocks nothing** starts no wait: another condition already allowed the ability, or the buff replaces one with the same
  tag.
- **A channel holds no press,** so a reset on its last tick is late.
- **Rotations [choice]:** a fixed step waits, a priority block takes its next option, and an optional step waits instead of being
  skipped.
- **Not covered [choice]:** off-GCD abilities, resource gains, charges, and health thresholds.
- **How the engine does it:** `abilities.py :: handle_cooldown_modification` calls `note_cooldown_reset`. `entities.py ::
  Entity.apply_effect` asks before and after a gained buff which abilities its absence blocked. Both write the time the ability becomes
  castable into `player.unlock_waits`, and `Ability.can_cast` refuses the ability until then.

## 7. Effects: application, refresh, ticks, expiry

### 7.1 Executing an effect (in this order)

1. **Target.** Start from the target the caller passed (the enemy or the caster, section 6.3). The effect's own target overrides replace it (section 8.3). If the effect has no overrides but has a branch triggered by `on_damage_dealt` or `on_ability_activate`, or a retaliation branch (`on_damage_taken` answering `trigger_caster`, e.g. Cloak of Pain, Rebuke), the effect goes on the caster.
2. **Effect conditions.** If they fail, the effect does nothing. **Passed-on tags are still heard:** when a reactive-bus proc called the effect (section 7.2 step 9) and the target is not immune to it, `on_effect_received` is dispatched with the calling proc's tags only, never the failed effect's own (`abilities.py :: Effect._announce_passed_on_tags`) **[log]**: a hit that broke Mind Trap restarted Gyroscopic Alignment Jets' 15 s in 2 of 2 cases (duel, 2027-01-02), though the Sapped Mind it calls has no matching tag and needs Insulation, which no class gets; Mind Trap running out (1 of 1) and hits around Electrocute (1 test) did not restart it. That the failed call is the cause is inferred; both breaks were also the hit that started combat from Stealth. Only Mind Trap and Mind Maze can reach this in the live data.
3. **Immunity.** If the target is immune to any of the effect's tags, nothing happens.
4. **Pre-combat.** While pre-combat runs, an effect or branch aimed through an `aoe_sphere` or `aoe_cone` target override finds no target and does nothing (`abilities.py :: _resolve_target_overrides`). Everything else is applied as in the fight (section 16).
5. **Persistent effect:** apply or refresh it on the target (section 7.2), then run its `on_refresh` branches (if it was already active) or `on_apply` branches (if new). If a refresh raised its stacks, run its `on_stack_charge_increased` branches. Then arm its `on_timer_expired` branches on the instance this application made; they run when that instance runs out (section 7.7).
6. **Instant effect:** dispatch **`on_effect_applied`** and **`on_effect_received`** on the bus (target = the effect's target, tags = the effect's tags plus any single-hop `called_effect_tags` from a reactive-bus proc `call_effect` — see section 7.2 step 9, `include_effect_refreshes` false), then run its `on_apply` (and untriggered) branches now, then schedule its `on_timer_expired` branches `delay` seconds ahead (section 7.7) **[data]**. Tactical Advantage and Upper Hand gain a stack only on receiving a `ta_granter` / `uh_granter` effect, and every such effect is instant (Corrosive Return, Fatality, Lethal Strike, Backstab, Holotraverse, Tactical Stims, Brutal Return, ...); without the dispatch none of those grants lands.

### 7.2 Applying a persistent effect

1. **Duration** = base duration after stat 65 mods, then divided by Alacrity unless the effect's own `effIgnoreAlacrity` says to ignore it. The owning ability's `ablIgnoreAlacrity` does not change the duration; it fixes only the tick interval (step 3) **[log]** (Supercharged Burn: effect flag false, Supercharged Gas / Cell flagged; in 2 Innovative Ordnance and 1 Assault Specialist live parse it ticks a flat 1.00 s, deals 8 hits per 8 s Burn at ~7% Alacrity and 7 hits when applied under Improved Vents / Cell Capacitor (+10% total Alacrity), while Plasma Probe, same effect flag and `set_tick_rate` initializer but an unflagged ability, ticks ~0.93 s). Only the 4 Supercharged Burn effects (live and PTS) have the two flags disagree. The ticks follow (step 3). Which Alacrity: the **Alacrity stat only** while the character loads, **total Alacrity** (stat + instant-reduction bonus) for anything applied later **[log]** (Radiation Burns tick spacing and the Vent Heat effect in a Mercenary parse; load-time rule tested in game).
2. **Key.** The effect is stored under `"<ability fqn>:<effect number>"`. Same-named effects from different abilities coexist. Lookups by display name still work (first active match).
   - **Refresh or second copy** (`effects.py :: runs_side_by_side`). The game's stack limit (`effStackLimit`, parsed as `nr_occurances`) says how many instances may exist. Limit 1: applying it again refreshes it (step 6). **No limit on an effect with a duration: each application is its own instance**, stored as `<id>#2`, `#3`, ..., with its own timer, `on_apply`, `on_pre_remove` and triggers **[log]**: a second Dual Saber Throw inside the 1.5 s helper of the first hit 14 of 14 times; Hyper (ended by Fang of Mortis' helper) ends 0.4-0.7 s after the *first* hit in 54 of 57 cases; two Dark Echoes landed at once 243 times and two Resonant Pulses 58 times; with two Heat Blasts running, Flame Burst gives 2 Contracted Defense 17 of 17 times. Reading "missing" as "no limit" is inferred from these, the data does not say it. 218 live timed effects have no limit, 2,034 have limit 1.
   - **Exception:** an effect without a duration, or whose running instance never ends, refreshes also without a limit **[log]** (Thundering Blast_7's extra hit stays near 25% however often it is cast).
   - Limit 2 (4 effects, the sleeps of Mind Trap and Mind Maze) is still treated as a refresh: the dummy is immune to them.
   - Rotation rules find a copy by name, FQN or canonical id; the uptime report shows all copies as one row that ends with the last copy.
3. **Ticks** (effect with both a duration and a tick interval): base tick after stat 67 mods; tick count = `max(1, round(base duration / base tick))`; scaled tick = scaled duration / tick count. The last tick lands exactly at the end of the duration. **Fixed ticks [log]:** when the effect scales with Alacrity but its ability has `ablIgnoreAlacrity`, the tick stays at its base interval; tick count = whole ticks that fit in the scaled duration (a tick exactly at the end counts), and the effect ends on its own timer after the last of them, with no extra tick. A refresh restarts the tick clock, sets the end to now + the new scaled duration and recounts the ticks. The log shows the removal at the next whole tick, without damage; the sim ends the effect at the scaled end **[choice: same damage, and no data checks whether the Burn is up in between]**.
   - **A passive effect with a duration ends like any other** **[log]**. Passive only means permanent when there is no duration. Two live effects have both, Contracted Defense_3 and Frontline Soldier_3 (12 s): in logs Flame Burst / Flame Sweep give a stack in 98% of presses up to 10 s after the last Heat Blast and in 0 of 215 later than 13 s.
4. **Passive ticking effects** (effects of passive abilities with a tick interval and no duration, e.g. Terminal Velocity): tick forever at an interval fixed when applied **[log]** (Terminal Velocity sits on a fixed 1.4345 s grid in a Mercenary parse).
5. **By-tag replacement.** If the incoming effect is `is_by_tag` with `relevant_tags` and no instance of it is active, an active effect that shares one of those tags is replaced when it lives in the same GOM `effSlotType` (`conSlotEffectPositive`, `conSlotEffectNegative`, `conSlotEffectOther`) — or is one of the dummy's permanent debuffs (never a `target_states` placeholder, section 1) — falling back to `existing.is_by_tag` when `slot_type` is absent on un-reextracted data **[log] [data]**. With `nr_occurances = 1` the old one is dropped (its triggers unsubscribed; its `on_pre_remove` does **not** run), and **the new one counts on from its stacks**: old stacks + 1, up to its own maximum, if both can hold several and the new one starts below its maximum (one that starts full, like Stealth's Dark Protection, is simply full) **[log]**. Examples: Voltage of Lacerate and of Voltaic Slash, Dark Protection of Stealth and of Harnessed Darkness. The log line of the new effect always says "1 charges", which is misleading: if it were 1, the next application would log "2 charges". It does so in 0 of 400 Voltage switches (417 of 504 after a fresh Voltaic Slash one) and in 0 of 1,119 switches from Stealth's Dark Protection (14,099 of 15,102 after a fresh one). Damage agrees: with the Reaping Strike tactical one player's crits do 0.79 with 1 Voltage, 1.00 with 2 and 0.97 after a switch from 1. The duration is the new effect's own, and its `on_apply` runs, not `on_stack_charge_increased` **[choice: the log writes an apply line; no current effect can tell]**. A dummy debuff that is replaced passes on its permanence. This stops Sundered from stacking with another -20% armor debuff, lets Virulence / Dirty Fighting full DoTs (`conSlotEffectNegative`) replace their 5 s linger DoTs (`conSlotEffectNegative`, confirmed in a Virulence parse), and keeps `Demolish` / `Crushing Darkness` (`conSlotEffectNegative`) from replacing 6-charge hidden trackers (`conSlotEffectOther`).
6. **Refresh** (the effect is already active under its key). A new instance replaces the old one:
   - **Stacks:** if the effect can stack (`max > 1` and `initial < max`) it gains **one** stack, capped at max. Otherwise (single stack, or a countdown pool with `initial = max`) it resets to `max(old stacks, initial)`, which for a countdown pool is its initial count.
   - **End time** = the later of the old end time and the new one; a refresh never shortens an effect. A permanent effect stays permanent.
   - **Immunities** the first application granted are kept (a refresh does not re-run `on_apply`).
   - **Trigger subscriptions & `applied_activation` are kept:** refreshing an already-active instance of the same effect keeps its existing trigger subscriptions in place (preserving original application order and running proc ICDs) and keeps its original `applied_activation` **[log]** (confirmed in game 2026-12-04: Pyrotech `Superheated Flamethrower` applied before `Flame Dissipation` at 4 stacks refreshes `Flame Dissipation` 4 -> 5 on `Searing Wave` and immediately consumes it, whereas clicking off `Superheated Flamethrower` so `Flame Dissipation` is older consumes 5 -> 0 and re-applies at 1 stack, matching Player 12's parse). A new application after the effect ended subscribes fresh listeners at the back with fresh ICDs and the current activation.
   - **Tick rate is kept:** a ticking effect keeps the tick interval its first application got; the new application's Alacrity is ignored. The tick count comes from the new application, and the end time is tick count x that interval from the refresh **[log]** (Affliction applied under Polarity Shift kept ~2.34 s ticks, and 6-tick durations of ~14.1 s, through five refreshes made after Polarity Shift ended, in a Lightning Sorcerer parse). A new application after the effect ended scales with the current Alacrity.
   - The tick phase restarts: the next tick comes one full tick interval after the refresh.
7. **Stat modifiers are read now** from the effect's branches (section 7.3).
8. **Subscribe triggers.** On a fresh application (or replacement of a different effect), every branch trigger that is not a lifecycle trigger is registered on the event bus at the back of its event list, owned by this effect instance; a same-effect refresh leaves its existing subscriptions in place.
9. Dispatch **`on_effect_applied`** and **`on_effect_received`** (on every application and refresh; `include_effect_refreshes` is true only when the same effect of the same ability was refreshed). When the effect was invoked via `call_effect` directly from a reactive event-bus proc (`TriggerManager.dispatch`), the proccing effect's own tags (`sub["effect_tags"]`, never the accumulated incoming `context["effect_tags"]`) are unioned into the dispatched `tags` / `effect_tags` for that one hop only (leaving `ActiveEffect.tags` and lifecycle triggers `on_apply`, `on_refresh`, `on_pre_remove`, `on_tick`, `on_stack_charge_*`, `on_timer_expired`, `on_travel_complete` untouched) **[log] [choice]** (`[log]` confirmed in game 2026-12-04 on `on_ability_post_activate` by two independent tests: Pyrotech `Superheated Flamethrower` Eff 2 -> untagged Eff 5 triggers `Flame Dissipation` on `Searing Wave`, and Medicine Operative `Tactical Advantage` Eff 2 -> tagged `Tactical Medicine` Eff 3 re-procs `Tactician`'s `Critical Tactics` on `Surgical Probe` while `Tactical Superiority` does not (**known wrong in part:** logs show this only for an Advantage gained once and never changed since, see `TODO.md`, "Critical Tactics from Surgical Probe"); `[choice]` scoped to all reactive bus procs rather than `on_ability_post_activate` alone to follow the engine's bus-vs-lifecycle split — across all Live/PTS files, the only non-`on_ability_post_activate` bus callers are 5 PvP/AoE `on_damage_taken` debuffs (`Mind Trap`, `Mind Maze`, `Whirlwind`, `Force Lift`, `Force Slow`), unreachable on CC-immune PvE dummies, while lifecycle exclusions prevent multi-effect `on_apply` decompositions such as `Creeping Terror`, `Cover Pulse`, `Take Cover`, and 2-hop on-hit relics from double-firing).
10. Schedule the first tick (ticking effects) or the expiry (timed effects without ticks).
11. Recalculate the owner's stats if the effect carries modifiers.

### 7.3 Stat modifiers are a snapshot

The modifiers an effect gives are collected **once, when it is applied or refreshed**: the engine walks the effect's branches in index order, skips branches whose conditions fail at that moment or whose `run_if_none_ran` gate is closed, and turns every `modify_stat`, `modify_meta_stat` and `apply_conditional_(meta_)stat_mod` action into a modifier **[choice]** (reason not recorded; it changes nothing with the current data: every condition on such a branch (101 live, 111 PTS, checked 2026-12-03) tests a talent (`has_ability`), the discipline, the caster as target, or a permanent passive from a tactical, legendary or talent (`has_effect`), none of which can change while the buff is up). Branch triggers are not looked at for this, except the stack ones below. A condition that changes while the buff is up does not change its modifiers until the next refresh. A `modify_meta_stat` that names no ability or tag (no `tags`, empty `strings.tag`) gives no modifier: meta stats are per ability, every other one in the data names its abilities or tags (1,341 live and PTS), and the two without (Critical Stims, Critical Feeling: +15% armor penetration) show no armor pen in a live log (Collateral Strike 4,151 with and without the buff, same buffs otherwise) **[log]** (`effects.py :: _is_unscoped_meta_stat`).

**Stat changes that depend on the stack count** are the exception: they follow the effect's current stacks **[data]**. When a stat-changing branch is triggered only by `on_stack_charge_increased`, or its conditions test `if_stack_charge`, the branches are evaluated once per stack level (1 to max) and each modifier holds only at the levels where its branch passes:
- a branch triggered only by `on_stack_charge_increased` with count N holds **from N stacks** (no count: from one stack above the initial count), the same "at least N" rule that runs these branches;
- `if_stack_charge N` holds at **exactly N** stacks (the condition's own rule);
- other conditions (a talent, ...) are evaluated as for any branch. Levels above the evaluated max use the max level.

At each level the overwrite rule below applies to the changes that hold there. In the data (live and PTS): Tactical Probe (-0.25 s on apply, set to -0.5 s from 2 stacks, plus -100% from 3: Kolto Injection / Underworld Medicine are instant only at 3 stacks), and Energy Lode (Energy Burst / Cell Burst +105% / +210% / +315% at 2 / 3 / 4), Breaching Shadows and Static Charge (+100% / +200% at 2 / 3). Before, all three Tactical Probe changes held from stack 1 and the others never held.

- **Within one effect, a later change to the same stat overwrites the earlier one; they do not add** **[user] [log]**. Two changes collide when they match on stat, flat vs percent, target abilities/tags, conditional tag, actor, owner rule, and mod type (`effects.py :: _modifier_slot`). When both hold on the same effect, the later one (by branch index, then action order) replaces the earlier one. Changes that differ on any of those fields (e.g. flat vs percent, or different target abilities), and changes from different effects, still add. Examples: Tactical Probe -0.25 s, then -0.5 s at 2 stacks (not -0.75 s); Thermal Yield and its Combustion Chamber branch both give +2% per stack, so 2% x stacks, not 4%; Systems Upgrade + Efficient Systems gives +10% probe damage, the same as Systems Upgrade alone (confirmed in game 2026-12-05); `force_valor_passive`'s 4 identical +5% Mastery actions in one branch give +5% (not +20%).
- `is_percent` modifiers hold decimal fractions (0.05 = 5%). There is no magnitude guessing (`AGENTS.md` rule 2).
- An effect that `scales_with_stack_charge` multiplies all its modifier values by its current stacks.
- A modifier with targets (ability FQNs or tags) applies only to matching abilities; one without targets applies to everything.
- Conditional modifiers (`apply_conditional_stat_mod`) also need their conditional tag on an active effect: on the target (actor 3), on the caster (actor 1), or on either (unspecified), optionally only effects applied by this caster.

### 7.4 Stacks

- `modify_stack_charge` adds or removes stacks, clamped to `[0, max]`. Gaining stacks runs the effect's `on_stack_charge_increased` branches. Losing stacks runs its `on_stack_charge_decreased` branches (with the trigger's own `proc_chance_percent`, e.g. Deathmark's 50% refund). Neither is dispatched on the bus: stack triggers are lifecycle triggers, and in the game data every one is about the effect it sits on. A stack-loss branch that refunds the last stack keeps the effect alive.
- `set_effect_stack_charge` sets an exact count (clamped to max) without firing stack events.
- Either one recalculates the owner's stats when the effect's stat changes depend on its stacks (stack scaling or the stack levels of section 7.3).
- An effect at 0 stacks is removed (its `on_pre_remove` runs once).
- Stack-charge conditions count by tag: `has_effect` with `count = n` adds up the stacks of **every** matching effect, so three different DoTs sharing a tag count as 3 **[log]** (Leeching Strike restores 12 Force on 31 of 31 casts).

### 7.5 DoT and buff ticks

- The first tick lands one tick interval after the application; there is no tick at application.
- Each tick runs the effect's `on_tick` branches (tick number rules as for channels), with `is_periodic` set and the owner effect's stacks as multiplier when it scales with stacks. Effect conditions are not re-checked at tick time.
- **Weapon hits on ticks are direct hits** unless the effect is tagged as periodic damage (`abilities.py :: handle_damage_action`). Ravage, Mad Dash, Blade Barrage and Blade Blitz deal their hits this way, so they fire melee hit triggers, break stealth and count for entering combat **[data] [log]** (Ravage uses one Deadly Saber charge).
- After the last tick the effect expires through that tick (section 7.6).
- If the end time was pushed out after the ticks ran out, ticking continues for the remaining time.
- **`reset_timer`** restores full duration and full ticks and **restarts the tick phase**: the next tick comes one full interval after the reset, and the pending tick is discarded **[log]** (Corrosive Dart ticks in a Marksmanship parse are always one interval after the reset). A ticking effect keeps its final tick (it expires through the tick, not a separate expiry event). A reset is a refresh: it then runs the effect's `on_refresh` branches, as a reapply does (section 7.1, step 5) **[log]** (in a Vengeance parse, every Hemophilic Slash Ravage gives Bleeding (Shatter), whose tick branch also triggers `on_refresh`, 2 instant ticks, and Eviscerate / Draining Scream, whose tick branches do not, 1).
- **`modify_active_duration`** moves the end time of matching effects (by tag, or the owning effect) by the given seconds; it never moves it into the past. It does not change the tick count.
- **Step timing** (run config `enable_frame_timing`, on by default; `events.py :: frame_time, frame_effect_end`) **[log]**. Tick k lands at `application + ceil(k x interval / 0.1) x 0.1`, and an effect without ticks ends at `application + ceil(duration / 0.1) x 0.1`, so rounding never adds up. A refresh or `reset_timer` restarts the count. The tick count, interval and exact end (`ActiveEffect.due_at`) are unchanged; `expires_at` is the step. `on_timer_expired` branches follow. Steps count from each application because the server's phase is unknown. Trigger rate limits and cooldowns stay on exact time.
  - *No effect is exempt.* Damage lines are not always written when the server resolves the hit: a swing with its own animation is logged at impact. In 149 raw logs the timer hits of Thrash, Double Strike and Voltaic Slash are on the 0.1 s beat (88-94% within 0.02 s), while the first hits of Thrash and Voltaic Slash, which have no timer, are not (40-57%). Blade Rush's main hit has no timer either and is logged about 0.72 s after the press (0.56 s in Zen). So an off-beat damage line does not show an off-step timer (Ataru Form, section 7.7).
  - *Why it matters:* it decides near-simultaneous events. At 12.8% Alacrity Toxic Haze's 2.66 s tick lands at 2.7 s, Corrosive Dart_3 (0.1 s) ends at 2.8 s, the step of the second GCD, and the Dart consumed by Poison Overload comes back. With exact times Dart_3 ended at 2.76 s, before Toxic Blast, and the re-apply was lost.
  - *Observations:* Vengeance parse (~7.2% Alacrity): Eviscerate / Draining Scream bleeds (1.0 s base) tick 0.90 s or 1.00 s apart, averaging 0.937 / 0.930 s (scaled 0.933 s). Engineering parse (~7.1%): Interrogation Probe (2.0 s) ticks 1.8 s or 1.9 s apart, averaging 1.866 s (scaled 1.867 s). Ravage's 0.1 s ticks (hits on ticks 1, 3 and 7) land at 0.1 / 0.3 / 0.7 s at 7-15% Alacrity in 5 parses (52 casts), where the scaled ticks are due at about 0.09 / 0.27 / 0.61-0.65 s. Volt Rush's 0.5 s timer lands at 0.50 s at about 7% Alacrity and 0.40 s at 25% or more. Force Lash / Force Flagellation (1.0 s) land at about 0.90 s at ~15.4% (scaled 0.867 s). In one parse, activations, DoT ticks and Ravage hits all fall on one shared 0.1 s grid. Massacre's hits and the Ataru Form swing do not, because their log lines wait for the animation (above, and section 7.7).
  - *Limits:* the logs show up to ~0.07 s of jitter, which is not modeled. Fixed whole-second effects may end one step later (`TODO.md`): in 107 raw logs the 6 s relic procs last 6.1 s in 49% of about 23,900 cases, most effects started by a press one step longer in 70-88%.

### 7.6 Expiry and removal

Every way an effect can end runs its **`on_pre_remove` branches exactly once** per instance, then removes it:

| Path | `on_pre_remove` | Evidence |
|---|---|---|
| Natural expiry (`EffectExpire`) | yes | |
| Last DoT tick | yes | Ferocity_2 consumes its stack this way **[data]** |
| `remove_effect`, `dispel`, `buff_remove` | yes | **[log]** confirmed in game for `remove_effect` / stack depletion (Thermal Detonator explosion, Shoulder Cannon 90 s cooldown); `dispel` rests on the data |
| Stacks reach 0 | yes | same |
| Channel end (the channel's passive effects, any ending) | yes | |
| Stealth broken | yes | (Stealth's 6 s cooldown lives there **[data]**) |
| By-tag replacement | **no** | |
| Refresh | **no** (the effect continues) | |
| Tactical swap | **no** | |

Removing an effect unsubscribes its triggers and recalculates stats.

An `EffectExpire` that belongs to an older instance (the effect was refreshed or removed since) does nothing. A stale `DotTick` (older instance, or older tick phase) does nothing.

### 7.7 Delayed branches (`on_timer_expired`)

A branch triggered by `on_timer_expired` runs when the effect's own timer runs out **[log]**. In the data every such trigger sits on a timed effect, and its `delay` equals the effect's duration (50 on PTS, 46 on live).

- **When:** at the instance's natural end, in its `EffectExpire` or its last `DotTick`, before `on_pre_remove` **[choice: the data gives no order; only Double Strike_1 and Thrash_1 have both]**. The duration is already scaled by Alacrity unless the effect ignores it (section 7.2), so the branch follows the scaled end: in a Carnage parse the Ataru Form swing lands 0.52 s after Massacre at about 14.5% Alacrity and 0.42 s inside Berserk (0.6 s base). Force Lash and Force Flagellation (1.0 s) land at about 0.90 s in Rage and Fury parses, against 0.867 s scaled. That is the 0.1 s step (section 7.5): the engine lands them at 0.9 s. The Ataru swing follows the same rule; its log line cannot test it. Press to swing is about 1.0-1.4 s in 12 Carnage / Combat player logs, with several values at one Alacrity, so most of it is animation; the 0.52 s / 0.42 s above look like Massacre's damage line to the swing's (0.54-0.58 s / about 0.44 s in those logs), not the timer. Open: in a Combat log at about 7.9% Alacrity the swing comes 1.402 s after the press and 1.096 s in Zen; if the animation scales with Alacrity like Blade Rush's hit, a rounded-up timer predicts 1.127 s and an exact one 1.097 s.
- **Once per instance:** it runs with the caster, ability and context of the application that made the instance. A refresh replaces the instance, so several applications inside one window give one run, at the end of the last one **[log]** (Ataru Form_2 is called by Massacre on every cast and by the 20% melee proc; the parse has exactly one swing after each of its 75 Massacres, never two). The single-run rule rests on the Ataru parse alone; the other 47 effects follow it from the data.
- **Not on early removal:** an instance removed before its end (`remove_effect`, `dispel`, by-tag replacement) runs nothing **[data]**.
- Skipped if the caster or the owner is dead. An instance applied during pre-combat stays pre-combat when its branch runs (section 16).
- An instant effect has no timer of its own: its `on_timer_expired` branches run `delay` seconds after it executes (`DelayedBranchEvent`). No effect in the current data has this shape.

---

## 8. Branches: how they are selected and run

### 8.1 Which branches run

When an effect runs the branches of a lifecycle trigger (`on_apply`, `on_refresh`, `on_tick`, `on_stack_charge_*`, `on_pre_remove`, `on_travel_complete`), it walks its branches **in index order**. Damage, heals and called effects started there carry the tags of **this effect and its ability only**, never those of the effect that started it or of the hit that set off the proc **[log]**: the Torrent finisher never adds a Dark Echo (0 of 749 moments with one real hit), Retractable Blade's extra hit does not grow with Energized Vambrace (+2%, not +15 to 20%), Corrosive Grenade's extra hit is 0.2457 of a tick (0.2455 with own tags, 0.2500 with passed-on ones, 611 pairs), Shatter's bleed on a recast ignores Major Fracture's +50% on the direct hit (1,433 recasts), Shocked equals a normal tick (15,126 pairs). The one-step *announcement* of section 7.2 step 9 is separate. For each branch:

1. **Trigger match.** The branch must list that trigger. Extra filters per trigger:
   - `on_tick`: `tick_number` must be 0 or the current tick.
   - `on_stack_charge_increased/decreased`: a `count` requirement needs at least that many current stacks.
   - `on_channeling_ended`: `is_successful` must match.
   - `on_stack_charge_decreased`: the trigger's `proc_chance_percent` is rolled.
2. **Else gate.** If any branch named in `run_if_none_ran` has already run in this pass, skip.
3. **Run the branch** (section 8.2). A branch counts as "ran" if its conditions passed and its proc roll succeeded, even if its attack missed.

### 8.2 Running one branch (in this order)

1. **Target overrides** pick the branch target (section 8.3).
2. **Branch conditions**, checked against the branch target. Fail: the branch did not run.
3. **Proc chance** (only for stack-loss triggers here; event-bus procs roll in the dispatcher). Rolled only after the conditions pass, so a failed branch draws nothing from the random stream.
4. **Hit group.** If the branch holds a damage action that is not its last action (2 or more damage actions, or a damage action followed by other actions), a hit group opens (section 10.5).
5. **Actions run top to bottom.** For each action:
   - **Result gates.** An action with `results` or `combat_math_only` looks at the damage actions **earlier in the same branch**:
     - only failure results (`Miss`, `Immune`, `Resisted`): runs if the attack failed;
     - `Crit` only: runs if the attack crit (a delayed hit's crit is unknown; it then counts as "hit");
     - anything else: runs if the attack hit;
     - `match_all` means all earlier attacks must qualify, otherwise any one.
     If there was no earlier damage action in the branch, the gate is ignored and the action runs **[choice]** (reason not recorded).
   - **Action conditions and `chance`.** An action whose own conditions fail, or whose `chance` roll fails, **stops the rest of the branch** **[choice]** (never reached: no extracted action carries `conditions` or `chance`, section 18). A damage action that misses does not stop the branch; later actions decide through their result gates.
6. The hit group closes and releases its parked procs.

### 8.3 Target overrides

| Override | Resolves to |
|---|---|
| `caster` | the caster |
| `aoe_sphere`, `aoe_cone`, `enemies_list`, `primary_target` | the enemy (the trigger's enemy target, else the caster's current target) |
| `party_members` | the caster (no group in the sim) |
| `trigger_target` / `trigger_caster` | the target / caster of the event that fired the proc |
| anything else (`pet`, `companion`, `random_enemy`, ...) | ignored; the current target stays |

Overrides apply in list order; the last one wins. AoE abilities hit the single dummy once.

---

## 9. Actions

| Action | What the engine assumes it does |
|---|---|
| `damage` | Section 10. |
| `call_effect` | Runs another effect of the same ability by number, on the caster (`to_actor` caster/self) or on the branch target. Passes the context through (`is_proc` kept for resource telemetry), and when invoked directly from a reactive event-bus proc (`TriggerManager.dispatch`), unions the proccing effect's own tags into that immediate callee's `on_effect_applied` / `on_effect_received` dispatch for one hop only (lifecycle triggers excluded) **[log] [choice]** (section 7.2, step 9). |
| `apply_effect`, `buff`, `debuff`, `dot` | Executes the referenced effect (section 7.1). |
| `execute_ability` | Runs another ability's entry effects: no cost, no GCD, no cooldown, no `on_ability_activate`. A called passive's entry effects run only here, not at load (section 4, step 5). |
| `custom` with hook `6855115466292073041` | Same as `execute_ability` for the ability in `param2`, against the branch target (Force Cloak, Cloaking Screen, Disappearing Act: the caster; base Shoulder Cannon: the enemy) **[data]**. |
| `energy_recovery`, `resource_gain`, `regen_force`, `regen_energy`, `restore_action_points` | Gain `flat + percent x max`, then `x (1 + restore % mods) + restore flat mods` (stats 90/91 Rage/Focus, 92/93 Force, 94/95 Energy/Heat). For Heat it vents. With a `delay` the gain is scheduled. |
| `spend_energy`, `spend_force` | Spend `flat + % of max + % of current`. If it cannot be paid, nothing is spent. |
| `modify_cooldown`, `cooldown_mod` | Shorten (or lengthen) a running cooldown of matching abilities (FQN or tags): flat seconds `[log]`, or a percentage of the **Alacrity-scaled** cooldown `[log]`; `-100%` resets it. Skipped for charge abilities. |
| `modify_recharge_time` | On a charge ability, move the running recharge timer; reaching now restores the charge at once and starts the next recharge. On a normal ability, same as `modify_cooldown`. |
| `grant_charge`, `modify_ability_stack_charge` | Add or remove ability charges. With `reset_current_recharge`, a grant that leaves the ability below full restarts its recharge. |
| `cooldown` | Put an ability on cooldown: the one in `timer_spec` (else `ability_spec`, else the triggering ability) **[data]**; length from the action or the ability's base cooldown, scaled by Alacrity unless the action ignores it; never shortens a longer running cooldown. |
| `global_cooldown` | Start a GCD of the given length (default 1.5 s), scaled like the GCD; never shortens a longer one. Not affected by the GCD stall model. |
| `modify_stack_charge` | Section 7.4. Which effect: by tag (owner, caster, then target); or by `ability_spec`, only that ability's effect that declares a stack charge, and nothing if none is active **[choice]** (open, see section 18; bug #24: taking the ability's first active effect hit Convection's parent effect instead of its 2-charge buff); or else the effect the branch belongs to. |
| `set_effect_stack_charge` | Section 7.4, same target search. |
| `remove_effect` | Removes **the effect the branch belongs to**. The game data gives it no parameters (all 664 live nodes are empty), so it cannot mean anything else **[data]**. With no owning effect it does nothing **[choice]** (reason not recorded; an earlier sweep of the ability's other effects removed sibling effects, CHANGELOG 103). |
| `ability_deactivate` | Switches the action's own ability off: removes the passive entry effects without a duration that it left on the caster, through the normal removal path (their `on_pre_remove` runs). Timed effects and effects started by `call_effect` stay. All 21 live uses carry the same `ability_spec` (`16141085011603438878`), whatever the ability, so it is read as "this ability" **[data]**; which effects count as the ability's own is a **[choice]** (it is what lets Dark Embrace's `on_pre_remove` start its 15 s version). |
| `dispel` | Removes effects matching an ability spec or tags from both caster and target, dispatching `on_effect_dispelled` first. |
| `buff_remove` | Removes a named effect from the caster. |
| `reset_timer` | Section 7.5. |
| `modify_active_duration` | Section 7.5. |
| `invoke_projectile` | Runs the effect's `on_travel_complete` branches after the flight time: a fixed time for timed projectiles (interval 41, always on, e.g. Saber Throw), `distance / (speed x 10)` for the others (flight time is always on, section 17). Skipped if caster or target died in flight. |
| `grant_immunity` | Adds immunity tags to the effect it belongs to (they go away with it), or to the actor. |
| `ability_cancel` | Ends the actor's channel (`on_channeling_ended` with `is_successful = false`, then cleans up channel-bound effects) and cancels a cast bar. |
| `take_cover`, `take_portable_cover`, `leave_cover`, `become_stealthed`, `enter_combat`, `exit_combat` | Set the actor's flag (the two combat actions also dispatch `on_enter_combat` / `on_exit_combat`). |
| `modify_stat`, `modify_meta_stat`, `apply_conditional_*` | Nothing at run time; their values become the effect's modifiers when it is applied (section 7.3). |
| `heal` | `handle_heal_action` -> `HealHit`, on the player or the ally of a healing run. |
| `absorb_damage` | Waits for a hit on its owner and does nothing then, because simulated incoming attacks deal no damage. The size is worked out when the effect goes up (`ActiveEffect.absorb_pool`) and added to the totals there (`Entity.apply_effect`; `docs/combat_math.md` section 9). |
| Absorbs, threat, movement, crowd control, revive, pets, `god_damage`, `insta_kill`, ... | Nothing (no-op list in `abilities.py`). |
| Any other action type | The run stops with an error. |

---

## 10. Damage: from action to landed hit

### 10.1 Preparing the hit

1. **Off-hand without an off-hand weapon:** the action does nothing (and counts as success).
2. **Periodic?** A hit is periodic when it comes from a tick, or the effect tags end in `.periodic_damage` / are `tag.abl.debuff.damage_over_time`.
3. **Attack type** (1 melee, 2 ranged, 3 Force, 4 Tech):
   - Weapon actions (`hand` present): from the slots; failing that, ranged if tagged ranged or the class is Agent, Smuggler, Bounty Hunter or Trooper, else melee **[choice]** (reason not recorded).
   - Spell actions: the game's spell type (`effParam_SpellType`: 1 weapon, 2 Tech, 3 Force) alone decides: 2 is **Tech**, otherwise **Force** **[data]**. The extractor writes it on every spell damage action (Tech-class abilities, tech tacticals / legendaries and elemental / energy relics are 2; Force-class abilities, Force tacticals and internal / kinetic relics are 3). Class, tags and power stats play no part. The hit's spell type is set to match (2 for Tech, 3 for Force).
4. **Damage type:** the action's own type; weapon attacks with no type deal **energy**, other untyped attacks **kinetic** **[choice]** (lightsabers and blasters).
5. **Stack multiplier:** the coefficient and both standard-health percentages are multiplied by the context's `stack_multiplier` (section 18 lists where that value comes from).
6. **Flurry:** a flurry of n blows splits the coefficient and standard-health percentages by n, and the amount modifier as `(1 + amp) / n - 1`. Each blow rolls accuracy separately.
7. **Tags** of the hit = action tags + ability tags + effect tags. Damage modifiers and proc filters match against these.

### 10.2 Accuracy

Per blow, before damage is computed:

- Hit chance = accuracy - defense.
- **Accuracy:** main hand / Force / Tech: `1 + accuracy from rating + flat accuracy mods (incl. hidden 1%)` plus that attack type's accuracy mods (stats 114, 120, 232, 233, 11). **Off hand:** the same with base 0.77 instead of 1 (`Player.recalculate_stats`), plus that attack type's untargeted melee/ranged accuracy mods (stats 114, 120 **[log]**, confirmed 258/258 hits inside `Target Acquired` / `Illegal Mods` on a Level 80 Live Dirty Fighting parse) and stat 126.
- **Defense:** the dummy's 10% plus defense mods on it (115, 121, 234, 235).
- At 110% accuracy main-hand, Force and Tech attacks always hit; an off-hand hit has 77% accuracy against 10% defense and lands 67% of the time.
- A miss creates no hit; it counts as a failed attack for result gates.

### 10.3 The damage formula (frozen; summary only)

The authoritative formulas are in `combat_math.py` (and its twin `combat_math_unbucketed.py`). In order:

1. **Base damage**, a whole number rolled uniformly between min and max:
   - Force / Tech: `coefficient x bonus damage + standard-health % x standard health`.
   - The flat amount (`effParam_AmountMin` / `AmountMax`) is **not** part of the base roll. Only two PTS actions carry one, both 1-damage marker hits with coefficient 0 (Maddening Torrent 7/6 and Telekinetic Throw 8/6, called on a channel that ends successfully), so their base roll is 0; live has none. The extractor writes the amount only when non-zero **[choice]** (keeps the ~820 other SpellDamage actions unchanged on re-extract; a missing key reads as 0).
   - **The flat amount also bounds the final hit**: after armor, modifiers and crit, a hit with `AmountMin` is at least that much and a hit with `AmountMax` at most that much (`combat_math.py :: calculate_hit`) **[choice]** (user decision 2026-12-13: armor took the Kinetic 1 to 0.78, which rounded down to 0, and a crit could reach 2). Not yet confirmed by a PTS log.
   - Weapon: `(1 + amp) x weapon damage + coefficient x bonus damage + standard-health % x standard health`. Weapon damage is scaled by stat 413. **Off-hand weapon damage is 0.25 x the off-hand weapon** (0.25 + stat 127 with Dual Wield Mastery) **[log]** (Battering Assault and Rapid Shots off-hand hits, 2026-11-17).
2. **Armor** (kinetic and energy only; elemental and internal ignore it): `armor x (1 - armor penetration)`, then `DR = armor / (armor + multiplier x level + additive)` with the level constants from the curves.
3. **Damage buckets:** additive inside a bucket, multiplicative between buckets **[log]** (each bucket assignment came from an empirical test, `docs/modifier_bucketing_log.md`):

   | Bucket | Members |
   |---|---|
   | 1 | caster 79 (damage done %), 395 / 397 (energy / kinetic dealt), 407 / 409 (melee / Force dealt), 449, 450; target 370 / 376 (elemental / internal taken), 382 / 384 / 386 / 388 (ranged / melee / Force / Tech taken), 456, 458, 459, 463 (`451` removed `[log]`: verified no-op on PTS Fury `Force Choke` / `Force Crush`) |
   | 2 | target 46 (damage received %, e.g. Overwhelmed on AoE) |
   | 3 | caster 220 (target at or below 30% HP) |
   | 4 | caster 389 (target has a `tag.abl.debuff.accuracy_reduced` / `..._stacks_by_tag` effect) |
   | 5 | caster 221 (target has a `tag.abl.debuff.bleed` effect) |
   | 6 | caster 250 (target has a `tag.abl.debuff.burn` effect) |

   **Target-state and DoT conditions use exact tags** **[data]**: bleeding, stunned (222 / 223: `tag.abl.debuff.stun`), burning and accuracy reduced test the target's active effects for the game's generic debuff tag; the DoT stats (457 / 466 / 467) test the hit for `tag.abl.debuff.damage_over_time` (`combat_math.py :: _entity_has_any_tag`, `_hit_has_any_tag`). The generic tag is on every real bleed / stun / burn / DoT effect in PTS and live. Class tags that only share the word are not states: the Smuggler `bleed_ability`, Sith Warrior `bleed` and Jedi Knight `burn` tags left out sit only on direct hits, Firestorm's `Impaired (Mental)` debuff is not a burn, and `periodic_healing` marks heals over time (`tests/test_condition_tags.py` lists every such tag).

   A damage stat with **no verified bucket** that matches a hit stops the run with a fatal error instead of guessing (e.g. 222, 393, 399, 405, 406, 408, 410, 411, 412, 454, 462, 464, 466 on the caster; 47, 223, 369-375, 381, 383, 385, 387, 457, 460 on the target). Stat 78 (flat damage done) is a verified no-op. Stats not in the tables are ignored at hit time.
4. **Crit:** chance = sheet crit + crit chance mods (116 / 122 / 133 / 135, also on the target). On a crit the damage is multiplied by `1 + (surge + surge mods) x max(1, crit chance)`: crit chance above 100% raises the multiplier. **An action with `effParam_DisableCritRoll` never crits** **[data]**: the extractor writes `disable_crit_roll` on SpellDamage / WeaponDamage (the two PTS marker hits and Trishin's Retort 4/2, live and PTS), and `calculate_hit` keeps the non-crit damage and reports no crit; the roll itself still runs, so a seeded fight uses the same random numbers.
5. The result is truncated to a whole number.

### 10.4 Landing the hit (in this order)

1. A pre-combat hit lands like any other; only sphere and cone AoEs find no target then (section 16). A player never damages themself: `attackable` abilities cannot be aimed at the caster **[data]**. PTS data extracted before target rules existed is not protected (user decision: PTS is not used).
2. Calculate the damage (10.3) and the crit.
3. Dispatch **`on_pre_damage_dealt`** and **`on_pre_damage_taken`**. The damage is already fixed: these procs cannot change this hit.
4. Land it: start combat if it has not started (section 2; dispatches `on_enter_combat`), log it, subtract HP. If HP reaches 0 for the first time: dispatch `on_pre_death`, `on_death`, `on_kill`.
5. A non-periodic hit breaks the attacker's stealth.
6. Dispatch **`on_damage_taken`** then **`on_damage_dealt`**, or park them in the branch's hit group **[log]** (confirmed in game across 16/16 PTS Lightning `Shock` casts with `Lightning Torrent`: `Crushed (Crushing Darkness)` `on_damage_taken` removes the DoT before `Lightning Torrent` / `Lightning Effusion` / `Galvanized` `on_damage_dealt` fire).

The proc context carries: crit flag, resolved damage type, attack type, spell type (1 weapon, 2 Tech, 3 Force), weapon flag, periodic flag, weapon mode (2 melee weapon, 3 ranged weapon, 0 otherwise), tags and the final damage.

A delayed `damage` action schedules the whole sequence; the damage is calculated when it lands, from the state at that moment.

### 10.5 Hit groups: hits of one branch share one state

When one branch holds a damage action followed by more actions (main hand + off hand, Battering Assault's main / off / main, Shock's hit + `call_effect`s), every hit is still calculated and lands in order, but their `on_damage_taken` / `on_damage_dealt` procs are **held until the whole branch has finished** (including its delayed hits), then fired in hit order **[log]** (confirmed in game, 2026-11-17):

- A buff the first hit consumes still applies to the later hits of the branch (Pulverize on the Dual Saber Throw off-hand hit; Priming Bolts on the Priming Shot off-hand hit).
- An effect the first hit's procs grant does **not** apply to the later hits of the branch (Battering Assault: Beat Down / Juyo Form from hit 1 do not raise hit 3; 17 casts).
- Hits in **separate branches** of one ability resolve one after another as usual (Vicious Slash).
- Do not narrow the deferral to "removals only": the gain direction above contradicts that.
- Non-damage actions between the hits still run in place. An effect applied between two hits does hear the earlier hit's procs once they are released (Hemorrhaging Blast's debuff echoes both Blood Choke detonations set off by the main-hand hit) **[log]** (226 casts in 10 logs; a filter that blocked this was reverted).
- The same holds for a branch with **one** damage action followed by other actions: those actions run before the hit's procs fire **[data]**. PTS Shock (Lightning): branch 3 is damage, `call_effect 2`, `call_effect 6`; effect 6 needs the Lightning Torrent buff, which makes Shock crit and is removed by Shock's crit `on_damage_dealt`. Firing the proc right after the hit made effect 6 (Shock casts Crushing Darkness) unreachable. A branch whose only damage action is its last action fires its procs right after the hit.

Relic surges proc'd by a cast do not raise that cast's own hits **[log]**; in the sim this follows from procs firing after the hit is calculated.

---

## 11. Procs: triggers on the event bus

### 11.1 Two kinds of triggers

- **Lifecycle triggers** (`on_apply`, `on_refresh`, `on_tick`, `on_stack_charge_increased`, `on_stack_charge_decreased`) belong to the effect itself and run through section 8.1. They are never put on the bus.
- **Event-bus triggers** (everything else) are subscribed when their effect is applied (passives at load, buffs and debuffs when applied) and unsubscribed when it ends. Each listener remembers its caster (who applied the effect) and its owner (the entity the effect sits on).

Events the engine dispatches on the bus: `on_ability_activate`, `on_ability_post_activate`, `on_enter_combat`, `on_exit_combat`, `on_pre_damage_dealt`, `on_pre_damage_taken`, `on_damage_dealt`, `on_damage_taken`, `on_pre_death`, `on_death`, `on_kill`, `on_effect_applied`, `on_effect_received`, `on_effect_dispelled`, `on_stack_charge_increased`, `on_stack_charge_decreased`, `on_channeling_ended`. The four healing events come from `HealHit`.

### 11.2 Dispatch: filters in order

For each listener of the event, in subscription order (a snapshot taken when the dispatch starts), and then for each listener subscribed **during** the dispatch, also in subscription order, repeated until no new ones appear (`TriggerManager._dispatch_order`) **[log]**. An effect a proc applies while an event is being dispatched therefore hears that same event, after every listener that was already there; a refresh keeps its listeners where they were, and no listener runs twice for one event. Evidence, all live:

- **Virulence + Ultraviolet Blast** (`8mdrqrq.txt`, the first Cull hit after Weakening Blast at 15:35:32, 15:36:50 and 15:37:41): the lingering Corrosive Dart and Grenade each deal damage and convert back to the full poison (`is_by_tag` replacement), then each restored poison ticks again on that same Cull hit, after both conversions. At 15:35:54 only the dart had been converted (the grenade burst missed): two dart hits, one grenade hit. Before, the restored poisons only ticked from the next Cull hit. Dirty Fighting mostly looked right by chance: Wounding Shots' off-hand hit is a separate dispatch, so the restored Vital Shot / Shrap Bomb ticked on it. They now tick on the main-hand hit instead (their 0.25 s rate limit keeps it one tick per Wounding Shots hit), so they also tick when the off-hand hit misses, which sends no event (about 1 in 7 restores in the sim).
- **Tactician's Focus**: 103 of 103 grants in 7 of the user's logs are removed within 3 ms by the crit Lethal / Veiled Strike that granted them, so the buff never reaches a Laceration.
- **Innovative Ordnance, Surging Shots** (two ParsesClaude parses): a fresh stack granted by a Burning tick that Power Shot's hit sets off is removed by that same Power Shot (31 of 37); in Player 16 02:11:37.302 two fresh stacks are removed during one Power Shot, which has only two hits. The kept ones come after the next ability's activation.
- Consistent with the data: Duplicity and Infiltration Tactics carry a 0.01 s apply window (6c) on the trigger that consumes them, which only matters if a buff can hear the hit that granted it.

Over the saved run configs only Dirty Fighting (about 1.3 more Vital Shot and Shrap Bomb ticks per fight, from off-hand misses) and Innovative Ordnance (Surging Shots, -3 to -9 DPS over 4 seeds) reach a late listener; a static scan of live and PTS data finds no other case where a fresh effect hears the hit that applied it, apart from the Absorb Shield relic (absorbs the hit that procced it; the dummy deals no damage) and nested cases like Surging Shots. Flame Engine / Pulse Engine are not affected: every hit that uses them carries a tag their grant excludes (`flamethrower_apply` / `pulse_cannon_damage`), live and PTS **[data]**.

1. **Actor.** "Dealt" events (`on_damage_dealt`, `on_pre_damage_dealt`, `on_kill`, `on_effect_applied`, `on_ability_activate`, `on_channeling_ended`, ...) need the event's caster to be the listener's caster. "Taken" events (`on_damage_taken`, `on_pre_damage_taken`, `on_death`, `on_pre_death`, `on_effect_received`) need the event's target to be the listener's owner. So a debuff on the dummy listening for `on_damage_taken` hears every hit on the dummy; a player buff listening for `on_damage_dealt` hears every hit the player deals.
2. **Excluded tags:** any match rejects.
3. **Flags:** `is_successful` must match; `include_effect_refreshes = false` rejects refreshes.
4. **Required tags:** at least one must match (OR).
5. **Crit result:** a trigger requiring `effResultCrit` needs a crit.
6. **Ability spec** must equal the event's ability (with the `_plus` stem when stem matching is on). **Damage type** (0 or 5 = any), **spell type** (1 = any) and **weapon mode** (1 = any; 2 melee weapon hits only; 3 ranged weapon hits only; periodic hits never match 2 or 3) must match **[data]**.
6b. **Else gate:** a branch with `run_if_none_ran` is skipped when one of its gate branches of the same owner effect already ran on this event (same rule as the lifecycle pass; an owner's listeners are registered in branch order). Checked before the rate limit and proc roll, so a skipped branch spends neither.
6c. **Apply window (`interval_72`):** the listener does nothing until `interval_72` seconds after its owner effect was applied **[data]** (68 PTS / 66 live triggers: stealth and CC breaks, Infiltration Tactics / Duplicity 0.01 s, Execute / Opportune Attack 0.5 s, Cluster Bombs 0.5 s, Volatile Substance 3 s, Bleeding Offense 1.5 s, every on-hit relic 30 s). It is not a rate limit: on relics `interval_61` is the 20 s / 4.5 s tooltip cooldown and `interval_72` is 30 s, while every parse shows relic procs about 21 s apart. Engineering parse (Player 9): Series of Shots channel ticks 0.06-0.36 s after each Cluster Bombs application never take a charge, and its next ticks, about 1.0-1.3 s after, always do **[log]** (the charges go on Series of Shots ticks only, as `weapon_mode: 3` says; Interrogation Probe / Railgun ticks on the same millisecond do not take them). The window is not scaled by Alacrity (in-game test at 3.8k Alacrity: a freshly equipped relic first procced after 30 s) **[log]**. A refresh of the same effect keeps the original window (Carnage parse, Player 10: in 6 of 22 cycles Execute is consumed 0.09-0.10 s after an Ataru swing that was past Execute_1's 1 s rate limit and so re-applied it) **[log]**; swapping a relic for a similar one removes and re-applies it, so a new 30 s window starts (in-game test). Effects applied while the character loads (`sim.loading`) count as applied long before the fight and have no window (relics proc 0.01-0.03 s into combat in every parse) **[log]**.
7. **Same-activation rule** (section 11.5).
8. **Rate limit (ICD):** `(interval_61 + stat 229 mods) / (1 + total Alacrity)`, unrounded, read when the proc fires **[log]** (confirmed in game; Bloodlust's 3 s limit is 2.787 s at 7.64% Alacrity). It applies to every trigger, including abilities flagged `ablIgnoreAlacrity`. Relics keep their 20 s through a separate lockout effect that ignores Alacrity **[data]**. The trigger is allowed again at exactly the end of the limit; within 0.000001 s of the end counts as the end, so float rounding cannot decide a tie (a Blazing Bolts tick and the gas's 1 s limit are equal when both speed bonuses are; the data intends one proc per tick). The limit is compared with exact time, never rounded to steps, also with step timing on **[log]**: with rounding, a 0.9 s Blazing Bolts gap would always pass the ~0.93 s Burning limit, but in the Arsenal logs it mostly fails (0.9 s gaps: 138 procs, 37 blocked; 1.0 s gaps: 54 procs, none blocked).
9. **Proc chance:** `proc_chance_percent + stat 228 mods x 100`, capped to [0, 100]; at 100 no random number is drawn.
10. **Run the branch** with the listener's caster as caster and **the owner as the default target**. The ICD is locked *before* the branch runs (so its own damage cannot re-fire it) and released again if the branch did not run (its conditions failed).

The branch context adds the owner effect: its stacks (`current_stacks`), its stack multiplier (stacks if it scales with stacks, else 1), and `owner_effect_key`, so `remove_effect`, `reset_timer` and friends act on the right effect.

### 11.3 Nesting

A proc's branch runs immediately, inside the dispatch, and can deal damage that dispatches further events before the outer dispatch continues with its next listener. The only thing that stops a listener from re-triggering itself through its own damage is its rate limit.

### 11.4 Proc lockouts the rotation can read

`proc_cooldown_above` resolves a proc name through the proc registry built at load: either a **lockout effect** (an effect tagged `...lockout`, e.g. `Bloodletting_3`) whose remaining time is read, or a **trigger ICD** (`interval_61` on a passive) whose remaining lockout is read from the bus.

### 11.5 Same-activation rule for `on_ability_post_activate`

Each activation (an instant cast, a channel start, a cast finish) carries a token. An effect (re)applied during that activation does **not** hear that activation's `on_ability_post_activate`, unless it is an **entry effect of the activating ability** **[log]**:

- A crit that grants Lightning Effusion does not spend one of its 2 charges on the same cast (PTS Lightning trace: the next two Force attacks are discounted).
- Translocate's Benign Presence and Take Cover's Hot Pursuit are not removed by the activation that granted them.
- Thundering Blast's own entry effect (25% Forked Darkness echo) still hears Thundering Blast's post-activate **[data]**.

For an instant cast the post-activate now comes before the entry effects (section 6, step 10), so effects the cast's hits apply (a crit proc, a called buff) do not exist yet when it fires; the rule still matters for effects applied by `on_ability_activate` procs, for channel starts and for cast finishes. No instant ability's entry effect listens to its own post-activate in the PTS data.

### 11.6 Periodic procs

Legacy `periodic` procs tick at their interval (scaled by total Alacrity when `affected_by_cdr`), starting at a random point in the first interval.

---

## 12. Conditions

### 12.1 Extracted conditions (from the game data)

A condition set is a list of atomic conditions plus a logic tree (`and` / `or`). A condition id missing from the results counts as true. `negated` flips the result.

**Whose state is checked** (`actor`):

| Actor | Checked on |
|---|---|
| `caster` | the caster |
| `target` | the branch's target (after target overrides, so it can be the caster) |
| `trigger_target` / `trigger_caster` | the target / caster of the event that fired the proc |
| `actor_4` | the enemy the ability acts on (event enemy, else a non-caster target, else the caster's current target) **[data]** |
| not given | the caster (`is_creature_type`: the target) |

**What each type assumes:**

| Type | Assumption |
|---|---|
| `has_effect` / `not_has_effect` | An active effect matching the tags or ability spec; `count` is the summed stacks of all matches. `from_actor: caster` limits matches to effects applied by the caster (`requirements.py :: _condition_source`); `from_actor: actor_1` (raw `effParam_FromActor` 1) is any applier **[data]**: it is the value on checks for effects the caster can never apply (target `buff.interrupt_immunity` on Quell / Force Kick, `buff.taunt_immunity` on Taunt / Mind Control, `buff.cover_bonuses` on Grapple / Jet Charge, `buff.class_tr_bh` on the companion buff controllers), while "your own" checks use `caster` (target `debuff.taunt` on Light Forces / Marked Focus; target `debuff.sleep` is checked both ways: 8 own, 22 any). `from_actor: target` is unrestricted, meaning not established (see section 18). |
| `has_effect_at_stack_charge_count` | Highest stack count of a matching effect, compared with the comparison (default `eq`); same `from_actor` rule as `has_effect`. |
| `if_stack_charge` | The stacks in the current context equal `count`. |
| `has_ability` | The player has the ability or passive (talent, gear) in the loadout. Rank is always 1. |
| `has_ability_stack_charge` | Current charges of an ability (0 for non-charge abilities). |
| `has_specified_resource_amount` | Current resource. For **Heat** the data means resource *available*, so the engine compares `100 - heat` **[data]** (Vent Heat `lte 60` is castable from 40 heat). |
| `if_health` | Actor HP %. |
| `if_toughness` | Player toughness 1, dummy 5. |
| `random_chance` | `percent_chance / 100` **[log]** (Mortal Wound otherwise doubled Vital Shot / Shrap Bomb ticks against a PTS parse). |
| `is_casting` | The actor has a cast bar or channel (optionally of the named ability). |
| `is_channeling` | The actor is channeling (a timed cast bar does not count), optionally the named ability **[data]**. All 16 PTS uses are negated with no ability named. Recklessness uses a charge only when its holder is not channeling, so a crit landing during Force Barrier keeps the charge **[log]** (Lightning parse, audit entry 13), and so do the crits of a channelled attack such as Depredating Volts **[data]**. |
| `is_in_combat` / `is_not_in_combat`, `is_in_cover` / `is_not_in_cover`, `is_stealthed` / `is_not_stealthed`, `is_mounted`, `is_dead` | The actor's flag. |
| `is_dual_wielding` / `is_not_dual_wielding`, `has_melee_weapon` | From the off-hand / main-hand weapon stats. |
| `if_weapon_mode` | Event weapon mode, else 2 when dual wielding, 1 with a main hand. |
| `is_player` / `is_not_player`, `is_class`, `is_creature_type`, `if_faction` | From the actor (player: creature type 4, faction empire by default). |
| `is_enemy` | True for a target that is neither the caster nor the ally of a healing run. Nearly every area attack carries it **[data]**. |
| `is_party_member`, `is_friend`, `is_target_caster` | True only for the caster and, except `is_target_caster`, the ally of a healing run. The data names no actor for them: they ask about the target. |
| `immune_by_resolve` | True on the dummy. |
| `passes_conditional` | The flashpoint/operation toggle. |
| `if_caster_positioning` | Always behind the target (true). |
| `in_range` | Compares `combat_distance` (context, else target, else caster, else global default) against `[min * 10, max * 10]` meters (`min`/`max` are stored in decameters, with a `1e-5` m tolerance for float32 widening such as `0.7f` = 7 m) **[data]**. When `max == 0` and `min > 0`, treats the upper bound as open (`distance >= min * 10`) **[data]** (Phase Walk, Hololocate). `range_check_type == 3` checks distance to a ground-placed shield/marker, which has no separate position in the sim, so it evaluates at `0` m **[choice: keeps self-placed shields such as Ballistic Shield working at 30 m while keeping >60 m marker checks false]**. |
| `is_discipline` | The actor's discipline is one of the condition's `disciplines` (`dis.<class>.<discipline>`) **[data]**. The player's discipline comes from the run config's `spec_path` (the discipline file's `fqn`, else its path). A non-player actor (the dummy) has no discipline: false. Parsed data without the list, or a player with no known discipline: true **[choice]** (keeps tools that build a player without a run config working as before). Base-class abilities use it to pick one branch per discipline (Severing Slash, Cleaving Cut, Tactical Overdrive, Hot Streak, Force Speed, Overcharge Saber, Below the Belt). |
| `if_primary_target`, `if_spell_hit`, `is_object`, `if_not_weapon_type`, `if_result` (no context) | True. |
| `is_companion`, `has_pending_revive`, `is_area` | False. |
| any other type | True. |

### 12.2 Rotation rules (written in the rotation file)

| Rule | Passes when |
|---|---|
| `target_hp_below_pct` | dummy HP ratio <= value (optionally also when a bypass buff is up) |
| `target_hp_above_pct` | dummy HP ratio > value |
| `caster_energy_above` / `caster_energy_below` | resource >= value / < value, in raw pool units (Heat is heat built up) |
| `caster_has_buff` / `caster_does_not_have_buff` | any / none of the named buffs active (by key, or by name among non-passive, non-lockout effects) |
| `target_has_debuff` / `target_doesnt_have_debuff` | same, on the dummy |
| `caster_buff_stacks` / `target_debuff_stacks` | stack count comparison (default `>=`), case and underscore insensitive |
| `ability_charges` | charges the ability holds now, compared with `comparison` (default `gte`); an ability without charges holds 0 **[choice]** (same reading as the extracted `has_ability_stack_charge`) |
| `ability_cooldown_under` / `ability_cooldown_above` | remaining cooldown < / > value (a charge ability counts only at 0 charges). A ready ability has 0 s left, never less **[choice: so `= 0` means ready]** |
| `proc_cooldown_above` | the proc is not active and its remaining lockout > value (section 11.4) |
| `all` | list of rule objects that must all pass (AND); allows repeating the same condition type on one ability (e.g. two `ability_cooldown` checks for two abilities, or two `caster_has_buff` checks that must both be active) **[choice: JSON objects cannot repeat keys, and list values on buff/debuff keys already mean OR, so `"all"` keeps existing single-key rules untouched and avoids ambiguity]** |

---

## 13. Resources

| Pool | Classes | Start | Passive rate per second |
|---|---|---|---|
| Force | Assassin / Shadow, Sorcerer / Sage | full (100 by default) | 8 |
| Energy | Operative / Scoundrel, Sniper / Gunslinger | full (100) | 5 at >= 60, 3 at 20-59, 2 below 20 |
| Heat | Mercenary / Commando, Powertech / Vanguard | 0 heat | vents 5 below 40, 3 at 40-79, 2 at 80+ |
| Rage / Focus | Marauder / Sentinel, Juggernaut / Guardian | 0 (max 12) | none |

- **Resource tick:** every `base` = 1.0 s for every pool; Alacrity does not change the spacing. The first tick lands at a random point within one interval **[choice]**. Each tick adds `(rate x (1 + regen % mods) + regen flat mods) x (1 + Alacrity stat) x base`, with Alacrity read at each tick. Heat and Force **[log]**: natural regen has no row of its own in the combat log, but a `Restore` row that is cut short shows the exact resource at that moment, so the logged spends and restores between two such rows fix the regen in between. Of 265 such stretches (Pyrotech, Shield Tech, Bodyguard, Darkness, Engineering) this rule explains 213 and the former `base / (1 + Alacrity)` spacing 110; 112 fit only this rule, 9 only the former; 52 fit neither (not explained). Force **[user]**: at about 15.5% Alacrity the Force bar rises by 9 and 10 only (8 x 1.155 = 9.24), not by 8. Energy **[choice]**: same rule; only 15 usable stretches (13 against 11). `Restore` rows are never the natural regen: for Energy they are procs (Lethal Purpose, Imperial Methodology, Engineer's Tool Belt), for Heat Heat Flow Recycler / Terminal Velocity. The 5 / 3 / 2 Heat brackets fit a raw Pyrotech log (a flat 5 per second reaches 0 about 10 s early). `regen % mods` includes both the percentage regen stats (275 Force, 276 Energy/Heat) and `is_percent=True` modifiers on the base regen stats (140 Force, 142 Energy/Heat, e.g. Tainted Blood, One with the Force, Darkswell, Charged Reaction) **[data]**, while `is_percent=False` modifiers on 140 / 142 go to `regen flat mods`. The bracket is read from the value at the tick. The possible 0.1 s server tick is not modeled (section 7.5).
- **Heat is inverted:** paying a cost adds heat (refused if it would pass the max); a gain vents heat.
- **Max resource** follows stats 9 (tech energy max) and 10 (Force max); a full pool stays full when the max grows.
- **Costs** = `base x (1 + % mods) + flat mods` (stats 68 Force, 69 Energy, 70 Rage/Focus), never below 0. Cost buffs that are used up (e.g. Lightning Effusion charges) are consumed by their own triggers, not by the cost calculation.
- Pools behave as in combat during pre-combat: no out-of-combat regen or Rage decay **[choice]** (open, `TODO.md`).

---

## 14. Stats, Alacrity and time scaling

### 14.1 Sheet stats (`recalculate_stats`, frozen)

Recalculated whenever an effect with modifiers is applied or removed. Only modifiers **without** ability targets are used here; targeted ones are read at hit time.

- **Mastery** = `(base + flat) x (1 + %)`. **Power** = base + flat.
- **Bonus damage:** `0.20 x Mastery + 0.23 x Power`, times `(1 + generic bonus + type bonus)` for melee and ranged; Force and Tech add `0.23 x Force/Tech Power` before the multiplier.
- **Crit chance** = 5% + crit rating curve + Mastery curve + hidden 1%. **Surge** = 50% + crit rating curve + hidden 1%.
- **Alacrity** = Alacrity rating curve. **Accuracy** = 100% + accuracy rating curve + flat accuracy (incl. hidden 1%); off hand starts at 67%.
- Rating curves: `cap x (1 - (1 - 0.01 / cap) ^ (rating / level / divisor))`, cap and divisor from `combat_curves.json`.
- **Dummy armor** = base armor for the fight's level (19,054 at 85, 17,225 at 80) x (1 + armor mods on it).

### 14.2 Which Alacrity each timer uses

"Total Alacrity" = Alacrity stat + the unconditional instant-reduction bonuses (stat 274: High Velocity Gas Cylinder, Supercharged Velocity, Improved Vents).

| Timer | Alacrity used | Rounding |
|---|---|---|
| GCD | total (+ matching 274) | up to 0.1 s |
| Ability cooldown | total (+ matching 274) | up to 0.1 s |
| Charge recharge | total (unconditional 274) **[log]** | up to 0.1 s |
| Cast time | stat + cast-speed bonus (256) | 4 decimals |
| Channel duration | stat + channel-speed bonus (257) | 4 decimals |
| Effect duration and its ticks | total; **stat only for effects applied while loading** **[log]**; none if the effect ignores Alacrity; ticks also none if its ability does (section 7.2) **[log]** | none (logs suggest the game may snap them to a 0.1 s server tick; unconfirmed, not modeled, section 7.5) |
| Passive ticking effects | fixed at application, same load rule **[log]** | none |
| Proc rate limits (ICD) | total, read when the proc fires **[log]** | none |
| Trigger apply window (`interval_72`) | none (section 11.2, 6c) **[log]** | none |
| Resource regen tick spacing | stat only (`base / (1 + Alacrity)`, section 13) **[log]** | none |
| Projectile flight, delayed branches | none | none |

---

## 15. Combat state, stealth, immunity, death

- **Entering combat:** the player enters combat, dispatching `on_enter_combat`, at the moment the fight clock starts (section 2), not at the press **[log]** (Rail Shot opener: the `on_enter_combat` proc Energy Lode is gained with `EnterCombat`). An `enter_combat` action also does it. After an `exit_combat` (Force Cloak), the next non-periodic hit or lasting debuff-slot effect on the dummy re-enters combat; DoT ticks do not **[choice: same rule as breaking stealth]**. An attack that reaches nobody (a pre-combat AoE) does not enter combat, so later pre-combat steps that need to be out of combat still work. The dummy is always in combat.
- **Aggressive cast** (`Ability.is_aggressive`; also breaks stealth): an `attackable` ability always; an ability aimed at the caster or a friend (`self`, `friendly`, `friendly_dead`, `companion`, `grouped`, `ground_self`, `cover_object`) only when it is tagged aggressive / basic attack or has a damaging branch, *and* a branch the cast itself runs reaches past the caster: walking the entry effects and the effects they call (`call_effect`) through branches whose triggers are all cast-time ones (`on_apply`, `on_refresh`, `on_pre_remove`, `on_tick`, `on_timer_expired`, `on_stack_charge_increased`, or none), one that attacks or has a target override other than `caster` (Sweeping Slash's cone, Intimidating Roar's sphere). Branches listening for later events (`on_damage_dealt`, ...) do not count. Other rules (`ground`, `any`, none): tagged aggressive / basic attack or a damaging branch **[log]** (Player 13's Annihilation parse: after a pre-pull Deadly Saber, which is tagged aggressive but whose cast only gives the caster stacks, Force Camouflage stays for 3.9 s and Channel Hatred, which needs the caster out of combat, is cast 4.6 s later; EnterCombat comes at the pull). This makes 52 live / 55 PTS self- or friend-aimed abilities non-aggressive: heals, dispels, guards, self buffs, Deadly Saber and Overload Saber.
- **Stealth** breaks on an aggressive cast and on every non-periodic hit the player lands. Breaking it removes stealth-tagged effects (except combat-stealth windows such as Force Camouflage / Cloaking Screen) through the normal removal path, so their `on_pre_remove` runs (Stealth's 6 s cooldown, scaled by Alacrity) **[data]**. Its `ability_deactivate` then ends the lasting Dark Embrace (Deception) / Shadow's Respite (Infiltration), which starts the 15 s version **[data]** (not checked against a log). Fake-stealth buffs (`tag.abl.agent.fake_stealth`: Critical Stims, Critical Feeling) are kept: their data has a fixed 15 s duration and no removal rule, and Backstab / Back Blast test them apart from real stealth (`entities.py :: _breaks_with_stealth`) **[data]**. Critical Stims therefore gives every Backstab in its window the -66% cooldown and its "as if stealthed" damage branch. Its +15% armor penetration names no ability, so it gives nothing (section 7.3) **[log]**.
- **Cover and Leave Cover.** Take Cover and Crouch put the player in cover (`take_cover` / `take_portable_cover`). Only removing their Cover / Crouch effect takes the player out: its `on_pre_remove` runs `leave_cover`, dispels the cover-dependent effects (Spotter stacks, Energy / Vital Regulators, cover bonuses) and, with the talents, grants Calculated Pursuit / Hot Pursuit **[data]**. In the data that effect is removed only by enemy effects (`tag.abl.debuff.break_cover` is always applied to the target hit), by moving off the spot (`is_area_restricted`, not modeled) and by some damage / weapon-swap events that never occur on the dummy, so a Sniper or Gunslinger used to stay in cover all fight and Snap Shot procced once. In game the player leaves cover by moving or with a key: the log shows `Event: LeaveCover` with no ability activation **[log]**. Every loadout with `abl.state.take_cover` or `abl.state.take_portable_cover` therefore gets an engine-made **Leave Cover** ability (`leave_cover` in a rotation; `config_load.py :: leave_cover_doc`) **[choice: the game has no such ability; without it cover-based procs such as Snap Shot cannot repeat]**. It is instant, off the GCD, with no cooldown or cost, needs `is_in_cover`, and `dispel`s the caster's `tag.abl.buff.cover` effects through the normal removal path, so everything that follows comes from the data (`on_effect_dispelled` fires too; nothing in the data listens for it on cover). It dispatches neither `on_ability_activate` nor `on_ability_post_activate`, because no game ability is used (this keeps L.I.L Buddy's any-ability proc from rolling on it), and it does not count as movement (no `on_move`) **[choice]**. PTS Marksmanship parse (Player 9): 18 leave-cover / Crouch cycles in combat, 19 of 32 Snipes instant through Snap Shot **[log]**; a scratch live rotation with `leave_cover`, `crouch` before a Snipe gives 18 cycles and 19 of 37 Snipes.
- **Immunity:** an entity is immune to an effect when any of the effect's tags is in its immunities (from active effects' granted immunities plus permanent ones). Immune effects are not applied at all.
- **Death:** at 0 HP the dummy is marked dead once and `on_pre_death`, `on_death`, `on_kill` fire; the run then ends. Delayed branches and projectiles aimed at a dead target do nothing.

---

## 16. Pre-combat (pre-pull)

An optional opener phase from the rotation file, run on the simulation clock before the rotation starts.

- **Steps run strictly in order:** `ability`, `swap_tactical`, `wait` (seconds), `wait_until` (rotation-style rules, polled every 0.1 s, skipped with a warning after `max_wait`, default 60 s).
- An ability step waits for the GCD; casts and channels always run to their end (completion resumes the runner); with `wait_for_cooldown` it waits for a cooldown, charge or resource up to `max_wait`. A step that cannot be cast is skipped with a warning. Like a rotation cast it is aimed at the dummy unless the step says `"target": "self"`.
- **Pre-combat attacks reach the dummy, except AoEs around the player:** a single-target attack (Rail Shot, Thermal Detonator, Eradicate) or a cylinder one (Dual Saber Throw) lands its hits and effects as in the fight, and starts combat by the normal rule (section 2), even if later pre-combat steps are still to come **[choice: user decision 2026-12-22]**. AoEs with an `aoe_sphere` or `aoe_cone` target override (Flame Sweep, Lacerate) hit 0 targets, as if out of range of the dummy, and so do not start combat **[choice: they are pressed before the pull for their buffs, resources or charges]**. Every cast still pays its cost, starts its cooldown and GCD, and applies its self-buffs.
- **A damaging step aimed at the player** (`"target": "self"`) is skipped with a warning when the ability can only be aimed at an enemy (`attackable`) (10.4 #1).
- **Late AoE branches:** a delayed branch (`on_timer_expired`) or projectile impact scheduled by a pre-combat cast counts as pre-combat when it resolves, even after the rotation took over, so its sphere and cone AoEs still find no target: e.g. Lacerate as the last step, whose 0.25 s branch would otherwise hit the dummy after the pull and start the fight clock **[choice: whether a pre-combat AoE did damage depended on whether another step followed it]**.
- **Tactical swaps** are instant, free and off-GCD, and only allowed out of combat (a pre-combat cast that reaches the dummy puts the player in combat, after which swaps are refused). The old tactical's registration, permanent effects, triggers and proc entries are removed without `on_pre_remove`; timed effects it already produced stay.
- **Pull gate** (`pull_conditions`): after the last step the runner holds until the rules pass, polling every 0.1 s; after `pull_max_wait` the run fails with `PullConditionsNotMetError`.
- The whole phase is capped at 300 s; then the rotation takes over at the next GCD.

---

## 17. Simplifications and toggles

| Toggle (run config) | Default | Effect |
|---|---|---|
| `enable_frame_timing` | on | channel ticks, channel ends and cast bar ends on 0.1 s server steps (sections 6.5, 6.6); DoT and buff ticks, effect expiries and effect timers on steps (section 7.5); a DoT tick or expiry runs before other events at the same time (section 2) |
| `enable_channel_early_end` | on | another ability may end a channel one step early, last tick included; a recast of the same channel never does (section 6.6); needs `enable_frame_timing` |
| `unlock_delay` | 0.2 s | wait before an ability can be cast after a buff unlocks it, or after a late cooldown reset (section 6.7) |
| `combat_distance` | 30 m | distance for projectile flight (Thundering Blast, `travel_speed` 6.0: 12 m = 0.2 s; Plasma Probe, `travel_speed` 3.0: 30 m = 1.0 s) |
| `in_flashpoint_operation` | on | value of `passes_conditional` |
| `enable_stem_matching` | off | `assassinate` also matches `assassinate_plus` in specs, modifiers and triggers (planned for removal) |
| `training_dummy_armor_debuff` | on | the 7 raid debuffs on the dummy |
| `gcd_stall` | 0 | fraction of GCDs lengthened by 0.1 s |
| `incoming_attack_interval` | 0 | seconds between 0-damage AoE melee swings on the player (0 = off; starts one interval after T0) |
| `incoming_avoid_chance` | 0 | temporary % of incoming swings marked avoided (`effResultParry`; `TODO.md`) |
| `incoming_shield_chance` | 0 | temporary % of landed incoming swings marked shielded (`effResultGlance`; `TODO.md`) |
| `player_max_health` | 700,000 | size of self heals that are a share of max health; does not change damage |
| `environment` | live | Live (level 80) or PTS (level 85) data and curves |

**Projectile flight time is always on, and is not a toggle [log].** Distance-based projectiles land after `distance / (speed x 10)` (section 6.1, `invoke_projectile`). With it off, a Plasma Probe's hits start at the cast and a probe recast after about 8.4 s gets its 10th hit, which a log does not show. There is no run-config or page option: an `enable_projectile_flight_time` key in an older saved config is ignored. `settings.set_projectile_flight_time` stays only as a developer switch for tests and `tools/ability_sheet.py`.

Other fixed assumptions: no movement (`in_range` conditions and each ability's own max range, section 6.1, evaluate against the fixed `combat_distance`), no cover except through actions and the engine-made Leave Cover (section 15), the player is never stunned or interrupted, the dummy never dodges beyond its flat 10%, and console "MISSED" lines are printed for misses.

---

## 18. Open questions and points that look inconsistent

From `TODO.md`, the CHANGELOG and this read-through. None of these were changed.

**Unconfirmed engine choices (from the record):**
- A refresh keeps the effect's running trigger ICDs (from a bug report; no log yet).
- `modify_stack_charge` with an `ability_spec` acts only on that ability's stack-charge effect (Convection / Lightning Strike, Cull, Wounding Shot); check with a Lightning Sorcerer / Virulence log.
- `remove_effect` with no owning effect does nothing (Volatile Substance and Blood Boiler explosions).
- `from_actor: target` is unrestricted, meaning not established; `actor_1` is any applier (section 12.1, **[data]**). Matters only for effects from another source: today the `target_states` placeholders (section 1) (`TODO.md`).
- Out-of-combat resource behavior during pre-combat is not modeled.
- `ground` / `any` target rules use the tag/damage heuristic unless the ability's conditions exclude the caster (then the enemy).
- Off-hand weapon hits under the sim floor on some weapon-based abilities (Hemorrhaging Blast, Dirty Blast) and 1/3-coefficient hits about 0.08% low on PTS Dirty Fighting (frozen math; evidence only).
- Marksmanship: no deadlock in the saved `Marksmanship.json` (run on live, 2026-12-03), but 20 GCD stalls totaling 16.9 s (cause not investigated).

**Remaining code observations, checked against the parsed data (2026-11-21).** Scanned all live and PTS parsed files; runtime counts from the shipped run configs (`data/run_config/*.json` at their own seeds and durations; `dirty_fighting_13gcd` skipped, its rotation file is missing). Earlier items from this scan (channel-end double fire, bus else gates, percentage cooldown reductions, `on_timer_expired` Alacrity scaling) have since been fixed and are documented in their respective sections.

1. **`stack_multiplier` differs by path (not reached by current data).** On application, refresh and `on_pre_remove` the context multiplier is the effect's stacks even when it does not scale with stacks; on ticks and bus procs it is the stacks only for scaling effects. No stacking, non-scaling persistent effect has a damage action (or calls an instant damaging effect) in an `on_apply` / `on_refresh` / `on_pre_remove` branch, so the damage side never applies. `if_stack_charge` reads the multiplier first: the only bus/tick branches that use it on a non-scaling stacking effect are Force Cloak's Renewing Darkness / Restorative Shade (`on_effect_received`, counts 1-5), which heal and remove themselves; no DPS impact, but their stack-count branches always see 1.
2. **Listeners whose effect is gone still run in the same dispatch (reached, harmless so far).** The static scan finds 290 effects where an earlier branch of the same event removes or consumes the effect before a later one. Runtime over the shipped configs: only `hatred_14gcd` reaches it, 13 of 172 runs of Deathmark:2 branch 6 (Down Fall: Creeping Terror ticks take a second stack) run after branch 2 took the last stack; branch 6 only removes a stack from its own (gone) effect, so it does nothing. 0 cases in the other 5 configs. A later branch that deals damage or applies something would still act; no such case was seen at runtime.
3. **An action whose own conditions fail stops the rest of the branch (not reached).** No extracted action carries `conditions` or `chance`, so this path is never taken.

---

## 19. Older docs

`docs/architecture.md` (code tour) and `docs/combat_math.md` (formula reference) were written before several changes. On 2026-12-02 the known differences were corrected in place (off-hand ratio and accuracy, GCD rounding, bucket table, class buffs, refresh stacking, effect keys, first `ResourceTick`, next decision time, channel ticks and endings, instant cast order, clipping), and both files now point here. Where they still differ from this document, the code and this document are current.
