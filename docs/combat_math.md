# SwtorSim Combat Math Reference

> **Status.** Parts of this file predate later changes. The code is authoritative (the formulas are frozen, `AGENTS.md` rule 1), and [`engine_mechanics.md`](engine_mechanics.md) section 10 holds the current summary with its evidence. Sections 2.1, 3, 4, 5.2 and 7 were brought in line on 2026-12-02.

This document details the exact mathematical formulas implemented across [`combat_math.py`](../src/swtorsim/combat_math.py), [`combat_curves.py`](../src/swtorsim/combat_curves.py), [`entities.py`](../src/swtorsim/entities.py), and [`class_buffs.py`](../src/swtorsim/class_buffs.py).

---

## 1. Hit Resolution Pipeline Overview

Every damaging action resolves through [`calculate_hit(caster, target, action_data)`](../src/swtorsim/combat_math.py):

$$\text{Base Damage} \xrightarrow{\text{Mitigation}} \text{Post-Mitigation} \xrightarrow{\times \prod_{b} (1 + B_b)} \text{Post-Modifier} \xrightarrow{\text{Crit / Supercrit}} \lfloor \text{Final Damage} \rfloor$$

1. **Accuracy Roll** ([`accuracy_roll`](../src/swtorsim/combat_math.py)): Evaluated in `handle_damage_action` before `DamageHit` is created.
2. **Modifier Collection** ([`handle_modifiers`](../src/swtorsim/combat_math.py)): Evaluates all active buffs on the caster and debuffs on the target, sorting damage modifiers into **6 multiplicative buckets** and accumulating `bonus_crit_chance`, `bonus_crit_modifier`, `bonus_armor_pen`, and `base_weapon_damage_modifier`.
3. **Base Damage** ([`calculate_base_damage`](../src/swtorsim/combat_math.py)): Computes raw pre-mitigation ability damage from `StandardDamage` (`20125.0` at Level 80), `Bonus Damage`, weapon damage ranges, off-hand penalties, and flurry hit splitting.
4. **Armor Mitigation** ([`handle_mitigation`](../src/swtorsim/combat_math.py)): Reduces Kinetic (`1`) and Energy (`2`) damage by the target's effective armor damage reduction (after Sundered and caster Armor Penetration). Elemental (`3`) and Internal (`4`) bypass armor completely.
5. **Bucket Multiplication**: Multiplies `post_mit_damage` by `modifiers['total_multiplier']`.
6. **Critical & Supercrit Resolution** ([`calculate_crit`](../src/swtorsim/combat_math.py)): Rolls against effective critical chance, applies critical multiplier (including supercrit overflow when `crit_chance > 1.0`), and truncates to `int`.

---

## 2. Character Stat Recalculation & Diminishing Returns

### 2.1 Class Buffs & Companion Bonuses (`src/swtorsim/class_buffs.py`)

During setup, [`apply_class_buffs()`](../src/swtorsim/class_buffs.py) gives every player, whatever their class:

1. **The four class buffs**: Unnatural Might, Mark of Power, Coordination and Hunter's Boon, built from their extracted `*_passive` blueprints (`CLASS_BUFF_SOURCES`), so their stat values come from the game data. Legacy unlocks are assumed; a buff the player already has (or its mirror from the other faction) is skipped.
2. **A hidden permanent bonus**: `+1%` Accuracy, `+1%` Critical Chance and `+1%` Critical Multiplier (`HIDDEN_BONUSES`). There is no hidden Alacrity or Endurance bonus.

### 2.2 Diminishing Returns Equation (`src/swtorsim/combat_curves.py`)

SWTOR converts combat ratings (`Critical Rating`, `Alacrity Rating`, `Accuracy Rating`) into decimal percentage bonuses using an exponential diminishing returns formula ([`calc_dr`](../src/swtorsim/combat_curves.py)):

$$f(R) = C \cdot \left(1 - \left(1 - \frac{1}{100 \cdot C}\right)^{\frac{R}{L \cdot D}}\right)$$

