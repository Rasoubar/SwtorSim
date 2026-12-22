# SwtorSim Technical Architecture

> **Which doc to trust.** This file is the long-form code tour (which function does what). For the game mechanics the engine assumes, in the order it applies them, and why (evidence labels **[log]** / **[data]** / **[choice]**), see [`engine_mechanics.md`](engine_mechanics.md); where the two disagree, `engine_mechanics.md` and the code win. File and function map: [`ARCHITECTURE.md`](../ARCHITECTURE.md).

**SwtorSim** is a discrete-event combat simulation engine driven by parsed SWTOR Game Object Model (GOM) blueprints. Rather than ticking on a fixed time-step (e.g. every `0.01s`), the engine jumps directly from one discrete event timestamp to the next using a min-heap priority queue (`heapq`).

---

## 1. End-to-End Architecture & Data Flow

```mermaid
flowchart TD
    subgraph Extraction["1. Offline Extraction (src/extractor/)"]
        TOR[".tor MYP Archives"] --> BKT[".bkt GOM Buckets & .stb Strings"]
        BKT --> PARSED["Parsed JSON Blueprints\n(abl/, tal/, disciplines/, combat_curves.json)"]
    end

    subgraph Hydration["2. Loadout Hydration (config_load.py & setup.py)"]
        RC["RunConfig\n(run_config.json)"] --> LOADER["load_from_run_config()"]
        PARSED --> LOADER
        LOADER --> PREP["prepare_simulation()"]
        PREP --> ENT["Player & Dummy Entities"]
        PREP --> TRIG["TriggerManager Subscriptions"]
        PREP --> PASS["Passive Effects, Class Buffs & 7 Raid Debuffs"]
        PREP --> PRE["PreCombatRunner (optional pull gate)"]
    end

    subgraph Runtime["3. Discrete-Event Loop (engine.py & events.py)"]
        PREP --> HEAP["SimulationEngine Priority Queue (heapq, T0 = combat start)"]
        PRE -->|"PreCombatEvent / Tactical Swaps"| HEAP
        HEAP -->|"Pop next (timestamp, Event)"| RESOLVE["Event.resolve(sim)"]
        RESOLVE -->|"PlayerReady"| ROT["Rotation.evaluate() (Opener / Loop / Weave) -> Ability.cast()"]
        ROT -->|"Instant / Cast / Channel / Projectile"| EFF["Effect.execute() -> Branch.execute()"]
        EFF -->|"execute_single_action()"| ACT["DamageHit / ActiveEffect / Cooldown / Resource"]
        ACT -->|"calculate_hit()"| MATH["combat_math.py\n(Base -> Mitigation -> 6 Buckets -> Crit)"]
        ACT -->|"sim.triggers.dispatch()"| TRIG
        TRIG -->|"Fires matching Branch"| EFF
        RESOLVE -->|"Schedule future events"| HEAP
    end

    subgraph Telemetry["4. Telemetry & Reporting (metrics.py & tester.py)"]
        MATH --> MET["Metrics.log_damage() & Effect Uptimes"]
        MET --> REP["Single Run Report / Monte Carlo Aggregation"]
    end
```

---

## 2. Phase 1: Configuration & Blueprint Hydration

### `RunConfig` & `load_from_run_config` (`src/swtorsim/run_config.py`, `src/swtorsim/config_load.py`)

1. **`validate_run_config(config)`**: Validates paths, ensures the Tactical FQN starts with `abl.itm.tactical.`, verifies that 2 distinct Legendary Implants (`abl.itm.legendary.*`) and up to 2 Relics (`abl.itm.relic.*`) are selected, and synchronizes global settings (`settings.py`):
   - `set_data_environment(config.environment)` (`"live"` vs `"pts"`)
   - `set_stem_matching(config.enable_stem_matching)`
   - `set_projectile_flight_time(True)` (flight time is always on; an old `enable_projectile_flight_time` key is ignored)
   - `set_default_combat_distance(config.default_combat_distance)`
   - `set_in_flashpoint_operation(config.in_flashpoint_operation)`
2. **`selected_fqns_from_config(config)`**: Combines:
   - Baseline discipline `active_abilities` and `passive_abilities`
   - Skill-tree selections resolved via `resolve_skill_tree_fqns()` (applying `"replaces"` swaps where higher-tier abilities replace base abilities)
   - Equipped `tactical_fqn`, `legendary_fqns`, and `relic_fqns`
