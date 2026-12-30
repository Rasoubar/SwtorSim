# SWTOR Deterministic Stat Estimator — Human Guide

This tool (`tools/estimate_stats.py`) estimates a player's **exact combat stats** (Critical Rating, Crit Multiplier, Sheet Crit Chance, Alacrity, Accuracy, Bonus Damage, Mastery, Power, and Guild Perk status) from a single **Parsely HTML export** (`.htm` / `.html`) or **raw SWTOR combat log** (`.txt`) — using pure math and game formulas, with **zero AI** and **no guesswork**.

---

## Quick Start

**The page:** double-click `stat_estimator.bat` (or run `.\tools\pyclean.exe tools\estimator_page.py`), drop a log, tick fights, press Estimate. It marks values as rough (orange) or unusable (red) and says why. The command line below shows the raw report without those marks.

From the `SwtorSim/` directory:

```powershell
# Single Parsely HTML log
.\tools\pyclean.exe tools\estimate_stats.py "path\to\Parsely - Log View.htm"

# Raw SWTOR combat log (defaults to longest fight; use --list-fights / --fight N)
.\tools\pyclean.exe tools\estimate_stats.py "path\to\combat_log.txt" --fight 1

# Machine-readable JSON output
.\tools\pyclean.exe tools\estimate_stats.py "path\to\log.txt" --json

# Compare multiple fights for the same player (checks consistency without pooling hits)
.\tools\pyclean.exe tools\estimate_stats.py log1.txt log2.txt --compare

# Standalone mode (no SwtorSim engine data required, slightly less accurate)
python estimate_stats.py "path\to\log.txt" --no-engine
```

---

## How the Algorithm Works (Step by Step)

The estimator never trusts the gear rating or summary tables printed by Parsely. It reconstructs the fight hit by hit and solves SWTOR's exact combat-math equations backwards.

### Step 1: Parse the Log & Track Active Buffs/Debuffs
- Reads every combat event in chronological order from either Parsely's Log View table or a raw `.txt` combat log.
- Tracks **which player buffs and target debuffs are active on every single hit**, including stack counts, relic procs (`Mastery Surge`, `Critical Surge`, `Power Surge`), adrenals, autocrit buffs (`Shadowcraft`, `Recklessness`, etc.), target HP% (`sub30`), and pre-pull dummy debuffs (`Operation Debuffs`).
- Always operates on **one single fight at a time** — never pools hits across separate fights, because a player could swap gear between pulls.

### Step 2: Hydrate the Sim Engine & Find Zero-Variance Abilities
- Loads the player's discipline blueprints from `SwtorSim` (`data/extractor/live/parsed`) into a live `Player` + `Dummy` context, applying class buffs and baseline passives.
- Uses the blueprints to identify **zero-variance abilities** — Force/Tech hits and DoT ticks whose `min_damage == max_damage` (e.g., `Crushed (Eradicate)`, `Creeping Terror`, `Discharge`, `Thrashing Terror`, `Lightning Charge`).
  - Why this matters: weapon hits (`Thrash`, `Execution`, `Leeching Strike`) have built-in RNG damage variance (`±3–4%`), which blurs ratio math. Zero-variance hits produce the **exact same integer** every time the buff state matches, letting us read multipliers down to `0.01%`.
- If `--no-engine` is used, it falls back to finding zero-variance abilities empirically from repeated identical hits.

- **What one fight is:** from entering to leaving combat. Dying does not log leaving combat, so a new start after 20 s without damage is a new pull. A revive during the fight does not split it.
- **Two relics at once:** the gain of a relic is read from hits without another relic or adrenal. If there are none, the other one is calculated out; otherwise Bonus Damage and Power come out too high.

### Step 2b: Take Out Unknown Buffs
- Boss mechanics and some group buffs change your damage but are not in the game data. For each such buff the tool compares hits with and without it, inside the same fight, and divides its effect out (e.g. `Anomalous Entropy +13.2%`). The report lists them.
- Class buffs that cannot change damage (Kolto Shell) are never blamed. If the hits only match legal IR 380 gear without the correction, it is left out.
- A buff that is on for the whole fight cannot be measured. Two buffs that always come together cannot be told apart.

### Step 3: Solve Critical Multiplier, Critical Rating, and Sheet Crit Chance
- **Base Crit Multiplier ($C_0$):** Pairs normal hits against critical hits of the *same zero-variance ability* under the *exact same active buffs/debuffs* (`Crit / Normal = 1 + C_0`). Any per-ability talent crit-damage bonus (e.g., `+15%` crit damage on one ability) is stripped out using the engine blueprints.
- **Odd hits:** if this rests on a single normal hit and one or two crits, it is checked against the crits of all other buff states (known modifiers divided out). One odd crit cannot set the Crit Rating.
- **Critical Surge Relic Slope:** When `Critical Surge` procs (`+5988` Crit Rating at Level 85 IR 380, or `+4220` legacy), it shifts the crit multiplier by $\Delta C = \text{DR}(R + \text{proc}) - \text{DR}(R)$. Because the diminishing-returns curve bends, the size of that jump independently pins your exact base Crit Rating $R$ — even if an unseen passive adds flat crit damage!
- **Generalized Supercrit Inversion:** Whenever a hit's total crit chance exceeds `100%` (e.g., `Shadowcraft` `+100%` or `Recklessness` `+60%`), SWTOR multiplies crit damage by $p$ instead of `1.0` (`1 + C_0 * p`). Comparing a supercrit hit against a normal crit hit of the same ability under matching buffs solves $p$ directly. Subtracting the active per-hit bonus crit chance (computed by the sim engine) leaves the player's exact **Sheet Crit Chance**. A buff is only read from abilities it really affects (Recklessness does nothing for DoTs); otherwise the next buff is tried.