where:
- $R$ is the raw rating (`rating`),
- $L$ is the character level (`80` on Live, `85` on PTS),
- $C$ (`Cap`) and $D$ (`Divisor`) are extracted directly from `modDerivedStatMappingList` and `dcvCombatSystemsPerLevelPrototype` in [`combat_curves.json`](../data/extractor/combat_curves.json).

#### Derived Rating Curves (`combat_curves.py`)

| Derived Stat | Function | Cap ($C$) | Level 80 Effective Divisor ($80 \cdot D$) | Base Ungeared Offset |
| :--- | :--- | :--- | :--- | :--- |
| **Mastery -> Crit Chance** | [`mastery_crit_chance`](../src/swtorsim/combat_curves.py) | `0.20` (20%) | `43459.40` | `+0.05` (5% base crit) |
| **Crit Rating -> Crit Chance** | [`crit_rating_chance`](../src/swtorsim/combat_curves.py) | `0.30` (30%) | `19290.24` | `0.00` |
| **Crit Rating -> Crit Multiplier** | [`crit_rating_multiplier`](../src/swtorsim/combat_curves.py) | `0.30` (30%) | `19290.24` | `+0.50` (50% base surge) |
| **Alacrity Rating -> Alacrity %** | [`alacrity_pct`](../src/swtorsim/combat_curves.py) | `0.30` (30%) | `25720.32` | `0.00` |
| **Accuracy Rating -> Accuracy %** | [`accuracy_pct`](../src/swtorsim/combat_curves.py) | `0.30` (30%) | `25720.32` | `+1.00` (100% base accuracy) |

### 2.3 Bonus Damage Derivation (`Player.recalculate_stats`)

In [`Player.recalculate_stats()`](../src/swtorsim/entities.py):

1. **Effective Mastery & Power**:
   $$\text{Mastery} = (\text{RawMastery} + \Delta\text{Mastery}_{\text{flat}}) \times (1 + \Delta\text{Mastery}_{\%})$$
   $$\text{Power} = (\text{RawPower} + \Delta\text{Power}_{\text{flat}}) \times (1 + \Delta\text{Power}_{\%})$$

2. **Melee / Ranged Bonus Damage**:
   $$\text{BonusDamage}_{\text{M/R}} = \left(0.20 \cdot \text{Mastery} + 0.23 \cdot \text{Power} + \Delta\text{Bonus}_{\text{M/R, flat}}\right) \times \left(1 + \Delta\text{Bonus}_{\text{M/R, }\%}\right)$$

3. **Force / Tech Bonus Damage**:
   $$\text{BonusDamage}_{\text{F/T}} = \left(0.20 \cdot \text{Mastery} + 0.23 \cdot (\text{Power} + \text{FT}_{\text{MH}} + \text{FT}_{\text{OH}}) + \Delta\text{Bonus}_{\text{F/T, flat}}\right) \times \left(1 + \Delta\text{Bonus}_{\text{F/T, }\%}\right)$$
   where $\text{FT}_{\text{MH}}$ (`Force/Tech Bonus`) and $\text{FT}_{\text{OH}}$ (`Offhand Force/Tech Bonus`) are the Force/Tech power ratings on the equipped main-hand and off-hand items.

---

## 3. Alacrity, Time Scaling, and GCD Rounding

[`Player.scale_time_modifier(base_duration)`](../src/swtorsim/entities.py) scales durations inversely with total Alacrity:

$$T_{\text{scaled}} = \frac{T_{\text{base}}}{1 + \text{Alacrity}}$$