3. **`load_complete_loadout(fqns)`**: Converts each dot-separated FQN (e.g. `abl.sith_inquisitor.skill.hatred.demolish`) into its filesystem path (`data/extractor/parsed/abl/sith_inquisitor/skill/hatred/demolish.json`) and hydrates it into an immutable **`AbilityBlueprint`** hierarchy:
   - **`AbilityBlueprint`**: Holds ability metadata (`fqn`, `name`, `type`, `energy_cost`, `base_gcd`, `cooldown`, `triggers_gcd`, `tags`, `max_charges`, `abl_ignore_alacrity`, `activation`, `conditions`, `stat_changes`, `entry_effect_ids`) and a map of **`Effect`** objects (`effects: dict[int, Effect]`).
   - **`Effect`**: Represents a numbered GOM sub-effect (`number`, `entry`, `duration`, `tick_interval`, `eff_ignore_alacrity`, `is_passive`, `name`, `tags`, `stack_charge`, `conditions`, `target_overrides`, `initializers`) and a list of **`Branch`** objects.
     - `Effect.is_persistent` is `True` when `duration > 0.0` or `is_passive == True` (via `eff_initializer__set_passive`). Otherwise `Effect.is_instant` is `True`.
   - **`Branch`**: Holds `index`, `triggers`, `conditions`, `actions`, `target_overrides`, `run_if_none_ran`, and `is_attack`.

---

## 3. Phase 2: Simulation Setup (`src/swtorsim/setup.py`)

`prepare_simulation(rotation_config, stats_config, loadout_blueprints, dummy_hp, debuff_module, verbose)` initializes a clean, isolated simulation instance:

1. **Engine & Entity Instantiation**:
   - Creates `SimulationEngine(verbose=verbose)` and attaches a `TriggerManager` (`sim.triggers`).
   - Creates the `Player` entity (`entities.py`), populating `player.raw_stats` from `stats_config`, instantiating the class-appropriate `ResourcePool` (`Force`, `Energy`, `Heat`, or `Rage`/`Focus`), and calling `player.recalculate_stats()`.
   - Creates the `Dummy` target entity (`entities.py`) with `dummy_hp` and `combat_distance`.
2. **Ability Database Construction**:
   - Wraps every `AbilityBlueprint` in a runtime **`Ability`** instance (`abilities.py`).
   - Indexes each `Ability` in `player.ability_db` under three keys so rotations, procs, and GOM actions can look up abilities by any identifier:
     1. Full FQN (`"abl.sith_inquisitor.skill.hatred.assassinate_plus"`)
     2. Display Name (`"Assassinate+"`)
     3. Normalized Slug (`"assassinate+"`, lowercase with spaces replaced by `_`)
3. **Passive Hydration, Proc Registry, & Trigger Subscription**:
   - `build_proc_registry(loadout_blueprints)` populates `player.proc_registry`, mapping canonical proc names (e.g. `"Bloodletting"`, `"Raze"`, `"Languishing Lashes"`) to their exact runtime lockout effect name (`"Bloodletting_3"`, `"Raze_4"`) or `trigger_icd` source FQN, sharing the exact classification rules used by the Rotation Builder catalog.
   - For every blueprint in `loadout_blueprints`:
     - If `blueprint.type == "passive"`, applies its top-level `stat_changes` and persistent sub-effects as permanent `ActiveEffect` instances on `player` (`expires_at=None`) and calls `player.recalculate_stats()`.
     - Subscribes all event-bus triggers (`on_damage_dealt`, `on_ability_activate`, `on_enter_combat`, etc.) from passive branches into `sim.triggers`.