### Step 4: Solve Alacrity & Accuracy
- **Alacrity:** Measures the steady gap between periodic ticks (e.g. `3.0s / (1 + alac)`). The gap after the first tick of every cast is left out: that tick is logged 0.1-0.2 s late, which made the value too high. The GCD tier is a lower limit (1.3 s needs 15.38%). In ten dummy fights with 15.50% on the character sheet it reads 15.38-15.63%. It then subtracts any spec passive Alacrity from blueprints, and inverts the Level 85 Alacrity DR curve twice: once assuming **no Zeal** and once assuming **+5% guild Zeal**.
- **Accuracy:** Separates mainhand/Force/Tech misses from dual-wield offhand misses. With `0` non-offhand misses, it reports the `>= 110%` floor (`>= 2862` rating at L85). If non-offhand misses occur, it estimates Accuracy from the empirical miss rate.

### Step 5: Solve Bonus Damage, Mastery, Power, and Fortune (+5% Crit)
- **Bonus Damage:** Uses the cleanest available proc ratio on zero-variance hits, in priority order:
  1. `Attack Adrenal` (`+1005` Polybiotic / `+725` Kyrprax Power)
  2. `Power Surge` relic (`+5988` Power)
  3. `Mastery Surge` relic (`+1.05 * 5988` Mastery). On hits at about 100% crit chance the proc also raises crit damage; that part is removed first.
  4. **Engine normal-hit fallback:** Solves Bonus Damage directly from zero-variance normal hits using per-hit `evaluate_hit_modifiers` (so active debuffs and `sub30` execute bonuses are handled accurately).
- **Mastery:**
  - **First choice:** if Step 3 gave us `Sheet Crit Chance`, we subtract `5% base + 5% class buff + 1% companion + Crit Rating %` (and the +5% crit perk if needed) and invert the rest with the Mastery DR curve. Damage rounding costs about 100 Mastery.
  - **Second choice:** the extra crit chance `Mastery Surge` gives on supercrits also depends on Mastery, but four times more weakly, so it is several hundred off. It does not care about unknown crit buffs, though.
  - If both exist and are more than 2000 apart, or the first is impossible, a crit buff is probably missing: the second is used (unless only the first is possible in full gear) and the report warns that Mastery is uncertain.
  - If only the second exists and leaves more Power than any legal gear has, it is wrong: Mastery and Power then come from the legal IR 380 build with the measured Bonus Damage.
- **Operations / Flashpoint Mastery (guild perk, +4 / 6 / 8%):** it has no buff in the log. It is recognised when Mastery Surge gains more than Power Surge or an attack adrenal allow. The report then gives Mastery in the fight and on the character sheet. It can come on top of the +5% set bonuses. Without a power relic or adrenal it cannot be seen.
- **Recursive Fortune (+5% Crit Guild Perk) Detection:**
  - At Level 85 IR 380, the entire legal unbuffed Mastery range (`~23.1k–25.7k`) spans less than `0.8%` crit chance.
  - If a player has `+5%` Fortune and no `Mastery Surge`, inverting Mastery without Fortune explodes to `~56k+` (way past the legal cap). The estimator detects this overflow, recurses with `+5%` Fortune, and accepts `inferred_fortune_5pct` if Mastery snaps cleanly back inside the legal box.
  - If `Mastery Surge` *is* present, it checks the direct residual (`sheet_crit_from_supercrit - base_sheet`) for a `4%–6%` gap (`measured_fortune_5pct`).
  - Respects mutual exclusion: a player cannot have both `+5%` Zeal and `+5%` Fortune.
- **Power:** Backed out from `Bonus Damage` and `Mastery` (`Bonus Damage = (0.20 * Mastery + 0.23 * (Power + Force/Tech Power)) * bd_mult`).

### Step 6: Stage 2 Stat-Budget Cross-Check (Level 85 IR 380 + Aug 318)
- Uses the exact `.tor`-verified Level 85 leaderboard stat budget (`tools/build_leaderboard_rules.py`) to check whether `(Mastery, Power, Crit + Alacrity + Accuracy)` is legally achievable with 14 augments, 2 crystals, and 1 stim.
- Distinguishes **Zeal vs. no-Zeal** by checking which tertiary total fits the legal cap. If the measured crit chance shows the +5% crit perk, that wins over this guess unless the cap is exceeded by more than normal Alacrity noise (300 rating).
- The build search uses the stim named in the log, and prefers builds whose crit chance matches the measured one. That separates a hidden +3% Bonus Damage implant (Force Training) from extra Mastery.
- Never overrides a direct Stage 1 measurement — only flags impossibilities or supplies a clearly labeled fallback when a stat has no direct signal in the log.