- **Global Cooldown (GCD)** ([`Player.calculate_gcd`](../src/swtorsim/entities.py)):
  `(base x (1 + %mods) + flat mods) / (1 + Alacrity + instant-reduction bonus)` (stat 66 mods, stat 274 bonus), **rounded up** to the next tenth of a second:
  $$\text{GCD} = \frac{\lceil \mathrm{round}(T_{\text{scaled}} \times 10,\ 6) \rceil}{10}$$
  A cast turned instant can get a second division by `(1 + cast-speed bonus 256)`; see `engine_mechanics.md` section 6.4. For a standard `1.5s` base GCD:
  - `7.1429%` Alacrity reaches the **`1.4s` GCD** tier (`1.5 / 1.071429 = 1.400s`).
  - `15.3846%` Alacrity reaches the **`1.3s` GCD** tier (`1.5 / 1.153846 = 1.300s`).
- **Ability Cooldowns, Cast Times, Channel Durations, and DoT Intervals**:
  - Scaled continuously by `1 / (1 + Alacrity)` (unless `abl_ignore_alacrity` or `eff_ignore_alacrity` is `True`), after applying any ability-specific flat or percentage modifiers (`STAT_cbt_cooldown`, `STAT_cbt_activation_time`, `STAT_cbt_channel_duration`, `STAT_cbt_effect_duration`, `STAT_cbt_effect_tick`).

---

## 4. Accuracy & Defense Roll

Before a `"damage"` action creates a `DamageHit` event, [`accuracy_roll(caster, target, attack_type, is_offhand)`](../src/swtorsim/combat_math.py) determines whether the strike lands:

$$\text{HitChance} = \text{Accuracy}_{\text{caster}} - \text{Defense}_{\text{target}}$$

- Operations Training Dummies have `defense_chance = 0.10` (`10%`).
- Therefore, **`1.10` (`110%`) Accuracy** guarantees `100%` hit rate on main-hand and Force/Tech attacks (`1.10 - 0.10 = 1.00`).
- Dual-wield off-hand weapon attacks use a base accuracy of `0.77` instead of `1.0` (`Off Accuracy` in `Player.recalculate_stats`), plus stat `126` (dual-wield accuracy).

---

## 5. Base Damage Calculation (`calculate_base_damage`)

[`calculate_base_damage(caster, action_data, attack_type, modifiers)`](../src/swtorsim/combat_math.py) computes pre-mitigation damage using the level-indexed `StandardHealth` / `StandardDamage` constant (`20,125.0` at Level 80; `36,245.0` at Level 85):

### 5.1 Force (`3`) & Tech (`4`) Attacks

$$\text{MinBase} = \text{SHP}_{\min} \times \text{StandardDamage} + \text{Coefficient} \times \text{BonusDamage}_{\text{F/T}}$$
$$\text{MaxBase} = \text{SHP}_{\max} \times \text{StandardDamage} + \text{Coefficient} \times \text{BonusDamage}_{\text{F/T}}$$

A uniform random value is rolled in $[\text{MinBase}, \text{MaxBase}]$, then multiplied by $(1 + \text{amount\_modifier\_percent})$.

### 5.2 Melee (`1`) & Ranged (`2`) Weapon Attacks

Weapon damage rolls uniformly between `Weapon Damage Min` and `Weapon Damage Max` (scaled by `1 + base_weapon_damage_modifier`, GOM Stat `413`):

$$\text{WeaponRoll}_{\text{MH}} = \mathcal{U}(\text{WepMin}_{\text{MH}}, \text{WepMax}_{\text{MH}}) \times (1 + \Delta\text{WepDmg}_{\%})$$

$$\text{Base}_{\text{MH}} = \text{WeaponRoll}_{\text{MH}} \times (1 + \text{AMP}) + \text{SHP} \times \text{StandardDamage} + \text{Coefficient} \times \text{BonusDamage}_{\text{M/R}}$$

- **Dual-Wield Off-Hand Hit (`use_offhand = True`)**:
  Only the off-hand **weapon damage** is scaled, by `0.25 + stat 127` (Dual Wield Mastery); bonus damage and standard health are not:
  $$\text{WeaponRoll}_{\text{OH}} = \mathcal{U}(\text{WepMin}_{\text{OH}}, \text{WepMax}_{\text{OH}}) \times (0.25 + \text{stat}_{127}) \times (1 + \Delta\text{WepDmg}_{\%})$$
  $$\text{Base}_{\text{OH}} = \text{WeaponRoll}_{\text{OH}} \times (1 + \text{AMP}) + \text{SHP} \times \text{StandardDamage} + \text{Coefficient} \times \text{BonusDamage}_{\text{M/R}}$$