4. **Class Buffs & Operations Training Dummy Raid Debuffs**:
   - `apply_class_buffs()` (`class_buffs.py`) applies universal class buffs and the hidden permanent bonus (`+1%` accuracy, crit chance, and crit multiplier).
   - When `training_dummy_armor_debuff` is enabled, `load_training_dummy_armor_debuffs()` splits the game's `training_dummy_armor_debuff.json` blueprint into the **7 canonical SWTOR raid debuffs** on the `Dummy` target:
     1. **Sundered (Physical)**: `-20%` Armor Rating (`STAT_rtg_armor`)
     2. **Beat Down (Physical)**: `+5%` Melee Damage Taken (`stat_cbt_damage_taken_scale_channel_melee_modifier_percentage`)
     3. **Marked (Physical)**: `+5%` Ranged Damage Taken (`stat_cbt_damage_taken_scale_channel_ranged_modifier_percentage`)
     4. **Vulnerable (Force)**: `+5%` Force Damage Taken (`stat_cbt_damage_taken_scale_channel_force_modifier_percentage`)
     5. **Susceptible (Tech)**: `+5%` Tech Damage Taken (`stat_cbt_damage_taken_scale_channel_tech_modifier_percentage`)
     6. **Assailable (Mental)**: `+7%` Elemental & Internal Damage Taken (`stat_cbt_damage_taken_scale_type_elemental_modifier_percentage`, `stat_cbt_damage_taken_scale_type_internal_modifier_percentage`)
     7. **Overwhelmed (Mental)**: `+10%` AoE Damage Taken (`STAT_cbt_damage_received_modifier_percentage`, gated by `tag.abl.Attack.is_aoe` / `aoe_ability`)
