# Multi-Player & Group Simulation Architectural Roadmap

This document outlines the architectural changes, subsystems, and invariant checks required when extending `SwtorSim` from a single-player solo parse engine to support multiple players, group members, companions, and raid encounters.

---

## 1. Executive Summary & Design Invariants

In the current solo simulation engine:
* Only one `Player` and one `Dummy` exist.
* Party-wide effects resolve to `caster` (`[caster]`).
* Combat entry is 1-to-1 (`player -> dummy`).

When enabling multi-player / group simulation, abilities that target the party, buff allies, or check group conditions must scale from single-entity references to entity collections while preserving GOM blueprint semantics.

---

## 2. Checklist of Systems Requiring Adaptation

### A. Target Override Resolution (`src/swtorsim/abilities.py`)
- [ ] **Multi-Target Collection Returns**:
  - `_resolve_target_overrides` currently returns a single entity (`resolved`).
  - For group overrides (`party_members`, `allies_in_range`, `companion`), branches must be capable of iterating actions across multiple recipients:
    ```python
    # Target resolution multi-entity pattern:
    targets = _resolve_target_overrides_group(self.target_overrides, target, caster, context)
    for t in targets:
        # evaluate branch conditions & execute actions per target
    ```
- [ ] **Companion Resolution**:
  - Map `type: "companion"` to `caster.companion` if active; if absent or dismissed, omit from target list.
- [ ] **Smart / Priority Targeting**:
  - Implement smart heals (e.g. lowest health percentage party member within range).

### B. Condition Evaluation (`src/swtorsim/requirements.py`)
- [ ] **Target Identity (`is_target_caster`)**:
  - Must evaluate the actual recipient of the effect against the caster.
  - *Invariant Rule*: In ally-only buffs (e.g. `Entertainer`), `is_target_caster (negated=True)` must evaluate `recipient != caster`.
- [ ] **Group Membership Conditions (`is_party_member`, `is_friend`)**:
  - The data names no actor, so ask about the target. Replace the solo check (caster or ally) with membership verification in `caster.party` / `caster.allies`:
    ```python
    elif cond_type in ("is_party_member", "is_friend"):
        res = (target in getattr(caster, "party", [caster]))
    ```
- [ ] **Group Buff / Debuff Checks**:
  - Check whether another group member already has a non-stacking group aura or raid debuff (e.g., Bloodthirst / Inspiration lockout tags).

### C. Effect Lifecycle & Buff / Debuff Management (`src/swtorsim/effects.py`)
- [ ] **Multi-Target Effect Instances**:
  - Ensure `ActiveEffect` instances applied across party members maintain distinct `owner_id` identifiers (`f"{entity.id}:{effect_key}"`) so triggers do not cross-talk.
- [ ] **Stacking & Charge Scoping**:
  - Respect `is_per_caster`: If two players cast the same debuff on a boss, determine whether stacks are shared or tracked per caster.
  - Respect `is_multi_target`: Ensure consuming a charge on one target does not improperly decrement charges on other targets unless configured as a shared pool.

### D. Combat Lifecycle & Propagation (`src/swtorsim/abilities.py`, `src/swtorsim/entities.py`)
- [ ] **Group Combat Propagation**:
  - When one group member enters combat (`on_enter_combat`), propagate combat state to all connected group members or pet/companion entities within encounter range.
  - Ensure `on_exit_combat` only triggers when all threat drop conditions are met across the party (or for an individual using Combat Stealth).
- [ ] **Threat & Aggro Routing**:
  - Bosses in multi-player require threat tables (`Entity.threat_table`) tracking each player's generated threat.
  - Abilities with `threat_multiplier` or taunt actions (`action_type == "taunt"`) must switch the boss's `current_target` to the highest threat holder or taunting tank.

### E. Simulation Engine Event Heap (`src/swtorsim/engine.py`, `src/swtorsim/events.py`)
- [ ] **Independent Player Loops**:
  - Schedule individual `PlayerReady(player_i, target_i)` event chains for each party member on the shared `Simulation` timeline.
  - Each player calculates their own GCD, cast finish, channel ticks, and resource regeneration independently based on their own Alacrity rating.

### F. Telemetry & Telemetry Reporting (`src/swtorsim/metrics.py`)
- [ ] **Per-Actor Breakdown**:
  - Separate damage and healing metrics per player ID and ability FQN.
  - Track group buff uptime (e.g. uptime of Rallying Charge / Entertainer across all allies).

---

## 3. Case Studies: Target Override Behaviors

### Case 1: Ally-Only Buffs (e.g. `abl.itm.legendary.generic.healer.entertainer` - Entertainer Package)
* **Blueprint Architecture**:
  * Effect 1 (`on_enter_combat`): Target Override `party_members` -> Calls Effect 2.
  * Effect 2: Has condition `effCondition_IsTargetCaster` with `effParam_Negated: true` (`NOT is_target_caster`).
* **Behavior**:
  * In solo simulation: Resolves `party_members` to `caster`. Effect 2 condition fails on caster (`target is caster`), preventing self-buff and preventing accidental buffing of the enemy dummy.
  * In multi-player simulation: Iterates across `[player, ally_1, ally_2]`. Caster is rejected by condition; allies pass and receive +2% Mastery / +2% Endurance.

### Case 2: Group Heals (e.g. `abl.sith_warrior.skill.annihilation.berserk_juyo` / `zen_juyo`)
* **Blueprint Architecture**:
  * Effect 3: Target Override `party_members` -> Calls Effect 4 (heal).
  * Effect 4: Has NO `is_target_caster` condition.
* **Behavior**:
  * In solo simulation: Resolves `party_members` to `caster`, healing the player.
  * In multi-player simulation: Heals all group members (caster + allies).