- **Flurry / Multi-Strike Splitting (`hit_split`)**:
  When a single GOM damage action represents a multi-hit flurry (`flurry_M` tag) or a dual-wield strike split across main-hand and off-hand (`handle_damage_action`), `hit_split` divides the per-strike damage proportionally (and `scales_with_stack_charge` multiplies by `stack_multiplier`).

---

## 6. Armor Mitigation (`handle_mitigation`)

[`handle_mitigation(caster, target, base_damage, damage_type, modifiers)`](../src/swtorsim/combat_math.py) applies armor reduction:

- **Elemental (`3`) and Internal (`4`)**: Ignore armor completely ($\text{Mitigation} = 0$).
- **Kinetic (`1`) and Energy (`2`)**:
  1. Target effective armor rating (`Dummy.get_effective_armor()`):
     $$\text{Armor}_{\text{target}} = \text{BaseArmor} \times (1 + \Delta\text{Armor}_{\text{debuffs}})$$
     With *Sundered* (`-20%`), a Level 80 boss's `11,049` base armor drops to `11049 * 0.80 = 8839.2`.
  2. Caster armor penetration (`bonus_armor_pen`, GOM Stat `166`) reduces the target's effective armor further:
     $$\text{Armor}_{\text{final}} = \max\left(0,\; \text{Armor}_{\text{target}} \times (1 - \text{ArmorPen}_{\text{caster}})\right)$$
  3. Damage Reduction (`DR`) from [`armor_constants(level)`](../src/swtorsim/combat_curves.py) (`multiplier = 199.9` and `additive = 8000.0` at Level 80):
     $$\text{DR} = \frac{\text{Armor}_{\text{final}}}{\text{Armor}_{\text{final}} + L \cdot 199.9 + 8000.0}$$
  4. Post-mitigation damage:
     $$\text{PostMitDamage} = \text{BaseDamage} \times (1 - \text{DR})$$

---

## 7. The 6 Multiplicative Damage Buckets (`handle_modifiers`)

SWTOR groups damage-increasing buffs and target vulnerability debuffs into **6 distinct buckets** ([`combat_math.py`](../src/swtorsim/combat_math.py)). Modifiers **within** the same bucket sum additively, and the resulting bucket totals multiply together:

$$\text{TotalMultiplier} = \prod_{k \in \text{Buckets}} \left(1 + \sum_{i \in k} m_i\right)$$

| # | Bucket Constant | Members (GOM stat IDs, from `_CASTER_DAMAGE_DISPATCH` / `_TARGET_DAMAGE_DISPATCH`) |
| :--- | :--- | :--- |
| **1** | `BUCKET_1` | Caster `79` (damage done %), `395` / `397` (energy / kinetic dealt), `407` / `409` (melee / Force channel dealt), `449`, `450`; target `370` / `376` (elemental / internal taken, *Assailable*), `382` / `384` / `386` / `388` (ranged / melee / Force / Tech taken: *Marked*, *Beat Down*, *Vulnerable*, *Susceptible*), `456`, `458`, `459`, `463`. |
| **2** | `BUCKET_2` | Target `46` (damage received %, e.g. *Overwhelmed* on AoE). |
| **3** | `BUCKET_3` | Caster `220` (target at or below 30% HP). |
| **4** | `BUCKET_4` | Caster `389` (target has an `accuracy_reduced` effect, *Torment*). |
| **5** | `BUCKET_5` | Caster `221` (target bleeding). |
| **6** | `BUCKET_6` | Caster `250` (target burning / on fire). |