5. **Pre-Combat & Initial Timeline Seeding**:
   - `prepare_tactical_swaps()` pre-hydrates any tacticals referenced by pre-combat steps so `swap_tactical()` can swap passives/effects cleanly before pull.
   - If pre-combat steps or `pull_conditions` are configured (`normalize_pre_combat`), `PreCombatRunner` (`events.py`) executes `ability`, `swap_tactical`, `wait`, and `wait_until` steps and enforces the pull gate (raising `PullConditionsNotMetError` if unmet after `pull_max_wait`) before calling `PreCombatRunner.finish()` to schedule the first `PlayerReady`. Otherwise, `PlayerReady(player, target)` is scheduled directly at `t = 0.0s`.
   - Schedules the first `ResourceTick(player)` at a random time within one tick interval (`ResourceTick.next_interval`: the pool's `regen_tick_base` / (1 + Alacrity)).

---

## 4. Phase 3: Discrete-Event Engine & Timeline Events

### `SimulationEngine` (`src/swtorsim/engine.py`)

`SimulationEngine` maintains:
- `current_time: float` (starts at `0.0`)
- `event_queue: list[tuple[float, Event]]` (managed via `heapq.heappush` / `heapq.heappop`)
- `tracker: Metrics`
- `triggers: TriggerManager`

Events are ordered by `(timestamp, _queue_order(event), sequence_number)`. With `enable_frame_timing` on (the default), `_queue_order` orders events at the same timestamp by their exact due time (`Event.exact_due`, before rounding up to the 0.1 s step), then `Event.same_due_rank` (ticks, other events, expiries and timers); ties preserve scheduling order.

`run_timed(duration, target)` loops while `event_queue` is non-empty (measuring fight duration from `time_origin()`, i.e. `T0` = combat start (first damage or first lasting debuff-slot effect on the dummy), so pre-combat steps have negative `relative_time()` and do not count against `duration`):
1. Pops `(timestamp, event)`.
2. Stops if `timestamp > _stop_time` (where `_stop_time` is anchored to `T0 + duration` once combat starts) or `target.hp <= 0`.
3. Advances `self.current_time = timestamp` and calls `event.resolve(self)`.
4. After the loop terminates, calls `self.tracker.finalize(self.current_time)` to close out any buffs/debuffs still active at the end of the fight.

### Event Catalog (`src/swtorsim/events.py`)

| Event Class | Triggered / Scheduled By | Resolution Behavior |
| :--- | :--- | :--- |
| **`PreCombatEvent`** | `PreCombatRunner` (`setup.py` / `events.py`) | Advances pre-combat `ability`, `swap_tactical`, `wait`, and `wait_until` steps and checks `pull_conditions`. Once complete, `PreCombatRunner.finish()` schedules the first `PlayerReady`. |
| **`PlayerReady`** | `prepare_simulation` (`t=0`), `PreCombatRunner.finish`, `schedule_next_decision`, or self-retry (`+0.1s`) | Calls `player.rotation.evaluate(player, target, sim)` (evaluating Opener, Loop, and loop-only `weave` steps). If an ability acted, hands off to `schedule_next_decision`: the GCD end (`player.next_gcd`), earlier by the next step's lead time when that step casts an off-GCD ability; cast and channel ends hand off too, and a step with a `clip` policy wakes when its clip window opens (`Rotation.next_clip_wake`). If blocked, waits for the GCD end or retries in `+0.1s`. |
| **`AbilityCast`** | Queued cast helper | Calls `Ability.cast(ability, source, target, sim)`. |
| **`CastFinishEvent`** | `Ability.cast` (when `activation.type == "cast"` and `duration > 0`) | Verifies `caster.active_cast is self.ability`, clears casting state, executes all `entry_effect_ids`, dispatches `on_ability_post_activate`, and calls `schedule_next_decision()` (resuming `PreCombatRunner` or scheduling `PlayerReady`). |
| **`ChannelEffectTick`** | `Ability._start_channel` (for each passive "during channel" effect with a tick interval) and self-rescheduling | One tick of the channel's own effect on the channel's clock: runs that effect's `on_tick` branches against the channel's target while the effect is on its holder and the channel is active. The channel itself does not tick. |
| **`ChannelEndEvent`** | `Ability._start_channel` | The channel's time is up: runs a tick that is due now, then ends the channel through `abilities.py :: finish_channel` (dispatches `on_channeling_ended` with `is_successful: True`, removes the channel's passive effects, schedules the next decision). |
| **`ProjectileImpactEvent`** | `handle_invoke_projectile` (`abilities.py`) | Fires when a distance-based or fixed-time projectile reaches the target, executing `on_travel_complete` branches on the parent `Effect`. |
| **`DelayedBranchEvent`** | `Effect.schedule_timer_branches` (`on_timer_expired` of an instant effect) | Executes a delayed branch at `current_time + delay`. A timed effect's `on_timer_expired` branches run instead from its own `EffectExpire` / last `DotTick` (`run_timer_expired_branches`). |
| **`DamageHit`** | `handle_damage_action` (`abilities.py`) | Calls `calculate_hit(source, target, action_with_ctx)`, dispatches `on_pre_damage_dealt` / `on_pre_damage_taken`, resolves `ApplyDamageLand`, breaks stealth if non-periodic, and dispatches `on_damage_dealt` / `on_damage_taken`. |
| **`ApplyDamageLand`** | `DamageHit.resolve` | Logs damage into `sim.tracker`, subtracts `final_damage` from `target.hp`, and if `target.hp <= 0` marks target dead and dispatches `on_pre_death`, `on_death`, and `on_kill`. |
| **`DotTick`** | `Entity.apply_effect` (when `tick_interval > 0`) and self-rescheduling | Verifies the effect instance hasn't expired or been overwritten, computes `current_tick` and `stack_multiplier`, executes `on_tick` branches on the `Effect`, decrements `ticks_remaining`, and either reschedules at `+tick_interval` or cleans up the expired DoT/HoT. |
| **`EffectExpire`** | `Entity.apply_effect`, `handle_reset_timer`, `handle_modify_active_duration` | Verifies `entity.effects.get(effect_name) is self.instance_ref`, executes `on_pre_remove` branches once (`ActiveEffect.pre_remove_fired`), and removes the effect via `entity.cleanup_expired_effects()`. (Early removal via `remove_effect_firing_pre_remove` uses the same guard.) |
| **`ChargeRestoreEvent`** | `Ability.apply_cooldown_locks` / `Ability.restore_charge` | Restores 1 ability charge when `ability.active_charge_event is self`, rescheduling itself if `charges < max_charges`. |
| **`ResourceTick`** | `prepare_simulation` (random `t` within one interval) and self-rescheduling | Ticks passive regeneration on `player.resource` for the pool's `regen_tick_base` (1.0 s for every pool) and schedules the next tick in `regen_tick_base / (1 + Alacrity)` s, Alacrity read at each tick. |
| **`ResourceGainEvent`** | `handle_resource_gain_action` (with `delay > 0`) | Calls `player.resource.generate(amount)`. |
| **`IncomingAttack`** | Combat start (when `incoming_attack_interval > 0`) and self-rescheduling | Dispatches `on_pre_damage_taken` and `on_damage_taken` on the player for a 0-damage AoE melee swing (with optional temporary `effResultParry` / `effResultGlance` result from `incoming_attack_result`), then reschedules at `+interval`. |

---