### Step 7: Work Out the Hidden Talents, Tactical and Implants
For each skill-tree tier and the tactical, in one fight, without help from other fights:
1. **Logged:** if the log names an option, the slot is known.
2. **Ruled out:** an option that should have been logged but was not is removed. This needs a real chance: at least 3 triggers (e.g. 4 Leeching Strike crits without the buff that Quick Escalation grants on each).
3. **Brute force:** all options that are left, for all slots and hidden implants together, are tried against the average hit, crit size and crit rate of every ability (weapon hits too). Bonus Damage, weapon damage, crit multiplier and crit chance are fitted anew for each setup.
4. **Answer:** a slot is only filled when one option is left. Otherwise the report says what is ruled out and what is still possible ("Not visible in this log" = nothing to go on). Hidden implants are still decided by the build solver.

---

## Example Output (Real Level 85 Hatred Assassin — `Player 3`)

- **Critical Rating:** `~2836` (`62.23%` Crit Mult, `35.89%` Sheet Force Crit Chance)
- **Alacrity:** `~15.45%` (`~5806` rating, `no_zeal`)
- **Accuracy:** `>= 110.0%` (`0` misses)
- **Bonus Damage:** `~12516` (from Attack Adrenal ratio)
- **Mastery:** `~24594` buffed (`~23423` unbuffed)
- **Power:** `~18702`

---

## Where It Still Fails (Honest Known Limitations)

1. **Hidden Talents, Tacticals & Legendary Implants**
   - Step 7 finds only what leaves a trace. Most open tiers stay open: the options left do nothing that can be measured in the log (defensive talents, movement), or their effect is too small for one fight.
   - The hit test is only used when the fight fits the damage model well (48 of 146 real fights). On bosses with unusual damage modifiers only the elimination by log names is left.
   - Not used for healers estimated from their heals, and not at level 80.

2. **Specs With Few or No Zero-Variance Force/Tech Hits**
   - Melee/ranged-heavy specs whose damage is mostly white-damage weapon hits (e.g., Carnage, Rage, Marksman, Fury) have fewer zero-variance Force/Tech abilities for exact `Crit/Normal` or proc-ratio pairing.
   - *Symptom:* Fewer clean pairs -> wider noise on Crit Rating or Bonus Damage, or falling back to budget/empirical estimates.

3. **Fights With Zero Crit/Normal Pairs or No Procs**
   - Very short fights, 100%-crit parses (where zero-variance abilities never land a non-crit), or players running double non-proc / defensive relics with no Attack Adrenal can leave Stage 1 without a direct ratio for Crit or Bonus Damage.
   - *Symptom:* Crit falls back to empirical crit rate (noisy on small sample sizes) or budget ceiling; Bonus Damage falls back to `engine_base_damage_normal_hits` (which depends on having all damage passives modeled).

4. **Per-Cast Alacrity Buffs & Off-GCD Casts**
   - GCD filtering currently excludes a hardcoded list of major Alacrity buffs (`Polarity Shift`, `Mental Alacrity`, `Supercharged Gas`, etc.) rather than discovering every spec's Alacrity buffs and off-GCD abilities dynamically from blueprints.
   - *Symptom:* On specs with unusual Alacrity procs or heavy channel clipping, GCD-derived Alacrity can drift unless periodic DoT tick intervals are also present.

5. **Same-Millisecond Buff Consumption & Unmodeled Buff Interactions**
   - In SWTOR combat logs, some buffs are removed on the exact same millisecond (`0.000s`) right before the `Damage` line they buffed (e.g., `Hungering Blade` 3-stack consumption, or stealth-breaking `Shadowcraft` timing).
   - Also, player-stat buffs like `Penetrating Death` (`STAT_cbt_armor_penetration` per stack) modify `player.stats` rather than `handle_modifiers` buckets, so armor-penetration buffs on kinetic/energy hits are not yet recalculated per hit in `evaluate_hit_modifiers`.
   - *Symptom:* Slight inaccuracy in `engine_base_damage_normal_hits` on kinetic/energy hits if a dynamic armor-penetration buff is active and no adrenal/relic ratio is available.

6. **Power vs. Force/Tech Power Split on Off-IR Weapons**
   - `power_est` subtracts the Level 85 IR 380 weapon Force/Tech Power constant (`11,740`) from `Power + Force/Tech Power`.
   - *Symptom:* If a player is wearing a lower-IR mainhand/offhand hilt or barrel, `Power + Force/Tech Power` is still exact, but the split into raw `Power` will be off by the weapon Force/Tech Power difference.

7. **Multi-Spec Live Validation Coverage**
   - The estimator is heavily tested on Hatred Assassin, Dirty Fighting Gunslinger, Bodyguard Mercenary, and 28 synthetic unit tests, but has not yet been batch-validated across all 24 DPS/Heal disciplines on live Level 85 logs — spec-specific blueprint name mismatches or hidden passives may still surface on untested specs.
