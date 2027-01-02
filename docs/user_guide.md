# SwtorSim User Guide

This guide covers how to configure, run, and customize simulations in **SwtorSim**, how to build character loadouts and priority rotations, and how to use the included analysis tools.

---

## 1. Running Simulations

> Activate the virtual environment first (see [Quickstart](../README.md#quickstart)).

SwtorSim provides three ways to run simulations:

### A. Local Web GUI Dashboard (Recommended)

Launch the interactive browser interface:

```bash
python main.py --web
```

- Starts a local multi-threaded HTTP server on `http://127.0.0.1:8787` (automatically increments the port if `8787` is busy) and opens your default web browser.
- **Features**:
  - **Environment Switcher**: **Live (8.0)** is selected. **PTS** is shown and cannot be selected.
  - **Loadout Configuration**: Pick Origin Story / Class, Discipline, Skill Tree Choices (with tier-by-tier visual icon cards), Tactical item, two Legendary Implants, and two Relics.
  - **Character Stats Editor**: Load or customize character stat profiles (`Mastery`, `Power`, `Critical Rating`, `Alacrity Rating`, `Accuracy Rating`, `Mainhand` / `Offhand` weapon damage).
  - **Simulation Settings**: Choose `TEST` (single verbose run with combat log and buff/debuff uptime table) or `MONTE_CARLO` (multi-core statistical run with DPS histogram and execute-phase breakdown), fight duration, dummy HP, combat distance, and engine toggles.
  - **Compare rotations** (optional): a switch that works in TEST, BATCH and HP RANGE. Add up to three more rotations of the discipline; they run with the same setup and seeds. The *Rotations & HP Range* tab shows the DPS of each and, per ability, the DPS and casts per minute gained or lost against the selected rotation. A lead smaller than the random spread reads "Too close to call"; single TEST fights can be decided by luck.
  - **Boss HP range** (optional): pick the *HP RANGE* mode (next to TEST and BATCH) to run a batch at several HP values, for example 5M to 10M in steps of 0.25M, with or without Compare. The *Rotations & HP Range* tab shows DPS at each HP and the average over the range. Kill time decides whether the last burst fits, so one HP value can favor the wrong rotation.
  - Compare and HP RANGE start at 20 fights per batch and keep their own count, so the one of a normal batch does not change. The number of fights is shown before you start.
  - **Self-healing**: the *Self-Healing / s* tile and the *Healing* tab show how much you heal yourself: leech, heals that are a share of your max health, and normal heals. It is what you would heal if you were always hurt; overhealing is not taken off and heals from other players are not included. *Your max health* (Engine Mechanics & Toggles) sizes the heals that are a share of it and never changes your damage. In a single run the combat log lists every heal (filter *Heals*).
  - **Absorbs**: the *Healing* tab also lists your absorb shields, such as Static Barrier or Shield Probe: absorb per second, size, how many, and how many were replaced by a new one while still up. It is the most they could absorb if every one were used up, and it is never added to healing. Abilities that absorb a share of each hit (Saber Ward) are not included. The combat log has its own *Absorbs* filter.
  - **Integrated Rotation Builder**: Switch directly to the visual Rotation Builder tab to inspect, reorder, or create priority rotation steps and conditions.

### B. Command-Line Config Mode (`run_config.json`)

To run headlessly using a JSON configuration file:

```bash
# Runs using run_config.json in the project root
python run_sim.py

# Or pass a custom run configuration path to main.py
python main.py --config path/to/my_run_config.json
```

- In **`TEST`** mode, the terminal prints every ability cast, damage hit, DoT tick, and buff expiration, followed by an overall DPS summary, execute-phase (`<30% HP`) DPS summary, and an active buff/debuff uptime report.
- In **`MONTE_CARLO`** mode, SwtorSim distributes `iterations` fights across all CPU cores using `multiprocessing.Pool`, prints average/median/min/max/std-dev DPS, prints ability breakdowns for the full fight and the execute phase, and saves a DPS distribution histogram to `figures/dps_distribution_histogram.png`.

### C. Interactive CLI Wizard

If you prefer a guided terminal menu that prompts you step-by-step for discipline, stats, rotation, choices, tactical, legendaries, and relics:

```bash
python main.py --interactive
```

At the end of the prompts, you can optionally save your selections back to `run_config.json`.

---

## 2. Configuration Files Reference

### 2.1 `run_config.json`

`run_config.json` defines the complete simulation loadout and runtime parameters.

```json
{
  "spec_path": "data/extractor/disciplines/sith_inquisitor/hatred.json",
  "class_name": "Assassin",
  "spec": "Hatred",
  "stats_path": "data/builds/hatred_stats.json",
  "rotation_path": "data/rotations/hatred_Priority_Test.json",
  "choices": {"23": 1, "27": 1, "39": 1, "43": 1, "51": 1, "64": 1, "68": 1, "73": 1},
  "main_hand": {"min": 3161, "max": 4741},
  "off_hand": null,
  "tactical_fqn": "abl.itm.tactical.sith_inquisitor.assassin.hatred.two_time_trouble",
  "legendary_fqns": [
    "abl.itm.legendary.sith_inquisitor.assassin.force_training",
    "abl.itm.legendary.sith_inquisitor.assassin.vampiric_blades"
  ],
  "relic_fqns": [
    "abl.itm.relic.scales_with_item_rating.serendipitous_assault.pve.blue.stat_burst",
    "abl.itm.relic.scales_with_item_rating.focused_retribution.pve.blue.stat_burst"
  ],
  "mode": "TEST",
  "iterations": 1000,
  "duration": 1000,
  "dummy_hp": 10000000,
  "training_dummy_armor_debuff": true,
  "enable_stem_matching": false,
  "default_combat_distance": 4.0,
  "in_flashpoint_operation": true,
  "environment": "live",
  "level": 80
}
```

#### Field Reference

| Field | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `spec_path` | `string` | *(Required)* | Path to the discipline JSON file in `data/extractor/disciplines/` (or `data/extractor/pts/disciplines/`). |
| `class_name` | `string` | *(Auto-inferred)* | Combat style / class tab name (e.g. `"Assassin"`, `"Marauder"`). Inferred from `spec_path` if omitted. |
| `spec` | `string` | *(Auto-inferred)* | Discipline display name (e.g. `"Hatred"`, `"Annihilation"`). Inferred from `spec_path` if omitted. |
| `stats_path` | `string` | *(Required)* | Path to the character stats JSON file in `data/builds/`. |
| `rotation_path` | `string` | *(Required)* | Path to the rotation JSON file in `data/rotations/`. |
| `choices` | `object` | *(Required)* | Skill-tree picks for this spec. Keys are level strings (`"23"` … `"73"`), values are `1`, `2`, or `3`. |
| `main_hand` | `object` | `{"min": 0, "max": 0}` | Main-hand weapon damage range for this spec: `{"min": 3161, "max": 4741}`. |
| `off_hand` | `object` or `null` | `null` | Off-hand weapon damage range. `null` means no off-hand weapon (shield, focus, or generator). |
| `tactical_fqn` | `string` | *(Required)* | FQN (`abl.itm.tactical.*`) of the equipped Tactical item. |
| `legendary_fqns` | `list[str]` | *(Required)* | List of exactly **2** distinct Legendary Implant FQNs (`abl.itm.legendary.*`). |
| `relic_fqns` | `list[str]` | `[]` | List of up to **2** distinct Relic FQNs (`abl.itm.relic.*`). |
| `mode` | `string` | `"TEST"` | `"TEST"` for a single verbose run, or `"MONTE_CARLO"` for a multi-core statistical batch. |
| `iterations` | `int` | `1000` | Number of fights to simulate when `mode` is `"MONTE_CARLO"`. |
| `duration` | `int` | `1000` | Maximum fight duration in seconds (simulation stops early if the target dummy reaches `0` HP). |
| `dummy_hp` | `int` | `10000000` | Max HP of the Operations Training Dummy (`10,000,000` = standard parsing dummy). |
| `target_start_hp_pct` | `float` | `100` | The dummy's HP at the fight start, in % of `dummy_hp` (more than 0, at most 100). `30` starts the fight in the sub-30% phase, so execute effects apply from the first hit; the fight ends at the kill or at `duration`. Simulator page: *Start target at % HP* in *Engine Mechanics & Toggles* (off = 100; ticking it uses the box, 30 by default). |
| `training_dummy_armor_debuff` | `bool` | `true` | Applies the 7 standard Operations Training Dummy raid debuffs (*Sundered*, *Beat Down*, *Marked*, *Vulnerable*, *Susceptible*, *Assailable*, *Overwhelmed*). |
| `target_states` | `list[str]` | `[]` | States other raid members keep on the boss, put on the dummy for the whole fight: `damage_over_time`, `bleed`, `burn`, `accuracy_reduced`. Each only marks the target (no damage, no stat change), so abilities that need it can be used, e.g. Rail Shot / High Impact Bolt need a DoT on the target. Your own DoT / bleed checks do not see them. Simulator page: *Kept on Target by the Raid*. |
| `enable_stem_matching` | `bool` | `false` | Enables ability stem matching (so modifiers targeting a base ability FQN also match upgraded `_plus` variants). |
| `player_max_health` | `int` | `700000` | Your max health, for self-heals that are a share of it. Does not change damage. |
| `enable_frame_timing` | `bool` | `true` | Channel ticks, channel ends and cast bar ends land on the game's 0.1 s server steps, counted from each channel's or cast's start; a press one step before a channel's last tick ends it and fires that tick at once; DoT ticks, effect expiries and effect timers land on steps counted from their application; events on one step run in the order they were exactly due, so an effect still covers a tick due before it ends. Proc rate limits stay on exact time. Matches the combat logs (`docs/frame_timing_case.md`). |
| `enable_channel_early_end` | `bool` | `true` | Lets a different ability end a channel one 0.1 s step early without losing its last tick, as the game allows. `false`: every channel runs its full length. Recasting the same channel always waits for the full length. Needs `enable_frame_timing`. Simulator page: *Early Channel End*. |
| `unlock_delay` | `float` | `0.2` | Seconds before an ability can be cast after you gain the buff it needs (e.g. Followthrough after Ambush), or after its cooldown is reset while you are free to act or channeling (e.g. Dual Saber Throw after Pulverize). `0` turns it off. Simulator page: *Unlock Delay*. |
| `default_combat_distance` | `float` | `4.0` | Distance from player to target in meters (`0.0` to `35.0`). Used for distance-based projectiles and range checks. |
| `in_flashpoint_operation` | `bool` | `true` | Marks the player as inside a Flashpoint/Operation (required by certain relic/implant conditions). |
| `environment` | `string` | `"live"` | `"live"` (uses `data/extractor/`, Level 80) or `"pts"` (uses `data/extractor/pts/`, Level 85). |
| `level` | `int` | `80` (`85` on PTS) | Character level used to index `combat_curves.json`. |

---

### 2.2 Character Stats (`data/builds/*.json`)

Character stat files store unbuffed gear ratings shared across specs. Main-hand and off-hand damage live on the run config, because they depend on the spec's weapons.

```json
{
  "Mastery": 19749,
  "Power": 11524,
  "Critical Rating": 4214,
  "Alacrity Rating": 2250,
  "Accuracy Rating": 2694,
  "Force Power": 9332,
  "Tech Power": 0
}
```

- **How Stats Are Hydrated**:
  - During `prepare_simulation()`, `Player.recalculate_stats()` automatically applies all 4 raid Class Buffs (*Mark of Power*, *Force Valor*, *Coordination*, *Unnatural Might*), the 5 hidden +1% Companion bonuses (+1% Accuracy, +1% Crit Chance, +1% Surge, +1% Alacrity, +1% Endurance), and any passive stat modifiers from your discipline tree and legendary implants.
  - Ratings (`Critical Rating`, `Alacrity Rating`, `Accuracy Rating`) are converted into percentages using the level-indexed diminishing returns formulas in `combat_curves.json`.
  - A dual-wield spec sets `off_hand` to a `{"min", "max"}` range on the run config. `off_hand: null` means that spec has no off-hand weapon.

---

### 2.3 Skill Tree Choices

Skill-tree picks are stored on the run config. Each talent tier (`"23"`, `"27"`, ..., `"73"`) maps to option `1`, `2`, or `3`:

```json
{
  "23": 1,
  "27": 2,
  "39": 1,
  "43": 1,
  "51": 1,
  "64": 1,
  "68": 3,
  "73": 1
}
```

At runtime, `resolve_skill_tree_fqns()` resolves these selections against the discipline's `skill_tree` dictionary:
- Selected `abl.*` / `tal.*` nodes are added to your active loadout.
- If a selected option specifies a `"replaces"` ability (e.g. `Demolish` replacing `Crushing Darkness`, or `Assassinate+` replacing `Assassinate`), the base ability is automatically swapped out for the replacement.

---

## 3. Rotation Format & Visual Rotation Builder

### 3.1 Using the Rotation Builder (`src/swtorsim/rotation_builder.py`)

You can create and edit rotations visually in your browser:

```bash
python src/swtorsim/rotation_builder.py
```

The Rotation Builder automatically inspects your selected Discipline, Skill Tree Choices, Tactical, Legendaries, and Relics to discover:
- Every castable active ability in your loadout (distinguishing GCD abilities from off-GCD abilities).
- Every buff, debuff, DoT, proc, and stack counter referenced by those abilities, pre-populating condition dropdowns so you never have to type raw FQN strings manually.

### 3.2 Rotation JSON Structure (`data/rotations/*.json`)

A rotation file contains a `"name"`, a boolean `"loop"`, and an ordered `"steps"` array:

```json
{
  "name": "Hatred Priority Rotation",
  "loop": true,
  "steps": [
    {
      "type": "optional",
      "ability_id": "recklessness",
      "rules": {}
    },
    {
      "type": "fixed",
      "ability_id": "creeping_terror"
    },
    {
      "type": "loop_anchor"
    },
    {
      "type": "priority_block",
      "name": "Main Priority",
      "pool": [
        {
          "priority": 1,
          "ability_id": "assassinate+",
          "rules": {
            "target_hp_below_pct": {
              "pct": 0.3,
              "bypass_if_buff_active": ["Reaper's Rush", "reapers_rush"]
            }
          }
        },
        {
          "priority": 2,
          "ability_id": "demolish",
          "rules": {
            "caster_has_buff": ["Raze"]
          }
        },
        {
          "priority": 3,
          "ability_id": "creeping_terror",
          "rules": {
            "target_doesnt_have_debuff": ["Creeping Terror"]
          }
        }
      ]
    }
  ]
}
```

#### Step Types

| Step Type | Blocks GCD / Advances When? | Description |
| :--- | :--- | :--- |
| `"fixed"` | **Blocking** | Waits until `ability_id` is off cooldown, affordable, and meets its ability conditions, then casts it and advances to the next step. |
| `"priority_block"` | **Blocking** | Evaluates `pool` options in order from top to bottom. Casts the **first** option whose `rules` pass and whose ability can be cast, then advances. |
| `"priority_block"` with `"optional": true` | **Non-Blocking** | Same, but if no option can be cast once the GCD (and any cast or channel) is over, the block is skipped and the next step is tried right away. In the Rotation Builder: **Skip if nothing can cast** on the block, or **Optional priority block** in the Visual Map's step menu (click the step number). Leave it off when the block has to wait for a short cooldown. |
| `"optional"` | **Non-Blocking** | Evaluates `rules` and attempts to cast `ability_id` if valid (ideal for off-GCD buffs like *Recklessness*, *Polarity Shift*, or *Bloodthirst*). **Always advances** the rotation pointer even if the ability is on cooldown. |
| `"loop_anchor"` | **Marker** | Marks the start of the repeating loop. Everything before `"loop_anchor"` executes once as the **Opener**; when the rotation reaches the end of `"steps"` and `"loop": true`, it jumps back to `"loop_anchor"`. |

#### Blocks (extra steps outside the loop)

A block is a group of steps that the rotation jumps into and comes back from, for example "after Rabid, repeat these casts until Berserk is used".

In the Rotation Builder:

1. **+ Extra Block** adds a block below the loop and an *Enter block* marker in it. Drag the marker to the place where the block should start, and choose the ability that must just have been used (or a rule, or nothing: then it always enters).
2. Fill the block with steps and choose in its header what ends it. With nothing chosen, the steps run once.
3. **+ Come Back At** (in the block's header) adds a marker for the step the rotation goes on with. Without it, it goes on right after the entry.

**+ Opener Enters Here** lets the opener go on in the middle of the loop. The Visual Map shows each block as its own lane, the Cast Timeline has a row for the time spent in blocks, and the linter names blocks that can't work.

The same in the JSON file:

```json
{
  "sequence": [
    { "type": "loop_anchor" },
    { "type": "optional", "ability_id": "rabid", "rules": {} },
    { "type": "block_enter", "block": "Rabid", "used": "rabid" },
    { "type": "fixed", "ability_id": "ravage" },
    { "type": "block_return", "block": "Rabid" },
    { "type": "fixed", "ability_id": "massacre" }
  ],
  "blocks": [
    {
      "name": "Rabid",
      "steps": [
        { "type": "fixed", "ability_id": "massacre" },
        { "type": "optional", "ability_id": "berserk", "rules": {} }
      ],
      "leave": { "used": "berserk" }
    }
  ]
}
```

| Part | Meaning |
| :--- | :--- |
| `"block_enter"` | Where the block can start. `"used"`: only if that ability was cast since this marker was last passed (or since the loop began). `"rules"`: the conditions below. Neither: always. Decided when the next step is due. |
| `"leave"` | When to leave: `"used"` = that ability was cast since the block started, and / or `"rules"`. Checked before every step, also while a step waits. Without it the steps run once. |
| `"block_return"` | Where the rotation goes on afterwards. Without it: right after the entry. |
| `"opener_return"` | The loop step the opener goes on with (first pass only). Needs a `"loop_anchor"` before it. |

A block is also left after a pass in which nothing was cast, and after 20 passes. The simulator page then shows a warning (`stalls.block_limits` in the result). A block can't contain another block, and a block of the loop never returns into the opener.

#### Supported Rotation Rule Conditions (`"rules"`)

All conditions inside a `"rules"` dictionary must evaluate to `True` (logical `AND`) for the step/option to fire:

| Rule Key | Example Value | Description |
| :--- | :--- | :--- |
| `caster_has_buff` | `["Raze"]` or `"Raze"` | True if the caster has any of the listed buffs active. |
| `caster_does_not_have_buff` | `[" recklessness "]` | True if the caster does **not** have any of the listed buffs active. |
| `caster_buff_stacks` | `{"name": "Voltage", "comparison": "gte", "value": 2}` | Compares the stack count of a caster buff (`eq`, `lt`, `lte`, `gt`, `gte`). |
| `caster_buff_remaining` | `{"name": "Recklessness", "comparison": "lt", "value": 3}` | Compares seconds left on a caster buff (`lt`, `lte`, `eq`, `gt`, `gte`). Not active counts as 0. A permanent buff has infinite time left. `eq` is an exact second match. |
| `target_has_debuff` | `["Discharge", "Creeping Terror"]` | True if the target has any of the listed debuffs/DoTs active. |
| `target_doesnt_have_debuff` | `["Creeping Terror"]` | True if the target is missing the listed debuff/DoT. |
| `target_debuff_stacks` | `{"name": "Sundered", "comparison": "gte", "value": 5}` | Compares the stack count of a target debuff/DoT. |
| `target_debuff_remaining` | `{"name": "Creeping Terror", "comparison": "lt", "value": 3}` | Compares seconds left on a target debuff or DoT. Not active counts as 0. `eq` is an exact second match. |
| `target_hp_pct` | `{"pct": 0.3, "comparison": "lte"}` | Compares the target HP ratio to `pct` (`lt`, `lte`, `eq`, `gt`, `gte`). `eq` is an exact ratio. Optional `bypass_if_buff_active` makes the rule true on its own. |
| `target_hp_below_pct` | `0.3` or `{"pct": 0.3, "bypass_if_buff_active": "Reaper's Rush"}` | Legacy name for `target_hp_pct` with `lte`. |
| `target_hp_above_pct` | `0.3` | Legacy name for `target_hp_pct` with `gt`. |
| `caster_energy` | `{"value": 40, "comparison": "gte"}` | Compares the caster's primary resource (Force / Energy / Heat) with `lt`, `lte`, `eq`, `gt`, or `gte`. |
| `caster_energy_above` | `60` | Legacy name for `caster_energy` with `gte`. |
| `caster_energy_below` | `40` | Legacy name for `caster_energy` with `lt`. |
| `ability_cooldown` | `{"name": "eradicate", "value": 1.5, "comparison": "lt"}` | Compares remaining cooldown in seconds (`lt`, `lte`, `eq`, `gt`, `gte`). A charge ability uses the time until its next charge when none are left. `eq` is an exact second match. A ready ability has 0 seconds left, so `eq` 0 means ready. |
| `ability_charges` | `{"name": "volt rush", "value": 2, "comparison": "gte"}` | Compares the charges an ability holds right now (`lt`, `lte`, `eq`, `gt`, `gte`; default `gte`). An ability without charges holds 0. |
| `ability_cooldown_under` | `{"name": "eradicate", "value": 1.5}` | Legacy name for `ability_cooldown` with `lt`. |
| `ability_cooldown_above` | `{"name": "eradicate", "value": 1.5}` | Legacy name for `ability_cooldown` with `gt`. |
| `proc_cooldown` | `{"name": "Bloodletting", "value": 1.5, "comparison": "gt"}` | Compares remaining proc ICD / lockout in seconds. False while that proc buff is active, for every operator. |
| `proc_cooldown_above` | `{"name": "Bloodletting", "value": 1.5}` | Legacy name for `proc_cooldown` with `gt`. |

---

## 4. Auxiliary Tools & Utilities

### 4.1 Crit or Mastery chart (`src/diminishing_returns/main.py`)

Answers two questions for the build in a spec's run config: at my Crit Rating, do I wear Mastery + Crit or Mastery + Power relics, and at what Crit Rating do I stop adding Crit and take Mastery instead? The build's GCD, stim, Alacrity and Power stay as they are. The default config is `data/diminishing_returns/dr_config.json`.

```bash
python src/diminishing_returns/main.py --spec Hatred      # one spec ("Hatred" or "Serenity"); repeat --spec for more
python src/diminishing_returns/main.py                    # all specs in the config
python src/diminishing_returns/main.py --refit figures/dr/raw_Hatred_Serenity.npz   # redraw without simulating
```

Each spec writes `figures/dr/crit_vs_mastery_<spec>.png`, saves its fights to `figures/dr/raw_<spec>.npz`, and the run ends with a table of all switches and stops.

**Reading the chart**
- The height of the line is the DPS gained by moving **one stat point** from Mastery to Crit. Above 0 take Crit, below 0 take Mastery.
- Red: Mastery + Crit relics. Blue: Mastery + Power relics. The line is the average, the band in the same color its 95% confidence.
- Where the relic switch is uncertain, the band covers both pairs and shades from red to blue, and both lines are drawn.
- "Relic switch": Crit Rating where both pairs give the same DPS. "Stop Crit": where the line reaches zero. Both with their 95% range.

The ranges cover the randomness of the simulated fights, not errors in the rotation or the engine, and they describe the average: a single fight varies far more.

**Method**
- `samples_per_variant` fights per relic pair, Crit spread over the sweep plus 1000, Mastery `jitter` around the build, the same seeds for both pairs.
- Fit per pair: DPS is linear in Mastery, and its level and Mastery terms are linear in 1, x and x^2, where x is the game's crit curve (crit chance times crit damage gives x^2). No term may go negative.
- A fight with less than half the expected DPS under any pair (a locked-up rotation) is left out of all pairs, with a `[WARN]` giving the count. The saved fights keep it.
- 95% ranges: the fights are resampled 1000 times and refitted.
- `power_crit_check_samples` fights with Power + Crit relics are not on the chart; a `[WARN]` is printed if that pair is clearly better than both others.

### 4.2 Combat Log Parser (`tools/parse_combat_log.py`)

Parses live SWTOR combat logs (StarParse format) to inspect ability hit counts, crit rates, tick intervals, and average hit sizes:

```bash
python tools/parse_combat_log.py
```

### 4.3 Live Log vs. Simulator Modifier Validator (`tools/validate_modifiers_vs_log.py`)

Compares simulated ability damage, critical hit multipliers, and active buff/debuff buckets directly against a live SWTOR combat log to verify mathematical parity:

```bash
python tools/validate_modifiers_vs_log.py
```