## 5. Phase 4: Ability Execution & Action Dispatch (`src/swtorsim/abilities.py`)

### 5.1 `Ability.cast(caster, target, sim)`

When a rotation step invokes `ability.cast(caster, target, sim)`:

1. **Pre-Checks (`can_cast`)**:
   - Rejects while a cast bar or channel is running (`active_cast` / `active_channel`), unless called with `allow_clip=True` (only a rotation step whose `clip` policy allows it passes this; see `engine_mechanics.md` section 5.3).
   - If `triggers_gcd` is `True`, verifies `sim.current_time >= caster.next_gcd`.
   - For multi-charge abilities (`max_charges`), checks `charges >= 1`; for standard abilities, checks `sim.current_time >= caster.cooldowns.get(name, 0.0)`.
   - Computes modified resource cost via `caster.calculate_resource_cost(name, energy_cost, apply=False)` and checks `caster.resource.can_afford(cost)`.
   - Evaluates top-level ability `conditions` via `validate_all()`.
2. **Channel Clipping**:
   - Only with `allow_clip=True`: a running channel is ended through `finish_channel` (dispatches `on_channeling_ended` with `is_successful: False`, then removes channel-bound effects, so the channel's own effect 1 still hears its interruption); a running cast bar is cancelled (no cost, no effects, no refund). Without `allow_clip` the rotation never clips. With step timing, a clip from one step before the channel's last tick's step fires that tick first (the early end, `finish_channel(..., pull_last_tick=True)`), and rotations pass `allow_clip` for on-GCD steps from that moment (`rotation.py :: early_end_open`).
3. **Resource Spend & Cooldown / GCD Locks**:
   - Deducts `final_spend` (consuming single-use cost-reduction buffs when `apply=True`).
   - Calls `apply_cooldown_locks(caster, sim)` to update `caster.next_gcd` (if `triggers_gcd`) and either lock `caster.cooldowns[name]` or consume a charge and schedule `ChargeRestoreEvent`.
4. **Pre-Activation Trigger & Combat State**:
   - Dispatches `on_ability_activate` on `sim.triggers`.
   - Determines if the ability is aggressive (`tag.abl.utility.aggressive_action`, `is_basic_attack`, or has attack branches). Aggressive abilities break stealth (an instant or 0 s cast after its entry effects, so its branches see the stealth it was pressed from), put the caster in combat (dispatching `on_enter_combat` on initial entry), and target the enemy `Dummy`; non-aggressive abilities default their initial target to `caster`.
5. **Activation Routing**:
   - **Channeled (`activation.type == "channel"`)**: Calls `_start_channel()`, creating an `ActiveChannel`, executing `entry_effect_ids` immediately for the initial impact, scheduling a `ChannelEffectTick` for each ticking channel effect and the `ChannelEndEvent`, then dispatches `on_ability_post_activate`.
   - **Cast-Time (`activation.type == "cast"` with `scaled_cast_time > 0`)**: Sets `caster.is_casting = True` and schedules `CastFinishEvent` at `current_time + scaled_cast_time`.
   - **Instant**: Dispatches `on_ability_post_activate` first, then executes all `entry_effect_ids` via `self.execute_effect()`.
   - **Cast reduced to 0s** (a cast ability whose scaled cast time is 0): executes the entry effects first, then dispatches `on_ability_post_activate` (the cast-finish order).

### 5.2 `Effect.execute` and `Branch.execute`

When an `Effect` executes:
- Resolves `target_overrides` (`caster`, `primary_target`, `aoe_sphere`, `aoe_cone`, `party_members`, `trigger_target`, `trigger_caster`).
- Validates effect-level `conditions` and checks target immunity (`effect_target.is_immune_to_effect(self)`).
- **Persistent Effects (`duration > 0` or `is_passive`)**:
  - Applies or refreshes the `ActiveEffect` on `effect_target` via `effect_target.apply_effect(sim, ability, self, caster)`.
  - Fires `on_refresh` (if refreshed) or `on_apply` (if newly applied) branches.
  - If stacks increased on refresh, fires the effect's own `on_stack_charge_increased` branches (not dispatched on `sim.triggers`).
  - Arms its `on_timer_expired` branches on the new instance (`ActiveEffect.timer_expired`); they run when that instance expires.
- **Instant Effects (`duration == 0` and not passive)**:
  - Executes all `on_apply` and untriggered branches immediately and schedules any `on_timer_expired` branches.

Inside `Branch.execute`:
- Evaluates branch `conditions` via `validate_all()`.
- Iterates through `self.actions`. Actions gated by `combat_math_only` or `results` (`HIT_RESULTS = {"effResultOk", "effResultGlance", "effResultCrit"}` or `FAIL_RESULTS = {"effResultMiss", "effResultImmune", "effResultResisted"}`) inspect the outcomes of prior `"damage"` actions in the same branch before running!
  - For example, secondary effects that require a critical hit (`results: ["effResultCrit"]`) only execute if the preceding damage action in the branch critically hit.

### 5.3 Action Handlers (`execute_single_action`)

| Action Type(s) | Handler Function | Description |
| :--- | :--- | :--- |
| `"damage"` | `handle_damage_action` | Rolls accuracy (`accuracy_roll`), splits dual-wield/flurry hits, and resolves or schedules `DamageHit`. Returns `_DamageActionResult(landed, crit=is_crit)`. |
| `"apply_effect"`, `"buff"`, `"debuff"`, `"dot"` | `handle_apply_effect` | Resolves a sub-effect by `effect_id` on the current or referenced ability and calls `Effect.execute()`. |
| `"resource_gain"`, `"energy_recovery"`, `"regen_force"`, `"regen_energy"`, `"restore_action_points"` | `handle_resource_gain_action` | Generates resource on `caster.resource` (scaling by `stack_multiplier` if `scales_with_stack_charge` is set). |
| `"spend_energy"`, `"spend_force"` | `handle_resource_spend_action` | Spends resource from `caster.resource`. |
| `"cooldown_mod"`, `"modify_cooldown"`, `"modify_recharge_time"` | `handle_cooldown_modification` | Modifies remaining cooldowns or active charge recharge timers on abilities matching FQN or tags (supports flat delta and percentage reduction). |
| `"grant_charge"`, `"modify_ability_stack_charge"` | `handle_restore_charge` | Grants ability charges (`restore_charge`) or consumes charges if negative. |
| `"modify_stack_charge"` | `handle_modify_stack_charge` | Adds or removes stacks (`ActiveEffect.modify_stacks`) on active effects matching tags or `owner_effect_key`. |
| `"set_effect_stack_charge"` | `handle_set_effect_stack_charge` | Sets exact stack count (`ActiveEffect.set_stacks`) on a target effect (applying the effect first if not yet active). |
| `"buff_remove"`, `"remove_effect"`, `"dispel"` | `handle_buff_remove_action` | Removes active effects matching name, FQN, or tags, firing their `on_pre_remove` branches first. |
| `"execute_ability"` | `handle_execute_ability` | Programmatically fires another ability's `entry_effect_ids` (used by proc-triggered abilities and talent hooks). |
| `"invoke_projectile"` | `handle_invoke_projectile` | Computes projectile flight time (fixed interval `"41"` for timed projectiles or `distance / (travel_speed * 10.0)`) and schedules `ProjectileImpactEvent`. |
| `"reset_timer"` | `handle_reset_timer` | Resets an active effect's `expires_at` and `ticks_remaining` back to full duration. |
| `"modify_active_duration"` | `handle_modify_active_duration` | Extends or shortens `expires_at` on active effects matching tags or `owner_effect_key`. |
| `"take_cover"`, `"take_portable_cover"`, `"leave_cover"` | `handle_take_cover`, `handle_leave_cover` | Toggles `actor.is_in_cover` / `actor.is_in_portable_cover`. |
| `"become_stealthed"` | `handle_become_stealthed` | Sets `actor.is_stealthed = True`. |
| `"enter_combat"`, `"exit_combat"` | `handle_enter_combat`, `handle_exit_combat` | Sets `actor.in_combat` and dispatches `on_enter_combat` / `on_exit_combat`. |
| `"ability_cancel"` | `handle_ability_cancel` | Cancels active cast or channel and cleans up channel-bound effects. |
| `"cooldown"` | `handle_cooldown_action` | Places the ability (or specified `ability_spec`) on cooldown. |
| `"global_cooldown"` | `handle_global_cooldown` | Locks `caster.next_gcd`. |
| `"grant_immunity"` | `handle_grant_immunity` | Registers immunity tags on the active effect or actor. |
| `"custom"` | `handle_custom_action` | Handles BioWare engine hooks such as `param1 == "6855115466292073041"` (triggers `param2` ability entry effects). |

---

## 6. Phase 5: Active Effects, Stacking, and Immunities (`src/swtorsim/effects.py`, `src/swtorsim/entities.py`)

When `Entity.apply_effect(sim, ability, effect_blueprint, caster)` is called:

1. **Alacrity & Duration Scaling**:
   - Unless `effect_blueprint.eff_ignore_alacrity` is `True`, both `duration` and `tick_interval` are scaled by `caster.scale_time_modifier()` (after applying any `STAT_cbt_effect_duration` / `STAT_cbt_effect_tick` modifiers on the caster).
2. **Refresh vs. New Application**:
   - Effects are keyed in `entity.effects` by `"<ability fqn>:<effect number>"`, so same-named effects from different abilities coexist; lookups by display name still work (first active match).
   - **If already active and unexpired**:
     - A new instance replaces the old one. Stacks: a stackable effect (`max > 1` and `initial < max`) gains one stack, capped at max; otherwise it resets to `max(old stacks, initial)`.
     - End time is the later of the old and the new one (a refresh never shortens an effect); a ticking effect keeps its first tick interval and restarts its tick phase. Full rules: `engine_mechanics.md` section 7.2.
   - **If newly applied**:
     - Extracts `Modifier` instances (`_effect_modifiers`) from `initializers` (`modify_stat`, `apply_conditional_stat_mod`, etc.) and untriggered/apply branches.
     - Extracts immunity tags (`grant_immunity`).
     - Instantiates `ActiveEffect` with `initial_stacks`, `max_stacks`, and `scales_with_stacks` (read from `stack_charge["scales_with_stack_charge"]`).
     - Subscribes any event-bus triggers (`on_damage_dealt`, `on_ability_activate`, etc.) on the effect's branches into `sim.triggers`, scoped to `owner_id = f"eff:{id(instance)}"`.
     - Schedules `EffectExpire` (if `duration > 0`) and `DotTick` (if `tick_interval > 0`).
   - Calls `self.recalculate_stats()` and logs effect application to `sim.tracker.log_effect_apply()`.
3. **Cleanup (`cleanup_expired_effects`)**:
   - Marks `eff.is_expired = True`, unsubscribes `f"eff:{id(eff)}"` from `sim.triggers`, logs removal to `sim.tracker.log_effect_remove()`, deletes the key from `self.effects`, and calls `self.recalculate_stats()`.

---

## 7. Phase 6: Reactive Proc Event Bus (`src/swtorsim/triggers.py`)

`TriggerManager` decouples event emitters (`DamageHit`, `Ability.cast`, `ApplyDamageLand`, `ActiveEffect`) from reactive listeners (talents, tacticals, legendary implants, relics, and temporary buffs).

### Trigger Categories

1. **Lifecycle Triggers** (`_LIFECYCLE_TRIGGERS`: `on_apply`, `on_refresh`, `on_tick`, `on_stack_charge_increased`, `on_stack_charge_decreased`):
   - Handled directly on the `Effect` blueprint via `Effect.execute_triggered_branches()` when the effect is applied, refreshed, ticked, or stack-adjusted.
2. **Caster-Match Event Bus Triggers** (`_CASTER_MATCH_TRIGGERS`: `on_damage_dealt`, `on_pre_damage_dealt`, `on_healing_dealt`, `on_pre_healing_dealt`, `on_kill`, `on_effect_applied`, `on_ability_activate`, `on_channeling_ended`):
   - Require `context["caster"] is listener["caster"]`.
3. **Target-Match Event Bus Triggers** (`_TARGET_MATCH_TRIGGERS`: `on_damage_taken`, `on_pre_damage_taken`, `on_healing_taken`, `on_pre_healing_taken`, `on_death`, `on_pre_death`, `on_effect_received`):
   - Require `context["target"] is listener["target"]`.

### Filtering & Rate-Limiting (`dispatch`)

When `sim.triggers.dispatch(event_name, sim, context)` is called, each listener (a snapshot taken when the dispatch starts, in subscription order, then any subscribed during the dispatch: `TriggerManager._dispatch_order`) passes these checks in order; full rules in [`engine_mechanics.md`](engine_mechanics.md) section 11.2:
1. **Actor match**: caster or target according to the trigger category, plus `from_actor` / `to_actor`.
2. **Excluded tags** (any match rejects), then **flags** (`is_successful`, `include_effect_refreshes`), then **required tags** (any match passes).
3. **Crit result**: a trigger requiring `effResultCrit` needs `context["is_crit"]`.
4. **Ability spec** (stem matching per `is_stem_matching_enabled()`), **damage type** (0 or 5 = any), **spell type** (1 = any) and **weapon mode** (1 = any; 2 melee weapon hits only; 3 ranged weapon hits only; periodic hits never match 2 or 3).
5. **Else gate** (`run_if_none_ran` against branches of the same owner that already ran on this event), then the **same-activation rule** for `on_ability_post_activate`.
6. **Rate limit (ICD)**: `(interval_61 + stat 229 mods) / (1 + total Alacrity)`, unrounded. Rotation conditions (`check_proc_cooldown_above`) read remaining ICDs through `TriggerManager.get_remaining_icd`.
7. **Proc chance**: `proc_chance_percent + stat 228 mods x 100`, capped to [0, 100] (`effective_proc_chance`); at 100 no random number is drawn.
8. **Run the branch** with the listener's caster and the owner as default target. The ICD is locked **before** the branch runs (its own damage cannot re-fire it) and released if the branch did not run.

---

## 8. Phase 7: Resource Pools (`src/swtorsim/resources.py`)

All class primary resources inherit from `ResourcePool` and implement a unified interface (`can_afford`, `spend`, `generate`, `tick_passive_regen`):

| Pool Class | Classes / Combat Styles | Range | Regeneration / Mechanics |
| :--- | :--- | :--- | :--- |
| **`StandardPool`** | Sorcerer / Sage, Assassin / Shadow (`Force`, max 100 by default; stat 10 raises it) | starts full | Flat base regeneration (`8.0/s` default), with regen modifiers, times `(1 + Alacrity stat)`. |
| **`EnergyPool`** | Operative / Scoundrel, Sniper / Gunslinger (`Energy`, max 100) | starts full | Tiered regeneration brackets: `>= 60` Energy = `5.0/s`; `20..59` Energy = `3.0/s`; `< 20` Energy = `2.0/s`, with regen modifiers, times `(1 + Alacrity stat)`. |
| **`HeatPool`** | Mercenary / Commando, Powertech / Vanguard (`Heat`, max 100) | `0` -> `100` *(inverted)* | Starts at `0` Heat. `spend()` **adds** Heat; `generate()` **vents** (subtracts) Heat. Tiered venting brackets: `< 40` Heat = `5.0/s`; `40..79` Heat = `3.0/s`; `>= 80` Heat = `2.0/s`. |
| **`BuilderPool`** | Marauder / Sentinel, Juggernaut / Guardian (`Rage` / `Focus`, max 12) | `0` -> `12` | Starts at `0`. No passive regeneration in combat (`base_regen = 0.0`); built and spent strictly by abilities and procs. |

---

## 9. Phase 8: Telemetry & Dual-Runtime Execution

- **Single-Run Mode (`Tester.run_test`)**: Runs one fight on the main thread with `verbose=True`, printing a chronological combat log and calling `Metrics.print_metrics()` for overall DPS, execute-phase (`<30% HP`) DPS, and buff/debuff uptime tables.
- **Native Monte Carlo Mode (`Tester.run_monte_carlo`)**: Uses `multiprocessing.Pool(processes=cpu_count())` to execute `iterations` silent worker fights in parallel, aggregating macro ability breakdowns, execute-phase breakdowns, and generating `figures/dps_distribution_histogram.png`.
- **Browser WebAssembly Mode (`pyodide_bridge.py` + `tools/web/sim_worker.js` / `tools/web/pyodide_client.js`)**: Spawns browser Web Workers (sized from `navigator.hardwareConcurrency`), each running an isolated Pyodide runtime that unpacks `swtorsim_assets.zip` (built by `tools/bundle_pyodide_assets.py :: build_asset_bundle`) into `/home/pyodide/SwtorSim`, streaming batch results back to the browser UI with no server. Release build and testing: [`pyodide_web_release.md`](pyodide_web_release.md).