Each assignment comes from an empirical test in [`modifier_bucketing_log.md`](modifier_bucketing_log.md). Stat `78` (flat damage done) is a verified no-op. Any other damage stat listed in the dispatch tables without a verified bucket stops the run with a fatal error when it matches a hit, instead of guessing.

---

## 8. Critical Hit & Supercrit Resolution (`calculate_crit`)

> [!IMPORTANT]
> Per `AGENTS.md` Rule 1, the critical damage multiplier formula in [`calculate_crit()`](../src/swtorsim/combat_math.py) is calibrated strictly against live SWTOR combat logs and must **never** be altered.

1. **Effective Critical Chance**:
   $$\text{CritChance} = \text{BaseCrit}_{\text{caster}} + \Delta\text{CritChance}_{\text{modifiers}}$$

2. **Effective Critical Bonus (Surge)**:
   $$\text{Surge} = \text{BaseSurge}_{\text{caster}} + \Delta\text{Surge}_{\text{modifiers}}$$

3. **Supercrit Overflow (`Autocrit`)**:
   In SWTOR, when an ability's effective critical chance exceeds `1.0` (`100%`, e.g. via an autocrit buff), the excess critical chance above `1.0` converts into additional critical damage scaled by the player's Surge:
   $$\text{AutocritBonus} = \begin{cases} (\text{CritChance} - 1.0) \times \text{Surge} & \text{if } \text{CritChance} \ge 1.0 \\ 0.0 & \text{otherwise} \end{cases}$$

4. **Final Critical Damage**:
   If the roll $\mathcal{U}(0, 1) \le \text{CritChance}$:
   $$\text{FinalDamage} = \lfloor \text{PostModDamage} \times \left(1.0 + \text{Surge} + \text{AutocritBonus}\right) \rfloor$$
   Otherwise (non-crit):
   $$\text{FinalDamage} = \lfloor \text{PostModDamage} \rfloor$$

---

## 9. Healing and Absorbs (`healing_math.py`)

Heals are calculated by `events.py :: HealHit`, absorb bubbles by `effects.py :: ActiveEffect.absorb_pool`. User tests are from 2026-12-26 at level 85.

```
bonus healing = (0.14 x Mastery + 0.17 x (Power + Force/Tech Power) + flat) x (1 + healing power %)
heal          = (share x standard healing + coefficient x bonus healing) x done x received
max-health heal = share x max health x done x received
done          = 1 + all healing done bonuses
received      = (1 + all healing received bonuses + 0.01 on players) x (1 - reductions)
absorb        = share x standard healing + coefficient x bonus healing
leech         = damage dealt x (own share + fixed bonuses) x (1 + percent bonuses)
```

- **Standard healing** is `cbtStandardHealing` (140,160 at level 85), not the damage table, although the data calls the share `standard_health_percent` for both. **[log]** Supercommando's tooltip: 21.032705 x 140,160 = 2,947,944.
- **Bonus healing** **[log]**: a sheet with 13,382 Mastery (5% buff included), 10,464 Power and 4,666 Force Power shows 4,668. The 5% healing power (stats 218 / 219) sits in one of the four class buff effects only **[data]**. One gear set checked.
- **Heal size** **[log]**: with that sheet a Revivification tick on a companion is 1,868. Amounts are rounded down.
- **+1% on every player** **[log]**: 1,886 on the player; Thirst for Rage is 1.010% of max health in most of about 4,200 heals. Healers' ticks are the same size on themselves and on others. It adds to other bonuses: with Invigorated (3%) the result is 1.04, not 1.0403 (3,807 pairs of heals of one healer seconds apart, median ratio 1.02972; adding gives 1.02970, multiplying 1.03). It does not add to a reduction: with 20% less healing received the result is 0.808.
- **Share of max health** **[log]**: Vital Regulators (3%) on a Sniper with 646,193 max health is 19,579, exactly 0.03 x 646,193 x 1.01.
- **Heals stored as a share of max health** never crit (0 of 1,903) and ignore the coefficient stored next to them **[log]**.
- **Healing done (83) and received (44)** multiply each other. Several bonuses of the same stat are added **[log]**: Mercenary heals with two or more at once fit adding about 7 times as often as multiplying. Example, Kolto Pods at 7,648 bonus healing: 2,642 with Combat Support Cylinder 3%, Peacekeeper 5%, Supercharge 1% and Bloodthirst 10%, and 2,731 when Supercharged Kolto Gas (5%) takes the place of Supercharge. Several reductions are added **[choice]**.
- **Compared with 21 logs, 20 of them raid logs with other healers, at level 85 (2026-12-27)** **[log]**, one bonus healing value per healer, relic procs left out:
  - *Corruption* (7 healers): 7,021 of 7,869 ticks of Innervate, Revivification, Resurgence and Fueled Corruption are exact to the point. Rolled heals stay inside the range of the data: Roaming Mend 572 of 576, Rally 59 of 60, Dark Heal with Dark Concentration (+60%) 92 of 97, Volt Rush 234 of 236 with Energized Healing (+30% per stack) added to Energizing Speed (+10%).
  - *Bodyguard / Combat Medic* (6 healers): most ticks of Kolto Shell, Kolto Pods, Proactive Medicine and Progressive Scan carry exactly the talent bonuses of the data; about a quarter are off, not explained one by one. Kolto Missile 762 of 781 in range, Kolto Shot 362 of 381, Rapid Scan 84 of 86, Healing Scan 173 of 201.
  - Progressive Scan carries +10%, Peacekeeper's 5% and another 5%, which fits the SC-4 Treatment Scanner tactical; a log does not show tacticals.
  - *Medicine*: no healer in the level 85 logs. Three healers in level 80 logs fit: Tactical Advantage 5%, Tactical Medicine 3% and Regenerating Waves 20% are added too.
  - Crit heals of one Corruption healer have the same multiplier for every ability (1.63 to 1.72, by gear).
- **Crit** uses the same rule as damage (section 8) with the Force or Tech crit bonuses. Seen: 1.6285 times a normal tick, not compared with a sheet **[choice]**.
- **Leech** (`calculate_leech`): the own share is `health_steal_percent` on the damage action, the bonuses are stats 391 (fixed) and 392 (percent) **[data]**. Checked in 115 level 85 logs, about 56,000 hits **[log]**: Leeching Strike 100%, Death Field and Force in Balance 20%, Force Leech 70%, Dark Echo 10%, DoTs of Hatred, Madness and Serenity 10% (11% with Hungering Force), of Annihilation and Watchman 15%, Force Rend and Force Melt first hit 50%. The heal follows the damage of the hit, crits included, but is never marked as a crit itself, is rounded down, comes before the damage in the log and does not get the 1% of players. Healing received does not change it: all 6,320 leech heals under Invigorated (+3%) had the normal size **[log]**. A shield on the enemy lowers it: the heal is the share of the damage that got through, not of the full hit. An enemy's own shield roll (`-shield` in the log) does not: the logged damage is already reduced by it, and the heal is the full share of that number. This explains the smaller heals (about 2%, on Children of Nul, Proximity-Shielded Turret, Savrip Warchief, Kenox Oro and others) **[log]**. The training dummy has no shield, so the engine has nothing to subtract. Not checked: healing done bonuses, and Overcharge Saber's +50% for Hatred.
- **Absorbs in the engine:** a bubble counts at full size when it goes up, apart from heals and damage. The simulated incoming attacks on the player deal no damage and the ally is never hit, so nothing drains it and it ends by time only. Absorbs without a pool are not counted: Saber Ward (25% of each hit), Ballistic Dampers (30%), and the decoys of Chaff Flare and Diversion **[data]**. The relic "Absorb Shield" is not counted either: its pool is stored as a rating share (5.5), and how that becomes an amount is not known.
- **Absorbs** get no healing bonuses **[choice]**. Shields used up in raid logs fit the coefficient part.
