# Next Steps & Simulation Fixes



## Completed Fixes

### 165. The web release builds from any folder (`tools/build_web_release.py`)
- **Problem:** started from `tools/` (as PyCharm does), the build stopped at the node viewer with `No such file or directory: 'data\\extractor\\gom.js'`. The file was there; the data paths are relative to `SwtorSim/`.
- **New:** the script switches to `SwtorSim/` first, like `web_gui.py` and `rotation_builder.py`. A relative `--dist-dir` still counts from the folder it was started in.
- **Checked:** a full build started from `tools/` into a temporary folder. No automated test. No engine or combat-math change.

### 164. A called effect that fails its conditions still passes on the calling proc's tags (`src/swtorsim/abilities.py`)
- **Problem:** in a duel log (2027-01-02) a hit that broke Mind Trap restarted Gyroscopic Alignment Jets in 2 of 2 cases. In the sim it did not: Mind Trap calls Sapped Mind, which fails its condition (Insulation, which no class gets), and the call ended silently.
- **New:** when a proc on the event bus called the effect and its conditions fail, `Effect._announce_passed_on_tags` dispatches `on_effect_received` with the calling proc's tags **[log]**. The failed effect's own tags stay silent, and a target immune to the effect hears nothing. That the failed call is the cause is inferred.
- **Scope:** only Mind Trap and Mind Maze reach it in the live data. All 23 saved presets that load give the same DPS to the cent (Shieldtech has no rotation and was skipped). Critical Tactics is unchanged and still open in `TODO.md`.
- **Tests:** `tests/test_failed_call_passes_tags.py` (5). Full suite: the same 33 failures before and after. Traced engine copy regenerated. No combat-math change.

### 163. Node viewer: moves without damage are sorted by what they do in the fight plan (`src/extractor/viewer_story.py`, `src/extractor/viewer_fights.py`, `src/extractor/viewer_attacks.py`, `tools/node_viewer_ui.html`)
- **Problem:** Zorn's Emboldened stood only in "Moves without damage", though it makes every player within 30m Fearful (+100% damage received from several attacks in 8 Veteran). Reported by the user.
- **New:** `gives` tells the visible effects of a move without damage: on whom, how long, what they do, else the game's own text. Visible means its own icon and not marked as hidden (`visible`) **[data]**; there is no limit on the duration.
- **Also a line** for what hidden effects do: pulls, stuns, teleports, kills, enrages, heals, and damage that only the attack page found (`gives` entries without a `name`). About 160 moves more.
- Moves that only make immune are one line, grouped by what to (`immune`). The rest is in a closed "Internal steps": nothing stored that players see, or only results in `SMALL` (taunts, clean-up, phases) **[choice]**. "Moves without damage" is gone.
- Results name "movement speed" instead of `aiwalkspeed`, `airunspeed` and `airunbackspeed`.
- Kept fight plans are also worked out again after a change to `viewer_story.py` or `viewer_effects.py`.
- **Tests:** `test_moves_without_damage_that_give_an_effect`, `test_what_players_see` (`tests/test_node_viewer_fights.py`). No engine or combat-math change, no database rebuild. The website shows it after the next export.

### 162. Crit or Mastery: one chart per spec instead of the two diminishing-return plots (`src/diminishing_returns/`, `data/diminishing_returns/dr_config.json`)
- **New chart** `figures/dr/crit_vs_mastery_<spec>.png` replaces `drMPC_*` and `relics_*`: DPS per stat point moved from Mastery to Crit for the run config's build, Mastery + Crit relics in red and Mastery + Power in blue, each with its 95% band, a red-to-blue gradient covering both pairs where the relic switch is uncertain, and the Crit stop. A console table lists switch and stop with ranges.
- **Fit fixed:** the old surface had no x^2 term (crit chance times crit damage). Level and Mastery terms are now linear in 1, x, x^2, and only the constant may be negative **[choice]**: a stat never lowers DPS and Mastery never loses value to more Crit.
- **Relics are compared at their own stop:** the old derivative plot used the run config's pair at every Crit Rating. The chart switches to the better pair.
- **Sampling:** 4000 fights per pair, Mastery jitter only (+/-4500); the "no relics" runs are gone; 600 Power + Crit fights are a check with a `[WARN]`.
- **Command line:** `--spec`, `--refit` takes several files, fights are always saved, `--debug` removed. Old `raw_*.npz` files are refused. A spec's run config no longer has to wear two of the three relics.
- **Removed** the unused square-root and LOESS fits.
- **Locked-up fights are left out** with a `[WARN]` and a count **[choice]**: on Annihilation, Carnage, Rage and Vengeance, 0.2-0.4% of fights stall for good and deal 4-20% of normal DPS, which skewed their results. The cutoff is half the fitted DPS. The cause of the stalls is not fixed.
- **Tests:** new `tests/test_diminishing_returns.py`. No engine or combat-math change, so simulator DPS cannot change.

### 161. Node viewer: no hand-made parts in the sums against accurate bosses (`src/extractor/viewer_bosses.py`, `src/extractor/viewer_data.py`, `tools/node_viewer_ui.html`)
- **Sizes are sent as numbers:** the page read percentages, stacks and "once it ends" out of its own display text. `protection_size` now sends `kind`, `amount`, `stacks`, `most` and `late` with every protection, and all estimates of the page use those. Checked on all 1,186 protections of the 48 disciplines, with and without gear: the same numbers as the text.
- **Removed `KEPT_UP` / `kept_up` (#159, #160):** a typed list of passives (Blade Barricade, Frenzied Sabers, Saber Screen) that counted as always up. Chances to avoid a hit no longer include them.
- **Assumed accuracy is marked:** an attack no enemy lists gets the accuracy of its folder **[choice]**. `accuracy_of` now says so (`accuracy_assumed`), and the page writes it under the attack.
- The note above the table no longer leaves out users whose name starts with "Cine".
- **Still assumed, and the sum says so:** bosses normally have 100% accuracy and every character 10% defense. The files have neither.
- **Tests:** `test_sizes_are_sent_as_numbers`, `test_the_page_reads_no_numbers_from_text` and changes in `BossAccuracyTests` (`tests/test_node_viewer.py`). No engine or combat-math change, no database rebuild.

### 160. Node viewer: marker buffs say who uses them, and the other faction's parts are left out (`tools/node_viewer_ui.html`)
- **Bug:** Volt Flux said "runs a game script the data does not describe". Its script is empty (`custom` with `param1` 0 and no text), so there is nothing to describe **[data]**. 113 actions of player abilities are like that. The line is gone; the ones that do name a script keep it.
- **New:** an effect that does nothing itself says which abilities ask for it, and what they then do as far as that is hitting an area: "Only a marker, used by Volt Rush, which then hits up to 8 enemies within 8m" (`readersOf`, `withMarker`).
- **New:** `withoutTwin` leaves out the branch for the same class of the other faction (Telekinetic Deluge on a Sorcerer), with the effects only it applies. Only if a twin branch of the same effect works for this class and nothing of this class sets off the other **[choice]**. "Effects in detail" still lists them.
- An ability without an icon shows the one of its first effect.
- **Checked** in a browser on all 12,392 ability pages of the 48 disciplines, old against new: no errors, and all 457 hidden parts are of the other faction.
- Which faction a discipline belongs to comes from the exported disciplines, not from a list in the page.
- **Kept-up passives (#159):** what Blade Barricade and Frenzied Sabers / Saber Screen give is now read from the files (`kept_up`, sent as `kept` of a player); only which passives count is a **[choice]** (`KEPT_UP`). It shows after the next export, like #159.
- No database rebuild, no engine or combat-math change.

### 159. Node viewer: the raid boss page counts a boss's own accuracy (`src/extractor/viewer_bosses.py`, `src/extractor/viewer_data.py`, `tools/node_viewer_ui.html`)
- **Bug:** the page showed Explosive Fuel (+35% defense) and Oil Slick as useful against Izax's Magnetar Plasma Cannon. Izax has a hidden passive (`izax.izax.passive_health_and_damage`) with +1.1 melee and ranged accuracy in every difficulty **[data]**, so they cannot make it miss. Reported by Tigrenis. Not caused by "gtae" in the attack's name.
- **New:** `always_accurate` reads what a passive always gives its owner, `accuracy_of` gives it to the attacks of the enemies that list it. An attack or passive no enemy lists gets it by folder; a row of several difficulties gets what all of them have **[choice]**.
- **Page:** a note names who has more accuracy. Marks of defense, resist and boss accuracy show the chance to avoid the hit, or nothing if there is none, and a click shows the sum: chance to be hit = 100% + boost - (defense from "Your stats" + kept-up passives + cooldown). What one cooldown gives at the same time is added up (Saber Ward with Blade Turning).
- **[choice]:** bosses normally have 100% accuracy (user), and the 10% defense every character has; neither is in the files. Blade Barricade (+5%) and Frenzied Sabers / Saber Screen (+6%) count as always up; their amounts are **[data]**.
- **Only told, not counted:** effects that change hits for a while (`for_a_while`), such as Melee Vulnerability and The Ultimate Hunter. A boost inside an attack itself (Titax Strike, +400%) is among them.
- Bosses without a boost look the same as before. Not checked against a combat log of Izax. The website shows none of this until `tools/build_web_release.py` runs on a computer with a viewer database: the published fight files are only ever exported, never edited.
- **Tests:** `BossAccuracyTests` in `tests/test_node_viewer.py` (6). No engine or combat-math change; no database rebuild needed.

### 158. `ability_deactivate` ends an ability's own lasting effects; Dark Embrace no longer lasts all fight (`src/swtorsim/abilities.py`, `tests/test_ability_deactivate.py`)
- **Bug:** the action was a no-op, so leaving Stealth never ended Dark Embrace (Deception: +25% Force regen, 20% less damage taken) or Shadow's Respite (Infiltration: +25%, 15% less). They lasted all fight and added to Darkswell / Masked Assault (+50% regen).
- **Fix:** `handle_ability_deactivate` removes the ability's passive entry effects without a duration from the caster through `remove_effect_firing_pre_remove`, which starts the 15 s version. All 21 live uses carry the same `ability_spec`, read as "this ability" **[data]**; the choice of effects is a **[choice]**. Not checked against a combat log.
- **DPS** (`tools/dps_baseline.py`, live data, same seeds): Deception 52,910.59 -> 53,610.48 (+1.32%, one seed: the rotation takes other casts); the other 22 configs that run are unchanged. Shieldtech has no rotation path and is skipped.
- `debug/generated/abilities_traced.py` regenerated. Docs: `docs/engine_mechanics.md` sections 9 and 15.
- `dist/` rebuilt on Linux, Live only: `chart_catalog.json` and the Node Viewer files kept from the last release (the icon picks depend on file order). Not done: PTS data was not available, so nothing was run on it.

### 157. Natural regen ticks every 1.0 s again; Alacrity scales the amount (`src/swtorsim/events.py`, `src/swtorsim/resources.py`, `tests/test_weapon_damage_and_regen.py`)
- Reverts the tick spacing of 2026-12-05 (audit entry 15) for every pool. `ResourceTick` fires every `regen_tick_base` (1.0 s) and adds `rate x (1 + Alacrity)`; before, it fired every `1.0 / (1 + Alacrity)` s and added `rate`. The rate per second is unchanged.
- **Why:** the entry 15 evidence was wrong. The Energy `Restore` rows it timed are procs, not natural regen, which is not logged. **[log]** Cut-short `Restore` rows give the exact resource: of 265 stretches between them this rule explains 213, the former one 110. **[user]** Force rises by 9 and 10 at about 15.5% Alacrity. Energy follows the same rule as a **[choice]**.
- Docs: `docs/engine_mechanics.md` section 13, `docs/architecture.md`.

### 156. Deterministic stat estimator: same-name effect disambiguation & blueprint-driven hidden timed buff synthesis (`tools/estimate_stats.py`, `tests/test_estimate_stats.py`)
- Preserved raw `{effect_id}` in `_read_raw_events` / `parse_raw_txt_log` (`player_buffs_by_id`, `HitRecord.pbuff_ids`, `ParsedFight.buff_events`) so same-name colliding buffs (e.g. Pyrotech `Flame Dissipation` `eff 2` heat stacker `{4325989844779268}` vs `eff 3` `+10%` elemental damage `{4325989844779272}`) no longer erase each other on `RemoveEffect` and map deterministically to their exact blueprint `Effect.number` via `call_effect + remove_effect` transition and stacking signatures.
- Added `_synthesize_hidden_and_transition_effects` to synthesize active `[t, t + duration]` windows for unlogged `is_hidden: true` timed stat-modifying effects directly from loaded GOM blueprints (plus a Parsely `.htm` name-only transition fallback), wired cleanly into `evaluate_hit_modifiers`, `_buff_sig`, `_collect_matched_ratios`, and `solve_builds_with_engine`.
- Live verification on `op_log_recent.txt`: `Player 1` (`Powertech / Pyrotech`, IR 380) now locks IR 380 in `Engine Hit Solver` (`416` builds, **`0.07%` median raw-hit error** across 240 hits, `Mst=24700`, `Pwr=18689`, `Crit=6193`, inferring `Berserker's` implant), bringing all 4 IR 380 DPS in the 8-man raid to `<= 0.10%` median error.
- Added `test_same_name_effect_disambiguation_and_hidden_timed_buff_synthesis` (59/59 passing). No combat-math change.

### 155. Deterministic stat estimator: isolated healer path, engine cast-token proc carryover & raid/tree hardening (`tools/estimate_stats.py`, `tests/test_estimate_stats.py`)
- Added an isolated healer estimation path (`_estimate_healer_stats`, `ParsedFight.heals`, `ApplyEffect: Heal` parsing in both raw `.txt` and Parsely `.htm` logs, and `heal_fixed_meta` extraction from engine `action_type == "heal"` blueprints):
  - Triggers only on healer disciplines (`Bodyguard`, `Combat Medic`, `Corruption`, `Seer`, `Medicine`, `Medic`, `Sawbones`) when healing is primary (`>= 20` heals), with zero impact on DPS/Tank estimation.
  - Tags each heal with `__heal_tgt:<target>` so matched Crit/Normal and proc pairs compare heals on the exact same recipient (canceling target-side healing-received differences) and `_estimate_alacrity` pools per-target HoT tick intervals without cross-target timestamp interleaving.
  - Recovers Critical Rating (subtracting engine passive heal crit damage such as Bodyguard `Warden`), Alacrity, Bonus Healing (F/T) via Attack Adrenal / Power Surge / Mastery Surge or direct normal-heal fallback, `0` Accuracy rating, and Stage 2 Zeal check; includes active healers in `--all-players`.
  - Live verification on `op_log_recent.txt` (`Player 2`, Mercenary/Bodyguard IR 367, 1,297 heals / 8 boss hits): recovers `Crit ~4266 (+15.19%)`, `Alacrity ~7.41% (1.4s GCD)`, `Bonus Healing ~14354`, `Accuracy >= 100% (0 rating)`.
- Hardened raid & skill-tree estimation (`own_observed_debuffs` raid ownership isolation, physical slot caps, transitive sub-ability lookup, engine-backed `active_cast_tokens` / `carried_pbuffs` multi-hit carryover, raw `.txt` brace-ID stack regex, per-source `target_debuffs_by_src`, raid inlier Stage 2 scoring, and post-Stage-1 skill-tree inference channels A3 & D).
- Added unit tests in `tests/test_estimate_stats.py` (58/58 passing). No combat-math change.

### 154. Deterministic stat estimator: authentic 2-pass engine setup, `validate_all` branch selection, passive implant discovery & dual-tier Engine Hit Solver (`tools/estimate_stats.py`, `tests/test_estimate_stats.py`)
- Upgraded `build_engine_context` and `evaluate_hit_modifiers` to match `setup.py :: prepare_simulation`:
  - Discovers tacticals and legendary implants by both item name and internal effect names (`_fqn_name_in_observed`, e.g. `Quick Escalation` from `Hungering Blade`, `Shock Trooper` from `Combat Tech's Damage Bonus`), scoped by class via `CLASS_FQN_KEYWORDS`.
  - Populates `player.ability_db` and `player.passive_db`, preserves `EffectCollection`, skips `called_ability_fqns`, applies `dummy.recalculate_stats()` on `Operation Debuffs`, and dynamically maps live raid debuffs (`Sundered`, `Armor Reduced`, `Vulnerable`, `Assailable`, `Beat Down`, `Marked`, `Susceptible`, `Overwhelmed`) per hit in multi-player Operation logs.
  - Resolves conditional multi-branch fixed-damage actions per hit via `requirements.py :: validate_all` (e.g. `Deathmark` `+15%` DoT `coeff` branches on `Crushed`, `Discharge`, `Creeping Terror`, `Thrashing Terror`) and honors `scales_with_stack_charge` on stacking DoTs (`Bleeding (Deadly Saber)`).
- Added `_discover_passive_legendary_candidates` to automatically test purely-invisible offensive passive legendary implants (`Force Training`, `Locked and Loaded`, `Berserker's`, `Dying Precision`, `Stationary Grit`) across open implant slots.
- Upgraded `solve_builds_with_engine` into a dual-tier raw-hit solver:
  - Tier A brute-forces discrete IR 380 + Aug 318 `(guild_perk x stim x augment_split x crystal_split)` builds (+ passive implants and L85/L80 dummy armor modes) directly against raw zero-variance hits, cutting `Player 3` from `13.7%` median / `41.7%` p90 error down to **`0.18%` median / `0.71%` p90** (automatically inferring `Force Training`), and achieving **`0.02%` median error** on `Player 4` in a live 8-man Operation log.
  - Tier B (`custom_ir_fit`) fits sub-380 / mixed-IR logs continuously against raw hits (`0.01%` median error on `Player 5` IR 342 Virulence, `0.00%` on `Player 6` IR 290 and `Swampert` IR 343, `0.26%` on `Player 7` IR 343).
- Added supercrit/proc exclusion and physical bounds on `adrenal_pairs` (`[1.006, 1.050]`, fixing `Player 1`'s `BD 870 -> 13855`), multi-ability cluster preservation on `valid_ms`/`valid_cs`, and removed false `extra_cc` re-addition on tag-filtered crit buffs (`Recklessness` on DoTs).
- Added 3 unit tests in `tests/test_estimate_stats.py` (50/50 passing). No combat-math change.

### 153. Deterministic stat estimator: engine-scored raw-hit build brute-forcer (`tools/estimate_stats.py`, `tests/test_estimate_stats.py`)
- Added `solve_builds_with_engine`: precomputes each clean zero-variance hit's SwtorSim engine modifiers once (`mit * total_multiplier`, `bonus_crit_modifier`, `bonus_crit_chance`, active relic procs/Adrenals) and brute-forces every legal discrete IR 380 + Aug 318 `(guild_perk x stim x augment_split x crystal_split)` build directly against actual combat log hit damage (normals, crits, supercrits).
- Exposed under `stage2_budget_check.engine_build_solver` and printed as `[INFO] Engine Hit Solver:` in `format_report`.
- Running it on `Player 3` surfaced that `Creeping Terror` (`-34.2%`), `Discharge` (`-16.9%`), and `Thrashing Terror` (`-24.2%`) carried initial-hit vs DoT-tick `coeff` mismatches in `fixed_damage_meta`.
- Updated `build_engine_context` to track all distinct `(coeff, shp, is_tick)` branches in `fixed_damage_meta` and prefer `on_tick` branches over `on_apply` for periodic DoTs. This collapsed `Player 3`'s per-ability residuals into a **uniform `+14%` offset** (`Creeping Terror +17.6%`, `Crushed +13.9%`, `Discharge +14.0%`, `Lightning Charge +14.9%`), revealing a shared unmodeled `~1.14x–1.15x` Force multiplier/mitigation factor across `Player 3`'s hits.
- Added `test_engine_build_solver_scores_raw_hits_directly` (47/47 passing). No combat-math change.

### 152. Deterministic stat estimator: target-debuff marker separation & Critical Surge outlier guards (`tools/estimate_stats.py`)
- Fixed silent ON/OFF merging of marker target debuffs (e.g. `Deathmark` 15..1 charges, `Befall`) in `_buff_sig`: when using the SwtorSim engine, preserves presence (not stack count) of every target debuff except `hit.ability` and dummy `* Health` markers, so marker/scripted debuffs whose multiplier isn't directly visible to `evaluate_hit_modifiers` can never merge ON and OFF into one bucket.
- Fixed `Player 3`'s `Shadowcraft` ratio (`1.20096` -> true `1.38226`, `pre_cc 100.92%`, `sheet_cc_from_supercrit 35.92%` instead of `-12.61%`), allowing `solve_joint_build` to actively eliminate `fortune` (`perks=none,zeal`, `BD err 0.62%`, `CC err 0.67%`).
- Added the `>= 25%` cluster-weight support check to `valid_cs` (matching `cn_pairs` and `ms_clusters`) and guarded Crit reconciliation against physically impossible DR slopes (`implied_bonus_surge < -1%` or exceeds tertiary cap when `C0` is feasible). No combat-math change.

### 151. Deterministic stat estimator: constraint-guided joint discrete IR 380 build solver (`tools/estimate_stats.py`, `tests/test_estimate_stats.py`)
- Added `solve_joint_build` to use Stage 1 constraints (`Crit Rating` / integer window, `Alacrity` no-Zeal vs Zeal, `Accuracy` floor, `Bonus Damage`, and physically valid `sheet_crit_from_supercrit`) to jointly prune all discrete IR 380 + Aug 318 `(guild_perk x stim x augment_split x crystal_split)` builds.
- Distinguishes `matched`, `no_ir380_match` (sub-380 / noisy BD / unmodeled buff), and `skipped` (tank or missing tertiary constraints); guards against physically impossible `sheet_crit_from_supercrit` values outside `[15%, 70%]` (caught `-12.61%` on `Player 3`).
- Exposed under `stage2_budget_check.joint_build_solver` and summarized as `[INFO] Joint Build Solver:` in `format_report`.
- Added 2 unit tests (`TestJointBuildSolver`) verifying Fortune/stim/augment recovery, `no_ir380_match`, and impossible supercrit-CC safety (46/46 passing). No combat-math change.

### 150. Deterministic stat estimator: Tier 3 invisible skill-tree passive residual matching (`tools/estimate_stats.py`, `tests/test_estimate_stats.py`)
- Added unresolved skill-tree tier tracking in `build_engine_context(..., extra_tree_fqns=...)` and lazy passive blueprint inspection (`_load_tree_choice_passive_effects`, `_eval_with_choice_effects`).
- Added `_infer_invisible_tree_choices` with 3 strictly ordered, unique-winner residual channels (never guessing on ambiguous ties):
  - Channel A (`crit_damage_residual`): detects cross-ability `C0` spread collapse (`>= 4%` -> `< 1.5%`) or `C0` overflow resolution (e.g., automatically infers `T43 Hungering Force` on Hatred Assassin in live raid logs, collapsing a `10.0%` `C0` spread to `0.04%`).
  - Channel B (`passive_alacrity_residual`): infers passive Alacrity choices only when both `no_zeal` and `with_zeal` overflow the legal tertiary cap and subtracting the candidate's passive Alacrity uniquely restores feasibility.
  - Channel C (`normal_hit_damage_residual`): when Bonus Damage is independently pinned by Adrenal / Power Surge / Mastery Surge, tests ability-scoped `%` damage / armor-pen passives against observed zero-variance normal hits (`<= 1.2%` error vs `>= 3.0%` baseline and `>= 2.5%` alternatives).
- Re-runs estimation once with inferred tree FQNs enabled, records them under `meta.inferred_tree_choices`, and prints `[INFO] Inferred Skill Tree:` in `format_report`.
- Added `_estimate_crit_from_predicted_normals` fallback: when no direct `Crit/Normal` pairs exist (e.g. 100% crit rate on zero-variance abilities or disjoint buff states) and Bonus Damage is independently pinned by Adrenal / Power Surge / Mastery Surge, predicts clean normal damage via the engine (cross-checking against any observed clean normals within 1.5%) to recover `Crit Rating` (`method: engine_predicted_normal_crit_ratio`).
- Added 4 unit tests (`TestTier3InvisibleTreeInference`) covering Channels A, B, C, ambiguous-tie guard, and zero-normal-hit predicted-normal Crit recovery (44/44 passing). No combat-math change.

### 149. Node viewer: raid bosses and which defensive cooldowns work on their attacks (`src/extractor/viewer_bosses.py`, `src/extractor/viewer_data.py`, `src/extractor/viewer_server.py`, `tools/node_viewer_ui.html`)
- New "Raid bosses" page: pick a fight and a discipline to see every attack that deals damage (how it hits, damage type, area, cooldown, who uses it) and what each defensive cooldown does against it. 68 fights; a fight is a folder of ability paths, the same for every difficulty. API: `/api/bosses`, `/api/boss`.
- Rules use the game files only **[data]**: weapon slots, `cbtSpellTypeEnum`, `cbtDamageType`, tags, the stats a cooldown changes, and the filters on its `on_pre_damage_taken` trigger. So Saber Reflect does nothing against melee and `is_aoe` attacks, and Saber Ward's 25% absorb is Force / tech only. Protections that need a talent or implant say so. "Not known" where the files do not say (hits that store no kind).
- All 48 disciplines, grouped by `disDisciplineRole` (`ViewerData.players`); the first version had only the six tanks. Listed is every active ability that protects you when used: defense, damage reduction, damage taken, shield chance / absorption, absorbs, reflects, healing, max health, or lower boss accuracy, with its stacks, ticks and what it needs. Those under 10% even with every stack and tick are behind "Show minor effects" **[choice]**. The first version listed only cooldowns of 30 s or more and 10% or more, without shield and healing.
- What the game tags `tag.abl.utility.is_dcd` comes first and is never folded away **[data]**. "Show minor effects" also holds plain heals and, for healers and damage dealers, attacks that protect a little (`folded`) **[choice]**.
- Area damage reduction (`modify_meta_stat` 46 on `is_aoe`) counts on area attacks only: Entrench, Hunker Down, Evasion, Chaff Flare and others.
- Corrected: Advanced Terminator Droid / Suppression Droid were shown as -10% boss accuracy, but like Diversion (Sniper) they leave out `tag.abl.npc.raid_boss` **[data]**.
- A shield for an ally (Static Barrier, Force Armor) is listed with "if you cast it on yourself"; the files do not say you can **[choice]**.
- Other protection that goes to an ally (Guard, Intercede) is not listed: `target_overrides` and the ability's target rule say who gets an effect **[data]**. Two rules are not in the files and come from the user **[choice]**: a shield stops only kinetic, energy and weapon damage, and nothing stops `cbtDamageGod`. Healing is still shown there, since it does not depend on the attack.
- Protection that a passive or talent adds when an ability is used is counted and named (`set_off_part`): Overcharge Saber's 25% damage reduction for Darkness is stored in Premonition. Not counted: gear, talents that change the ability itself, and what follows from the damage an ability deals.
- Fights are grouped by operation and carry the game's own fight names, in the order the raid lists them **[data]**: a raid (`phsRaidPrototype`) lists each fight with a name and an NPC, and that NPC belongs to an ability folder; the operation is the one the achievement texts name with those fights. So Hutt Palace and Karaggas Palace are both Karagga's Palace. Raids whose texts name no operation are under "Single-boss raids" **[choice]**. A folder the raid does not list keeps the names of its bosses.
- Every answer says why: under each cooldown what it works on (`rule_text`), in a cell the property of the hit that decided it (`reason`), such as "kinetic damage" for a shield or "Force attack" for a "No" on Deflection. Stacks, ticks and triggers are small print (`protection_detail`). Two fights carry the user's names instead of the raid list's: Soa ("The Infernal One") and Dread Council ("The Dread Masters") **[choice]** (`OUR_NAMES`).
- An attack inside a folder of adds that no enemy lists belongs to the add the folder names (`adds_of_folder`: `adds.beam` is the NPC `add_beam`, Lance).
- Newer raids (Dxun, R4 Anomaly, Children of Nul) start their attacks by script, so those are marked "Not in a boss's list": they may also be unused. Not checked against combat logs.
- Tests: `FightTests`, `CooldownTests`, `ServerTests` in `tests/test_node_viewer.py`. No engine or combat-math change; no database rebuild needed.

### 149. Deterministic stat estimator: Tier 1 polish (`--player` / `--all-players`, tank guard, zero-var Crit safety & same-ms buff tracking) (`tools/estimate_stats.py`, `tests/test_estimate_stats.py`)
- Added `list_txt_players`, `parse_raw_txt_log(..., player_name=...)`, and CLI flags `--player NAME` and `--all-players` for inspecting any or all players directly in raw `.txt` Operation logs.
- Added tank-discipline guard (`_is_tank_discipline`) to suppress bogus DPS Crit budget fallbacks / DPS Zeal inference on tank specs (`Darkness`, `Immortal`, `Shield Tech`, `Kinetic Combat`, `Defense`, `Shield Specialist`), fixed the `alac == 0%` Zeal tie-break (`unknown` instead of `likely_with_zeal_5pct`), and required `>= 3` pairs when `zero_var` is empty to prevent noisy single-pair weapon-variance Crit ratings.
- Added same-millisecond (`<= 0.001s`) buff-consumption carryover (excluding duration-based stat procs/adrenals) in both `parse_parsely_html` and `parse_raw_txt_log` so consumed buffs like `Hungering Blade` keep their pre-removal stack count on the triggering hit.
- Added 3 unit tests in `tests/test_estimate_stats.py` (40/40 passing). No combat-math change.

### 148. Deterministic stat estimator: engine-evaluated modifier pairing, 48-discipline resolution & Stage 2 discrete Mastery/Power solver (`tools/estimate_stats.py`, `tests/test_estimate_stats.py`)
- Upgraded `_buff_sig` and `_collect_matched_ratios` to key hits by their exact `evaluate_hit_modifiers` tuple `(mit * total_multiplier, bonus_crit_modifier, bonus_crit_chance)` + ticking DoT self-stacks + active stat-proc/canonical raid debuffs when `eng` is available, collapsing unrelated raid HoTs, boss markers, and other players' DoTs (plus dominant tight mode extraction `_dominant_tight_hits` on interleaved zero-variance `Crit/Normal` buckets).
- Extended `build_engine_context` to fall back to matching `tab_name` and `package_name` inside discipline JSONs, resolving all 48 disciplines including GOM slug aliases (`Powertech / Pyrotech` -> `firebug.json`, `Vanguard / *` -> `specialist/*.json`, `Shadow / Kinetic Combat` -> `combat.json`, `Operative / Medicine` -> `medic.json`), and checked crit-chance buff discovery per branch so `Berserk` and `Zen` are discovered automatically.
- Added multi-path autocrit `ms_super_ratio` fallthrough when a non-autocrit `ms_super_ratio` cluster is absent or rejected by `MIN_PLAUSIBLE_MASTERY_UNBUFFED`, added `ms_clean` `[1.05, 1.15]` modal-support filtering, and added a supercrit-contaminated `Critical Surge` guard.
- Added Stage 2 discrete IR 380 brute-force solver `solve_discrete_mastery_power` as a clearly labeled fallback (`stage2_discrete_gear_solver`) for non-supercritting IR 380 specs when Stage 1 has no Mastery signal (gated on `min_tertiary >= 9500` and `±3%` Bonus Damage match).
- Added unit tests in `tests/test_estimate_stats.py` (37/37 passing). No combat-math change.

### 147. Deterministic stat estimator: analytic DR inversion, Crit rounding windows, calibrated relics & Mastery guard (`tools/estimate_stats.py`, `tests/test_estimate_stats.py`)
- Replaced 70-step bisection in `invert_dr_delta` with the exact closed-form analytic inverse (`d * ln(delta_pct / (cap * (1 - exp(delta_rating / d))))`).
- Added `compute_crit_rating_window` to compute exact integer-rounding `[lo, hi]` Crit Rating bounds (`crit.rating_window`) across matched Crit/Normal pairs (covering both nearest-integer and truncating display).
- Tightened adrenal-calibrated relic proc snapping to `<= 0.5%` (with independent `Mastery Surge` / `Power Surge` tracking), and added engine-calibrated sub-tier relic proc inference (`engine_calibrated_relics`) from zero-variance normal hits when no Attack Adrenal was used (handling early/mixed Level 85 relics such as `MS=4220` + `PS=4630`).
- Added `MIN_PLAUSIBLE_MASTERY_UNBUFFED` (`8000`) guard on `mastery_surge_supercrit_shift` to reject noisy secondary clusters (allowing fallthrough to `supercrit_sheet_crit_inversion`), and stripped trailing empty `()` parens on buff names in `parse_parsely_html`.
- Added multi-path supercrit `Mastery Surge` contrasts (`b -> b+MS`, `base -> b+MS / B`, `MS -> b+MS / (B/L)`) for short autocrit windows (`Zen`, `Berserk`, `Shadowcraft`, `Recklessness`).
- Added 4 unit tests in `tests/test_estimate_stats.py` (34/34 passing). No combat-math change.

### 146. Game node viewer by class & protected name lists (`tools/node_viewer.py`, `tools/node_viewer_ui.html`, `src/extractor/viewer_data.py`, `src/extractor/viewer_server.py`, `src/extractor/hashlist.py`, `src/extractor/gom_cache.py`, `src/extractor/stable_ids.py`)
- Added a local replacement for browsing nodes on Jedipedia: `.\tools\pyclean.exe tools\node_viewer.py` (port 8790, this computer only). Pick a discipline to see everything it loads, grouped by discipline package, skill tree, combat style package, class package, and implants / tacticals (matched by the class label in the item's own FQN). Entries that are replaced, tree-only or listed by the class package alone are marked.
- Each node shows its decoded effects, conditions and triggers, what it acts on and what acts on it within the class (exact ability or tag matches only), which class / ability / talent nodes use it, and its raw fields. Search opens any of the game's nodes by path or ID; names are searchable for class abilities, talents and implants.
- Every effect has an "Applied by" line: using the ability or having the passive, the effect that calls it (linked by name, with its trigger, limit, chance and conditions), or another ability that fires it (`effect_callers`, `ability_casters`). Trigger numbers confirmed by the engine or `docs/engine_mechanics.md` are written in words (melee / ranged, "at most once every 1s", "at least 3 stacks"); unconfirmed ones stay as stored.
- Effects set off by hits or ability use list the class's own abilities that can do it (`damage_hits`, `sets_off`: kind of hit, tags, named ability), and an attack's Interactions list what its hits set off. Checked on Deadly Saber (Annihilation) in 8 December 2026 combat logs: Vicious Slash, Dual Saber Throw, Ravage, Vicious Throw, Rupture, Annihilate, Battering Assault and Force Charge all apply the bleed; no bleed belongs to a Force attack. The log prints an attack's damage up to 0.8 s after the hit counts, so bleeds have to be matched to the button press as well.
- Visual views (2026-12-25): a class map (grid of what acts on what, filtered by kind, `class_links`, `/api/map`); a "Diagram" tab per node (which effect applies which, what sets each off, and bars for effect lengths with their ticks); a web of connections above the Interactions tables; and an icon view of the class list. Interactions now also list the kinds of hit a node reacts to under what it acts on (`node_links`); before, that link only showed on the attack's page.
- "In short" on every ability / talent, pair pages and reasons (2026-12-25, `src/extractor/viewer_effects.py`): what it does, by how much, and which of the class's abilities get it. Rules use the game files only: stat paths and number formats from `modStatData`, weapon slots (`cbtSlotEnum`), `cbtSpellTypeEnum`, `cbtDamageType`, positive / negative effect slots. A change that names no ability (Force Training: +3% melee and Force damage) now lists every attack of that kind; before, it had no links. Two abilities open as a pair with the reason, trigger and conditions, also beside the class map; clicking a name on the map shows only its connections, and the way back keeps the map's place.
- Links name what they need (2026-12-25, `requirements`): the talents, abilities and gear that every way of starting an effect checks for ("+10% damage done per stack, only with the Reckless Slaughter set bonus"), on pair pages, the Interactions table and beside the class map. Pair pages also show each way the effect starts, from using the ability on. Stat changes of effects that scale with their charges say "per stack". Alternatives with details of their own each get a line, with "or" between them, and the other side's version of an ability is only in the tooltip.
- Cooldowns read the same however the game stores them (2026-12-26, `viewer_effects.py :: cooldowns`): "At most once every 15s" on the trigger, for the trigger's own limit (`interval_61`) and for an effect that only blocks the next one (Bloodletting, Raze, Mad Dash). An effect counts as a cooldown when it has a duration, neither the decode nor its raw node has an action, and its own ability checks that it is gone; the line is only used where the cooldown starts at the same moment under no further checks, otherwise the check stays ("the 20s cooldown isn't running"). Hidden ones lose their box, visible ones (Satiated) keep it. The line says "per target", "less with Alacrity" (`effIgnoreAlacrity` false) and which other triggers or abilities share it. Striped bars show it under the effect's length. The line names what it limits ("Bloodletting can trigger once every 15s") when that effect starts nowhere else without the cooldown and nothing else shares the line; one cooldown behind several triggers (Raze, Force Strike) is told once, in the box before they split, and each trigger only says "if Raze is ready".
- The class-name guess for melee / ranged weapon hits is gone: all 1,583 damage hits checked across the 48 disciplines store their kind. Triggers with a tag now also check the kind of hit (Recklessness's melee trigger no longer links to Death Field). Branches that the data limits to another discipline, or to an ability only other disciplines load, are left out (also from the diagram) and marked "Never runs for this discipline" in the effect details (Recklessness's melee critical chance needs Deception's Lightning Critical). `has_ability` with rank 0 is read as "has it", which fits that passive's tooltip.
- Clearer wording and a new diagram (2026-12-25): "In short" and the "Diagram" tab now come from one outline per ability. Conditions are sentences, and those the discipline settles are gone (`settle`: abilities it always has, its own discipline). Tags show as names that link to the ability, as buttons with its icon (`tag_names`), a repeated effect is written out once, and hidden timers read "0.1s later". Branches stored as "only if the others did not run" (`run_if_none_ran`) now read "Otherwise" (only right after the branches it covers; elsewhere it names the check, "unless the target has your Crushing Darkness", and when it is made; it follows the stored chain: all of if / else if / else on Obliterate, only the last block member on Creeping Terror; a branch counts as never running only if the one before it always goes off on the same event); before, both seemed to run. Weaker and stronger versions of a hit show the difference when every stored part grows by the same share, the weapon part included (`variants`: Discharge with Deathmark, 15%); otherwise "stronger version" with the stored numbers on hover (Leeching Strike: 15% on two parts, 2.9% on the weapon part). Restored energy takes its name from the raw action (`effAction_RestoreForce`). The diagram runs left to right with boxes sized to fit the page; each box says when and what, and clicking one lights up what leads to it. "Effects in detail" and "Raw fields" keep the stored values.
- The game files are read once into `data/extractor/viewer/live.db` (about 690 MB, git-ignored); `--refresh` reads them again after a patch, and the page warns when the game has been updated since.
- The Jedipedia name lists (`hashes.bin`, `gom.js`, `fnv1a64.js`) are now checked before they replace the saved copies: an error page, empty or cut-off download, or no connection prints `[WARN]` and keeps the saved list. The previous list stays as `.bak`.
- Verified on live data: 2,461 decoded abilities / talents identical to `data/extractor/live/parsed`, baseline lists of all 48 disciplines match. Tests: `tests/test_node_viewer.py` (16), `tests/test_extractor_name_lists.py` (4). No engine or combat-math change. `dist/` was not rebuilt.

### 145. Deterministic stat estimator: dynamic armor-pen stats & blueprint Alacrity/off-GCD discovery (`tools/estimate_stats.py`, `tests/test_estimate_stats.py`)
- Updated `evaluate_hit_modifiers` in `tools/estimate_stats.py` to call `player.recalculate_stats()` after attaching active `pbuffs` (and restore base effects/stats in `finally`), so dynamic player-stat buffs such as `Penetrating Death` (`STAT_cbt_armor_penetration`, `+12.5%`/stack) are automatically applied in `handle_mitigation`.
- Extended `build_engine_context` to discover per-spec temporary `alacrity_buffs` (authoritative GOM stats `255`/`256`/`257`/`274`) and `off_gcd_abilities` (`triggers_gcd is False`), and to include `player.instant_reduction_bonus()` in `passive_alacrity` (e.g., Arsenal/Carnage `+3%`).
- Updated `_estimate_alacrity` to filter out blueprint-discovered `off_gcd_abilities` before GCD cast-delta calculation and exclude hits under temporary `alacrity_buffs` when measuring steady-state periodic tick intervals.
- Added unit tests `test_evaluate_hit_modifiers_applies_dynamic_armor_penetration` and `test_blueprint_alacrity_buffs_and_off_gcd_filtering` in `tests/test_estimate_stats.py` (30/30 passing). No combat-math change.

### 144. Deterministic stat estimator: recursive Phase 1 Fortune detection & per-hit Bonus Damage modifiers (`tools/estimate_stats.py`, `tests/test_estimate_stats.py`)
- Upgraded `_measure_bonus_damage_multiplier` and the `engine_base_damage_normal_hits` fallback in `tools/estimate_stats.py` to evaluate per-hit `evaluate_hit_modifiers(eng, ...)` (accounting for active buffs/debuffs such as `Deathmark`, `Penetrating Death`, and `sub30` per hit instead of static `fixed_damage_meta`).
- Added recursive Phase 1 Fortune (`+5%` Crit Chance guild perk) detection in `tools/estimate_stats.py`: direct supercrit sheet-crit residual (`measured_fortune_5pct`) when `Mastery Surge` pins Mastery, and recursive `max_feasible_mastery(budget)` cap-overflow detection (`inferred_fortune_5pct`) when no `Mastery Surge` is present, respecting mutual exclusion with `with_zeal_5pct`.
- Added unit tests `test_phase1_recursive_fortune_without_mastery_surge` and `test_engine_normal_hit_bd_uses_per_hit_active_modifiers` in `tests/test_estimate_stats.py` (28/28 passing). No combat-math change.

### 143. Active buffs showcase overhaul (`src/swtorsim/metrics.py`, `src/swtorsim/abilities.py`, `src/swtorsim/effects.py`, `src/swtorsim/entities.py`, `src/swtorsim/setup.py`, `src/swtorsim/class_buffs.py`, `src/swtorsim/web_gui.py`, `src/swtorsim/cast_timeline.py`, `src/swtorsim/rotation_builder.py`, `tools/simulator_ui.html`, `tools/rotation_timeline_ui.html`)
- Added `is_hidden` to `Effect` (`abilities.py`) and `is_hidden` + `icon` to `ActiveEffect` (`effects.py`); added `extract_effect_meta`, `effect_meta`, stack-segment tracking (`stack_segments`, time-weighted `avg_stacks`, `avg_window`), `build_buff_rows`, and `build_timeline_buff_windows` in `metrics.py`.
- Wired metadata logging across `entities.py`, `abilities.py`, `setup.py`, and `class_buffs.py` so dynamic buffs/procs, target DoTs, target debuffs, permanent passives/class buffs/dummy debuffs, lockouts, and hidden helpers are classified cleanly.
- Upgraded the Simulator **Buffs & Debuffs** tab (`tools/simulator_ui.html`): category filter pills (`All Dynamic`, `Player Buffs`, `Target DoTs`, `Target Debuffs`), opt-in toggles for `Passives / Static` and `Lockouts / Hidden`, search filter, SWTOR icons, Gantt time-axis ruler with vertical gridlines, distinct category colors, stack progression hover tooltips, row selection highlight, and sortable summary table with `Avg Stacks` and `Avg Dur`.
- Fixed **Cast Timeline** (`tools/rotation_timeline_ui.html`, `web_gui.py`, `cast_timeline.py`, `rotation_builder.py`): excluded passives/hidden/lockouts from `buff_windows`, added `All buffs` and `Target DoTs` toggles with separate color-coded groups, unified Dry-Run previews to emit exact `buff_windows` from `sim.tracker.effect_history`, lifted the 6-buff truncation on cast tooltips, and formatted stack counts (`(xN)`).
- Updated CLI `Metrics.print_buff_breakdown` to omit passive/hidden/lockout effects by default (`include_passives=False`).
- Tests: `tests/test_buff_showcase.py` (6/6 passing). No combat-math change. `dist/` was not rebuilt.

### 142. Mobile responsive web pages & mobile Pyodide worker cap (`tools/*_ui.html`, `tools/web/pyodide_client.js`, `dist/`)
- Added `@media (max-width: 900px)` and `@media (max-width: 520px)` responsive layout to `tools/simulator_ui.html` (`viewport-fit=cover`, single-row compact mobile header, single-pane `Setup` / `Results` switcher with compact bottom nav + mirrored `Run` button and duplicate top `#runSimBtn` hidden on mobile, compact `.run-control` and slimmer 2-column KPI strip including Monte Carlo's 6-card strip, 5-column short pill result tabs, zero-sideways-scroll mobile card lists for Ability Breakdown with tap-to-expand details & sort dropdown, Buffs & Debuffs, Combat Event Log, Run History, and Baseline Comparison, stacked Gantt rows, and 16px mobile form controls).
- Added mobile responsive 3-tab bottom shell (`Loadout` | `Rotation` | `Save & Sim`) and single-row compact header with on-demand `Load` selector toggle to `tools/rotation_builder_ui.html`.
- Added mobile responsive `@media` polish to `tools/rotation_chart_ui.html`, `tools/rotation_timeline_ui.html`, `tools/rotation_map_ui.html`, `tools/debugger_ui.html`, and `tools/galactic_axiom_ui.html`.
- Wired `setMobileView` into `renderAllResultPanels` (auto-switches to Results on mobile when a run completes) and `openSidebarSection` (auto-switches to Setup when jumping from start-card steps).
- Capped default Pyodide Web Worker concurrency to `1` on mobile / low-memory devices (`isMobileDevice`) in `tools/web/pyodide_client.js` (honoring explicit `localStorage` overrides) to prevent mobile browser tab OOM crashes.
- Rebuilt `dist/` via `tools/build_web_release.py`.
- Tests: `tests/test_mobile_ui.py`, `tests/test_env_switch_ui.py`, `tests/test_debug_web_build.py`. No combat-math change.

### 141. Run config picker opens on Empire (`tools/simulator_ui.html`)
- The start-card config step and the sidebar run-config picker now open on the Empire tab when no config is loaded. A loaded config still opens on its own faction (or Custom, when it has none).
- Tests: `tests/test_run_config_class_spec.py :: RunConfigEnvironmentTests.test_simulator_run_config_picker_defaults_to_empire`. No combat-math change. `dist/` was not rebuilt.

### 140. Live/PTS switch labels and PTS locked (`tools/simulator_ui.html`, `tools/rotation_builder_ui.html`, `tools/debugger_ui.html`)
- The simulator and rotation builder header buttons now read **Live (8.0)** and **PTS**. The PTS button is disabled, so it cannot change the data set. The debugger data menu uses the same labels, and its PTS option is disabled.
- Loading a saved config whose environment is PTS can still call `setEnvironment` and select that data. The header control itself cannot.
- Tests: `tests/test_env_switch_ui.py`. No combat-math change. `dist/` was not rebuilt.

### 139. Live extractor item rating defaults to 380 (`run_extractor.py`, `src/extractor/config.py`)
- A live extract with no `--item-rating` now uses 380, the same default PTS already used. `run_extractor.py` prints that rating, and `src/extractor/main.py` resolves the same default. An explicit `--item-rating` still wins.
- Tests: `tests/test_extractor_item_rating.py`. No combat-math change. Existing `data/extractor/live/` was not re-extracted.

### 138. Compare 1.3 yellow (Mastery+Crit) vs 1.4 red (Mastery+Power) (`tools/compare_13_14_builds.py`)
- New CLI over DR-listed run configs: skips any with a non-empty `stats_override`, then runs each remaining config twice with forced `stats_path` / `relic_fqns` (1.3 yellow + Mastery/Crit vs 1.4 red + Mastery/Power). Relic FQNs come from `dr_config.json` when present.
- Prints a four-column table: Spec, DPS 14, DPS 13, Diff (absolute, 14 minus 13). No engine or combat-math change.

### 137. Full live + PTS re-extract and web release (`data/extractor/`, `tools/web/icons`, `dist/`)
- Deleted the previous live and PTS trees (plus cached `hashes.bin`, `gom.js`, `fnv1a64.js`), then parsed-only re-extracted with icons: Live from the default Linux Steam path (`~/.steam/steam/steamapps/common/Star Wars - The Old Republic/Assets`, item rating 344: 48 disciplines, 1717 abilities, 1214 icons) and PTS from `/home/sinrai/Downloads/liveqa/Assets/` (item rating 380: 48 disciplines, 1847 abilities, 1304 icons).
- All six Sorcerer/Sage discipline files now list both Energizing Speed passives (`abl.itm.setbonus.sow.inq_con.sorc_sage.dmg_burst_02` and `_4piece`).
- Rebuilt `dist/` from a clean folder. Unused mixed-case leftover icons (`backflips.png`, `creeping_terror.png`, `poisonmeat.png`, `takedown.png`, and CamelCase copies such as `forceCharge.png`) were dropped; `tools/web/icons` was replaced from the new extract (1304 PNGs, lowercase names).
- Tests: `python3 -m unittest discover -s tests -p "*test*.py"` — 873 tests, 1 failure, 4 skipped. Pre-extract the same run had 2 failures and 1 error (`test_12b` / `test_12c` Corrosive Dart reset-timer); those two pass on the new data. Remaining failure: `test_sniper_has_casts_and_channels_with_ticks` (1.7 vs 1.8 busy), unchanged, not fixed. No combat-math change.
- DPS (same seeds, all saved `data/run_config/` configs): 21/22 identical. Madness 55841.07 -> 55841.43 (+0.36, +0.00%). Medicine skipped (missing rotation file), same as before.

### 136. `quick_run_all` prints rotation deadlocks (`tools/quick_run_all.py`)
- After each spec, the script prints `[WARN] <spec>: deadlock detected (n/N runs)` when `permanent_stall` is set (TEST) or any Monte Carlo iteration deadlocks (BATCH), including up to 10 deadlocked seeds.

### 135. CLI and UI used different data for the same run config (`src/swtorsim/run_config.py`, `src/swtorsim/config_load.py`, `src/swtorsim/web_gui.py`, `main.py`, `tools/simulator_ui.html`)
- Shipped configs have no ``environment`` field and keep ``spec_path`` under ``data/extractor/pts/``. The CLI treated a missing field as Live (7.9) unless ``--pts`` was passed; the simulator page defaults to 8.0 and, when Live was selected, remapped the discipline to live data without switching the header. A Vengeance TEST fight with the same payload already matched (49,675.1 DPS); the mismatch was which data set the form loaded.
- ``load_run_config`` now infers PTS from a ``/extractor/pts/`` discipline path (same rule the diminishing-returns loader already used). The simulator reports that file environment and switches to it before applying the preset. Saved configs write ``environment``. ``load_from_run_config`` applies ``stats_override``. The CLI ``Tester`` gets ``config.seed``.
- Tests: `tests/test_run_config_class_spec.py :: RunConfigEnvironmentTests`. No combat-math change.



### 134. drMPC subtitle shows Alacrity Rating before the relic pair (`src/diminishing_returns/config.py`, `src/diminishing_returns/runner.py`, `tests/test_dr_plots.py`)
- The derivative plot (`drMPC_*.png`) second subtitle line is now `{Alacrity Rating} Alacrity | Mastery + Crit Relics` (example: `5994 Alacrity | Mastery + Crit Relics`). The rating is the spec's build after `stats_override`. The relics plot is unchanged.
- Tests: `tests/test_dr_plots.py`. No combat-math change.

### 133. Linux test failures: Windows PYTHONPATH fixtures and a flaky Agitating Energies hit (`tests/test_pool_worker_environment.py`, `tests/test_simulation_integration.py`)
- The pool-worker tests build a Windows `PYTHONPATH` (`C:\...`) and split it on `os.pathsep`. On Linux that separator is `:`, so the drive letter breaks the path and three assertions fail. Those tests now split and take basenames with `ntpath`, which is what Windows does.
- `test_12_agitating_energies_refreshes_dot_and_triggers_damage` set accuracy to 1.10 and left the dummy's default 0.10 defense. `1.10 - 0.10` is just under 1.0 in floating point, so the Followthrough tick can miss and the hit count stays flat. The dummy's defense and resistance are 0 for that test. No combat-math change.

### 132. PTS data is the liveqa client; the PTS button reads 8.0 (`data/extractor/pts/`, `data/mirrors_pts.json`, `data/mirrors.json`, `tools/simulator_ui.html`, `tools/rotation_builder_ui.html`, `src/extractor/myp_archive.py`)
- Re-extracted `/home/sinrai/Downloads/liveqa/Assets` into `data/extractor/pts` at item rating 380 (parsed only, with icons: 48 disciplines, 1847 abilities, 1304 icons). The live tree was not replaced. This client does not match the previous PTS extract, and nothing was checked against it.
- liveqa archives are `swtor_main_*.tor` (102 files, none named `swtor_test_`). A PTS extract of a folder with no `_test_` archives now reads the archives that are there (`src/extractor/myp_archive.py`). A folder that still has `swtor_test_*.tor` is unchanged. The same fallback is in `dedicatedabilitydataswtorsextractor`.
- Mirror table regenerated from that client: 1,081 pairs copied to `data/mirrors_pts.json` and `data/mirrors.json`. `data/mirrors_live.json` was not replaced.
- The PTS header button in the simulator and the rotation builder now reads `8.0`. The default environment stays PTS. The Live button stays `Live (7.9)`.
- Full web release rebuilt. `dist/swtorsim_assets.zip` contains both `data/extractor/live/` and `data/extractor/pts/`, and the new `data/mirrors_pts.json`.

### 131. Run configs point at the rotation and build files on disk (`data/run_config/`)
- Every `rotation_path` now points at the matching `data/rotations/<class>/<spec>/<Spec>_Rotation.json`. The previous paths named `data/rotations/custom/...` files (and a few preset names with spaces) that are not in the tree.
- Darkness, Immortal, and Shield Tech `stats_path` now point at `data/builds/L85_Tank_14gcd.json`. Telekinetics now points at `data/builds/L85_13gcd_yellow.json`. The `data/builds/custom/` files those configs named are not in the tree.
- `spec_path` values were already valid. Line endings in `data/run_config/`, `data/rotations/`, and `data/builds/` are LF.
- `tests/test_mirror.py` expects the Arsenal rotation mirror to land on `Gunnery_Rotation.json`, matching the renamed source file.

### 130. Channel clip policy: time after start instead of cast % (`src/swtorsim/rotation.py`, `src/swtorsim/rotation_builder.py`, `tools/rotation_builder_ui.html`, `tests/test_cast_clip.py`, `tests/test_frame_timing.py`, `docs/engine_mechanics.md`)
- Replaced `cast_min_progress` (fraction of timed cast) with **`channel_min_seconds`** (seconds elapsed since channel start) in `rotation.parse_clip_policy` / `_clip_timing` and `rotation_builder.normalize_clip`. Clip policies now apply to channels only (timed casts are never cancelled by `clip`).
- When both `channel_min_ticks` and `channel_min_seconds` are set on a step, both must be met (`clip_wake_time` wakes at the later of the two; `started_at + channel_min_seconds >= ends_at` never clips).
- Rotation Builder UI (`tools/rotation_builder_ui.html`): replaced the `cast %` input (`max="1"`, `step="0.05"`) with `after time` (`channel_min_seconds`, `min="0"`, `step="any"`, `s` suffix, no upper cap) and updated the collapsed badge (`after <N>s`).
- Tests: updated `tests/test_cast_clip.py` (22/22 passing, incl. off-grid seconds, on-GCD floor, combined tick+time gate, and UI contract) and fixed `EarlyEndTests._setup` in `tests/test_frame_timing.py` (`target.combat_distance = 0.0`, 38/38 standalone).

### 129. Add Zhorrua to Contributors (`CREDITS.md`, `tools/credits_modal.js`, `dist/CREDITS.md`, `dist/credits_modal.js`)
- Added **Zhorrua** (`Making most of the presets`) to the `## Contributors` list in `CREDITS.md`, the `FALLBACK_HTML` in `tools/credits_modal.js`, and their `dist/` copies.
- Verification: `.\tools\pyclean.exe -m unittest discover -s tests -p "*test*.py"` ran 1135 tests, all passing (`OK`).

### 128. Dispatch `on_damage_taken` before `on_damage_dealt` (`src/swtorsim/events.py`, `tests/test_hit_group.py`, `docs/engine_mechanics.md`, `docs/parsely_audit_report.md`)
- `HitGroup.release` and `DamageHit.resolve` now dispatch `on_damage_taken` before `on_damage_dealt`, matching SWTOR server log order (confirmed across 16/16 `Shock` casts with `Lightning Torrent` in `audit_parses/Lghtning.htm`: `RemoveEffect : Crushed (Crushing Darkness)` on `on_damage_taken` always fires before `Lightning Torrent` / `Lightning Effusion` / `Galvanized` on `on_damage_dealt`, with 0 `Crushed` ticks before `Shock_6` re-applies `Crushing Darkness` ~1s later).
- Fixes PTS Lightning (`Lightning Torrent` stripping itself on `on_damage_dealt` before `Crushed (Crushing Darkness)` checked `has_effect(force_lightning_lightning_buff)` on `on_damage_taken`) and its PTS Telekinetics Sage mirror (`Kinetic Channel` / `Crushed (Force)`). Live 7.x has neither buff and is mechanically unaffected.
- `tools/gen_debug_engine.py --check`: up to date (`events.py` is not traced).
- Tests: updated order assertions and added `test_on_damage_taken_sees_buff_removed_by_on_damage_dealt` and `test_pts_lightning_shock_removes_crushed_before_lightning_torrent_is_stripped` in `tests/test_hit_group.py` (15/15). Full suite: `868` tests, 100% pass.
- DPS baseline: 0.00% diff on Darkness, Fury, Hatred, Immortal, Pyrotech, and live Carnage; single-seed RNG stream divergence on Dirty Fighting (`-0.72%`), Lethality (`+2.30%`), live Arsenal (`+1.62%`), and live Marksmanship (`+1.06%`) confirmed as noise over 10 seeds (`-0.75%`, `+0.25%`, `-0.55%`, `-0.02%`, all within ~1.5 SE).

### 127. Debugger: "What this proc did" in the fired-proc detail (`src/swtorsim/debug/debug_api.py`, `tools/debugger_ui.html`, `tests/test_debug_proc_effects.py`)
- Clicking a fired proc (timeline marker, proc row or event log row) now shows a **What this proc did** list right under its "why it procced" text: resource gained or spent (amount, before and after), buffs and debuffs applied, refreshed, restacked or removed (duration, stacks), and the hits or other procs it set off (clickable). A proc that fired but left nothing recorded says so.
- `run_trace` returns a new `proc_effects` list (`debug_api.proc_effects`): the `resource`, `buff_apply`, `buff_refresh`, `buff_stack` and `buff_expire` events whose cause is a fired proc's own event. Only direct children, so passive regeneration never appears under a proc. Nothing new is recorded; the cause links already existed. Engine files and the generated copies are untouched.
- The proc's "Caused (n)" list (capped at 12) is no longer shown for fired procs, since the new section replaces it. Hits and casts keep it.
- Limits: apply / tick / end triggers of an effect (kind `lifecycle`) have no event id in the trace, so their effects cannot be linked; the panel says so. Cooldown changes and charge changes are not traced at all.
- Tests: `tests/test_debug_proc_effects.py` (`ProcEffectsSelectionTests`, `TracedProcEffectsTests`). Checked in the debugger on a scratch port with the Hatred config: Fulguration shows "+5.0 force 54.1 -> 59.1", Befall shows "refreshed to 4.0s".

### 126. Skill tree choices on the Share Image (`tools/share_image.js`, `tools/simulator_ui.html`, `tools/rotation_builder_ui.html`, `tests/test_share_image.py`)
- Every share image (summary, separate rotation image, Rotation Builder image) now has a **SKILL TREE CHOICES** card at the bottom of the image, just above the footer: one icon per chosen option with its level and name, highest level first, and a pick code line (`L85:1 L80:2 ...`) under it. Levels with no pick are left out. At most 8 icons per row, rows balanced (9 picks -> 5 + 4). A missing icon shows the slot number instead. With the rotation on the summary card the image has one strip, not two.
- `ShareImage.treePicks(tree, choices)` (new, exported) builds the list; both pages put it in `_shareContext.treePicks` (simulator: `CURRENT_SKILL_TREE` / `CURRENT_CHOICES` at run time; builder: `currentLoadout.skill_tree` / `choices`). `shareIconNames` also loads the pick icons.
- Tests: `ShareImageUiContractTests.test_tree_choices_strip_is_wired_on_both_pages`. Full run: 732 tests, same 7 failures and 18 errors as before the change. Checked the painter on a scratch page (9 picks, one without an icon): layout, icons and the code line draw correctly; not checked inside a full simulator run. No combat-math change. `dist/` not rebuilt.

### 125. Custom / Pre-set dropdowns look the same everywhere (`tools/simulator_ui.html`, `tools/rotation_builder_ui.html`)
- The simulator's run config, build, and rotation dropdowns and the Rotation Builder's rotation dropdown all use two groups, **Custom** then **Pre-set**. Before, run configs and builds said "★ My Custom Files" / "Preset Configurations" / "Preset Builds", and custom items had a star and ".json".
- Items show the file name without ".json", with underscores as spaces (`Annihilation_Parse_float.json` -> "Annihilation Parse float"). The simulator uses one helper, `dropdownFileName`.
- The group headers are orange (`--accent`), bold. The items keep the normal text color.
- Checked on local test servers: all four dropdowns show the new groups and names, and loading `Annihilation_Parse_float` still selects its custom rotation. No console errors. The tests that read these UI files fail only on known issues already listed in 122 (Carnage config is PTS, Marksmanship config, sniper casts, rule form export line, and share_image's setup on the same config). No combat-math change. `dist/` not rebuilt.

### 124. Annihilation_Parse configs kept out of the web release (`data/run_config/custom/`, `data/rotations/custom/marauder/annihilation/`)
- `Annihilation_Parse_fixed` and `Annihilation_Parse_float` (run configs and rotations) moved into the `custom/` folders. `tools/bundle_pyodide_assets.py` already skips any `custom` folder, so they no longer go into `swtorsim_assets.zip`. The local simulator and Rotation Builder still list them, now as custom files. Each run config's `rotation_path` points at the new rotation location.
- Checked with a scratch bundle: no `Annihilation_Parse` entries. `dist/` not rebuilt; the current `dist/swtorsim_assets.zip` still contains them until the next release build.

### 123. Rotation Builder right panel drops the Visual Map tab (`tools/rotation_builder_ui.html`)
- The right panel under Save, Verify & Simulate no longer has a Visual Map tab. The header **Open Visual Map** button still opens the map. The empty-list button stays. The last tutorial step no longer points at the tab bar.

### 122. Rotation Builder moved into `src/swtorsim` (`src/swtorsim/rotation_builder.py`, `src/swtorsim/pyodide_bridge.py`, `src/swtorsim/web_gui.py`, `tools/bundle_pyodide_assets.py`, tests)
- The builder library and its HTTP server moved from `data/rotation_builder.py` to `src/swtorsim/rotation_builder.py`. `data/__init__.py` was only the package marker that made `from data.rotation_builder` importable, so it is gone. The Pyodide zip already packs `src/swtorsim`, and the two extra file entries were removed.
- The terminal wizard is gone (`--cli`, `cli_main`, `get_input`, `build_rules`, `pick_ability`). `launch_web_builder` stays. `python src/swtorsim/rotation_builder.py` opens the web UI (`--port`, `--no-browser`). The browser bridge and the simulator's Rotation Builder button still call the same catalog, normalize, save, preview, and request-handler functions.
- Tests: full `unittest discover` with Python 3.14.10 (`tools/pyclean.exe` is not on this machine): 685 tests, 10 failures, 18 errors, 7 skipped. The builder-touching ones are from data and assertions this move did not change: `test_live_config_resolves_live_environment` expects Carnage.json to be live, and its `spec_path` is PTS; the Marksmanship setUpClass errors and `test_sniper_has_casts_and_channels_with_ticks` follow that PTS config (unknown tactical; the dry-run casts are instants); `test_rule_form_script_route` looks for an export line the script no longer has (`prepare` is included). The rest do not use the builder (invalid Carnage tactical, pool `PYTHONPATH` on Linux, debug damage trials). No combat-math change.

### 121. Debugger details column wider (`tools/debugger_ui.html`)
- `tools/debugger_ui.html`: the right-hand details column was a fixed 360px and cramped; it is now `clamp(440px, 38vw, 680px)` (about 440px on a 1000px window, 680px on a wide one). The narrow-window single-column layout is unchanged. `dist/` rebuilt.

### 120. Temporary avoid and shield chances on incoming attacks (`src/swtorsim/events.py`, `src/swtorsim/run_config.py`, `src/swtorsim/setup.py`, `src/swtorsim/tester.py`, `main.py`, `src/swtorsim/web_gui.py`, `src/swtorsim/debug/proc_measure.py`, `tools/simulator_ui.html`, `tools/share_image.js`, `tests/test_incoming_avoid_shield.py`)
- **Added (user request, explicitly temporary):** run-config keys `incoming_avoid_chance` and `incoming_shield_chance` (0-100, default 0). `events.py :: incoming_attack_result` rolls once per incoming attack: avoided -> `result: effResultParry`; otherwise shielded -> `effResultGlance`; otherwise a plain landed hit. A roll draws a random number only when its chance is above 0, so existing configs are unchanged. The verbose log marks attacks "(parried)" / "(shielded)".
- **Plumbing:** `run_config.py` (fields, 0-100 validation), `setup.py :: prepare_simulation`, `tester.py`, `main.py`, `web_gui.py` (payload, RunConfig, TEST run, batch settings and pool key), `debug/proc_measure.py`, `tools/simulator_ui.html` (two inputs under "Gets attacked every", load / save / share), `tools/share_image.js` ("Avoided / shielded" line when used). `dist/` not rebuilt.
- **Why:** result-filtered damage-taken triggers (Retaliation's enabler: Parry / Deflect / Dodge / Miss; Revenge; Glance-only shield procs such as Heat Screen, Kinetic Ward) never fired because incoming attacks always landed. To be replaced by a real defense / shield roll (TODO).
- **Tester's Immortal (PTS, attacked every 1.5 s, seed 116216):** avoid 0% -> Retaliation 23 (24 Crushing Blows), 22,546 DPS; 20% -> 47, 25,972 DPS; 40% -> 66, 27,812 DPS; 20% avoid + 30% shield -> 47, 25,178 DPS.
- **Tests:** `tests/test_incoming_avoid_shield.py` (7). Full suite: 709 tests, same 5 failures / 17 errors / 3 skips as before. `tools/dps_baseline.py`: all 9 configs unchanged.

### 119. Damage stack multiplier only for effects whose stacks scale damage (`src/swtorsim/effects.py`, `src/swtorsim/abilities.py`, `src/swtorsim/events.py`, `src/swtorsim/triggers.py`, `tests/test_trigger_stack_multiplier.py`)
- The trigger manager and DoT ticks multiplied damage by an effect's stacks only when it `scales_with_stack_charge`; the lifecycle paths (apply/refresh/stack increase in `Effect.execute`, early removal, `modify_stack_charge` increase and decrease, channel end, natural expiry, last DoT tick) used the stack count unconditionally. The gate was in the apply path originally (cd444d6) and was dropped in ef19725, the commit that made `if_stack_charge` read `stack_multiplier` first; #118 gave `if_stack_charge` the owner effect's stacks directly, so the gate is back.
- New `damage_stack_multiplier(eff)` (stacks when `scales_with_stacks`, else 1) is used at all those sites and replaces the inline checks in `DotTick` and `TriggerManager.dispatch`. A trigger-manager branch whose owner has no active effect (passive) now gets multiplier 1 instead of inheriting the event's; only the stack-charge dispatches carry a multiplier and those triggers are never subscribed, so nothing reached it. `current_stacks` and the apply-time modifier collection (`effects.py`) are unchanged.
- No live or PTS effect whose stacks do not scale damage deals damage in those lifecycle branches (checked directly and through `call_effect` into instant effects; every such damaging effect scales: Deadly Saber, Burning Slices, Electrified Railgun, Firefall/Ionfall, Force Fracture). The initializer and the `stack_charge` flag agree on all 240 PTS / 236 live scaling effects.
- Tests: `tests/test_trigger_stack_multiplier.py` (`LifecycleMultiplierTests`, 2; `DamageStackMultiplierTests`, 2; `test_owner_without_active_effect_does_not_inherit_a_multiplier` replaces `test_owner_without_active_effect_is_unchanged`, which asserted the inherited 4). The non-scaling test fails with the old behavior. Full `unittest discover`: 543 tests; the same 19 pre-existing failures as before (3 failures, 16 errors). DPS, one seed per loadable config, identical before and after: Darkness 24155.02, Dirty Fighting 39133.27, Hatred 62790.40, Immortal 32101.28, Lethality 53269.32, Pyrotech 43700.35; the other six configs did not load on either side.

### 118. Stack-charge checks read the owner effect's stacks (`src/swtorsim/requirements.py`, `src/swtorsim/abilities.py`, `tests/test_trigger_stack_multiplier.py`)
- `if_stack_charge` read the context's `stack_multiplier` first. The trigger manager sets it to 1 for an effect whose stacks do not scale damage (#98), so Renewing Darkness and Restorative Shade (Force Cloak effect 3, consumed by Stealth effect 6 on `on_effect_received`) always ran their 1-stack branch (4% heal) instead of the 1..5-stack branch (4..20%). The `on_stack_charge_increased` count gate read `current_stacks`, which the `modify_stack_charge` path copies from the calling branch, so it compared another effect's count (or the count before the increase).
- New `owner_effect_stacks(context)` returns the live stacks of `owner_entity.effects[owner_effect_key]` (exact key, raw dict lookup, so a 0-stack effect awaiting cleanup still answers; no name/FQN fallback). Both checks use it and fall back to the old context fields when the context names no owner effect. `stack_multiplier` and damage scaling are unchanged.
- Also changes, with no live or PTS data using it: `if_stack_charge` in a DoT `on_tick` branch of a non-scaling stacked effect, and in instant effects, projectiles and timer branches run from an owner effect's branch (they now read that effect's current stacks).
- Tests: `tests/test_trigger_stack_multiplier.py` (`StackChargeReadsOwnerEffectTests`, 3; `OwnerEffectStacksTests`, 4). The 3 integration tests fail with the helper disabled. Full `unittest discover`: 539 tests; the same 19 tests fail before and after (3 failures, 16 errors: invalid Carnage/Annihilation/Arsenal/Marksmanship run configs and related setups). DPS, one seed per loadable config, identical before and after: Darkness 24155.02, Dirty Fighting 39133.27, Hatred 62790.40, Immortal 32101.28, Lethality 53269.32, Pyrotech 43700.35. Annihilation, Arsenal, Carnage, Fury, Marksmanship and `custom/dirty_fighting_13gcd` did not load on either side. Heals are not modeled, so the Renewing Darkness change does not affect DPS.

### 117. Buff and debuff time-left rules (`src/swtorsim/requirements.py`, `data/rotation_builder.py`, `tools/rotation_rule_form.js`, `tools/rotation_builder_ui.html`, `tools/share_image.js`, `docs/user_guide.md`, `tests/test_rule_comparisons.py`)
- `caster_buff_remaining` and `target_debuff_remaining` compare seconds left on a named effect with `lt`, `lte`, `eq`, `gt`, or `gte`. The builder form defaults to less than 3 seconds. An effect that is not active counts as 0 seconds left, so a refresh check is true when the effect is missing. Expired effects, passives, and lockouts are ignored. Several copies use the longest time still left. A permanent effect has infinite time left. `eq` is an exact second match.
- Tests: `tests/test_rule_comparisons.py` (`EffectRemainingTests`, 4). Full `unittest discover`: 68 tests, all passing. No existing rotation uses the new keys, and the older checks are unchanged, so there is no DPS comparison.

### 116. Rotation rules take a comparison operator (`src/swtorsim/requirements.py`, `data/rotation_builder.py`, `tools/rotation_rule_form.js`, `tools/rotation_builder_ui.html`, `tools/rotation_map_ui.html`, `tools/share_image.js`, `tools/rotation_timeline_ui.html`, `docs/user_guide.md`, `tests/test_rule_comparisons.py`)
- Health, resource, proc lockout, and ability cooldown were separate rule names, and each name fixed the operator (`target_hp_below_pct` is `<=`, `target_hp_above_pct` is `>`, energy is `>=` or `<`, proc lockout is `>`, ability cooldown is `<` or `>`). The builder now has one rule per measurement: `target_hp_pct`, `caster_energy`, `proc_cooldown`, and `ability_cooldown`. Each stores `comparison` as `lt`, `lte`, `eq`, `gt`, or `gte`, the same five the stack rules already offered.
- Saved rotations are not rewritten. The seven old keys still run with that historical operator, including a `comparison` field on the old key, which is ignored. They are not offered in the builder or Rotation Map condition lists. Opening an old pill selects the new rule with that operator filled in, and Save writes the new key. A proc rule is still false while that proc buff is active. An optional HP bypass buff still makes `target_hp_pct` true on its own. The sub-30 helper writes `target_hp_pct` with `lte` and still treats an old `target_hp_below_pct` as the execute rule. `eq` on a health ratio or a remaining time is an exact match.
- Tests: `tests/test_rule_comparisons.py` (`RuleComparisonTests`, 4). Full `unittest discover`: 63 tests, all passing. `tools/pyclean.exe` is not on this machine; the suite ran with Python 3.14.10. `tools/dps_baseline.py` is not in the tree. One seed per loadable config was identical before and after: Darkness 23913.4591, Dirty Fighting 60774.8416, Hatred 53046.1844, Immortal 45473.5666, Lethality 45560.9736, Pyrotech 48625.0370. Annihilation, Arsenal, Carnage, Fury, and Marksmanship did not run (missing rotation, unknown tactical, or an unverified damage-modifier bucket); those failures matched on both sides. `dist/` was not rebuilt.

### 115. Discipline conditional name wins over the shared English ability string (`src/extractor/abilities.py`, `src/extractor/graph.py`, `src/extractor/strings.py`)
- `blood_sights_plus` stored "Snake Eyes" from the English `locTextRetrieverMap` entry. On PTS the in-game name is the `ablNameConditionalIds` slot for Dirty Fighting, string "Heart Beat Acquired". The same slot on `target_hack_plus` is "Exploit Vulnerability".
- Ability names now use a conditional entry when its discipline token is a segment of the ability FQN. A conditional for another spec or the mirror class stays unused, so `smugglers_luck_plus` stays "Snake Eyes" and `redirected_wrath` stays "Redirected Wrath". The English string is still the name when no conditional matches. Loc resolution also keeps each retriever key in `resolved_by_key`.
- The parsed PTS files are unchanged until the next extract. Rotation lookups that used the old display name are updated to match: `SimpleUV.json` cooldown checks say "Heart Beat Acquired", and the Fury rotation's `frenzy` steps say `rabid`. Carnage still casts `abl.sith_warrior.frenzy`, which stays "Frenzy". No rotation file references Saboteur, Annihilation, Sentinel Combat, or Tactics.
- Tests: `tests/test_ability_name.py` (`AbilityNameTests`, 5). Full `unittest discover`: 54 before, 59 after, all passing. No combat-math change. No DPS baseline: shipped parses still use the previous extracted names.

### 114. PTS is the default environment on the web UI (`tools/simulator_ui.html`, `tools/rotation_builder_ui.html`, `dist/index.html`, `dist/rotation_builder.html`)
- The Live / PTS toggle opens on PTS (8.0). The simulator level field opens at 85, the PTS level `setEnvironment` already writes when that side is chosen. Choosing Live still sets the level to 80. A saved run config that names its own environment still switches the toggle when it is loaded.
- UI only. No tests cover the toggle. No damage math.

### 113. Boiling Point lets Thermal Yield reach 6 stacks (`src/swtorsim/effects.py`, `src/swtorsim/entities.py`, `tests/test_incoming_attack.py`)
- Boiling Point's +1 max charge (stat 61) names the Thermal Yield ability. The stack cap was matched on the effect's display name, so the bonus never attached, and the bonus is applied on post-activate, after the stack effect already exists at 5. The cap now matches the parent ability, and a charge-cap modifier updates effects already on the actor. Kolto Overload, then Thermal Yield, then damage taken, reaches 6. A Thermal Yield with no Boiling Point window stays at 5.
- Tests: `tests/test_incoming_attack.py` (`test_boiling_point_raises_thermal_yield_cap_to_six`). Full `unittest discover`: 54 tests, all passing. `tools/pyclean.exe` is not on this machine; the suite ran with Python 3.14.10.
- DPS, one seed per loadable config, identical before and after: Arsenal 42055.2594, Carnage 42457.8511, Darkness 23913.4591, Dirty Fighting 60774.8416, Hatred 53046.1844, Immortal 44024.0666, Marksmanship 44056.9753, Pyrotech 46054.1786. The Pyrotech rotation does not cast Kolto Overload, so that parse never opens the Boiling Point window. Annihilation was skipped; its rotation file is missing.

### 112. Thermal Yield stacks show, and Close and Personal hears area swings (`src/swtorsim/events.py`, `src/swtorsim/abilities.py`, `tests/test_incoming_attack.py`)
- Thermal Yield's damage-taken branches were already adding a stack and refreshing the 10s buff. The buff report stayed at 1 stack because a stack change was logged under the raw effect id (`abl....:2`), which the report skips. Stack changes now use the same display name as the application, so the row shows the real count (5 on the Pyrotech rotation while swings are landing).
- Close and Personal only listens for damage tagged `tag.abl.utility.is_aoe`. The incoming swing carried no tags, so it never vented heat and, with Reflective Armor selected, never reflected. The swing now carries that area tag. A listener that requires a different tag still does not run. The 2.5% heal on that branch is still one of the engine's unimplemented heal actions, and the swing does not reduce health.
- Tests: `tests/test_incoming_attack.py` (7, was 5). Full `unittest discover`: 53 tests, all passing. `tools/pyclean.exe` is not on this machine; the suite ran with Python 3.14.10.
- DPS with no incoming swings, one seed per loadable config, identical before and after: Arsenal 42055.2594, Carnage 42457.8511, Darkness 23913.4591, Dirty Fighting 60774.8416, Hatred 53046.1844, Immortal 44024.0666, Marksmanship 44056.9753. Annihilation was skipped; its rotation file is missing. `data/run_config/Pyrotech.json` is set to 1.5s, so that run does take the swings: 45161.5025 DPS, of which Close and Personal reflected 756457.

### 111. Saved run configs omit an unchanged stats override (`tools/
simulator_ui.html`, `src/swtorsim/web_gui.py`, `tests/
test_run_config_class_spec.py`)
- Saving or exporting a run config wrote every character stat into `stats_override`, including values already stored in the build file named by `stats_path`. The file now keeps a stat in `stats_override` only when its value differs from that build. When every stat matches, `stats_override` is left out. A blank `stats_path`, or a build file that cannot be read, leaves the submitted override in place.
- Tests: `tests/test_run_config_class_spec.py` (`RunConfigStatsOverrideTests`, 7). Full `unittest discover`: 51 tests, all passing. `tools/pyclean.exe` is not on this machine; the suite ran with Python 3.14.10.

### 110. Incoming attack interval (`src/swtorsim/events.py`, `src/swtorsim/setup.py`, `src/swtorsim/run_config.py`, `src/swtorsim/web_gui.py`, `src/swtorsim/tester.py`, `main.py`, `tools/simulator_ui.html`, `tools/share_image.js`, `tests/test_incoming_attack.py`)
- Engine Mechanics gains "Gets attacked every (seconds)", chips 0 and 1.5. The value is `incoming_attack_interval` in seconds. 0, and any saved config that omits the key, schedules nothing.
- A positive interval lands a melee kinetic swing on the player one interval after combat starts, then again on that interval. Each swing dispatches `on_pre_damage_taken` and `on_damage_taken` with the dummy as the attacker. Wildcard damage-taken abilities (Lightning Reflexes) and melee listeners run; Force, Tech, ranged, and tag-gated listeners do not. The swing does not reduce health and is not added to the damage log. A `trigger_caster` retaliation hits the dummy and is logged as damage. The interval does not scale with alacrity. Ability rate limits still do.
- Tests: `tests/test_incoming_attack.py` (5). Full `unittest discover` suite: 44 tests, all passing. `tools/pyclean.exe` is not on this machine; the suite ran with Python 3.14.10.
- DPS baseline, one seed per loadable config, identical before and after: Arsenal 31137.1882, Darkness 19790.1642, Dirty Fighting 60774.8416, Hatred 36405.5959, Marksmanship 33728.9010. Annihilation and Carnage were skipped; their stats or rotation files are missing.

### 109. Palette tab counts sit on their own line (`tools/rotation_builder_ui.html`, `dist/rotation_builder.html`)
- The left-bar tabs (Abilities, Buffs, Debuffs, Procs) kept the count in the same flex line as the label. Narrow columns wrapped the parenthesis away from the number and the button gap opened space inside the brackets. Each count is now a second line, `(28)`, centered under the label.
- UI only. No tests cover the builder page. No damage math.

### 108. Saved run configs keep one class and one spec (`tools/simulator_ui.html`, `src/swtorsim/web_gui.py`)
- Saving a run config from the simulator wrote both `class` and `class_name`, and both `spec` and `spec_name`. The discipline dropdown placeholder (`-- Select Discipline --`) was stored as the spec. The file now has `class` and `spec` only. A blank or placeholder name is filled from the discipline behind `spec_path`. Older files that still say `class_name` or `spec_name` still load. The shipped configs in `data/run_config/` already use `class` and `spec`.
- Tests: `tests/test_run_config_class_spec.py`.

### 107. Rotation Map opens in a browser tab by default (`tools/rotation_builder_ui.html`, `dist/rotation_builder.html`)
- `openVisualMapWindow` passes `defaultMode: "tab"` into `openCompanionWindow`. With no saved `swtorsim_map_open_mode`, Open Visual Map and the Visual Map tab open `map.html` as a browser tab. A saved `tab` or `popup` value still wins, and Shift+click still flips that one open. Cast Timeline stays a popup unless its own preference says otherwise.
- UI only. No tests cover the builder page. No damage math.

### 106. Run configs aligned to spec filenames, level 85, and the endgame weapon row (`data/run_config/`, `data/rotations/`)
- Run configs are named for the spec (`Dirty Fighting`, `Carnage`, `Annihilation`, `Marksmanship`, `Hatred`, `Arsenal`). `dirty_fighting_13gcd.json` stays under that name because it is a second Dirty Fighting file and its rotation `DirtyFighting_pts.json` is not in the tree. Rotations renamed to `BasicMali`, `SimpleUV`, `BasicPriority`, `Rotation`, and `FixedRotation`.
- Every config is level 85, BATCH, 100 iterations, 10,000,000 dummy HP, training-dummy armor debuff on, stem matching off, `gcd_stall` 0.3. The class is stored once as `class`. The loader still fills its own `class_name` and `spec` from the discipline.
- Weapon min/max taken from the `cbtWeaponPerLevelPrototype` row where pistols are 2305-4280 (the Dirty Fighting values). Vibroknife id `16141171601309861681` is 3161-4741. Lightsabers 2634-3951, polesaber 3161-4741, sniper rifle 3556-4346, Arsenal both pistols 2305-4280.
- Tests and the CLI default that named `hatred_14gcd` now name `Hatred`.

### 105. Damage Breakdown Split by Effect Display Name (`src/swtorsim/abilities.py`, `tests/test_effect_damage_source_name.py`, `tests/test_simulation_integration.py`)
- **Implementation**: New `damage_source_name(context, ability_name)`; `Branch.execute` passes it as the label of every `damage` action, so hits log under `context["effect"].name` (e.g. `Crushed (Eradicate)` DoT ticks vs `Eradicate` direct hit), periodic or not. Empty names and the extractor's auto-generated `Parent_N` names (checked with `metrics.has_proper_effect_name`) fall back to the ability name. `Metrics.log_cast` / `cast_counts` still key on the ability name; the web breakdown already shows `casts = None` for rows with no matching cast. The extractor already fills `effect["name"]` (SetName initializer, else parent name, else `Parent_N` for hidden effects), so no re-extract is required for this change; the label is purely a breakdown key (the combat math never reads it).
- **Verification**: Full `unittest discover` suite passes (100%). New: `tests/test_effect_damage_source_name.py` (named periodic / non-periodic effect, empty / `Parent_N` name fallback, casts vs damage keys). `test_simulation_integration.test_02` updated from 7 hits under `Eradicate` to 1 hit `Eradicate` + 6 ticks `Crushed (Eradicate)`. Mean DPS (BATCH, 100 iter, 2m HP, seeds 42+i) `hatred_14gcd` 34,631.6 and `Arsenal_Merc` 31,480.5, identical before and after.

### 104. Bug Hunt Low #29-#31: Explicit Empty Pre-Combat, Stale Recharge State, Stealth Exit Actions (`src/swtorsim/setup.py`, `src/swtorsim/abilities.py`, `src/swtorsim/entities.py`, `tests/test_low_bugs.py`) - [DONE]
- #29: `prepare_simulation` resolved `precast` / `pre_combat` with `or`, so an explicit empty value (`pre_combat=[]`, `precast=""`) fell back to the rotation file's own steps; now only `None` falls back (the pull gate already worked that way). No production caller passes an empty value (the builder preview passes a plain step list), so nothing changed in shipped runs.
- #30: `Ability.apply_charge_modifiers` capped the held charges when a charge bonus was lost (Laze Target without Double Laze) but left `active_charge_event` / `recharge_target_time` set although the ability was already full at the new cap. They are now cleared in that case; an ability still below its new maximum keeps its running recharge. The stale event was already ignored when it fired, so this only removes a misleading state. The report's `new_max is None` half was not applied: no ability in the data reaches it.
- #31: `Player.break_stealth` removed the stealth effects with `cleanup_expired_effects`, skipping their `on_pre_remove` branches: the 6 s Stealth cooldown (scaled by Alacrity, `ignore_alacrity` is off), the Vanish dispels, and the Smuggled Med Delivery / Advanced Stealth follow-ups. With a `sim` it now removes each stealth effect through `remove_effect_firing_pre_remove` like every other removal path; without a `sim` the plain cleanup stays. Combat-stealth effects stay excluded. After breaking stealth, Stealth is now on cooldown (5.2 s on the UV config) instead of immediately recastable.
- DPS (old `src` copy without the three changes against the current code, TEST, 60 s seed 42 and 300 s seeds 42 / 7, all 7 shipped run configs, PTS configs with `env: pts`): identical on every run, and identical to the figures before the Medium / Low fixes; no shipped rotation uses stealth, vanish or cloak, an empty pre-combat override, or a shrinking charge cap.
- Low #28 (simulator UI seed 0 -> 42, iterations clamp) set aside by agreement.
- Tests: `tests/test_low_bugs.py` (7 tests; 4 failed before the fixes). Full suite: 384 tests, all passing.

### 103. Bug Hunt Medium #26 and #27: Effect Refresh, `remove_effect` Removed Sibling Effects (`src/swtorsim/entities.py`, `src/swtorsim/triggers.py`, `src/swtorsim/events.py`, `src/swtorsim/abilities.py`, `tests/test_medium_bugs_batch5.py`) - [DONE]
- `remove_effect` carries no target in the game data ("remove the effect this branch belongs to"). `handle_buff_remove_action` removes `owner_effect_key` when the branch context has one, and otherwise assumes an ability-owned branch and sweeps every non-passive effect of the ability. `EffectExpire.resolve` and `DotTick.resolve` (natural expiry) built their `on_pre_remove` context without `owner_effect_key` (and `effect`), unlike apply / refresh, trigger dispatch and early removal (`remove_effect_firing_pre_remove`), so an effect's own `remove_effect` swept its siblings.
- Fix: both expiry contexts now carry `owner_effect_key` (the effect's key) and `effect` (its blueprint), so `remove_effect` removes only the expiring effect. Shock Trooper (the only live ability with `remove_effect` in an `on_pre_remove` branch of a multi-effect ability) now ends with both Freefall effects applied by the Firefall and Ionfall expiries (`:4` and `:5`, 20 s each); before, the first expiry's sweep removed the other effects and one Freefall was lost (`:5` only).
- Same decision for the no-owner case: all 664 live `effAction_RemoveEffect` nodes have empty parameter lists (checked in the raw GOM extraction), so the action can only mean the effect its branch belongs to. With no owning effect, `handle_buff_remove_action` no longer sweeps the ability's non-passive effects on the caster and target; it does nothing. This was reached only by instant (never applied) sub-effects, in two abilities (live and PTS): the Volatile Substance (Agent) and Blood Boiler (Smuggler) explosions, whose sweep removed the unexploded DoT (`:1`) of the same ability. Neither is in a shipped loadout.
- DPS (old `src` copy without the two context keys against the current code, TEST, 60 s seed 42 and 300 s seeds 42 / 7, all 7 shipped run configs, PTS configs with `env: pts`): identical on every run (for example carnage 11883.3 / 11058.4 / 11959.5), for the expiry-key change and for the no-sweep change separately; no shipped loadout includes Shock Trooper, Volatile Substance or Blood Boiler.
- #26: `Entity.apply_effect` builds a fresh `ActiveEffect` on a refresh and re-subscribes the effect's triggers. A refresh does not re-run `on_apply`, so the immunities that application granted (Hydraulic Overrides: knockdown, root, snare, physics) were lost while the buff was still up, and every trigger's `next_allowed_time` went back to 0, restarting running proc ICDs (Corrosive Dart's Followthrough trigger). A refresh now carries the existing effect's immunities over, and `TriggerManager.icd_snapshot` / `icd_restore` put its running ICDs back on the re-subscribed triggers, keyed by (event, branch, trigger index). The ICDs are carried over only when the effect under that key is active (a refresh); a new application, including one after the effect was removed or expired, subscribes with fresh ICDs (guarded by a test). The in-game rule (a refresh keeps running trigger ICDs) is taken from the bug report and not yet confirmed against a live log.
- DPS for #26 (old `src` copy without the immunity carry-over and ICD restore against the current code, same runs as below): identical on every run.
- Medium #28 (simulator UI seed 0 -> 42, iterations clamp) set aside by agreement.
- Tests: `tests/test_medium_bugs_batch5.py` (6 tests; 5 failed before the fixes, the sixth guards that a new application starts with fresh ICDs). Full suite: 377 tests, all passing.

### 102. Bug Hunt Medium #22-#24: Debuff Stack Rule Names, Unmodeled Condition Types, Convection Stack Target (`src/swtorsim/requirements.py`, `src/swtorsim/abilities.py`, `tests/test_medium_bugs_batch4.py`) - [DONE]
- `target_debuff_stacks` looked the effect up by exact name or FQN only, while its twin `caster_buff_stacks` also ignores case and underscores, so a hand-written `["affliction", 2]` never matched an "Affliction" debuff and the rotation step silently never fired. `check_target_debuff_stacks` now uses the same lookup (`get_caster_buff_stacks`, which only needs `.effects`). Both rules also accept a bare name string and read it as "at least 1 stack".
- No DPS comparison: no shipped rotation uses either stack rule (the rotation builder always writes the exact name as a list).
- The report's `entity_has_effect` dots fallback point was not applied: no entity has a `dots` attribute, so that code is never reached.
- #23: six extracted condition types (`not_has_effect`, `is_dead`, `has_pending_revive`, `if_not_weapon_type`, `is_area`, `is_object`) fell into the "always true" fallback, so a negated `has_pending_revive` / `is_area` came out False and `not_has_effect` / `is_dead` were always True. They are now explicit: `not_has_effect` is the negation of `has_effect`, `is_dead` is `hp <= 0`, `has_pending_revive` and `is_area` are False (no revive mechanic, the fight is never in the named area), `is_object` and `if_not_weapon_type` stay True (unmodeled). They occur only in revive abilities, the six PvP `guard.json` files, `take_cover` and the training-dummy armor debuff ability (whose top-level conditions the sim never evaluates), none of which a DPS rotation uses.
- #24: `handle_modify_stack_charge` with an `ability_spec` took the first non-expired effect of that ability in dict order. Convection builds four effects under one ability; Lightning Strike's `-1` ran from `:2` (the 2-charge buff) but landed on `:1` (a parent effect with no stack charge; its "1 stack" is the engine default), which was driven to 0 and removed while `:2` kept both charges. The raw GOM action carries only the ability FQN, a tag string and the amounts (checked in the Convection extraction), so the game resolves the target itself. The action now acts only on an active effect of that ability whose blueprint declares a stack charge (`stack_charge` with a `max`) and does nothing when there is none; no ordering rule and no fallback. All 10 `modify_stack_charge` actions with an `ability_spec` in live and PTS data (Convection x2, Clamoring Force x2, Force Clarity x2, Furious Focus x2, Cull -> Laze Target, Wounding Shot -> Smuggler's Luck) target an ability with exactly one such effect. Checked on all 10 by applying the target's effects and running the action: the four Convection / Clamoring Force actions now hit the 2-charge buff instead of `:1`, the four Force Clarity / Furious Focus actions hit the same single stack effect as before, and Cull / Wounding Shot do nothing while the 40 s stack effect is not active (before, they removed the plain 20 s effect). No shipped run config calls this action in 120 s runs. The same first-match scan in the `remove_effect` handler is untouched (see Medium #27). Open question for a live log (Lightning Sorcerer): whether Lightning Strike consumes a Convection charge exactly this way.
- DPS (old `src` copy with the #23 and #24 changes reverted against the current code, TEST, 60 s seed 42 and 300 s seeds 42 / 7, all 7 shipped run configs, PTS configs with `env: pts`): identical on every run, for example carnage 11883.3 / 11058.4 / 11959.5, hatred_14gcd 29188.2 / 30999.4 / 31192.1, sniper 36203.9 / 33815.8 / 33166.2, dirty_fighting_13gcd 54213.0 / 53479.6 / 54411.4. No shipped loadout reaches these paths.
- Set aside by agreement: Medium #25 (`modify_cooldown` skipped on charge abilities; Ambush already grants its Laze Target charge through `modify_ability_stack_charge`, applying the reset as well would double it), Medium #20 (stem matching in cooldown rules, effect / passive checks, rotation and pre-combat lookups; stem matching is going to be removed) and Medium #21 (proc registry overwrites: the overwritten `icd` value is read only by the debug tracer, and no shipped config or relic loses a lockout entry).
- Tests: `tests/test_medium_bugs_batch4.py` (16 tests; 12 failed before the fixes, including the Lightning Strike Convection charge staying at 2). Full suite: 371 tests, all passing.

### 101. Bug Hunt Medium #17 and #19: GCD Near-Tie Tolerance, Lead Time on On-GCD Options (`src/swtorsim/rotation.py`, `src/swtorsim/events.py`, `tests/test_medium_bugs_batch3.py`) - [DONE]
- #17: optional / fixed / priority steps and the pre-combat runner treated "GCD ends within 0.0001 s" as ready, but `Ability.can_cast` uses an exact `now < next_gcd`. In that window an optional on-GCD step was refused by `can_cast` and still counted as done (the cast was lost), priority blocks recorded a false stall, and a pre-combat step was skipped for good with "On GCD (0.00s remaining)". The window is hit by float noise (about 1e-14, for example now 95.7539999999999 against next_gcd 95.754), not by real 0.0001 s gaps: `next_gcd` is always rounded to 4 decimals. Over 300 s of the 7 shipped run configs only sniper_marksmanship_14gcd had such ties (6, all on the off-GCD optional steps Laze Target and Adrenaline Probe, which `can_cast` lets through anyway), so no shipped rotation lost a cast.
- Fix: the three `is_early` checks in `rotation.py` and the GCD gate in `PreCombatRunner.run` use exact comparisons. A step that is early by float noise waits and `PlayerReady` retries at exactly `next_gcd`; off-GCD abilities are still cast early. `PreCombatRunner.request` never schedules before the requested moment (rounding a time down would otherwise re-queue the same timestamp forever once the comparison is exact).
- #19: `Rotation.get_next_lead_time` returned the step's `lead_time` even when the ability to be cast is on the GCD (a priority block's first viable option, via `break` falling through to the generic lead; a fixed / optional step with an on-GCD ability). The early wake-up cannot cast an on-GCD ability, but in a priority block it let a lower-priority off-GCD option be cast ahead of the higher-priority on-GCD one. Both cases now return 0.0. A block with no viable option and an off-GCD first option keep their lead.
- DPS (toggling old against new, TEST, seeds 42 for 60 s and 42 / 7 for 300 s, all 7 shipped run configs, PTS configs with `env: pts`): identical on every run, for example carnage 11883.3 / 11058.4 / 11959.5, sniper 36203.9 / 33815.8 / 33166.2, hatred_14gcd 29188.2 / 30999.4 / 31192.1, dirty_fighting_13gcd_uv 53457.8 / 52802.7 / 53743.7, dirty_fighting_13gcd 54213.0 / 53479.6 / 54411.4 (run with `env: pts`; that config is a PTS config whose `spec_path` is the stale `data/extractor/disciplines/...` and carries no `env`). Verified by running a copy of `src` with the #16, #17 and #19 changes reverted against the current code. No shipped rotation exercises either path in a way that changes the result.
- Set aside by agreement: Medium #18 (a looping rotation whose steps are all optional and none can cast re-schedules `PlayerReady` at the same timestamp forever). It needs a rotation with no blocking step, which no shipped rotation has; the user judged the guard not worth its added complexity.
- Tests: `tests/test_medium_bugs_batch3.py` (9 tests; 6 failed before the fix). Full suite: 355 tests, all passing.

### 100. Bug Hunt Medium #14-#16: Browser Client Hardening, Rule Form, Clock Rewind (`src/swtorsim/entities.py`, `src/swtorsim/events.py`, `src/swtorsim/pyodide_bridge.py`, `tools/web/pyodide_client.js`, `tools/rotation_rule_form.js`, `tools/rotation_builder_ui.html`, `tests/test_medium_bugs_batch2.py`) - [DONE]
- #16: `Player.get_next_action_time` and `PreCombatRunner.request` computed `round(max(now, t), 4)`. When `now` has digits past the 4th decimal (for example 14.496300000000002) the rounded value is below `now`, so the queued event popped at a time before the current one and `run_timed` moved `sim.current_time` backwards (up to 0.00005 s). Both now round first and clamp after: `max(now, round(t, 4))`. Times already on the 4-decimal grid are unchanged. Not on the frozen-formula list (AGENTS.md section 1).
- DPS (toggling only `get_next_action_time` between old and new, TEST 300 s, seeds 42 and 7): sniper_marksmanship_14gcd 33815.8 / 33166.2, hatred_14gcd 30999.4 / 31192.1, carnage_14gcd 11058.4 / 11959.5, identical before and after. The 60 s run of all 7 shipped run configs (seed 42, PTS configs with `env: pts`) is also identical before and after: carnage 11883.3, dirty_fighting_13gcd 25438.5 (run on Live data by mistake: its `spec_path` has no `/pts/` segment and no `env` was passed; on PTS it is 54213.0), dirty_fighting_13gcd_uv 53457.8, hatred_13gcd 39989.0, hatred_14gcd 29188.2, hatred_14gcd_pts 48932.6, sniper 36203.9. (`dirty_fighting_13gcd_uv` read 55812.4 in entry 98 because that run used the config's own seed 48; with seed 42 it is 53457.8 before and after, and with seed 48 it is 55812.4 now, so nothing changed. The other six configs were run with seed 42 in both entries.)
- #14a: the browser build's `/api/rotation/save` wrote the raw payload, so files differed from the native server's (`wait_for_cooldown: false`, unknown pre-combat keys and `pre_cast_offset` kept; the engine accepts both spellings, so this was file hygiene, not wrong simulations). New bridge action `FORMAT_ROTATION` returns the contents `build_rotation_file_data` would write (no filesystem), and the route stores that.
- #14b: `executeBatchMultiCore` clamps iterations to 10000 like `execute_simulation_from_payload`. #14c: `/api/simulate` resets `latestProgress.running` in a `finally`, so a worker error no longer leaves the progress bar running.
- #15: the rule form turned a typed 0 into 0.5 (proc lockout) or 1.5 (ability cooldown); it now keeps any finite value >= 0 and falls back only for blank input. The name fields now render the `<datalist>` their `list=` attribute pointed at. The builder clears the rule value fields (with a note) when a key has no guided form instead of leaving the previous type's inputs (all catalog keys have forms, so this only guards unknown keys). `runDryRunSimulation` and `saveRotationToDisk` wrap the request in `try/catch` and check `res.ok`.
- JS has no runner in this repo, so #14b/c and #15 are covered by structural tests plus review; not exercised in a browser. `dist/` not rebuilt.
- Tests: `tests/test_medium_bugs_batch2.py` (14 tests; 11 failed or errored before the fix). Full suite: 346 tests, all passing.

### 99. Bug Hunt Medium #11-#13: Browser (WASM) Build Parity, Save and Delete (`src/swtorsim/pyodide_bridge.py`, `tools/web/pyodide_client.js`, `tests/test_medium_bugs_batch1.py`) - [DONE]
- #11: the Pyodide `GET_BUILD_STATS` unwrapped `.stats` and ran `expand_force_tech_power`, so the browser build returned `Force Power` / `Tech Power` where the native `/api/build_stats` returns the raw build JSON (`Force-Tech Power`). It now returns the raw file like the native route (the UI reads both forms, so no visible change). `choices_override` before `choices` was already shared by native and WASM (`load_builder_run_config`, earlier batch); a test now guards it. The report's case-insensitive path fallback for the builder's `_resolve_workspace_path` was not applied (recommended to set aside; awaiting user confirmation): no caller passes a differently cased path.
- #12: the browser build's `/api/run_config/save` and `/api/build_stats/save` only downloaded a file and returned no `path`, so `simulator_ui.html` set its dropdown to `"undefined"` and the saved file never appeared in the lists. They now store the file as a custom file (`data/run_config/custom/<name>` or `data/builds/custom/<name>`, the folders the storage loader and catalog use), persist it to `localStorage`, push it to every ready worker, return `{ok, path, filename, downloaded}` and still offer the download as a backup. Build stats get the native cleaning (weapon ranges and blanks dropped, numbers coerced); a non-object body returns 400 like native.
- #13: `/api/custom_file/delete` removed every stored custom file whose name matched the deleted file's basename (two `opener.json` in different folders were both lost on reload); it now deletes the exact path. Each worker tracks the paths it was given (`syncedPaths`), so `syncCustomFilesToWorker` also removes files deleted in another tab instead of only writing. `lastStorageSnapshot` is refreshed on every local save, so the focus check no longer triggers a redundant reload.
- JS has no runner in this repo (no Node), so the JS side is covered by structural tests plus code review; it has not been exercised in a browser. `dist/` is generated output and was not rebuilt (run `tools/build_web_release.py` to ship the change). Not damage-affecting: no DPS comparison.
- Tests: `tests/test_medium_bugs_batch1.py` (10 tests; 8 failed before the fix). Full suite: 332 tests, all passing.

### 98. Bug Hunt High #10: Triggered Branches Ignored Owner Effect Stacks (`src/swtorsim/triggers.py`, `tests/test_trigger_stack_multiplier.py`) - [DONE]
- `TriggerManager.dispatch` built the branch context from the event context only, so a branch fired by `on_damage_taken` / `on_damage_dealt` etc. on an effect that `scales_with_stack_charge` (Poison Choke, the Virulence tactical burst) never saw its stacks: `handle_damage_action` read `stack_multiplier` as 1, and `if_stack_charge` conditions inside triggered branches always saw 1 stack. The other effect paths (`Effect.execute`, `DotTick`, `EffectExpire`) already passed stacks.
- Fix: dispatch looks up the owner's active effect (`sub["target"].effects[sub["effect_key"]]`; skipped when expired or absent, so passives are unchanged), passes it as `active_effect` (read by `grant_immunity`, the `modify_stack_charge` refund case and the `if_stack_charge` fallback; no live triggered branch needs it today) and sets `current_stacks` to its stacks and `stack_multiplier` to its stacks when `scales_with_stacks`, else 1. This also stops a `stack_multiplier` inherited from the triggering event's own context (for example another effect's DoT tick) from scaling an unrelated owner's branch.
- DPS (60s TEST, seed 42, 7 shipped run configs, each run in the environment its `spec_path` names; `dirty_fighting_13gcd_uv` and `hatred_14gcd_pts` are PTS configs, run with `env: pts` as the UI does): only `dirty_fighting_13gcd_uv` changes, 50568.5 -> 55812.4 (+10.4%); all others are identical (carnage 11883.3, dirty_fighting_13gcd 25438.5, hatred_13gcd 39989.0, hatred_14gcd 29188.2, hatred_14gcd_pts 48932.6, sniper 36203.9). The whole change is Poison Choke: 48843 -> 363427 total damage (about 7.4x). The same toggle check shows the #6 (actor_4) and `target_rule` changes (CHANGELOG 95, 97) alter none of these configs in the correct environment either. (Earlier numbers for the two PTS configs in this and earlier entries came from runs without `env`, i.e. PTS spec with live data: 32426.0 -> 35561.0 for the uv config and 38535.2 for hatred_14gcd_pts; the relative effect was the same.)
- Live-log check (Parsely, Engineering Sniper, Operations dummy, 27s): the Electrified Conduit hit (an `on_damage_taken` branch of a 3-stack `scales_with_stack_charge` effect, i.e. the path this fix touches) was 9724 next to a 3-charge Electrified Railgun DoT tick of 3330, ratio 2.92. Simulated on the same chain (Interrogation Probe, Series of Shots, EMP Discharge), the Conduit hit / 3-charge Railgun tick ratio is 3.05 with the fix and 1.02 without it. The Railgun DoT itself (apply/tick path, unchanged by this fix) scales 1:2:3 with charges in both the log (1025, 2050, 3330) and the sim. Poison Choke was not part of that log. EMP Discharge is about 1.8x higher relative to the Railgun tick in the sim than in the log (sim 10.3, log 5.6); not caused by this change, not investigated.
- Tests: `tests/test_trigger_stack_multiplier.py` (6 tests; 4 failed before the fix, including the 8-stack Weakening Blast damage being 8.0x the 1-stack damage). Full suite: 320 tests, all passing.

### 97. Explicit Ability Targeting from `ablTargetRule` (`src/extractor/abilities.py`, `src/swtorsim/abilities.py`, `tests/test_target_rule.py`) - [DONE]
- The raw GOM ability nodes carry the game's own targeting field `ablTargetRule` (`tgtRuleAttackable`, `tgtRuleFriendly`, `tgtRuleGround`, ...; absent for self-cast abilities such as Cloak of Pain, Rebuke, Enrage) plus `ablMaxRange`; the extractor dropped them and the engine guessed from tags and damaging branches (CHANGELOG 96, #8/#9).
- Extractor: `_build_ability_payload` now writes `target_rule` (snake_case without the `tgtRule` prefix; `"self"` when the field is absent) and `max_range` (when present) on every active ability.
- Engine: `AbilityBlueprint.target_rule` / `max_range`. Two properties on `Ability`: `targets_enemy` (who the cast is aimed at: ability-level conditions and the cast target) is True for `attackable`, False for `self`, `friendly`, `friendly_dead`, `companion`, `grouped`, `ground_self`, `cover_object`, and falls back to the tag/damage heuristic for `ground`, `any` and data without `target_rule`; `is_aggressive` (hostile action: enters combat, breaks stealth) is `targets_enemy` or the heuristic. They are separate because 36 `self`-rule abilities deal damage through their own AoE overrides (Sweeping Slash, Smash, Deadly Saber, Cyclone Slash, Force Wave, ...): aimed at the caster, they must still hit the enemy and start combat (a first version that used one property for both stopped them entering combat). The #9 retaliation clause stays as the fallback for old data.
- Re-extracted live (691 active abilities, 628 with a rule) and PTS (693, 689): live rules are attackable 303, self 194, friendly 62, ground 31, any 15, ground_self 12, friendly_dead 7, grouped 2, companion 1, cover_object 1. 63 live and 4 PTS active files have no rule: stale files from earlier extractions (see TODO).
- Cast comparison on the Carnage sim, rule vs heuristic, for the 120 live abilities where they disagree: 32 differ, all in the expected direction. Buffs and heals (Guard, Kolto Probe, Diagnostic Scan, Kolto Shell, Adrenaline Rush, Saber Reflect, Cloak of Pain, Rebuke, ...) are now applied to the caster and no longer to the dummy; Blade Blitz and Mad Dash now deal damage (16419) where the heuristic dealt none. No shipped rotation uses them.
- DPS (60s TEST, seed 42, 7 shipped run configs) on the re-extracted data: identical with and without `target_rule` on every config. All configs are 0.1-0.3% lower than before the re-extract (carnage 11883.3 -> 11849.8, hatred_14gcd 29188.2 -> 29131.8, sniper 36203.9 -> 36123.5, ...); traced to the live relic files: diffing the re-extracted data against the previous commit's `dist/swtorsim_assets.zip` shows only 10 live `abl/itm/relic/**/scales_with_item_rating.json` files changed besides the new `target_rule`/`max_range` keys (e.g. `dps_power` amount 4220 -> 4060), and overlaying just those 10 files on the old data reproduces the new DPS on all 7 configs exactly (current code on the old data reproduces the old DPS exactly). The in-game tooltip of a Rating 344 relic (30% proc, 6s, 20s ICD) shows 4,220 Power, so the old live values were right and the re-extract was at a lower item rating than 344 (live relics must be extracted at 344; cause: `run_extractor.py` had `LIVE_ITEM_RATING = 340` (the implant rating) and always passes it as `--item-rating`; set to 344); re-extract live at 344 and expect `dps_power` 4220 / on-use 3692.5. The PTS config moves too because `hatred_14gcd_pts.json` carries no `env`, so a run through `execute_simulation_from_payload` loads the live relics (the UI sends `env`).
- Tests: `tests/test_target_rule.py` (12 tests). Full suite: 314 tests, all passing.

### 96. Bug Hunt High #7-#9 (`src/swtorsim/requirements.py`, `src/swtorsim/abilities.py`, `tests/test_high_bugs_batch3.py`) - [DONE]
- #7: `has_ability_stack_charge` read `caster.ability_db[spec].charges` directly: it crashed with `TypeError` for abilities whose `charges` is `None` (non-charge abilities), ignored the condition's `actor`, and ignored stem matching. New `_find_ability` helper (exact key, normalized name, `_plus` stem when `is_stem_matching_enabled()`); the named actor's ability is used first, falling back to the caster's (extracted self-effects name `target` while the sim may pass the enemy). `None` charges count as 0.
- #8: `Ability.cast` only treated an ability as an attack (enemy target) when it had no tags, so attacks carrying only class tags (Obliterate, Merciless Slash, Point Blank Shot, Halted Offensive, the 8 `legacy_hm_*` abilities) hit the caster and did not enter combat. The check is now one `Ability.is_aggressive` property (tagged aggressive/basic attack, or any damaging branch) used by `can_cast`, `check_cast_eligibility` and `cast` (it was copied in all three). Of 691 active abilities, exactly these 12 change; none is in a shipped loadout.
- #9: `Effect.execute` applied retaliation buffs tagged aggressive (Cloak of Pain, Rebuke) to the dummy, where their `on_damage_taken` branch fired whenever the dummy was hit and damaged the player. Branches with `on_damage_taken` whose `target_overrides` answer `trigger_caster` (the attacker) now mark the owner as the caster. Chosen over redirecting every `on_damage_taken` effect, because enemy DoTs such as Corrosive Dart also use `on_damage_taken` and must stay on the target. The data has 8 such branches; only Cloak of Pain and Rebuke are aggressive-tagged, so only they change.
- DPS (60s TEST, seed 42, 7 shipped run configs): identical before/after (no shipped rotation casts Cloak of Pain or Rebuke, and no shipped loadout contains an ability whose targeting changed).
- Tests: `tests/test_high_bugs_batch3.py` (9 tests; the #9 tests fail with the clause removed).

### 95. Bug Hunt High #4-#6 (`tools/rotation_rule_form.js`, `tools/rotation_builder_ui.html`, `tools/rotation_map_ui.html`, `data/rotation_builder.py`, `src/swtorsim/pyodide_bridge.py`, `src/swtorsim/requirements.py`, `tests/test_high_bugs_batch2.py`) - [DONE]
- #4: Editing a rule saved as `target_has_debuff_stacks` (or `caster_has_buff_stacks` / `caster_buff_charges`) silently re-saved it as `caster_buff_stacks`, because those engine-accepted keys were not in `CONDITION_METADATA`. Dropped the three duplicate alias keys instead of mapping them: removed from `CONDITION_REGISTRY` (`src/swtorsim/requirements.py`) and `KNOWN_RULE_KEYS` (`data/rotation_builder.py`) and from the key list in `docs/feature_plans/README.md`. Each was a second name for `check_caster_buff_stacks` / `check_target_debuff_stacks`. No repo rotation or run config used them; a rotation that does now fails loudly with the existing "requirement doesn't exist" `KeyError` and must use `caster_buff_stacks` / `target_debuff_stacks`. Also removed the editors' silent fallback to `caster_buff_stacks` for any key missing from the catalog: the builder modal and map popover now show an "Unknown rule" placeholder, and Save requires picking a type (the old key is only deleted on save). Source-shape tests only; not exercised in a browser.
- #5: Added `load_builder_run_config` in `data/rotation_builder.py`, used by `/api/run_config` and the Pyodide `LOAD_BUILDER_RUN_CONFIG`. It returns `class_name`, `spec_name` (from the discipline file behind `spec_path`) and `environment` (`pts`/`live`, from the path), and now reads `choices_override` before `choices` on both paths (previously only the bridge did). `onSelectRunConfig` switches environment first when it differs, so a PTS config picked on Live matches its discipline.
- #6: `evaluate_single_extracted_condition` treated `actor_4` (7 abilities/tacticals: Mar Sentinel tactical, Force Serenity, Turbulence, Overhead Slash, Thundering Blast, Force Leech, Impale) as the caster. It now resolves to the enemy: `context["enemy_target"]`, else a non-caster `target`, else `caster.current_target`.
- DPS (60s TEST, seed 42, all 7 shipped run configs): identical before/after (none of them use the affected abilities).
- Tests: `tests/test_high_bugs_batch2.py` (14 tests). The #4/#5 UI changes are covered by source-shape tests only, not exercised in a browser.

### 94. Bug Hunt High #1-#3 (`tools/bundle_pyodide_assets.py`, `data/rotation_builder.py`, `tools/simulator_ui.html`, `tests/test_high_bugs_batch1.py`) - [DONE]
- #1: Added `data/modifier_id_mapping.csv` to `INCLUDE_FILES` in `tools/bundle_pyodide_assets.py`; without it `STAT_ID_MAP` stays empty in WASM and stat IDs 65/67 (`STAT_eff_time_duration`/`STAT_eff_time_tick`) never match. Takes effect in `dist/` on the next release build.
- #2: `run_dry_run_preview` now calls `set_data_environment(active_env)` and loads `load_training_dummy_armor_debuffs()` (the 7 canonical raid debuffs, as `web_gui` does) instead of the single undecomposed debuff, so PTS previews use PTS curves and `target_has_debuff` rules (e.g. `Assailable (Mental)`) match.
- #3: `applyPresetRunConfig` in `tools/simulator_ui.html` no longer re-applies a partial `stats_override` over `bundle.stats` (already merged by the backend), which zeroed unlisted stats. The override is applied alone only if `bundle.stats` is absent.
- DPS (hatred, 30s dry run, seed 42): live 13858.7 before and after (the 7 debuffs carry the same modifiers as the single one); PTS 12994.9 before (env stuck on live) -> 13204.9 after.
- Tests: `tests/test_high_bugs_batch1.py` (5 tests). Full suite: 277 tests, all passing. The #3 UI change is covered by a source-shape test only, not exercised in a browser.

### 93. Fix 3 Pre-existing Test Errors (`tests/test_ability_breakdown_casts.py`, `tests/test_rotation_timeline_window.py`) - [DONE]
- The tests loaded `data/run_config/sniper_marksmanship_config_test.json`, which does not exist in the repo or its git history; the `setUpClass` of `BreakdownCastIntegrationTests`, `DryRunActivationTimingTests` and `SimulatorCastTimelineTests` raised `FileNotFoundError`.
- Pointed all three at the existing `data/run_config/sniper_marksmanship_14gcd.json` (same Sniper Marksmanship spec). No source or config changes.
- Verification: `.\tools\pyclean.exe -m unittest discover -s tests -p "*test*.py"` ran 272 tests, all passing (previously 262 tests with 3 errors).

### 92. Credits & Contributors (`CREDITS.md`, `tools/credits_modal.js`, `tools/simulator_ui.html`, `tools/rotation_builder_ui.html`, `src/swtorsim/web_gui.py`, `data/rotation_builder.py`, `tools/build_web_release.py`) - [DONE]
- Added `CREDITS.md` and a shared `Credits & Contributors` modal (`tools/credits_modal.js`, `window.SwtorCredits`) triggered from `.legal-footer` in both `tools/simulator_ui.html` and `tools/rotation_builder_ui.html`; the modal fetches and parses `CREDITS.md` (stopping at `---` so the bottom note stays `.md`-only).
- Served `/credits_modal.js` and `/CREDITS.md` in `src/swtorsim/web_gui.py` and `data/rotation_builder.py`, and copied them to `dist/` in `tools/build_web_release.py`.
- Verification: `py_compile` passed; `.\tools\pyclean.exe -m unittest discover -s tests -p "*test*.py"` ran 261 tests (258 passed, 3 pre-existing `FileNotFoundError` errors for missing `data/run_config/sniper_marksmanship_config_test.json`).

### 91. In-Page Tutorial Showcase & Engine Toggle Tooltips (`tools/tutorial_showcase.js`, `tools/simulator_ui.html`, `tools/rotation_builder_ui.html`, `tools/rotation_map_ui.html`, `src/swtorsim/web_gui.py`, `data/rotation_builder.py`, `tools/build_web_release.py`) - [DONE]
- Added a zero-dependency in-page spotlight and guided tour engine (`tools/tutorial_showcase.js`, `window.SwtorTutorial`) using existing theme CSS variables for both Light and Dark modes, with multi-target union highlighting.
- Wired `? Tutorial` header buttons (accent-highlighted for easy replay), first-visit welcome toasts (`localStorage`-persisted), keyboard navigation (`ArrowLeft`, `ArrowRight`, `Escape`), auto-expanding/tab-switching hooks, and interactive demo actions into `tools/simulator_ui.html` (9 steps, including Engine Mechanics & Toggles and Cast Timeline), `tools/rotation_builder_ui.html` (7 steps, emphasizing Visual Map), and `tools/rotation_map_ui.html` (8 comprehensive steps covering palette drag-and-drop, Opener/Loop & End of Opener anchor, step types & off-GCDs, guided rules, Weave strip, `New row at` alignment, and Trash/Undo/Redo).
- Added plain-English `?` (`.sig-help`) tooltips to all toggles and inputs in `4. Engine Mechanics & Toggles` on `tools/simulator_ui.html` (noting Ability Stem Matching only matters on PTS).
- Served `/tutorial_showcase.js` in `src/swtorsim/web_gui.py` and `data/rotation_builder.py`, and copied it to `dist/tutorial_showcase.js` in `tools/build_web_release.py`.
- Verification: `.\tools\pyclean.exe -m py_compile src\swtorsim\web_gui.py data\rotation_builder.py tools\build_web_release.py` passed; `.\tools\pyclean.exe -m unittest discover -s tests -p "*test*.py"` ran 261 tests (258 passed, 3 pre-existing `FileNotFoundError` errors for missing `data/run_config/sniper_marksmanship_config_test.json`). No combat-math change.
- Not done: `dist/` was not regenerated; browser UI was not interactively clicked in this session (ready for user testing).

### 90. Charge Abilities Count for Rotation Cooldown Rules (`src/swtorsim/requirements.py`) - [DONE]
- `ability_cooldown_above` and `ability_cooldown_under` read `caster.cooldowns`, which a charge ability never writes. Snake Eyes (`blood_sights_plus`, 1 charge, 60s recharge) therefore always looked ready, and Dirty Fighting's opener skipped Illegal Mods because "Snake Eyes remaining > 20s" was never true.
- Both rules now use the later of the cooldown-map ready time and, when no charge is left, `recharge_target_time`. A charge still in hand does not count as cooldown. The name is resolved the same way as `Player.build_ability_db` (`"Snake Eyes"` -> `snake_eyes`).
- Verification: `tests.test_simulation_integration.SimulationIntegrationTests.test_06_passive_registration_and_proc_icd_tracking` (Eradicate map entries unchanged; new charge-timer subtest). PTS Dirty Fighting loadout from `dirty_fighting_13gcd_uv.json` with `DirtyFighting.json`, seed 42, 120s: Illegal Mods casts 0 -> 1. That rotation is not the UV config's rotation, and live `dirty_fighting_13gcd.json` has no Snake Eyes ability, so those shipped fights do not change. No combat-math change. The ~100s second Illegal Mods cast is still absent: the step sits only in the opener.

### 89. Diminishing Returns Specs Point at a Run Config (`src/diminishing_returns/config.py`, `data/diminishing_returns/dr_config.json`) - [DONE]
- A spec is now a display name plus `run_config`, a path such as `data/run_config/hatred_14gcd_pts.json`. Discipline, build, rotation, choices, weapons, tactical, legendaries, and the equipped relic pair come from that file. Duration, dummy HP, level, seed, stem matching, and the training-dummy armor debuff stay on the DR config and override the run config, so every spec in one sweep shares one fight.
- A discipline path under `data/extractor/pts/` loads PTS data when the run config has no `environment` field. `hatred_14gcd_pts.json` therefore stays on the PTS Hatred tree and `L85_14gcd_red`. Its relics are Mastery and Power, so that pair is the one drawn on the derivative plot. Dummy HP stays 10,000,000 from the DR config (the run config's 6,000,000 is not used).
- Verification: full suite 34 run, 34 OK (`tests/test_diminishing_returns.py`). `tools/pyclean.exe` is not on this machine; the suite ran with Python 3.14.10. The saved 10000-sample sweep was not run. No combat-math change.

### 88. Monte Carlo Spread on Mean DPS, and a t-test on Pinned Batch Comparisons (`tools/simulator_ui.html`) - [DONE]
- The primary KPI no longer puts `± SD | Med:` on the comparison line. A Monte Carlo run shows its standard deviation after the mean (`53,852.9 ±824.9 SD`). The median stays on the Monte Carlo tab.
- The line under the mean is the pinned delta. If either run is a single fight, or a batch has fewer than 2 iterations, that delta is unchanged.
- When both the pinned run and the active run are Monte Carlo with at least 2 fights, a two-sided 5% Welch t-test uses each run's mean, standard deviation, and fight count. A green check means the gap is larger than run-to-run noise (`p < 0.05`). A red cross means it is not. A `?` tooltip explains the test and shows `p`.
- The engine's `std_dev` is the population spread (divisor `n`). The test converts it to the sample spread before the t statistic. No combat-math change.
- Verification: local dashboard at `http://127.0.0.1:8787/`. Means 50.5 apart, both SD 824.9, both n 1000: red cross, `p = 0.171`. A 1,000 DPS gap on that same spread: green check. A single run against a pinned batch: delta only, no mark, no median on the comparison line.
- Not done: `dist/` was not regenerated.

### 87. Diminishing Returns Tool Runs from `main.py` (`src/diminishing_returns/main.py`, `data/diminishing_returns/`) - [DONE]
- `dr_config.json` moved out of `data/run_config/`, which the simulator, web GUI, and rotation builder scan as preset run configs. It now lives at `data/diminishing_returns/dr_config.json`.
- The CLI is `src/diminishing_returns/main.py`, matching the extractor. It puts the repo root on `sys.path` before importing `src`, so `python src/diminishing_returns/runner.py` is no longer the entry (that file has no `main` and could not import `src`). `__main__.py` is removed.
- Verification: full suite 40 run, 40 OK (`tests/test_diminishing_returns.py`). `python src/diminishing_returns/main.py --help` exits 0 and names `data/diminishing_returns/dr_config.json`. That file loads Hatred/Serenity. One 5-second worker-pool fight (seed 42, no relics) returned 24537.6 DPS. The saved 10000-sample sweep was not run. No simulator DPS change.

### 86. Rotations Share One Folder (`data/rotations/`, simulator and rotation builder) - [DONE]
- Rotations are no longer split into built-in and custom. Files live at `data/rotations/<class>/<spec>/<name>.json`. The simulator and Rotation Builder dropdowns list that folder for the selected discipline, with no custom/preset groups. New saves and imports go to that same folder. Delete applies to any rotation there. Builds and run configs still use their `custom/` folders.
- Moved `DirtyFighting.json` to `data/rotations/gunslinger/dirty_fighting/` and pointed `dirty_fighting_13gcd.json` at it. Removed `data/rotations/custom/`. Both Hatred rotations are kept: `BasicMaliPS.json` is the Live file (execute checks at `0.3`) and `BasicMaliPS_pts.json` is the PTS file (those checks at `0.4`). `hatred_14gcd_pts.json` uses the PTS file. The Live configs stay on `BasicMaliPS.json`.
- Verification: full suite 38 run, 38 OK. Local dashboard: Hatred lists only `BasicMaliPS`, Dirty Fighting lists only `DirtyFighting`, and neither dropdown has a custom or preset group.
- Not done: `dist/` was not regenerated, so the static web build still groups custom rotations.

### 85. Extractor Launcher Also Extracts Web GUI Icons (`run_extractor.py`) - [DONE]
- Every run started from `run_extractor.py` (menu or `--live` / `--pts` / `--both`, parsed-only or full) now passes `--extract-icons`. Ability and talent icons are written to `data/extractor/live/icons` or `data/extractor/pts/icons`, which the simulator and rotation builder already serve at `/icons/`. Direct `src/extractor/main.py` runs stay opt-in via the same flag.
- The launch banner prints the icon directory. The flag help text now names `data/extractor/<live|pts>/icons/` instead of the old `data/icons/` path.
- Verification: full suite 38 run, 38 OK (`tests/test_run_extractor.py` covers live/PTS and parsed/full command lines). No DPS change. Icons are produced on the next extraction; this change does not run the game archives.

### 84. One Force/Tech Power Field, Weapon Damage Back with the Loadout (`tools/simulator_ui.html`) - [DONE]
- Section 3 now has a single Force/Tech Power input. It reads `"Force-Tech Power"`, or `Force Power`, or `Tech Power`, and saving a build writes `"Force-Tech Power"`. That value is still applied to both stats, and a hit still uses only one of them. The two-column grid is Mastery / Power, Force/Tech Power / Critical Rating, Alacrity Rating / Accuracy Rating.
- Main-hand and off-hand min/max moved to section 2 (Loadout, Gear & Rotation), next to the rest of the run config. They still save as `main_hand` / `off_hand` on the run config, and a build save still skips them.
- I am very sorry to remove the Mudkip filler. The outlined "Is the best pokemon" cell sat beside Accuracy Rating so the weapon row would line up, and the `--mudkip` color existed only for that box. The stats grid no longer has a hole for it to fill.
- Verification: local dashboard at `http://127.0.0.1:8799/`. Section 2 shows MH/OH min and max under the relics. Section 3 shows one Force/Tech Power field and no Mudkip cell. Loading a build that only has `Force Power` fills that field, and the value sent with a run is `Force-Tech Power`. No DPS change for a run that does not go through the form. A run started from the form now sends the one field as both powers.
- Not done: `dist/` was not regenerated.

### 83. Build Files Can Set Force and Tech Power from One Key - [DONE]
- A build JSON may set `"Force-Tech Power"`. On load that value is written to both `Force Power` and `Tech Power`, and the shared key is not kept as its own stat. Separate `Force Power` and `Tech Power` keys still work when the shared key is absent. If the shared key is present it overwrites both.
- A hit still uses one pool. Force attacks (`attack_type` 3) read `F_Bonus_Damage` (Force Power only). Tech attacks (`attack_type` 4) read `T_Bonus_Damage` (Tech Power only). Setting both powers to the same number does not add them on one hit.
- The simulator form first filled both Force Power and Tech Power inputs from the shared key. Entry 84 replaces those two inputs with one Force/Tech Power field.
- Verification: full suite 37 run, 37 OK (`tests/test_build_stats.py`: shared key, separate keys, JSON load, prepare, no double hit). No DPS change: existing builds in `data/builds/` still use `Force Power` only, so they load as before.
- Not done: `dist/` was not regenerated, so the static web build does not map the shared key in the form until the next `tools/build_web_release.py`. The local web GUI (`tools/simulator_ui.html`) does.

### 82. Choices and Weapon Ranges Live on the Run Config - [DONE]
- Skill-tree choices are inline on every run config. `dirty_fighting_13gcd.json` and the Hatred spec in `dr_config.json` no longer point at `choices_path`. `data/choices/` is removed, including the stale rotation copy under `data/choices/Specs/`. The catalog, Pyodide bundle, and interactive CLI no longer scan that folder. The CLI asks for each skill-tree level instead (Enter = option 1). A `choices_path` still loads if a file is named, for a config kept outside this repo.
- `Main_hand_min` / `Main_hand_max` / `Off_hand_min` / `Off_hand_max` are no longer stored on builds. Each run config has `main_hand` (`{"min", "max"}`) and `off_hand` (`null`, or a range). Those values are written onto the same stat keys the sim already reads. The web GUI Offhand Option dropdown is gone; off-hand presence is whether `off_hand` is `null` or a range. Saving a build does not write weapon damage, and changing the build preset does not change the weapon inputs.
- Verification: full suite 32 run, 32 OK. `dirty_fighting_13gcd` and `dr_config.json` load. Same-seed DPS (`hatred_13gcd`, seed 42, 300s cap, 6,000,000 dummy HP) before -> after: 42104.6 -> 42104.6, total damage 6,004,113 -> 6,004,113.
- Not done: `dist/` was not regenerated (`tools/build_web_release.py`), so the static web build still has the Offhand Option dropdown and still bundles `data/choices/`.

### 81. Extractor Launcher Always Refreshes Hashes (`run_extractor.py`) - [DONE]
- Every run started from `run_extractor.py` passes `--force-hash-update`, so the Jedipedia hash list, `gom.js`, and `fnv1a64.js` are re-downloaded even when cached copies exist. Direct `src/extractor/main.py` runs are unchanged.
- Verification: no test covers `run_extractor.py`. No DPS change.

### 80. Extractor Launcher Uses `match` (`run_extractor.py`) - [DONE]
- The source prompt, extraction menu, and `--source` preset now use `match`/`case`. The `--live` / `--pts` / `--both` dispatch stays an `if`/`elif` chain. Behavior is unchanged.
- Verification: `py_compile` of `run_extractor.py`. No test covers this file. No DPS change.

### 79. Extractor Launcher Item Ratings (`run_extractor.py`) - [DONE]
- The launcher now passes `--item-rating 340` for Live and `--item-rating 380` for PTS. Both are printed on the menu and in the extraction banner. Direct `src/extractor/main.py` runs are unchanged (still default 344).
- Verification: no test covers `run_extractor.py`. No DPS change until data is re-extracted.

### 78. Extractor Menu Exits After a Run (`run_extractor.py`) - [DONE]
- The extraction menu is shown once. Options 1-5 run and the process exits. Option 6 exits. An invalid choice exits after a warning. There is no "change asset source" option on this menu; the source is chosen in the prompt before it. A failed run exits with code 1.
- Verification: no test covers `run_extractor.py`. No DPS change.

### 77. Linux Steam Defaults in the Extractor Launcher (`run_extractor.py`) - [DONE]
- Steam Live/PTS asset defaults now follow the OS. Windows stays `C:\Program Files (x86)\Steam\steamapps\common\...`. On other platforms the root is `~/.steam/steam/steamapps/common/` (on this machine, `/home/sinrai/.steam/steam/...`), for both `Star Wars - The Old Republic/Assets` and `Star Wars - The Old Republic - PTS/Assets`. The EA launcher presets are unchanged.
- Verification: both Linux directories exist. No test covers `run_extractor.py`. No DPS change.

### 76. Removed the "keep timed buffs" Option from Tactical Swaps (`tools/rotation_builder_ui.html`, `src/swtorsim/setup.py`, `events.py`, `run_config.py`, `data/rotation_builder.py`, tests) - [DONE]
- A tactical swap now always keeps the timed buffs the old tactical already produced (previously the default, with an opt-out `keep_timed_effects: false`). The old tactical's registration, permanent effects, triggers and proc entries are still removed on the swap; behavior for every existing file/default is unchanged.
- Removed: the "keep timed buffs" checkbox in the Pre-Combat swap row, the `keep_timed_effects` parameter of `swap_tactical` / `_unequip_passive`, and its pass-through in `PreCombatRunner` (`events.py`). `normalize_pre_combat_steps` now drops a legacy `keep_timed_effects` key (true or false) from saved files; the engine ignores it. No file in `data/` used the key.
- Tests: `test_builder_pre_combat.py` round-trip no longer uses the key, and `test_keep_timed_effects_default_is_omitted` became `test_legacy_keep_timed_effects_key_is_dropped`. Added `test_tactical_swap.py::test_swap_always_keeps_timed_effects_of_old_tactical` (timed effect from the old tactical survives the swap, permanent one is removed), which covers the now-unconditional behavior that no test checked before.
- Verification: full suite 204 run, 204 OK (203 + the new test). Rotation Builder served locally: swap rows have no checkbox, no console errors. No DPS change (the default path was already "keep"), so no before/after DPS run.
- Not done: `dist/` not regenerated (`tools/build_web_release.py`); the web build still shows the checkbox.

### 75. Ability Icons + Minimizable "Use on Cooldown" Panel (`tools/rotation_builder_ui.html`, `tools/rotation_timeline_ui.html`, `ARCHITECTURE.md`) - [DONE]
- Follow-up to #74. Ability icons now show on the ability rows of the Pre-Combat and Use on Cooldown editors (same `getAbilityIconHtml` / `icons/` source as the timeline and palette). Minimized, each panel also shows a strip of its steps next to the title: ability icons (hover: step number, name, target, "waits if not ready"), plus small chips for Swap (hover: tactical name), Wait (`1.5s`) and Until. Tacticals have no icon in the loadout catalog, so swaps use a chip.
- The "Always Weave (loop only)" panel is renamed **Use on Cooldown (loop only)** and gets the same minimize toggle. UI label only: the rotation JSON key stays `weave`, so existing rotation files and the engine are unaffected. The Cast Timeline window tooltip "Always weave (fired before step N)" now reads "Use on cooldown (...)". The row badge ("Weave") and the dry-run table label ("Weave (before #N)") are unchanged.
- Refactor: the #74 toggle is now shared (`panelCollapsed`, `panelToggleHtml`, `togglePanelCollapse`); the Pre-Combat `localStorage` key `swtorsim_precombat_collapsed` is unchanged, the new one is `swtorsim_weave_collapsed`. Each panel remembers its own state.
- Verification: no automated test covers these UI-only changes. Checked in the Rotation Builder served locally (Assassin / Hatred, 27 abilities, all with icons): icons only on ability rows, all images load, each panel 295px / 123px expanded -> 39px minimized with the strip on one row, steps and weave entries still present in the rotation JSON payload, per-panel persistence across reload, Space/Enter toggle, no console errors. Full suite unchanged: 203 run, 203 OK.
- Not done: `dist/` was not regenerated (`tools/build_web_release.py`), so the web build still shows the old panel names and no icons.

### 74. Minimizable Pre-Combat Panel in the Rotation Builder (`tools/rotation_builder_ui.html`) - [DONE]
- Long pre-combat sequences (plus the "Fight starts when" gate) could take up to 36% of the middle panel and push the rotation timeline down. The Pre-Combat header now has a chevron toggle (click the title, or Enter/Space when focused) that minimizes the panel to a single header row: `Pre-Combat (before pull) - N steps`, plus a "fight-start condition set" note when a pull gate exists.
- UI-only: `preCombatSteps` / `pullConditions` are untouched while minimized, so Save, Download, Raw JSON and Dry-Run still include them. The state is remembered per browser (`localStorage` key `swtorsim_precombat_collapsed`, wrapped in try/catch) and defaults to expanded.
- The Always Weave panel is unchanged.
- Verification: no automated test covers this UI-only change. Checked in the Rotation Builder served locally: expanded 243px -> collapsed 35px with 4 steps, steps retained in the saved JSON payload, Enter-key toggle, pull-gate note, and persistence across reload. Full suite unchanged: 203 run, 203 OK.
- Not done: `dist/rotation_builder.html` was not regenerated; run `tools/build_web_release.py` to publish this change to the web build.

### 73. `reset_timer` Restarts DoT Tick Phase (`abilities.py`, `events.py`, `effects.py`, `test_simulation_integration.py`) - [DONE]
- A Parsely log of the Sniper Marksmanship parse (Corrosive Dart with Agitating Energies) showed every natural Dart tick landing exactly one tick interval (2.8s with alacrity) after the previous Dart hit, i.e. a `reset_timer` proc (Followthrough / Penetrating Blasts) restarts the tick cadence. The sim kept the original tick phase, producing ~40 extra natural ticks per 290s.
- `handle_reset_timer` now bumps `ActiveEffect.tick_generation` and schedules a fresh `DotTick` one `tick_interval` after the reset; `DotTick` discards events from a stale generation. Applies to every ticking effect reset by `reset_timer`; buffs without ticks are unchanged.
- Added `test_12b_reset_timer_restarts_dot_tick_phase` to `tests/test_simulation_integration.py`.
- Validation (`sniper_marksmanship_config_test.json`, first 144s): natural Dart tick gaps are now all 2.8s (before: 0.1s-2.8s); Dart hits 163 -> 141 over 144s. PB/FT proc counts and per-hit values unchanged.
- Known: the full-length DPS comparison (290s, seed 42: 29.8k -> 16.9k) is dominated by a rotation deadlock that the changed timing exposes (`Sub 30: Takedown / Followthrough` step waits forever on a Followthrough buff after a Penetrating Blasts cast at ~148s ends after 0.37s with a single hit; cause not yet investigated; Corrosive Dart then expires, 144s stalled vs 31.6s before). Not caused by the tick change itself; needs a rotation/engine decision.

### 72. Agent Instructions Overhaul (`AGENTS.md`, `CLAUDE.md`, docs) - [DONE]
- `AGENTS.md`: added §0 (no git commits; ask when ambiguous); widened §1 so ALL combat math formulas are frozen (combat_math, curves, entities timing formulas), with stat routing changes only on explicit request; documented the exact unittest command in §4; flagged missing `Stat_IDs.xlsx` / catalog tool in §3 and §8; §9 now requires a baseline run, pre-existing failure reporting, and before/after DPS for damage-affecting changes; §10 defines document roles; new §11 (extracted game data is ground truth) and §12 (no debug output in repo root).
- Added `CLAUDE.md` (`@AGENTS.md`) so Claude Code loads the rules automatically.
- `docs/developer_guide.md` / `ARCHITECTURE.md`: fixed the pytest command, marked tools and tests that are missing from the repo, and aligned the formula invariant with `AGENTS.md`.
- `.gitignore`: ignore root `debug_*.html` / `debug_*.json` from `tools/debug_sim.py`.
- Verification: no code changes. Suite baseline 83 run, 81 pass, 2 import errors in untracked WIP tests (tracked in `TODO.md`).

### 71. `is_by_tag` Stack Limit Enforcement & Armor Debuff Double-Application Fix (`entities.py`, `abilities.py`) - [DONE]
- **Root Cause Identified**:
  - The training dummy initializes with permanent armor debuff `Sundered (Physical)` (-20% armor, tag `tag.abl.debuff.armor_reduced_stacks_by_tag`).
  - When Penetrating Blasts channeled and applied its own effect #4 (`abl.agent.skill.marksmanship.penetrating_blasts:4`), because both entries had different keys, `Dummy.recalculate_stats` summed both modifiers: `-0.20 + -0.20 = -0.40` (-40% armor reduction). Target armor dropped from 17225 to 10335 instead of 13780, inflating Marksmanship damage.
  - In SWTOR GOM, debuffs sharing `tag.abl.debuff.armor_reduced_stacks_by_tag` specify `stack_charge.is_by_tag: true` with `nr_occurances: 1`.
- **Fix (`entities.py :: Entity.apply_effect`, `abilities.py`)**:
  - Implemented `is_by_tag` stack limit enforcement in `apply_effect`: when an incoming effect has `is_by_tag: true`, any active effect sharing `relevant_tags` is refreshed/superseded rather than stacked, preserving permanent dummy debuff durations (`expires_at is None`).
  - Fixed `include_effect_refreshes` in `apply_effect` to strictly check matching `fqn` and `number`, ensuring cross-ability by-tag replacements (PB over Snipe Followthrough) still trigger procs.
  - Fixed channel cleanup in `abilities.py` around line 1925 to skip independent debuffs and passive effects (`duration > 0.0 or is_passive`).
- **Verification (`tests/test_simulation_integration.py :: test_28_sundered_armor_debuff_no_double_application`)**:
  - Verified target dummy armor stays strictly at 13780 (-20%) before and after Penetrating Blasts.
  - Full regression pass: 79/79 tests passing (100% pass rate).

### 70. Talent Extractor: Renamed Tag-Conditional Stat Fields (src/extractor/talents.py) - [DONE]
- A game patch renamed the GOM schema fields for tag-conditional talent stats: `talTalentStatsIfTagExists` -> `talStatsIfTagExists` (rank block list) and `talTalentStatTag` -> `talStatInfoTag` (per stat entry). The old names no longer exist in the current `gom.js` schema, so the extractor silently dropped every tag-conditional stat entry.
- This is what broke `tests/test_extracted_load.py::test_every_parsed_file_round_trips` on the `saw_requires_tag` existence assertion (previously tracked in the TODO queue).
- Fix: `_RANK_STAT_LIST_FIELDS` now accepts both the legacy and current list names; `_parse_stat_change` gained an `in_tag_block` flag and only reads the tag (legacy `talTalentStatTag` or current `talStatInfoTag`) for entries from the if-tag-exists block. The new `talStatInfoTag` field exists (empty) on plain stat entries too, so it must not be read outside the tag block.
- Verification: full live re-extraction recovers 8 tag-conditional stat entries across 6 talents (Trooper: Incendiary Ignition, Gravitating Bolt x2, Gravitating Compound; Bounty Hunter: Tracing Residue, Signature Shot x2, Incendiary Ignition). Full test suite 26/26 passing.
- Follow-up: the current schema also has `talStatInfoTagAppliedByCaster` and `talStatInfoTagObject` on stat entries, not captured yet - worth modeling before the engine starts consuming `requires_tag`.
### 69. Canonical Effect IDs and EffectCollection Dual-Lookup Architecture (`effects.py`, `entities.py`, `abilities.py`, `setup.py`) - [DONE]
- **Architectural Motivation**:
  - Previously, `entity.effects` was a standard dictionary keyed by effect display name (`effect_key = raw_effect_name`).
  - Across the 367 effect names shared by multiple abilities (with 215 having conflicting tags, durations, or action types), applying a same-named effect clobbered the existing effect in `self.effects[effect_key]`, prematurely un-subscribing proc listeners via `sim.triggers.unsubscribe`, deleting stat modifiers from `recalculate_stats()`, and desynchronizing `EffectExpire` and `DotTick` scheduled events.
- **Canonical Effect ID & EffectCollection (`effects.py`, `entities.py`, `abilities.py`, `setup.py`)**:
  - Implemented `ActiveEffect.canonical_id` property computing `f"{fqn}:{number}"` (matching SWTOR GOM's authoritative `ability/number` schema).
  - Implemented `EffectCollection(dict)` in `src/swtorsim/effects.py` supporting dual-lookup:
    - Primary keys are canonical effect IDs (`abl.agent.snipe:2`, `abl.agent.skill.marksmanship.penetrating_blasts:3`), allowing distinct effects to coexist without collision.
    - Transparent name-based lookups (`__contains__`, `__getitem__`, `get`, `pop`, `get_all`): rotational rules, telemetry, and unit tests using display names (`"Followthrough"`, `"Recklessness"`) resolve across active instances.
  - Updated `Entity.apply_effect` to store effects under their canonical ID while passing `display_name` to `sim.tracker` and `sim.tracer`.
  - Updated `Effect.execute` in `abilities.py` to evaluate refresh state against the exact canonical ID.
  - Updated `Entity.cleanup_expired_effects` to resolve and log user-facing display names upon effect expiration/removal.
- **Verification (`tests/test_simulation_integration.py :: test_27_canonical_effect_ids_and_collection_dual_lookup`)**:
  - Added unit test asserting concurrent coexistence of same-named effects, dual lookup by display name and canonical ID, and isolated popping.
  - Full regression pass: 78/78 tests passing (100% pass rate).

### 68. Penetrating Blasts Followthrough Reset After Snipe (`entities.py`) - [DONE]
- **Root Cause (`entities.py :: Entity.apply_effect`)**:
  - Effects are keyed by name. Snipe (effect 2) and Penetrating Blasts (effect 3) both apply an effect named `Followthrough` (by-tag stacking on `tag.abl.agent.follow_through`); only PB's carries `tag.abl.agent.reset_followthrough`.
  - When PB finished channeling while Snipe's proc was still active, the dispatch context flagged `include_effect_refreshes=True`, so Recoil Control's `on_effect_received` listener (`include_effect_refreshes: false`) rejected it and the 100% Followthrough cooldown reset (`modify_cooldown`, `amount=-1.0`, `is_percentage=true`) never fired.
- **Fix**: A refresh is now only flagged when the existing instance is the same blueprint effect (matching ability `fqn` and effect `number`). A different effect replacing a same-named / by-tag instance counts as a fresh application.
- **Verification (`tests/test_simulation_integration.py :: test_26_penetrating_blasts_resets_followthrough_after_snipe`)**:
  - Snipe -> Followthrough -> Snipe -> Penetrating Blasts: asserts `Recoil Control_3` is applied and Followthrough's cooldown is cleared. Fails without the fix, passes with it.
  - Full regression pass: 77/77 tests passing (100% pass rate).

### 67. Pre-Cast & Pre-Combat Sequencing with First-Damage Combat Clock Activation (`engine.py`, `events.py`, `metrics.py`, `run_config.py`, `setup.py`, `web_gui.py`, `tester.py`) - [DONE]
- **First-Damage Combat Clock Parity (`engine.py`, `metrics.py`, `events.py`)**:
  - Aligned combat clock initialization with live SWTOR combat logs and StarParse: `combat_start_time` is dynamically captured on the exact timestamp the first damaging hit lands (`ApplyDamageLand`).
  - Updated `Simulation.run_timed` to evaluate stopping conditions relative to `combat_start_time + duration`, guaranteeing the full designated combat window is simulated regardless of pre-cast duration.
  - Added `Simulation.get_combat_duration()` and updated `Metrics.get_combat_duration()` and `Metrics.print_metrics()` to compute DPS as `total_damage / (sim.current_time - combat_start_time)`, preventing pre-combat cast delays from deflating DPS metrics.
- **Pre-Combat Execution Engine & Event Lifecycle (`events.py`, `setup.py`)**:
  - Implemented `PreCombatEvent` in `src/swtorsim/events.py` to step through pre-combat sequences (`stealth`, offensive cooldowns, hard-cast openers, channels) prior to priority rotation activation.
  - Automatically advances steps respecting cast times (`calculate_cast_time`), channel durations (`calculate_channel_duration`), and GCDs (`calculate_gcd`).
  - Once pre-combat steps conclude, hands off immediately to `PlayerReady` at `max(sim.current_time, player.next_gcd)`, allowing the player to engage the rotation off-GCD without artificial delay.
- **RunConfig & Web GUI Integration (`run_config.py`, `setup.py`, `web_gui.py`, `tester.py`, `rotation.py`, `rotation_builder.py`)**:
  - Added `precast` (string or dict) and `pre_combat` (list of strings or dicts) fields to `RunConfig`.
  - Added `normalize_pre_combat()` helper to sanitize and deduplicate precast abilities and multi-step pre-combat queues.
  - Integrated pre-cast support across single runs and multi-core worker slices in `web_gui.py` and `tester.py`.
  - Added dictionary wrapper support (`{"sequence": [...]}` or `{"steps": [...]}`) to `Rotation.build_steps` and `normalize_rotation_steps` in `data/rotation_builder.py`.
  - Wired precast/pre-combat into `run_dry_run_preview` in `data/rotation_builder.py` with combat duration-based DPS calculation.
- **Verification (`tests/test_precast.py`)**:
  - Created comprehensive unit test suite covering:
    - String, dict, and mixed list input normalization with deduplication.
    - Hard-cast ability pre-cast with alacrity scaling starting clock when damage lands.
    - Multi-step pre-combat staging (`stealth` + `recklessness` + cast) verifying stealth breaks and reckless charges consume on damage.
    - Backwards compatibility verifying default 0.0s start when no pre-cast is specified.
  - Full regression pass: 75/75 tests passing (100% pass rate).

### 66. Icon Resolution & Archive Hash Collision Fix for Takedown & Creeping Terror (`icons.py`, `rotation_builder.py`, `web_gui.py`, `build_web_release.py`) - [DONE]
- **Takedown & Subdirectory Hash Collision Resolution (`src/extractor/icons.py`)**:
  - Root Cause: Takedown and 7 other Agent abilities/talents reference `ablIconSpec: "imperialagent"`. In `hashes.bin`, `/resources/gfx/icons/larger/imperialagent.dds` (non-existent in game archives) overwrote `/resources/gfx/icons/imperialagent.dds` (valid icon).
  - Fix: Updated `build_icon_hash_index()` to prioritize root `/resources/gfx/icons/<stem>.dds` over subdirectories (`larger/`). Extracted `imperialagent.png` and created `takedown.png` alias in both live and web distribution icon directories.
- **Creeping Terror Casing & Routing Resilience (`tools/rotation_builder_ui.html`, `rotation_builder.py`, `web_gui.py`, `build_web_release.py`)**:
  - Root Cause: Blueprints specified `"icon": "creepingTerror.png"` (camelCase) while the DDS in game archives and on disk was `creepingterror.png` (lowercase), causing 404s on case-sensitive servers and web clients.
  - Fix:
    - Added automated lowercase retry fallback in `getAbilityIconHtml()` via `onerror`.
    - Added case-insensitive fallback resolution in both `data/rotation_builder.py` and `src/swtorsim/web_gui.py`.
    - Added lowercased copies and slug aliases (`creeping_terror.png`, `takedown.png`) in `tools/build_web_release.py`.
- **Verification**:
  - Verified presence of `imperialagent.png`, `takedown.png`, `creepingterror.png`, and `creeping_terror.png` in `tools/web/icons` and `dist/icons`.
  - Rebuilt web release via `tools/build_web_release.py` and confirmed 100% test pass rate (70/70 passing).

### 65. Drag-and-Drop Rotation Workflow & Step Type Switching (`tools/rotation_builder_ui.html`, `dist/rotation_builder.html`) - [DONE]
- **Full Drag-and-Drop Interaction Support**:
  - **Palette to Timeline / Block**: Dragging abilities from the palette onto the timeline automatically inserts a step with smart detection (Off-GCD -> Optional Step; On-GCD -> Priority Block). Dropping onto existing Priority Blocks adds candidates at rank; dropping onto Fixed/Optional steps upgrades them to a Priority Block containing both abilities ("folder-style").
  - **Timeline Step Reordering**: Added draggable grip handles (`⋮⋮`) and top/bottom drop insertion indicators to reorder steps or the End Of Opener anchor.
  - **Priority Block Candidate Reordering**: Added draggable grip handles to pool rows allowing frictionless reordering of candidate priority ranking or moving candidates between blocks.
  - **Bottom & Empty Drop Targets**: Added dedicated drop zones to easily append abilities or start empty rotations.
- **Interactive Step Type Selector**:
  - Replaced static step type badges with an interactive styled `<select>` (`Fixed Cast`, `Optional (Non-Blocking)`, `Priority Block`).
  - Seamless, lossless conversion between step types preserving ability selections, lead times, and conditional rules.
- **Terminology Alignment ("Loop Anchor" -> "End Of Opener")**:
  - Renamed "+ Loop Anchor" button and "=== LOOP ANCHOR ===" timeline divider card to "+ End Of Opener" and "=== END OF OPENER ===", while preserving underlying `type: "loop_anchor"` JSON engine compatibility.
- **Palette Action Overlay & Overlap Resolution (Option 2)**:
  - Configured `+Block` and `+Opt` buttons to appear on card hover (`.palette-item-actions` with clean gradient backdrop overlay), freeing up the full width by default.
  - Added CSS text truncation (`.ability-name-text`) and `flex-shrink: 0` on badges, completely preventing any overlap or text wrapping on long ability names (e.g. *Countermeasures*, *Ballistic Shield*).
- **Static Web Distribution**:
  - Rebuilt `dist/rotation_builder.html` and verified 100% test pass rate across the full regression suite (70/70 passing).

### 64. Ability & Effect Icon Extraction, Web Serving & Rotation Builder UI Integration - [DONE]
- **Standalone Icon Extraction Pipeline (`tools/extract_icons.py`)**:
  - Implemented standalone extractor tool that auto-detects SWTOR game asset directories (Steam / EA / standard paths).
  - Scans parsed ability and talent JSON blueprints for referenced icon specifications.
  - Resolves FNV-1a 64-bit hashes against `data/extractor/hashes.bin` and extracts DDS textures directly from `swtor_main_gfx_assets_1.tor`.
  - Converts DDS textures to RGBA PNGs using Pillow into `data/extractor/live/icons/` and mirrors to `tools/web/icons/` (1,035 icons extracted and converted in ~15s).
- **Talent Icon Extraction Enhancement (`src/extractor/talents.py` & `src/extractor/cli.py`)**:
  - Added `talTalentIcon` extraction to `_build_talent_payload` to populate `"icon"` on talent nodes.
  - Updated `build_talents` to collect talent icon stems into `icon_stems`.
- **Loadout Catalog & HTTP Route Wiring (`data/rotation_builder.py` & `src/swtorsim/web_gui.py`)**:
  - Updated `discover_loadout_catalog()` to propagate `"icon"` on active abilities, skill tree entries, buffs, debuffs, and procs.
  - Added `/icons/<filename>.png` HTTP static handler to `RotationBuilderRequestHandler` and `SimulatorRequestHandler`.
- **Rotation Builder UI Visual Enhancement (`tools/rotation_builder_ui.html`)**:
  - Integrated high-resolution 28x28 / 26x26 / 22x22 icon thumbnails with rounded borders and hover zoom across:
    - Left Palette (Abilities, Buffs, Debuffs, Procs tabs).
    - Skill Tree Choice drawer buttons.
    - Timeline Fixed Cast and Optional Cast step headers.
    - Priority Block pool rows.
  - Added graceful fallback handling (`onerror="this.style.display='none';"`) and lazy loading.
- **Static Web Distribution (`tools/build_web_release.py`)**:
  - Integrated icon copying to `dist/icons/` during static Pyodide WASM web release builds.
- **Verification & Testing (`tests/test_icon_integration.py`, `tests/test_cast_resource_timing.py`)**:
  - Added unit and integration tests verifying hash indexing, catalog propagation, and icon directories (70/70 tests passing).

### 63. Proc Energy Regain Telemetry Wiring in Debug Dashboard (`events.py`, `abilities.py`, `triggers.py`, `html_reporter.py`) - [DONE]
- **Tracer Telemetry for `ResourceGainEvent` (`src/swtorsim/events.py`)**:
  - Wired `ResourceGainEvent.resolve(sim)` to pass `sim.tracer.record_resource_change(...)` with actual current pool value, restored amount (`delta`), and descriptive origin source.
  - Ensures all one-time resource restorations update the `resource_samples` sparkline and appear under the event log "Resource" filter.
- **Proc Context & Attribution in Action Handlers (`src/swtorsim/abilities.py` & `src/swtorsim/triggers.py`)**:
  - Propagated `is_proc: True` and `trigger_name` inside `TriggerManager.dispatch` execution context.
  - Enhanced `handle_resource_gain_action` and `handle_resource_spend_action` to extract the originating proc or ability name (e.g. `Proc: Ballistic Redistribution`) instead of generic uninformative labels.
  - Wired `handle_resource_spend_action` to record spend deltas when abilities consume resources via branch actions.
- **Visual Styling for Proc Resources in Debug Dashboard (`src/swtorsim/debug/html_reporter.py`)**:
  - Highlighted proc resource regains with distinct crit badge styling (`badge-crit`) and accent text in the interactive Event Log table.
- **Unit Testing (`tests/test_resource_tracer.py`)**:
  - Added test coverage verifying `ResourceGainEvent` logging, proc attribution in `handle_resource_gain_action`, and spend action tracking (62/62 tests passing).

### 62. Engine Decoupling, Hot-Path Performance & CRLF Integrity (`abilities.py`, `rotation.py`, `combat_math.py`, `events.py`) - [DONE]
- **Pure Fast Path for `can_cast` in `src/swtorsim/abilities.py`**:
  - Restored `can_cast()` as a zero-string-allocation boolean check for maximum speed in standard/Monte Carlo simulation runs.
  - Decoupled human-readable rejection strings into `check_cast_eligibility()`, which is now only evaluated when diagnostic tracers demand error reasons.
- **Priority Block Fall-Through Restoration in `src/swtorsim/rotation.py`**:
  - Restored the standard single-invocation evaluation path (`if wanna_cast: ... if ability and ability.cast(...): return True`) when `sim.tracer is None`, eliminating double-evaluation of charge modifiers, costs, and conditions.
  - Resolved early abort bug: even when tracer is active, if `ability.cast()` returns `False`, candidate failure is recorded and evaluation continues to check lower-priority pool options instead of immediately aborting the block.
- **Guarded Math Audit in `src/swtorsim/combat_math.py` & `src/swtorsim/events.py`**:
  - Guarded `modifiers['_buckets']` and `action_data["_audit"]` with `if action_data.get("record_audit"):`.
  - Prevented millions of dictionary comprehensions and `round()` calls from executing during standard/batch runs when `sim.tracer is None`.
- **Repository CRLF Line-Ending Standardization**:
  - Normalized line endings to CRLF across all touched repository files in accordance with `AGENTS.md` Rule 6.

### 61. Interactive Simulation Debugger, Diagnostics & Character Loadout Inspector (`src/swtorsim/debug/`, `tools/debug_sim.py`, `main.py`) - [DONE]
- Implemented comprehensive diagnostic simulation runner and interactive HTML visual report generator:
  - **`CombatTracer` (`src/swtorsim/debug/tracer.py`)**: Zero-overhead observer recording:
    - Character metadata, level, class, environment (LIVE/PTS), target dummy HP.
    - Complete character stat profiles (base ratings, effective stats, derived attributes: DR %, Crit %, Multiplier %, Accuracy %, Alacrity %, calculated GCD, weapon damage min/max, standard health, and bonus damage).
    - Full loaded passives roster categorized by origin (Discipline Baseline, Talent Choices, Tactical, Legendary Implants, Relics, Class Buffs) with their individual stat changes, triggers, and branches.
    - Active abilities roster (cooldowns, energy costs, cast/channel durations, energy types, tags).
    - Authoritative Proc Registry (`lockout_effect`, `trigger_icd`, `proc_buff`).
    - Initial target dummy setup and preloaded raid debuffs.
    - Chronological event timeline (casts, damage hits, buff applications/refreshes/expirations, stack updates, resource ticks/spends, rotation decisions, procs, and stalls).
  - **Standalone Interactive HTML Dashboard (`src/swtorsim/debug/html_reporter.py`)**:
    - Embedded zero-dependency responsive dark-mode HTML visualizer.
    - **Interactive SVG Timeline & Multi-Track Swimlanes**: Ruler, zoom in/out, pan, live time scrubber cursor, Cast bar track, Resource line chart, Target HP curve, Buff active windows with stack count badges, and Live HUD.
    - **Initial Character & Loadout Tab**: Searchable tables for derived combat attributes, loaded passives directory, active abilities roster, proc registry, and target debuffs.
    - **Rotation Decision Inspector Tab**: Step-by-step priority block decision log displaying every evaluated ability, rule validations, and explicit pass/fail rejection reasons (on cooldown, insufficient resource, active cast/channel, rules unmet).
    - **Hit Math Auditor Tab**: Hit-by-hit equation inspector showing base damage rolls, all 6 empirical modifier buckets with contributing buffs, crit roll vs threshold, crit multipliers, armor penetration, and mitigation math.
    - **Chronological Event Log Tab**: Interactive log filterable by category (All, Casts, Hits, Buffs, Procs, Resource, Rotation, Stalls) and text search.
  - **CLI Runner Integration (`tools/debug_sim.py` & `main.py --debug`)**:
    - Added `tools/debug_sim.py` with arguments for `--hp`, `--duration`, `--output`, `--pts`, `--no-browser`, and `--json`.
    - Added `--debug` and `--html-out` flags to `main.py` for 1-command invocation (`.\tools\pyclean.exe main.py <config> --debug`).
    - Added `check_cast_eligibility` to `Ability` in `abilities.py` for exact human-readable rejection reasons.
    - Added `current` property alias to `ResourcePool` in `resources.py`.

### 60. Web Rotation Builder Dual-Mode Sub-30 Helper (rotation_builder_ui.html, dist/) - [DONE]
- Styled .rotation-mode-bar with standard vibrant orange (#ff7818) in light mode with high-contrast inputs and labels and dark theme integration in dark mode.
- Enforced single-line horizontal layout (white-space: nowrap; flex-wrap: nowrap; overflow-x: auto;) with generous box widths (min-width: 185px for threshold, min-width: 220px for ability select).
- Removed all emojis across tabs, badges, buttons, and options per UI cleanliness and Codepage Safety standards.
- Implemented dual-mode timeline view tabs in 	ools/rotation_builder_ui.html (Rotation vs Sub 30 helper):
  - In Sub 30 helper mode:
    - Provides configurable HP Threshold selector (30%, 35%, 40%, 25%, 20%) and auto-detected class execute ability selector.
    - **Fixed Steps**: 1-click [⚡ Replace for Sub 30] automatically transforms the fixed step into a priority block with the execute ability as Priority #1 under the HP threshold and the original fixed ability as default fallback, with 1-click [Revert to Fixed].
    - **Priority Blocks**: 1-click [⚡ Add Sub 30 Priority #1] prepends the execute ability to the top of the block with 	arget_hp_below_pct. Existing execute priorities are highlighted in gold with 1-click removal.
    - **Optional Steps**: 1-click [⚡ Tag as Sub 30 Only] toggles 	arget_hp_below_pct.
    - **Between Steps**: 1-click [+ Insert Sub 30 Optional Weave] inserts an off-GCD execute cast.
  - In Rotation mode:
    - Standard clean timeline display with subtle [⚡ Sub 30] badges on any step containing execute logic.
- Recompiled web release assets via 	ools/build_web_release.py (dist/rotation_builder.html, dist/swtorsim_assets.zip).

### 59. WebUI Simulation Payload Inline Choices & Preset Simulate Button State (web_gui.py, run_config.py, config_load.py, simulator_ui.html) - [DONE]
- Fixed disabled Simulate button after loading run configuration preset:
  - In 	ools/simulator_ui.html (pplyPresetRunConfig): added missing call to updateSimulateButtonState(). Previously, programmatic population of class/spec/rotation from presets did not fire DOM change events, leaving the button in its initial disabled state from the clean slate start.
- Fixed simulation error Invalid run config: - choices_path file not found: . on Web simulator:
- Fixed simulation error Invalid run config: - choices_path file not found: . on Web simulator:
  - In src/swtorsim/web_gui.py (_resolve_simulation_inputs_from_payload):
    - Extracted inline choices / choices_override before instantiating RunConfig, passing choices=choices_data.
    - Only resolved choices_path if a non-empty string is provided; otherwise left it as " " instead of resolving empty path to root workspace directory (\.\).
 - In src/swtorsim/run_config.py (alidate_run_config):
 - Allowed choices_path validation check to pass whenever config.choices is non-empty or when path is empty or \.\.
 - Guarded skill tree choices loading to only read choices_path when non-empty and not \.\.
 - In src/swtorsim/config_load.py (selected_fqns_from_config):
 - Added guard against empty/dot choices_path when resolving skill tree choices.
 - In ools/simulator_ui.html (uildExportRunConfigObject):
 - Cleaned exported run config payload to export choices: CURRENT_CHOICES directly without stale choices_path.
- Recompiled web release assets via ools/build_web_release.py (dist/swtorsim_assets.zip, dist/index.html).

### 58. WebUI Run Config Export/Import Overrides & Skill Tree Descending Level Order (simulator_ui.html, web_gui.py, pyodide_bridge.py) - [DONE]
- Fixed manual override preservation during Run Config Export and Import:
  - In `tools/simulator_ui.html` (`buildExportRunConfigObject`): exported `stats_override` alongside `choices_override`, capturing manual stat changes and tree choice customizations.
  - Ensured environment-agnostic exports (no environment/pts toggle serialized in the export JSON).
  - In `src/swtorsim/web_gui.py` (`load_run_config_bundle`) and `src/swtorsim/pyodide_bridge.py` (`LOAD_BUILDER_RUN_CONFIG`): merged `choices_override` onto `choices_data` and applied `stats_override` onto `stats_data` when hydrating run config bundles.
  - In `tools/simulator_ui.html` (`applyPresetRunConfig`): prioritized `rc.choices_override` over baseline choices and restored `stats_override` directly to input fields and computed sheet stats.
- In `tools/simulator_ui.html` (`renderSkillTreeDrawer` and `updateChoicesBadge`):
  - Inverted the sort order of skill tree levels to descending order (`(parseInt(b, 10) || 0) - (parseInt(a, 10) || 0)`), placing the highest level (L73) at the top down to the lowest level (L23) at the bottom.
- Recompiled web release assets to `dist/` via `tools/build_web_release.py`.



### 57. Energy Barrel & Channeled Resource Cost Scaling (STAT_abl_cost_energy 69) (entities.py, test_simulation_integration.py) - [DONE]

- Fixed a resource cost bypass in `src/swtorsim/entities.py` (`Player.calculate_resource_cost`):

  - In GOM data, channeled abilities (e.g. *Penetrating Blasts*, *Penetrating Rounds*, *Suppressive Fire*, *Force Lightning*) have `energy_cost: null` (`0.0`) at the root ability level because resource costs are primarily spent per-tick through branch actions.

  - Previously, `calculate_resource_cost` exited early via `if base_cost <= 0.0: return 0.0`, completely skipping stat modifiers on abilities with zero/null base cost.

  - Removed premature zero-cost early exit and normalized base cost via `base = max(0.0, float(base_cost or 0.0))`, evaluating modifiers on `STAT_abl_cost_energy` (69), `STAT_abl_cost_force` (68), and `STAT_abl_cost_action_points` (70).

  - Ensured non-negative cost clamping (`max(0.0, final_cost)`), preserving `0.0` cost for unmodified free abilities and free abilities with cost reductions.

- Verified Marksmanship Sniper Level 39 choice 2 (*Energy Barrel* / `abl.agent.skill.marksmanship.mods.tier3.efficient_shots`):

  - Correctly evaluates $+10.0$ flat energy cost on *Penetrating Blasts*, charging 10 energy upfront upon cast + 20 energy over the channel (30 total energy).

  - Verified `can_cast` gate blocks *Penetrating Blasts* when player energy is insufficient for the upfront cost (< 10 energy).

  - Verified Sharpshooter Gunslinger Republic mirror (*Energy Barrels* / `abl.smuggler.skill.sharpshooter.mods.tier3.energy_barrels` on *Penetrating Rounds*).

- Added regression test `test_25_energy_barrel_channeled_cost_scaling` to `tests/test_simulation_integration.py`.


### 56. Energy Tanks & Max Resource Stat Scaling (STAT_cbt_tech_energy_max, STAT_cbt_force_force_max) (resources.py, entities.py, combat_math.py, test_simulation_integration.py) - [DONE]
- Implemented maximum resource capacity scaling for Tech and Force classes:
  - Mapped canonical class-to-resource definitions in `src/swtorsim/resources.py` (`CLASS_RESOURCE_MAP`), ensuring all 16 advanced classes (e.g. Sniper, Operative, Gunslinger, Scoundrel -> Energy; Mercenary, Powertech -> Heat; Sorcerer, Assassin -> Force; etc.) properly instantiate their respective `ResourcePool` subclass.
  - Initialized `base_max_value` on `ResourcePool` to track the unbuffed baseline pool capacity.
  - In `src/swtorsim/entities.py` (`Player.recalculate_stats`), aggregated `STAT_cbt_tech_energy_max` (Global ID `9`) and `STAT_cbt_force_force_max` (Global ID `10`) modifiers (supporting both flat and percentage bonuses without magnitude heuristics).
  - Dynamically scaled `player.resource.max_value` during stat recalculation and preserved initial full capacity (`current_value = new_max`).
  - Added stat IDs `9` and `10` to `_SKIP_BASE_STATS` in `src/swtorsim/combat_math.py` and `combat_math_unbucketed.py`.
- Verified passive talent `tal.agent.energy_tanks` on Sniper (`EnergyPool`): maximum energy scales from 100 to 110, expanding the top 5.0 energy/sec regen bracket (>= 60 energy) to a 50 energy operating buffer.
- Verified passive talent `tal.sith_inquisitor.skill.force_attunement` on Sorcerer: maximum force scales from 100 to 600.
- Added regression test `test_24_energy_tanks_max_energy_scaling` to `tests/test_simulation_integration.py`.

### 55. GOM WeaponMode Architecture (Ranged=3, Melee=2, Wildcard=1) & Recharge CDR (events.py, triggers.py, abilities.py, test_ability_execution.py) - [DONE]
- Fixed a trigger rejection issue in `src/swtorsim/triggers.py` and `src/swtorsim/events.py` where GOM `weapon_mode` represents combat weapon modes (1 = Universal Wildcard, 2 = Melee, 3 = Ranged, 4 = Cover).
- In `src/swtorsim/events.py`: resolved `weapon_mode` directly from hit `attack_type`: `weapon_mode = 3 if attack_type == 2 else 2` for weapon attacks, and `0` for non-weapon / periodic DoTs.
- In `src/swtorsim/triggers.py`: `req_weapon_mode: 1` serves as the wildcard matching all damage events (including pure Force spells and Tech DoTs), while `weapon_mode: 2` (Melee) and `weapon_mode: 3` (Ranged, e.g. *Lazer Focus*, *Ballistic Redistribution*) strictly match their respective weapon strikes and reject periodic DoT ticks.
- Fixed charge-based ability CDR handling in `src/swtorsim/abilities.py`:
  - Initialized and tracked `recharge_target_time` on `Ability` when `schedule_recharge()` creates an active `ChargeRestoreEvent`.
  - In `handle_cooldown_modification()`, routed `modify_recharge_time` on charge-based abilities (`has_charges = True`) to advance the active in-flight `ChargeRestoreEvent` rather than modifying the static base attribute.
  - If the advanced target time reaches or passes current simulation time, the charge is restored immediately and chains the next recharge timer.
  - Prevented double-dipping when a blueprint branch contains both `modify_cooldown` and `modify_recharge_time` (e.g. *Lazer Focus*, *Lucky Thoughts*, *Retargeting*).
- Added unit test `test_modify_recharge_time_advances_charge_restore_event` to `tests/test_ability_execution.py`.
- Verified Marksmanship Sniper Level 43 choice 3 (*Lazer Focus*): damage hits now proc reliably with 50% chance, restoring *Laze Target* charges in ~8s instead of the full 60s base recharge time.

### 54. Off-GCD Ability Channel & Cast Awareness for Optional Rotation Steps (rotation.py, events.py, test_optional_lead_time.py) - [DONE]
- Fixed an issue where `OptionalAbilityStep.evaluate` in `src/swtorsim/rotation.py` prematurely resolved and skipped optional off-GCD abilities during active channels or hard casts (e.g. `Sniper Volley` following `Penetrating Blasts`).
- In `OptionalAbilityStep.evaluate`, expanded the evaluation window with `is_channeling_or_casting` and `should_wait`:
  - Off-GCD abilities continue to freely weave during instant ability GCDs.
  - When the character is locked in an active channel or active cast, `OptionalAbilityStep` blocks and waits (`return False`) rather than prematurely skipping at GCD expiration.
  - Once the channel/cast completes and the character is free, `OptionalAbilityStep` evaluates cleanly: casting if off cooldown, or skipping if on cooldown.
- In `src/swtorsim/events.py` (`PlayerReady.resolve`), guarded stall detection so that characters actively executing a channel or cast longer than the GCD do not falsely log rotation stalls.
- Added regression test `test_optional_off_gcd_waits_for_active_channel_and_does_not_skip` to `tests/test_optional_lead_time.py`.
- Verified Marksmanship Sniper rotation (`marksmanshipv2(1).json`): `Sniper Volley` now casts reliably 4 times across a 180s simulation on its 45s cooldown.

### 53. Agitating Energies Tactical Parity & In-Place Effect Expiration Fix (events.py, test_simulation_integration.py) - [DONE]
- Located and audited the Agitating Energies tactical across GOM blueprints and engine dispatch:
  - Mapped public item name 'Agitating Energies' to internal GOM ability FQN 'abl.itm.tactical.sow.age_smu.sni_gun.mark_sharp.dmg_sust_01' (parsed blueprint named 'Corrosive Followthrough').
  - Fixed premature DoT expiration in 'EffectExpire.resolve' by guarding against stale expiration events when 'sim.current_time < active_effect.expires_at - 1e-6'.
  - Fixed DoT tick termination in 'DotTick.resolve' when 'ticks_remaining <= 0' by recomputing remaining ticks when 'expires_at' was extended in the future by a timer reset.
  - Verified dual-class mechanic parity: passive +20% damage done (Stat 79) to Corrosive Dart and Vital Shot, and reactive timer reset + extra tick damage on dummy on Followthrough/Penetrating Blasts (Sniper) and Trickshot/Penetrating Rounds (Gunslinger).
  - Added regression test 'test_12_agitating_energies_refreshes_dot_and_triggers_damage' to 'tests/test_simulation_integration.py'.

### 52. Proportional Channel Tick Interval Scaling & Followthrough Proc Fix (abilities.py) - [DONE]
- Fixed an issue where channeled abilities with reduced duration (such as Penetrating Blasts under Sniper Volley's 10% channeling reduction) truncated total ticks from 5 to 4 due to banker's rounding (
ound(1.8 / 0.4) == 4).
- In Ability._start_channel, preserved 	otal_ticks based on channel_duration / base_interval and scaled scaled_interval = scaled_duration / base_ticks proportionally across duration compression.
- Ensures tick 5 of Penetrating Blasts always executes, successfully applying 	ag.abl.agent.reset_followthrough and granting 	ag.abl.agent.follow_through to prevent rotation stalls on Followthrough.

### 51. Multi-Bucket Hypothesis Completeness Audit for Target-State Conditionals (modifier_bucketing_log.md, modifier_bucketing_master_checklist.md) - [DONE]
- Audited all empirical tests in docs/modifier_bucketing_log.md to verify whether tests with multiple active buckets explicitly formulated and documented all combinatorial hypotheses:
  - Identified Tests 7, 12, and 16 (where an AoE ability was tested against a target with both BUCKET_1 baseline buffs and BUCKET_2 Overwhelmed AoE debuff active simultaneously).
  - Previously, all three test tables omitted Option B (Additive pooling in BUCKET_2 with Overwhelmed), presenting only Option A (Additive in BUCKET_1) vs Option B (Independent Bucket).
- Updated Test 7 (Darkness Assassin Torment, Stat 389 on Lacerate):
  - Formulated Option B (Additive in BUCKET_2 with Overwhelmed, 1.56250x, non-crit ceiling 9,047).
  - Documented that observed hits of 9,151, 9,145, and 9,073 breach the BUCKET_2 ceiling by up to +104 points, mathematically disproving BUCKET_2.
- Updated Test 12 (Vengeance Juggernaut Bloodbath, Stat 221 on Sweeping Slash):
  - Formulated Option B (Additive in BUCKET_2 with Overwhelmed, 1.56600x, non-crit ceiling 10,808, crit ceiling 17,871).
  - Documented that observed hits of 10,892 non-crit and 18,102 crit breach BUCKET_2 ceilings by +84 and +231 points, mathematically disproving BUCKET_2.
- Updated Test 16 (Vigilance Guardian Burning Storm, Stat 250 on Cyclone Slash):
  - Formulated Option B (Additive in BUCKET_2 with Overwhelmed, 1.56600x, non-crit ceiling 10,808).
  - Documented that observed hits of 10,784 and 10,908 breach BUCKET_2 ceiling by +100 points, mathematically disproving BUCKET_2.
- Re-exported docs/modifier_bucketing_master_checklist.pdf and HTML documentation.
- All 50 regression tests passing 100% via pyclean.exe.

### 50. Modifier Bucketing Master Checklist Status Resolution (generate_master_bucketing_checklist.py, modifier_bucketing_master_checklist.md) - [DONE]
- Preserved the full detailed format and class ability profiles of docs/modifier_bucketing_master_checklist.md and 	ools/generate_master_bucketing_checklist.py.
- Standardized all 10 theoretical GOM enum constants (222, 372, 374, 465, 467, 393, 399, 454, 464, 466) to [-] Unused in Blueprints with explicit notes indicating 0 occurrences across audited player abilities and passives (bl.*, 	al.*).
- Replaced all remaining pending entries with verified mechanic designations (223 as Defensive Stun DR, 405/411 as Target Output Debuffs, 413 as Base Weapon Dice Multiplier).
- Replaced technical jargon ('orthogonal') with clear non-overlapping ability tag descriptions and simplified the practical takeaway for conditional cross-bucket exclusivity.
- Verified 100% test pass rate across all 50 regression tests via pyclean.exe.

### 49. Cross-Bucket Coexistence & Mutual Exclusivity Audit for Conditional Layers (Buckets 3-6) (modifier_bucketing_master_checklist.md, modifier_bucketing_log.md) - [DONE]
- Audited all live extracted ability and talent blueprints across all 24 SWTOR combat disciplines to investigate whether stat IDs in Buckets 3 through 6 ever coexist within the same specialization or can affect the same damage event:
  - `BUCKET_3` (Execute < 30% HP / `220`): exclusive to DPS specs.
  - `BUCKET_4` (Target Accuracy Reduced / `389`): exclusive to Tank specs (Darkness Assassin *Torment*, Kinetic Combat Shadow *Psychokinesis*).
  - `BUCKET_5` (Target Bleeding / `221`): Vengeance Juggernaut (*Bloodbath*), AP Powertech (*Blood Tracker*), Tactics Vanguard (*Triumph*), IO Mercenary (*Relentless Ordnance*), Assault Specialist Commando (*Relentless Assault*).
  - `BUCKET_6` (Target On Fire / `250`): exclusive to Vigilance Guardian (*Burning Storm*).
- Identified the sole specification containing multiple IDs from Buckets 3 to 6: Innovative Ordnance Mercenary (`abl.bounty_hunter.skill.innovative_ordnance.relentless_ordnance`) and its mirror Assault Specialist Commando (`abl.trooper.skill.assault_specialist.relentless_assault`), which contain both Stat `221` (Bleeding, +5%) and Stat `220` (Execute, +30%).
- Proved that these two modifiers are orthogonally scoped: Stat `221` applies strictly to direct flame/elemental hits (`tag.abl.bounty_hunter.flamethrower_ability` / `tag.abl.trooper.elemental_attack`), whereas Stat `220` applies strictly to periodic DoT ticks (`tag.abl.debuff.damage_over_time`). No single hit or tick in the game carries both tags.
- Because all four stats are attacker-side conditional modifiers (`STAT_cbt_damage_done_if_*`), another player or raid debuff cannot supply the missing modifier to an attacker's hit.
- Established that no individual damage event in live SWTOR combat ever encounters more than one of Buckets 3 through 6 simultaneously; thus, testing whether Buckets 3 through 6 are mutually multiplicative or additive against each other on the same hit is physically impossible in the live game. Each is verified strictly as an independent multiplicative layer against `BUCKET_1` (Additive Base Pool) and `BUCKET_2` (AoE Overwhelmed).
- Documented complete matrix and analysis in `docs/modifier_bucketing_master_checklist.md` (Section 1.1) and `docs/modifier_bucketing_log.md` (Section 4).

### 48. Parallel Numeric GOM Stat ID Dispatch Tables for Caster & Target Modifiers (combat_math.py, combat_math_unbucketed.py) - [DONE]
- Refactored damage modifier routing in `src/swtorsim/combat_math.py` and `src/swtorsim/combat_math_unbucketed.py` into two parallel, disjoint dispatch tables strictly ordered in ascending order by numeric GOM Stat ID:
  - `_CASTER_DAMAGE_DISPATCH` (Attacker `damage_done` / `damage_dealt` buffs in `handle_caster_buffs`): `78`, `79`, `220`, `221`, `222`, `250`, `389`, `393`, `395`, `397`, `399`, `405`, `406`, `407`, `408`, `409`, `410`, `411`, `412`, `449`, `450`, `451`, `454`, `462`, `464`, `466`.
  - `_TARGET_DAMAGE_DISPATCH` (Victim `damage_received` / `damage_taken` debuffs in `handle_target_debuffs`): `46`, `47`, `223`, `369`, `370`, `371`, `372`, `373`, `374`, `375`, `376`, `381`, `382`, `383`, `384`, `385`, `386`, `387`, `388`, `456`, `457`, `458`, `459`, `460`, `463`, `465`, `467`.
  - `_CRIT_CHANCE_DISPATCH`: `116` (Melee), `122` (Ranged), `133` (Force), `135` (Tech), followed by generic `"Critical Chance"`.
  - `_CRIT_DAMAGE_DISPATCH`: `117` (Melee), `123` (Ranged), `134` (Force), `136` (Tech), followed by generic `"Critical Damage"`.
- Eliminated `_TARGET_DEBUFF_BUCKETS` and the ~85-line `if / elif` chain in `handle_target_debuffs`, replacing them with symmetric table dispatch lookups (`_TARGET_DAMAGE_DISPATCH` and `_CRIT_CHANCE_DISPATCH`).
- All 34 integration and simulation tests passing 100% via `pyclean.exe`.

### 47. Empirical Multiplicative Bucketing & Strict Fail-Fast Validation in combat_math.py (combat_math.py, test_simulation_integration.py) - [DONE]
- Migrated `src/swtorsim/combat_math.py` to the authoritative 6-bucket architecture empirically verified across Tests 1 through 17:
  - Eliminated speculative buckets (`BUCKET_NORMAL`, `BUCKET_CHANNEL`, `BUCKET_DAMAGE_TYPE`, `BUCKET_TAG`).
  - Implemented proven layers: `BUCKET_1` (Additive Base Pool: Caster Done 79, Vulnerabilities 386/384/382/388/370/376, Type Dealt 395/397, Channel Dealt 407/409), `BUCKET_2` (AoE Vuln / 46), `BUCKET_3` (Execute / 220), `BUCKET_4` (Accuracy Reduced / 389), `BUCKET_5` (Bleeding / 221), `BUCKET_6` (On Fire / 250).
  - Implemented strict fail-fast error checking in `_add_to_bucket`: any modifier stat lacking an authoritative bucket raises an explicit `RuntimeError` (`[FATAL: UNPREDICTED DAMAGE MODIFIER]`) instead of silently passing or creating an unverified isolated bucket.
  - Added unit test `test_11_unpredicted_damage_modifier_raises_runtime_error` in `tests/test_simulation_integration.py`.
- Pruned redundant `load_class_buff_effects` in `src/swtorsim/class_buffs.py` and updated unit tests in `tests/test_class_buffs.py`.
- All 34 integration, rotation stall, lead time, and class buff tests passing 100% via `pyclean.exe`.

### 46. GOM Actor 1 Target Routing Repair in call_effect (abilities.py, test_simulation_integration.py) - [DONE]
- Repaired actor routing in `execute_single_action` for `call_effect` (`src/swtorsim/abilities.py`):
  - Fixed an issue where GOM actor enum `"actor_1"` / `"1"` was erroneously mapped to `"caster"`, causing 307 offensive debuffs and target-directed effect branches (such as *Enraged Slash*'s *Beat Down (Physical)* 5% melee vulnerability debuff, *Leg Shot*, *Cover Pulse*, and *Shatter Shot*) to override the branch's resolved enemy target and apply to the player instead.
  - Updated line 540 to restrict caster override strictly to authoritative caster identifiers (`"caster"`, `"self"`, `"2"`), properly preserving the target entity already resolved by `Branch.target_overrides` (`actual_target`).
- Added unit test `test_10_call_effect_actor_1_routes_to_target` in `tests/test_simulation_integration.py` validating that `to_actor="actor_1"` routes effects strictly to the target and not the caster.
- Verified in Carnage Marauder combat simulation that *Beat Down (Physical)* is applied exclusively to the target dummy and never to the player. All 27 regression tests passing.

### 45. Rotation Stall & Deadlock Telemetry with RNG Seed Tracking (events.py, metrics.py, engine.py, setup.py, tester.py, web_gui.py, test_rotation_stall.py) - [DONE]
- Implemented rotation stall detection in `PlayerReady.resolve` (`src/swtorsim/events.py`):
  - Differentiates early off-GCD lead-time polling (`sim.current_time < player.next_gcd`) from true rotation stalls (`sim.current_time >= player.next_gcd` with `acted is False`).
  - Automatically captures diagnostic context: step index, step class and target ability/priority-block label (`_get_step_diagnostic`), player resource state, and simulation RNG seed.
  - Automatically ends and records the stall duration once any rotational action resolves.
- Added comprehensive stall tracking to `Metrics` (`src/swtorsim/metrics.py`):
  - Added `log_rotation_stall_start`, `log_rotation_stall_end`, and `finalize_stalls` to record transient gaps as well as fight-ending permanent deadlocks.
  - Integrated ASCII status reports (`[WARN] ROTATION STALLS DETECTED`, `[FAIL] ROTATION PERMANENT DEADLOCK`) in `print_metrics`.
- Propagated authoritative `seed` across `Simulation` (`src/swtorsim/engine.py`), `prepare_simulation` (`src/swtorsim/setup.py`), `Tester` (`src/swtorsim/tester.py`), and `src/swtorsim/web_gui.py`.
- Integrated Monte Carlo batch reporting in `Tester._aggregate_results` and `produce_monte_carlo_report`, reporting stalled run percentages, average stalled time per run, and deterministic seeds of any deadlocked runs for immediate reproduction.
- Added 3 unit tests in `tests/test_rotation_stall.py` covering smooth runs, transient gaps, and permanent deadlocks. All 26 engine regression tests passing.

### 44. Integration of ability_cooldown_above Condition & Rotation Builder Tooling (requirements.py, rotation_builder.py, rotation_builder_ui.html, dist/rotation_builder.html, user_guide.md) - [DONE]
- Fixed docstring on `check_ability_cooldown_above` in `src/swtorsim/requirements.py` to correctly indicate strictly above.
- Integrated `ability_cooldown_above` into `data/rotation_builder.py` (`CONDITION_METADATA` and `KNOWN_RULE_KEYS`).
- Added full UI support for `ability_cooldown_above` in `tools/rotation_builder_ui.html` and rebuilt `dist/rotation_builder.html` and `swtorsim_assets.zip` via `tools/build_web_release.py`.
- Added documentation in `docs/user_guide.md` and added unit test assertions in `tests/test_simulation_integration.py`.

### 43. Dynamic Combat Simulator Navigation Link in Rotation Builder UI (tools/rotation_builder_ui.html, dist/rotation_builder.html, src/swtorsim/web_gui.py) - [DONE]
- Replaced the hardcoded `http://127.0.0.1:8000/` return link on the Rotation Builder's "Combat Simulator" navigation button with dynamic port resolution.
- Updated `SimulatorRequestHandler` in `src/swtorsim/web_gui.py` to pass the active Combat Simulator port as `?sim_port=<port>` when launching the Rotation Builder.
- Updated `tools/rotation_builder_ui.html` to capture `sim_port` (persisted in `localStorage`), auto-detect local server ports (`8765..8785`), and open the actual active Combat Simulator instance (defaulting to `8787`), while preserving clean relative `index.html` navigation in static WebAssembly (`dist/`) builds.
- Rebuilt `dist/rotation_builder.html` via `tools/build_web_release.py`.


### 42. Consolidation of Unified Simulation Runner into main.py (main.py, run_sim.py, web_gui.py, README.md, docs/user_guide.md) - [DONE]
- Consolidated all simulator execution workflows into `main.py` as the authoritative root entry point:
  - Web GUI mode: `python main.py --web` (opens default port 8787).
  - Interactive selection menu: `python main.py` (lists saved configs, HP presets, and mode selection with option `[0]` opening the Web GUI).
  - Fast CLI execution: `python main.py <config> --hp <hp> --mode <mode> --iterations <n>`.
  - Step-by-step loadout builder wizard: `python main.py --wizard` (or `--interactive`).
- Replaced redundant implementation in `run_sim.py` with a lightweight, backward-compatible alias directing calls to `main.py`.
- Synchronized documentation in `README.md` and `docs/user_guide.md`.




### 41. Mutually Exclusive Branch Resolution & Conditional Evaluation in Passive Effect Hydration (effects.py, setup.py) - [DONE]
- Unified branch modifier extraction across `ActiveEffect.from_effect_node` and `ActiveEffect.from_effect` via `_resolve_branch_modifiers` in `src/swtorsim/effects.py`, evaluating both `branch.conditions` (`validate_all`) and `run_if_none_ran` fallback chains against `executed_branches` and current stack context (`stack_multiplier`, `current_stacks`, `stacks`, `charges`).

- Separated passive blueprint registration (`player.passive_db` and `stat_changes`) from `entry_effect_ids` execution in `prepare_simulation` (`src/swtorsim/setup.py`), ensuring passive condition checks are independent of dictionary iteration order.

- Added `test_09_high_energy_gas_cylinder_conditional_branch_hydration` in `tests/test_simulation_integration.py`, verifying that `High Energy Gas Cylinder` loads a single `+7%` (`0.07`) Energy Dealt Scale modifier when the player has `Blood Tracker` and a single `+5%` (`0.05`) modifier when `Blood Tracker` is absent.



### 40. Empirical Modifier Bucketing: Test 12 Verification for Caster Type Dealt Scale (`395` / `397`) - [DONE]

- Empirically proved on Advanced Prototype Powertech using `Magnetic Blast` that Caster Type Dealt Scale modifiers (`stat_cbt_damage_dealt_scale_type_energy_modifier_percentage` / GOM `395` and `stat_cbt_damage_dealt_scale_type_kinetic_modifier_percentage` / GOM `397`, granted by *High Energy Gas Cylinder* `+7%`) pool **additively into `BUCKET_1`** alongside general damage done (`79`) and vulnerabilities (`386`, `388`).

- Confirmed against live in-game StarParse data with all module debuffs (Sundered $-20\%$ armor, Susceptible $+5\%$ Tech vuln) and Shock Trooper (`+10%`): observed non-crits `14,921 – 15,271` and crits `*26,895 – *27,538` matched Option A (`14,882 – 15,596` non-crit and `26,789 – 28,073` crit), strictly disproving Option B whose absolute mathematical floor is `15,079` non-crit / `27,144` crit.

- Routed `395` and `397` to `BUCKET_1` in `src/swtorsim/combat_math_unbucketed.py`, logged empirical verification in `docs/modifier_bucketing_log.md`, and marked verified in `docs/modifier_bucketing_master_checklist.md`.



### 39. Universal Off-GCD Early Weave & Web Rotation Builder Integration (`rotation.py`, `entities.py`, `abilities.py`, `events.py`, `rotation_builder.py`, `tools/rotation_builder_ui.html`) - [DONE]

- Generalized off-GCD pre-cast timing across all rotational step types (`FixedAbilityStep`, `OptionalAbilityStep`, and `PriorityBlockStep`), decoupling early weave detection from step optionality. Any upcoming off-GCD ability (`triggers_gcd == False`) is automatically evaluated early during the preceding GCD window (defaulting to 0.25s lead time unless customized or disabled with 0.0s).

- Added `DEFAULT_OFF_GCD_LEAD_TIME: float = 0.25` in `src/swtorsim/rotation.py`. Updated `Rotation.get_next_lead_time` to inspect `player.ability_db` across fixed ability steps, optional steps, and priority block pools.

- Enhanced `FixedAbilityStep.evaluate` and `PriorityBlockStep.evaluate` with early-window safety guards so on-GCD abilities are never cast before GCD while off-GCD abilities can weave early.

- Updated `tools/rotation_builder_ui.html` and compiled release `dist/rotation_builder.html` via `tools/build_web_release.py`:

  - Added visual `Off-GCD (Early Weave)` badges on Fixed and Optional step headers when off-GCD abilities are selected.

  - Added inline `Lead: [ 0.25 ] s` numeric controls to configure or disable lead time per step.

  - Added `Off-GCD (Early Weave)` badges to priority block pool rows.

  - Updated rotation linter to clarify that off-GCD fixed steps pre-cast early and only block if remaining on cooldown.

- Expanded `tests/test_optional_lead_time.py` with 5 targeted tests covering default lead time, explicit zero-lead time, fixed steps, optional steps, and on-GCD safety invariants.





### 38. DotTick Expiration on_pre_remove Lifecycle Execution (src/swtorsim/events.py) - [DONE]

- Fixed DotTick.resolve in src/swtorsim/events.py omitting lueprint.execute_triggered_branches('on_pre_remove', ...) when a ticking effect reaches expiration (	icks_remaining <= 0).

- This caused sub-effects with tick intervals (such as Ferocity_2 with 0.3s duration and 0.3s tick interval) to expire silently without firing their on_pre_remove action (modify_stack_charge -1 on 	ag.abl.sith_warrior.ferocity). As a result, Massacre, Gore, Smash, and Sweeping Slash were failing to decrement Ferocity stacks, allowing subsequent attacks during the 10-second buff window to retain 100% armor penetration and inflating damage output by ~2,100 DPS.

- DotTick.resolve now executes on_pre_remove branches before cleanup, matching EffectExpire.resolve and ensuring accurate dual-wield multi-hit stack consumption.







### 1. Upgrade Condition Validation (`src/swtorsim/requirements.py`) - [DONE]

- Implemented dual-format condition dispatcher, AST logic evaluator (`evaluate_logic`), and extracted condition handlers (`has_ability`, `has_effect`, `if_toughness`, `if_health`, `has_specified_resource_amount`, etc.).



### 2. Standardize `ResourcePool` Interface (`src/swtorsim/resources.py`) - [DONE]

- Standardized on `current_value` in `test_ability_execution.py`.



### 2b. Unify `effects.py` & `effects_temp.py` and Upgrade `Entity.apply_effect` - [DONE]

- Merged `@dataclass ActiveEffect` into `effects.py`, added `ActiveEffect.from_effect()`, deleted `effects_temp.py`, and updated `Entity.apply_effect`.



### 3. Populate or Derive `is_attack` on Ability Branches (`src/swtorsim/abilities.py`) - [DONE]

- Derived `is_attack` in `Branch.from_dict` whenever a branch contains an action with `action_type == "damage"`.



### 3b. Action Type Handling in `execute_single_action` (`src/swtorsim/abilities.py`) - [DONE]

- Added `NOOP_ACTION_TYPES` for non-DPS/physics/movement/CC/visual actions and wired extracted combat action types (`energy_recovery`, `regen_force`, `regen_energy`, `restore_action_points`, `spend_energy`, `spend_force`, `modify_cooldown`, `modify_recharge_time`, `modify_ability_stack_charge`, `remove_effect`, `dispel`, `execute_ability`).



### 4. Terminal / Logging Safety (`src/swtorsim/config_load.py`) - [DONE]

- Replaced Unicode emojis (`✅`, `⚠️`) in `config_load.py` with ASCII indicators (`[OK]`, `[WARN]`) so tests and CLI runs work on default Windows console code pages without `PYTHONUTF8=1`.



### 5. Persistent Effect Lifecycle: `on_apply` Branches & Periodic `on_tick` Scheduling (`abilities.py`, `entities.py`, `events.py`, `effects.py`) - [DONE]

- Verified that `Eradicate` (1 direct + 6 ticks), `Creeping Terror` (direct + periodic ticks), and `Discharge` (direct + periodic ticks) all tick and expire properly.



### 6. Passives, Procs, and `TriggerManager` Integration (`setup.py`, `triggers.py`, `events.py`, `requirements.py`, `entities.py`, `abilities.py`) - [DONE]

- Initialized `sim.triggers = TriggerManager()` in `Simulation.__init__`, subscribed applied effects' non-lifecycle branches in `Entity.apply_effect`, and unsubscribed expired/removed effects in `Entity.cleanup_expired_effects`.

- Activated passive blueprints (`entry_effect_ids` and `stat_changes`) in `prepare_simulation` (`setup.py`), populating `player.passive_db` and applying talent cost/stat modifiers (`Fanaticism`, `Claws of Decay`, etc.) in `Player.calculate_resource_cost`.

- Dispatched `on_damage_dealt` / `on_damage_taken` in `DamageHit.resolve` (passing `attack_type`, `spell_type: 1` for weapon attacks and `3` for spell/Force attacks), `on_ability_post_activate` in `Ability.cast`, and `on_stack_charge_decreased` in `handle_modify_stack_charge`.

- Enforced `spell_type` filtering in `TriggerManager.dispatch` so triggers specifying weapon attacks (`spell_type: 1`, such as `Thrashing Terror`) do not trigger off Force attacks or periodic DoT ticks.

- Updated `check_proc_cooldown_above` (`requirements.py`) to return `False` when the proc buff is currently active (`caster.has_effect(name)`) and otherwise check the remaining ICD duration on the proc's `"lockout"` effect in `caster.effects` (while `Entity.has_effect` excludes `is_passive` and `"lockout"` effects).

- Updated `BasicMaliPS.json` to reference `"assassinate+"`.



### 7. Ability & Effect Targeting Hierarchy (`src/swtorsim/abilities.py`) - [DONE]

- Implemented `_resolve_target_overrides` and separated the player's combat target (`caster.current_target`) from the active ability/effect/branch target (`ability_target` / `effect_target` / `actual_target`).

- Active abilities with `"tag.abl.utility.aggressive_action"` or `"tag.abl.utility.is_basic_attack"` default to the enemy target, while untagged active abilities (`Recklessness`, `Force Speed`, `Deflection`, `Force Shroud`, etc.) default to `caster`.

- Handled `"aoe_sphere"`, `"aoe_cone"`, `"enemies_list"`, and `"primary_target"` overrides in `_resolve_target_overrides` so abilities like `Death Field` (whose Effect #1 sets `target_overrides: [{"type": "caster"}]` before Branch 3 overrides back to `aoe_sphere`) hit the enemy target properly.



### 8. Effect-Level Condition Validation & `effParam_Slots` Weapon Hand Resolution (`abilities.py`, `requirements.py`, `src/extractor/abilities.py`) - [DONE]

- Added `self.conditions` validation at the start of `Effect.execute` in `src/swtorsim/abilities.py` and wired `"has_melee_weapon"`, `"is_dual_wielding"`, and `"is_not_dual_wielding"` in `src/swtorsim/requirements.py`.

- Updated `_decode_action` (`effAction_WeaponDamage`) in `src/extractor/abilities.py` to derive `"hand"` from GOM `effIntListParams["effParam_Slots"]` (`"2"`/`"5"` -> `"main"`, `"3"`/`"4"` -> `"off"`) and re-parsed the 5 affected ability files (`saber_strike_optimize` for Inquisitor & Consular, `agent/leg_shot`, `agent/series_of_shots`, `agent/takedown`).

- Added a guard in `handle_damage_action` (`src/swtorsim/abilities.py`) so true off-hand hits (`hand == "off"`) are skipped when `Off_hand_max <= 0`.



### 9. Modern Modifier Pipeline Integration & Combat Math Scaling (`combat_math.py`, `entities.py`, `modifiers.py`, `events.py`, `effects.py`) - [DONE]

- **Base Character Stat Recalculation**: Updated `Player.recalculate_stats` in `entities.py` to process active `ActiveEffect` instances and untargeted `Modifier` records (`STAT_att_mastery`, `STAT_rtg_attack_power`, `STAT_cbt_force_damage_bonus`, `STAT_cbt_melee_damage_bonus`, `STAT_rtg_crit`, `STAT_rtg_alacrity`, `STAT_rtg_accuracy`). Buffs like `Mark of Power` (+5% Mastery), `Force Training` (+3% bonus damage), and relic procs (`Mastery Surge` +4220, `Power Surge` +4220) now properly modify live combat ratings.

- **Context & Tag Propagation**: Updated `handle_damage_action` and `DamageHit` (`abilities.py`, `events.py`) to preserve `ability_fqn` and `combined_tags` (ability tags, effect tags like `tag.abl.sith_inquisitor.periodic_damage`, and action tags), passing them into `calculate_hit` and `handle_modifiers`.

- **Target Filtering & Stem Matching**: Upgraded `Modifier.applies_to` (`modifiers.py`) to support suffix stems (`_plus`, e.g. `assassinate` &rarr; `assassinate_plus`) and set collections.

- **Hit Modifier Routing & Stat Channels**: Modernized `handle_caster_buffs`, `handle_target_debuffs`, and `handle_mitigation` in `combat_math.py` to evaluate `Modifier` objects from active effects:

  - Additive damage percentage bucket (`STAT_cbt_damage_done_modifier_percentage`, `79`, `386`, etc.) for talents like `Force Dread` (+15% DoT damage), `Crackling Charge` (+30% Discharge damage), `Dreadful Nightmares` (+20% Eradicate), `Fulguration` (+10% Creeping Terror), `Pervasive Death` (+15% Death Field), `Thrashing Blades` (+5%), and `Greased Lightning` (+1–5% tactical stacks).

  - Low-health execute bucket (`STAT_cbt_damage_done_if_target_health_low_modifier_percentage`, `220`) for `Inevitable Demise` (+25% execute damage) and `Languishing Lashes` (+20% execute damage).

  - Channel-specific critical chance routing: separated Melee (`STAT_cbt_melee_critical_chance`, `116`) from Force (`STAT_cbt_force_critical_chance`, `133`), correctly scaling `Coordination` (+5% crit), `Recklessness` (+60% direct Force crit), and `Languishing Lashes` (+20% DoT crit).

  - Channel-specific critical damage routing (`117` vs `134`, `Claws of Decay` +12% crit damage).

  - Stacking scales fix in `ActiveEffect.from_effect` (`effects.py`) to respect `scales_with_stack_charge`.

- **Results**: Overall DPS increased from **15,465.6** to **24,068.4** (with execute DPS reaching **32,039** and dummy TTK dropping from 646.8s to 415.8s). All 16 unit and integration tests passing.



### 10. Dynamic Force Cooldown Reduction & Set Bonus Scaling (`entities.py`, `abilities.py`) - [DONE]

- Updated `Entity.calculate_cooldown` to query `self.effects` for cooldown stat modifiers (`STAT_abl_time_cooldown`, stat `64`) matching ability FQNs/tags.

- Passed `ability=self` to `calculate_cooldown` during `schedule_recharge` and `apply_cooldown_locks` in `abilities.py`.

- Verified that Dynamic Force set bonus properly reduces `Recklessness` cooldown by 15s (from base 90.0s to 75.0s, scaled by alacrity down to 69.8s).

- Verified `Reckless Hatred` charges restore on all critical DoT ticks and `Escalating Terror` (+25% DoT Force Crit Chance) applies via `Assassinate+`.



### 11. Discipline Branch Isolation & Critical Strike Routing Normalization (`combat_math.py`, `effects.py`, `entities.py`) - [DONE]

- **Discipline-Specific Effect Branching**: Updated `ActiveEffect.from_effect` in `effects.py` and `entities.py` to evaluate and filter `branch.conditions` via `validate_all`. Excluded Deception-only Branch 6 from `Recklessness:1` (+60% Force crit for Assassinate), ensuring only Hatred-valid branches apply.

- **Strict Channel Filtering**: Eliminated broad substring checks (`any("force" in str(t).lower())`) in `combat_math.py`, enforcing strict numeric `attack_type` matching (`1 = Melee`, `2 = Ranged`, `3 = Force`, `4 = Tech`). Prevented hybrid attacks (`Leeching Strike`) from double-dipping into Force crit bonuses and receiving duplicate `Coordination` (+10% &rarr; +5%).

- **Verification**: Normalized melee crit rates across Monte Carlo simulations (`Assassinate+` 43.9%, `Leeching Strike` 39.9%), while preserving intended high DoT crit rates (`Creeping Terror` 92.5%, `Discharge` 92.3%, `Eradicate` 90.3%, `Thrashing Terror` 86.8%).

- **Thrashing Terror Mechanics**: Verified that `Leeching Strike` (non-basic melee weapon attack, `weapon_mode: 2`) procs `Thrashing Terror` at a 60% rate whenever `Creeping Terror` is present on the target (boosted by `Deathmark`).



### 12. Fix Trigger Suppression on Passive-Originated Damage Hits (`events.py`) - [DONE]

- Removed `not self.from_proc` trigger gate in `DamageHit.resolve` (`src/swtorsim/events.py`), which previously prevented all abilities with `"type": "passive"` from dispatching `on_damage_dealt` events.

- Enabled `Thrashing Terror` periodic Force damage critical ticks to properly proc `Reckless Hatred` (-2s cooldown per crit on `Recklessness`), consistent with SWTOR game rules.

- Verified that attack type, tag filters, and built-in ICDs naturally prevent proc loops (all 17 unit/integration tests pass with 0 errors).

- Benchmarked 50-fight Monte Carlo with Berserker's Package: average DPS surged from **45,785.8** to **50,823.0 DPS** (+11.0%), execute DPS reached **63,734.5 DPS**, and `Death Field` crit rate reached **98.3%** due to consistent Recklessness uptime.



### 13. Configurable Ability Stem Matching Toggle (`settings.py`, `run_config.py`, `modifiers.py`, `entities.py`, `abilities.py`, `triggers.py`) - [DONE]

- Implemented global/run-config feature toggle `enable_stem_matching` (default: `False`), allowing users to choose whether base ability modifiers (e.g. `assassinate`) automatically stem-match discipline variants (`assassinate_plus`).

- When `enable_stem_matching: false`, `Claws of Decay` only applies to base `assassinate` and does not bleed over to `assassinate+`.

- Benchmarked 50-fight Monte Carlo with stem matching disabled:

  - Average DPS: **49,842.3 DPS** (vs 50,823.0 DPS with stem matching enabled).

  - Execute Phase DPS: **62,175.6 DPS**.



---



## Remaining Next Steps & Codebase Audit Items



### 14. Preserve `is_percent` on `Modifier` & Remove `abs(val) <= 1.0` Heuristics (`modifiers.py`, `entities.py`, `effects.py`) - [DONE]

- Added `is_percent: bool = False` to `Modifier` dataclass and populated it across all factory methods in `src/swtorsim/modifiers.py`.

- Updated `Entity.calculate_cooldown`, `Entity.calculate_resource_cost`, and `Entity.recalculate_stats` in `src/swtorsim/entities.py` to check `mod.is_percent` directly.

- Eliminated the bug where flat 1.0s cooldown reductions and flat 1 Force cost reductions were treated as -100% reductions.

- Fixed GOM `stat_mod_type: 2` (Percentage) detection in `from_modify_meta_stat` and `from_conditional_stat_mod`, ensuring procs like `Raze` (-100% Force cost on Eradicate) correctly zero the ability cost rather than applying -1 flat Force, which previously starved rotation Force and tanked DPS.

- Added specific test coverage in `tests/test_modifier_percentages.py`. All 23 tests pass with 0 errors.



### 15. Respect Action `damage_type` on Melee and Ranged Attacks (`combat_math.py`) - [DONE]

- Fixed `combat_math.calculate_hit` to inspect `action_data.get("damage_type")` rather than forcefully overriding all melee/ranged attacks to Kinetic (`1`).

- Fallback safely assigns Energy (`2`) for lightsaber and blaster weapon attacks when omitted by blueprints, preserving armor mitigation while enabling type-specific debuff scaling.

- Updated `events.py`, `metrics.py`, and `tester.py` to record and report Attack Type (Melee, Force, etc.) and Damage Type (Energy, Kinetic, Internal) in both single-run and macro Monte Carlo tables.

- All 22 tests pass with zero errors.



### 16. Implement Ranged and Tech Combat Channels (`combat_math.py`, `entities.py`) - [DONE]

- Added `Tech Power`, `R_Bonus_Damage`, and `T_Bonus_Damage` to `Player.base_stats` in `src/swtorsim/entities.py`.

- Updated `Entity.recalculate_stats` to parse `STAT_cbt_ranged_damage_bonus` and `STAT_cbt_tech_damage_bonus`, and compute all 4 bonus damage pools (`M_Bonus_Damage`, `R_Bonus_Damage`, `F_Bonus_Damage`, `T_Bonus_Damage`).

- Updated `combat_math.calculate_base_damage` to route each attack channel (`1` Melee, `2` Ranged, `3` Force, `4` Tech) to its corresponding bonus damage pool with graceful fallbacks.

- Updated `combat_math.handle_caster_buffs` to support `stat_cbt_damage_dealt_scale_channel_ranged_modifier_percentage` and `..._tech_...`.

- Added dedicated test suite `tests/test_combat_channels.py`. All 23 test suites pass with zero errors.



### 17. Remove Ghost `target.dots` and Legacy DoT Checks (`entities.py`, `requirements.py`, `events.py`) - [DONE]

- Removed dead `self.dots = {}`, `has_dot`, and `count_active_dots` from `Dummy` in `src/swtorsim/entities.py`.

- Removed legacy unused condition helpers (`check_exact_dot_amount`, `check_has_any_dot`, `has_specific_dot`, `check_dot_absent`) and their entries in `CONDITION_REGISTRY` from `src/swtorsim/requirements.py`.

- Modern SWTOR mechanics now rely exclusively on the canonical GOM tag checking system (`entity_has_effect` with tags).

- Removed dead legacy `del self.target.dots[dot_name]` in `src/swtorsim/events.py`.

- All 23 test suites pass with zero errors.



### 18. Fix Off-hand Base Damage Scaling Formula (`combat_math.py:404-414`) - [DONE]

- Unified off-hand and main-hand formula in `calculate_base_damage`: off-hand sets `weapon_min/max = Off_hand_min/max * 0.3` and runs through the complete ability scaling equation `((amp + 1) * weapon_min/max) + (coeff * damage_bonus) + (shp_min/max * standard_health)`.

- Fully faithful to SWTOR engine mechanics, mathematically consistent with all extracted ability blueprints (where off-hand `coeff` and `shp` are 0.0), and supports off-hand scaling coefficients.

- All 23 test suites pass with zero errors.



### 19. Clean Dead Code in `setup.py` (`setup.py:10-28`) - [DONE]

- Removed dead uncalled `pre_sim_effects` function which contained legacy prototype code mutating ability cooldowns and charges.

- Modern SwtorSim handles dynamic cooldown reductions via `Entity.calculate_cooldown` and charges via blueprints.

- All 23 test suites pass with zero errors.



### 20. Remove Legacy `consume_charges` in `combat_math.py` (`combat_math.py:301-328`) - [DONE]

- Removed uncalled legacy prototype function `consume_charges` and its reference in `handle_modifiers`.

- Stack charges and consumable charges are now handled canonically by GOM triggers (`on_stack_charge_decreased`, `handle_modify_stack_charge`) and `TriggerManager`.

- All 23 test suites pass with zero errors.



### 21. Establish Canonical `spell_type`, `attack_type`, & GOM `effParam_Slots` Routing (`abilities.py`, `extractor/abilities.py`, `events.py`, `triggers.py`, `combat_math.py`) - [DONE]

- Implemented automatic classification in `src/extractor/abilities.py` and `handle_damage_action`:

  - GOM Equipment Slots for weapon attacks:

    - `Slot 5` (Melee Mainhand) & `Slot 3` (Melee Offhand) &rarr; `attack_type = 1` (Melee), `spell_type = 1` (Weapon).

    - `Slot 2` (Ranged Mainhand) & `Slot 4` (Ranged Offhand) &rarr; `attack_type = 2` (Ranged), `spell_type = 1` (Weapon).

  - Tech abilities &rarr; `attack_type = 4` (Tech), `spell_type = 2` (Tech).

  - Force powers &rarr; `attack_type = 3` (Force), `spell_type = 3` (Force).

- Preserved `slots` on decoded action blueprints.

- Updated `events.py` `DamageHit.resolve` to dispatch explicit `spell_type` from action data with canonical fallback.

- Updated `triggers.py` to respect GOM wildcard convention (`spell_type: 1` matches all attacks unless restricted, while `spell_type: 2` is Tech-only and `spell_type: 3` is Force-only; weapon attacks filtered by `weapon_mode: 2`).

- Updated `combat_math.calculate_base_damage` to support graceful bonus damage channel fallbacks.

- Added comprehensive unit tests in `tests/test_combat_channels.py`. All 23 test suites pass with zero errors.



### 22. Unify Target Vulnerabilities into Additive Damage Pool with Multiplicative Execute Phase (`combat_math.py`, `tester.py`) - [DONE]

- Folded all target vulnerabilities (channel vulnerabilities: Force/Tech/Melee/Ranged/Weapon; damage type vulnerabilities: Internal/Elemental/Kinetic/Energy; tag vulnerabilities: AoE/DoT; and general damage received modifier percentage `STAT_cbt_damage_received_modifier_percentage`) directly into `buckets["normal_percentage"]` in `handle_target_debuffs`.

- Preserved `sub_30` (execute phase, $<30\%$ HP damage modifier) in `buckets["sub_30"]` as a multiplicative factor multiplying the entire additive damage pool:

  $$\text{total\_multiplier} = \bigl(1.0 + (\text{DamageDone\%} + \text{Vulnerabilities\%})\bigr) \times \bigl(1.0 + \text{sub\_30}\bigr)$$

- Eliminated redundant `taken = damage_taken_multiplier(...)` call and `* taken` in `calculate_hit`.

- Fixed `±` Unicode encoding crash in Windows consoles within `tester.py:189, 236`.

- Added unit tests in `tests/test_vulnerability_buckets.py` verifying additive vulnerability stacking and multiplicative execute scaling. All 24 test suites pass with zero errors.

- Verified 50-fight Monte Carlo benchmark: **48,374.2 DPS** average, **58,036.9 DPS** in Execute phase.



### 23. Complete Deprecation & Removal of Legacy `EFFECTS` Dictionary and Fallbacks (`combat_math.py`, `entities.py`) - [DONE]

- Completely deleted the hardcoded legacy `EFFECTS` dictionary (lines 5-29) and `alter_modifier` function from `src/swtorsim/combat_math.py`.

- Removed legacy fallback branches (`if effect_id in EFFECTS:`) from `handle_caster_buffs` and `handle_target_debuffs` in `src/swtorsim/combat_math.py`.

- Removed dead `_get_stat_name` in `src/swtorsim/entities.py`.

- Cleaned up legacy `EFFECTS` checks in `consider_recalculation`, `cleanup_expired_effects`, `Player.recalculate_stats`, `calculate_ability_cost`, and `Dummy.recalculate_stats` in `src/swtorsim/entities.py`.

- Modernized all effect handling to rely 100% on GOM-extracted `ActiveEffect` and `Modifier` structures.

- All 24 test suites pass with zero errors.



### 24. Channeled Ability Lifecycle, Periodic Ticks, and Clipping Pipeline (`abilities.py`, `effects.py`, `events.py`, `engine.py`) - [DONE]

- Integrated channel activation detection in `Ability.cast` and `_start_channel`: automatically parses blueprint `"activation": {"type": "channel", "duration": D}`.

- Scaled channel duration and periodic tick intervals by player Alacrity (`scale_time_modifier`).

- Implemented `ActiveChannel` state tracking and modern `ChannelTickEvent` periodic tick execution (evaluating `on_tick` branches across ability effects while supporting legacy action list fallbacks).

- Wired channel clipping / interruption: higher-priority casts cleanly interrupt `active_channel`, safely aborting queued future ticks via identity validation without ghost damage or resource leakage.

- Fixed future event drop bug in `Simulation.run_timed` (`engine.py`) when stepping through time increments.



### 25. Protected Channels & Universal Cast Interruption Rule (`abilities.py`, `tests/test_channels.py`) - [DONE]

- Enforced strict protection by default in `Ability.can_cast`: both GCD and off-GCD abilities (e.g. offensive/defensive cooldowns) return `False` while an active channel or cast is in progress, preventing priority rotations from accidentally self-sabotaging and clipping channels prematurely.

- Added explicit clipping support (`allow_clip: bool = True`) to `can_cast` and `cast`: when clipping is explicitly permitted or forced, activating an ability immediately cancels `active_channel` / `active_cast` and drops remaining ticks.

- Updated `tests/test_channels.py` to verify that both GCD and off-GCD abilities are blocked during channels by default, and that forced/clipping off-GCD casts immediately interrupt the channel and stop future periodic ticks.

- All 25 test suites passing with zero errors.



### 26. Stack & Target Conditions Engine (`requirements.py`, `abilities.py`, `events.py`, `tests/test_stack_conditions.py`) - [DONE]

- Added `get_entity_effect_stacks` in `src/swtorsim/requirements.py` to inspect live stack/charge counts across `entity.effects` and active DoTs matching tags or FQNs.

- Implemented `has_effect_at_stack_charge_count` in `evaluate_single_extracted_condition`: evaluates operator comparisons (`gte`, `gt`, `eq`, `lte`, `lt`) against an external buff or debuff on the specified actor.

- Implemented `if_stack_charge` in `evaluate_single_extracted_condition`: evaluates exact-tier stack matching against current effect executing branches (propagated via `stack_multiplier` and `current_stacks` in `execute_triggered_branches` across `abilities.py` and `events.py`).

- Implemented `is_target_caster` in `evaluate_single_extracted_condition`: distinguishes self-casts (`target is caster`) from hostile enemy casts.

- Implemented `is_casting` in `evaluate_single_extracted_condition`: checks active channels, active cast bars, and optional `ability_spec` matching.

- Added dedicated unit test suite in `tests/test_stack_conditions.py` using actual parsed game blueprints (*Force Barrier*, *Supercharge*, *Shoulder Cannon AP*, *Ballistic Shield*, *Take Cover*, and *Infiltrate*).

- All 26 unit test suites pass with zero errors.



### 27. Transparent CPython 3.13 Windows Runner & Stderr Warning Elimination (`tools/pyclean.cs`, `tools/pyclean.exe`) - [DONE]

- Diagnosed Windows AppContainer/sandbox restriction denying `GetFinalPathNameByHandleW(VOLUME_NAME_DOS)` during Python 3.13 C runtime startup.

- Implemented and compiled `SwtorSim/tools/pyclean.exe` (.NET 4.0 transparent wrapper), filtering the benign startup warning while preserving stdout, all real tracebacks/exceptions, and exit codes, and enforcing UTF-8 CLI IO encoding (`PYTHONIOENCODING=utf-8`, `PYTHONUTF8=1`).

- Eliminates log noise, PowerShell error stream pollution, and delays across unit tests and Monte Carlo parallel worker executions.



### 28. Discipline Critical Damage Routing & Global Stat ID Audit (`combat_math.py`, `entities.py`, `modifiers.py`, `tools/catalog_game_data.py`, `tests/test_discipline_critical_damage.py`) - [DONE]

- Normalized attack types (`is_melee`, `is_ranged`, `is_force`, `is_tech`) across `handle_caster_buffs` and `handle_target_debuffs` to support both integer channel IDs (`1, 2, 3, 4`) and string representations (`"melee"`, `"force"`, etc.).

- Cross-referenced all numeric IDs across the engine with the authoritative `Stat_IDs.xlsx` file and corrected all discrepancies:

  - Added Ranged Critical Damage (`123`) and Tech Critical Damage (`136`) aliases alongside Melee (`117`) and Force (`134`).

  - Corrected Ranged Critical Chance ID from `118` to `122` (118 is Melee Glance Chance).

  - Corrected Bonus Damage IDs in `entities.py` and `combat_math.py`: Melee (`26`), Ranged (`25`), Force (`129`), Tech (`130`).

  - Added Energy cost ID `69` alongside Force cost `68` in `entities.py` and `modifiers.py`.

  - Replaced redundant substring fallback checks in channel vulnerability processing (`handle_target_debuffs`) with clean, direct stat matching.

- Added dedicated unit test suite `tests/test_discipline_critical_damage.py` testing real blueprints (*Vehemence*, *Sever*, *Deadly Cannon*) and exact critical damage formula evaluation.

- Updated `tools/catalog_game_data.py` to recognize all 4 critical damage stats (`STAT_cbt_melee_critical_damage`, `STAT_cbt_ranged_critical_damage`, `STAT_cbt_force_critical_damage`, `STAT_cbt_tech_critical_damage`), regenerating `data/catalog_summary.md` with all 182 occurrences marked **Implemented**.

- Full test suite: all 44 unit tests passing with zero errors.



### 29. Target-State & Rotational Damage Modifiers (`combat_math.py`, `tools/catalog_game_data.py`, `tests/test_target_state_modifiers.py`) - [DONE]

- Implemented `_entity_has_tag(entity, tag_substr)` helper in `src/swtorsim/combat_math.py` to inspect active unexpired effects for status tags (`bleed`, `burn`/`fire`, `stun`/`incapacitate`, `accuracy_reduced`).

- Wired target-state conditional damage modifiers into `handle_caster_buffs`:

  - `STAT_cbt_damage_done_if_target_bleeding_modifier_percentage` (`221`): scales damage when target is bleeding (*Blood Tracker*, *Bloodbath*, *Triumph*).

  - `STAT_cbt_damage_done_if_target_on_fire_modifier_percentage` (`250`): scales damage when target is burning (*Burning Storm*).

  - `STAT_cbt_damage_done_if_target_accuracy_reduced_modifier_percentage` (`389`): scales damage when target accuracy is debuffed (*Torment*, *Psychokinesis*).

  - `STAT_cbt_dual_wield_damage_done_modifier_percentage` (`127`): scales damage when caster is dual-wielding (`Off_hand_max > 0`) (*Dual Wield Mastery*).

  - `STAT_cbt_damage_done_modifier_fixed`: adds flat damage bonuses to `modifiers['flat_damage']`.

- Wired target damage received conditional modifier in `handle_target_debuffs`:

  - `STAT_cbt_damage_received_if_target_stunned_modifier_percentage` (`223`): scales damage received while target is stunned (*Formless Phantom*, *Hitman*, *Intangible Spirit*).

- Added dedicated test suite `tests/test_target_state_modifiers.py` (6 unit tests, all passing).

- Updated `tools/catalog_game_data.py` and regenerated `data/catalog_summary.md`: all 18 occurrences marked **Implemented**.

- Full test suite: 50 unit tests passing with zero errors.

### 30. Objective Classification of Modifiers & Talent Enum Extraction (`src/extractor/talents.py`, `src/swtorsim/modifiers.py`, `tests/test_modifier_percentages.py`) - [DONE]

- Updated `_parse_stat_change` in `src/extractor/talents.py` to preserve `talStatInfoStatEnumType` as `enum_type` independently of `talStatInfoStatValue`.

- Re-parsed all 616 talent JSON files across both `data/extractor/parsed/tal/` and `../data/parsed/tal/` to embed objective enum types (`modStatType_PercentOfBase`, `modStatType_PercentOfCurrent`).

- Eliminated all string substring heuristics (`"percentage" in ...`), hardcoded stat-ID branches (`64`, `68`, `69`), and `-1.0 < val < 1.0` value-range guessing in `src/swtorsim/modifiers.py`.

- Verified via `tests/test_modifier_percentages.py` (5 tests, 0 errors).



### 31. Category C: Resource Cost Modifiers (`src/swtorsim/entities.py`, `tests/test_resource_costs.py`) - [DONE]

- Wired Action Points (`70`, `STAT_abl_cost_action_points`) alongside Force (`68`, `STAT_abl_cost_force`) and Energy (`69`, `STAT_abl_cost_energy`) in `Player.calculate_resource_cost`.

- Ensured cost calculations safely clamp to minimum `0.0`.

- Added dedicated unit test suite `tests/test_resource_costs.py` covering flat and percentage reductions across Force, Energy, and Action Points (7 unit tests, all passing).



### 32. Category B: Cast Time, Channel Time, GCD & Deferred Cast Execution (`src/swtorsim/entities.py`, `src/swtorsim/abilities.py`, `src/swtorsim/events.py`, `tests/test_cast_time_modifiers.py`, `tools/catalog_game_data.py`) - [DONE]

- Initialized `active_channel`, `is_channeling`, `active_cast`, and `is_casting` directly on `Entity`.

- Added `calculate_cast_time(base_cast_time, ability)` to `Player` querying `STAT_abl_time_casting` (`62`) and scaling with Alacrity (respecting `abl_ignore_alacrity`).

- Added `calculate_channel_duration(base_duration, ability)` to `Player` querying `STAT_abl_time_channeling` (`63`) and scaling with Alacrity.

- Upgraded `calculate_gcd(base_gcd, ability)` to evaluate `STAT_abl_time_global_cooldown` (`66`), scale with Alacrity, and round up to the nearest tenth of a second (or return 0.0 if base <= 0).

- Passed `ability=self` in `Ability.apply_cooldown_locks` and wired `calculate_channel_duration` in `_start_channel`.

- Implemented deferred cast-time execution in `Ability.cast`:

  - When `act_type == "cast"` and `scaled_cast_time > 0.0`, sets `caster.active_cast = self`, `caster.is_casting = True`, and schedules `CastFinishEvent` at `sim.current_time + scaled_cast_time`.

  - On completion, `CastFinishEvent` verifies `active_cast is self.ability` (safeguarding against clipping/interruption), executes entry effects, dispatches `on_ability_post_activate`, clears `active_cast` / `is_casting`, and reschedules `PlayerReady`.

  - Interruption/clipping cleanly aborts pending casts without executing effects or dispatching triggers.

- Added dedicated unit test suite `tests/test_cast_time_modifiers.py` covering GCD, Cast Time, Channel Duration modifiers, cast lifecycle, and clipping interruption (9 unit tests, all passing).

- Updated `tools/catalog_game_data.py` with canonical stat names and regenerated `data/catalog_summary.md`.

- Full regression suite: all 66 tests passing with zero errors.

### 33. Channel-Specific Accuracy & Defense Routing (`src/swtorsim/combat_math.py`, `src/swtorsim/entities.py`, `src/swtorsim/abilities.py`, `tools/catalog_game_data.py`, `tests/test_channel_accuracy.py`) - [DONE]

- Cross-referenced authoritative Global IDs in `../Stat_IDs.xlsx` for accuracy and defense stats:

  - `STAT_cbtAccuracy` (`11`)

  - `STAT_cbt_melee_accuracy` (`114`) vs `STAT_cbt_melee_defense` (`115`)

  - `STAT_cbt_ranged_accuracy` (`120`) vs `STAT_cbt_ranged_defense` (`121`)

  - `STAT_cbt_dual_wield_accuracy_modifier_fixed` (`126`)

  - `STAT_rtg_accuracy` (`154`)

  - `STAT_cbt_force_accuracy` (`232`) vs `STAT_cbt_force_defense` (`234`)

  - `STAT_cbt_tech_accuracy` (`233`) vs `STAT_cbt_tech_defense` (`235`)

- Updated `Player.recalculate_stats` in `entities.py` to calculate base channel accuracies (`Melee Accuracy`, `Ranged Accuracy`, `Force Accuracy`, `Tech Accuracy`) from untargeted bonuses.

- Upgraded `accuracy_roll` in `src/swtorsim/combat_math.py`:

  - Dynamically evaluates channel-specific accuracy stats against target defense/resistance.

  - Accounts for 10% base defense on Melee/Ranged vs 0% base resistance on Force/Tech.

  - Handles dynamic and ability-targeted accuracy modifiers on caster, off-hand penalty, and target defense modifiers.

  - Guarantees 100% hit chance when `hit_chance >= 1.0` (eliminating miss RNG for accurate hits).

- Updated `abilities.py:handle_damage_action` to pass `hand`, `attack_type`, `ability_fqn`, `action_tags`, and `target` to `accuracy_roll`.

- Added dedicated unit test suite `tests/test_channel_accuracy.py` verifying channel isolation, defense counteraction, and ability-targeted buffs (6 unit tests, all passing).

- Updated `tools/catalog_game_data.py` with canonical stat names and regenerated `data/catalog_summary.md` (all 92 channel accuracy occurrences marked **Implemented**).

- Full regression suite: all 72 tests passing with zero errors.

### 34. Channel & Damage-Type Scaling Modifiers (`src/swtorsim/combat_math.py`, `tools/catalog_game_data.py`, `tests/test_scaling_modifiers.py`) - [DONE]

- Cross-referenced authoritative Global IDs in `../Stat_IDs.xlsx` for channel/attack type, damage type, and tag scaling modifiers:

  - Channel Damage Dealt: Melee (`407`), Ranged (`405`), Force (`409`, `451`), Tech (`411`, `449`), Weapon (`462`, `450`).

  - Damage Type Dealt: Kinetic (`397`), Energy (`395`), Elemental (`393`), Internal (`399`).

  - Tag-Specific Dealt: AoE (`464`, `454`), DoT (`466`).

  - Fixed Channel Dealt: Melee (`408`), Ranged (`406`), Force (`410`), Tech (`412`).

  - Channel Vulnerabilities: Force (`386`, `456`), Tech (`388`, `459`), Melee (`384`, `458`), Ranged (`382`, `458`), Weapon (`463`).

  - Damage Type Vulnerabilities: Kinetic (`374`), Energy (`372`), Elemental (`370`), Internal (`376`).

  - Tag Vulnerabilities: AoE (`465`, `460`), DoT (`467`).

- Upgraded `handle_caster_buffs` in `src/swtorsim/combat_math.py` to route channel, damage-type, tag-specific, and fixed flat damage modifiers into `buckets['normal_percentage']` and `modifiers['flat_damage']`.

- Upgraded `handle_target_debuffs` in `src/swtorsim/combat_math.py` with full numeric ID support across all vulnerability channels and tags.

- Added dedicated unit test suite `tests/test_scaling_modifiers.py` verifying channel damage dealt, damage type scaling (e.g. *High Energy Cell*), target vulnerabilities (e.g. *Incendiary Round*, *Shrap Bomb*), and tag scaling (7 unit tests, all passing).

- Updated `tools/catalog_game_data.py` with canonical stat names and regenerated `data/catalog_summary.md` (105 scaling stat occurrences marked **Implemented**).

- Full regression suite: all 79 tests passing with zero errors.





### 35. Multiplicative Damage Bucket Discernment & Table-Driven Dispatch Refactoring - [DONE - INITIAL SEPARATION]

- Implemented high-performance table-driven dispatcher dictionary in `src/swtorsim/combat_math.py`:

  - `_CASTER_DAMAGE_DISPATCH`: maps 61 stat IDs/names to `(bucket_key, filter_fn)`.

  - `_CRIT_CHANCE_DISPATCH`: maps 9 stat IDs to channel filters.

  - `_CRIT_DAMAGE_DISPATCH`: maps 9 stat IDs to channel filters.

  - `_SKIP_BASE_STATS`: $O(1)$ set lookup skipping untargeted character attributes handled in `recalculate_stats`.

- Separated damage multipliers into 6 independent orthogonal buckets:

  1. `normal_percentage`: Confirmed additive base pool (Caster General Damage Done + Target Vulnerabilities).

  2. `channel_scaling`: Attack Channel damage dealt (Melee, Ranged, Force, Tech, Weapon).

  3. `damage_type_scaling`: Damage Type scaling (Kinetic, Energy, Elemental, Internal).

  4. `tag_scaling`: Tag-specific scaling (AoE, DoT).

  5. `target_state`: Target state conditionals (Bleed, Fire, Accuracy Reduced, Dual Wield).

  6. `sub_30`: Confirmed independent execute phase multiplier ($<30\%$ HP).

- Verified independent multiplicative compounding: $(1 + 	ext{base}) 	imes (1 + 	ext{channel}) 	imes (1 + 	ext{target\_state}) 	imes \dots$.

- 4 legacy unit assertions in `test_target_state_modifiers.py` that expected target-state bonuses in `normal_percentage` fail as predicted, awaiting live log calibration.

- **Current State**: General percentage bonuses, channel scaling, and target vulnerabilities currently route into `buckets["normal_percentage"]`, while low-health execute is isolated in `buckets["sub_30"]`.

- **Mechanics Note**: SWTOR does not combine all percentage damage increases into a single additive pool.

  - Confirmed bucket 1: General damage done (`STAT_cbt_damage_done_modifier_percentage`, ID `79`) and target debuffs/vulnerabilities share the same additive bucket.

  - Confirmed bucket 2: Low-health execute (`STAT_cbt_damage_done_if_target_health_low_modifier_percentage`, ID `220` / `sub_30`) is an independent multiplicative bucket multiplying total damage.

  - Remaining buckets: Other categories (such as combat stances, attack-channel scalers, damage-type scalers, and tag-specific bonuses) must be isolated into their respective distinct multiplicative buckets.

- **Action Plan (Post-Implementation Roadmap)**:

  1. Complete implementation and cataloging of all remaining modifiers, conditions, and actions across the engine first.

  2. Discern the exact bucket boundaries through combat log analysis and game formula verification.

  3. Refactor `handle_caster_buffs` and `handle_target_debuffs` from linear `if/elif` chains into a high-performance table-driven dispatcher dictionary mapping stat IDs to target bucket keys and evaluation handlers.





### 36. Conditional Stat Modifier Actions (`src/swtorsim/modifiers.py`, `src/swtorsim/effects.py`, `src/swtorsim/combat_math.py`, `tools/catalog_game_data.py`, `tests/test_conditional_stat_mods.py`) - [DONE]

- Implemented and wired extracted action types `apply_conditional_meta_stat_mod` (44 occurrences) and `apply_conditional_stat_mod` (8 occurrences).

- Enhanced `Modifier.from_conditional_stat_mod` and `ActiveEffect.get_effective_modifiers` to preserve `actor` (`3` = target, `1` = caster) and `require_owner` (`require_conditional_tag_applied_by_owner`).

- Upgraded `handle_caster_buffs`, `handle_target_debuffs`, and `accuracy_roll` in `combat_math.py` to evaluate conditional tags on target or caster, verifying ownership when required.

- Added dedicated test suite `tests/test_conditional_stat_mods.py` covering Saboteur (*Aim Assist*, *Shocking Blast*), Concealment (*Crippling Wounds*), self-buff conditions, and conditional accuracy rolls (5 tests, all passing).

- Added `apply_conditional_meta_stat_mod` and `apply_conditional_stat_mod` to `IMPLEMENTED_ACTIONS` in `tools/catalog_game_data.py` and regenerated `data/catalog_summary.md` (all 52 occurrences marked **Implemented**).

- Full regression suite: all 84 tests passing with zero errors.





### 37. Ability & Effect Charge Modifiers (`src/swtorsim/entities.py`, `src/swtorsim/abilities.py`, `src/swtorsim/effects.py`, `src/swtorsim/setup.py`, `tools/catalog_game_data.py`, `tests/test_charge_modifiers.py`) - [DONE]

- Implemented and wired ability charge and effect stack modifiers across all 126 blueprint occurrences:

  - `stat_abl_charges_max` (ID `422`, 28 occurrences)

  - `stat_abl_charges_recharge_time` (ID `423`, 16 occurrences)

  - `STAT_eff_charges_max` (ID `61`, 55 occurrences)

  - `STAT_eff_charges_initial` (ID `60`, 27 occurrences)

- Added `calculate_ability_max_charges` and `calculate_recharge_time` to `Player` (`entities.py`), evaluating live passives, set bonuses, and alacrity scaling.

- Added `apply_charge_modifiers` and upgraded `schedule_recharge` on `Ability` (`abilities.py`) and wired simulation initialization in `setup.py`.

- Upgraded `ActiveEffect.from_effect` (`effects.py`) to scale `max_stacks` and `initial_stacks` based on caster passives (e.g. *Cluster Bombs*, *Ward of the Continuum*).

- Added dedicated test suite `tests/test_charge_modifiers.py` (5 tests, all passing).

- Updated `tools/catalog_game_data.py` and regenerated `data/catalog_summary.md` (all 126 occurrences marked **Implemented**).

- Full regression suite: all 89 tests passing with zero errors.





- Implemented and wired weapon base damage and resource regeneration rate modifiers across all 53 blueprint occurrences:

  - `STAT_cbt_base_weapon_damage_modifier_percentage` (ID `413`, 4 occurrences)

  - `STAT_cbt_force_force_regen_rate` (ID `140`, 16 occurrences)

  - `STAT_cbt_force_force_regen_rate_modifier_percentage` (ID `275`, 7 occurrences)

  - `STAT_cbt_tech_energy_regen_rate` (ID `142`, 8 occurrences)

  - `STAT_cbt_tech_energy_regen_rate_modifier_percentage` (ID `276`, 18 occurrences)

- Upgraded `combat_math.py`:

  - Added `'base_weapon_damage_modifier'` to `handle_modifiers` and populated in `handle_caster_buffs` from stat `413`.

  - In `calculate_base_damage`, scaled weapon damage (`weapon_min` / `weapon_max`) by `(1.0 + weapon_mod)` for Melee and Ranged attacks, leaving Force and Tech attacks untouched.

- Upgraded `entities.py`:

  - Added `calculate_resource_regen(base_rate, pool_type)` to `Player` evaluating flat bonuses and percentage modifiers for Force, Rage, Focus, Energy, Heat, and Ammo pools.

- Upgraded `resources.py` & `events.py`:

  - Updated `StandardPool`, `HeatPool`, and `EnergyPool` `tick_passive_regen` to query `player.calculate_resource_regen`.

  - Passed `player=self.player` from `ResourceTick.resolve`.

- Added dedicated unit test suite `tests/test_weapon_damage_and_regen.py` covering *Single Saber Mastery*, Force regen buffs, *Stim Boost*, *Sniper Volley*, and `ResourceTick` events (5 tests, all passing).

- Added all 5 stats to `IMPLEMENTED_STATS` in `tools/catalog_game_data.py` and regenerated `data/catalog_summary.md`.

- Full regression suite: all 94 tests passing with zero errors.





### 39. Trigger Scaling, Effect Duration/Tick, and Action Resource Gain Modifiers (`triggers.py`, `entities.py`, `abilities.py`, `modifiers.py`, `tools/catalog_game_data.py`, `tests/test_all_three_modifiers.py`) - [DONE]

- Implemented and wired all 3 modifier groups (142 occurrences across the blueprint database):

  1. **Trigger Scaling (18 occurrences)**:

     - `STAT_eff_trigger_proc_chance_percent_modifier_fixed` (ID `228`, 14 occurrences): Modifies trigger proc chance in `TriggerManager.dispatch` (e.g. *Massacre*, *Superheated Gas*, *Overcharge Saber*).

     - `STAT_eff_trigger_rate_limit_modifier_fixed` (ID `229`, 4 occurrences): Modifies internal cooldown rate limit of triggers in `TriggerManager.dispatch` (e.g. *Sweeping Fury*, *Probe Medic*).

  2. **Effect Duration & Tick Rate (120 occurrences)**:

     - `STAT_eff_time_duration` (ID `44`, 98 occurrences): Added `Player.calculate_effect_duration` and wired into `Entity.apply_effect` to scale active DoT/buff durations (e.g. *Lingering Nightmares*, *Lethal Injectors*, *Open Wound*).

     - `STAT_eff_time_tick` (ID `45`, 22 occurrences): Added `Player.calculate_effect_tick` and wired into `Entity.apply_effect` to accelerate periodic tick rates and recalculate total ticks (e.g. *Lightning Barrage*).

  3. **Action Resource Restoration Scaling (4 occurrences)**:

     - `STAT_eff_action_restore_action_points_modifier_percentage` (ID `91`, 2 occurrences) & `STAT_eff_action_restore_action_points_modifier_fixed` (ID `90`): Scales Focus/Rage generated by actions in `handle_resource_gain_action` (e.g. *Blood Rites*, *Searing Meditation*).

     - `STAT_eff_action_restore_force_modifier_percentage` (ID `93`, 2 occurrences) & `STAT_eff_action_restore_force_modifier_fixed` (ID `92`): Scales Force restored by actions (e.g. *Lightning Recovery*).

     - `STAT_eff_action_restore_energy_modifier_percentage` (ID `95`) & `STAT_eff_action_restore_energy_modifier_fixed` (ID `94`): Scales Energy restored by actions.

- Enhanced `Modifier.applies_to` to accept any iterable for `targets` without `isdisjoint` AttributeError.

- Added dedicated test suite `tests/test_all_three_modifiers.py` (4 tests, all passing).

- Added all 10 stats to `IMPLEMENTED_STATS` in `tools/catalog_game_data.py` and regenerated `data/catalog_summary.md`.

- Full regression suite: all 98 tests passing with zero errors.



### 40. Active Alacrity & Activation Time Reductions (`entities.py`, `tools/catalog_game_data.py`, `tests/test_all_three_modifiers.py`) - [DONE]

- Implemented and wired active Alacrity / haste burst modifiers across all 78 blueprint occurrences:

  - `STAT_cbt_spell_casting_reduction_percentage` (ID `256`, 26 occurrences)

  - `STAT_cbt_spell_channeling_reduction_percentage` (ID `257`, 26 occurrences)

  - `stat_cbt_instant_reduction_percentage` (ID `274`, 26 occurrences)

- These represent active haste/alacrity burst buffs (*Polarity Shift*, *Mental Alacrity*, *Stim Boost*, *Burst Volley*, *Supercharged Celerity*, *Zen / Berserk*) and debuffs (*Electro Net*).

- Upgraded `calculate_gcd`, `calculate_cast_time`, and `calculate_channel_duration` in `Player` (`entities.py`):

  - Properly applies `pct_mod -= (val / 100.0 if abs(val) > 1.0 else val)` for targeted and untargeted haste modifiers.

  - Hardened `scaled_gcd = math.ceil(round(gcd * 10, 6)) / 10` to avoid IEEE-754 floating point boundary rounding errors (e.g. `12.000000000000002` bumping 1.2s to 1.3s).

- Added unit tests in `tests/test_all_three_modifiers.py`:

  - `test_active_alacrity_reduction_trio_scaling` validating cast time reduction (2.0s -> 1.6s), channel duration reduction (3.0s -> 2.4s), and GCD reduction (1.5s -> 1.2s), numeric IDs (256, 257, 274), and ability-targeted reductions.

- Added all 3 stats to `IMPLEMENTED_STATS` in `tools/catalog_game_data.py` and regenerated `data/catalog_summary.md` (all 78 occurrences marked **Implemented**).

- Full regression suite: all 103 tests passing with zero errors.



### 41. Alacrity Rating Consumable & Relic Scaling (`STAT_rtg_spell_haste`, ID `255`) (`entities.py`, `combat_math.py`, `tools/catalog_game_data.py`, `tests/test_all_three_modifiers.py`) - [DONE]

- Implemented and wired `STAT_rtg_spell_haste` (ID `255`, 3 occurrences) across all consumable and relic blueprints (*Advanced Kyrprax Alacrity Adrenal*, *Primeval Fatesealer Relic*, *All for One* tactical).

- Mapped to `"Alacrity Rating"` bucket in `Player.recalculate_stats` (`entities.py`) and marked as handled in `combat_math.py`.

- Correctly adds flat Alacrity Rating points, feeding into the non-linear diminishing returns curve (`calc_dr` in `combat_curves.py`) to recalculate character Alacrity percentage and CDR.

- Added unit test `test_stat_rtg_spell_haste_recalculation` to `tests/test_all_three_modifiers.py` verifying flat stacking and DR curve calculation.

- Updated `tools/catalog_game_data.py` and regenerated `data/catalog_summary.md` (marked **Implemented**).

- Full regression suite: all 104 tests passing with zero errors.



### 42. Conditions Catalog 100% Completion (`requirements.py`, `entities.py`, `tools/catalog_game_data.py`, `tests/test_final_conditions.py`) - [DONE]

- Implemented and validated the final 8 condition types across all extracted blueprints, reaching 100% completion (36 of 36 condition types) in the Conditions Catalog:

  1. `if_caster_positioning` (2 occurrences: *Maul* and *Shadow Strike* rear 180-degree positional check behind target): Checks `caster.is_behind_target`, context overrides, or defaults to `True` for dummy/boss DPS simulation.

  2. `is_class` (28 occurrences: character base class validation): Validates player character class against `actor.ability_db` / `actor.character_class`, supporting specific class filters when specified.

  3. `is_creature_type` (4 occurrences: droid vs organic target checks): Validates target creature type (Droid = 3 vs Organic = 1 / Humanoid), respecting `target.is_droid` and `target.creature_type` (e.g. *Sleep Dart* organic-only gating and *Dirty Kick* droid branching).

  4. `if_weapon_mode` (2 occurrences: *Trishin's Retort*): Validates weapon mode (1 = single/primary weapon, 2 = dual-wield/secondary weapon) derived from equipped weapons (`Off_hand_max > 0`) or execution context.

  5. `if_faction` (2 occurrences: *Companion Buff Controller*): Validates character faction (*Empire* vs *Republic*).

  6. `is_not_stealthed` (1 occurrence: *Companion Follow*): Validates that actor is unstealthed, checking both `actor.is_stealthed` and active stealth effects. Also wired `is_stealthed`.

  7. `is_mounted` (1 occurrence: *Sprint*): Validates vehicle mount state (`actor.is_mounted`), honoring negation.

  8. `if_result` (1 occurrence: *Smuggler Dirty Kick*): Validates previous combat hit/action success from execution context (`context["result"]`, `context["is_hit"]`, `not context["missed"]`).

- Added properties to `Player` and `Dummy` in `src/swtorsim/entities.py`: `creature_type`, `is_droid`, `is_stealthed`, `is_mounted`, `is_behind_target`, `character_class`, and `faction`.

- Added all 8 condition types to `IMPLEMENTED_CONDITIONS` in `tools/catalog_game_data.py` and regenerated `data/catalog_summary.md` (all 36 conditions now marked **Implemented**).

- Added dedicated unit test suite `tests/test_final_conditions.py` (8 tests covering all 8 conditions against real parsed blueprints and edge cases, all passing).

- Created authoritative engine documentation file `ENGINE_RULES.md` defining the 9 core simulation rules and operational protocols.

- Full regression suite: all 112 tests passing with zero errors.



### 43. Target-Context Resolution & Combat Stealth Break Pipeline (`abilities.py`, `entities.py`, `events.py`, `requirements.py`, `tests/test_final_conditions.py`) - [DONE]

- **Creature Type Targeting Alignment**: Updated `Ability.can_cast` in `src/swtorsim/abilities.py` to evaluate non-aggressive abilities against `caster` (`ability_target = target if is_aggressive else caster`), mirroring `Ability.cast`. Hardened `requirements.py` so self-posture abilities (*Take Cover*) are not erroneously blocked when fighting Droid targets.

- **Combat Stealth Break Pipeline**: Added `Player.break_stealth(sim)` in `src/swtorsim/entities.py`, automatically clearing `is_stealthed = False` and removing non-combat-stealth buffs while preserving active combat-stealth windows (*Force Camouflage*, *Cloaking Screen*). Wired into aggressive `Ability.cast` and direct `DamageHit.resolve`.

- **Unit Test Coverage**: Expanded `tests/test_final_conditions.py` with tests for *Take Cover* against Droid dummies, manual and automatic `break_stealth` calls on aggressive ability casts, and combat-stealth window preservation.

- Full regression suite: all 112 tests passing with zero errors.



### 44. Tactical Item Fix: Quick Escalation / Hungering Blade (`src/extractor/abilities.py`, `src/swtorsim/abilities.py`, `tests/test_quick_escalation_tactical.py`) - [DONE]

- **Extractor False-Positive Branch Pruning Fix**: Fixed `_is_redundant_self_aoe_branch` in `src/extractor/abilities.py` which had erroneously pruned Sub-effect 1 of Effect 2 and Effect 3 in `dps_burst_01.json` (Quick Escalation / Hungering Blade).

  - Ensured branches containing executable actions (`effActions`) or stack count thresholds (`effParam_Count > 1`) are never treated as redundant self-damage AoE branches.

  - Re-exported `data/extractor/parsed/abl/itm/tactical/sow/inq_con/sin_shad/hat_sen/dps_burst_01.json` restoring Branch 2 with `modify_cooldown: -100%` and `modify_meta_stat: +0.25` on Leeching Strike / Serenity Strike.

- **Lifecycle Trigger Stack-Count Matching**: Updated `Effect.execute_triggered_branches` in `src/swtorsim/abilities.py` to match `t.get("ints", {}).get("count")` or `t.get("count")` on `on_stack_charge_increased` and `on_stack_charge_decreased`. Prevents premature removal of the buff before reaching 4 stacks.

- **Unit Test Coverage**: Added `tests/test_quick_escalation_tactical.py` verifying passive 25% crit bonus, 3 consecutive Leeching Strike cooldown resets with scaling crit bonus (+50%, +75%, +100%), and automatic buff removal at 4 stacks.

- Full regression suite: all 114 tests passing with zero errors.



### 45. Actions Catalog Registration Alignment: `regen_force` & `regen_energy` (`tools/catalog_game_data.py`, `data/catalog_summary.md`) - [DONE]

- Added `regen_force` and `regen_energy` to `IMPLEMENTED_ACTIONS` in `tools/catalog_game_data.py`. Both actions are already fully functional in runtime via `handle_resource_gain_action` (`src/swtorsim/abilities.py`), supporting `amount_percent_of_max`.

- Re-ran `tools/catalog_game_data.py` via `pyclean.exe` to regenerate `data/catalog_summary.md`, completely eliminating all `⚠️ Unhandled` entries across all 59 action types (18 implemented, 41 stubs/no-ops, 0 unhandled).

- Full regression suite: all 114 tests passing with zero errors.



### 46. Projectile Flight Time & Combat Distance Architecture: `invoke_projectile` (`settings.py`, `events.py`, `entities.py`, `abilities.py`, `run_config.py`, `tools/catalog_game_data.py`, `tests/test_invoke_projectile.py`) - [DONE]

- Implemented `invoke_projectile` (161 occurrences) and unified it with the `on_travel_complete` lifecycle trigger:

  - Flight time formula: `time_to_hit = distance in meters / (travel_speed * 10.0)`.

  - Added configurable combat distance (`combat_distance: float = 30.0`) on `Player`, `Dummy`, and `RunConfig`.

  - Added global settings toggles in `settings.py`: `enable_projectile_flight_time` (default `False` for deterministic rotation testing, with flight-time delay available on demand) and `default_combat_distance`.

  - Created `ProjectileImpactEvent` in `src/swtorsim/events.py`, which schedules delayed impact at `sim.current_time + time_to_hit` and triggers `effect.execute_triggered_branches("on_travel_complete")`. When flight time is disabled or distance is 0m, impacts resolve immediately on the same tick.

  - Linked parent `effect` context throughout `Effect.execute_triggered_branches` and `Effect.schedule_timer_branches`.

- Removed `invoke_projectile` from `NOOP_ACTION_TYPES` and added it to `IMPLEMENTED_ACTIONS` in `tools/catalog_game_data.py`.

- Re-ran `tools/catalog_game_data.py` via `pyclean.exe` to regenerate `data/catalog_summary.md` (now 19 implemented action types).

- Added dedicated test suite `tests/test_invoke_projectile.py` (4 tests covering instant impacts, 30m / 4.0 speed delay, 10m / 4.0 speed delay, and point-blank 0m overrides).

- Full regression suite: all 118 tests passing with zero errors.



### 47. Effect Expiration & DoT Refresh: 

eset_timer (bilities.py, effects.py, entities.py, 

equirements.py, 	ools/catalog_game_data.py, 	ests/test_reset_timer.py) - [DONE]

- Implemented 

eset_timer (24 blueprint occurrences), enabling dynamic duration refreshing for both offensive DoTs and defensive buffs:

  - Added handle_reset_timer in src/swtorsim/abilities.py resolving target effect instances from 	arget.effects or caster.effects, targeting both direct name matches (e.g. Corrosive Dart) and sub-effect keys (e.g. Corrosive Dart:2, Cloak of Pain:1).

  - Added duration: float = 0.0 attribute to ActiveEffect (src/swtorsim/effects.py), preserving base effect duration across constructors (rom_effect, rom_effect_node, rom_stat_changes).

  - Re-anchored effect expiration time: ctive_eff.expires_at = current_time + active_eff.duration.

  - Automatically reschedules existing EffectExpire events in simulation priority queue to match the new expiration timestamp.

  - Added is_player: bool and immune_by_resolve: bool explicitly to Entity, Player, and Dummy in src/swtorsim/entities.py, standardizing character identity checks without relying on brittle attribute duck-typing in 

equirements.py.

- Moved 

eset_timer from NOOP_ACTION_TYPES to IMPLEMENTED_ACTIONS in 	ools/catalog_game_data.py.

- Regenerated data/catalog_summary.md (now 20 implemented action types, 39 stubs/no-ops, 0 unhandled).

- Added dedicated test suite 	ests/test_reset_timer.py (4 tests validating Corrosive Dart DoT refresh via Corrosive Followthrough, Cloak of Pain buff refresh on critical hit, Shatter refresh via Hemophilic Slash tactical, and safe no-op handling).

- Full regression suite: all 122 tests passing with zero errors.



### 48. Active Effect Duration Modification: modify_active_duration (extractor/abilities.py, bilities.py, 	ools/catalog_game_data.py, 	ests/test_modify_active_duration.py) - [DONE]

- Implemented modify_active_duration (20 blueprint occurrences across 18 abilities/tacticals/set bonuses):

  - Extractor Fix: Updated _decode_action in src/extractor/abilities.py to extract params['time_interval']. Decodes effTimeIntervalParams key 18 into seconds (duration = ms / 1000.0). Re-exported all affected blueprint files.

  - Runtime Implementation: Added handle_modify_active_duration in src/swtorsim/abilities.py. Supports target actor selection (ctor == 1 for caster/self, ctor == 2 for target), matches active effects by ction['tags'] (or context owner if tags empty), modifies ctive_eff.expires_at += duration_delta, and reschedules EffectExpire in the simulation priority queue.

- Moved modify_active_duration from NOOP_ACTION_TYPES to IMPLEMENTED_ACTIONS in 	ools/catalog_game_data.py.

- Regenerated data/catalog_summary.md (now 21 implemented action types, 38 stubs/no-ops, 0 unhandled).

- Added dedicated test suite 	ests/test_modify_active_duration.py (5 tests covering Systems Upgrade +10.0s extension via Adrenaline Probe, Indomitable tactical +5.0s on Invincible, Projected Shroud +2.0s on Force Shroud, target actor selection e.g. Taunt debuff +3.0s, and safety edge cases).

- Full regression suite: all 127 tests passing with zero errors.



### 49. Cover, Stealth & Combat State Lifecycle: 	ake_cover, 	ake_portable_cover, leave_cover, ecome_stealthed, enter_combat, exit_combat (entities.py, bilities.py, 

equirements.py, 	ools/catalog_game_data.py, 	ests/test_cover_and_stealth.py) - [DONE]

- Implemented 6 core combat state lifecycle action types (35 blueprint occurrences across the game):

  - State Attributes on Entities (src/swtorsim/entities.py): Added is_in_cover: bool, is_in_portable_cover: bool, is_stealthed: bool, and in_combat: bool across Entity, Player, and Dummy. Set Player.creature_type = 4 (player character).

  - Runtime Action Handlers (src/swtorsim/abilities.py): Added handle_take_cover (setting is_in_cover = True), handle_leave_cover (clearing cover flags), handle_become_stealthed (setting is_stealthed = True), handle_enter_combat (in_combat = True), and handle_exit_combat (in_combat = False).

  - Condition Evaluation Wiring (src/swtorsim/requirements.py): Dynamically bound is_in_cover and is_not_in_cover conditions to ctor.is_in_cover. Handled is_creature_type: 4 (matching player character). Resolved passes_conditional for cnd.global.is_in_flashpoint_operation (allowing combat-drop vanishes outside raid instances).

- Moved all 6 action types from NOOP_ACTION_TYPES to IMPLEMENTED_ACTIONS in 	ools/catalog_game_data.py.

- Regenerated data/catalog_summary.md (now 28 implemented action types, 31 stubs/no-ops, 0 unhandled).

- Added dedicated test suite 	ests/test_cover_and_stealth.py (6 tests validating Take Cover, Crouch/portable cover, Leave Cover, Stealth activation, Cloaking Screen combat drop, Enter Combat, and condition validation).

- Full regression suite: all 133 tests passing with zero errors.





### 50. Ability Lifecycle & Channel Clipping Actions: `ability_cancel`, `cooldown`, `global_cooldown` (`abilities.py`, `tools/catalog_game_data.py`, `tests/test_ability_lifecycle_actions.py`) - [DONE]

- Implemented 3 ability lifecycle and lockout action types (67 blueprint occurrences across the game):

  - `ability_cancel` (41 blueprint occurrences): Immediately terminates an active channeled ability (`active_channel.is_finished = True`, `active_channel = None`, `is_channeling = False`) or cancels an active hard cast (`active_cast = None`, `is_casting = False`). Used in abilities like *Series of Shots*, *Suppressive Fire*, *Deadly Onslaught*, and *Forcequake* when resource thresholds fail mid-channel.

  - `cooldown` (24 blueprint occurrences): Triggers an ability cooldown lockout. Resolves ability reference from context or `ints["ability_spec"]`, evaluates duration from blueprint or explicit `floats["duration"]`, respects `bools["ignore_alacrity"]` (skipping alacrity compression for unscaled timers), and locks `caster.cooldowns[name]` in the simulation. Used on ability expiration/removal in *Kolto Overload*, *Shoulder Cannon*, *Hololocate*, and *Jet Charge*.

  - `global_cooldown` (2 blueprint occurrences): Advances `caster.next_gcd` scaled by alacrity CDR (`base_gcd` default 1.5s). Used in abilities like *Take Cover* / *Crouch*.

- Moved `ability_cancel`, `cooldown`, and `global_cooldown` from `NOOP_ACTION_TYPES` to `IMPLEMENTED_ACTIONS` in `tools/catalog_game_data.py`.

- Regenerated `data/catalog_summary.md` (now 31 implemented action types, 28 stubs/no-ops, 0 unhandled).

- Added dedicated test suite `tests/test_ability_lifecycle_actions.py` (6 tests covering channel clipping, cast canceling, alacrity-respecting cooldowns, alacrity-ignoring cooldowns, custom cooldown durations, and global cooldown lockouts).

- Full regression suite: all 139 tests passing with zero errors (100% pass rate).





### 51. Channel Resource & Clipping Architecture Cleanup: Removed Legacy `tick_cost` & Connected `ability_cancel` (`events.py`, `abilities.py`, `tests/test_ability_lifecycle_actions.py`) - [DONE]

- Removed legacy prototype `tick_cost` resource spending/abort block from `ChannelTickEvent.resolve` in `src/swtorsim/events.py`.

- Connected authentic SWTOR blueprint channel lifecycle:

  - Channeled abilities in game data natively use internal branches with `spend_energy` / `spend_force` on `on_tick`, paired with `ability_cancel` conditioned on resource thresholds (`has_specified_resource_amount: lt <threshold>`).

  - Added mid-tick and `on_apply` clipping detection: if `ability_cancel` fires during tick or apply execution, `self.channel.is_finished` halts further `ChannelTickEvent` scheduling and immediately dispatches `PlayerReady` to return the actor to the rotation.

- Added comprehensive unit test in `tests/test_ability_lifecycle_actions.py` (`test_channel_clipping_via_ability_cancel_on_low_resource`) verifying channel termination and resource preservation when energy drops below minimum.

- Full regression suite: all 140 tests passing with zero errors (100% pass rate).





### 52. Engine Custom Action Invoker & Blueprint Extraction: `custom` (`src/swtorsim/abilities.py`, `src/extractor/abilities.py`, `tools/catalog_game_data.py`, `tests/test_custom_ability_invoker.py`) - [DONE]

- Implemented handler for `custom` action types (`handle_custom_action`) in `src/swtorsim/abilities.py` (129 blueprint occurrences):

  - BioWare Programmatic Ability Trigger Hook (`param1: 6855115466292073041`): Used by *Force Cloak* (*Sith Inquisitor* / *Jedi Consular*), *Cloaking Screen* (*Imperial Agent*), *Disappearing Act* (*Smuggler*), and legacy *Shoulder Cannon* (*Bounty Hunter* / *Trooper*) to programmatically invoke secondary root abilities (e.g., triggering `stealth` outside of Operations).

  - Strict Ability Database Lookup: Strictly checks `caster.ability_db.get(spec)` without heuristic or fuzzy-matching fallbacks (Rule 2).

  - Graceful Fallback: Safely no-ops for unrecognized `param1` hooks or abilities not present in `caster.ability_db`.

  - Intentionally kept `ability_activate`, `ability_deactivate`, and `set_posture` as No-Ops / Stubs (GUI quickbar toggle state controllers and visual 3D animation postures without combat mechanics).

- Fixed Blueprint Extractor (`src/extractor/abilities.py`):

  - Updated `_decode_generic_ints` to preserve string FQN ability specs stored by BioWare in `effIntParams` (e.g. `param2` containing `abl.sith_inquisitor.stealth`).

  - Re-exported parsed blueprints for `force_cloak`, `cloaking_screen`, `disappearing_act`, and `shoulder_cannon`.

- Catalog Update:

  - Added `"custom"` to `IMPLEMENTED_ACTIONS` in `tools/catalog_game_data.py`.

  - Regenerated `data/catalog_summary.md` (now 32 implemented actions, 27 no-op/stubs, 0 unhandled).

- Test Coverage:

  - Added `tests/test_custom_ability_invoker.py` (4 tests verifying out-of-operation Force Cloak stealth invocation, in-operation direct stealth bypass, strict `ability_db` lookup safety, and unhandled hook no-ops).

  - Full regression suite: all 145 tests passing with zero errors (100% pass rate).





### 53. Encounter Context Configuration: `in_flashpoint_operation` (`settings.py`, `run_config.py`, `engine.py`, `requirements.py`, `tests/test_custom_ability_invoker.py`) - [DONE]

- Exposed `in_flashpoint_operation` configuration toggle across the simulator stack:

  - Global Settings (`src/swtorsim/settings.py`): Added `IN_FLASHPOINT_OPERATION`, `set_in_flashpoint_operation(bool)`, and `is_in_flashpoint_operation()`.

  - Run Configuration (`src/swtorsim/run_config.py`): Added `in_flashpoint_operation: bool = True` to `RunConfig` dataclass and `load_run_config()` (defaulting to `True` so the simulator operates in an Operation encounter by default).

  - Simulation Engine (`src/swtorsim/engine.py`): `Simulation.__init__` accepts `in_flashpoint_operation` and initializes `self.in_flashpoint_operation` from global settings (`True` by default).

  - Requirement Evaluator (`src/swtorsim/requirements.py`): Updated `passes_conditional` to resolve `in_flashpoint_operation` following a clean hierarchy: `context` -> `sim` instance -> `actor`/`caster` instance -> global `settings`.

- Test Coverage:

  - Added unit tests in `tests/test_custom_ability_invoker.py` and `tests/test_cover_and_stealth.py` validating both operation combat preservation (default) and solo combat drop.

  - Full regression suite: all 148 tests passing with zero errors (100% pass rate).





### 54. Target Immunity & Branch Execution Mechanics: `grant_immunity` (`entities.py`, `effects.py`, `abilities.py`, `tools/catalog_game_data.py`, `tests/test_grant_immunity.py`) - [DONE]

- Implemented `grant_immunity` action handling across the combat engine (108 blueprint occurrences across 78 abilities):

  - Action Registration (`src/swtorsim/abilities.py`): Added `handle_grant_immunity` mapping granted immunity tags (e.g., `tag.abl.debuff.interrupt`, `tag.abl.debuff.root`, `tag.abl.debuff.snare`, `tag.abl.debuff.physics`, `damage_over_time`) onto the target entity or attaching them directly to the active effect lifecycle.

  - Active Effect Tracking (`src/swtorsim/effects.py`): Added `immunities: set[str]` to `ActiveEffect` dataclass so temporary immunities granted alongside duration/aura buffs automatically expire when the effect falls off or is cleansed.

  - Entity Immunity System (`src/swtorsim/entities.py`):

    - Added `_base_immunities: set[str]` and dynamic `immunities` property aggregating base entity immunities with all active effects' immunity sets.

    - Added `has_immunity(tag: str) -> bool` and `is_immune_to_effect(effect) -> bool` matching against effect tags (e.g., matching root, snare, interrupt, dot tags).

    - Added `interrupt(sim=None) -> bool` to `Entity`, preventing cast and channel interruption when `tag.abl.debuff.interrupt` immunity is present.

- Authentic Branch Execution vs Hit-Gating Semantics:

  - Preserved attack miss gating: Missed direct attacks fail the primary damage action, properly aborting subsequent actions in the branch (e.g., DoT application or secondary debuffs conditioned on the attack landing).

  - Immunity Resistance Isolation: When an effect is resisted due to target immunity (`is_immune_to_effect`), `Effect.execute` cleanly drops only the resisted effect without aborting downstream actions in the branch (e.g. resource refunds, secondary buffs, or companion strikes).

- Catalog & Summary:

  - Moved `"grant_immunity"` from `NOOP_ACTION_TYPES` to `IMPLEMENTED_ACTIONS` in `tools/catalog_game_data.py`.

  - Regenerated `data/catalog_summary.md` (33 implemented actions, 26 no-op/stubs, 0 unhandled).

- Test Coverage:

  - Added `tests/test_grant_immunity.py` with 5 targeted unit tests covering effect immunity registration, immunity expiration, effect resistance without branch abortion, attack miss branch abort, and interrupt blocking.

  - Full regression suite: all 153 tests passing with zero errors (100% pass rate).





### 55. Absolute Effect Stack Assignment: `set_effect_stack_charge` (`effects.py`, `abilities.py`, `tools/catalog_game_data.py`, `tests/test_set_effect_stack_charge.py`) - [DONE]

- Implemented `set_effect_stack_charge` action handling across the combat engine (2 occurrences in game blueprints):

  - Blueprint Context: Used by *Ward of the Continuum* (*Darkness Sith Assassin* / *Kinetic Combat Jedi Shadow* tank tactical item `abl.itm.tactical.sow.inq_con.sin_shad.dark_combat.def_sust_01`) to cap remaining Dark Ward / Kinetic Ward stacks at 10 charges upon consumption or expiration.

  - Active Effect Dataclass (`src/swtorsim/effects.py`): Added `set_stacks(self, value: int)` to `ActiveEffect`, encapsulating absolute stack assignment, clamping within `[0, max_stacks]`, and auto-setting `is_expired = True` if stacks reach 0 on an effect with `max_stacks > 0`.

  - Action Handler (`src/swtorsim/abilities.py`):

    - Added `handle_set_effect_stack_charge(sim, caster, target, action, ability=None, context=None)` to parse `floats.amount` (or `amount_min`/`amount_max`/`value`), resolve target effects via context, `tags`, or `ability_spec` across target and caster, and apply `eff.set_stacks(target_stacks)`.

    - Triggers `owner_entity.recalculate_stats()` if the effect has `scales_with_stacks` and modifies stats.

    - Calls `owner_entity.cleanup_expired_effects([owner_key])` if stacks reach 0.

    - Explicitly omits `on_stack_charge_increased` and `on_stack_charge_decreased` trigger dispatches per design, keeping them exclusive to relative delta adjustments (`modify_stack_charge`) and application events.

    - Removed `"set_effect_stack_charge"` from `NOOP_ACTION_TYPES` and wired into `execute_single_action`.

- Catalog & Summary:

  - Added `"set_effect_stack_charge"` to `IMPLEMENTED_ACTIONS` in `tools/catalog_game_data.py`.

  - Regenerated `data/catalog_summary.md` (34 implemented actions, 25 no-op/stubs, 0 unhandled).

- Test Coverage:

  - Added `tests/test_set_effect_stack_charge.py` with 6 unit tests validating absolute stack assignment, clamping to `max_stacks`, zero-stack expiration and cleanup, resolution by tags, stat recalculation on scaling effects, and verifying that stack increase/decrease triggers are never dispatched.

  - Full regression suite: all 159 tests passing with zero errors (100% pass rate).



### 56. Blueprint Trigger Audit, Comprehensive Wiring & Cataloging (`triggers.py`, `events.py`, `abilities.py`, `entities.py`, `tools/catalog_game_data.py`, `tests/test_all_triggers.py`) - [DONE]

- Comprehensive Blueprint Trigger Audit:

  - Scanned all 2,461 parsed SWTOR blueprint files, cataloging all 35 unique trigger types across 8,335 total trigger occurrences.

  - Categorized all 35 triggers into 23 Implemented Combat Triggers (covering 98.5% of combat blueprint branches) and 12 No-Op / Stub Triggers (healing, movement, cutscenes, mounts, inventory UI).

  - Confirmed 0 Unhandled Triggers across the entire SWTOR game data.

- Trigger Engine Wiring & Dispatch Integration:

  - `on_ability_activate`: Wired dispatch in `Ability.cast` at cast initiation prior to channel/cast/instant execution (powering procs like *Overcharged Plasma*, *Shadowcraft*, and *Dodge Stance*).

  - `on_channeling_ended`: Added execution of `on_channeling_ended` branches on ability effects and global event dispatch in `ChannelTickEvent.resolve` (channel completion with `is_successful: True`) as well as in `Ability.cast` clipping and `handle_ability_cancel` (interruption with `is_successful: False`).

  - `on_pre_damage_dealt` & `on_pre_damage_taken`: Wired dispatches in `DamageHit.resolve` immediately before `ApplyDamageLand`, providing pre-damage hit evaluation context for procs like *Winnow*, *Bouncing Eradicate*, *Active Reload*, and *Decoy* absorbs.

  - `on_pre_death`, `on_death`, & `on_kill`: Wired dispatches in `ApplyDamageLand.resolve` upon target HP reducing to `<= 0`, triggering kill resets and resource generation (*Tactical Advantage*, *Upper Hand*, *Centering*, *Fury*).

  - `on_effect_applied` & `on_effect_received`: Wired dispatches in `Entity.apply_effect` broadcasting newly applied and refreshed effects with tags, ability specs, and `include_effect_refreshes` context.

  - `on_effect_dispelled`: Wired dispatch in `handle_buff_remove_action` upon cleansing/dispelling matching active effects.

  - `on_enter_combat` & `on_exit_combat`: Wired dispatches in `handle_enter_combat` and `handle_exit_combat`.

  - `TriggerManager`: Added support for boolean trigger filters (`is_successful`, `include_effect_refreshes`) and actor matching.

- Catalog Summary Integration (`tools/catalog_game_data.py`):

  - Added `IMPLEMENTED_TRIGGERS` (23 types) and `NOOP_TRIGGERS` (12 types) to `catalog_game_data.py`.

  - Generated `## 4. Triggers Catalog` in `data/catalog_summary.md`, documenting all 35 trigger types, blueprint counts, and example blueprints.

- Test Coverage:

  - Added `tests/test_all_triggers.py` with 6 dedicated unit tests covering `on_ability_activate`, channel complete vs clipped `on_channeling_ended`, `on_pre_damage_dealt/taken`, death/kill dispatches, and effect applied/received dispatches.

  - Full regression suite: all 165 tests passing with zero errors (100% pass rate).



### 57. Local Web UI Rotation Builder & Blueprint Auto-Discovery (`data/rotation_builder.py`, `tools/rotation_builder_ui.html`, `tests/test_rotation_builder.py`) - [DONE]

- **Local Web UI & Backend (`data/rotation_builder.py`, `tools/rotation_builder_ui.html`)**:

  - Built a zero-dependency local HTTP server (`launch_web_builder`) and browser UI launched via `.\tools\pyclean.exe data\rotation_builder.py` (with `--cli` fallback for terminal prompt mode).

  - **Blueprint Auto-Discovery (`discover_loadout_catalog`)**: Automatically inspects the selected discipline, skill-tree choices (`23..73`), tactical, legendaries, relics, and sub-abilities to extract:

    - Castable active abilities (`slug`, `fqn`, `name`, `triggers_gcd`, `cooldown`, `energy_cost`, `activation_type`, `max_charges`).

    - Caster buffs & proc buffs (`Recklessness`, `Bloodletting`, `Harnessed Darkness`, `Energize`, `Conspirator's Cloak`, `Lightning Reflexes`, etc. with stack caps and durations).

    - Target debuffs & DoTs (`Creeping Terror`, `Discharge`, `Crushed (Eradicate)`, `Deathmark`, `Unsteady (Force)`, etc.).

    - Procs & internal cooldown lockouts (`Bloodletting`, `Conspirator's Cloak`, etc.).

  - **Load, Normalize, & Edit Existing Rotations (`normalize_rotation_steps`)**:

    - Loads any existing rotation file from `data/rotations/` (such as `BasicMaliPS.json` or `darkness.json`) or local disk.

    - Automatically detects and repairs misplaced rule keys on pool entries (such as `"caster_has_buff"` outside `"rules"` in `darkness.json`).

    - Supports one-click block cloning, step reordering, reusable templates / filler tail macros, guided rule modals for all `CONDITION_REGISTRY` validators, static linting, and a 30s live dry-run simulation preview (`run_dry_run_preview`).

- **Test Coverage (`tests/test_rotation_builder.py`)**:

  - Added 5 unit tests covering workspace catalog loading, Hatred/Darkness blueprint auto-discovery, legendary implant and on-hit/on-use relic selection & discovery, existing rotation normalization, and dry-run simulation preview.

  - Full regression suite: all 176 tests passing with zero errors (100% pass rate).



### 58. Creeping Terror DoT Premature Expiration & Zero-Tick Bug Fix (`requirements.py`, `events.py`, `tests/test_simulation_integration.py`) - [DONE]

- **Root Cause Analysis**:

  - In `src/swtorsim/requirements.py`, the `has_ability` condition evaluator compared `actual_rank = 1 if has_it else 0` against `expected_rank = item.get("ints", {}).get("rank", 1)` via `compare_values(actual_rank, comparison, expected_rank)`.

  - When blueprints contained 0-indexed rank thresholds (`"ints": {"rank": 0}`), unlearned abilities evaluated `has_it = False`, giving `actual_rank = 0` which resulted in `0 >= 0` evaluating to `True`.

  - This false-positive caused `Creeping Terror`'s Effect 3 Branch 8 to trigger an unlearned discipline mod (`finish_them_madness`), calling sub-effect 9 (`name: "Creeping Terror"`).

  - Effect 9 had a 6-charge consumption mechanic without periodic damage branches that overwrote Effect 3 on the target dummy in `target.effects["Creeping Terror"]`.

- **Implementation**:

  - **Condition Fix (`requirements.py`)**: Updated `has_ability` evaluation so that `if not has_it: res = False` before rank comparisons, preventing unlearned abilities from satisfying `>= 0` checks.

  - **Stem Matching Integration (`requirements.py`)**: Added `is_stem_matching_enabled()` support for ability stems in `has_ability`.

- **Verification & Test Coverage**:

  - Added `test_02b_creeping_terror_dot_lifecycle_and_ticks` to `tests/test_simulation_integration.py` verifying Creeping Terror applies to target, executes 1 initial hit + 6 periodic DoT ticks (7 hits total), and remains active across its full alacrity-scaled ~16.6s / 18.0s duration.

  - All 176 tests in the test suite pass cleanly (`0` failures, `0` errors) via `.\tools\pyclean.exe`.



### 59. Target Override Group Resolution (`party_members`, `companion`), `on_enter_combat` Transition & `is_target_caster` Fix (`abilities.py`, `requirements.py`, `tests/test_party_members_target.py`) - [DONE]

- **Target Override Routing**:

  - Handled `party_members` and `companion` in `abilities.py::_resolve_target_overrides`. In single-player simulation, party members and companions resolve to `caster` (the player), preventing group-wide heals (such as `berserk_juyo` / `zen_juyo`) and team buffs from erroneously targeting the enemy target dummy.

- **Combat Entry Transition**:

  - In `Ability.cast`, added check for aggressive ability activation when `not caster.in_combat` to set `caster.in_combat = True` and dispatch `on_enter_combat`, enabling combat-start triggers (such as `Rallying Charge` / Entertainer Package and cylinder passives) to fire automatically.

- **Target Evaluation in `is_target_caster`**:

  - Fixed `requirements.py` condition `is_target_caster` to evaluate the effect's actual `target` argument (`effective_target = target if target is not None else context.get("target")`), rather than letting stale trigger event contexts override the effect recipient.

  - Confirmed that ally-only legendary items like `abl.itm.legendary.generic.healer.entertainer` (Entertainer Package / Rallying Charge) correctly filter out the wearer via `NOT is_target_caster`, preventing the player or the enemy dummy from gaining the buff, while allowing allies to receive it when targeted.

- **Multi-Player Roadmap Documentation**:

  - Created `docs/multi_player_features.md` outlining the architectural checklist for multi-target branch execution, threat/aggro management, independent event loops, and group buff propagation when expanding to multi-player simulation.

- **Verification & Test Coverage**:

  - Created `tests/test_party_members_target.py` with 4 unit tests covering `party_members` target override resolution, Entertainer caster filtering, ally buffing, and aggressive cast combat transition.

  - All 181 tests in the full regression suite pass cleanly (`0` failures, `0` errors) via `.\tools\pyclean.exe`.



### 60. Standalone Combat Simulator Web GUI Dashboard (`src/swtorsim/web_gui.py`, `tools/simulator_ui.html`, `run_sim.py`, `tests/test_web_gui.py`) - [DONE]

- **Backend Server & REST API (`src/swtorsim/web_gui.py`)**:

  - Implemented `SimulatorRequestHandler` and `launch_web_simulator` serving `tools/simulator_ui.html` on `http://127.0.0.1:8766` (auto-scanning ports `8766..8785`).

  - Added `/api/catalog`, `/api/class_gear`, `/api/run_config`, `/api/build_stats`, `/api/preview_stats`, `/api/simulate`, `/api/run_config/save`, `/api/build_stats/save`, and `/api/launch_rotation_builder`.

  - Added `preview_character_stats()` to compute live character sheet values (`gcd_seconds`, `alacrity_pct`, `crit_chance_pct`, `crit_multiplier_pct`, `accuracy_pct`, `M/R/F/T_Bonus_Damage`) with support for inline `stats_override`.

  - Added `_run_single_test_detailed()` (`TEST` mode) capturing full-fight and execute-phase (`<30% HP`) ability breakdowns (including per-ability cast counts and min/max hits), buff/debuff active windows, and structured combat log events.

  - Added `_run_batch_monte_carlo_detailed()` (`BATCH` mode) computing mean, median, std dev, 95% CI, P10/P25/P75/P90 percentiles, histogram bins, and macro ability breakdowns.

- **Frontend Dashboard (`tools/simulator_ui.html`) & CLI Integration (`run_sim.py`)**:

  - Built 5-tab interactive Web GUI: Ability Breakdown (`Full Fight` & `Execute <30% HP`), Monte Carlo Distribution (SVG histogram + percentile cards), Buffs & Debuffs (Gantt active-window timeline + uptime table), Combat Event Log (filterable/searchable + `.txt` export), and Session Run History & Side-by-Side Baseline Comparison.

  - Added `--web` (`-w`), `--port`, `--no-browser`, and interactive menu option `[0] Launch Web GUI Dashboard` to `run_sim.py`.

- **Verification & Test Coverage**:

  - Created `tests/test_web_gui.py` with 5 unit and integration tests covering catalog discovery, class gear filtering, character sheet stat preview with overrides, `TEST` and `BATCH` simulation execution, and HTTP request handler endpoints.

  - All 186 tests in the full regression suite pass cleanly (`0` failures, `0` errors) via `.\tools\pyclean.exe`.





### 61. Monte Carlo Web UI & CLI Performance Optimization & Engine Parity (src/swtorsim/web_gui.py, src/swtorsim/tester.py) - [DONE]

- **Worker Pool Initializer & Micro-Payload IPC (web_gui.py)**:

  - Resolved major Windows IPC serialization bottleneck where _run_batch_monte_carlo_detailed previously pickled and transferred the entire ~175 KB loadout_blueprints dictionary across Windows pipes for every single iteration.

  - Added _init_batch_worker initializer to load static simulation inputs (loadout_blueprints, 

otation_config, stats_config, debuff_module, settings_dict) into worker process globals once upon pool creation.

  - Streamlined per-task IPC payloads into ~40-byte micro-payloads: (run_id, seed, duration, dummy_hp), eliminating 99.9% of IPC queue serialization and pipe I/O.

  - Implemented 1% dynamic chunking (chunksize = max(1, int(round(iterations * 0.01)))) and progress update batching to eliminate worker queue congestion on medium and large iteration runs.

- **Warm Persistent Worker Pool (web_gui.py)**:

  - Implemented get_or_create_simulation_pool with pool_key context hashing (cores, selected_fqns, stats_path, 

otation_path, stats_tuple, settings_tuple, 	raining_dummy_armor_debuff).

  - Eliminates repeated Windows subprocess spawning, DLL loading, and antivirus scanning overhead (~1.5s-3.0s per batch) across repeated Monte Carlo runs.

  - Added clean shutdown termination via texit.register(cleanup_simulation_pool).

- **Engine Parity Alignment (	ester.py)**:

  - Audited schedule_periodic: confirmed player.procs is dead prototype code (initialized to {} in Player.__init__ and never populated anywhere in modern SwtorSim, where passives are handled via player.passive_db, player.effects, entry_effect_ids, and ResourceTick/TriggerManager). Completely removed schedule_periodic from both 	ester.py and web_gui.py to eliminate unnecessary calls and preserve engine cleanliness.

- **Verification & Benchmarks**:

  - Benchmarked 50-fight Hatred 6.0M dummy parse: CLI took 6.023s; Web GUI initial cold run took 8.729s; Web GUI warm persistent run completed in 3.318s (1.82x faster than CLI).

  - Full test suite: 187/187 tests passing with zero errors (100% pass rate) via pyclean.exe.



### Web UI combat log: same-tick cast/damage ordering - [DONE]

- web_gui.py :: _run_single_test_detailed cast wrapper now reserves the log index before calling Ability.cast and inserts the cast event there, so instant-ability damage logged during the cast no longer precedes the Casts X row. Regression assertion added to 	ests/test_web_gui.py. Full suite: 187/187 OK.



### Item 58 - Universal Class Buffs & Hidden Permanent Bonus

- **New module `src/swtorsim/class_buffs.py`**: `apply_class_buffs(player, sim)` grants every player Unnatural Might, Mark of Power, Coordination and Hunter's Boon (the in-game "Hunter's Boon"), built from the extracted `*_passive` blueprints via `ActiveEffect.from_effect_node`. The `tal.legacy.buff_unlock.*` `has_ability` gates are intentionally bypassed; buffs already applied from the loadout (own-class buff) are not duplicated.

- **Hidden permanent bonus**: `+1%` accuracy, `+1%` critical chance, `+1%` critical multiplier (`HIDDEN_BONUSES`), stored in `Player.permanent_bonuses` and applied additively in `Player.recalculate_stats` (accuracy via the shared `Accuracy` bonus so Main/Off/channel accuracy all shift; no change to `combat_math.py`, no new stat IDs).

- **Wiring**: `setup.py :: prepare_simulation` calls `apply_class_buffs` after loadout passives and before the final `recalculate_stats`, so Tester, web GUI and rotation builder all pick it up. Bare `Player(...)` objects keep zero hidden bonus.

- **Verification**: Hatred Assassin now shows `Critical Chance` +0.0100, `Critical Modifier` +0.0100, `Main Accuracy` +0.0100 and all four buffs active; new `tests/test_class_buffs.py` (5 tests); full suite `192/192` passing.





### Item 62 - Live and PTS Dual-Environment Support across Extractor, Engine, CLI, and Web GUI - [DONE]

- **Extractor Isolation & `--parsed-only` Option (`src/extractor/config.py`, `src/extractor/cli.py`)**:

  - Isolated PTS extraction output to `data/extractor/pts/` when `--pts` is passed, preventing it from overwriting Live data (`data/extractor/`).

  - Added `--parsed-only` flag to skip generating the ~400MB raw GOM node dump in `extracted/`, reducing output from >400MB to ~12MB of clean simulator-ready JSONs (`parsed/`, `disciplines/`, `gear_abilities_talents.json`, `relics.json`, `combat_curves.json`).

  - Shared Jedipedia cache files (`hashes.bin`, `gom.js`, `fnv1a64.js`) in `data/extractor/` to prevent re-downloading ~140MB of binary hashes on PTS extraction.

- **Engine Path Resolution & Curve Clamping (`src/swtorsim/settings.py`, `src/swtorsim/combat_curves.py`, `src/swtorsim/run_config.py`, `src/swtorsim/config_load.py`)**:

  - Added global environment toggle `set_data_environment("live" | "pts")` and path resolver `get_extractor_data_dir()`.

  - Added `environment: str = "live"` to `RunConfig` dataclass and `load_run_config(path, environment=...)`.

  - Resolved dynamic paths for `disciplines`, `gear_path`, `relics_path`, `parsed_dir`, and `training_dummy_armor_debuff` based on the active environment.

  - In `combat_curves.py`: added dynamic `_curves(env)` lookup and graceful level clamping in `_level_row` (allowing level 85 configurations to simulate against level 80 live curves without crashing).

- **CLI Runner Support (`run_sim.py`)**:

  - Added `--pts` command-line flag to `run_sim.py`, allowing instant execution against PTS data (e.g. `py run_sim.py hatred_14gcd --pts --hp 1m`).

- **Web GUI Environment Toggle (`src/swtorsim/web_gui.py`, `tools/simulator_ui.html`)**:

  - Parameterized `/api/catalog?env=pts`, `/api/class_gear?env=pts`, `/api/run_config?env=pts`, and simulation payload execution with environment support.

  - Added `[ Live (7.6) | PTS (7.7) ]` toggle buttons in the Web GUI header bar, dynamically updating catalog items and gear choices.

- **Verification**:

  - Executed benchmark comparison on Hatred 14gcd rotation: Live produced `41,160.5 DPS` (41 tacticals cataloged), PTS produced `47,445.7 DPS` (35 tacticals cataloged, max level 85 curves).

  - All Web GUI and integration unit tests passing cleanly via `.\tools\pyclean.exe`.





### Item 63 - Web GUI PTS Environment Switching and Level 80 vs 85 Curve Scaling Resolution - [DONE]

- **Root Cause 1 (Web UI Environment Decoupling)**:

  - In `tools/simulator_ui.html`, `buildPayloadFromForm()` did not pass `environment` or `env` in the request body. When `/api/simulate` or `/api/preview_stats` were called, the backend fell back to `env = "live"`.

  - In `tools/simulator_ui.html`, `setEnvironment(env)` invoked `loadCatalog(true)` which rebuilt `classSelect` but omitted repopulating `specSelect` or updating `specSelect.value` to PTS paths (`data/extractor/pts/disciplines/...`).

  - In `src/swtorsim/web_gui.py::load_run_config_bundle`, `raw_rc["spec_path"]` was not updated when PTS candidates were found, resulting in the returned configuration still containing Live discipline paths.

- **Root Cause 2 (Combat Curves LRU Cache Trap)**:

  - In `src/swtorsim/combat_curves.py`, `_curves(env: str | None = None)` was decorated with `@lru_cache(maxsize=4)`. When called with `env=None` (as done by `player_standard_health`, `derived_stat`, and `armor_constants`), Python cached `_curves(None)` pointing to Live curves. When `set_data_environment("pts")` was toggled, subsequent calls with `None` continued returning the cached Live table!

  - Because Live curves clamp at level 80, any simulation or stat preview at level 85 clamped to level 80 values (Standard Health remained 19,335, and rating divisors remained level 80).

- **Implementation**:

  - Split `combat_curves.py` into internal `@lru_cache(maxsize=4) def _load_curves(env: str)` and external `_curves(env: str | None = None)` that resolves `env = env or get_data_environment()` before cache lookup, ensuring distinct cache slots for `'live'` and `'pts'`.

  - In `simulator_ui.html`:

    - Updated `buildPayloadFromForm()` to include `environment: currentEnvironment`, `env: currentEnvironment`, and `pts: currentEnvironment === "pts"`.

    - Updated `setEnvironment(env)` to automatically adjust level default (80 for Live, 85 for PTS) and re-link active discipline paths between `data/extractor/` and `data/extractor/pts/`.

    - Added change listener on `levelInput` to dynamically refresh the mini-sheet in real time via `/api/preview_stats`.

  - In `src/swtorsim/web_gui.py`:

    - Normalized path separators (`\` to `/`) and ensured `load_run_config_bundle` returns updated `spec_path` matching the active environment.

    - Explicitly set `set_data_environment(env)` and passed `environment` in simulation responses.

- **Verification**:

  - `Live (level 80)`: Player standard health is `19,335`.

  - `PTS (level 85)`: Player standard health is `21,810` (+12.8% base damage scaling). Ratings suffer diminishing returns (3400 Alacrity rating yields 10.88% at level 80 vs 10.36% at level 85; 2500 Crit rating yields 10.67% at level 80 vs 10.16% at level 85).

  - All unit tests in `tests/test_web_gui.py` passing (6/6).





### 10. Standalone In-Browser Pyodide WebAssembly Release Pipeline - [DONE]

- Implemented dual-mode backend architecture in 	ools/web/pyodide_client.js preserving 100% native desktop CPython speed and multiprocessing.Pool while transparently intercepting /api/* fetch requests when running as a static web app.

- Created 	ools/bundle_pyodide_assets.py to compress engine code, discipline trees, and parsed blueprints into a compact 4.83 MB runtime zip (dist/swtorsim_assets.zip), excluding ~560 MB of raw extraction binaries and caches.

- Created 	ools/web/sim_worker.js and src/swtorsim/pyodide_bridge.py to run the simulation engine inside a Web Worker with Pyodide 0.27.2, providing asynchronous, unblocked 60 FPS simulations and progress streaming.

- Made matplotlib lazy/optional in src/swtorsim/tester.py to eliminate heavy graphical dependencies in headless/web mode.

- Added Emscripten runtime detection in src/swtorsim/web_gui.py to gracefully run sequential worker batches in WASM while retaining multi-core OS process pooling on desktop.

- Implemented 	ools/build_web_release.py producing a self-contained static dist/ directory ready for deployment on GitHub Pages or local preview via python -m http.server 8080 -d dist.





### 11. In-Browser Multi-Core Web Worker Pool & Live/PTS Robustness Fixes - [DONE]

- **Multi-Worker Pyodide Pool (`tools/web/pyodide_client.js`)**:

  - Implemented multi-core hardware scaling via `navigator.hardwareConcurrency` (up to 16 Web Workers), overcoming WebAssembly's single-thread GIL restriction by running independent Pyodide workers in parallel.

  - Added primary worker hydration (`Worker 0`) with request-queuing `readyPromise` to eliminate initial blank catalog / race conditions on cold launch.

  - Spawns secondary background workers dynamically upon primary readiness, updating the UI badge to `[BACKEND: Pyodide [WASM Multi-Core: N/N Cores]]`.

- **Parallel Batch Slicing & Merging (`src/swtorsim/web_gui.py`, `src/swtorsim/pyodide_bridge.py`)**:

  - Added `execute_simulation_slice` and `SIMULATE_SLICE` action to execute discrete chunked iteration slices across independent worker threads.

  - Added `aggregate_batch_slices` and `AGGREGATE_BATCH` action allowing `Worker 0` to combine harvested batch runs across all workers into unified statistical metrics, DPS histograms, and damage breakdowns.

  - Aggregates live progress counters across all worker threads for real-time progress bar streaming in the browser UI.

- **Cross-Environment & Filesystem Robustness (`config_load.py`, `web_gui.py`, `simulator_ui.html`)**:

  - Added case-insensitive file and directory fallback in `load_json_file` and `_resolve_workspace_path` to resolve Emscripten MEMFS case-sensitivity differences.

  - Added tactical and legendary dropdown fallback in `simulator_ui.html` when switching between Live (41 tacticals) and PTS (35 tacticals).

  - Sanitized empty and whitespace FQN strings in `config_load.py::load_complete_loadout` preventing `ValueError: WindowsPath('.') has an empty name`.

  - Upgraded `pyodide_client.js` fetch interceptor to return HTTP 400 with full stack trace on errors instead of masking them as HTTP 200.





### 12. Batch Verbosity String Suppression & Multi-Worker Pool Warm-up Gating - [DONE]

- **Worker Pool Warm-up Gating (`tools/web/pyodide_client.js`)**:

  - Implemented `ensureAllWorkersReady()` in `pyodide_client.js` to prevent race conditions where batch runs launched before secondary Web Workers finished booting.

  - Capped `targetPoolSize` to `Math.max(2, Math.min(hardwareCores, 8))` to prevent browser WebAssembly memory thrashing across excessive parallel runtimes.

  - Added live status updates to the Run button (`⏳ Warming Cores (N/8)...`) and header badge so batch iterations never start on a single worker while background instances are initializing.

- **Combat String Formatting Suppression in Batch Mode (`engine.py`, `setup.py`, `events.py`, `abilities.py`, `web_gui.py`, `tester.py`)**:

  - Added `verbose: bool = True` to `Simulation.__init__` and `prepare_simulation`.

  - Added `if getattr(sim, "verbose", True):` guards around all combat hit, cast, channel, tick, and buff expire `print()` formatting calls across `events.py` and `abilities.py`.

  - Passed `verbose=False` in `web_gui.py::_batch_worker_task` and `tester.py`, completely eliminating thousands of f-string allocations and virtual `/dev/null` file writes per simulation run in both CPython and WebAssembly.





### 13. Dynamic Unconstrained Core Scaling & In-Browser Core Selector - [DONE]

- **Unconstrained Core Detection**: Removed the arbitrary 8-core ceiling in `tools/web/pyodide_client.js`, allowing `navigator.hardwareConcurrency` to automatically provision all available physical/logical cores (e.g. 16, 24, 32) on high-end hardware.

- **In-Browser Core Selector UI (`pyodide_client.js`)**:

  - Added a `Cores: [ N (Max) ▾ ]` dropdown in the web dashboard header next to the backend badge.

  - Dynamically builds choices (`1`, `2`, `4`, `8`, `12`, `16`, `24`, `32`, `Max`) tailored to the user's specific CPU architecture.

  - Dynamically resizes the worker pool on demand: terminating surplus Web Workers to instantly reclaim browser RAM if reduced, or provisioning additional workers if increased.

  - Persists user preferences to `localStorage["swtor_wasm_cores"]` across browser sessions.

  - Enforces `ensureAllWorkersReady()` on whatever core count is currently selected before executing any Monte Carlo batch slices.





### 14. Minimal Backend Indicator Redesign (Option 5) - [DONE]

- Replaced the verbose `[BACKEND: Pyodide [WASM Multi-Core: N/N Cores]]` header badge with an ultra-compact status pill:

  - Desktop Native: `<span style="color:#3fb950;">●</span> Native` (green dot).

  - Browser WASM: `<span style="color:#58a6ff;">●</span> Web` (blue dot).

  - Background Warming: `<span style="color:#d29922;">●</span> Warming (N/Total)` (amber dot).

- Reduced badge padding (`2px 7px`), font size (`11px`), and letter spacing to cleanly match the header controls.

- Preserved full operational telemetry (thread count, execution model, OS process details) inside the mouseover `title` tooltip.





### 15. Custom File Importers & Dynamic In-Browser Storage - [DONE]

- **Custom File Import System (`simulator_ui.html`, `pyodide_client.js`, `sim_worker.js`, `web_gui.py`)**:

  - Added `📁 Import` buttons next to **Combat Rotation**, **Skill Tree Choices**, **Build Stat Preset**, and **Preset Config** (Header).

  - Client-side JSON schema validation on upload ensures only syntactically sound rotations, skill tree choices, and stat dictionaries are accepted.

  - Automatically groups dropdown items using distinct `<optgroup label="★ My Custom Files">` so custom uploads stand out from built-in presets.

  - Contextual `🗑️ Delete` button dynamically appears whenever a custom file is selected, allowing instant deletion.

- **Dual-Mode Persistence Architecture**:

  - **In-Browser WebAssembly**: Stores custom files in browser `localStorage["swtor_custom_files"]` and syncs them directly into Pyodide virtual MEMFS (`pyodide.FS.writeFile`) across all Web Workers upon initialization.

  - **Native Desktop Python**: Endpoints `/api/custom_file/import` and `/api/custom_file/delete` persist custom JSON files to disk in `data/rotations/custom/`, `data/Choices/custom/`, `data/builds/custom/`, and `data/run_config/custom/`.

  - Python's catalog recursive scanner (`base.rglob("*.json")`) automatically discovers and exposes custom subdirectories with zero changes to core engine loading logic.





### 16. Rotation Builder WebAssembly Connection & Dual-Mode Unification - [DONE]

- **WebAssembly Bridge Integration (`pyodide_bridge.py`)**:

  - Implemented dispatcher actions `GET_BUILDER_CATALOG`, `LOAD_BUILDER_RUN_CONFIG`, `LOAD_ROTATION`, `DISCOVER_LOADOUT`, `RUN_ROTATION_PREVIEW`, and `SAVE_ROTATION`.

  - Directly imported and invoked `data.rotation_builder` functions (`get_workspace_catalog`, `discover_loadout_catalog`, `normalize_rotation_steps`, `run_dry_run_preview`) within the Pyodide WebAssembly runtime.

- **Client-Side Interceptor Routing (`pyodide_client.js`)**:

  - Added fetch interceptors for `/api/launch_rotation_builder` (routes to `rotation_builder.html` in Web mode), `/api/catalog`, `/api/run_config`, `/api/rotation`, `/api/loadout`, and `/api/preview`.

  - Integrated `/api/rotation/save` with Pyodide virtual MEMFS and browser `localStorage["swtor_custom_files"]`, broadcasting saved rotations via `WRITE_VIRTUAL_FILE` across the entire Web Worker pool.

  - Automatically saves custom rotations to both `data/rotations/<class>/<spec>/<filename>` and `data/rotations/custom/<filename>`, ensuring newly created rotations immediately appear under `* My Custom Files` in the Combat Simulator dropdown.

- **Rotation Builder UI & Navigation (`rotation_builder_ui.html`, `simulator_ui.html`)**:

  - Added a `[ Combat Simulator ]` button in the Rotation Builder header to seamlessly switch back or focus the simulator tab.

  - Updated `populateExistingRotationsSelect()` to group custom rotations under `* My Custom Files`.

  - Added `data/__init__.py` to Pyodide asset packaging to support direct modular imports in browser WASM.





### 17. Named Window Pairing & Builder Single-Worker Optimization - [DONE]

- **Option A Named Window Pairing (`simulator_ui.html`, `rotation_builder_ui.html`, `pyodide_client.js`)**:

  - Assigned deterministic target names: `window.name = "swtor_sim"` for the Combat Simulator and `window.name = "swtor_builder"` for the Rotation Builder.

  - In `simulator_ui.html`, clicking "Rotation Builder" now targets `"swtor_builder"` via `window.open(url, "swtor_builder")`, reusing the existing tab rather than spawning duplicate tabs.

  - In `rotation_builder_ui.html`, clicking "Combat Simulator" now explicitly targets `"swtor_sim"` (`window.open(url, "swtor_sim")` / `target="swtor_sim"`), eliminating reliance on `window.opener.focus()` and preventing blocked navigation.

- **Dedicated Single-Worker Builder Acceleration (`pyodide_client.js`)**:

  - Detected `isBuilderPage` and clamped `targetPoolSize = 1` for the Rotation Builder, suppressing secondary worker initialization.

  - Eliminates the previous bottleneck where 16-32 Web Workers simultaneously downloaded and unpacked asset archives in parallel, resolving memory starvation on Worker 0 and allowing loadouts, gear, and abilities to load in 1-2 seconds.





### 18. New-Tab Window Navigation (`_blank`) - [DONE]

- **Removed Named-Window Targeting Reloads**:

  - Removed named window target pairing (`swtor_sim` / `swtor_builder`), which forced existing tabs to navigate and reload their entire document on click.

  - In `simulator_ui.html`, clicking "Rotation Builder" now opens a new tab via standard `window.open(data.url, "_blank")`.

  - In `rotation_builder_ui.html`, clicking "Combat Simulator" now opens a new tab via standard `target="_blank"`.

  - Existing tabs now keep their active state and memory intact without unwanted reloads.





### 19. Class Swap & Skill-Tree Choices Validation Fix - [DONE]

- **Robust Choices Decoding (`rotation_builder.py`)**:

  - Fixed `AttributeError: 'list' object has no attribute 'get'` triggered when switching classes.

  - Root cause: An old rotation file mistakenly located in `data/Choices/Specs/Hatred/Rotations/BasicMaliPS.json` was being indexed as a choices preset and loaded as a `list` instead of a `dict`.

  - Added strict dictionary type-checking in `discover_loadout_catalog`: if loaded choices content is a `list`, non-dictionary, or empty, it automatically defaults to an empty mapping `{}` and defaults skill-tree slots safely to `1`.

  - Filtered `get_workspace_catalog()` choices scanning to verify that indexed choice files are actual skill-tree mappings (excluding legacy rotations or stat builds).

- **Client Class Swap Reset (`rotation_builder_ui.html`)**:

  - In `onSpecChange()`, if no specific choice file matches the new class/spec, `choicesFileSelect` cleanly resets to empty `(Default Class Choices)` instead of retaining another class's choices.

  - Automatically clears old class-specific tacticals and legendary implants upon changing class/spec to prevent cross-class gear carryover.





### 20. Rotation Builder Save & PC Download Unification - [DONE]

- **Automatic Browser Download on Save (`rotation_builder_ui.html`)**:

  - In Web/WASM mode, clicking "Save Rotation" now both saves the rotation into the simulator catalog (`localStorage` and virtual MEMFS) AND immediately triggers an automatic browser download of the `.json` file to the user's PC (`Downloads` folder).

  - Clarified the button label to `💾 Save Rotation` and updated toast messages to state: `[OK] Saved to My Custom Files & downloaded <filename>`.

  - In desktop/native Python mode, continues writing directly to the repository's workspace disk (`data/rotations/<class>/<spec>/<filename>`).



### 21. Rotation Builder Download-Only Simplification - [DONE]

- **Removed In-App Rotation Saving (`rotation_builder_ui.html`)**:

  - Deprecated and removed in-app saving (`saveRotationToDisk`) and internal folder inputs (Class Folder / Spec Folder).

  - Streamlined the interface to a single, dedicated `⬇️ Download JSON` button that downloads the formatted rotation `.json` directly to the user's local PC.

  - Users can load downloaded rotations into the Combat Simulator anytime via the simulator's `📁 Import` button, or re-open them in the Rotation Builder via `Import File...`.

  - Rebuilt the complete Web WASM release in `dist/`.



### 22. Rotation Builder Save & Download Restoration - [DONE]

- **Restored In-App Saving Alongside Direct Download (`rotation_builder_ui.html`)**:

  - Re-enabled `💾 Save Rotation` to allow users to register custom rotations directly into `data/rotations/custom/` and browser storage for instant use in the simulator.

  - Retained `⬇️ Download` so users can also download `.json` files to disk whenever desired.

  - Verified cross-tab synchronization and Pyodide virtual memory hydration.

  - Rebuilt production bundle in `dist/`.



### 23. Worker Pool Ready-State Gating for File Deletions & Mutations - [DONE]

- **Fixed Unready Worker Rejection on Delete (`pyodide_client.js`)**:

  - In `/api/custom_file/delete`, `/api/custom_file/import`, and `/api/rotation/save`, virtual file mutations previously broadcasted to `state.workers` indiscriminately.

  - If secondary workers were still booting in the background, attempting to send `DELETE_VIRTUAL_FILE` to unready workers caused `Error: Pyodide Web Worker is not ready yet.` and triggered an alert popup even though the file was deleted from storage.

  - Filtered live worker mutations strictly to `state.workers.filter(w => w.isReady)`. Any secondary worker booting in the background automatically syncs current storage upon ready.

  - Cleaned up any legacy duplicate entries for the deleted file across persistent storage.

  - Rebuilt production bundle in `dist/`.



### 24. Save & Download Button UI Simplification - [DONE]

- **Independent Save & Download Actions (`rotation_builder_ui.html`)**:

  - Decoupled `saveRotationToDisk()` from downloading: clicking **Save** strictly saves into browser presets and virtual files without triggering an automatic file download.

  - Clicking **Download** strictly downloads the formatted `.json` file to the user's PC without modifying simulator presets.

  - Cleaned up button aesthetics: applied compact `.btn-sm` sizing, removed emoji icons, and simplified label to **Save** and **Download**.

  - Rebuilt production bundle in `dist/`.



### 25. Rotation Builder PTS (8.0) Environment Support - [DONE]

- **Added Dual Environment Toggle in Rotation Builder (`Live 7.9` vs `PTS 8.0`)**:

  - Added header environment toggle buttons in `tools/rotation_builder_ui.html` matching the Combat Simulator styling.

  - When PTS is selected, the Rotation Builder points to `data/extractor/pts/` (PTS disciplines, Level 85 enhanced blueprints such as `Assassinate+`, PTS gear, and PTS combat curves).

  - Updated `get_workspace_catalog`, `discover_loadout_catalog`, and `run_dry_run_preview` in `data/rotation_builder.py` and `pyodide_bridge.py` to accept `env` query/payload parameters.

  - In Web WASM mode, forwarded `env` in Pyodide client dispatch.

  - Rebuilt production bundle in `dist/`.



### 26. Web WASM Build Preset Selection Interceptor - [DONE]

- **Fixed `/api/build_stats` 404 in Browser WASM Mode (`pyodide_client.js`, `simulator_ui.html`)**:

  - In Section 3 ("Character Stats & Sheet"), selecting a preset from `Build Stat Preset` (`#buildSelect`) previously triggered a network fetch to `/api/build_stats` that was missing in Pyodide client request interception, resulting in a 404 failure and preventing inputs/sheet from updating.

  - Added `GET_BUILD_STATS` bridge action and intercepted `/api/build_stats` in `pyodide_client.js` with virtual memory and storage resolution.

  - Added instant catalog cache lookup directly in `simulator_ui.html` so selecting any preset build immediately updates the stat inputs and recalculates the live character sheet without latency.

  - Rebuilt production bundle in `dist/`.





### 27. Suppressed Multi-Core UI in Rotation Builder - [DONE]

- **Removed Cores Selector & Cleaned Header Badge (`tools/web/pyodide_client.js`)**:

  - In `updateCoreSelectorUI()`, added early return and cleanup when `isBuilderPage` is true: removes `#swtor-core-selector-container` so the multi-core dropdown is never shown in the Rotation Builder.

  - In `updateBackendBadge()`, adjusted tooltips and warming labels on the Rotation Builder to avoid referencing multi-core worker pool counts, keeping the discreet `Web` status badge clean.

  - Rebuilt production bundle in `dist/`.





### 28. Interactive Skill Tree Drawer in Combat Simulator - [DONE]

- **Added Visual 1/2/3 Choice Drawer to Simulator (`simulator_ui.html`, `web_gui.py`)**:

  - Upgraded `get_class_gear_options` in `web_gui.py` to compile human-readable `skill_tree` tier data (level, slot names, and ability types) matching the discipline.

  - Added an interactive `[Skill Tree]` toggle button and drawer inside Box 2 ("Discipline, Gear & Choices") on `simulator_ui.html`.

  - Clicking any tier option (Option 1, 2, or 3 across all 8 tiers) dynamically updates active talent selections, highlights choices in the drawer, syncs `#choicesPreviewBadge`, and passes `choices_override` directly to simulation batches.

  - Rebuilt production bundle in `dist/`.





### 29. Comprehensive Project Documentation & Inline Docstrings Suite - [DONE]

- **Multi-File Documentation Suite (`README.md`, `docs/`)**:

  - Rewrote root `README.md` with an accessible overview, quickstart workflows (Web GUI, CLI, Rotation Builder, Extractor, Pyodide Web Release), repository structure map, and documentation index.

  - Created `docs/user_guide.md` covering Web GUI usage, CLI flags, `run_config.json` schema, character stats (`data/builds/`), skill-tree choices (`data/choices/`), visual Rotation Builder & rotation JSON condition syntax, and auxiliary tools.

  - Rewrote `docs/architecture.md` with end-to-end Mermaid diagrams and detailed phase breakdowns (blueprint hydration, `prepare_simulation`, 7 raid dummy debuffs, `SimulationEngine` event loop, 11 discrete event types, action handlers, `ActiveEffect` stacking, `TriggerManager` proc bus, resource pools, and dual-runtime execution).

  - Created `docs/combat_math.md` documenting `Player.recalculate_stats`, class buffs & companion bonuses, diminishing returns (`calc_dr`), Alacrity/GCD rounding, `accuracy_roll`, `calculate_base_damage`, `handle_mitigation`, the 6 multiplicative damage buckets, and `calculate_crit`.

  - Created `docs/extractor_and_schemas.md` documenting the `.tor` MYP / GOM `.bkt` / `.stb` / FNV-1a 64-bit tag hash extraction pipeline and annotated JSON schemas for disciplines, abilities, talents, and combat curves.

  - Created `docs/developer_guide.md` covering `AGENTS.md` invariants, architectural routing, step-by-step extension workflows (stat IDs, action handlers, conditions, proc triggers, new disciplines), and testing protocols.

  - Updated `docs/rewrite.md` to archive the completed blueprint migration and link to the current documentation suite.

- **Inline Codebase Docstrings (`src/swtorsim/`, `src/extractor/`, `data/rotation_builder.py`)**:

  - Added module, class, and function/method docstrings across all 18 `src/swtorsim/` modules, all 30 `src/extractor/` modules, and `data/rotation_builder.py` while preserving strict CRLF (`\r\n`) line endings.



### 30. Mudkip Blue & Gill Orange Web UI Color Scheme - [DONE]

- **Updated Web UI Color Palette (`tools/simulator_ui.html`, `tools/rotation_builder_ui.html`, `tools/web/pyodide_client.js`)**:

  - Updated CSS custom properties (`:root`) and component color rules without altering any HTML structure, DOM elements, or layout geometry.

  - Applied Mudkip Body Blue (`--bg-panel: #58abdf`) to outer chrome (Header, Sidebar, and Navigation Tab Bars), Soft Blue (`--bg-base: #c2e4f6`) to the main workspace canvas, Crisp White (`--bg-card: #ffffff`) to inner metric/table/config boxes, and Mudkip Gill Orange (`--accent: #ff7818`, `#e65c00`) to primary CTAs, badges, active states, and DPS highlights.

  - Added `[data-theme="dark"]` Matte Mudkip Night CSS variable overrides (`--bg-base: #0e121a`, `--bg-panel: #141a24`, `--bg-card: #1c2331`, `--border: #263144`, `--accent: #ff7818`, `--cyan: #58abdf`) and a header theme toggle button (`#themeToggleBtn`) with `localStorage` persistence (`swtorsim_theme`) and cross-tab `storage` synchronization.

  - Rebuilt standalone web release bundle in `dist/` via `tools/build_web_release.py`.



### 31. Authoritative Loadout Proc Registry & Phantom Stride Activation Fix - [DONE]

- **Root Cause**:

  - In `BasicMaliPS.json`, `phantom_stride` steps are gated by `"proc_cooldown_above": {"name": "Bloodletting", "value": ...}`.

  - In extracted SWTOR GOM data, the internal lockout sub-effect for Bloodletting is named `"Bloodletting_3"` (`tag.abl.sith_inquisitor.bloodletting_lockout`), while the Rotation Builder UI normalizes it to `"Bloodletting"`.

  - Previously, `requirements.py :: check_proc_cooldown_above` only checked `eff.name == name`, which evaluated `"Bloodletting_3" == "Bloodletting"` as `False`, causing `remaining_cooldown` to always equal `0.0s` and preventing Phantom Stride from ever being cast.

- **Implementation**:

  - Added `build_proc_registry(loadout_blueprints)` in `src/swtorsim/setup.py` and `player.proc_registry` on `Player` (`src/swtorsim/entities.py`), using the exact blueprint proc classification logic from `data/rotation_builder.py` (`lockout_effect`, `trigger_icd`, `proc_buff`).

  - Added `TriggerManager.get_remaining_icd(source_fqn, current_time, caster)` in `src/swtorsim/triggers.py` to query active `interval_61` rate-limit lockouts on event-bus triggers.

  - Updated `check_proc_cooldown_above` in `src/swtorsim/requirements.py` to resolve canonical proc names against `caster.proc_registry` (looking up the exact mapped lockout effect `effect_name` or querying `sim.triggers.get_remaining_icd`), while preserving fallback lookup on `caster.procs` and `caster.effects` for custom fixtures.

  - Updated `ARCHITECTURE.md`, `docs/architecture.md`, `docs/user_guide.md`, and `docs/developer_guide.md`.

  - Rebuilt standalone web release bundle in `dist/` via `tools/build_web_release.py`.

- **Verification**:

  - BasicMaliPS simulations now cast Phantom Stride on cooldown when Bloodletting is on lockout (`1` cast in 1M HP runs at `9.80s`/`9.10s`; `4` casts in 6M HP 14gcd runs; `3` casts in 6M HP 13gcd runs).

  - Enhanced `tests/test_simulation_integration.py` (`test_06` and `test_07`) to assert `player.proc_registry` hydration, `Bloodletting_3` lockout evaluation, and end-to-end `Phantom Stride` execution; 15/15 integration and ability execution unit tests passing.





### 32. Trigger Re-entrancy Guard & Pre-Execution ICD Lockout (`src/swtorsim/triggers.py`) - [DONE]

- **Root Cause**:

  - When a triggered branch executed an instant damage action (e.g. Volatile Substance detonation triggered by Acid Blade periodic damage), `handle_damage_action` immediately called `hit_event.resolve(sim)`.

  - In `DamageHit.resolve`, `sim.triggers.dispatch('on_damage_taken')` fired synchronously during the hit.

  - In `TriggerManager.dispatch`, `sub['next_allowed_time']` was previously updated *after* `sub['ability'].execute_branch(...)` returned.

  - Because the re-entrant dispatch call occurred while the outer `execute_branch` was still resolving, `sub['next_allowed_time']` remained `0.0`. If the damage inherited a matching tag (e.g. `tag.abl.debuff.poison`), the subscriber immediately matched and executed itself again recursively, causing `RecursionError: maximum recursion depth exceeded`.

- **Implementation**:

  - In `src/swtorsim/triggers.py`, updated `TriggerManager.dispatch` to assign `sub['next_allowed_time'] = sim.current_time + effective_interval` immediately *before* executing the branch, locking the ICD against synchronous child actions. If the branch does not run (`not ran`), the lockout is rolled back.

  - Added an active execution flag `sub['is_executing'] = True` inside a `try...finally` block to protect subscribers against any zero-ICD re-entrancy.

  - Rebuilt standalone web release bundle via `tools/build_web_release.py`.

- **Verification**:

  - Verified Concealment Operative rotation with Level 39 Choice 2 (Best Defense / Crippling Slice) and `Recursion.json` runs cleanly without recursion errors, successfully detonating Volatile Substance once at `t = 1.86s` and casting Crippling Slice on GCD at `t = 2.70s`.

  - 15/15 integration and ability execution unit tests passing in `tests/test_simulation_integration.py` and `tests/test_ability_execution.py`.



## [Spec-Aware Rotations & Custom Hierarchy Refactor] - 2026-11-06



### Summary of Changes

- **Backend Catalog Discovery (`src/swtorsim/web_gui.py` & `data/rotation_builder.py`)**:

  - Implemented `_scan_rotations()` to extract authoritative `class`, `spec`, and `is_custom` properties for all discovered rotation files.

  - Discerned preset files (`data/rotations/<class>/<spec>/<name>.json`) from user custom files (`data/rotations/custom/<class>/<spec>/<name>.json`).

  - Added spec-aware folder targeting in `/api/custom_file/import` (`data/rotations/custom/<class>/<spec>/`).

  - Hardened `/api/custom_file/delete` to strictly reject paths outside `/custom/`.

- **Eliminated Dual-Write in Rotation Builder (`data/rotation_builder.py`)**:

  - Saving custom rotations via `/api/rotation/save` now saves strictly to `data/rotations/custom/<class_folder>/<spec_folder>/<filename>.json`.

  - Removed write operation into preset `data/rotations/<class_folder>/<spec_folder>/` folder, preventing duplicate entries and ghost presets.

- **Dynamic Spec-Aware WebUI Filtering (`tools/simulator_ui.html` & `tools/rotation_builder_ui.html`)**:

  - Added `getActiveSpecInfo()` to reliably parse class and discipline slugs from the active discipline selection.

  - Implemented `updateRotationOptionsForCurrentSpec()` to dynamically filter the Rotation dropdown on `#classSelect` and `#specSelect` changes:

    - Primary optgroups: `★ My Custom Files` (matching active spec) and `Preset Rotations` (matching active spec).

    - Secondary optgroups: Other disciplines placed at the bottom to avoid dropdown pollution while maintaining access.

    - Automatic fallback/selection of the active spec's standard preset when available.

  - Updated `setupFileImporter` to pass active `class_folder` and `spec_folder` on rotation import.

  - Preserved strict CRLF line endings across all files per Rule #6.

- **Web Release Bundler Isolation (`tools/bundle_pyodide_assets.py`)**:

  - Added `"custom"` to `EXCLUDE_PATTERNS` so that user/developer scratch files in `data/rotations/custom/`, `data/Choices/custom/`, `data/builds/custom/`, and `data/run_config/custom/` are strictly excluded from `dist/swtorsim_assets.zip`.

  - Promoted `BasicMaliPS PTS.json` to `data/rotations/assassin/hatred/` as an official built-in preset.



## [Unreleased] - 2026-11-06: Empirical Modifier Bucketing — Test 8 (Assailable Elemental & Susceptible Tech)

### Added / Verified

- **Test 8 Empirically Proven (`docs/modifier_bucketing_log.md`)**:

  - Tested **Target Elemental Type Vulnerability (*Assailable Elemental* `+7%` / GOM `370`)** and **Target Tech Channel Vulnerability (*Susceptible* `+5%` / GOM `388`)** using Innovative Ordnance Mercenary `Incendiary Missile` (`Burning` DoT tick).

  - Target: Operations Training Dummy with All Debuffs Module active.

  - Calculated exact additive prediction in `BUCKET_1`: $3,411.3242 \times (1.0 + 0.07 + 0.05) = \mathbf{3,820.68} \implies \mathbf{3,821}$.

  - Calculated multiplicative prediction: $3,411.3242 \times 1.07 \times 1.05 = \mathbf{3,832.62} \implies \mathbf{3,833}$.

  - Observed in-game hit: **`3,821`** (exact match to Option A).

  - Definitively established that `370` (*Assailable Elemental*) and `388` (*Susceptible Tech*) are **ADDITIVE in `BUCKET_1`** alongside Attacker Damage Done (`79`), Force Vulnerability (`386`), Melee Vulnerability (`384`), and Internal Vulnerability (`376`).

- **Codebase & Master Checklist Sync**:

  - Updated `_TARGET_DEBUFF_BUCKETS` in `src/swtorsim/combat_math_unbucketed.py` with `"channel_tech": BUCKET_1` and `"type_elemental": BUCKET_1`.

  - Checked off IDs `370` and `388` in `docs/modifier_bucketing_master_checklist.md`.

  - Enforced strict Windows CRLF line endings across all files per Rule 6.



## [Unreleased] - 2026-11-06: Empirical Modifier Bucketing — Test 9 (Marked Ranged Vulnerability)

### Added / Verified

- **Test 9 Empirically Proven (`docs/modifier_bucketing_log.md`)**:

  - Tested **Target Ranged Channel Vulnerability (*Marked* `+5%` / GOM `382`)** on Arsenal Mercenary using `Priming Shot` (`abl.bounty_hunter.skill.arsenal.priming_shot`) against the Operations Training Dummy with All Debuffs Module active (*Sundered* `-20%` armor, *Marked* `+5%` ranged vulnerability).

  - Verified Energy armor mitigation with *High Velocity Gas Cylinder* (`+35%` armor penetration $\implies 21.8697\%$ effective DR), *Target Tracking* (`+35%` ranged crit damage), *Advanced Targeting* (`+10%` crit damage proc on crit), and *Supercharge* stacks (`+0.1%` damage done per stack, `+1.0%` at 10 stacks).

  - At 10 stacks of *Supercharge* (`+11%` total caster `BUCKET_1` from *Ironsights* `+10%` + *Supercharge* `+1%`), Option A (Additive in `BUCKET_1`, $1.160	imes$) predicted **`18,245 – 20,153`** non-crit and **`36,480 – 40,294`** crit, whereas Option B (Multiplicative, $1.11 	imes 1.05 = 1.1655	imes$) predicted a strict minimum floor of **`18,331`** non-crit and **`36,653`** crit.

  - Observed in-game hits of **`18,261`** (non-crit) and **`36,604`** (crit) sit strictly below Option B's mathematical floor, definitively proving that **`382` (*Marked*) is ADDITIVE in `BUCKET_1`**.

- **Codebase & Master Checklist Sync**:

  - Locked `"channel_ranged": BUCKET_1` and `"382": (BUCKET_1, None)` in `src/swtorsim/combat_math_unbucketed.py`.

  - Checked off ID `382` in `docs/modifier_bucketing_master_checklist.md`.

  - Enforced strict Windows CRLF line endings across all modified files per Rule 6.





## [Unreleased] - 2026-11-06: Stack Modification Targeting & Tag Resolution Fix (`abilities.py`)

### Fixed

- **`handle_modify_stack_charge` Targeting Priority (`src/swtorsim/abilities.py`)**:

  - Fixed a critical precedence bug where an active `owner_effect_key` in the trigger context caused `(eff is None or getattr(eff, "is_expired", False)) and search_tags` to evaluate to `False`, silently bypassing explicit action `tags` (such as `tag.abl.sith_warrior.fury_stacks`).

  - Re-architected `handle_modify_stack_charge` to strictly follow 3-tier targeting priority:

    1. **Explicit Tag Search**: Searches `owner_entity`, `caster`, and `target` for active effects matching `search_tags`.

    2. **Explicit Ability Spec Search**: Resolves active effects matching `ints.ability_spec` (respecting `is_stem_matching_enabled()` per Rule #7).

    3. **Trigger Origin Fallback**: Defaults to `owner_key` on `owner_entity` only when no explicit tags or specs are defined.

  - Verified that Marauder **Frenzy** now immediately grants the full 30/30 stacks of `Fury`, enabling **Berserk** to pass requirements and successfully activate Ataru Berserk buff while properly dispelling the Fury stacks.

  - Enforced strict Windows CRLF line endings across all files per Rule #6.



- **Stack-Building Effect Accumulation (`src/swtorsim/entities.py`)**:

  - Fixed stack accumulation in `Entity.apply_effect` where effects without scaling stat modifiers (`scales_with_stack_charge == False`) were permanently clamped at 1 stack.

  - Added `can_accumulate_stacks = effect_instance.max_stacks > 1 and (effect_instance.scales_with_stacks or effect_instance.initial_stacks < effect_instance.max_stacks)` to properly distinguish stack-building buffs (`initial < max`) from charge-consuming buffs (`initial == max`).

  - Verified natural Fury accumulation on Marauder through rage spenders: gains +4 Fury per attack (+2 base + +2 from Short Fuse), cleanly accumulating to 30 stacks and enabling Berserk.



## [Unreleased] - 2026-11-06: WebUI Export / Import Config Class & Spec Preservation (simulator_ui.html, web_gui.py, pyodide_client.js, rotation_builder_ui.html)

### Added / Fixed

- **Class & Spec Preservation on Config Export / Save (tools/simulator_ui.html)**:

  - buildPayloadFromForm() and buildExportRunConfigObject() now explicitly capture class, class_name, spec, and spec_name from active dropdown selections or getActiveSpecInfo().

  - Added dedicated Export Config action button in the simulator header and Export .JSON in the Save/Export modal for immediate direct JSON download.

  - Automatically suggests clean, spec-aware filenames (e.g. assassin_hatred_config.json) when saving or exporting.

- **Robust Class & Discipline Resolution on Import (tools/simulator_ui.html, src/swtorsim/web_gui.py, tools/web/pyodide_client.js)**:

  - populateSpecsForClass(clsName, targetSpecPath, targetSpecName) now intelligently matches by targetSpecPath or falls back to targetSpecName, resolving discipline selections across different environments (Live vs PTS) or file paths.

  - setupFileImporter now unwraps nested { run_config: ... } / { config: ... } structures and permits schemas with class, class_name, spec, or spec_name.

  - load_run_config_bundle in src/swtorsim/web_gui.py extracts class_name and spec_name directly from the imported run config JSON and populates them into both bundle and raw_rc.

  - Endpoints /api/run_config/save and /api/custom_file/import ensure class and spec metadata are permanently persisted into saved/imported JSON files on disk.

  - In tools/web/pyodide_client.js, fixed /api/run_config/save to export payload.run_config directly without extraneous outer payload wrapper.

- **Standalone Web Release (dist/)**:

  - Rebuilt standalone Web release via build_web_release.py keeping dist/index.html and dist/pyodide_client.js in complete sync.

  - All unit tests and integration tests passing cleanly.

- **Case-Insensitive Class & Spec Select Matching on Import**:

  - Implemented setSelectValueCaseInsensitive() to ensure lowercase values from JSON configs (e.g. 'marauder', 'carnage') properly select uppercase DOM option elements (e.g. 'Marauder', 'Carnage').

  - Updated populateSpecsForClass() to perform case-insensitive key lookup in CATALOG.disciplines and match discipline filenames/slugs case-insensitively.

  - load_run_config_bundle now prefers canonical capitalized discipline blueprint names from gear_opts.

  - Rebuilt dist/ web release.



## [Unreleased] - 2026-11-06: Additive Alacrity Scaling for Stat 274 (`entities.py`)

### Fixed

- **Additive Alacrity Scaling for Stat 274 (`src/swtorsim/entities.py`)**:

  - Implemented `stat_cbt_instant_reduction_percentage` (`274`) as an additive Alacrity percentage buff across both `Player.calculate_gcd` and `Player.calculate_cooldown`.

  - Replaced the flawed multiplicative percentage reduction (`pct_mod -= val`) with `total_alacrity = gear_alacrity + alacrity_bonus`, aligning with SWTOR engine mechanics `time = base / (1.0 + total_alacrity)`.

  - Aligns simulated execution under Berserk with live StarParse combat logs (1.1s GCD and ~8.7s Ferocity cooldown) without artificial DPS inflation.

  - Rebuilt standalone web distribution (`dist/`).



## [Unreleased] - 2026-11-06: Off-Hand Scope Correction for Dual Wield Mastery (Stat 127) (`combat_math.py`, `combat_math_unbucketed.py`)

### Fixed

- **Off-Hand Attack Scoping for Stat 127 (`src/swtorsim/combat_math.py`, `src/swtorsim/combat_math_unbucketed.py`)**:

  - Corrected `STAT_cbt_dual_wield_damage_done_modifier_percentage` (`127`) from erroneously applying a universal x1.25 (+25%) damage multiplier across all hits (including main-hand melee and Force attacks like *Devastating Blast* and *Gore* whenever an off-hand was equipped).

  - Wired `hand = action_data.get("hand", "main")` into `handle_modifiers` and `handle_caster_buffs`, scoping Stat 127 strictly to attacks executed with the off-hand weapon (`hand == "off"`).

  - Scoped `STAT_cbt_dual_wield_accuracy_modifier_fixed` (`126`) in `accuracy_roll` strictly to off-hand attacks (`hand == "off"`).

  - Benchmarked simulated peak hits against live StarParse combat logs on 10M Operations Dummy, showing near 1:1 match across all abilities:

    - *Gore*: 53,123 dmg (Sim) vs 53,013 dmg (Live, 99.8% match)

    - *Dual Saber Throw*: 20,468 dmg (Sim) vs 20,283 dmg (Live, 99.1% match)

    - *Ravage*: 17,029 dmg (Sim) vs 17,264 dmg (Live, 98.6% match)

    - *Vicious Throw*: 91,101 dmg (Sim) vs 95,311 dmg (Live peak crit / 85,128 avg crit)

    - *Devastating Blast*: 79,498 dmg (Sim) vs 86,370 dmg (Live peak crit / 70,641 avg crit)



## [Unreleased] - 2026-11-07: Empirical Verification of Dual Wield Mastery Stat 127 as Additive Offhand Scalar (Test 10)

### Added / Verified

- **Empirical Proof: Dual Wield Mastery Stat 127 Modifies Base Offhand Weapon Scalar (`src/swtorsim/combat_math_unbucketed.py`, `docs/modifier_bucketing_log.md`)**:

  - Empirically verified `STAT_cbt_dual_wield_damage_done_modifier_percentage` (`127`) on Level 80 Carnage Marauder using `Assault` (`abl.flurry.sith_warrior.assault_optimize`) against Operations Training Dummy with Sundered (-20% armor) and Beat Down (+5% melee channel vuln).

  - Observed live in-game offhand hit of **`965`** (alongside MH Strike 1 of `2,208`, MH Flurry 1 crit of `*4,033`, and MH Flurry 2 of `2,215`).

  - Disproved Option A (additive in `BUCKET_1` on 30% base, max possible `857`) and Option B (multiplicative on 30% base, max possible `865`).

  - Proved Option C: Stat 127 is an additive increase directly to the base offhand weapon scalar: `offhand_ratio = 0.30 + val = 0.30 + 0.25 = 0.55` (55%), yielding expected post-mitigation range of `846 – 1,269` which perfectly contains observed hit `965` at an ~28% weapon roll.

  - Implemented in `src/swtorsim/combat_math_unbucketed.py` (`dual_wield_damage_modifier` in `calculate_base_damage` and `handle_caster_buffs`).

  - Logged Test 10 in `docs/modifier_bucketing_log.md` and marked `127` in `docs/modifier_bucketing_master_checklist.md`.



## [Unreleased] - 2026-11-07: Empirical Verification of Target State Bleeding Stat 221 as BUCKET_5 (Test 11)

### Added / Verified

- **Empirical Proof: Target State Bleeding Stat 221 Forms Multiplicative Layer BUCKET_5 (`src/swtorsim/combat_math_unbucketed.py`, `docs/modifier_bucketing_log.md`)**:

  - Empirically verified `STAT_cbt_damage_done_if_target_bleeding_modifier_percentage` (`221`) via *Bloodbath* (+25% damage to *Sweeping Slash* while target is bleeding) on Level 80 Vengeance Juggernaut against Operations Training Dummy with Sundered (-20% armor), Beat Down (+5% melee channel vuln), and Overwhelmed (+10% AoE vuln).

  - Observed clean baseline hit of `8,205` with no bleed active (matching theoretical floor `8,201 – 8,806`).

  - Observed hits while `Bleeding (Shatter)` was active: `10,892` non-crit and `17,757` / `18,102` crits.

  - Disproved Option A (additive in `BUCKET_1`), whose theoretical non-crit ceiling is strictly `10,704` and crit ceiling is strictly `17,700` (`10,892 > 10,704` by 188 points; `18,102 > 17,700` by 402 points).

  - Proved Option B: Stat 221 forms an independent multiplicative conditional bucket (**`BUCKET_5`**), multiplying against `BUCKET_1` (Damage Done/Vulnerabilities) and `BUCKET_2` (AoE Vulnerability) by exactly `1.250000x` (`1.59500x` total multiplier).

  - Locked `BUCKET_5 = "bucket_5"` and routed `221` and `STAT_cbt_damage_done_if_target_bleeding_modifier_percentage` to `BUCKET_5` in `src/swtorsim/combat_math_unbucketed.py`.

  - Logged Test 11 in `docs/modifier_bucketing_log.md` and marked `221` in `docs/modifier_bucketing_master_checklist.md`.

## [Unreleased] - 2026-11-07: Empirical Verification of Caster Type Dealt Scale Energy / Kinetic Stat 395/397 in BUCKET_1 (Test 12)

### Added / Verified

- **Empirical Proof: Caster Type Dealt Scale Energy/Kinetic Pools Additively in BUCKET_1 (`src/swtorsim/combat_math_unbucketed.py`, `docs/modifier_bucketing_log.md`)**:

  - Empirically verified `stat_cbt_damage_dealt_scale_type_energy_modifier_percentage` (`395`) and `kinetic` (`397`) via *High Energy Gas Cylinder* (+7% Energy/Kinetic damage dealt) on Level 80 Advanced Prototype Powertech using `Magnetic Blast` against Operations Training Dummy with all debuffs module active.

  - Active modifiers in BUCKET_1: Power Bracer (+10%), Shock Trooper (+10%), Susceptible Tech (+5%), and HEGC (+7%).

  - Observed live StarParse combat logs: Non-crits `14,783`, `14,921`, `15,014`, `15,107`, `15,118`, `15,217`, `15,271`; Crits `*26,895`, `*27,096`, `*27,423`, `*27,538`.

  - Disproved Option B (separate multiplicative bucket): Option B's theoretical floor is strictly `15,079.0`. Hits `14,783`, `14,921`, and `15,014` are mathematically impossible under Option B.

  - Proved Option A: Stat 395 and 397 pool additively in `BUCKET_1` (`1.3200x` multiplier), perfectly encompassing all crits within expected range `26,788 – 28,072`.

  - Routed `395` and `397` to `BUCKET_1` in `src/swtorsim/combat_math_unbucketed.py`.



## [Unreleased] - 2026-11-07: Empirical Re-Verification of Target State Bleeding Stat 221 on Advanced Prototype Powertech (Test 13)

### Added / Verified

- **Empirical Proof: Target State Bleeding Stat 221 Multiplies as BUCKET_5 with 100.00% Exact Integer Precision (`docs/modifier_bucketing_log.md`, `docs/modifier_bucketing_master_checklist.md`)**:

  - Empirically tested `STAT_cbt_damage_done_if_target_bleeding_modifier_percentage` (`221`) via *Blood Tracker* (+3% damage to bleeding targets) on Level 80 Advanced Prototype Powertech using `Bleeding (Retractable Blade)` (zero variance, Internal damage bypassing armor).

  - Pre-test predictions for single bleed tick: Option A (additive +30%) = `3,578` non-crit / `6,441` crit; Option B (multiplicative BUCKET_5, 1.27 * 1.03 = 1.3081x) = `3,601` (`3,600.8`) non-crit / `6,482` (`6,481.7`) crit.

  - Observed in-game hits: Non-crit tick **`3,601`**, Crit tick **`6,482`** — achieving 100.00% exact integer match to the single unit.

  - Formally locked `221` as verified independent multiplicative layer `BUCKET_5` across both Sith Warrior (Test 11) and Bounty Hunter (Test 13).



## 2026-11-07 — Remove Redundant `TRAINING_DUMMY_ARMOR_DEBUFF_PATH` Constant
- **`src/swtorsim/run_config.py`**: Removed the redundant hardcoded `TRAINING_DUMMY_ARMOR_DEBUFF_PATH` constant in favor of the environment-aware helper `get_training_dummy_armor_debuff_path(env)`.
- **`src/swtorsim/config_load.py`**: Updated top-level imports and `load_training_dummy_armor_debuff()` fallback to call `get_training_dummy_armor_debuff_path()` directly, eliminating duplicate inner imports and ensuring default debuff loading respects the active environment (`live` vs. `pts`).
- **Legacy DebuffModule Cleanup (`data/DebuffModule.json`, `src/swtorsim/config_load.py`, `tools/bundle_pyodide_assets.py`)**: Removed the unused legacy `data/DebuffModule.json` file, dead `load_permanent_effects_from_dict` / `load_permanent_effects_from_json` loaders in `config_load.py`, and its entry in `bundle_pyodide_assets.py`.


## 2026-11-07 — Symmetric `data/extractor/live/` and `data/extractor/pts/` Directory Layout
- **Filesystem Layout (`data/extractor/`)**: Moved Live extracted game data (`parsed/`, `disciplines/`, `extracted/`, `combat_curves.json`, `adrenals.json`, `gear_abilities_talents.json`, `relics.json`) into `data/extractor/live/` as a symmetric peer to `data/extractor/pts/`, while keeping shared Jedipedia caches (`hashes.bin`, `gom.js`, `fnv1a64.js`) at `data/extractor/`.
- **Extractor & Engine Routing (`src/extractor/config.py`, `src/swtorsim/settings.py`, `src/swtorsim/run_config.py`, `src/swtorsim/combat_curves.py`, `src/swtorsim/class_buffs.py`)**:
  - Updated `get_extractor_data_dir()` to return `Path("data/extractor/live")` for `"live"` and `Path("data/extractor/pts")` for `"pts"`.
  - Added `resolve_env_extractor_path(path_str, env)` in `run_config.py` to cleanly map between `data/extractor/live/` and `data/extractor/pts/` (while maintaining backwards compatibility with legacy `data/extractor/disciplines/` paths).
- **Web GUI, Rotation Builder, & WebAssembly Release (`src/swtorsim/web_gui.py`, `data/rotation_builder.py`, `tools/bundle_pyodide_assets.py`, `tools/simulator_ui.html`, `tools/rotation_builder_ui.html`)**: Replaced asymmetric ternary path branches with `get_extractor_data_dir(env)`, `get_disciplines_dir(env)`, `get_gear_path(env)`, `get_relics_path(env)`, and `resolve_env_extractor_path()`, and rebuilt `dist/swtorsim_assets.zip`.
- **Extractor Launcher Asset Source Selection (`run_extractor.py`, `extract_data.bat`)**: Added interactive and CLI support (`--source {steam,launcher,custom}`) for choosing between preset **Steam** (`C:\Program Files (x86)\Steam\steamapps\common\Star Wars - The Old Republic[\ - PTS]\Assets`), preset **Launcher** (`C:\Program Files (x86)\Electronic Arts\BioWare\Star Wars - The Old Republic[\ - PTS]\Assets`), and **Custom** user-entered asset directories, with automatic quote stripping and `\Assets` subfolder detection.


## 2026-11-09 — Fix GOM Weapon Mode Bitmask Evaluation in TriggerManager
- **`src/swtorsim/triggers.py`**:
  - Corrected `weapon_mode: 3` wildcard trigger evaluation so it strictly requires a weapon attack (`ctx_weapon_mode != 0`, matching Mainhand `1` or Offhand `2`).
  - Periodic damage and non-weapon attacks (`weapon_mode = 0`, such as *Corrosive Dart* DoT ticks) are now correctly rejected by `weapon_mode: 3` triggers (e.g. *Lazer Focus*, *Combustible Gas Cylinder*).
- **`src/swtorsim/metrics.py`**:
  - Rounded `end_time` and `duration` in `finalize_stalls` to 4 decimal places to prevent floating-point rounding mismatches in deadlock test assertions.
- **`tests/test_ability_execution.py`**:
  - Added `test_weapon_mode_wildcard_trigger_rejects_periodic_dots` unit test confirming that `weapon_mode: 3` subscribers reject periodic DoT ticks (`weapon_mode: 0`) and trigger on direct weapon attacks (`weapon_mode > 0`).

## 2026-11-09 -- Fix Rotation Builder Web Startup & Save State Regression
- **`tools/rotation_builder_ui.html`**:
  - **Neutral Startup State**: Removed hardcoded automatic loading of the Assassin class, Hatred discipline, and `BasicMaliPS.json` rotation on initial page load. Added neutral placeholder options (`-- Select Class --` and `-- Select Discipline --`) to class and discipline select elements.
  - **Save State Preservation**: Updated `saveRotationToDisk()` to call `loadWorkspaceCatalog(false, data.path)`, preventing the catalog refresh from wiping user selections or resetting `rotationSteps`.
  - **State-Preserving Catalog Refresh**: Refactored `loadWorkspaceCatalog(isInitial, preferredSavedPath)` to snapshot active selections (class, discipline, gear choices, tacticals, implants, relics, filename) and restore them without re-initializing the workspace or overwriting `rotationSteps`.
  - **Save Validation Guard**: Added an explicit check in `saveRotationToDisk()` requiring a valid active class and discipline selection before persisting rotation files.
  - **Clean Empty UI Prompts**: Added contextual empty state messages in the ability palette and rotation health linter when no class or discipline has been chosen yet.
- **`dist/rotation_builder.html`**:
  - Rebuilt static web distribution via `tools/build_web_release.py` to sync all builder UI improvements to browser / Pyodide deployment.

## 2026-11-09 -- Strict Rotation Dropdown Filtering in Builder and Simulator
- **`tools/rotation_builder_ui.html` (`populateExistingRotationsSelect`)**:
  - Eliminated cross-class and foreign-discipline clutter (`★ Custom Files (Other Disciplines)` and `Presets (Other Disciplines)` optgroups).
  - When a class and discipline are selected, the rotation dropdown now strictly filters and displays only custom and preset rotations belonging to that specific class and discipline.
  - Added an informative placeholder if no class has been chosen yet (`-- Select a Class to view rotations --`) or if no rotations exist for the selected discipline (`(No rotations found for <spec>)`).
- **`tools/simulator_ui.html` (`updateRotationOptionsForCurrentSpec`)**:
  - Applied the identical strict filtering logic to the combat simulator's rotation dropdown, removing foreign-discipline and cross-class rotation clutter.
- **`dist/rotation_builder.html` & `dist/index.html`**:
  - Recompiled both static web entrypoints via `tools/build_web_release.py`.

## 2026-11-09 -- Clean Slate Simulator Startup & Direct Inline Skill Tree Choices (Proposal A)
- **`src/swtorsim/run_config.py` & `src/swtorsim/config_load.py`**:
  - Enhanced `RunConfig` to support `choices: dict[str, int]` directly embedded in the configuration object, eliminating mandatory external `choices_path` file references while retaining backward-compatibility for legacy configs.
  - Updated `load_run_config()`, `validate_run_config()`, and `load_from_run_config()` to prioritize inline choices.
- **`data/run_config/*.json`**:
  - Converted `hatred_14gcd.json`, `hatred_13gcd.json`, and `hatred_14gcd_pts.json` to embed active skill tree choices directly inline, rendering them fully self-contained.
- **`tools/simulator_ui.html`**:
  - **Clean Slate on First Load (Option 1)**: Eliminated automatic preloading of `hatred_14gcd` on initial visit. Dropdowns start on `-- Select Class --`, `-- Select Discipline --`, and `-- Load from Run Config --`. Gear, stats, and rotations start clean, and the **Simulate** button is disabled with an explanatory tooltip until a valid spec and rotation are chosen.
  - **Inline Skill Tree Choices (Proposal A)**: Removed `<select id="choicesSelect">`, `importChoicesBtn`, and `deleteChoicesBtn`. Skill tree choices are now managed directly in memory via `CURRENT_CHOICES` and interactive buttons in the Skill Tree drawer (`#skillTreeRows`), with the live summary badge rendered next to the header.
- **`tools/rotation_builder_ui.html`**:
  - Removed the legacy `choicesFileSelect` dropdown and event handlers, routing choices directly to `currentLoadout.choices` and the interactive skill tree drawer.
- **`dist/index.html` & `dist/rotation_builder.html`**:
  - Rebuilt static web bundle and runtime assets (`dist/swtorsim_assets.zip`) via `tools/build_web_release.py`.
## 2026-11-09 -- Interactive Combat Debugger & Visual Replay Suite (Option A)
- **`src/swtorsim/debug/tracer.py` (`CombatTracer`)**:
  - Implemented comprehensive combat trace telemetry collector capturing initial loadouts, event timelines, candidate rotation trees, hit math audits, buff lifecycles, and resource curves.
  - **Effective Post-Buff Derived Stats**: Traced attributes from `player.stats` calculated post-initialization (after applying all baseline passives, class buffs, and hidden bonuses) rather than querying unpopulated raw GOM keys. Mastery, Power, Force/Tech Power, Critical Chance %, Critical Multiplier %, Alacrity %, Accuracy %, Weapon Damage, and Bonus Damage now accurately display effective values.
  - **Gear & Tree Telemetry**: Extracted Tactical item, Legendary Implants, Relics, full 8-tier Skill Tree (L23-L73) with selected option indices, and rotation sequence rules.
- **`src/swtorsim/debug/html_reporter.py`**:
  - Built an offline, zero-dependency standalone HTML dashboard with embedded SVG timeline, Scrubber HUD, and 7 tabs:
    1. *Interactive Timeline*: Visual track with zoom/pan and event inspector drawer.
    2. *Initial Character & Loadout*: Tactical, Legendary Implants, and Relics showcase cards, post-buff Derived Combat Attributes, target debuffs, active roster, and searchable passives directory.
    3. *Skill Tree & Choices*: 8-tier visual discipline tree showing options 1/2/3 and highlighting the selected talent in green.
    4. *Rotation Sequence*: Complete ordered rotation profile with candidate pools and conditions.
    5. *Live Rotation Decisions*: Step-by-step evaluator log explaining why abilities were picked or rejected.
    6. *Hit Math Auditor*: Complete mechanical breakdown of each damage hit (raw, formula, critical multiplier, defense, armor).
    7. *Event Log*: Chronological combat log with color-coded badges and search filter.
- **`src/swtorsim/config_load.py` & `src/swtorsim/run_config.py`**:
  - Made path resolution root-aware so relative config and discipline paths resolve against `PROJECT_ROOT` even when commands are run from `tools/` or other subdirectories.
- **`tools/debug_sim.py` & `main.py`**:
  - Created dedicated CLI command runner (`.\tools\pyclean.exe tools/debug_sim.py <config> [--hp] [--duration] [--output] [--json] [--no-browser]`) and added `--debug` / `--html-out` flags to `main.py`.
- **`tests/test_extracted_load.py`**:
  - Removed obsolete `saw_requires_tag` assertion from legacy parser schema, restoring a 100% pass rate across the full 59-test suite.

## 2026-11-10 -- Fix Channel Cleanup for Entry Hit on Recast & Preserve Independent Duration Debuffs
- **`src/swtorsim/abilities.py` (`cleanup_channel_effects`)**:
  - Fixed an issue where channel entry-hit effects (such as `Penetrating Blasts_1`, which has `duration: 0.0` but `is_passive: True`) were bypassed by channel cleanup due to `or getattr(eff_inst, "is_passive", False)`.
  - Because `Penetrating Blasts_1` persisted in `target.effects`, subsequent casts of Penetrating Blasts did not re-trigger `on_apply` damage, causing every recast to deal 5 hits instead of 6 hits (~1,400 DPS loss across 34 casts).
  - Streamlined the retention condition to `if getattr(eff_inst, "duration", 0.0) > 0.0: continue`, which removes 0-duration channel entry effects while retaining independent duration debuffs/buffs (e.g. `Sundered (Physical)` with 45.0s duration, including permanent dummy debuffs).
- **`tests/test_simulation_integration.py` (`test_29_channel_effects_cleanup_retains_entry_hit_on_subsequent_casts`)**:
  - Added unit test asserting that successive casts of Penetrating Blasts trigger their full entry hit + channel ticks (6 hits per cast, 12 hits total across 2 casts) and verified proper channel effect cleanup.
- **Verification**:
  - All 80/80 unit tests pass via `.\tools\pyclean.exe -m unittest discover -s tests`.
  - Benchmarked against user parse (`test.json`): restored DPS from 32,110.7 to 33,515.3 (204 PB hits, matching baseline `88fdede` 33,511.5 DPS).

## 2026-11-11 -- Time-Driven Pre-Combat Phase, Tactical Swaps & Builder Support
- **`src/swtorsim/events.py`**:
  - Replaced the old `PreCombatEvent` step chain with `PreCombatRunner` (+ thin `PreCombatEvent` resume event). Steps run in order on the sim clock: `{"ability"}` (optional `target`, `wait_for_cooldown`, `max_wait`), `{"swap_tactical"}` (optional `keep_timed_effects`, default true), `{"wait": seconds}`. Failed casts are skipped with `[WARN]` and logged on `runner.skipped`; 300s safety cap.
  - Added `schedule_next_decision`, the single hand-off used by `CastFinishEvent`, `ChannelTickEvent` and the channel-cancel path in `abilities.py :: _start_channel`. While pre-combat is active it resumes the runner instead of scheduling `PlayerReady`, so channels always run every tick, casts finish, and the rotation never starts mid-sequence (previously both a `PreCombatEvent` and a `PlayerReady` chain ran after each pre-combat cast/channel, and the next step was timed from `activation.duration`, which could clip a channel's last tick).
  - `PlayerReady.resolve` is a no-op while pre-combat is active.
- **`src/swtorsim/setup.py`**:
  - Added `swap_tactical(player, fqn, sim, keep_timed_effects=True)`: instant, off-GCD, zero-cost. Unequips the old tactical (passive registration, permanent effects + their trigger subscriptions, proc registry) while keeping timed effects it already produced unless told otherwise, then equips the new one with the same pass-1/pass-2 flow as loadout setup and recalculates stats/charges.
  - Added `validate_tactical_for_class` / `prepare_tactical_swaps`: swap targets are validated (tactical prefix, class keywords or generic) and preloaded into `player.gear_library` at setup; invalid targets raise `ValueError`.
  - Pass 1 passive registration factored into `_register_passive_blueprint` (behavior unchanged). Swaps after combat starts are rejected (out-of-combat only).
- **`src/swtorsim/entities.py` (`Player.__init__`)**: added `tactical_fqn`, `starting_tactical_fqn`, `gear_library`, `pre_combat`.
- **`src/swtorsim/run_config.py` (`normalize_pre_combat`)**: keeps `swap_tactical` and `wait` steps (previously silently dropped).
- **`src/swtorsim/engine.py`**: pre-combat time no longer counts toward fight duration (`_stop_time`: unbounded while pre-combat runs, hard cap 600s; `duration` after the first hit, or after pre-combat end if no hit yet). Added `run_until(absolute_time)` for raw-clock stepping.
- **`src/swtorsim/debug/tracer.py` & `html_reporter.py`**: clock model A -- all reported times are relative to T0 (first damage), pre-combat events are negative. Added `record_tactical_swap`, summary `t_start`/`pre_combat_end`/`tactical_swaps`/`combat_start_raw`; report duration/DPS/APM use combat time. Timeline shows a shaded PRE-PULL region, PULL marker and tactical swap markers; event log tags pre-pull rows; tactical card lists swaps; new Pre-Pull KPI.
- **Rotation builder (`data/rotation_builder.py`, `tools/rotation_builder_ui.html`, `src/swtorsim/pyodide_bridge.py`, `tools/web/pyodide_client.js`)**:
  - New `normalize_pre_combat_steps`, `build_rotation_file_data`, `class_tactical_fqns`. Loading returns `pre_combat`; saving writes `{"pre_combat", "sequence"}` when pre-combat steps exist (bare array otherwise), in local and web mode.
  - UI: Pre-Combat editor panel above the timeline (Ability / Tactical Swap / Wait rows, reorder, target, wait-if-not-ready, keep-timed-buffs, "tactical at pull"); import/Raw JSON/copy/download handle the wrapper format.
  - Dry-run preview runs the pre-combat sequence, returns `combat_time` (relative to the pull), `phase`, `tactical_swaps`, `pre_combat_skipped`, `pre_combat_duration`, `final_tactical`; the preview table shows pre-pull rows, swaps and skipped steps.
- **Tests**: `tests/test_precast.py` adds `PreCombatRunnerTests` (channel runs every tick before next step, no rotation evaluation during pre-combat / single loop, wait step + fight clock from first hit, wait_for_cooldown vs skip, swap rejected in combat, pre-pull swap recorded with negative tracer time). `test_pre_combat_buff_staging_and_stealth_break` now steps with `run_until(0.1)` because `run_timed` no longer stops inside pre-combat. `tests/test_tactical_swap.py` and `tests/test_builder_pre_combat.py` now import and run.
- **Verification**: 100 run, 99 pass, 1 fail -- `test_tactical_swap.test_force_camouflage_hidden_power_swap_persists_across_damage`: the swap correctly keeps `Force Camouflage_6` (expires 25.0s), but an orphaned listener of Force Camouflage `:2` (replaced by `:3` through the `is_by_tag` branch of `Entity.apply_effect`, which pops without unsubscribing) fires `remove_effect` at the first hit (16.1s); its owner effect is gone, so the `handle_buff_remove_action` fallback removes every effect of that ability. Pre-existing, not changed here.
- **DPS (20 seeds, 42+i, `Tester.execute_single_worker_task`)**: `hatred_14gcd` 31062.11 -> 31062.11; `carnage_14gcd` 23377.07 -> 23377.07 (no pre-combat: unchanged). Annihilation + `Annihilation_Rotation.json` (pre-combat with swaps; ad-hoc config): 0.00 -> 39.03 (previously the rotation never acted; now it acts but rage-starves -- rotation has no builder).
- Catalog tool `tools/catalog_game_data.py` is missing; catalog not updated.

## 2026-11-11 -- Fix Orphaned Triggers on is_by_tag Replacement & Over-Broad remove_effect Fallback
- **`src/swtorsim/entities.py` (`Entity.apply_effect`, new `Entity._drop_replaced_effect`)**: an effect superseded through the `is_by_tag` branch (`nr_occurances == 1`) was dropped with a bare `self.effects.pop`, leaving its trigger subscriptions live. It is now removed via `_drop_replaced_effect`, which unsubscribes its triggers, logs the removal to tracker/tracer, and recalculates stats if it carried modifiers. The instance is still not marked expired so the replacement keeps inheriting its stacks/expiry. Its `on_pre_remove` branches are still not run (unchanged).
- **`src/swtorsim/abilities.py` (`handle_buff_remove_action`)**: `remove_effect` with an `owner_effect_key` whose effect is already gone is now a no-op; the ability-wide sweep only runs when there is no owner context at all.
- **Root case**: Force Camouflage `:3` replaced `:2` by tag (`tag.abl.buff.stealth`); `:2`'s orphaned `on_damage_dealt` `remove_effect` fired at the first hit and the fallback stripped Hidden Power (`Force Camouflage_6`).
- **Tests**: `tests/test_tactical_swap.py` adds `ByTagReplacementCleanupTests` (`test_by_tag_replaced_effect_loses_its_triggers`, `test_remove_effect_with_vanished_owner_is_noop`); `test_force_camouflage_hidden_power_swap_persists_across_damage` now passes. Full suite: 102 run, 102 pass.
- **DPS (20 seeds, 42+i)**: `hatred_14gcd` 31062.11 -> 31062.11; `carnage_14gcd` 23377.07 -> 23377.07; Annihilation + `Annihilation_Rotation.json` (ad-hoc config) 39.03 -> 369.17 (Hidden Power rage now delivered; rotation still rage-starved, no builder).

## Debugger: optional-step rotation decisions
- **Fix**: `rotation.py :: OptionalAbilityStep.evaluate` now records `step_type="optional"` entries via `tracer.record_rotation_evaluation` (cast, or skipped with reason) when a tracer is attached; early/busy retries are not logged. Behaviour without a tracer is unchanged.
- **Verification**: `debug_sim.py carnage_14gcd -d 30` shows optional decisions (Frenzy cast etc.). Test suite: 102 run, same 2 pre-existing failures in `test_tactical_swap.ByTagReplacementCleanupTests` before and after. No new test added.

## Test hardening: ByTagReplacementCleanupTests
- `tests/test_tactical_swap.py`: pinned build to tracked `L80_14gcd_red.json` (was first-alphabetical glob, which picked up the untracked marauder build and shifted timing); replaced fixed `run_until(15.01)` with `_run_until_effect` (steps until `force_camouflage:3` is active, clear setup message on failure); no-op removal test now asserts the active effect set is unchanged. Skip guard includes the build file. Full suite: 102 OK.

## 2026-11-11 -- Pre-Combat Conditional Waits & Fight-Start (Pull) Gate
- **`src/swtorsim/events.py` (`PreCombatRunner`)**:
  - New step `{"wait_until": rules, "max_wait": s}`: holds the sequence (polling every `CONDITION_POLL_INTERVAL` = 0.1s) until the rotation-style rules pass via `requirements.py :: validate_all`; after `max_wait` (default 60s) it is skipped with `[WARN]` and logged on `runner.skipped`.
  - New `pull_conditions` / `pull_max_wait` gate: after the last step the runner holds the fight start until the rules pass (`runner.pull_gate_start`, `runner.pull_time`). If still false after `pull_max_wait` (default 60s) the run fails with the new `PullConditionsNotMetError`. If combat already started during pre-combat the gate is ignored with `[WARN]`. A runner is created when there are steps or pull conditions.
- **`src/swtorsim/setup.py`**: `prepare_simulation(..., pull_conditions=None, pull_max_wait=None)`; also read from rotation file wrapper keys `pull_conditions` / `pull_max_wait`. New `validate_pre_combat_rules` rejects unknown condition keys in `wait_until` steps and pull conditions at setup (`ValueError`).
- **`src/swtorsim/run_config.py` (`normalize_pre_combat`)**: keeps `wait_until` steps.
- **Rotation builder** (`data/rotation_builder.py`, `tools/rotation_builder_ui.html`, `src/swtorsim/pyodide_bridge.py`, `tools/web/pyodide_client.js`):
  - New `normalize_pull_gate`; `build_rotation_file_data(steps, pre_combat, pull_conditions, pull_max_wait)` writes the wrapper when either pre-combat steps or pull conditions exist; load/save (local and web mode) carry `pull_conditions` / `pull_max_wait`; dry-run preview passes them and returns `pull_gate_wait`; an unmet gate surfaces as a preview error.
  - UI: `+ Wait Until` pre-combat step and a "Fight starts when" box, both edited with the existing condition modal (`openRuleModal` gained a `scope` of rotation / pre / pull); per-step and pull max-wait inputs; preview summary shows "Pull gate held".
- **Tests**: `tests/test_precast.py` `WaitUntilAndPullGateTests` (7: wait_until holds until cooldown ready, wait_until timeout skip, pull gate delays first hit, pull gate from rotation wrapper, gate without steps, unmet gate raises `PullConditionsNotMetError`, unknown rule keys rejected); `tests/test_builder_pre_combat.py` `BuilderPullGateTests` (4). Full suite: 113 run, 113 pass.
- **DPS (20 seeds, 42+i)**: `hatred_14gcd` 31062.11 -> 31062.11; `carnage_14gcd` 23377.07 -> 23377.07 (no wait_until / pull gate: unchanged). Annihilation ad-hoc config not comparable: `Annihilation_Rotation.json` and `src/swtorsim/rotation.py` were edited outside this change in the meantime (now 1030.54).
- Run configs (`RunConfig`) do not carry `pull_conditions`; they come from the rotation file or the `prepare_simulation` argument.

## 2026-11-11 -- Reject Unknown Pre-Combat Steps Instead of Dropping Them
- **`src/swtorsim/run_config.py` (`normalize_pre_combat`)**: any step it cannot interpret now raises `ValueError` naming the step position and the supported kinds (unknown dict keys, empty ability / tactical, non-numeric or <= 0 `wait` / `max_wait`, non-object `wait_until`, unsupported types). Previously such steps were silently dropped -- e.g. a `wait_until` step sent to a simulator process started before `wait_until` existed simply vanished, pulling early. The error reaches the builder (load / dry-run preview error), `prepare_simulation`, and run configs. `{"wait": 0}` is now an error instead of being ignored.
- **Tests**: `tests/test_precast.py :: test_normalize_pre_combat_rejects_unknown_or_invalid_steps` (9 invalid cases + `prepare_simulation` refusal). Full suite: 114 run, 114 pass. All dict-format rotation files and run configs in `data/` still normalize.
- **DPS (20 seeds, 42+i)**: `hatred_14gcd` 31062.11 -> 31062.11; `carnage_14gcd` 23377.07 -> 23377.07.

## Cancel a running batch
- **Feature**: Combat Simulator shows a Cancel button during BATCH runs. UI: `tools/simulator_ui.html` (`cancelSimulation`, `cancelSimBtn`; `{"cancelled": true}` response resets status to Cancelled without adding to run history).
- **Native backend**: `web_gui.py` adds `SimulationCancelled`, `request_simulation_cancel`, `POST /api/simulate_cancel`. The parallel path now submits 1%-sized chunks via `apply_async` (`_run_task_chunk`) and polls, so cancel terminates the pool (rebuilt next batch); the in-process path checks per run.
- **WASM backend**: `tools/web/pyodide_client.js :: cancelActiveSimulation` terminates all workers (Python cannot be interrupted cooperatively), rejects pending requests and boots a fresh primary worker; secondary cores respawn. Not exercised in a browser (needs the dist asset bundle); JS parse-checked only. `dist/` was not rebuilt (`tools/build_web_release.py`).
- **Tests**: `tests/test_batch_cancel.py` (sequential cancel, real-pool cancel, stale-cancel clearing, normal completion). Verified over HTTP and in the UI against the native server. `carnage_14gcd` BATCH 300 iterations seed 42: mean DPS 23434.2 before and after. Full suite: 118 OK.

## Rotation Builder: skill tree order
- `tools/rotation_builder_ui.html :: renderSkillTreeDrawer` now lists levels highest-first (L73 -> L23), matching `simulator_ui.html`. Checked in browser with Marauder. `dist/` not rebuilt.

## Rotation Builder launcher hardening
- `web_gui.py :: ensure_rotation_builder_running` reuses the default port only if it serves the Rotation Builder page (`_is_rotation_builder`, matched by page title); otherwise occupied ports are skipped (probed first, since Windows SO_REUSEADDR lets bind succeed on a busy port). Fixes the Rotation Builder button opening an unrelated server on 8765. Test: `tests/test_rotation_builder_launch.py`. Full suite OK.

## 2026-11-11 -- Fight-Relative Times in All Outputs (0.00 = First Damage)
- **`src/swtorsim/engine.py`**: display-only offset (internal clock unchanged). New `Simulation.time_origin()` (first damage, else pre-combat end, else 0), `relative_time()`, `log()` / `flush_log()`, and module helper `sim_log(sim, message)`. Verbose console lines are stamped relative to T0; lines emitted before the first damage are buffered and printed with negative times once combat starts (or at the end of `run_timed`).
- **Console logs** (`abilities.py`, `events.py`, `setup.py`, `engine.py`): all 16 time-stamped `print` sites now go through `sim_log` (uniform `[x.xxs]` format). The two "interrupted channel/cast" lines were printed even with `verbose=False`; they are now verbose-only.
- **Combat Simulator (`src/swtorsim/web_gui.py`, `tools/simulator_ui.html`)**: single-run combat log, stall/deadlock texts, stall events, buff windows and execute-phase start are fight-relative; new `pre_combat_duration` field; buff uptime counts only the in-fight part of each window (pre-pull time no longer inflates uptime %); Gantt bars clip pre-pull parts; combat log tags pre-pull rows.
- **Execute-phase duration fix** (pre-existing): `tester.py` (Monte Carlo worker) and `web_gui.py` (batch worker and single run) subtracted the raw `execute_start_time` from the fight-relative elapsed time, mis-sizing the execute phase whenever the first damage was not at t=0 (always with pre-combat). Now raw end minus raw start. Affects execute-phase DPS/duration only; overall DPS unchanged.
- Builder preview and HTML debug report were already fight-relative (unchanged).
- **Tests**: `tests/test_precast.py` `FightRelativeTimeOutputTests` (console lines `[-2.00s]` before `[0.00s]` first hit; simulator single run: relative log times, `pre_combat_duration`, uptime <= fight duration). Full suite: 121 run, 121 pass.
- **DPS (20 seeds, 42+i)**: `hatred_14gcd` 31062.11 -> 31062.11; `carnage_14gcd` 23377.07 -> 23377.07.

## Rotation Builder: Visual Map tab + pop-out Cast Timeline window
- **Visual Map tab** (`tools/rotation_builder_ui.html`, right panel, `renderVisualMapHtml`): one card per executable step (type chip, name, priority-ordered ability icons, compact rule badges with the full rule text as tooltip, End-of-Opener divider, "loops back to step N"). After a dry-run it shows casts per step and per pool entry; steps that never fired are flagged red and unused entries greyed. Counts hide when the rotation is edited after the run (stale check against a JSON snapshot taken at run time). Clicking a step scrolls/flashes its editor card.
- **Cast Timeline window** (new `tools/rotation_timeline_ui.html`, served at `/timeline` and `/timeline.html` by `data/rotation_builder.py`; opened by "Open Cast Timeline" in the Visual Map and Dry-Run Sim tabs): lanes for passes through the sequence, step index, GCD casts (icons), off-GCD casts, the 10 most frequent buffs, and resource with dashed lines at every energy threshold used by a rule; pre-pull region, tactical swaps, gaps longer than one GCD, zoom, hover details, per-step entry counts. Builder and window sync over BroadcastChannel `swtorsim-cast-timeline` (dry-run state, stale flag, selected step both ways); theme follows `swtorsim_theme`.
- Dry-run `step_index` counts executable steps only (`Rotation.build_steps` skips `loop_anchor`); both views map it the same way. Display-only: no engine, dry-run payload or combat math changes.
- Data limits shown in the UI: casts are credited to the first pool entry with that ability (the dry-run doesn't record which entry matched); buffs are sampled at casts and capped at 6 per cast; GCD length is inferred from cast spacing; resource is sampled after each cast.
- `tools/build_web_release.py` copies the page to `dist/timeline.html`. `dist/` not rebuilt.
- **Tests**: `tests/test_rotation_timeline_window.py` (route serves the page, `/` still serves the builder, channel name and message types agree on both sides, map tab wired, loop_anchor-skipping index mapping). Checked in browser on `hatred_14gcd` (20 steps, 25 casts, 5 steps never fired; selection and stale banner sync both ways, dark theme follows). Full suite: 127 run, 127 pass. Not damage-affecting.

## Cast Timeline: cast and channel bars
- **Dry-run cast log** (`data/rotation_builder.py :: run_dry_run_preview`): each cast now also carries `activation` (`instant`/`cast`/`channel`), `gcd` (the GCD it actually triggered, read from `next_gcd`), `busy` (scaled cast time / channel duration), `end_time` / `combat_end_time`, `clipped`, and for channels `ticks`, `ticks_total`, `tick_interval` (from the `ActiveChannel`). Cast time is read with the same `calculate_cast_time` call `Ability.cast` makes, before the cast; nothing is recomputed or changed. An activation counts as cut short when the next successful cast lands while it is still running, or when a channel finishes itself before its last tick. The wrapper now forwards extra `cast()` arguments (e.g. `allow_clip`). Display-only: dry-run DPS unchanged (`hatred_14gcd` 30 s: 28339.9 before and after).
- **Cast Timeline** (`tools/rotation_timeline_ui.html`): the GCD square keeps the real GCD width; a cast or channel shows as a strip along the square's bottom edge, and any part running past the GCD continues as a bar after the square (cast = blue, labelled with its time; channel = violet with tick lines, labelled ticks done/total); cut-short activations end in a red marker. Idle shading now starts only when both the GCD and the activation are done, so long casts/channels no longer look idle. Stats show the real GCD, idle time, cast/channel counts and a cut-short count; the tooltip shows cast time, channel ticks and the real GCD. Older payloads without these fields fall back to the previous inferred-GCD view.
- **Tests**: `tests/test_rotation_timeline_window.py :: DryRunActivationTimingTests` (Sniper Marksmanship: casts and channels present, tick count x interval = channel duration, no GCD cast starts before the previous activation or GCD ends; Hatred: all instant). Cut-short rendering checked in the browser with injected data only; no current rotation clips (the rotation never casts with `allow_clip`). Full suite: 130 run, 130 pass.

## Cast Timeline: cleaner cast row
- `tools/rotation_timeline_ui.html :: draw` (display only). Each activation is one shape: a fixed-size rounded icon tile with the cast or channel bar running out of it at the same height and corner radius (previously a GCD-width box, a 4 px strip inside it and a shorter inset bar after it).
- Channels are drawn as one segment per tick (2 px gaps when there is room). A cut-short cast or channel keeps its planned length: landed ticks solid, lost ticks as a dashed outline, red notch where it stopped, "landed/total" label in the last landed tick when it fits. Complete channels are unlabelled (the segments show the count); casts show their cast time when it fits.
- The Step row is gone; the step number is a corner badge on each icon, coloured by step type (priority / optional / fixed / pre-combat). Off-GCD icons use the same tile style, left-aligned to their cast time. Cast and channel use one blue family (`--cast`, `--channel` with matching `--*-ink` text colours, light and dark); buff bars are softer.
- Icons are rounded with CSS `clip-path: inset(0 round 4px)`; an SVG `clipPath` with `objectBoundingBox` units hid the images in Chromium.
- Checked in browser (light and dark) on `sniper_marksmanship_config_test` (casts + channels; cut-short drawing with injected data) and `hatred_14gcd` (instants only). Full suite: 130 run, 130 pass.

## Cast Timeline: continuous channels, off-GCD marker back
- `tools/rotation_timeline_ui.html :: draw`: channels are one continuous bar again (no per-tick segments), with a faint red line at each tick (`t + k * tick_interval`, k = 1..ticks_total; lines behind the icon are skipped; lost ticks of a cut-short channel are fainter). Cut-short label ("3/5") is centred in the part that ran.
- The amber off-GCD marker is back: a line through the GCD row at the off-GCD cast time down to its icon, drawn on top of GCD icons and bars. Legend updated.
- Checked in browser on `sniper_marksmanship_config_test` (cut-short with injected data). Full suite: 130 run, 130 pass.

## Cast Timeline in the Combat Simulator
- **Shared recorder**: new `src/swtorsim/cast_timeline.py` (`CastTimelineRecorder`, `rotation_steps_of`, `ability_name_to_slug`). The dry-run cast wrapper moved out of `data/rotation_builder.py :: run_dry_run_preview` into it unchanged (builder re-exports `ability_name_to_slug`). Display only; it reads engine state and never changes the sim.
- **Simulator single run** (`src/swtorsim/web_gui.py :: _run_single_test_detailed`): installs the recorder after the combat-log wrapper and returns `cast_timeline` = casts (same row format as the dry-run), rotation steps, `icons`/`names`/`slugs` (icons from ability blueprints), exact `buff_windows` for the 10 player buffs with the most uptime, and `tactical_swaps`. BATCH runs are untouched. The simulator server also serves `/timeline` and `/timeline.html`.
- **Simulator UI** (`tools/simulator_ui.html`): "Cast Timeline" button next to the tabs (enabled when the shown result is a TEST run, including runs picked from Run History) opens `timeline.html?source=sim`; the shown result is pushed over BroadcastChannel `swtorsim-cast-timeline-sim`.
- **Timeline page** (`tools/rotation_timeline_ui.html`): `?source=sim` selects the `-sim` channel and simulator wording (the builder keeps the unsuffixed channel; both pages share an origin in `dist/`). Buff lanes use exact windows when the source sends them, else the per-cast samples.
- **DPS** (single run, seed 42, with vs without the recorder): `hatred_14gcd` 31000.2 / 31000.2; `carnage_14gcd` 22740.4 / 22740.4; `sniper_marksmanship_config_test` 28896.2 / 28896.2.
- **Observation, not changed**: in the Sniper single run (346 s) Penetrating Blasts (step 21, execute phase) ends itself after 1-2 of 5 ticks five times (at 223, 242, 273, 315, 334 s) with no cast interrupting it, and the next cast follows 0.7-3.4 s later. The timeline shows these as cut short.
- **Tests**: `tests/test_rotation_timeline_window.py` (`SimulatorCastTimelineTests`: payload fields, casts match combat-log casts, simulator server serves the page; channel contract now covers the `-sim` channel). Checked in browser against the simulator server. Full suite: 133 run, 133 pass.

## Rotation Map: pop-out window, horizontal, opener on its own lane
- The Visual Map tab in the builder's right panel is replaced by a "Visual Map" button that opens new `tools/rotation_map_ui.html` (served at `/map` and `/map.html` by `data/rotation_builder.py`; copied to `dist/map.html` by `tools/build_web_release.py`).
- Layout: steps run left to right. Steps before the End of Opener anchor sit on an "Opener" lane, the rest on a "Loop" lane that ends with "back to step N". Priority entries stack top to bottom inside each step card with rule badges and cast counts.
- Clicking a step header opens that step in the editor (expanding it if collapsed); clicking an ability also flashes its pool row (`pool-row-<step>-<row>`). Selection also reaches the Cast Timeline window, and timeline selections highlight the step in the map.
- Builder (`tools/rotation_builder_ui.html`): `vizMapPayload`, `vizRuleList`, `openVisualMapWindow`, BroadcastChannel `swtorsim-rotation-map` (messages: `hello`/`goto` in, `state`/`select` out). The map follows every rotation edit and dry-run. Removed `renderVisualMapHtml`, `vizRuleBadges` and the `.vmap-*` CSS.
- Tests: `tests/test_rotation_timeline_window.py` (map route, map channel contract, button wiring). Full suite passes. Not yet checked in a browser.

## Rotation Map: off-GCD steps below the line
- `tools/rotation_map_ui.html :: laneHtml`: steps whose abilities are all off the GCD (builder `vizMapPayload` now sends `offGcd`) leave the main line. Each run of them hangs just below the arrow between the GCD steps around it, in smaller dashed amber cards, joined to the arrow by an amber dot and dashed line. Clicking them still opens the step / pool row in the editor. Legend updated.
- Checked in the browser on `hatred_14gcd` (Recklessness steps 6, 8, 12 drop below the line; a temporary End of Opener anchor showed the Opener and Loop lanes, including an off-GCD step at the start of the loop). Map clicks flash the right editor card and pool row. This also covers the previously unchecked Rotation Map window.

## Simulator: Import Rotation Builder Files
- `tools/simulator_ui.html`: the rotation importer now accepts the Rotation Builder wrapper format (`{"pre_combat", "pull_conditions", "pull_max_wait", "sequence"}`) through the new `validateRotationFile`. Before, it only accepted a bare array or `steps` / `rotation` / `priority`, so builder files with pre-combat steps were rejected.
- A rotation file picked with the Run Config importer is now imported as a rotation (`isRotationFileShape`) instead of failing with "Run Config must specify class/spec...". Run configs that have their own `pre_combat` list still import as run configs, because any class/spec/path key marks a run config.
- Checked in the browser pane: a builder wrapper file and a bare step array are accepted; a run config with `pre_combat` stays a run config; an empty `sequence` with no pre-combat steps is rejected. The full test suite passes (no Python changes). The deployed `dist/` bundle needs a rebuild (`tools/build_web_release.py`) to include this.

## Rotation Map: no dry-run counts
- The Rotation Map now shows only the rotation's structure, and looks the same before and after a 30s preview. Dry-run results (cast counts, "never" steps, greyed-out abilities, stale note) duplicated the Cast Timeline, so they were removed from the map.
- Builder (`tools/rotation_builder_ui.html`): `vizMapPayload` no longer sends `count`, `hasCounts`, `hasRun`, `stale` or `duration`; removed `vizCastCounts` and `vizSlugOf`. The dry-run no longer re-broadcasts the map.
- Map (`tools/rotation_map_ui.html`): `stepHtml` and `render` drop the count badges, dead/unused styling and run notes, plus their CSS.
- Checked in the browser on `hatred_14gcd`: the map's HTML is identical before and after a dry-run, and clicking an off-GCD ability still opens step 6 in the editor. Full suite: 135 tests pass.

## Rotation: Loop-Only "Always Weave" List
- New optional top-level `weave` list in rotation files (`{"weave": [{"ability_id", "rules", "lead_time"?}], "sequence": [...]}`) for off-GCD abilities that should be used on cooldown. Each entry is tried like an `optional` step before every sequence step from the `loop_anchor` on; the opener is not affected. Files without `weave` behave exactly as before.
- `src/swtorsim/rotation.py`: `Rotation.build_weave`, `Rotation.pending_weave_step`; `evaluate` and `get_next_lead_time` use the pending weave entry before the current step (`weave_pos` resets when the step resolves). Entries are `OptionalAbilityStep` objects, so rules, lead time, clipping and tracing follow the optional-step code unchanged. No combat math touched.
- `src/swtorsim/cast_timeline.py`: weave casts are recorded with `phase: "weave"`, `step_label: "Weave"` and the `step_index` of the step they fired before.
- `data/rotation_builder.py`: `normalize_weave_steps`; `build_rotation_file_data(..., weave=)`; `/api/rotation` returns `weave`; `/api/rotation/save` and `run_dry_run_preview` accept it. `src/swtorsim/pyodide_bridge.py` mirrors load / save.
- `tools/rotation_builder_ui.html`: "Always Weave (loop only)" panel under Pre-Combat (ability, conditions through the rule modal with scope `weave`, lead time, priority order); included in save, raw JSON, dry-run and stale detection; the dry-run table shows `Weave (before #N)`.
- `tools/rotation_map_ui.html`: weave abilities are listed once in a strip above the Loop lane. `tools/rotation_timeline_ui.html`: weave casts carry a `W` badge, are not counted as casts of a step, and are not selectable as a step.
- Example: `data/rotations/custom/sniper/marksmanship/marksmanshipv2_sub30_crouch_weave.json` is `marksmanshipv2_sub30_crouch.json` with the 8 hand-placed unconditional `laze_target` optionals in the loop replaced by one weave entry (30 -> 22 steps).
- Tests: new `tests/test_rotation_weave.py` (9 tests: loop-only firing order, parity with hand-placed optional steps, non-blocking skip, lead time, file round trip, normaliser, dry-run parity and `weave` phase rows). Full suite: 144 pass (135 before).
- DPS (`sniper_marksmanship_config_test.json` loadout, seeds 1-20, 300s each): hand-placed `marksmanshipv2_sub30_crouch.json` 33751.41 before and after; weave file 33751.41 (identical per seed). The config's own rotation is unchanged at 17952.00.
- Checked in the browser pane on the Sniper loadout: panel renders and edits, dry-run marks the Laze Target cast as weave, map strip and timeline badge show. The deployed `dist/` bundle needs a rebuild (`tools/build_web_release.py`) to include this. Catalog tool is still missing, so no catalog update.

## Engine: Single PlayerReady Chain, Histogram Always Drawn, log_damage Fallback Removed
- **Duplicate `PlayerReady` chains** (`src/swtorsim/events.py`): every cast or channel finish called `schedule_next_decision` while the `PlayerReady` scheduled at cast start was still polling every 0.1s, and neither chain ever ended, so each timed cast or channel added a permanent chain. New `_decision_generation`; `schedule_next_decision` starts a new generation per hand-off and `PlayerReady` carries it (`generation` argument, defaults to the player's live generation). A `PlayerReady` from an older generation returns without evaluating; the live chain's own reschedules (wait for GCD, 0.1s poll) keep its generation, so cancelled casts and channels are still picked up by the poll. No combat math touched.
- **Behaviour note**: an off-GCD optional step is no longer fired early by a stray chain; it always casts at next GCD minus lead time, as it already did in fights without casts or channels. `tests/test_optional_lead_time.py :: test_optional_off_gcd_waits_for_active_channel_and_does_not_skip` relied on a second `PlayerReady` at the same instant and now expects 2.80s (3.20s GCD - 0.4s default lead) instead of 1.80s; it still asserts the cast is not skipped.
- **Histogram** (`src/swtorsim/tester.py :: produce_monte_carlo_report`): `_plot_dps_histogram` was inside the execute-phase block, so no histogram was saved when the fight never reached the execute phase. Dedented.
- **`log_damage` fallback** (`src/swtorsim/events.py :: ApplyDamageLand.resolve`): removed the `except TypeError` retry without keyword arguments. `Metrics.log_damage` accepts `attack_type` / `damage_type`, and a real `TypeError` raised after `total_damage` was updated would have been retried and counted twice.
- Tests: new `tests/test_decision_chain.py` (4 tests: second hand-off supersedes the first chain, superseded `PlayerReady` is a no-op, directly built `PlayerReady` joins the live chain, histogram drawn without an execute phase). Full suite: 148 pass (144 before).
- DPS, seeds 42 / 43 / 44, identical before and after on every run (damage and fight length too): `hatred_14gcd` 31000.17 / 30595.40 / 31680.07; `carnage_14gcd` 22740.44 / 22924.71 / 22965.19; `sniper_marksmanship_config_test` 28896.21 / 4682.60 / 4970.60; `annitest` 3341.47 / 37011.33 / 35337.29.
- Speed: `sniper_marksmanship_config_test` seed 42 resolves 1,492 `PlayerReady` events instead of 65,541 (4.5s -> 1.2s); seeds 43 and 44, which stall, go from about 36s to about 1s. Configs without casts or channels are unchanged. Catalog tool is still missing, so no catalog update.

## Engine: Faster Trigger Dispatch
- `src/swtorsim/triggers.py :: TriggerManager.dispatch` scanned every caster effect and modifier twice per listener (stat 229 rate limit, stat 228 proc chance) and rebuilt the listener's tag set, before any filter ran. Now the pure filters (actor, excluded tags, bools, required tags, crit result, spec / damage type / spell type / weapon mode) run first, and the rate-limit and proc-chance steps follow for surviving listeners only.
- New `_collect_trigger_mods(caster)` gathers the caster's active 228 / 229 modifiers once, in effect order; `dispatch` reuses the result across listeners and drops it after every `execute_branch`, since a branch can apply, remove or restack effects. `subscribe` precomputes `all_tags` (trigger tags + owning effect tags).
- No behaviour change: the same listeners fire in the same order, modifier values are summed in the same order, and the random draw is still the last check (so the draw count is unchanged). The stat 228 value handling is untouched. No combat math touched.
- Tests: new `tests/test_trigger_dispatch.py` (5 tests: rate limit lockout, 229 modifier shortening it, 228 modifier matched on listener tags, effect added by an earlier listener seen by later ones in the same dispatch, filtered listener draws no random number). Full suite: 153 pass (148 before).
- Same-seed check, seeds 42 / 43 / 44 on `hatred_14gcd`, `carnage_14gcd`, `sniper_marksmanship_config_test`, `annitest`: every damage event (ability, amount, crit, time), the event count and the RNG state after the run are identical before and after, so DPS is unchanged (seed 42: 31000.17 / 22740.44 / 28896.21 / 3341.47).
- Speed (seed 42, non-verbose): `hatred_14gcd` 0.58s -> 0.43s, `carnage_14gcd` 1.01s -> 0.65s, `sniper_marksmanship_config_test` 0.87s -> 0.58s, `annitest` 0.68s -> 0.56s. Catalog tool is still missing, so no catalog update.

## Engine: Cheaper Cost and Max-Charge Lookups in can_cast
- `Ability.can_cast` calls `Player.calculate_ability_max_charges` (via `apply_charge_modifiers`) and `Player.calculate_resource_cost` for every candidate ability, and each one built the stack-scaled modifier list of every effect on the player to look for stats that almost no effect carries.
- `src/swtorsim/effects.py`: new `ActiveEffect.modifier_stats()` returns the set of stat ids (as strings) on the effect's modifiers, cached per modifiers list and rebuilt if the list is swapped or resized. Stack scaling never changes a modifier's stat, so the set does not depend on stacks.
- `src/swtorsim/entities.py`: new `_effect_has_stat`, `_MAX_CHARGES_STATS`, `_RESOURCE_COST_STATS`. The two functions skip an effect when its stat set has none of the stats they look for; effects that are kept go through the unchanged loop, and effect objects without `modifier_stats` are always scanned. Neither function is in the frozen combat-math scope; the frozen `calculate_*` functions and `recalculate_stats` are untouched.
- No behaviour change: only effects that could not contribute are skipped, and the rest are visited in the same order.
- Tests: new `tests/test_cost_charge_lookup.py` (8 tests: cost with flat, percent and stack-scaled modifiers, expired / untargeted effects ignored, effects without a stat set still scanned, max charges with and without a matching modifier, stat set following the modifier list, equality unaffected). Full suite: 161 pass (153 before).
- Same-seed check, seeds 42 / 43 / 44 on `hatred_14gcd`, `carnage_14gcd`, `sniper_marksmanship_config_test`, `annitest`: every damage event, the event count and the RNG state after the run are identical before and after, so DPS is unchanged (seed 42: 31000.17 / 22740.44 / 28896.21 / 3341.47).
- Speed is a small gain (seed 42, best of 9): time inside `can_cast` 0.070s -> 0.049s on `carnage_14gcd` and 0.076s -> 0.058s on `sniper_marksmanship_config_test`, about 3-5% of the run; `hatred_14gcd` unchanged. The large `can_cast` cost seen earlier came from the duplicate `PlayerReady` chains, already fixed. Catalog tool is still missing, so no catalog update.

## Engine: Unsubscribe Touches Only the Owner's Listener Lists
- `src/swtorsim/triggers.py :: TriggerManager.unsubscribe` rebuilt the listener list of every event on every call, and it is called on every effect apply, refresh and expiry, mostly for effects that have no triggers at all. New `_owner_events` (owner id -> events it has listeners on), filled by `subscribe`; `unsubscribe` returns at once for an owner with no listeners and otherwise rebuilds only that owner's event lists.
- No behaviour change: the same listeners are removed and the order of the remaining ones is kept.
- Tests: two added to `tests/test_trigger_dispatch.py` (only that owner removed with order kept, owner can re-subscribe after unsubscribe). Full suite: 163 pass (161 before).
- Same-seed check, seeds 42 / 43 / 44 on `hatred_14gcd`, `carnage_14gcd`, `sniper_marksmanship_config_test`, `annitest`: every damage event, the event count and the RNG state after the run are identical before and after, so DPS is unchanged (seed 42: 31000.17 / 22740.44 / 28896.21 / 3341.47).
- Speed is a small gain (seed 42, best of 9): time inside `unsubscribe` 0.0057s -> 0.0009s on `hatred_14gcd`, 0.0140s -> 0.0032s on `carnage_14gcd`, 0.0070s -> 0.0014s on `sniper_marksmanship_config_test`, 0.0065s -> 0.0012s on `annitest`; about 1-2% of the run. Catalog tool is still missing, so no catalog update.

## Engine: Stat 228 Proc-Chance Bonus Without a Magnitude Heuristic
- `src/swtorsim/triggers.py :: TriggerManager.dispatch` added stat 228 (`STAT_eff_trigger_proc_chance_percent_modifier_fixed`) to a trigger's proc chance with `val * 100 if abs(val) <= 1.0 else val`, a magnitude guess that rule 2 forbids. It now always adds `value * 100`: the stat is a fraction (0.3 = +30 points) and `proc_chance_percent` is on a 0-100 scale. These modifiers are `stat_mod_type` 1, so `is_percent` is False and cannot be used to pick the scale.
- Data check: every stat 228 value in the parsed live and PTS data is a fraction at or below 1.0 (0.05 Superheated Gas / Plasma; 0.25 Sorcerer tactical `dmg_sust_01`; 0.3 Massacre, Blade Rush, Mental Alacrity, Polarity Shift; 0.5 Battle Readiness, Overcharge Saber; 0.8 PTS Zen / Berserk Ataru buffs), so no existing value changes. A future value above 1.0 is now read as a fraction instead of as points.
- Tests: two added to `tests/test_trigger_dispatch.py` (0.3 on a 70 base always fires with no random draw; 1.5 on a 0 base always fires). Full suite: 165 pass (163 before).
- Same-seed check, seeds 42 / 43 / 44 on `hatred_14gcd`, `carnage_14gcd` (uses Massacre's 0.3), `sniper_marksmanship_config_test`, `annitest`: every damage event, the event count and the RNG state after the run are identical before and after, so DPS is unchanged (seed 42: 31000.17 / 22740.44 / 28896.21 / 3341.47).

## Rotation: Lead-Time Preview Evaluates Pool Rules With the Simulation
- `src/swtorsim/rotation.py :: Rotation.get_next_lead_time` previews the next step to decide whether to wake the player early for an off-GCD ability. For a priority block it walks the pool and checks each option's rules, but it called `validate_all` without the simulation. Clock-based rules then misbehaved: `ability_cooldown_under` / `ability_cooldown_above` raised `AttributeError` (`sim.current_time` on `None`), and `proc_cooldown_above` used time 0 or skipped the trigger lockout lookup, so it could preview a different answer than the real evaluation.
- `get_next_lead_time` and `src/swtorsim/entities.py :: Player.get_next_action_time` take an optional `sim`; `src/swtorsim/events.py :: schedule_next_decision` passes it. The preview now uses the same evaluator and arguments as `PriorityBlockStep.evaluate`. Fixed, optional and weave steps were never affected (the preview does not check their rules). No combat math touched.
- Tests: new `tests/test_lead_time_preview.py` (4 tests: `ability_cooldown_above` in a pool previews against the clock instead of raising, `proc_cooldown_above` reads the trigger lockout, `get_next_action_time` and `schedule_next_decision` pass the sim through). Full suite: 169 pass (165 before).
- Same-seed check, seeds 42 / 43 / 44 on `hatred_14gcd`, `carnage_14gcd`, `sniper_marksmanship_config_test`, `annitest`: every damage event, the event count and the RNG state after the run are identical before and after, so DPS is unchanged (seed 42: 31000.17 / 22740.44 / 28896.21 / 3341.47). No rotation file under `data/rotations` has a clock-based rule inside a priority pool, so no existing rotation changes.

## Conditions: entity_has_effect Ignores Expired Effects
- `src/swtorsim/requirements.py :: entity_has_effect` did not skip effects flagged `is_expired`, unlike `get_entity_effect_stacks`, and read 0 stacks as 1. An effect that had just lost its last stack therefore still counted as present until it was removed. The only such gap is in `abilities.py :: handle_modify_stack_charge`, between the stacks reaching 0 and the cleanup, while `on_stack_charge_decreased` is dispatched. The loop now skips expired effects; `abilities.py` is unchanged.
- Latent only: probed on `hatred_14gcd`, `carnage_14gcd`, `sniper_marksmanship_config_test` and `annitest` (seeds 42 / 43 / 44, 871 to 9,119 calls per run), the function was never called while an expired effect was in the collection.
- Tests: new `tests/test_entity_has_effect.py` (3 tests: active effect found by tag, name, fqn and stack count; effect that lost its last stack is not present; an expired instance does not hide an active one). Full suite: 172 pass (169 before).
- Same-seed check on the same configs and seeds: every damage event, the event count and the RNG state after the run are identical before and after, so DPS is unchanged (seed 42: 31000.17 / 22740.44 / 28896.21 / 3341.47).

## Extractor: Skill Tree Reads Renamed Discipline Field
- `src/extractor/disciplines.py :: _build_discipline_payload` now looks up `disDisciplineUnlockLevelToListOfUtilityChoices` first (the game renamed `disDisciplineUnlockLevelToUtilityBits`), keeping the old names as fallbacks. With the old name only, every Live `skill_tree` was extracted as `{}`. `src/extractor/README.md` updated.
- Live re-extracted: 1205 skill tree entries restored, and every skill tree talent now has an icon name. 107 entries still point to PNGs not on disk until `tools/extract_icons.py --copy-to-web` is run.
- Tests: no new test; the existing suite passes (172 pass) once Live is re-extracted. PTS not re-extracted.

## Rotation Builder: Skill Tree Drawer Gets Icons
- `src/swtorsim/web_gui.py :: get_class_gear_options` now copies the parsed talent/ability `icon` into each `skill_tree` entry, which `tools/rotation_builder_ui.html :: renderSkillTreeDrawer` already read via `e.icon` but never received.
- Checked on the Live discipline files: 1205 of 1205 entries carry an icon. Full suite: 172 pass. Drawer not yet checked visually in the browser.

## Rotation Builder: Skill Tree Drawer Redesign
- `tools/rotation_builder_ui.html :: renderSkillTreeDrawer` and the `.st-*` CSS: icon tile above a two-line name per option, orange bar, check mark and full-color icon on the chosen option (others dimmed), right-aligned level column with row dividers, `n/N chosen` counter, amber marker on levels with no choice, and a "Picked only" toggle.
- Option names now use only the first entry of a slot. Later entries are base abilities the option leaves in place (the extractor appends them from the replacement table), so they moved into the tooltip as "Keeps: ...". Example: Marauder Annihilation L39 shows Blood Wave, Force Fracture, Rupturing Rage.
- Checked in the running builder (Marauder Annihilation): 24 of 24 options have icons, no clipped names, and clicking a level 73 option changes `currentLoadout.choices`. Full suite: 172 pass. No reset button, since the loadout has no defined default choice.

## Simulator Page: Skill Tree Drawer Redesign
- `tools/simulator_ui.html :: renderSkillTreeDrawer` and the `.st-*` CSS now match the Rotation Builder drawer: icon above a two-line name, highlighted chosen option, level column with dividers, `n/N chosen` counter, amber marker on levels with no choice, "Picked only" toggle, and "Keeps: ..." in the tooltip instead of "A + B" names (first entry of a slot is the option, later entries are retained base abilities).
- Buttons are built with DOM nodes and read `icon` from the `skill_tree` payload (`web_gui.py` already supplies it). Icons load from `icons/<name>.png`, falling back to the lowercase name and then hiding.
- Checked in the running simulator (Marauder Annihilation): 24 options, 24 icons served as image/png, no clipped names, L39 shows Blood Wave / Force Fracture / Rupturing Rage, and clicking L73 option 3 updates `CURRENT_CHOICES` and the badge. Full suite: 172 pass. No reset button, since the page already defaults every level to option 1.

## Simulator Page: Armor Penetration Removed From Character Stats
- Removed the "Armor Pen (0-1)" input from `tools/simulator_ui.html`, and `"Armor Penetration"` from `DEFAULT_STAT_KEYS` and `armor_pen_pct` from the character summary in `src/swtorsim/web_gui.py`. Nothing in the UI read `armor_pen_pct`.
- Engine untouched: `handle_mitigation` still reads `caster.stats["Armor Penetration"]` (default 0.0) plus any `bonus_armor_pen` from stat 166 modifiers. Every saved build and run config had the value at 0, so damage is unchanged. The saved `"Armor Penetration": 0` keys in `data/builds` and `data/run_config` are left as they are and are ignored by the page.
- Full suite: 172 pass.

- Follow-up: an outlined box (a "Mudkip" label above it like the other fields, the text "Is the best pokemon", border and text colored by a new `--mudkip` variable: orange in the light theme, light blue `#58abdf` in the dark theme; no fill, same 26px height as the inputs) now fills the empty cell next to Accuracy Rating in the Character Stats grid, so MH Min / MH Max and OH Min / OH Max sit on the same row again after the Armor Pen input was removed.

## Effects: Stack-Loss Branches Now Run
- An effect's own `on_stack_charge_decreased` branches never ran: `TriggerManager.subscribe` skips lifecycle triggers, and the stack-loss path in `handle_modify_stack_charge` (`src/swtorsim/abilities.py`) only dispatched to the trigger manager. It now runs the effect's branches first, mirroring the stack-gain path.
- The trigger's `proc_chance_percent` is honored for this trigger only (e.g. Deathmark's 50% stack refund). `Branch.execute` takes an optional `proc_chance`, rolled after the branch conditions pass, so a branch whose conditions fail draws nothing from the RNG.
- A stack-loss branch that refunds the last stack keeps the effect alive; a stack-loss branch that removes a stack does not re-enter (`from_stack_event`).
- Same-seed output identical on `hatred_14gcd`, `carnage_14gcd`, `sniper_marksmanship_config_test`, `annitest` (seeds 42/43/44): those builds take none of the talents that gate these branches. Hatred seed 42 stays at 31000.17 DPS.
- Tests: `tests/test_stack_decrease_branches.py` (7). Full suite: 181 pass.

## Triggers: Damage-Type Filter Uses the Resolved Damage Type
- `DamageHit.resolve` (`src/swtorsim/events.py`) passed the raw action `damage_type` (default 1, kinetic) to the trigger context. Weapon attacks carry no raw type and resolve to the weapon's type, so triggers saw saber and blaster hits as kinetic. The context now carries the resolved type, the same value the damage log gets. No formula touched.
- Same-seed output identical on the four configs above (seeds 42/43/44): the only live trigger filtering on damage type is a Deathmark branch wanting internal damage.
- Tests: `tests/test_trigger_damage_type.py` (2). Full suite: 181 pass.

## Conditions: is_casting Matches a Named Ability During a Timed Cast
- `is_casting` with an `ability_spec` (`src/swtorsim/requirements.py`) read `.ability` from the active cast, but a timed cast stores the `Ability` itself in `active_cast` (only `ActiveChannel` wraps one), so the named check was always false mid-cast. It now falls back to the active cast itself.
- Used 8 times in the extracted data, all in Take Cover / Take Portable Cover (Calculated Pursuit / Hot Pursuit). Same-seed output identical to commit 83ad888 on `hatred_14gcd`, `carnage_14gcd`, `sniper_marksmanship_config_test`, `annitest` (seeds 42/43/44).
- Tests: `tests/test_is_casting_condition.py` (4). Full suite: 186 pass.

## Abilities: No Free Charge When Max Charges Drops
- `Ability.apply_charge_modifiers` (`src/swtorsim/abilities.py`) shifted current charges by the change in max charges and floored the result at 1, so an ability at 0 charges got one back when a bonus charge was lost (only reachable through a pre-combat tactical swap away from a utility tactical that grants a charge). When the max drops, current charges are now capped at the new max (2 -> 1, 1 -> 1, 0 -> 0) instead of shifted and floored at 1; a rising max still adds the difference. The cap rule is the user's call; the in-game behaviour is untested.
- Same-seed output identical on `hatred_14gcd`, `carnage_14gcd`, `sniper_marksmanship_config_test`, `annitest` (seeds 42/43/44).
- Tests: `tests/test_charge_max_change.py` (4). Full suite: 190 pass.

## Effects: Early Removal Now Runs on_pre_remove
- `remove_effect`, `dispel`, `buff_remove` and stacks reaching 0 (`modify_stack_charge`, `set_effect_stack_charge`) removed the effect through `cleanup_expired_effects` without running its `on_pre_remove` branches. Only natural expiry ran them, although `docs/architecture.md` documents these actions as firing `on_pre_remove` first. All six removal sites in `src/swtorsim/abilities.py` now go through the new `remove_effect_firing_pre_remove`.
- New `ActiveEffect.pre_remove_fired` (`src/swtorsim/effects.py`) makes the branches run once per instance. It is set by the helper and by the three natural-expiry sites (`EffectExpire.resolve` and `DotTick.resolve` in `src/swtorsim/events.py`, `cleanup_channel_effects`). Needed because some `on_pre_remove` branches end with `remove_effect` (Firefall legendary), which would otherwise run the branch a second time.
- Unchanged: effects replaced by tag (`_drop_replaced_effect`), stealth break, tactical swap and refresh still do not run `on_pre_remove`.
- Evidence is the extracted data, not a combat log: Thermal Detonator's explosion and Shoulder Cannon's 90s cooldown live in `on_pre_remove` and are reached by `remove_effect` / stack depletion; Firefall's damage is reached by `dispel`. The proposed in-game checks were reported confirmed by the user on 2026-11-13; the `dispel` route had no in-game test and still rests on the data.
- Before -> after: Thermal Detonator removed early deals 0 -> 1 explosion; Shoulder Cannon cooldown after the last missile none -> 90s.

## Actions: reset_timer Keeps the DoT's Final Tick
- `handle_reset_timer` (`src/swtorsim/abilities.py`) scheduled an `EffectExpire` at the new end time. The DoT's last tick lands on the same timestamp and is queued later, so the expiry removed the effect first and that tick was lost (Corrosive Dart: 5 ticks instead of 6 after a reset; always at 0 alacrity, float-dependent otherwise). A ticking effect now expires through its own final `DotTick`, as on a fresh application. Effects without ticks still get the `EffectExpire`.

## Actions: Custom Ability Hook Uses the Branch Target
- `handle_custom_action` (`src/swtorsim/abilities.py`) ran the triggered ability against the caster. That is right for the four stealth abilities, whose branch target already is the caster, and wrong for base Shoulder Cannon: its missiles hit the player and were still logged as Shoulder Cannon damage. The hook now passes the branch target through. The discipline Shoulder Cannon variants use `execute_ability` and were not affected.
- Validation for the three entries above, same-seed DPS (seeds 42/43/44, before -> after): `hatred_14gcd`, `carnage_14gcd`, `sniper_marksmanship_config_test` identical (Hatred seed 42 stays at 31000.17); `annitest` seeds 42/43 identical, seed 44 5359.09 -> 5370.00 (the restored final tick).
- Tests: `tests/test_effect_removal_pre_remove.py` (12) and `test_12c_reset_timer_keeps_the_final_tick` in `tests/test_simulation_integration.py`. Full suite: 203 pass.

## Rotation Map: Edit the Rotation in the Map Window
- The pop-out Rotation Map (`tools/rotation_map_ui.html`) is now an editor, not only a viewer. The builder stays the single owner of the rotation: the map sends `cmd` messages on the `swtorsim-rotation-map` channel, the builder applies them (`vizMapCommand` / `vizMapApplyCommand` in `tools/rotation_builder_ui.html`) and broadcasts the new state. Each state carries a `rev`; a command built on an older rotation is dropped and the map is sent the current state.
- Ability palette (toggle "Abilities" in the header, remembered per browser; search; On GCD / Off GCD groups). Drag an ability onto an arrow or lane end to insert a step (Fixed for GCD abilities, Optional for off-GCD), onto a Priority block to add a row at that position, onto a Fixed / Optional step to turn it into a Priority block, or onto the "Use on cooldown" strip to add a weave entry.
- Drag steps to reorder them or move them between Opener and Loop; drag priority rows between blocks or out onto an arrow (becomes a Fixed step, or Optional when the row has rules or is off-GCD). The "End of opener" handle between the lanes is the loop anchor: drag it onto an arrow to move or create it, "x" removes it.
- Click a step number for a menu: Priority block / Fixed / Optional (uses the builder's `changeStepType`), Duplicate, Delete. Rows show "+" (add rule) and "x" (remove row) on hover; rule badges open the rule form on click and have their own "x". Removing the last row of a block removes the block.
- Rule form: the value fields and their read-back moved out of the builder into the new `tools/rotation_rule_form.js` (`RuleForm.fieldsHtml` / `readValue` / `listsFromLoadout`), loaded by both pages. Served at `/rule_form.js` by `data/rotation_builder.py`; `tools/build_web_release.py` copies it to `dist/rule_form.js`. The builder's rule modal behaves as before.
- Undo / redo for the rotation (steps, Use on cooldown, pre-combat, pull gate), up to 100 steps: Undo / Redo buttons in the map, Ctrl+Z / Ctrl+Y (or Ctrl+Shift+Z) in both windows when focus is not in a text field. It covers edits made in the builder too (`undoTrack` runs after every `renderTimeline`); loading or importing a rotation starts a fresh history.
- Not editable from the map: pre-combat, pull gate, Sub-30 conversions, lead time, templates and step names (builder only). Clicking a step or ability still opens it in the editor.
- No simulator or rotation JSON format change; no DPS impact.
- Tests: `tests/test_rotation_timeline_window.py` adds `test_rule_form_script_route`, `test_map_edit_command_contract`, `test_rule_form_shared_by_builder_and_map`, `test_builder_undo_tracks_every_rotation_change`. Full suite: 208 pass. Also exercised by hand in a browser against `annitest` (all drag cases, type menu, rule add / edit / delete, weave, undo / redo, stale-rev drop).

## Rotation Map: Trash and Loop Row Breaks
- Trash (`#trash`, bottom right of `tools/rotation_map_ui.html`): drop a step, a priority row, a "Use on cooldown" entry (chips are now draggable) or the End of opener handle on it to remove it (`trashCommand`; reuses the `del` / `delRow` / `weaveDel` commands, so Undo restores it). Palette abilities are not accepted.
- "New row at" select in the Loop lane: with an ability chosen, the loop is drawn as several rows and a new row starts at every loop step that leads with that ability (its only ability, or the first row of a priority block). Rows are left-aligned with same-width cards so repeats of a cycle sit under each other. View only: nothing is sent to the builder and the rotation is unchanged; the choice is remembered per class / discipline in the browser (`localStorage`). The Opener lane is never broken. A row's end gap inserts before the next row's first step.
- Tests: `test_map_trash_and_loop_row_breaks` in `tests/test_rotation_timeline_window.py`. Full suite: 209 pass.

## Cast Timeline: Value Tooltip on Resource Graph Dots
- `tools/rotation_timeline_ui.html`: hovering a dot on the Resource row shows a small tooltip with the resource value after that cast and its time (`.tip.mini`). Each dot is wrapped in a `g.resdot` with a transparent 7px hover target; `bindTimeline` handles it before the cast tooltip. Applies to both the builder dry-run window and the simulator's `?source=sim` window.
- Checked by hand in a browser on an `annitest` dry-run. Full suite: 209 pass (no new test).

## Triggers: Rate Limits Scale with Alacrity
- `TriggerManager.dispatch` (`src/swtorsim/triggers.py`) used a trigger's rate limit (`interval_61`) as extracted. It is now divided by the caster's Alacrity at the moment the proc fires, through the existing `scale_time_modifier` (no combat-math formula changed): `(interval_61 + stat 229 mods) / (1 + Alacrity)`, unrounded. Read at fire time, so Alacrity gained mid-fight shortens the next lockout, not the running one. In-game behaviour reported confirmed by the user on 2026-11-13.
- Applies to every trigger, including those on abilities flagged `ablIgnoreAlacrity` (no exemption). Relics keep their 20s: they are also gated by a lockout effect with its own `effIgnoreAlacrity`. `interval_72`, lockout effects and the base ICD shown in the proc registry (`setup.py :: build_proc_registry`, `data/rotation_builder.py`) are unchanged; `get_remaining_icd` follows automatically.
- Found through Annihilation running out of Rage: Bloodlust's 3s limit is 2.787s at 7.64% Alacrity, so it procs every 2nd 1.4s GCD instead of every 3rd. Carnage moves because Ataru Form's 1.5s limit drops under one 1.4s GCD.
- Same-seed DPS (seeds 42/43/44, before -> after): `annitest` 2301.80 / 2969.70 / 5370.00 (rotation stalled 840-930s of 1000s) -> 34312.80 / 34136.70 / 34447.90 (no stall, dummy dies at ~175s); `hatred_14gcd` 31000.20 / 30595.40 / 31680.10 -> 31080.40 / 30647.70 / 31202.80; `carnage_14gcd` 22740.40 / 22924.70 / 22965.20 -> 23877.80 / 24124.60 / 23558.80; `sniper_marksmanship_config_test` 4890.20 / 4883.40 / 6484.90 -> 6191.70 / 6288.00 / 4563.50 (this config's rotation stalls 800s+ before and after, so its DPS is not meaningful).
- Tests: `tests/test_trigger_dispatch.py` adds `test_rate_limit_scales_with_caster_alacrity`, `test_rate_limit_alacrity_is_read_when_the_proc_fires`, `test_rate_limit_flat_modifier_applies_before_alacrity`, `test_rate_limit_unscaled_for_caster_without_alacrity`. Full suite: 213 pass.


## Conditions: Heat Pools Read Game-Data Resource Thresholds as Resource Available
- `has_specified_resource_amount` (`requirements.py :: evaluate_single_extracted_condition`) compared the raw pool value. Game data states these thresholds as resource AVAILABLE, but `HeatPool.current_value` is heat BUILT UP, so heat classes had them inverted. For `HeatPool` only (`pool_type` heat) the check now compares `max_value - current_value`; every other pool is unchanged. No combat-math formula, `calculate_*` method or stat routing changed. `HeatPool` regen brackets, `can_afford` and the rotation rules `caster_energy_above/below` (raw heat units) are untouched.
- Effect: Vent Heat (`lte 60`) / Vent Heat+ / Recharge Cells (`lte 50-60`) were castable only at heat <= 60 and refused at high heat; channel gates (`gte N`: Blazing Bolts 4, Unload 6, Death from Above 5, Full Auto 6, ...) were refused at low heat instead of when heat room ran out. With the fix Vent Heat is castable from 40 heat and heat channels from 0 heat up to (100 - N).
- Found from a Mercenary Arsenal rotation whose `vent_heat` weave (`caster_energy_above: 70`) never fired: heat sat at 95-100, fixed Tracer Missile could not be afforded and the rotation deadlocked (432s idle in a 650s run). Scratch reproduction: a rotation starting with Blazing Bolts at 0 heat never cast.
- Same-seed DPS (seeds 42-46, 300s, scratch Mercenary Arsenal config with a user rotation and placeholder choices/legendaries; no repo run config exists for it; results were identical across seeds), before -> after: 9753 -> 14126 mean DPS, casts 68 -> 113, stalled time 193.8s -> 126.2s (the remaining stall was not investigated).
- Tests: new `tests/test_heat_resource_condition.py` (`test_vent_heat_lte_60_needs_at_least_40_heat`, `test_vent_heat_plus_lte_50_needs_at_least_50_heat`, `test_channel_gte_6_allowed_unless_heat_above_94`, `test_lt_threshold_for_channel_cancel_is_heat_room`, `test_non_heat_pools_compare_raw_value`, `test_rotation_rule_checks_stay_in_heat_units`). Full suite: 219 pass (213 before).

## Effects: Passive Abilities With a Tick Interval Now Tick
- `Entity.apply_effect` (`entities.py`) only scheduled a `DotTick` when the effect had a duration, so every passive ability whose effect ticks without a duration never ticked. Found through Terminal Velocity (Arsenal): its `energy_recovery` of 2 every 1.5s (vents 2 heat) never fired, while its on-apply Rail Shot heat reduction did. A real Parsely parse (Mercenary / Arsenal, 59s) shows "Restore: energy" events about every 1.43s for the whole fight.
- Now, for effects of abilities whose `type` is `passive` (active abilities flag channel effects passive too, but their ticks belong to the channel and are unchanged), `apply_effect` schedules a `DotTick` with `calculate_effect_tick` plus Alacrity scaling unless `effIgnoreAlacrity`, and `DotTick.resolve` (`events.py`) reschedules it forever without expiring the effect. The tick length is fixed when the passive is applied and never re-read, as in game: from the Alacrity stat while the character loads (Terminal Velocity), from total Alacrity when a trigger applies the passive later (see the Alacrity entry below). No combat-math formula, `calculate_*` method or stat routing changed.
- Passives affected (extracted live data, passive type, tick interval, no duration): Terminal Velocity, High Velocity Gas Cylinder (Arsenal), Heat Flow Recycler (Firebug), Armor Piercing Cell, Cell Charger, Cell Generator (Trooper), Energy Regulators (Sniper legendary), Vital Regulators, Cool Under Pressure, Preserver, Stimulated, Dying Precision, Final Breath, and the Luck Always Changes tactical. Only the Arsenal ones were exercised in a run; the heal and legendary/tactical ones now tick but were not checked individually.
- Checked against a real Parsely parse (Mercenary / Arsenal, 59s) with the player's own build (1254 Alacrity rating, 4.59%): the log's Terminal Velocity restores sit on one fixed grid of 1.4345s for the whole fight (no resets at combat start, High Velocity Supercharged Gas or Vent Heat), and the sim's tick is 1.4342s. Supercharged Velocity and Improved Vents do not change the tick length in the log or in the sim. Not verifiable from the log: the 2 heat per tick, pre-pull ticking, and Alacrity changing mid-fight.
- Same-seed DPS (300s, `debug_sim`; the config seed does not change `debug_sim` results, so one seed), before -> after: scratch Mercenary Arsenal config (user rotation, placeholder choices and legendaries; no repo run config exists for it) 14126.4 -> 24048.0 at 1.4s GCD and 15034.2 -> 24046.9 at 22.5% Alacrity (stalled 126.2s -> 33.2s and 139.8s -> 64.8s). `hatred_14gcd` 31080.4, `carnage_14gcd` 23877.8, `annitest` 34312.8 and `sniper_marksmanship_config_test` 20643.0 are unchanged.
- Tests: new `tests/test_passive_effect_ticks.py` (`test_passive_tick_vents_heat_every_tick`, `test_passive_effect_never_expires`, `test_tick_length_is_fixed_when_applied`, `test_active_ability_effects_flagged_passive_do_not_self_tick`). Full suite: 223 pass (219 before).

## Alacrity: Effect Durations and Proc Cooldowns Use Total Alacrity
- The GCD and cooldowns already used total Alacrity (the Alacrity stat plus the unconditional instant-reduction bonuses, stat 274: High Velocity Gas Cylinder, Supercharged Velocity stacks, Improved Vents). Effect durations (and so their ticks), proc cooldowns and periodic proc intervals used the Alacrity stat only. New `Player.instant_reduction_bonus` and `Player.scale_time_total` (`entities.py`; `Entity.scale_time_total` is the no-op base) give the total; `apply_effect` (non-passive effect duration), `TriggerManager.dispatch` (`triggers.py`, falls back to `scale_time_modifier` for callers without `scale_time_total`), `PeriodicProcTick` (`events.py`) and `schedule_periodic` (`setup.py`) call it. Effects applied while the character loads (`Simulation.loading`, set by `prepare_simulation` around the passive passes and the class buffs) keep `scale_time_modifier` (Alacrity stat only, fixed when applied); anything applied later, including passive ticks applied by a trigger, uses the total. `scale_time_modifier`, the `calculate_*` methods, casts, channels, GCD, cooldowns and recharge time are unchanged (casts and channels already apply their reduction stats separately, so the shared function was not changed).
- Evidence (Parsely parse, Mercenary / Arsenal, 59s, 4.59% Alacrity stat): Radiation Burns ticked every 0.886-0.903s (stat only would be 0.956s); the Vent Heat effect lasted 2.494s (stat only 2.868s), both about 11% and 20.3% total Alacrity; Barrage's 8s limit only reproduced all 7 observed Blazing Bolts resets at about 7.2s effective or less (stat only 7.65s). Electro Net (ignores Alacrity in the data) ticked at 1.0s as before.
- Same-seed DPS (300s, `debug_sim`, one run each, before -> after): Mercenary Arsenal with the player's build, tree (23:3, 27:1, 39:2, 43:1, 51:1, 64:2, 68:1, 73:3) and rotation 26396.4 -> 31995.5 (stalled 38.4s -> 0.2s; Barrage now resets Blazing Bolts as in the log); `hatred_14gcd` 31080.4 -> 31080.4; `annitest` 34312.8 -> 34312.8; `carnage_14gcd` 23877.8 -> 24110.0; `sniper_marksmanship_config_test` 20643.0 -> 20516.2 (its rotation stalls 118.5s before and after).
- Seed sweeps (paired, 300s, old = Alacrity stat only vs new = total, tracker damage / 300): `carnage_14gcd` 20 seeds 20055.0 -> 20048.1 (paired difference -6.9, sd 65.2); `sniper_marksmanship_config_test` 40 seeds 16762.9 -> 16792.6 (paired difference +29.7, sd 1715.5). No measurable change: the single-run differences above (+1.0% Carnage, -0.6% Sniper) are random-stream noise. The Sniper trace first diverges at 173.011s (a crit-triggered Ballistic Redistribution proc present in one run only), after a Sniper Volley window (+10% instant reduction) changed proc cooldowns earlier; not traced further.
- Supercharged Velocity: the 6-stack cap comes from the Burst Mode talent (+3 max charges on the supercharged_velocity tag on top of the effect's base 3), so the sim and the log agree on 6. The Vent Heat effect lasts 2.427s (ticks 1.214s, 1.214s) in the sim against 2.494s (1.287s, 1.207s) in the log: the log timestamps look rounded up to a 0.1s grid (rounded up they read 1.3s and 2.5s; Radiation Burns reads 1.0, 1.9, 2.8, 3.8, 4.7, 5.6s against exact 0.929, 1.859, 2.788, ... at 7.59% = stat + passive at application; Terminal Velocity shows a 1.4s/1.5s mix around 1.4345s). Reported by the user as a logging artifact (the in-game gaps between ticks are equal), so tick times are not quantized in the sim. Log timings carry up to 0.1s of rounding. Recharge time is still Alacrity stat only (no log evidence).
- Tests: new `tests/test_total_alacrity_scaling.py` (`test_bonus_sums_only_unconditional_active_instant_reduction`, `test_scale_time_total_adds_the_bonus_to_the_alacrity_stat`, `test_effect_duration_follows_total_alacrity`, `test_passive_tick_interval_stays_on_the_alacrity_stat`, `test_proc_cooldown_follows_total_alacrity`, `test_periodic_proc_interval_follows_total_alacrity`). Full suite: 229 pass (223 before).
- Load-time rule (user-tested in game): the passive alacrity bonuses are not counted for effects loaded with the character, so `apply_effect` scales with the Alacrity stat while `sim.loading` is set and with total Alacrity otherwise, for both effect durations and passive ticks. For the Arsenal build the load-time effects are Terminal Velocity and High Velocity Gas Cylinder (stat only); the pre-pull Supercharge buff, Vent Heat and the DoTs use the total. DPS on the five configs above is unchanged. Tests: `tests/test_total_alacrity_scaling.py` adds `test_passive_tick_applied_while_loading_uses_the_alacrity_stat` (replaces the stat-only passive test), `test_passive_tick_applied_after_loading_uses_total_alacrity`, `test_effect_duration_while_loading_uses_the_alacrity_stat`, `test_prepare_simulation_clears_the_loading_flag`; `tests/test_passive_effect_ticks.py` applies Terminal Velocity under `sim.loading`. Full suite: 232 pass.

## Ability Breakdown: Casts, Damage per Cast, Avg Hit on Hover
- The Ability Breakdown table (`tools/simulator_ui.html`) has two new columns after Total / Avg Damage: `Casts` (`Avg Casts` in BATCH) and `Dmg / Cast`. The Avg Hit column is gone; the value is now the tooltip of the Hits cell (`Avg hit: N`). Every other column, including Min / Max Hit in TEST mode, is unchanged. Rows with no matching cast (DoT ticks, procs) show a dash in both new columns, and both are sortable (dashes sort last).
- Counting: new `Metrics.log_cast` (`metrics.py`, `cast_counts` and `execute_cast_counts`), called once from `Ability.cast` (`abilities.py`) when a cast succeeds, so timed casts and channels count at cast start (same moment the TEST combat log records "cast"). The execute split uses the target's HP at cast time (<= 30%), while the damage split uses HP at hit time, so a cast started just above 30% counts as a full-fight cast only.
- `_format_ability_breakdown_rows` (`web_gui.py`) takes `cast_counts` and returns `casts` (per-iteration average in BATCH) and `dmg_per_cast` (summed damage / summed casts). `_batch_worker_task` returns the cast counts and `_aggregate_batch_results` sums them. The TEST-only cast counter in `ability_extra` was replaced by the tracker counts (one source for both modes); `tester.py`'s console breakdown is unchanged.
- No combat-math formula, stat routing or damage logic changed (counting only), so DPS is unaffected; no before/after DPS run was made. `dist/index.html` is a build copy of `tools/simulator_ui.html` and was not regenerated.
- Tests: new `tests/test_ability_breakdown_casts.py` (`test_single_run_casts_and_damage_per_cast`, `test_uncast_damage_rows_have_no_casts`, `test_batch_casts_are_averaged_but_damage_per_cast_is_not_scaled`, `test_no_cast_counts_argument_leaves_rows_without_casts`, `test_execute_split_uses_target_hp_at_cast_time`, `test_test_mode_casts_match_cast_events_in_combat_log`, `test_test_mode_keeps_min_max_hit`, `test_batch_casts_are_per_iteration_averages`, `test_execute_casts_never_exceed_full_fight_casts`). Full suite: 241 pass (232 before).

## Batch Worker Pool: Workers No Longer Inherit PyCharm Plot Helpers (BATCH Stuck at 0%)
- Reported: a BATCH run in the local UI sat at 0% forever while TEST kept working. Cause: a PyCharm run configuration puts its `pycharm_plotly_backend` / `pycharm_altair_backend` / `pycharm_matplotlib_backend` helper directories on `PYTHONPATH`; their `sitecustomize.py` imports matplotlib (numpy, OpenBLAS) in every Python child before any of our code runs. Each pool worker therefore committed about 780 MB (one OpenBLAS buffer per core on 24 cores) instead of about 22 MB. When Windows could not grant it (System log, Application Popup 26 "Virtual Memory Minimum Too Low" at the second the worker started), OpenBLAS ended the worker with exit code 1 before it read its start-up pipe, and `Pool()` blocked forever in `popen_spawn_win32.py` while holding `_SIMULATION_POOL_LOCK`, so every later Run click queued behind it.
- Fix (`web_gui.py`): new `_prepare_worker_environment()`, called in `get_or_create_simulation_pool` just before `Pool(...)`. It removes `pycharm_*_backend` entries from `os.environ["PYTHONPATH"]` (other entries and their order are kept) and sets `OPENBLAS_NUM_THREADS=1` unless the user already set it. The change is made in `os.environ` for the life of the server because the pool respawns workers later. Worker count is unchanged (`min(cpu_count(), iterations)`). The server process itself is unaffected: its matplotlib backend is chosen at its own start-up.
- Not changed: the CPython behaviour that a worker dying before it reads its start-up pipe blocks `Pool()`; any other cause of an early worker death would still hang. Two servers can still bind port 8787 at once on Windows (`ThreadingHTTPServer` sets `SO_REUSEADDR`).
- No combat-math formula, stat routing or damage logic changed, so DPS is unaffected; no before/after DPS run was made.
- Verification outside the suite (scratch scripts, not in the repo): pool built from a non-main thread under `.venv` with PyCharm's `PYTHONPATH` and a 3000 MB Job Object commit limit. Before the fix 5 of 5 trials hung with the same signature as the live server; after it 0 of 5 hung at 10 workers (15 rebuild rounds) and 0 of 1 at 24 workers (5 rounds), at about 22 MB per worker.
- Tests: new `tests/test_pool_worker_environment.py` (`test_pycharm_plot_helper_dirs_are_removed_and_order_is_kept`, `test_backslash_and_trailing_separator_entries_are_recognised`, `test_python_path_without_helpers_is_left_untouched`, `test_python_path_of_only_helpers_is_unset`, `test_missing_python_path_is_not_created`, `test_openblas_threads_default_to_one`, `test_explicit_openblas_threads_value_is_respected`, `test_environment_is_cleaned_before_workers_are_spawned`). Full suite: 249 pass (241 before).

## Recharge Time: Stat 64 and Stat 423 No Longer Double-Count
- Cause: some talents list the same reduction under both `STAT_abl_time_cooldown` (64) and `stat_abl_charges_recharge_time` (423) for one ability. Evidence (`tal.bounty_hunter.skill.utility.power_overrides`, PTS and live): Power Surge has -15.0 under 64 and -15.0 under 423 in the same talent, and Concussion Missile has -15.0 under 64 only, so the intended reduction is 15s, not 30s. `Player.calculate_recharge_time` applied both, giving -30s on Power Surge.
- Talents affected (the only extracted files carrying both stats, identical in live and PTS): `power_overrides` (Mercenary / Powertech), `overclock` (Commando), `fade` (Sage and Sorcerer).
- Fix (`entities.py :: Player.calculate_recharge_time`): for each effect, if it has a stat 423 modifier that applies to the ability, only its 423 modifiers are used; otherwise its stat 64 modifiers are used as before. Effects with only stat 64 behave exactly as before.
- DPS: no run config in `data/run_config/` loads these talents (checked all 9 against their selected FQNs), so every shipped config is unchanged by construction; no before/after DPS run was made. A build with Power Overrides now gets -15s on Power Surge instead of -30s, so its Power Surge uptime goes down.
- Tests: new `test_calculate_recharge_time_does_not_double_count_64_and_423` in `tests/test_ability_execution.py` (an effect with both stats gives -5s once, not -10s; an effect with only stat 64 still gives -5s). Full suite 249 -> 250 tests, all passing.

## random_chance Condition: Honor percent_chance (Mortal Wound Doubled Vital Shot / Shrap Bomb Ticks)
- Found by comparing a Parsely PTS parse (Gunslinger / Dirty Fighting, 6,000,000 HP dummy, 56,488 DPS, 106.7s) with the sim: the sim ran 80.0k DPS and killed the dummy in 75s. Vital Shot and Shrap Bomb dealt 2.6 hits/s in the sim against 1.5 in the log; each tick landed twice.
- Cause: `requirements.py :: evaluate_single_extracted_condition` read `floats.chance` (default 1.0) for `random_chance`, but the extractor writes `floats.percent_chance` (10.0 = 10%) on all 30 such conditions in both live and PTS data. Every `random_chance` therefore passed 100% of the time. The Mortal Wound branch of the Vital Shot / Shrap Bomb tick (10%) fired on every tick on top of the normal branch. The line dates from commit 88338d7.
- Fix: `percent_chance` is divided by 100 (it is a percent field, not a magnitude guess); a legacy `chance` fraction is still honored, and a missing value still means always. The roll is now `random.random() < chance` (a 0% condition can no longer pass on an exact 0.0 roll).
- Same-seed DPS (`dirty_fighting_13gcd`, PTS, 6M dummy, 20 seeds 42-61, mean, before -> after): 80016 -> 55344 DPS, fight 75.3s -> 108.8s. Parsely log: 56488 DPS, 106.7s. Hits/s before -> after (log): Vital Shot 2.64 -> 1.47 (1.49), Shrap Bomb 2.61 -> 1.45 (1.46), Hemorrhaging Blast 7.71 -> 4.92 (5.98 plus 1.03 Major Hemorrhaging).
- Unchanged (identical before and after, no random_chance reached): `hatred_14gcd_pts` (Assassin) 53277 DPS (10 seeds), `carnage_14gcd` (Marauder) 11650 DPS (10 seeds). No Mercenary, Sorcerer or Annihilation config was run.
- Remaining PTS log differences (not changed): the sim names the Major Hemorrhaging proc damage "Exploited Weakness"; the log casts Quickdraw once in the sub-30% window and the rotation does not; Dirty Blast about 6% high, Vital Shot / Shrap Bomb / Hemorrhaging Blast about 4% low.
- Tests: new `tests/test_random_chance_condition.py` (`test_percent_chance_is_a_percent_not_a_fraction`, `test_percent_chance_extremes`, `test_legacy_fraction_key_still_honored`, `test_missing_chance_defaults_to_always`, `test_pass_rate_matches_percent`). Full suite 250 -> 255 tests, all passing.

## Extractor: PTS Item Rating Defaults to 380 (Relic Surges Were 4220 on PTS)
- Found by fitting every hit of a Parsely PTS parse (Dirty Fighting, 1,209 non-miss hits) against the sim at base Mastery 23322. Every unmatched non-crit hit happened under Mastery Surge. The surge amount in `data/extractor/pts` (`abl.itm.relic.onhit.primary_stat.scales_with_item_rating` and `...dps_critrating...`) was 4220, identical to live, but the PTS value is 5988 (item rating 380).
- Cause: `src/extractor/cli.py` had a single `--item-rating` default of 344 for both environments. `docs/extractor_and_schemas.md` said PTS defaults to 362, which the code never did. A direct `--pts` run therefore resolved relic and adrenal amounts at the live rating. The launcher `run_extractor.py` already passed 380 for PTS (item 79).
- Fix: new `PTS_ITEM_RATING = 380` and `default_item_rating(pts)` in `src/extractor/config.py`; `--item-rating` now defaults to none and resolves to 380 with `--pts`, 344 otherwise (an explicit value always wins). `docs/extractor_and_schemas.md` corrected (362 -> 380). The launcher's Live rating (340) is unchanged.
- PTS re-extracted at rating 380 with `run_extractor.py --pts` (parsed only; the log reports a standard rating of 1497.0 and 1497 x 4 = 5988): all 10 `abl.itm.relic.*.scales_with_item_rating` files changed (Mastery Surge and Critical Surge 4220 -> 5988); the other 2459 parsed files, `relics.json`, `adrenals.json`, `gear_abilities_talents.json` and `combat_curves.json` are byte-identical to the previous extraction. `extracted/` (raw dump) was not refreshed. The earlier 17:04 PTS extraction must therefore have run at rating 344.
- Evidence (scratch only, repo untouched; same config, 6M dummy, 30 seeds, both surges patched to 5988 in memory): non-crit hits matched within 1: Shrap Bomb 23/34 -> 34/34, Major Hemorrhaging 31/40 -> 39/40, Bloody Mayhem 4/5 -> 5/5, Vital Shot 19/37 -> 25/37 (the other 12 are 6297 in the log vs 6295 in the sim, sub-30% phase). All hits 751/1209 -> 796/1209. Crit hits still mostly differ (Vital Shot 9/122, Shrap Bomb 1/122, Major Hemorrhaging 12/70) so the crit gap is not the surge amount.
- Same-seed DPS after the re-extract (`dirty_fighting_13gcd`, PTS, 6M dummy, 20 seeds 42-61, base Mastery 23098 as in the config): 55344 -> 56375 DPS, fight 108.8s -> 107.1s; Parsely log 56488 DPS, 106.7s. With Mastery 23322 the sim fit is unchanged from the patched run above (796/1209 hits within 1).
- Tests: new `tests/test_extractor_item_rating.py` (`test_default_rating_helper`, `test_live_run_defaults_to_344`, `test_pts_run_defaults_to_380`, `test_explicit_rating_wins_on_both_environments`). Full suite 255 -> 259 tests, all passing.

## Cooldown Action: Honor timer_spec (Rising Phoenix / Impact Charge Cooldown Landed on the Wrong Ability)
- Cause: `abilities.py :: handle_cooldown_action` only read `ints.ability_spec`, but every extracted `cooldown` action names its target in `ints.timer_spec`. The cooldown therefore always went on the triggering ability. That is correct whenever `timer_spec` is the ability's own FQN, but wrong for `abl.bounty_hunter.skill.shield_tech.rising_phoenix` (`timer_spec` = `jet_charge`) and `abl.trooper.skill.shield_specialist.impact_charge` (`timer_spec` = `storm`): the 9s cooldown went on Rising Phoenix / Impact Charge instead of Jet Charge / Storm. These were the only two mismatches among the 16 live files using `timer_spec`.
- Fix: `timer_spec` is read first, then `ability_spec` / top-level `ability_spec` as before; a spec not in the player's `ability_db` still falls back to the triggering ability. Cooldown value, Alacrity handling and the max-with-existing rule are unchanged.
- DPS: no config in `data/run_config/` uses Rising Phoenix or Impact Charge, so no before/after DPS could be measured; no existing config is affected.
- Tests: new `tests/test_cooldown_action.py` (`test_timer_spec_redirects_cooldown_to_named_ability`, `test_timer_spec_equal_to_own_ability_is_unchanged`, `test_ability_spec_still_honored`, `test_no_spec_uses_triggering_ability`, `test_unknown_timer_spec_falls_back_to_triggering_ability`). Full suite 259 -> 264 tests, all passing.

## CLI Monte Carlo Workers Ignored Engine Toggles (Projectile Flight Time, Combat Distance, Flashpoint, Environment)
- Cause: `settings.py` toggles are process globals. `tester.py :: Tester.execute_single_worker_task` only re-applied stem matching in each Pool worker, so on Windows (spawn) CLI BATCH workers ran with `enable_projectile_flight_time=False`, `combat_distance=30.0`, `in_flashpoint_operation=True` and the live environment whatever the run config said. The web GUI path already forwarded them.
- Fix: `settings.py` gains `snapshot_engine_settings()` / `apply_engine_settings()`; `Tester.__init__` snapshots the toggles (set by run-config load) and `_run_parallel_tests` sends them as a 10th payload element that the worker applies. Older 8/9-element payloads still work.
- Tests: new `tests/test_engine_settings_workers.py` (`test_tester_snapshots_parent_toggles`, `test_spawned_worker_receives_toggles`, uses a real spawn Pool).

## Run Config: gcd_stall (Lag Model, Random +0.1s on GCDs)
- New optional run-config key `gcd_stall` (float 0..1, default 0.0): the fraction of GCDs that are lengthened by 0.1s, to mimic the ~30% of 1.4s GCDs seen on PTS at 6.6k Alacrity. Validated in `validate_run_config`; no RNG draw when 0, so existing runs are bit-identical.
- Engine: `abilities.py :: _gcd_stall_delay` is added after `calculate_gcd` in `Ability.apply_cooldown_locks` only (`calculate_gcd` itself is untouched; the effect-driven `handle_global_cooldown` path is not stalled). The value reaches the player through a new `prepare_simulation(gcd_stall=...)` argument: `Tester` (CLI/debug_sim, forwarded to Pool workers in the engine-settings payload) and `web_gui.py` (payload key `gcd_stall`, `settings_dict`, pool cache key). Web UI: new "GCD Stall (% of GCDs +0.1s)" field under Engine Mechanics & Toggles in `tools/simulator_ui.html` (shown as a percent, sent as a 0-1 fraction, loaded from `rc.gcd_stall`). `dist/` was not regenerated; the static web build gets it with the next `tools/build_web_release.py`. Not browser-tested. The Diminishing Returns runner does not pass it (stays 0).
- DPS (CLI BATCH, 40 iterations, seed 42): `hatred_14gcd` 31,078 (0) -> 30,347 (0.3) -> 29,124 (1.0). Marksmanship config (`sniper_marksmanship_config(1)`, 30m): 32,695 (0) -> 32,760 (0.3) -> 33,011 (1.0); DPS rises there, which looks like a rotation/tick-ordering interaction and was not investigated.
- Tests: new `tests/test_gcd_stall.py` (`test_default_is_zero_and_consumes_no_rng`, `test_full_stall_adds_a_tenth_of_a_second`, `test_fraction_of_gcds_stalled_matches_chance`, `test_config_parses_and_validates`, `test_tester_forwards_value_to_workers`). Full suite 266 -> 271 tests, all passing.

## Removed precast / pre_combat From the Run Config and Web Settings
- Openers belong to the rotation file. `RunConfig.precast` / `RunConfig.pre_combat`, their parsing in `load_run_config`, the web payload keys and the `settings_dict` copies (`web_gui.py`, three places plus the worker) are gone. A `precast` / `pre_combat` key in a run config JSON is now ignored.
- Unchanged: `pre_combat`, `precast`, `pull_conditions` and `pull_max_wait` in the rotation file, the explicit `precast=` / `pre_combat=` arguments of `prepare_simulation` (used by tests), `normalize_pre_combat`, and the `pre_combat_duration` fight-clock offset. Precedence is now argument, then rotation file.
- Tests: `test_precast.py :: test_run_config_has_no_opener_fields` replaces the RunConfig field test; `test_channel_concludes_before_subsequent_precast_ability` passes its steps directly; `test_ability_breakdown_casts.py` drops the two settings keys. Full suite 271 tests, all passing.

## Run Configs: Weapon Ranges Moved to main_hand / off_hand
- `annitest.json`, `sniper_marksmanship_config(1).json` and `sniper_marksmanship_config_test.json` kept their weapon ranges only in `stats_override` (`Main_hand_min` ...), which the loader ignores, so both hands were 0 (no dual wield: Rupture never castable, Annihilation deadlocked at 23.0s with 0 damage). Added top-level `main_hand` / `off_hand` blocks with the same values; `stats_override` left as it was. Existing line endings kept (annitest CRLF, the two sniper files LF).
- Result (TEST, config seed): `annitest` 0 -> 34,313 DPS; `sniper_marksmanship_config(1)` 32,571 DPS. `sniper_marksmanship_config_test` still ends in a rotation deadlock (6,154 DPS); cause not investigated.

- Rotation Builder: the Rotation Map pop-out is easier to find. Added an orange `Open Visual Map` button in the top header bar (`openMapBtn`) and the same button in the empty List view next to `Create First Priority Block`. Both call `openVisualMapWindow()`; no layout change. Source `tools/rotation_builder_ui.html`; `dist/rotation_builder.html` carries the same edit (regenerated by `tools/build_web_release.py`). UI only; no tests cover it, no damage math touched.

- Rotation Builder: removed the `ID Format` toggle (Short Slug / Full FQN) and `onChangeIdFormat`; abilities added from the palette, quick-add, drag and drop and the empty-timeline drop now always get the short slug. Rotations already containing FQN ids still load and match as before (not rewritten). Source `tools/rotation_builder_ui.html`, `dist/rotation_builder.html` mirrors it. Tests: 261 ran, same 3 pre-existing setUpClass errors (missing `sniper_marksmanship_config_test.json`); page loads with no console errors.

## Removed choices_path From the Run Config
- `choices` (an object of node id to option) is now the only way to give skill-tree picks. Removed `RunConfig.choices_path`, its parsing and path validation (`run_config.py`), the file-load branch (`config_load.py`), the payload and run-config handling (`web_gui.py`, `pyodide_bridge.py`) and the `choices_path` fallbacks in the rotation builder. A config without a `choices` object, or still using `choices_path`, now fails with "must specify 'choices' as an object of node id to option." (a non-object `choices` is rejected too; before it silently became empty).
- Unchanged: the internal `choices_path` parameter of `data/rotation_builder.py :: build_castable_catalog` (it already accepts a dict).
- Checked: `hatred_14gcd` TEST still runs (30,999 DPS); a config with no `choices` and one with only `choices_path` both fail with the new message. Full suite: 261 tests ran, 3 setUpClass errors in `test_ability_breakdown_casts` and `test_rotation_timeline_window` because `data/run_config/sniper_marksmanship_config_test.json` no longer exists in the working tree (the sniper/annitest configs were removed outside this session); not caused by this change.

## Simulator UI: In-Game Mastery Toggle
- New checkbox under the Mastery input (`masteryInGameToggle`, "In-game value (incl. 5%)"). On: the field is the Mastery shown on the in-game sheet and `getStatsOverrideFromInputs` divides it by 1.05 and rounds to a whole number before it is sent or saved; `applyStatsToInputs` multiplies loaded builds/presets by 1.05 for display (rounded). Toggling re-expresses the typed value so raw Mastery stays the same. Default off (unchanged behavior); builds and presets always store the raw value. Source `tools/simulator_ui.html`. UI only; no tests cover it, no combat math touched.

## 2026-11-15 - Companion Window Move-to-Tab / Pop-Out Toggle
- Added `btnDockMode` ("Move to Tab" / "Pop Out Window") to `tools/rotation_map_ui.html` and `tools/rotation_timeline_ui.html` so users can switch companion views between a pop-out window and a browser tab in-place without losing live `BroadcastChannel` sync.
- Persisted per-view open-mode preferences in `localStorage` (`swtorsim_map_open_mode`, `swtorsim_timeline_open_mode`, `swtorsim_sim_timeline_open_mode`) and wired `tools/rotation_builder_ui.html` (`openCompanionWindow`) and `tools/simulator_ui.html` (`openCastTimeline`) to honor the saved mode (and `Shift+Click` to invert it).

### Creeping Terror Icon Case-Sensitivity Fix in Pop-Out Web UIs (`tools/rotation_map_ui.html`, `tools/rotation_timeline_ui.html`, `dist/`) - [DONE]
- **Root Cause**: `creeping_terror.json` specifies `"icon": "creepingTerror.png"` (camelCase), while `dist/icons/` stores `creepingterror.png` (lowercase). On case-sensitive web hosts, `tools/rotation_map_ui.html` (`dist/map.html`) and `tools/rotation_timeline_ui.html` (`dist/timeline.html`) requested `icons/creepingTerror.png` with no lowercase fallback, causing a 404.
- **Implementation**: Added `onerror` lowercase fallback in `tools/rotation_map_ui.html` (`iconUrl`, `iconHtml`) and `tools/rotation_timeline_ui.html` (`iconUrl`, `iconImgHtml`, `iconTile` SVG `<image>` and `renderDetail` `<img>`), matching `rotation_builder_ui.html` and `simulator_ui.html`.
- **Verification**: Rebuilt `dist/` via `.\tools\pyclean.exe tools/build_web_release.py` and verified all unit tests pass (`tests/test_icon_integration.py` 4/4 OK; full `unittest discover` suite 100% pass).

### `has_effect` Count Now Sums Stacks Across All Matching Effects (`src/swtorsim/requirements.py`, `tests/test_entity_has_effect_count.py`, `tests/test_leeching_strike_force.py`) - [DONE]
- **Root Cause**: `entity_has_effect(..., count=N)` returned True only if a single matching effect had at least N stacks, and the DoT branch ignored `count`. Game data counts effects by tag: Leeching Strike restores 4/8/12 Force (and picks its damage branch) by the number of `sinister_succor_dot` effects on the target, and Creeping Terror, Discharge and Crushed (Eradicate) each carry that tag once. The sim always saw one stack, so Leeching Strike gave 4 Force instead of 12. A game combat log shows 12 Force on 31 of 31 casts.
- **Implementation**: `entity_has_effect` now adds the stacks of every active matching effect and matching dot and compares the total with `count`. `get_entity_effect_stacks` (highest single stack) is unchanged.
- **Verification**: `tests/test_entity_has_effect_count.py` (8 tests) and `tests/test_leeching_strike_force.py` (Hatred run, Leeching Strike restores 12 on at least 80% of casts) added; full `unittest discover` suite passes (393 tests, 100%). Mean DPS, same seed: `hatred_14gcd` 31,088.1 -> 31,452.3; a Hatred config with a user rotation and stat override 34,796.1 -> 35,866.7. `Anni_Mara`, `Arsenal_Merc`, `carnage_14gcd`, `dirty_fighting_13gcd_uv` and `marksmanship_sniper` are unchanged to the decimal. Leeching Strike hit damage also rose (3-stack branch, coeff 2.139 instead of 1.953): average base damage 23,356 -> 25,283 (+8.3%) in a traced run; average normal hit 24,011 and crit 42,872 against 23,254 and 43,488 in the game log.

### Marauder Weapon Hand Values Updated (`data/builds/L80_14gcd_marauder.json`, `data/run_config/Anni_Mara.json`) - [DONE]
- **Implementation**: Updated both main-hand and off-hand weapon damage ranges from `2513-3769` to `2094-3141` in `data/builds/L80_14gcd_marauder.json` (`Main_hand_min`/`Main_hand_max`, `Off_hand_min`/`Off_hand_max`) and `data/run_config/Anni_Mara.json` (`main_hand`, `off_hand`).
- **Verification**: Full `unittest discover` suite passes (100%). Mean DPS on `data/run_config/Anni_Mara.json` (100 iterations, seed 354): `36,657.1` -> `36,065.8` DPS.

### Hatred Config Tactical & Legendary Implants Updated (`data/run_config/hatred_14gcd.json`, `tests/test_builder_pre_combat.py`, `tests/test_precast.py`, `tests/test_tactical_swap.py`) - [DONE]
- **Implementation**: Updated `data/run_config/hatred_14gcd.json` to equip Two Time Trouble (`abl.itm.tactical.sow.inq_con.sin_shad.hat_sen.dmg_sust_01`) and implants Dynamic Force Package (`abl.itm.legendary.inq_con.dynamic_force`) + Force Training Package (`abl.itm.legendary.inq_con.sin_shad.force_training`). Updated `tests/test_builder_pre_combat.py`, `tests/test_precast.py`, and `tests/test_tactical_swap.py` so tactical-swap tests swap to `abl.itm.tactical.sow.generic.offensive.damage_increase_on_damage_dealt_01` (distinct from the new default) and `test_no_precast_defaults_to_first_hit` checks `current_time` within `(1.5, 2.0]` matching `get_combat_duration()`.
- **Verification**: Full `unittest discover` suite passes (100%). Mean DPS on `data/run_config/hatred_14gcd.json` (50 iterations, seed `42`): `31,452.3` -> `35,657.8` DPS.

## 2026-11-16
- Fixed `TriggerManager.dispatch()` (`src/swtorsim/triggers.py`) to set `branch_ctx["effect"]` from `owner_effect.effect_blueprint` (and strip any stale parent `"effect"` when no `owner_effect` is active), plus added `active_effect.effect_blueprint` fallback in `damage_source_name()` (`src/swtorsim/abilities.py`). Triggered DoT/proc hits (e.g., `Burning (Priming Shot)` and `Bleeding (Rupture)`) now log under their effect name instead of splitting across the parent ability name. Covered by `tests/test_effect_damage_source_name.py`.


## Beta label (2026-11-16)

Added a "Beta" pill next to the app name and a dismissible bug-report banner (links to the Discord invite, dismissal remembered in localStorage) to `tools/simulator_ui.html` and `tools/rotation_builder_ui.html`. UI only; no combat math touched. `dist/` is regenerated by `tools/build_web_release.py`.

### Carnage 14GCD Rotation & Hand Values Updated (`data/rotations/marauder/carnage/carnage_basic_priority.json`, `data/run_config/carnage_14gcd.json`) - [DONE]
- **Implementation**: Replaced `data/rotations/marauder/carnage/carnage_basic_priority.json` with the updated Carnage opener + rotation (`frenzy`, `dual_saber_throw`, `force_charge`, `loop_anchor`, and updated Massacre/Ferocity/Gore/Devastating Blast/Vicious Throw/Battering Assault/Ravage sequence). Added `"main_hand": {"min": 2094, "max": 3141}` and `"off_hand": {"min": 2094, "max": 3141}` to `data/run_config/carnage_14gcd.json` to match `Anni_Mara.json`.
- **Verification**: Full `unittest discover` suite passes (100%). Mean DPS on `data/run_config/carnage_14gcd.json` (50 iterations, seed `42`): `11,505.6` -> `753.6` DPS (note: the new rotation deadlocks at ~28.6s in 50/50 runs).

### Carnage Config Implants Updated to Dispatcher + Fearless Victor (`data/run_config/carnage_14gcd.json`) - [DONE]
- **Implementation**: Replaced `abl.itm.legendary.war_kni.mar_sen.berserkers_call` with `abl.itm.legendary.war_kni.mar_sen.dispatcher` (alongside `abl.itm.legendary.war_kni.fearless_victor`) in `data/run_config/carnage_14gcd.json`.
- **Verification**: Full `unittest discover` suite passes (100%).

### Carnage Config Replaced (`data/run_config/carnage_14gcd.json`) - [DONE]
- **Implementation**: Replaced `data/run_config/carnage_14gcd.json` with `marauder_carnage_config(1).json` (`L80_14-3gcd_red.json` stats, `stats_override`, `choices`, `main_hand`/`off_hand` `2094-3141`, `dispatcher` + `fearless_victor`, `dummy_hp: 10000000`, `seed: 18237`, `in_flashpoint_operation: true`), keeping `rotation_path` pointed to `data/rotations/marauder/carnage/carnage_basic_priority.json`.
- **Verification**: Full `unittest discover` suite passes (100%). Mean DPS on `data/run_config/carnage_14gcd.json` (50 iterations, seed `42`): `30,021.1` -> `30,100.7` DPS.

## 2026-11-16
- Fixed `Entity.apply_effect` stack refresh in `src/swtorsim/entities.py` (`can_accumulate_stacks` now requires `initial_stacks < max_stacks` rather than `scales_with_stacks`), so countdown charge-pool effects with `initial == max` (such as Creeping Terror Effect 9 and Affliction's Finish Them burst tracker) reset to `initial_stacks` on refresh instead of incrementing by `+1`. Added unit tests in `tests/test_stack_refresh_reset.py`.
- Stored `is_by_tag` on `ActiveEffect` (`src/swtorsim/effects.py`) and updated `Entity.apply_effect` (`src/swtorsim/entities.py`) so `is_by_tag` replacement only matches effects that also participate in `is_by_tag` (or permanent dummy debuffs) and does not inherit `expires_at` / stacks from a dropped effect (preventing `Demolish` from dropping `affliction:6` or inheriting its 18s expiry). Added tests in `tests/test_stack_refresh_reset.py`.
- Added `tools/dps_baseline.py` (`--save` / `--compare` across all valid `data/run_config/*.json` configs using each config's seed) and updated `AGENTS.md` Rule 9 to require before/after DPS baseline comparisons on damage-affecting changes.

## 2026-11-16 (hit groups)
- Hits resolved by one branch now share a snapshot. Branch.execute (src/swtorsim/abilities.py) opens a `HitGroup` (src/swtorsim/events.py) when a branch holds 2+ damage actions (main + off-hand); each hit still calculates and lands in order, but its `on_damage_dealt` / `on_damage_taken` dispatches are parked and fire in hit order once every hit (including delayed ones) has landed. Buffs the first hit consumes (Pulverize on Dual Saber Throw, Priming Bolts on Priming Shot) now apply to the off-hand hit, matching live logs. Branches with one damage action, and abilities whose hits sit in separate branches (Vicious Slash + Dispatcher's Challenge), are unchanged. Added `Simulation.hit_group` (src/swtorsim/engine.py) and 13 tests in 	ests/test_hit_group.py.
- Verification: full `unittest discover` passes (405 -> 418). DPS baseline compare (single seed per config): `hatred_14gcd` and `marksmanship_sniper` bit-identical; `Anni_Mara` 31715.67 -> 28957.98, `Arsenal_Merc` 27218.81 -> 27630.98, `carnage_14gcd` 10371.00 -> 10410.00, `dirty_fighting_13gcd_uv` 42512.41 -> 42161.68 (single-seed RNG divergence). Same seed, 6M dummy, old vs new: Anni 31275.9 -> 30872.0, Merc 28071.7 -> 28024.0, Carnage 6517.5 -> 6181.0, DF uv 42348.3 -> 42508.2; Carnage 50 seeds: 6147.0 -> 6107.0.
## 2026-11-16 (hit groups: verification correction)
- The single-seed DPS numbers in the hit-group entry above are noise and should not be used to judge the change. Paired seeds (same seed, old vs new grouping, 300s fixed window, 6M dummy) give total-damage differences of: Anni_Mara +0.18% (SE 0.67, N=40), carnage_14gcd -0.20% (SE 0.35, N=60), Arsenal_Merc +0.11% (SE 0.28, N=40), dirty_fighting_13gcd_uv +0.68% (SE 0.28, N=40, t=2.4). No config loses damage significantly.
- Mechanism check, Anni_Mara, 30 paired seeds: average Dual Saber Throw off-hand hit 743 (old) -> 1352 (new), +82%.
## 2026-11-17 (hit groups: in-game confirmation, do not narrow)
- **Finding (confirmed against the live game):** hits that one branch lands together (main + off-hand damage actions in the same branch) are all calculated from the same state, as it was when that branch started. The unit is the branch, not the whole cast: hits an ability lands from separate branches still resolve one after the other. Anything one of those hits triggers, removals and gains alike, takes effect only after the whole branch has resolved. This is what `HitGroup` (`src/swtorsim/events.py`) does by parking every `on_damage_dealt` / `on_damage_taken` dispatch until the branch finishes. No code changed in this entry.
- **Do not narrow the deferral to buff removals only.** That variant was considered and is contradicted by the gain-direction test below: it would let a debuff or stack granted by the first hit boost the later hits of the same branch, which the game does not do.
- **Evidence, consume direction (a buff the first hit removes still applies to the other hits):** (1) Parsely log, Orkip, Marauder/Annihilation: the Dual Saber Throw off-hand hit carries Pulverize's +100%. (2) User's Mercenary parse: the Priming Shot off-hand hit is considerably higher with Priming Bolts stacks.
- **Evidence, gain direction (an effect the first hit grants does NOT apply to the other hits):** Battering Assault test, 2026-11-17, Orkip, Annihilation loadout, stats confirmed by the user to match `data/run_config/Anni_Mara.json` (not in a flashpoint/operation), operations training dummy with no armor debuff and no other abilities used. Battering Assault is one branch with three damage actions (main, off, main); Enraged Slash applies Beat Down (+5% melee damage taken, 45s) on its damage, and the hit also grants a Juyo Form stack. Log of the cast: Beat Down, Juyo Form and Power Surge (relic) all logged as gained at 0:00.02, then damage 3,384 (main 1) at 0:00.41, 248 (off) at 0:00.51, 3,368 (main 2) at 0:00.70, all non-crit.
- **Sim prediction used to read that cast** (600 fresh casts per scenario, Anni_Mara stats, relics removed, armor debuff off, Battering-Assault-only rotation): main 1 non-crit 3277-3750 in both scenarios. Main 2 non-crit 3507-4018 (crit 5826-6678) if the first hit's effects reach it (x1.07 in the sim = 5% Beat Down + 2% Juyo), 3278-3755 (crit 5445-6241) if they do not. Second cast with Beat Down already up: main hits 3505-4018 non-crit. Observed main 2 = 3,368, below 3505, so the effects did not reach it; main 1 and main 2 are near-equal and both inside the unbuffed range. The relic Power Surge on that cast can only bias damage upward, so it does not weaken the reading.
- **Observation about the combat log:** effect-gained lines (Beat Down, Juyo Form, relic surges) are stamped at the ability activation, before the damage lines of the same cast, even though the damage of that branch does not include them. Log order alone therefore cannot be used to decide whether an effect applied to a hit.
- **Limits of this evidence:** the gain direction rests on one cast. The calibration check (a second Battering Assault under Beat Down landing in 3505-4018) has not been done. Only same-branch hits were tested; abilities whose main and off-hand hits sit in separate branches (e.g. Vicious Slash) still resolve one after the other. The off-hand hit (248) is below the sim's range (273-410), consistent with the already-known open difference of real off-hand hits at about 0.8 of the sim's; that difference is unrelated to hit grouping and remains unresolved (combat math is frozen).

## 2026-11-17 (hit groups: in-game confirmation, 17-cast follow-up)
- **Source:** `combat_2026-11-17_00_28_32_173929.txt`, Orkip, Annihilation, 17 single Battering Assault casts on the operations training dummy, each a fresh cast (Beat Down is removed when combat ends about 6s after each cast, so no 45s wait is needed). 16 casts start with no Juyo Form; one (00:36:41) starts with Juyo already up (log shows it going to 4 charges) and is excluded from the numbers below. The single cast in the previous entry is the last cast of this log (00:37:16).
- **Main 2 (second main-hand hit), the deciding hit.** Non-crit, 7 hits: 3555, 3472, 3631, 3321, 3535, 3592, 3365 (mean 3496). Sim: 3278-3755 (mean 3528) if the first hit's effects do not reach it, 3507-4018 (mean 3775) if they do. Three hits (3472, 3321, 3365) are below 3507 and so impossible if the effects reached them; none is above 3755. Crit, 9 hits: 5726, 5905, 5851, 5826, 5899, 5897, 5871, 6050, 6044 (mean 5897). Sim: 5445-6241 (mean 5835) not reached, 5826-6678 (mean 6244) reached. One hit (5726) is below 5826; none is above 6241. The gain direction no longer rests on one cast.
- **Main 1.** Non-crit, 11 hits: 3382-3748 (sim 3277-3750). Crit, 5 hits: 5808-6027 (sim 5452-6242). Main-hand math matches the sim on this ability.
- **Relic surges do not apply to the cast that procs them.** Power Surge and/or Mastery Surge were logged at activation on 11 of the 17 casts, yet every main-hand hit of those casts is inside the unbuffed sim range (highest non-crit 3748 against a sim maximum of 3750).
- **Off-hand hit still reads low against the sim (open, unrelated to hit grouping, combat math frozen).** Non-crit, 5 hits: 321, 267, 318, 287, 249. Crit, 6 hits: 529, 528, 406, 487, 438, 393. Converting crits at the sim's 1.66 gives 11 non-crit-equivalent hits spanning 237-321, mean 283.5, against a sim range of 273-410, mean 343: ratio 0.83 (standard error about 0.025). Five of the 11 are below the sim's minimum. The off-hand hit missed or was dodged on 5 of 16 casts; the main hand never missed in 32 hits.
- **Juyo Form stack count (observation only):** the log shows Juyo Form applied with 1 charge on a fresh Battering Assault, and going to 4 charges on the next Battering Assault 16s later. The sim's multiplier after one fresh cast is 1.07 (5% Beat Down + 2% Juyo). Not investigated.

## 2026-11-17 (off-hand base ratio 0.30 -> 0.25, frozen formula changed with explicit one-time user permission)
- **Change:** `offhand_ratio = 0.30 + dual_wield_mod` is now `offhand_ratio = 0.25 + dual_wield_mod` in `calculate_hit` of `src/swtorsim/combat_math.py` and of its twin `src/swtorsim/combat_math_unbucketed.py` (plus the matching "(0.25 + val)" comment in each). Nothing else in the frozen combat math was touched. The user authorised this single edit explicitly on 2026-11-17; the freeze (AGENTS.md rule 1) otherwise stands.
- **Effect:** every off-hand weapon hit is scaled by 0.25 of off-hand weapon damage instead of 0.30 (x0.8333). With Dual Wield Mastery (stat 127, +0.25, Carnage / Combat only) the ratio is 0.50 instead of 0.55.
- **Evidence 1, Marauder (Annihilation), Battering Assault off-hand hit:** log `combat_2026-11-17_00_28_32_173929.txt`, Orkip, stats confirmed to match `data/run_config/Anni_Mara.json`, both sabers 2094-3141, 16 fresh casts. Non-crit (5): 249, 267, 287, 318, 321. Crit (6): 393, 406, 438, 487, 528, 529. Sim at 0.30: non-crit 273-410 (mean 343), crit 454-681 (mean 576); 5 of the 11 hits fall below the sim minimum. Sim at 0.25: non-crit 227-341 (mean 286), crit 379-565 (mean 473); all 11 hits inside. Non-crit-equivalent mean in game 283.5. Main-hand hits of the same casts match the sim (non-crit 3382-3748 in game, 3277-3750 sim).
- **Evidence 2, Mercenary (Arsenal), Rapid Shots off-hand hits (independent class, weapon type and log):** log `combat_2026-11-17_00_10_22_319503.txt`, Swampert, Mastery 17,676, Power 14,170, both pistols 1832-3403, no armor debuff on the dummy. 32 non-crit off-hand hits: 69-126, mean 96. Sim with those stats at 0.30: 80-152, mean 114.8. Sim at 0.25: 67-127, mean 96.1. Main-hand hits: sim 1327-1575 (mean 1449), in game mean about 1467 outside relic windows. Hands in this log were assigned by position inside each cast; one value that was clearly a main-hand hit was removed from the off-hand set.
- **Evidence 3, earlier Parsely parse (Orkip, Annihilation):** non-crit off-hand hits of Vicious Slash and Annihilate averaged about 543 in game against about 687 in the sim at 0.30 (ratio 0.79). At 0.25 the sim gives about 572 (ratio 0.95). Hit count for that average was not recorded.
- **Earlier Carnage proof still holds:** the "Test 10" entry (stat 127 is additive to the off-hand scalar; observed off-hand hit 965 inside 846-1,269 at 0.55) is consistent with the new base too: at 0.50 the range is 769-1,154 and still contains 965. Not independently re-tested on Carnage; a Carnage off-hand test is the remaining check (0.50 predicted).
- **Verification:** full `unittest discover` passes before and after (418 tests). DPS baseline compare (single seed per config, fights end on dummy HP so fight length shifts): `Anni_Mara` 28957.98 -> 30358.76 (+4.84%), `Arsenal_Merc` 27630.98 -> 27105.69 (-1.90%), `carnage_14gcd` 10410.00 -> 10261.29 (-1.43%), `dirty_fighting_13gcd_uv` 42161.68 -> 41423.08 (-1.75%), `hatred_14gcd` and `marksmanship_sniper` unchanged. The Anni_Mara increase is not a real gain from lower off-hand damage; it was not investigated further (single seed, different fight length).
- **References updated to `0.25 + val`:** `docs/modifier_bucketing_master_checklist.md` (two places), `tools/generate_master_bucketing_checklist.py` (the generator was edited by hand, not re-run) and the Test 10 docstring in `tests/test_empirical_parity.py`. `docs/modifier_bucketing_log.md` keeps its Test 10 numbers as recorded at `0.30` and gained a dated update note with the figures scaled to `0.25` (ceilings about 714 and 721, Option C about 769-1,154, observed 965 still decides for Option C). Full suite re-run after these edits: 418 tests pass.

## 2026-11-18 - Pre-combat casts no longer hit the dummy

- **Behavior:** any hit (`DamageHit`, `src/swtorsim/events.py`) created while the `PreCombatRunner` owns the player is dropped when it resolves, including delayed (projectile) hits. Effects a pre-combat ability aims at an enemy (e.g. the Eradicate DoT) are not applied (`abilities.py`, effect application). The precast still casts, spends resources and cooldowns, and applies self-buffs. The fight clock now starts with the first rotation hit, which lands as soon as the cast ends and the GCD allows.
- **Tests:** new `test_precast_never_damages_dummy_and_rotation_starts_clock`; `test_precast.py` expectations updated (no precast damage in the breakdown, clock starts at the rotation hit). Full `unittest discover`: 419 tests pass (418 before).
- **Not run:** DPS baseline compare (the baseline was not saved before editing). Only runs with a `pre_combat` / `precast` opener are affected.

## Loadout resolves abilities triggered by name (Shoulder Cannon missiles)

- **Cause:** `load_complete_loadout` loaded only the selected FQNs, so sub-abilities reached via `execute_ability` or the `custom` programmatic hook (`6855115466292073041`, `param2` = target FQN) were absent from `ability_db`; `handle_execute_ability` / `handle_custom_action` then returned silently. Shoulder Cannon built charges on the first cast but never fired missiles (`shoulder_cannon_custom` live, `shoulder_cannon_pyro_damage` PTS).
- **Fix:** `src/swtorsim/config_load.py` scans each loaded blueprint's JSON (`_referenced_ability_fqns`) and loads referenced `abl.*` FQNs transitively. Missing files still print the existing `[WARN] Blueprint file not found`.
- **Tests:** new `tests/test_loadout_referenced_abilities.py`. Full unittest suite 422/422 OK. DPS compare on the 6 runnable configs: 0.00% change (none use these sub-abilities).
- **Note:** at baseline `test_precast.PreCastCombatClockTests.test_precast_hardcast_ability_starts_clock_at_damage_land` failed once and passed on the later runs; not investigated.
- **Follow-up:** the sub-ability shares the display name "Shoulder Cannon", and `Player.build_ability_db` indexes names last-wins, so the first fix made the rotation's `shoulder_cannon` resolve to the missile sub-ability (it fired a missile on the first cast and never built charges). `load_complete_loadout` now returns dependency-only blueprints first so the selected ability indexes last. New test `test_selected_ability_indexes_after_same_named_sub_ability`. Verified with a traced dry-run: cast 1 builds charges, later casts fire the missile (needs Efficient Suit per game data).

## Extractor: dropped conditions inside an OR count as true (Shoulder Cannon / Efficient Suit)

- **Cause:** `_filter_condition_logic` removed dropped condition leaves (`DROPPED_CONDITION_TYPES`: InRange, IsAlive, IsEnemy, IsChanneling, IfWeaponType, IfCalledByEffect) the same way under AND and OR. Under AND that means "assumed true" (correct); under OR it means "assumed false". Shoulder Cannon's raw gate `InRange[10m] OR (InRange[20m] AND HasAbility efficient_suit)` (Efficient Suit = +10m range) shrank to `HasAbility efficient_suit`, so the missile and repeat casts required the talent.
- **Fix:** `src/extractor/abilities.py`: `_filter_condition_logic` returns `ALWAYS_TRUE_LOGIC` for a dropped leaf; an OR with a true operand is true, an AND drops true operands; a branch/ability whose whole gate reduces to true gets no conditions. Condition lists keep only ids the filtered logic references (`_conditions_for_logic`).
- **Tests:** new `tests/test_extractor_condition_logic.py` (logic cases + the raw `shoulder_cannon_custom/17/1` header now yields no conditions). Full unittest suite 429/429 OK.
- **Not done:** parsed data is unchanged until live and PTS are re-extracted (TODO). DPS compare pending re-extraction. 22 live abilities affected.

## Rotation Builder: Skill Tree drawer cut off with no scroll

- **Cause:** in `tools/rotation_builder_ui.html` the left panel's top block (Class/Discipline/Tactical/Implant/Relic selects + Skill Tree drawer) had `flex-shrink:0` inside an `overflow:hidden` panel. Opening the drawer made the block taller than the panel, so the lower tree rows were clipped and could not be scrolled to.
- **Fix:** the block is now `.loadout-top` (`flex: 0 1 auto; min-height: 0; overflow-y: auto`), so it scrolls when the drawer is open; the ability palette (`.palette-body`) keeps `min-height: 140px` so it stays usable. Closed-drawer layout is unchanged.
- **Tests:** UI-only CSS change, no unit test covers it. Verified in the browser (Assassin / Darkness, 768px window): open drawer scrolls, last tree row fully reachable. Full unittest suite 429/429 OK.

## Rotation: abilities whose game name has trailing whitespace never cast (Halted Offensive)

- **Cause:** the game names Lightning's tier-1 choice `"Halted Offensive "` (trailing space, live and PTS). `Player.build_ability_db` keyed abilities by `name.lower().replace(" ", "_")`, giving `halted_offensive_`, while the rotation builder's slug (`cast_timeline.ability_name_to_slug`) strips first and writes `halted_offensive`. The lookup returned `None` and `PriorityBlockStep` dropped the option without a trace entry, so a rotation with Halted Offensive above Saber Strike only cast Saber Strike.
- **Fix:** `src/swtorsim/entities.py` `build_ability_db` and `src/swtorsim/setup.py` (`passive_db` name alias register/unregister) strip the name before normalizing, matching the rotation slug. `src/swtorsim/rotation.py` `PriorityBlockStep` traces a pool option whose ability is missing from `ability_db` as "Ability not found in loadout" instead of skipping it silently.
- **Tests:** new `tests/test_ability_name_whitespace.py` (slug lookup for a trailing-space name; missing-ability trace). Full unittest suite 431/431 OK. DPS compare: all 6 saved configs unchanged (+0.00%; `dirty_fighting_13gcd` skipped, its rotation file is missing). The user's PTS Sorcerer Lightning rotation now casts Halted Offensive.

## Ability DB: keep the unstripped name key (Halted Offensive ignored Force cost modifiers)

- **Cause:** the previous entry replaced the `ability_db` name key with the stripped slug. `Player.calculate_resource_cost` (and the cast/cooldown/GCD helpers) still look abilities up by `name.lower().replace(" ", "_")`, which for `"Halted Offensive "` is `halted_offensive_`. The lookup returned `None`, so the ability had no tags and every tag-scoped cost modifier was skipped: Halted Offensive paid 50 Force under Lightning Effusion (-75% on Force attacks) while still consuming a charge, and missed the -10% Force attack cost reduction.
- **Fix:** `src/swtorsim/entities.py` `build_ability_db` stores both the stripped slug (rotation builder) and the unstripped one (name-based lookups). The frozen helper methods are untouched; their lookups resolve as they did before the previous change.
- **Tests:** `tests/test_ability_name_whitespace.py` adds `test_trailing_space_name_still_resolves_for_name_based_lookups`. Full unittest suite 432/432 OK. DPS compare: all 6 saved configs unchanged (+0.00%; `dirty_fighting_13gcd` skipped, rotation file missing). PTS Sorcerer Lightning trace: Halted Offensive now costs 7.5 Force under Lightning Effusion and 45 without.

## Triggers: a procing cast no longer consumes the charges its own proc granted (Lightning Effusion)

- **Cause:** Lightning Effusion (2 charges, -75% Force cost, consumed on `on_ability_post_activate` of Force attacks) is applied by a crit inside an activation. That same activation's post-activate dispatch then consumed one of the fresh charges, so a crit only discounted one following ability instead of two.
- **Fix:** each activation (`abilities.py` instant/channel path, `events.py` `CastFinishEvent`) sets a token on `sim.current_activation` (new attribute in `engine.py`) and passes it as `activation` in the post-activate context. `Entity.apply_effect` stamps every (re)applied effect with `applied_activation`. `TriggerManager.dispatch` skips a post-activate listener whose owner effect was (re)applied in that activation, unless the effect belongs to the activating ability itself (keeps self-cleanup-on-post-activate buffs working).
- **Tests:** new `tests/test_post_activate_same_activation.py` (skip in same activation, consume from an earlier one, own-ability effect still fires). Full unittest suite 435/435 OK. DPS compare: all 6 saved configs unchanged (+0.00%; `dirty_fighting_13gcd` skipped, rotation file missing). PTS Sorcerer Lightning trace: a crit leaves 2 charges and the next two Force attacks are discounted; Effusion uptime 62% -> 79%.

## Triggers: same-activation post-activate rule narrowed to "own entry effects still hear it"

- **Cause:** the previous entry exempted every effect of the activating ability from the same-activation skip. That exemption was not backed by data. A scan of live and PTS parsed data (including entry effects) finds 9 effects in active abilities that hear their own ability's post-activate: one entry effect (`thundering_blast` `Thundering Blast_7`, 25% Forked Darkness echo) and eight called effects (Translocate/Transpose `Benign Presence`; Take Cover/Crouch `Hot Pursuit`, `Calculated Pursuit`, `Cover Screen`), which all remove themselves. Dropping the exemption entirely broke Forked Darkness (2 -> 0 hits in a 60s PTS Lightning run); keeping it let Translocate remove the Benign Presence it had just granted.
- **Fix:** `src/swtorsim/triggers.py` `TriggerManager.dispatch` step 4b skips a post-activate listener whose owner effect was (re)applied in the current activation unless the effect is an entry effect (`effect_blueprint.entry`) of the activating ability.
- **Tests:** `tests/test_post_activate_same_activation.py` now covers proc skipped, earlier-activation effect consumed, own called effect skipped (Benign Presence), own entry effect fires (Thundering Blast_7), another ability's entry effect skipped. Full unittest suite 437/437 OK. DPS compare: all 6 saved configs unchanged (+0.00%; `dirty_fighting_13gcd` skipped, rotation file missing). PTS Lightning trace: 22,612.1 DPS, 2 Forked Darkness hits, Effusion 78.7% uptime (identical to the full-exemption run).

## Triggers: effects applied between the hits of a multi-hit branch no longer hear the earlier hits

- **Cause:** a branch with two or more damage actions parks every hit's `on_damage_dealt` / `on_damage_taken` until the branch ends (`events.HitGroup`), so a non-damage action placed between the hits ran before the earlier hits' triggers. Hemorrhaging Blast's entry branch is main-hand hit, `call_effect 2` (the debuff), off-hand hit: the debuff (listens for bleed `on_damage_taken`) heard the main-hand hit's Blood Choke detonations (Vital Shot and Shrap Bomb, from the Blood Choke tactical) and echoed both of them, about 3.5 extra Hemorrhaging Blast hits per cast. In game the debuff does not exist yet when the main-hand hit lands.
- **Fix:** `src/swtorsim/events.py` `HitGroup` registers itself in `sim.unflushed_hit_groups` (new, `engine.py`) until it flushes, and sets `flush_index` while each parked hit's triggers fire; new `open_hit_stamps(sim)`. `Entity.apply_effect` (`entities.py`) stamps a new effect with `hit_stamps` (open group, hits landed so far); a refresh keeps the original instance's stamps. `TriggerManager.dispatch` (`triggers.py`) step 4c skips a listener whose owner effect was applied after hit k of a group while hit k's triggers (and anything they set off) fire. Effects applied while the triggers fire, or before any hit, are unaffected, so the shared-snapshot behaviour (a buff the main-hand hit consumes still applies to the off-hand) is unchanged. `abilities.py` `Branch.execute` passes the sim to `HitGroup`.
- **Tests:** new `tests/test_hit_group_mid_branch_effect.py` (mid-branch effect hears only later hits, effect applied before the hits hears all, triggers set off by an earlier hit are not heard, unstamped effects unaffected, registry cleared on flush, sims without the registry). Full unittest suite 443/443 OK. DPS compare: 5 saved configs unchanged; `dirty_fighting_13gcd_uv` 41423.08 -> 42049.12 (+1.51%) at its seed, which is RNG divergence: over 12 seeds the mean is 42302.4 -> 42042.0 (-0.62%), Hemorrhaging Blast 3828.5 -> 3586.6 DPS, other abilities within noise. Trace at 2.61s: the 1985 / 3423 / 80 echoes after the two detonations are gone.

## Tests: Hemorrhaging Blast + Blood Choke on live data

- **Why:** the HitGroup mid-branch filter (previous entry) was only covered by stub listeners; this runs the real live `hemorrhaging_blast.json`, tactical `vir_dir.dmg_burst_01` (Blood Choke effects 4 and 5) and `vital_shot.json`.
- **Tests:** new `tests/test_hemorrhaging_blast_blood_choke.py`: 2 Hemorrhaging Blast hits and one hit per Blood Choke (no echo); damage order main-hand, off-hand, Blood Choke (Vital Shot), Blood Choke (Shrap Bomb) (parked main-hand triggers fire after the off-hand hit); main-hand miss: no debuff, the off-hand hit detonates both; a later Vital Shot is echoed (2 hits); with `open_hit_stamps` disabled the old 6 hits come back. No code change.

## Revert: mid-branch hit-stamp filter (step 4c) removed; Hemorrhaging Blast echoes both Blood Choke detonations again

- **Why:** the filter (entry "Triggers: effects applied between the hits of a multi-hit branch no longer hear the earlier hits") stopped the Hemorrhaging Blast debuff from echoing the Blood Choke detonations. The detonations are new bleed damage set off by the main-hand hit and resolve after the debuff is applied, and the game echoes them. Live logs, 226 Hemorrhaging Blast casts in 10 files: Hemorrhaging Blast hits per cast = 2 own + 2 per detonation (109 casts with both detonations: 6; 28 with one: 4; 76 with none: 2). The filter gave 2 for a cast with both. The debuff's echo branch only listens for `tag.abl.smuggler.bleed_ability`, which Hemorrhaging Blast's own hits do not carry, so it never echoed the main-hand hit itself.
- **Change:** removed `HitGroup.flush_index`, the `sim.unflushed_hit_groups` registry and `open_hit_stamps` (`events.py`, `engine.py`; `abilities.py` `Branch.execute` creates `HitGroup()` again), the `hit_stamps` stamping in `Entity.apply_effect` (`entities.py`) and dispatch step 4c (`triggers.py`). Kept: the HitGroup shared snapshot and step 4b (activation token, Lightning Effusion). The earlier entries stay as history.
- **Tests:** deleted `tests/test_hit_group_mid_branch_effect.py` (filter-only). `tests/test_hemorrhaging_blast_blood_choke.py` now expects 6 Hemorrhaging Blast hits and the order main-hand, off-hand, Blood Choke (Vital Shot), echo pair, Blood Choke (Shrap Bomb), echo pair; the stamping guard test is removed. Full unittest suite 441/441 OK (448 before: 7 filter tests removed).
- **DPS compare:** 5 saved configs unchanged; `dirty_fighting_13gcd_uv` 42049.12 -> 41423.08 at its seed 48 (single-seed RNG divergence); over 20 seeds the mean is 42094 -> 42333 (+0.57%), Hemorrhaging Blast +214.

## Docs: Engine Mechanics Reference (`docs/engine_mechanics.md`)
- New document describing how the engine assumes SWTOR combat works, in processing order: clock and event order, how GOM data becomes abilities / effects / branches, setup order, the decision loop and rotation steps, the cast sequence, effect application / refresh / ticks / removal, branch selection and result gates, every action, the hit pipeline and hit groups, proc dispatch filters, conditions, resources, Alacrity per timer, stealth / immunity / death, pre-combat. Rules carry an evidence label (log, data, choice) taken from the CHANGELOG.
- Section 18 lists open questions plus six code observations noticed while writing (not changed, not checked in game). Section 19 lists where `docs/architecture.md` and `docs/combat_math.md` disagree with the code.
- Docs only: no code touched, no tests run, no DPS impact.
- Follow-up (same day): the six observations were checked against all live and PTS parsed data and the shipped run configs; section 18 now holds the results. Real and damage-affecting: channel-end branches run twice (direct path plus their own bus subscription), so Madness Force Lightning and Balance Telekinetic Throw deal their end-of-channel hit twice (runtime: 10 executions for 5 channels). Newly found: else gates (`run_if_none_ran`) are not honored on the event bus (Combustible Gas Cylinder, Plasma Cell). Reached but harmless: listeners of a removed effect still running (Hatred Deathmark, 13 no-op runs). Reached by data only: percentage cooldown reductions on base cooldown (Berserk Frenzy -80%), unscaled `on_timer_expired` delay (Ataru Form_2, in the shipped Carnage loadout). Not reached: the stack-multiplier damage path and action-level conditions. No code changed; no shipped config casts the doubled channels.

## Fix: Channel-End Branches Run Once; Else Gates Honored on the Event Bus

- Channel end (`events.py :: ChannelTickEvent.resolve`): the natural end no longer runs the ability's own `on_channeling_ended` branches directly. Those branches sit on the channel's effect 1 (applied and bus-subscribed for the channel, all 27 in live and PTS data), so the bus dispatch already ran them, and they ran twice: Madness Force Lightning and Balance Telekinetic Throw dealt their end-of-channel hit twice (10 executions for 5 channels, now 5), and the PTS `execute_ability` channels (Recuperate, Recharge and Reload, Meditation, Seethe, Channel Hatred, Introspection) ran their end action twice.
- Channel interruption (`abilities.py :: Ability.cast` clip path, `handle_ability_cancel`): `on_channeling_ended` (`is_successful: false`) is now dispatched before `cleanup_channel_effects`. Before, cleanup unsubscribed effect 1 first, so a channel never heard its own interruption (Kolto Waves branch 5 never ran).
- Else gates (`triggers.py :: TriggerManager.dispatch`): `run_if_none_ran` is now applied on the bus, per owner effect and per event, as `Effect.execute_triggered_branches` does; checked before the rate limit and proc roll, so a skipped branch spends neither. Affects Combustible Gas Cylinder / Plasma Cell branch 4 with Superheated Shot / Scorching Bolts (the 25% branch no longer also rolls on a hit where branch 3 ran) and PTS Integrated Toxins branch 3 (never reached, its branches listen to different abilities).
- Tests: `tests/test_channel_end_once.py` (live Force Lightning end hit once per completed channel, none on interruption; live Kolto Waves hears its interruption), `tests/test_bus_else_gate.py` (gate skip / run, per event, per owner, rate limit untouched). Full suite: 449 tests OK.
- DPS baseline compare (6 shipped configs, same seeds; `dirty_fighting_13gcd` skipped, rotation file missing): all unchanged (Anni_Mara 30358.76, Arsenal_Merc 27105.69, carnage_14gcd 10261.29, dirty_fighting_13gcd_uv 41423.08, hatred_14gcd 41540.05, marksmanship_sniper 13300.54); no shipped loadout contains the affected abilities.
- Docs: `docs/engine_mechanics.md` (sections 6, 8, 9, 11 step 6b, 18 items 1-2 marked fixed), `docs/architecture.md` (clip order).

## Dirty Fighting configs load PTS data; `party_members` override check

- **Cause:** `load_run_config` reads the key `environment` (default `live`) and rewrites the `spec_path` to that environment (`resolve_env_extractor_path`). Neither Dirty Fighting config set it, so `dirty_fighting_13gcd_uv.json` (PTS path) loaded Live data, and every earlier CHANGELOG DPS figure for it (41423.08 at seed 48) is a Live-data number. `dirty_fighting_13gcd.json` also pointed at a missing rotation (`DirtyFighting.json`), so the baseline tool skipped it.
- **Fix (user files, by request):** both configs set `"environment": "pts"`; `dirty_fighting_13gcd.json` uses `data/extractor/pts/disciplines/gunslinger/dirty_fighting.json` and `DirtyFighting_pts.json`. The web dashboard is unaffected: its Live / PTS toggle sets the environment.
- **Code:** `src/swtorsim/abilities.py :: _resolve_target_overrides` tests `o_type == "party_members"` (was `in ("party_members")`, a substring test on a string). No override type tripped it.
- **DPS compare:** 5 configs unchanged; `dirty_fighting_13gcd_uv` 41423.08 -> 60913.15 (Live -> PTS data); `dirty_fighting_13gcd` now runs: 57147.55 (seed 42).

## Extractor deletes stale parsed files

- **Cause:** `build_abilities` / `build_talents` only wrote files, so abilities removed from the game stayed in `parsed/abl` (128 live and 6 PTS files dated before the last extraction, e.g. `agent/stim_boost_plus.json`, the old Shoulder Cannon variants).
- **Fix:** new `src/extractor/bkt.py :: prune_stale_json`; after writing, `build_abilities` (`parsed/abl`) and `build_talents` (`parsed/tal`) delete every `.json` they did not write this run and remove empty folders (no-op when nothing was written). None of the stale files is referenced by a shipped config, rotation or discipline file (the PTS rotations' `blood_sights_plus` is current in PTS).
- **Tests:** new `tests/test_extractor_prune_stale.py`. Parsed data changes on the next re-extract (TODO).

## Conditions: `from_actor: caster` counts only the caster's effects

- `src/swtorsim/requirements.py`: `entity_has_effect` / `get_entity_effect_stacks` take `source`; `has_effect`, `not_has_effect` and `has_effect_at_stack_charge_count` pass the caster when the condition says `from_actor: caster` (`_condition_source`). Effects match on `ActiveEffect.caster_ref`; an effect with no recorded applier still counts. Other values (`actor_1`, `target`) stay unrestricted (meaning not established; TODO).
- **Tests:** new `tests/test_condition_from_actor.py`. DPS compare: all configs unchanged with the filter on and off (single player, so every effect on the dummy is the caster's).

## Marksmanship deadlock: rotation, not engine

- `marksmanshipv2_sub30_crouch_test.json`, seed 42 (stall now at 198 s): step 21 (fixed Penetrating Blasts) fires at 12.1 energy; the 10-energy cost leaves 2.1, and every Penetrating Blasts tick branch requires `has_specified_resource_amount >= 4` (game data), so the channel ends after 0.37 s with no ticks and no Followthrough. Step 26 (`Sub 30: Takedown / Followthrough`) then waits for Followthrough forever. The earlier TODO note "energy was ~100" was wrong.
- Decision: the engine follows the data and a priority block keeps its wait semantics; the rotation needs an energy gate or a fallback (TODO). No code change.

## Web release rebuilt

- `tools/build_web_release.py` rerun (`dist/`, 5085 files). Browser check on a local server: dashboard loads with no console errors; a 100-iteration PTS Dirty Fighting batch ran in about 15 s (mean 54,816 DPS). The proc damage is labelled "Major Hemorrhaging (Dirty Blast)", which closes the old "Exploited Weakness" naming residual. Save / delete / rotation save in the browser were not tried (TODO).
- Full unittest suite: 456/456 OK.

## Hit groups: a single hit followed by more actions in its branch is grouped too (Shock casts Crushing Darkness)

- **Cause:** `Branch.execute` (`src/swtorsim/abilities.py`) opened a `HitGroup` only for branches with 2+ damage actions, so a branch with one hit followed by other actions fired the hit's `on_damage_dealt` / `on_damage_taken` before those actions ran. PTS Lightning Shock, branch 3 (Crushing Darkness DoT on the target, Convulsing Currents): damage, `call_effect 2`, `call_effect 6`. Effect 6 ("Shock_6") needs the Lightning Torrent buff (`force_lightning.json` effect 7, tag `force_lightning_lightning_buff`) and executes Crushing Darkness on its `on_pre_remove` 1 s later. The buff makes Shock crit and removes itself on Shock's crit `on_damage_dealt`, so it was always gone when `call_effect 6` checked it: Shock never cast Crushing Darkness (trace: buff_expire at the Shock hit, no Shock_6 applied).
- **Fix:** the group now opens when a damage action is not the branch's last action (covers the old 2+ damage case). The hit's triggers fire after the rest of the branch has run, the same shared-state rule confirmed in game for multi-hit branches (2026-11-17 entries). A branch whose only damage action is its last action is unchanged. Comments / docs: `events.HitGroup`, `engine.py` `hit_group`, `ARCHITECTURE.md`, `docs/engine_mechanics.md` 8.2 and 10.5.
- **Evidence:** data only (no log yet): with immediate dispatch, Shock_6's condition can never hold, since the buff that gates it forces the crit that removes it.
- **Tests:** new `tests/test_shock_lightning_torrent.py` on PTS data (Shock under the buff applies Shock_6, the buff is still consumed, Crushing Darkness executes once 1 s later; without the buff nothing is cast). It fails with the old rule. Full unittest suite 458/458 OK.
- **DPS compare (saved seeds):** Anni_Mara, Arsenal_Merc, carnage_14gcd, marksmanship_sniper unchanged; dirty_fighting_13gcd 57147.55 -> 56460.70 (-1.20%), dirty_fighting_13gcd_uv 60913.15 -> 60469.10 (-0.73%), hatred_14gcd 41540.05 -> 41147.63 (-0.94%). 20 paired seeds (old vs new rule): hatred -0.13% (SE 0.19), dirty_fighting_13gcd -0.20% (SE 0.40), dirty_fighting_13gcd_uv -0.10% (SE 0.16), all within noise; no ability moves beyond about 1.3%. PTS Lightning (user config, `L85_14gcd_red` build + stats override): +15.51% (SE 0.33); Crushing Darkness casts 67 -> 118 per fight and its DoT / Forked Darkness / Stormwatch follow. Trace: every Shock under the buff (9.6, 23.2, 38.6, 54.0 s) lands Crushing Darkness 1.0 s later.

## Channels: the rotation resumes on the enemy after a self-target channel (Force Barrier hp_ratio error)

- **Cause:** when a channel ended (naturally, cancelled during a tick, or cancelled by its own on_apply), the next decision was scheduled with the channel's target. For a self-target channel (`target_rule: "self"`, e.g. Force Barrier) that is the caster, so every later `PlayerReady` evaluated the rotation against the Player. CLI runs silently cast every later ability at the Sorcerer (PTS Lightning with Force Barrier first: 346 hits on the Sorcerer in 60 s, none on the dummy). The web GUI cast wrapper (`web_gui.py` `_wrapped_cast`) reads `tgt.hp_ratio`, which only `Dummy` has, and crashed with `AttributeError: 'Player' object has no attribute 'hp_ratio'`.
- **Fix:** the three channel paths now schedule the next decision with `caster.current_target` (fallback: the channel target), as cast-time abilities already do (`CastFinishEvent`): `events.py` `ChannelTickEvent.resolve` (channel over; cancelled during a tick) and `abilities.py` `Ability._start_channel` (cancelled by on_apply). Damage channels already target the enemy, so they are unaffected. The `on_channeling_ended` dispatch context still passes the channel target as `target` / `enemy_target` (unchanged).
- **Tests:** new `tests/test_self_channel_retarget.py` (PTS Force Barrier then Shock in a rotation: Shock hits the dummy, the player takes no damage, no `PlayerReady` carries the player). Both fail on the old code. Full unittest suite 460/460 OK.
- **DPS compare:** all 7 saved configs unchanged (+0.00%). PTS Lightning with Force Barrier as the first rotation step: the web GUI TEST run completes; CLI trace hits the dummy from the first ability after the channel, 0 hits on the Sorcerer.
## Cast Timeline: off-GCD casts in the same moment no longer hide each other (Snake Eyes + Illegal Mods)

- **Problem:** `tools/rotation_timeline_ui.html` `draw` placed every off-GCD icon at its exact cast time. Two off-GCD instants that go out together (DF UV rotation: Snake Eyes step 12 and Illegal Mods step 13, both at 106.36 s) drew on the same spot, so only the later one (Illegal Mods) showed. The cast data was correct (both casts present, step 12 and 13); only the drawing hid one.
- **Fix:** off-GCD icons that would overlap the previous off-GCD icon are pushed right (2 px gap); the amber off-GCD marker line in the GCD row stays at the real cast time. GCD-row icons are unchanged.
- **Tests:** UI only; no unit test covers the timeline page. Checked in the browser with the DF UV seed-1 casts around 106 s: Snake Eyes tile at x 8520.8, Illegal Mods at x 8546.8, both markers at x 8521.55. Full unittest suite 460/460 OK. `dist/timeline.html` is not rebuilt (run `tools/build_web_release.py`).
## Web release rebuilt (Cast Timeline off-GCD overlap fix)

- `tools/build_web_release.py` rerun so the website gets the Cast Timeline fix above. `dist/timeline.html` now matches `tools/rotation_timeline_ui.html`. Other `dist/` changes are the new cache-busting version stamp only (`index.html`, `rotation_builder.html`, `pyodide_client.js`); the asset bundle was repackaged from the current tree (5085 files).
- Not changed: off-GCD abilities still cannot be cast during a cast bar or channel (`docs/engine_mechanics.md` 5.3, kept by request). After a cast-time ability, an off-GCD step woken by its lead time waits for the cast to end, so two off-GCD steps with different lead times (DF Snake Eyes 0.5 s, Illegal Mods 0.25 s) go out in the same moment.
## Cooldowns now honor ablIgnoreAlacrity (Thermal Yield 60 s, not 55.8 s)

- **Problem:** `entities.py` `Player.calculate_cooldown` always divided by `(1 + Alacrity)` and never read `abl_ignore_alacrity`, unlike `calculate_recharge_time`, `calculate_cast_time` and `calculate_channel_duration`. Abilities whose game data sets `ablIgnoreAlacrity: true` got alacrity cooldown reduction anyway. Example: Pyrotech Thermal Yield (60 s, flag true) had a 55.8 s cooldown at 7.64% alacrity. Same flag on other cooldown abilities (Sonic Missile, Hydraulic Overrides, Quell, Energy Shield, ...).
- **Fix (user-approved change to a rule-1 method):** `calculate_cooldown` reads `abl_ignore_alacrity` from the ability (or its blueprint; also for string lookups) and, when set, returns the modified base `round(adjusted_base, 2)` with no alacrity or stat 274 term, same as the early return in `calculate_recharge_time`. Flat and percent stat 64 modifiers still apply. Unflagged abilities are unchanged.
- **Tests:** new `tests/test_cooldown_ignore_alacrity.py` (flag off scales with alacrity; flag on returns 60.0; flag on keeps a -2 s flat modifier; flag on through a string ability key). Full unittest suite 464/464 OK.
- **DPS compare:** all 7 saved configs unchanged (+0.00%). Pyrotech test05 config (not in repo, seed 18237, single debug run): 31654.2 -> 31667.8 DPS. Thermal Yield casts 6 -> 4, because its optional rotation slots come every 28 s and a 60 s cooldown misses every other one (casts at 2.4, 86.8, 170.8, 254.8 s).
## Web GUI: TEST run no longer crashes on a self-target pre-combat cast (Pyrotech Shoulder Cannon hp_ratio error)

- **Cause:** the TEST-mode cast wrapper (`web_gui.py` `_run_single_test_detailed` -> `_wrapped_cast`) read `tgt.hp_ratio` / `tgt.hp` from the cast's target to fill the combat log's target HP columns. A pre-combat step with `"target": "self"` (Pyrotech test07: Shoulder Cannon on self) casts on the Player, which has no `hp_ratio` (only `Dummy` does), so the run stopped at the first pre-combat cast with `'Player' object has no attribute 'hp_ratio'`. BATCH runs, `debug_sim`, `run_sim` and the builder preview have no such wrapper, which is why the same rotation ran there.
- **Fix:** the cast row's `target_hp` / `target_hp_pct` read the dummy (`target`), as the stall and deadlock rows already do. Display only: the cast still goes on the Player; damage, timing and results are unchanged. `Player` does not get `hp_ratio` (that would change caster-HP rule checks in `requirements.py`).
- **Tests:** new `tests/test_gui_self_target_cast_log.py` (Marksmanship config with a pre-combat Laze Target on self through `_run_single_test_detailed`: the run completes, the first cast row is Laze Target at 100% dummy HP, damage follows). It fails with the old code (same AttributeError). The test restores the engine settings its run config sets, so later tests (e.g. `test_hemorrhaging_blast_blood_choke`) keep the defaults. Full unittest suite 466/466 OK. Pyrotech test07 config through the GUI TEST path now completes.
## Tests: test_rotation_timeline_window restores engine settings

- **Problem:** `tests/test_rotation_timeline_window.py` changed process-wide engine settings and left them changed for later test modules: `SimulatorCastTimelineTests` loads `marksmanship_sniper.json` (projectile flight time on), and the `_dry_run` helper's `run_dry_run_preview` turns stem matching on. Harmless in the current order, but run before `test_hemorrhaging_blast_blood_choke` it made `test_debuff_echoes_a_later_bleed` fail (Vital Shot becomes a delayed `ProjectileImpactEvent` and the test checks before it lands).
- **Fix:** both places save `settings.snapshot_engine_settings()` and restore it with `apply_engine_settings` in a `finally`, as `tests/test_gui_self_target_cast_log.py` does. Test only; no source change.
- **Tests:** `test_rotation_timeline_window` then `test_hemorrhaging_blast_blood_choke` in that order: 24/24 OK (failed before). Full unittest suite 466/466 OK.

## Web GUI: Share Image (PNG summary card of a run, with the rotation)

- **What:** a new **Share Image** button in the simulator dashboard (next to Cast Timeline) draws the shown result as one PNG on a canvas and opens it in a dialog with **Copy Image** (clipboard) and **Download PNG**. The card has a header (class / spec, rotation, LIVE/PTS, level, mode, seed, date), KPI tiles (DPS with SD / median for BATCH, duration, execute DPS, crit rate, then P10-P90 for BATCH or rotation idle time for TEST), loadout (build, tactical, legendaries, relics, fight settings), the character sheet, the full ability breakdown with icons, and the rotation: pre-combat chips, opener and loop steps (number, type, block name, abilities with icons, OFF-GCD tags and rule text) and weave entries. It follows the dashboard's light/dark theme, is 1200 px wide at 2x resolution, and grows as tall as the content needs.
- **Data:** results now carry `rotation_snapshot` (`cast_timeline.rotation_snapshot`: the rotation's `pre_combat` / `sequence` / `weave` as loaded, plus icon / name / slug maps and an `off_gcd` map of the referenced abilities), in TEST (`_run_single_test_detailed`) and BATCH (`_aggregate_batch_results`, filled by `_run_batch_monte_carlo_detailed` and the Pyodide `aggregate_batch_slices`). The dashboard stores the selected item names and fight settings on each result (`_shareContext`) when the run finishes, so a run picked from Run History draws with its own setup. Display only: the simulation and its results are unchanged.
- **Web release:** `dist/` is not rebuilt; run `tools/build_web_release.py` to ship the button there.
- **Tests:** new `tests/test_share_image.py` (snapshot structure / names / icons / off-GCD from a stub ability db; the TEST and BATCH results of the Marksmanship config carry a snapshot covering every rotation ability id; the dashboard wires the button). Full unittest suite 473/473 OK. Checked in the browser: TEST (Annihilation) and BATCH (Marksmanship, 40 fights) cards in the dark and light themes, PNG encoding, no console errors. Copy to clipboard is refused inside the desktop app's preview pane (browser permission) and shows a message pointing to Download PNG; it was not checked in a regular browser.
## Web GUI: Share Image labels the raid-debuff toggle "Debuff Module"

- The card's fight-settings row for `training_dummy_armor_debuff` read "Armor debuff"; it now reads "Debuff Module" (the toggle applies all the Operation Dummy debuffs, not only armor). Label only. Full unittest suite 473/473 OK.
## Web GUI: Share Image choices (rotation on the card / separate image / off, full or compact), wording

- **Choices:** the Share Image dialog now has **Rotation** (On the card / Separate image / Off), **Rotation style** (Full / Compact) and an **Ability breakdown** checkbox. The dialog redraws on each change and remembers the choices in this browser (localStorage, read and written in try/catch). With "Separate image" it shows two images, Summary and Rotation, each with its own Copy Image and Download PNG (`..._rotation.png`). The rotation image has the same header (labelled ROTATION, with the run's DPS on the right) and footer.
- **Compact style:** each step is one tile of ability icons in priority order (left = first choice), numbered and outlined in its type color (Optional dashed, as in the Rotation Map); a cyan bar under an icon marks off-GCD; numbered markers point to a two-column CONDITIONS list under the lanes, where the same ability + conditions share one number. Weave entries form one "W" tile. A key line explains the marks. For BasicMaliPS (20 steps, 68 entries) the separate rotation image is 2,600 px tall in Full and 752 px in Compact.
- **Wording:** the character sheet shows one **Force/Tech Power** row (one value when both are equal, "force / tech" otherwise) instead of separate Force Power and Tech Power rows; the footer reads "SwtorSim is in beta, think critically".
- **Code:** `paintShareCard(p, res, icons, C, opts)` draws a summary or rotation image from `opts` (`kind`, `breakdown`, `rotation`: "full" / "compact" / null); `renderShareCanvas` and `buildShareImages` make the canvases; `showShareModal(res, icons, C)` holds the choices. Display only.
- **Tests:** `tests/test_share_image.py` gains `test_dialog_offers_rotation_placement_and_style`. Full unittest suite 474/474 OK. Checked in the browser: Hatred (BasicMaliPS, BATCH) separate + compact, Annihilation (TEST) on the card + compact without breakdown and separate + compact, Marksmanship (TEST, weave) separate + compact; heights for all five rotation choices on BasicMaliPS; no console errors.
## Share Image: ability breakdown always on; rotation image in the Rotation Builder (shared tools/share_image.js)

- **Breakdown:** the Ability breakdown checkbox is gone; the summary card always has the breakdown.
- **Shared script:** the Share Image painter and dialog moved from `tools/simulator_ui.html` into `tools/share_image.js` (`window.ShareImage`), served as `/share_image.js` by the simulator (`web_gui.py`) and the builder (`data/rotation_builder.py`) and copied to `dist/share_image.js` by `tools/build_web_release.py` (step 7b), like `rule_form.js`. The simulator keeps `captureShareContext` and a thin `openShareImage` that calls `ShareImage.open(ACTIVE_RESULT, { placement: true, ... })`.
- **Rotation Builder:** a new **Image** button next to Save / Download opens a "Rotation Image" dialog with the rotation image only and the Rotation style choice (Full / Compact). `openRotationImage` builds the rotation data from the builder's current steps (`builderRotationSnapshot`: pre-combat, sequence, weave, plus names / icons / off-GCD from the loaded loadout, tactical names from its tacticals). The header shows class / spec, the rotation file name, LIVE/PTS and a "ROTATION BUILDER" tag instead of run mode, seed and DPS; the footer has no seed. Unsaved edits are included.
- **Line endings:** `tools/rotation_builder_ui.html` was LF-only in the working copy; it is CRLF again (git shows only the 53 added lines).
- **Tests:** `tests/test_share_image.py`: UI contract tests now check the shared script (dialog choices, no breakdown checkbox), the builder wiring and the web release copy; new `ShareImageScriptRouteTests` fetch `/share_image.js` from both servers. Full unittest suite 478/478 OK. Checked in the browser: simulator (Annihilation, separate + compact; Rotation and Rotation style controls only, breakdown on the summary), builder (BasicMaliPS Full: 2,600 px, same as the simulator's separate rotation image; Annihilation Compact with pre-combat tactical names: 634 px, same as the simulator); no console errors. `dist/` is not rebuilt.

## Off-GCD default lead 0.1s; rotation-wide default lead editable in the Rotation Builder
- **Engine (`src/swtorsim/rotation.py`):** `DEFAULT_OFF_GCD_LEAD_TIME` 0.4 -> 0.1. New top-level rotation-file key `default_lead_time` (seconds, >= 0), read by `resolve_default_lead_time` into `Rotation.default_lead_time`; `get_next_lead_time` uses it for off-GCD fixed / optional / weave steps and priority-pool options with no `lead_time` of their own (and, for pool options, no block lead). Invalid or negative values fall back to 0.1. Step, pool-row and block leads still win; on-GCD steps still get no lead.
- **Builder backend (`data/rotation_builder.py`):** new `normalize_default_lead`; `build_rotation_file_data(..., default_lead_time=None)` writes the wrapper when it is set; `/api/rotation` returns it; `run_dry_run_preview` passes it to the preview `Rotation`. Same for the web build: `pyodide_bridge.py` (`LOAD_ROTATION`, `FORMAT_ROTATION`, `SAVE_ROTATION`) and `tools/web/pyodide_client.js` (save).
- **Rotation Builder UI (`tools/rotation_builder_ui.html`):** new **Default lead** input in the timeline toolbar (empty = engine default 0.1, placeholder shows it). Saved, loaded, imported/applied from JSON, cleared, undo/redo-tracked and sent with the preview; changing it marks the preview stale. Per-step, pool-row and weave lead inputs are now empty when the step inherits and show the inherited lead as placeholder (pool rows: block lead, else rotation default); clearing one removes its `lead_time` (pool rows used to store `NaN`). The Sub 30 helpers no longer write an explicit 0.4 lead on off-GCD execute options. `ENGINE_DEFAULT_LEAD_TIME` (JS) mirrors the Python constant.
- **Docs:** `ARCHITECTURE.md`, `docs/engine_mechanics.md`, `docs/feature_plans/09_rotation_tuner.md`.
- **Tests:** new `tests/test_default_lead_time.py` (engine default, rotation override for fixed / optional / pool / weave, step lead precedence, invalid values, builder normalize / file wrapper / round trip, JS constant matches Python). `tests/test_optional_lead_time.py`: two tests hard-coded the 0.4 default; they now use `DEFAULT_OFF_GCD_LEAD_TIME` (the channel test runs 3.5s so the later weave still lands). Full unittest suite 489/489 OK.
- **DPS (dps_baseline, same seeds):** Anni_Mara 30358.76 -> 30360.53 (+0.01%), Arsenal_Merc 27105.69 -> 27123.08 (+0.06%), hatred_14gcd 41147.63 -> 41149.63 (+0.00%), marksmanship_sniper 13300.54 -> 13303.62 (+0.02%); carnage_14gcd, dirty_fighting_13gcd, dirty_fighting_13gcd_uv unchanged (explicit leads). Checked in the browser (Arsenal_Merc): toolbar input, inherited placeholders, save payload, undo, stale flag; preview off-GCD cast moves 0.30s earlier with 0.4 vs default. `dist/` is not rebuilt.

## Tests and tools follow the renamed run configs (PR #21)
- PR #21 renamed or replaced the run configs: `hatred_14gcd` -> `Hatred`, `carnage_14gcd` -> `Carnage`, `marksmanship_sniper` -> `Marksmanship`, `dirty_fighting_13gcd_uv` -> `Dirty Fighting` (and others). 26 local tests / tools still opened the old files (73 errors). They now point to the new names: 24 test files, `tools/debug_sim.py` and `tools/inspect_hit_modifiers.py` (usage text). The tracked tests were already updated upstream and are unchanged.
- The new configs are different setups (e.g. `Hatred` is a level-85 PTS build with a 1.3s GCD, `gcd_stall` 0.3 and the generic damage tactical), so the tests that encoded the old setup were adjusted to keep testing the same behavior:
  - `tests/test_optional_lead_time.py`: expected times come from the build's GCD (`player.calculate_gcd()`) instead of a hard-coded 1.4s.
  - `tests/test_rotation_stall.py`: stall start / duration use the build's GCD.
  - `tests/test_gcd_stall.py`: the "default is 0" check loads a copy of the config without `gcd_stall` (the shipped config sets 0.3).
  - `tests/test_high_bugs_batch2.py`: the live-environment check uses `Carnage.json` (`Hatred.json` is now PTS).
  - `tests/test_tactical_swap.py`, `tests/test_precast.py`, `tests/test_builder_pre_combat.py`: the swap target is now the Hatred tactical `abl.itm.tactical.sow.inq_con.sin_shad.hat_sen.dmg_sust_01`, since the config's own tactical is the generic one they used to swap to.
- Line endings of the edited files kept as CRLF. Full unittest suite 507/507 OK.

## Hatred and Darkness presets load as PTS
- `data/run_config/Hatred.json` and `Darkness.json` point at PTS discipline files and their rotations use `execution` (PTS Hatred / Darkness `assassinate_plus`, named "Execution"), which does not exist in live data. They had no `environment` key, so `load_run_config` defaulted to live and rewrote the spec path to the live file: CLI, tests and `dps_baseline` ran them on live data with every `execution` step silently skipped, while the Rotation Builder (environment from the spec path) ran them as PTS. Both now set `"environment": "pts"`. `Immortal.json` also points at PTS data but its rotation runs the same on live and PTS, so it is unchanged.
- Known leftover (not changed): `data/rotations/assassin/hatred/BasicMali.json` still has two `assassinate` entries ("MPRIO 2 Window", "Eradicate_block"); `assassinate` does not resolve in the PTS Hatred loadout, so those entries are skipped.
- **Tests:** `tests/test_simulation_integration.py` (`setUp`) and `tests/test_extracted_load.py` (`test_hatred_run_config_loads`) load `Hatred.json` with `environment="live"`: they are written for live data (live `PARSED_DIR`; direct loadouts follow the global data environment that `load_run_config` sets). Full unittest suite 507/507 OK.
- **DPS (dps_baseline, same seeds):** Hatred 47919.19 -> 62790.40 (+31.03%), Darkness 19449.37 -> 24115.98 (+23.99%); Annihilation, Arsenal, Carnage, Dirty Fighting, Immortal, Marksmanship unchanged.

## 2026-11-25 Instant effects are announced on the bus (Tactical Advantage / Upper Hand granters)
- **Bug:** Corrosive Return (Lethality utility, row 23 left) never granted Tactical Advantage. Tactical Advantage (`abl.agent.tactical_advantage` effect 1) gains a stack only on `on_effect_received` of an effect tagged `ta_granter`; Upper Hand does the same with `uh_granter`. Every such effect in the data is instant (no duration, not passive: Corrosive Return 2, Fatality 4, Lethal Strike 5, Backstab 5, Holotraverse 3, Tactical Stims 2, Brutal Return, Point Blank Shot, ...; each only carries the tag and a no-op `custom` action). `Effect.execute` ran an instant effect's `on_apply` branches without dispatching `on_effect_applied` / `on_effect_received` (only `Entity.apply_effect`, used for persistent effects, did), so none of those grants ever landed. Tactical Advantage came only from `ta_builder` post-activates (Shiv, Toxic Blast, Stim Boost).
- **Fix:** `src/swtorsim/abilities.py :: Effect.execute` dispatches `on_effect_applied` and `on_effect_received` for an instant effect (after its conditions, immunity and pre-combat checks pass, before its `on_apply` branches), with the same context `Entity.apply_effect` builds (target = the effect's target, the effect's tags, `include_effect_refreshes` false). All `ta_granter` / `uh_granter` effects are routed to the player (passive owners, or a `caster` target override on the active ones), so `on_effect_received` target matching reaches Tactical Advantage / Upper Hand. Other tag listeners that now also hear instant effects: Blind to Pain (`rage_spender`), Tranquil Endurance (`focus_spender`), Rolling Boil, interrupt / stun / root / `break_cover` listeners (all `break_cover` instant effects land on the enemy, so the player's Take Cover / Crouch do not hear them).
- **Corrosive Return still does not grant in Corrosive Assault rotations:** its branch needs the operative to hold no Tactical Advantage when the Corrosive Assault hit's `on_damage_dealt` fires, and the stack Corrosive Assault spends is removed later, at its `on_ability_post_activate`. Whether post-activate should come first for instants is open (see TODO); the user's in-game "1 stack -> 1 stack" result may be Fatality's refund.
- **Tests:** new `tests/test_instant_effect_announce.py` (7 tests; PTS Tactical Advantage + Corrosive Return blueprints: an instant granter received by the player grants a stack, received by the dummy grants nothing, Corrosive Return grants only with no stack up and honors its 10s rate limit; synthetic: an instant effect is announced to its receiver, not when its conditions fail). 4 of them fail on the old code. Full suite: 506 run, 18 failures / errors, all pre-existing and identical to the baseline run (16 `Invalid run config` from unknown tactical FQNs in run configs used by tests, `test_live_config_resolves_live_environment`, `test_sniper_has_casts_and_channels_with_ticks`).
- **DPS (dps_baseline, same seeds):** Lethality 47250.17 -> 51006.06 (+7.95%; Fatality's "next Corrosive Assault regrants Tactical Advantage" now lands, 13 refunds in one debug run next to 18 Shiv and 23 Toxic Blast grants). Darkness, Dirty Fighting, Hatred, Immortal, Pyrotech unchanged. Annihilation, Arsenal, Carnage, Marksmanship (unknown tactical FQN) and Fury (unverified bucket for `stat_cbt_force_damage_dealt_modifier`) skipped by the tool in both runs.

## 2026-11-25 Instant abilities dispatch on_ability_post_activate before their entry effects
- **Change:** `src/swtorsim/abilities.py :: Ability.cast`: for an instant ability, `on_ability_post_activate` is dispatched before the entry effects execute (it used to come after). Timed casts (post-activate at cast finish, after the entry effects), channels (after the channel start) and casts reduced to 0s (entry effects, then post-activate, as a cast finish) are unchanged. Damage triggers still fire per branch (`HitGroup`), so the Vicious Slash + Dispatcher's Challenge log (main-hand hit removes the buff before the separate-branch off-hand is calculated; 5 of 6 off-hand hits non-crit) still holds. An earlier idea, holding every damage trigger until after post-activate, was dropped because that log contradicts it.
- **Why (data that only works in this order):** Energize (Darkness) grants Energize_3 (+50% Force crit damage on Shock, 1s) at Shock's post-activate while Recklessness is up, and Shock's own `on_damage_dealt` removes Energize: with the old order Energize_3 was never granted (0 in a Darkness debug run with 7 Recklessness casts). War Machine (Tactics) marks Adrenaline Rush at its post-activate and Adrenaline Rush's entry effect reads that mark. Corrosive Return / Brutal Return refund the Tactical Advantage / Upper Hand that Corrosive Assault / Brutal Shots spend at post-activate, when the hit lands with no stack left; the user reports a Corrosive Assault at 1 stack ends at 1 in game (not yet repeated with Fatality ruled out, since Fatality also refunds).
- **Side effects (not checked in game):** buffs granted at an instant's post-activate now also apply to that cast's hits (~190 cases in PTS data, e.g. Shock Trooper's +10% damage on the Flaming Fist that grants it, Tactical Advantage crit on the Shiv / Toxic Blast that grants it, Juyo Form on Force Rend). Tactical Advantage / Upper Hand spenders (Corrosive Assault, Laceration, Toxic Haze, Brutal Shots, Sucker Punch, Bushwhack) no longer get the spent stack's generic +5% crit (and set-bonus +5% damage) on their own hit. Six defensive entry conditions (Adrenaline Rush / War Machine, Kolto Overload / Advanced Shielding, Dark Ward / Kinetic Ward / Ward of the Continuum) now see the state their own post-activate sets.
- **Tests:** new `tests/test_post_activate_before_instant_hits.py` (5 tests on PTS Darkness / Lethality run configs: Energize_3 is up when Shock is calculated under Recklessness and absent without it, Shock still removes Energize; Corrosive Assault at 1 stack ends at 1, at 2 ends at 1, at 1 without Corrosive Return ends at 0). The two positive tests fail with the old order. Full suite: 511 run, same 18 pre-existing failures / errors as before.
- **DPS (dps_baseline, same seeds, vs the instant-effect fix above):** Lethality 51006.06 -> 53269.32 (+4.44%, Corrosive Return refunds), Pyrotech 43460.65 -> 43700.35 (+0.55%, Shock Trooper's damage bonus on the granting Flaming Fist), Darkness 24115.98 -> 24155.02 (+0.16%, Energize_3). Dirty Fighting, Hatred, Immortal unchanged; Annihilation, Arsenal, Carnage, Marksmanship, Fury skipped in both runs (config errors).

## 2026-11-26 Lifecycle triggers roll their proc chance (Forked Darkness on Crushing Darkness ticks)
- **Bug:** `Effect.execute_triggered_branches` (`src/swtorsim/abilities.py`) read `proc_chance_percent` only for `on_stack_charge_decreased`. Every other lifecycle trigger (`on_tick`, `on_apply`, `on_refresh`, `on_stack_charge_increased`) ran its branch every time, and stat 228 (`STAT_eff_trigger_proc_chance_percent_modifier_fixed`) was never added on this path. Lifecycle triggers never reach the `TriggerManager`, which is where the roll lived. Reported for Lightning on PTS: Polarity Shift casts were the same with Death Channel and Convection Burst. The Crushing Darkness DoT's 25% Forked Darkness call fired on every tick (243 forks on 243 ticks in one 600s run), so Conduction (-1s Polarity Shift cooldown per fork) got about 4x too many forks and Death Channel's +25 points had nothing to add.
- **Change:** for triggers in `_LIFECYCLE_TRIGGERS`, `execute_triggered_branches` reads the trigger's `proc_chance_percent` and adds the caster's stat 228 bonuses, matched as on the bus (ability FQN, trigger tags + owning effect tags). New `src/swtorsim/triggers.py :: effective_proc_chance` holds the bonus rule; `TriggerManager.dispatch` now calls it instead of its inline copy (same behavior). The roll is still done by `Branch.execute`, after the branch conditions, so a branch whose conditions fail draws no random number. Bus triggers are unchanged and never pass through this path, so no trigger is rolled twice. No formula touched.
- **Data affected (live and PTS):** only 4 lifecycle branches have a chance below 100%, all `on_tick` calling one bonus damage hit: Crushing Darkness -> Crushed (Forked Darkness) 25%, Mind Crush -> Crushed (Mental Momentum) 25%, Incendiary Missile / Incendiary Round -> Burning (Eruptive Flames) 60% (Eruptive Flames talent). Deathmark's stack refund now also gets stat 228 bonuses (none exist for it in current data).
- **Tests:** new `tests/test_lifecycle_proc_chance.py` (7: tick fires under / not over the chance, stat 228 on the effect tag raises it, stat 228 for another tag does not, no-chance branch draws nothing, failed conditions draw nothing, on_apply chance is rolled). Full suite: 532 run, same 19 pre-existing failures / errors as before (identical set).
- **DPS (dps_baseline, same seeds):** Darkness, Dirty Fighting, Hatred, Immortal, Lethality, Pyrotech unchanged (+0.00%). Annihilation, Arsenal, Carnage, Marksmanship (unknown tactical FQN) and Fury (unverified bucket) skipped by the tool in both runs.
- **Lightning PTS (temporary run config, 10 seeds x 600s, Convection Burst / Death Channel):** priority-block rotation: Polarity Shift 12 / 12 casts -> 9 / 10, average gap 52s / 52s -> 70s / 63s, Crushing Darkness forks 332 / 332 -> 79 / 158, DPS 48932 / 49369 -> 44583 / 46895. `Lightning1_PTS_optimized` rotation: 11 / 11 -> 9 / 9.7 casts, gap 57s / 57s -> 72s / 66s, forks 253 / 253 -> 58 / 122, DPS 43815 / 44147 -> 39959 / 41410. The ">90s between Polarity Shifts" part of the report was not reproduced in any setup.
- **Not done:** `dist/` web bundle not rebuilt (`tools/build_web_release.py`).

## 2026-11-27 Web debugger foundation: generated traced engine (proc evaluation log)
- **What:** `tools/gen_debug_engine.py` reads the real `src/swtorsim/triggers.py`, applies anchored logging-only patches, and writes `src/swtorsim/debug/generated/triggers_traced.py`. Engine files are not edited. Every anchor must match exactly once, so an engine change that moves one makes the generator fail instead of letting the copy drift. `--check` reports a stale copy.
- **Logged per evaluation** (`TriggerManager.proc_log`): `fired`, `branch_did_not_run`, `roll_failed` (base chance, effective chance, draw), `blocked_icd` (interval, remaining), `skipped_else_gate`, `skipped_same_activation`. Pure filter rejects (tags, spec, target) are not logged. The roll draws exactly as the real code does (same RNG calls).
- **Install:** `src/swtorsim/debug/traced_run.py :: traced_engine()` rebinds `engine.TriggerManager` for the duration of a `with` block only.
- **Tests:** new `tests/test_debug_traced_triggers.py` (5): generated file matches the real engine (drift guard), same procs and same RNG end state as the real manager over 400 hits at 30% with a 3s ICD, outcomes and numbers logged, Hatred full run (same seed) deals identical total damage traced vs real, swap undone after the block.
- **Test run:** 548 tests, 3 failures + 16 errors, identical to the pre-change baseline (543 tests, same 3 + 16; setUpClass / data-dependent tests, not touched).
- **DPS:** no engine file changed, so `dps_baseline` was not run.
- **Not done:** lifecycle-trigger rolls (`abilities.py :: Effect.execute_triggered_branches`) are not traced yet; proc measurement (replay from seed), trace JSON export and the web UI are open (see TODO).

## 2026-11-27 Measure proc: replay trials against the recorded proc chance
- **What:** `src/swtorsim/debug/proc_measure.py :: measure_proc` rebuilds the fight with the original seed, runs it to just before an anchor time (identical state), reseeds the RNG per trial, runs through a window and counts the proc's rolls in the traced `proc_log`. Reports observed vs expected rate (99% Wilson interval, z-test), fires per trial and a verdict (`consistent` / `MISMATCH`). Stops at the trial cap, at precision (half-width 2 points), or on a decisive mismatch (|z| >= 4). `make_sim_builder` loads a run config once and installs the traced `TriggerManager`; `summarize_proc_log` lists every proc rule with outcome counts. CLI: `tools/measure_proc.py <config> --list | --proc <name> [--at T] [--lead S] [--trials N]`.
- **Window 0** measures the roll alone. **`--lead S`** starts S seconds earlier so the action leading to the roll runs too (crit gating, hit-group dedupe, rolls per action).
- **Check on Hatred (seed 42):** Bloodletting 31.0% observed vs 30.0% expected over 300 trials (consistent); with `--lead 1.5 --at 20`, 29.3% over 900 rolls.
- **Tests:** new `tests/test_debug_proc_measure.py` (9): Wilson interval, correct chance consistent, distinct trial seeds, wrong chance flagged and stops early, guaranteed proc that misses, rolls outside the window ignored, summary counts, a real Hatred proc matches its recorded chance.
- **Test run:** 557 tests, 3 failures + 16 errors, identical to the baseline set. No engine file changed; `dps_baseline` not run.
- **Not done:** each trial replays from t=0 (cost grows with the anchor time; 300 trials at 18s took 18s); lifecycle-trigger rolls not traced; UI and Pyodide bridge.

## 2026-11-27 Lifecycle procs traced (on_apply, on_refresh, on_tick, on_stack_charge_*)
- **What:** `tools/gen_debug_engine.py` now also generates `src/swtorsim/debug/generated/abilities_traced.py`: patched copies of `Branch.execute` (the roll) and `Effect.execute_triggered_branches` (the evaluation). `debug/traced_run.py :: traced_engine()` swaps them in for the `with` block only (class attributes, restored on exit); engine files are untouched. The file is executed with the real `abilities` globals, so it is not importable on its own.
- **Logged** into the same `sim.triggers.proc_log` as bus procs (`kind: "lifecycle"`): `fired`, `roll_failed` (draw), `blocked_condition` (branch conditions failed, no draw), `skipped_else_gate`; with `base_chance` (before stat 228) and `chance` (after). Bus records now carry `kind: "bus"`. Same RNG draws and order as the real code (the roll is moved into a local, nothing else).
- **Tools:** `tools/measure_proc.py --list` shows the kind column; Measure proc works on lifecycle procs through the same `proc_log`.
- **Tests:** new `tests/test_debug_traced_lifecycle.py` (8, self-contained fixtures): fired / failed roll logged with numbers, stat 228 shows in `chance` not `base_chance`, no-chance branch fires with no draw, failed conditions logged with no draw, `on_apply`, same results and RNG end state as the real code over 3 seeds x 200 ticks, swap undone after the block. The drift guard in `tests/test_debug_traced_triggers.py` covers the new generated file.
- **Test run:** 565 tests, 3 failures + 16 errors, identical to the baseline set. No engine file changed; `dps_baseline` not run.
- **Not verified end to end:** no saved run config has a lifecycle proc with a chance (Hatred: 10 lifecycle fires, all without a chance), so a real-fight Measure proc of a lifecycle proc (e.g. Forked Darkness) needs a Lightning config.

## 2026-11-27 Measure proc: parallel trials
- **What:** `proc_measure.py :: ParallelTrials` runs trials on worker processes (each loads the run config once); `measure_proc(..., run_batch=, batch_size=)` consumes the results in trial order and applies the stop rule after every trial, so the result is identical to the serial run (same per-trial seeds, trials past an early stop are discarded). CLI: `tools/measure_proc.py ... --workers N` (default 1).
- **Measured (Hatred, Bloodletting, `--lead 1.5 --at 20`, 300 trials):** serial 18.9s, 6 workers 3.7s, identical result (29.33% over 900 rolls).
- **Why not a snapshot:** deep-copying the simulation after the prefix would be faster still, but a closure or lambda that keeps a reference to the original objects would silently give wrong state; replay stays exact.
- **Tests (+3 in `tests/test_debug_proc_measure.py`):** batch runner equals serial for batch sizes 1 / 7 / 32 / 500; early stop ignores trials past the stop point; 2 worker processes equal the serial result on a real Hatred proc.
- **Test run:** 568 tests, 3 failures + 16 errors, identical to the baseline set. No engine file changed.

## 2026-11-27 Web debugger: trace payload, local server, UI
- **What:** `tools/debugger.py` starts a local server (`src/swtorsim/debug/web_debugger.py`, default port 8770) serving `tools/debugger_ui.html` and a JSON API. `src/swtorsim/debug/debug_api.py` holds the transport-neutral functions: `configs`, `trace` (one traced fight: summary, damage / cast events with hit math, buff windows, and the proc log in columnar form with exact raw times), `measure` (Measure proc for one trigger rule, optional worker processes). Only new files; no existing engine, bridge or web_gui file changed.
- **UI:** timeline (damage, casts, one lane per chosen proc with outcome rows, buff lanes; wheel zoom, drag pan, click select); proc table (evaluations, fired, roll failed, ICD, conditions, expected vs observed rate); details panel: "why this number" (hit math), procs evaluated at that hit, why a proc did or did not fire (roll vs chance, ICD time left, failed conditions, else gate), "nothing evaluated here" for a click on an empty spot of a proc lane, and a Measure proc form (lead, trials, workers) with the interval drawn against the expected chance.
- **Builder:** `make_sim_builder` now builds the fight like a real single run (run config for the tactical, GCD stall, incoming attacks), optional per-simulation `CombatTracer` (`with_tracer`), `dummy_hp` / `duration` overrides. Check: a traced run and an untraced run have identical proc logs and total damage.
- **Bug found while testing the UI:** rounding the raw time to 4 decimals moved the replay anchor past the evaluation and every measurement found no rolls; raw times are now exact (regression test).
- **Tests:** new `tests/test_debug_api.py` (7): columnar rows and exact raw time, only listed configs resolve, trace payload shape and JSON-serializable, tracer does not change the fight, measuring from a trace row finds its rolls, page / config list / 404 / error routes.
- **Test run:** 575 tests, 3 failures + 16 errors, identical to the baseline set. No engine file changed; `dps_baseline` not run.
- **Not done:** the browser-only (Pyodide) build does not include the debugger (the generated files and API are not in `dist/` and not wired to `pyodide_bridge.py`); run diff; lifecycle-proc real-fight check.

## 2026-11-27 Exact check (forced-draw sweep) for proc rolls
- **What:** `proc_measure.py :: sweep_proc` replays the fight to a roll, forces that rule's draw to every value 1..100 (`--step` / API `step` for finer grids) and counts the passes. A roll passes when `draw <= chance`, so a 30% chance must give exactly 30 passes. It also checks the passes form one block (monotonic in the draw) and the two draws at the edge: `chance` passes, `chance + 0.000001` fails. No sampling error; covers one roll at one instant (use Measure proc with a lead for an action's several rolls). Chance missing or >= 100: reported as "no roll".
- **Hook (generated copy only):** `tools/gen_debug_engine.py` adds `forced_draws` ({rule key: draw}) to the traced `TriggerManager`, honored at the bus roll (`_forced_draw`) and the lifecycle roll (`Branch.execute` copy). The engine still consumes its normal random number, so nothing else in the fight shifts; with nothing forced behavior is unchanged (parity tests still pass). Engine files untouched.
- **Interfaces:** `tools/measure_proc.py --proc <name> --sweep [--step S] [--workers N]`; API action `sweep` (`debug_api.sweep`); the details panel has "Run exact check" under Measure proc. `ParallelTrials.run_forced` runs the sweep on worker processes.
- **Check on Hatred (seed 42):** Bloodletting 30 of 100 forced draws pass, recorded chance 30%, exact, 0.9s.
- **Tests:** `tests/test_debug_proc_measure.py` +7 (correct roll exact, fractional chance 27.5 at steps 1 and 0.5, wrong threshold flagged, off-by-one comparison caught at the edge, no-roll cases, batch equals serial, real Hatred roll exact); `tests/test_debug_traced_triggers.py` +3 and `tests/test_debug_traced_lifecycle.py` +3 (forced draw decides the roll at the boundary for bus and lifecycle procs, same random-number count, log shows the forced draw); `tests/test_debug_api.py` +1.
- **Test run:** 589 tests, 3 failures + 16 errors, identical to the baseline set. No engine file changed; `dps_baseline` not run.

## 2026-11-27 Debugger: rotation decisions, state at a moment, damage checks
- **Engine files:** none changed. All three read from the engine (state) or replay it with the traced copy (damage); `git diff --name-only` lists only the three doc files.
- **Rotation decisions:** the trace payload now carries the tracer's `rotation` records (step, candidates with rule / can-cast / reason, the choice, stalls). UI: a "Rotation decisions" table (filter, stalls only; click centres the timeline) and, on a selected cast, "Why this ability was cast" with each candidate marked Chosen / Blocked (rules passed, cannot cast, reason) / Rule failed.
- **State at a moment:** `src/swtorsim/debug/inspect_state.py :: snapshot` (read-only) and API action `state`: replays to just before a time and reads GCD left, resource, casting / channeling, target HP, every ability's readiness (cooldown, charges, recharge, charge-based abilities ready by charges), player and target effects (stacks, time left, permanent), running ICDs, character stats. UI: "State at a moment" card, plus "Show state just before this" on casts, hits, decisions and proc evaluations. Trace events now carry the exact simulation-clock time (`raw`).
- **Damage checks:** `src/swtorsim/debug/damage_check.py :: measure_damage` and API action `damage`: replays one hit many times (optional lead and worker processes, same result as serial) and reports crit rate with a 99% interval against the stats' crit chance plus the hit's own bonus, normal and crit damage min / mean / max, and the crit / normal ratio next to the crit modifier stat. The stat values are references only (formulas are not re-derived; a gap points at inputs). UI: a "Damage by ability" table (hits, crit %, averages, total, share) and a "Damage check" form on a selected hit.
- **Check on Hatred (seed 42), Thrash at 30.4s:** crit 43.3% over 60 hits vs stats 41.1% (31.1% + 10% on this hit), consistent. Crit / normal mean 1.735 vs crit modifier stat 1.626: shown as a reference, the engine applies the multiplier inside its buckets with the hit's own bonuses.
- **Tests:** new `tests/test_debug_state_damage.py` (16): snapshot shape, one entry per ability, charge readiness, effect times, ICDs, snapshot changes nothing (clock, queue, random state and the rest of the fight identical), damage tally / verdicts / batches equal serial, rotation payload and exact raw times, casts match their decisions, state and damage through the API, worker processes equal serial.
- **Test run:** 605 tests, 3 failures + 16 errors, identical to the baseline set.

## 2026-11-27 Debugger: selectable rotation lane on the timeline
- **What:** `tools/debugger_ui.html` timeline has a "Rotation" lane: one marker per rotation decision, coloured per step (hues 40-320; red is kept for stalls, drawn taller), the chosen ability written next to it when there is room. Clicking a marker selects the decision (candidates with Chosen / Blocked / Rule failed and the reasons, plus "Show state just before this"); hover shows step and choice. The decisions table and the lane select the same record.
- **Checked** in the browser on Hatred (labels at zoom, click selects). UI only; no Python or engine change. No automated test (the page is plain JS, as before).

## 2026-11-27 Debugger: ability and effect icons
- **What:** the trace payload carries `icons` (display name -> icon file) built read-only from the loaded blueprints (`debug_api.icon_map`; abilities and effects, an effect without its own icon uses its ability's, an ability keeps its own icon over a same-named effect, files that do not exist are left out). The debugger server serves `/icons/<file>.png` from `tools/web/icons`, `data/extractor/live/icons` and `pts/icons` (`debug_api.find_icon`: bare `.png` names only, no folders; one-day cache). `make_sim_builder` exposes `build_sim.inputs` for the lookup.
- **UI:** icons on the Rotation lane (when zoomed in far enough; ticks otherwise), Casts lane, buff lanes and lane labels, and in the proc table, Rotation decisions table and candidates, Damage by ability, State at a moment (abilities, effects, ICDs), details headers and buff chips. Names are matched exactly, then without a `_N` suffix, then by the ability inside `Name (Ability)`. A missing or failed icon just disappears.
- **Check on Hatred:** every cast and hit name has an icon (117 names mapped); checked in the browser.
- **Tests:** new `tests/test_debug_icons.py` (7): only bare PNG names resolve (traversal and wrong extensions rejected), map rules above, every cast / hit name in a real trace has an existing icon, the route serves PNG with caching and answers 404 for unknown or escaping names.
- **No engine file changed.**

## 2026-11-27 Debugger: event log (timeline by event)
- **What:** an "Events" card in `tools/debugger_ui.html`: one row per event in order (not time-scaled), built client-side from the trace: rotation decisions, casts, hits, proc evaluations (fired / not fired) and buff applied / ended (non-passive). Filters by type and by name or text, an "only the timeline's visible range" option that follows zoom and pan, pages of 300 with Earlier / Later. At the same instant a decision comes before its cast, hits and procs.
- **Selection:** clicking a row selects it (details panel, timeline highlight and recentre); selecting anything elsewhere (timeline, decisions table, ability table) pages the log to it and highlights the row; with the list focused, the up and down arrows step through events.
- **Checked** in the browser on Hatred (7,069 events; filter; arrow stepping; visible-range filter 69 events for 30-34s). UI only: no Python or engine change, no automated test (plain JS page, as before).

## 2026-11-27 Debugger: "At this moment" cascade and "What changed"
- **Engine files:** none changed (`git diff --name-only` lists only the three doc files).
- **At this moment (client side):** selecting a decision, cast, hit, proc evaluation or buff shows everything recorded at that instant, grouped by kind and indented in the usual order (decision, cast, hits and buffs, procs), with a summary (casts, hits with damage and crits, procs fired, buffs applied / ended). "Include the next N s" widens it to a window; procs that did not fire are optional; clicking a row selects it. It is labelled as same-moment, not proven cause.
- **What changed (replay):** `inspect_state.diff_snapshots` and API action `change`: one replay reads the state just before the moment and again after it (plus the window); the diff ages the first snapshot by the window so a cooldown or effect that merely ran down is not a change. Reports resource, GCD, target damage, casting / channeling, cooldowns and charges (started, cut, spent), effects gained / lost / stacked / refreshed, ICDs started or restarted, and character stats changed. UI: "Show what changed" under the cascade, results cached per moment and window.
- **Check on Hatred (seed 42), Saber Strike at 31.2s:** Force +8, GCD 0 -> 1.4s, 20,656 damage, Exploitive Strikes / Greased Lightning / Languishing Lashes refreshed, two ICDs started. With a 1.5s window Recklessness shows 6s more cooldown cut than time passed, and Eradicate goes on cooldown.
- **Timing fix:** the tracer rounds the event times it reports to 4 decimals, so a replay anchored on one could land after the event and read the state with it already applied. `state` and `change` now start 0.0001s earlier (`debug_api.EVENT_TIME_TOLERANCE`), as does the damage check (`damage_check._EPS`).
- **Tests:** new `tests/test_debug_change.py` (9): no change when time merely passes, resource / GCD / target HP, cooldown started or cut and charges, effects gained / lost / stacked / refreshed, ICDs started or restarted, stats and casting, replay repeatable and shows the GCD, the state before excludes the event itself, a window covers the following events. The cascade list is plain JS: checked in the browser, no automated test.

## 2026-11-27 Debugger: hit math sources (multiplier, crit chance, crit modifier) + traced engine now covers the whole fight
- **Engine files:** none changed; `src/swtorsim/combat_math.py` is untouched. The combat formulas stay frozen.
- **What:** `tools/gen_debug_engine.py` now also generates `src/swtorsim/debug/generated/combat_math_traced.py`: logging-only copies of `calculate_hit`, `handle_modifiers`, `handle_caster_buffs`, `handle_target_debuffs` and `calculate_crit`. Each anchored patch only adds a `_note(...)` line after a contribution is made (bucket, crit chance, crit modifier, armor penetration, base weapon, dual wield) or extra audit fields; `calculate_crit` keeps its single `random.random()` (the value is just kept in a local to record the roll). Nothing is recomputed. `traced_engine()` rebinds `events.calculate_hit` to the copy (a copy of the `combat_math` globals, nothing on `combat_math` itself); the audit only exists in traced runs (`record_audit`).
- **Hit details ("Why this number"):** base damage, after armor, multiplier, before crit, result; **Multiplier** with each bucket (1 + its sum) and every contributing effect (caster buff or target debuff, plain-language stat, value, stacks); **Crit chance** (character stat + effects = total, the roll against it, each contributing effect); **Crit modifier** (stat + effects, the crit multiplier actually applied); armor penetration, weapon and off-hand modifiers when non-zero. Stat names come from the repo's own table (`extractor.mod_stats.decode_stat_name`).
- **Check on Hatred, Creeping Terror at 30.744s:** multiplier 1.42 = 1 + 0.15 Force Dread + 0.10 Fulguration + 0.05 Greased Lightning (5 stacks) + 0.07 Assailable + 0.05 Vulnerable; crit chance 76.12% = 31.12% stat + 20% Befall + 20% Languishing Lashes + 5% Coordination.
- **Bug found and fixed (the traced engine was only installed while the simulation was built):** `traced_engine()` is a `with` block and the debug builders left it before the fight ran, so during a fight the traced code did not run: lifecycle-proc tracing (CHANGELOG "Lifecycle procs traced") only covered setup in real runs (Hatred: no lifecycle evaluation after t=1s; now 2,630), and the new hit copy would have been missed. `make_sim_builder` now makes each debug simulation's `run_until` / `run_timed` run inside the traced engine; the compiled copies are cached per process. Bus procs, forced draws, Measure proc and the exact check were unaffected (their manager is installed on the simulation at build time).
- **Tests:** new `tests/test_debug_hit_sources.py` (8): every hit records sources and its crit roll; per bucket `1 + sum(sources)` equals the engine's bucket for all 785 Hatred hits; crit chance and modifier sources add up to the recorded bonuses; recorded roll matches whether it crit; every source is named and labelled; lifecycle procs are traced during the fight (regression); traced runs equal the plain engine on 3+ configs (total damage and number of random draws); stat labels. The traced engine is also covered by the existing drift guard.
- **Test run:** 629 tests, 3 failures + 16 errors, identical to the baseline set. `dps_baseline` not run: no engine file changed (the parity test above compares the traced fight to the plain engine).

## 2026-11-27 Debugger: damage range (min / max) in the hit details
- **Engine files:** none changed; `combat_math.py` untouched, formulas frozen.
- **What:** the hit panel has a "Damage range" section: the base roll range before armor, the range without a crit, the range with a crit, which of the two this hit belongs to, and where it rolled inside its range (bar and percentage); an ability with no spread says so. The base roll is a whole number drawn between a minimum and maximum that `calculate_base_damage` computes and never recorded.
- **How:** `tools/gen_debug_engine.py` adds a logging-only copy of `calculate_base_damage` (keeps `int(min)`, `int(max)` before the unchanged `random.randint`) and extends the `calculate_hit` copy: the lowest and highest base roll go through the engine's own `handle_mitigation` and `total_multiplier` (no formula rewritten), and the engine's own `calculate_crit` is run once on a copy with `random.random` returning 0.0 for the crit multiplier (no random number is consumed). Recorded only in traced runs, as `math.range`.
- **Check on Hatred:** all 785 hits fall inside their own range (crit-aware); e.g. Saber Strike 4,302 within a non-crit range of 4,143-4,659 (crit 6,735-7,574), rolled 31% of the way.
- **Tests (+3 in `tests/test_debug_hit_sources.py`, 11 total):** every hit lies inside its own range (+/-1 for the truncation); the probed crit multiplier equals the one a real crit used; abilities with a spread have one. The parity test (traced fight equals the plain engine: total damage and number of random draws, 3+ configs) still passes with this change.
- **Test run:** 632 tests, 3 failures + 16 errors, identical to the baseline set.

## 2026-11-27 Debugger in the web build, and "Debug" from the simulator
- **Engine files:** none changed. Existing files touched, as agreed: `pyodide_bridge.py` (one `DEBUG_*` branch), `tools/web/pyodide_client.js` (debugger routes, pool use), `tools/build_web_release.py` (debugger page, staleness check, optional output folder), `tools/simulator_ui.html` (the Debug button). Everything else is new.
- **Either fight source:** every debugger call now takes `config` (a saved run config; custom ones are listed as `custom/<name>`) or `setup` (the Combat Simulator page's request payload, resolved by the simulator's own resolver, combat distance set like its TEST run). The debugger shows the same fight the simulator ran: Hatred on the simulator's form (PTS) 10,009,815 total damage / 53,046.2 DPS in both; live 10,003,701 / 42,294.3 in both. The last built fight is reused between calls (one kept: resolving a fight sets engine-wide settings).
- **Browser build:** the asset bundle already ships all of `src/swtorsim`, so the debugger and its generated engine copies are in it. `debug_bridge.py` dispatches `DEBUG_CONFIGS / TRACE / STATE / CHANGE` (one worker) and the measuring pairs (`DEBUG_TRIALS` + `DEBUG_MEASURE_AGG`, `DEBUG_SWEEP_PLAN` + `DEBUG_FORCED` + `DEBUG_SWEEP_AGG`, `DEBUG_DAMAGE_TRIALS` + `DEBUG_DAMAGE_AGG`). `debug_slices.py` runs a slice of trials on each worker of the page's pool and one worker applies the same stop rule / sweep / damage aggregation in trial order, so results equal the serial run. The client starts only one worker for the debugger and the others when a measurement needs them (default pool at most 6 unless you chose a core count; the header's Cores selector applies), reports "Starting workers / Replaying n/m", and Cancel reuses `/api/simulate_cancel`. Icons stay static files (`dist/icons`, relative `icons/...` URLs); without icon folders in Python's file system every plain icon name is listed and the page hides ones that fail to load. Stat names fall back to the raw names (the extractor's stat table is not bundled).
- **Debug button (simulator):** opens `debugger.html?setup=1` (browser build; the setup is left in local storage, which also works when the tab is reused or pop-ups are blocked) or the local debugger server (`tools/debugger.py`, native; the debugger announces itself and the simulator answers over `postMessage`, only to the window it opened and only at that origin). The debugger locks its data selector to the setup's environment and runs the trace at once.
- **Build:** `tools/build_web_release.py` writes `dist/debugger.html` (client injected) and refuses to build when `gen_debug_engine.py --check` says the generated copies are stale. `build_web_release(dist_dir)` can build into another folder. **`dist/` was not rebuilt**; run the build to publish.
- **Verified in a real browser (Pyodide, scratch release, not `dist/`):** the Hatred trace in the browser equals native Python exactly (7,802 proc evaluations with the same sum of event times and outcome counts, 10,003,701 damage, 562 crits, 297 rotation decisions, 339 buff windows); Measure proc (35 of 100), the exact check (30 of 100, 0.3s) and the damage check (19 crits of 40, same damage spread) through 4 workers equal the native serial results; trace 2.7s in the browser (about 1s native); 100 trials on 4 workers 3.1s; state, what-changed and measuring work in setup mode; the Debug button handoff works end to end.
- **Tests (+27):** `tests/test_debug_web_bridge.py` (14: debugger shows the simulator's fight, setup equals its saved config, state / change with a setup, custom config names, icons without folders, bridge routing, slices + aggregation equal serial through a JSON round trip for measure / exact check / damage, "needs more trials", native server accepts a setup) and `tests/test_debug_web_build.py` (12: every client action exists in the bridge and the reverse, every route the page calls is answered, handshake messages and local-storage handoff agree between the pages, relative icon URLs, generated copies current, page written with the client, asset bundle carries the debugger and its generated copies).
- **Test run:** 658 tests, 3 failures + 16 errors, identical to the baseline set. (A first version renamed `DIST_DIR` inside `build_web_release.py` and broke two existing source-text tests; the variable name is kept.)
- **Not done:** pop-up behavior was only checked in the in-app browser (it navigates the same tab); the opener handshake is covered by the local-storage path in the browser build and was not exercised across two real windows; the native "Debug" flow (simulator on its server opening the debugger server) is covered by the server test and the page contracts, not by a two-window run.

## 2026-11-27 Debug button: the native simulator starts the debugger itself
- **Problem:** with the local simulator server, Debug told the user to start `tools/debugger.py` by hand.
- **Fix:** `web_gui.py :: ensure_debugger_running` (new route `POST /api/launch_debugger`, like the Rotation Builder's) starts the debugger as its own process (`tools/debugger.py --no-browser` on the first free port from 8770), waits until it answers, reuses it on later presses (a debugger started by hand on the default port is reused too) and stops it when the simulator server exits (`stop_debugger`). It is a separate process because tracing swaps debug versions of the engine in for the whole process while a fight is built, which must not reach the simulations the simulator server runs. The page opens the window first (so the click still counts for pop-up blocking), asks the server, then points the window at the returned address; the handshake is as before.
- **Bug caught by the new test:** the first version of the page sent the launch as GET; the launch routes are POST routes.
- **Verified:** real simulator server on a test port, POST `/api/launch_debugger` started the debugger (port 8770), a second press returned the same address, and tracing the simulator's own Hatred setup through it gave 10,003,701 total damage. A running server must be restarted to get the new route (Python code is loaded at start).
- **Tests (+3):** the debugger process is started, reused and stopped; the route returns the address or the reason it failed (500); the page contract (asks the server, POST, no "start it yourself" message). 661 tests, 3 failures + 16 errors, identical to the baseline set.

## 2026-11-27 Debugger shows the character's stats and gear
- **Problem:** the debugger ran with the simulator's setup but never showed it: only the base crit chance appeared, so it was impossible to see whether mastery, power, ratings, tactical, legendaries and relics matched the simulator.
- **Change:** new "Character & gear (at the start of the fight)" card (	ools/debugger_ui.html :: renderCharacter): mastery (with base), power, force / tech power, bonus damage per type, critical rating, crit chance (plus the class buff), crit multiplier, alacrity rating and %, GCD, accuracy rating and %, main hand range, and the tactical, legendaries and relics loaded. Armor and health rows appear only when set. debug_api.run_trace now returns gear (the tracer already recorded derived and the gear names; nothing in the engine or the tracer changed). Works in the browser build too (same payload).
- **Checked:** a setup built from the Hatred run config gives the same trace total (5,781,319 on 120 s) as the saved config, so the gear in the setup does reach the fight; the card was checked in the page against a real trace.
- **Tests (+2):** `tests/test_debug_api.py` (	est_trace_carries_the_stat_sheet_and_the_gear_the_page_shows), `tests/test_debug_web_build.py` (	est_the_debugger_shows_the_stat_sheet_and_gear_it_runs_with). `dist/` rebuilt.
## 2026-11-27 Missed hits are logged (simulator and debugger)
- **Why:** a missed hit left no trace: `handle_damage_action` skips it after a failed `accuracy_roll` and the roll only printed "MISSED" to a captured stdout, so accuracy problems (off-hand attacks, flurries) were invisible.
- **How:** new `src/swtorsim/miss_log.py`: `log_misses(sim, blueprints, on_miss)` swaps in, for the length of a `with` block, a wrapper around `abilities.accuracy_roll` that calls the real function once with the same arguments (same random draw, same answer) and reports each False; the engine files and the frozen formulas are untouched, and the real function is restored afterwards (also on errors).
- **Simulator (TEST):** `web_gui._run_single_test_detailed` wraps its run; the combat log gets `miss` events ("<ability> missed", off hand noted), the result gets `misses` (`total`, `pct` of all attempts, `by_ability`). The page shows the count and percent next to Total Hits, a "Misses" filter chip and a MISS badge in the log.
- **Debugger:** traced runs with a tracer record `miss` events (`CombatTracer.record_miss`, summary `misses` / `miss_pct`). The page shows them as red ticks on the damage lane (click one for its details and "Show state just before this"), as a "Misses" checkbox in the event log, a legend entry and a "Missed hits" figure in the Fight card. Replays without a tracer (measuring) are unchanged.
- **Checked:** Annihilation on live (dual wield): the simulator and the debugger both log 55 misses (8.53%) in 300 s with the same totals as before (10,008,501); Hatred has none.
- **Tests (+8):** `tests/test_miss_log.py` (wrapper reports only failed rolls and returns the engine's answer, one engine roll per attempt, restored after a raise, name fallback, simulator log / summary, debugger agrees with the simulator, totals equal, function restored) and a page contract in `tests/test_debug_web_build.py`. `dist/` rebuilt.
## 2026-11-27 Debug button no longer reuses a debugger that runs old code
- **Problem:** after the miss logging was added, Annihilation (live, L80 gear) still showed no misses in the simulator and the debugger, although the current code logs them (66 misses on the three L80 builds, simulator and debugger equal). The simulator that was answering was still the one started before the change, and the Debug button reused a debugger process started even earlier (Python loads code once, so a long-running process keeps old code).
- **Fix:** the debugger reports the fingerprint of the code it started with (`debug_api.current_code_version`: path, size and mtime of every `src/swtorsim` module and the page) in `/api/configs`. `web_gui.ensure_debugger_running` reuses a running debugger (its own child or one started by hand on the default port) only when that fingerprint equals the current code; otherwise it stops its own child and starts a fresh one on the next free port. An old process without a fingerprint counts as old.
- **Tests (+2):** `tests/test_debug_web_bridge.py` (a stale debugger on the default port is not reused and a fresh one reports the current version; a started debugger reports the version it started with). `dist/` rebuilt.
## 2026-11-27 Debug opens a new tab every time
- `tools/simulator_ui.html :: openDebugger` opened the debugger in one named window, so a second press replaced the first debugger. It now opens `_blank` (still with an opener, so the setup handshake works), which keeps earlier debugger tabs for comparing runs. The browser's pop-up rules are unchanged. Test: `tests/test_debug_web_build.py :: test_every_press_of_debug_opens_a_new_tab`. `dist/` rebuilt.
## 2026-11-27 Debugger cause links; the "At this moment" box ordered by cause
- **What:** every event in a debug trace now has an `id` and the id of the event that caused it (`cause`). A hit lists the buffs and debuffs that shaped it (`shaped_by`, each linked to the event that applied it). Casts link to the rotation choice that made them, hits and procs to the cast or proc they happened in, delayed hits, DoT ticks and cast finishes to what scheduled them. Resource regeneration, the next rotation decision and pre-combat steps start their own chains.
- **How (engine files untouched):** `debug/causes.py` wraps `Ability.cast` and the simulation's scheduling inside `traced_engine()`; the generated trigger manager (`tools/gen_debug_engine.py`, three new anchored patches) opens a cause frame around each proc's branch and records the proc under it. The tracer keeps the frame stack (`begin_cause`, `end_cause`, `current_cause_id`). Frames never change control flow or random draws.
- **Page:** the detail panel shows "Caused by" (the chain back to the rotation choice), "Buffs and debuffs that shaped it" and "Caused" for the selected event, each a link. The "At this moment" box is a tree: an event is indented under the event that caused it, and one whose cause is outside the window says where it came from (it replaces the fixed indent by kind).
- **Hits and consumed buffs:** a proc heard after a hit (`on_damage_dealt`) is linked to that hit, and a buff window records the event that ended it (`end_id`, `end_cause`). A buff a hit's proc consumes (Dispatcher's Challenge on the first Vicious Slash hit after Dual Saber Throw, Annihilation) now shows as "ended" under that proc, under that hit. A branch that issues several hits holds their damage-dealt procs, and what they consume, until the branch ends (`HitGroup`), so the procs of the first hit can come after the second hit; `causes.py` wraps `HitGroup.park` to remember which hit each held dispatch belongs to (43 of 337 damage-dealt procs in a 60 s Annihilation fight answer to an earlier hit than the last one recorded). A dispatch made at once is linked to the hit recorded just before it. The \"At this moment\" box numbers events in the order they happened (`#`), children are listed in that order, and says so, because a proc nested under the first hit can have happened after the second. Other triggers are still linked to the cast or proc they fired in. Stack changes that arrive as refreshes are not shown as rows.
- **Tests (+15):** `tests/test_debug_causes.py` (frame rules, aliasing of a proc that recorded nothing, shaped-by links, choice-after-cast, a real Hatred fight: ids, causes never later than their effect, hits from casts or procs, casts from rotation choices; the wrapping is restored after the block) and a page contract in `tests/test_debug_web_build.py`. Full suite: the same 3 failures and 16 errors as before plus `test_debug_state_damage` replay tests (2), which also fail on the committed code (the Creeping Terror tick falls 0.6 microseconds after its rounded anchor). `dist/` rebuilt.

## Annihilation parse re-creations (float / fixed)

- **Added (user data, request was about them):** `data/rotations/marauder/annihilation/Annihilation_Parse_float.json` and `Annihilation_Parse_fixed.json`, plus `data/run_config/Annihilation_Parse_float.json` and `Annihilation_Parse_fixed.json`. They re-create two Parsely dummy parses (Annihilation Marauder, 10M Operations Training Dummy). Each rotation is the existing loop (`Annihilation_Rotation.json` / `Annihilation_Rotation_fixed.json`) with the opener taken from the logs: Force Charge, Deadly Saber, Battering Assault, Annihilate, Berserk, Force Rend, Rupture, Ravage, Vicious Slash x3, Deadly Saber, Vicious Slash x2. Configs are live, level 80, `L80_14gcd_yellow.json`, 2094-3141 weapons, relics Mastery Surge + Power Surge (`dps_power`, as in the logs); everything else is copied from `Annihilation.json`.
- **Result (100 iterations, seeds 42-141: `main.py` builds the batch `Tester` without the config's `seed`, so its default 42 is used):** float 35,277 DPS (log 34,937), fixed 35,547 DPS (log 34,723). The sim openers match the logs cast for cast. `tools/dps_baseline.py` now also runs these two configs.
- **No code changed.** Full suite: the same 5 failures and 16 errors as the previous entry.
- **Hit check against the logs:** every logged hit (1,536) was compared with the sim's exact range for the same ability under the buffs the log shows active (state at the hit, or at the ability's activation for strikes, which the game calculates at the press). All fit except a +0.01% to +0.04% (1-9 damage) excess on hits with Mastery Surge or Power Surge up; hits with no relic up match to within 2 damage.

## 2026-11-28 — Off-hand base accuracy `0.67` -> `0.70`
- **Changed:** Updated off-hand base accuracy from `0.67` (`-0.33` penalty) to `0.70` (`-0.30` penalty) in `src/swtorsim/entities.py` (`Player.recalculate_stats`), `src/swtorsim/combat_math.py` (`accuracy_roll` fallback), `src/swtorsim/combat_math_unbucketed.py` (`accuracy_roll` fallback), `src/swtorsim/debug/generated/combat_math_traced.py` (via `tools/gen_debug_engine.py`), and `docs/combat_math.md`.
- **Why:** Empirical check across 30 unique Kephess the Undying (8M MM) Parsely logs (`1,938 / 2,398` off-hand special hits landed on Kephess excluding `Energy Distortion` orbs = `80.82% ± 1.58%`, 95% CI `79.24% – 82.40%`), matching `0.70` base + `0.10` minimum player accuracy = `0.80` (`80.0%`).

## 2026-11-28 — Off-hand base accuracy `0.70` -> `0.80`
- **Changed (user request):** off-hand base accuracy `0.70` (`-0.30` penalty) -> `0.80` (`-0.20` penalty) in `src/swtorsim/entities.py` (`Player.recalculate_stats`), the `accuracy_roll` fallbacks in `src/swtorsim/combat_math.py` and `src/swtorsim/combat_math_unbucketed.py`, `src/swtorsim/debug/generated/combat_math_traced.py` (regenerated by `tools/gen_debug_engine.py`, header hash only) and `docs/combat_math.md`.
- **Why:** the 80% target is the hit chance after target defense. `accuracy_roll` subtracts the dummy's `0.10` defense, so `0.70` gave `0.70 + 0.1036 - 0.10 = 70.4%` at 110.36% accuracy; `0.80` gives `80.4%`. The two Annihilation dummy parses show `77.8%` of 378 off-hand swings landing (95% range `73.6%`-`82.0%`); the sim now lands `80.5%`.
- **DPS (100 runs, seeds 42-141):** `Annihilation_Parse_float` 35,351 -> 35,399 (+48), `Annihilation_Parse_fixed` 35,544 -> 35,584 (+40), both within run-to-run noise. `tools/dps_baseline.py --compare` (one seed each): Parse_fixed +0.36%, Parse_float +3.11%, Dirty Fighting +0.81%, others unchanged; PTS-tactical configs on live copies: Annihilation -1.17%, Arsenal +0.57%, Carnage -2.39%, Marksmanship 0. Single-seed changes are mostly the run diverging once rolls flip. Fury is skipped by the baseline tool (unverified `Shii Cho Mastery` bucket, already failing before this change).
- **Tests:** full suite unchanged: the same 5 failures and 16 errors. `dist/` not rebuilt.

- **Off-hand accuracy base (0.80 -> 0.77):** Updated `Off Accuracy` base from `0.80` to `0.77` in `src/swtorsim/entities.py`, `src/swtorsim/combat_math.py`, and `src/swtorsim/combat_math_unbucketed.py` per live Assault parse data (2,013 casts at 10.36% bonus accuracy -> 78.33% implied base, 95% CI 76.54%–80.12%).

## 2026-11-28 — Trigger result filters (`effParam_Results`) kept and honored
- **Bug (tester report, Immortal):** Retaliation was cast ~6x per Crushing Blow. Its enabler `abl.sith_warrior.riposte_passive` effect 1 has an `on_damage_dealt` (melee, 1 s) trigger limited in the raw data to `effResultParry / Dodge / Miss`, and an `on_damage_taken` trigger limited to `Parry / Deflect / Dodge / Miss`. `extractor/abilities.py :: _decode_eff_results` kept only crit-only lists and dropped every other list, so the trigger fired on every landed melee hit; with Retaliator (Retaliation cooldown -100%) it was spammed.
- **Extractor:** `_decode_eff_results` now writes the trigger's whole result list as `effResults` (numeric `32` / `1` written as `effResultCrit` / `effResultOk`). Crit-only lists are unchanged; lists that were dropped before (avoidance lists, `Ok`-only, hit lists with Glance) are now kept.
- **Engine:** `triggers.py :: TriggerManager.dispatch` skips a listener whose `effResults` does not contain the event's result (`event_result`: the context's `result` when set, else `effResultCrit` / `effResultOk` from `is_crit`). Old crit-only data behaves as before. `debug/generated/triggers_traced.py` regenerated.
- **Needs re-extraction** (live and PTS) before parsed data carries the new lists. Preview on the tester's Immortal config (in-memory lists, seed 116216): Retaliation 107 -> 23 casts, Crushing Blow 16 -> 23, DPS 33,017 -> 22,824.
- **Not modeled:** no event in the sim carries an avoidance result (misses do not dispatch damage events; `IncomingAttack` is a landed hit), so avoidance-only triggers (Retaliation's two, Heat Screen-style Glance lists) never fire.
- **Tests:** `tests/test_trigger_results.py` (13). Full suite: 702 tests, same 5 failures and 16 errors as before. `tools/dps_baseline.py --compare`: all 8 runnable configs unchanged (parsed data not yet re-extracted).
- **After re-extraction (live + PTS), `tools/dps_baseline.py`, same seeds:** Immortal 32,101.28 -> 21,513.64 (-32.98%), all from the result filters (A/B with the old crit-only rule: 32,101.28). Pyrotech 43,700.35 -> 40,624.57 (-7.04%), not from this change (A/B identical): the new extraction names `shoulder_cannon_pyro` "Personal Heavy Ordnance" (old PTS dump: "Ordinance"), so the Pyrotech rotation's `personal_heavy_ordinance` steps are skipped; with the slug changed in a scratch copy it returns to 43,700.35. Other 6 configs unchanged; Annihilation / Arsenal / Carnage / Marksmanship on live copies: unchanged. Tester's Immortal: Retaliation 24 casts for 24 Crushing Blows. Revenge's on_damage_taken trigger (Parry / Deflect / Glance / Resisted) is also avoidance-only now.
- **Pyrotech rotation (user request):** `data/rotations/powertech/firebug/Rotation.json` slug `personal_heavy_ordinance` -> `personal_heavy_ordnance` (8 references: pre-combat step and 7 rotation steps), matching the re-extracted name "Personal Heavy Ordnance". Pyrotech DPS back to 43,700.35 (seed 884243), no "ability not found" warning.

## 2026-11-28 — Stats 449 / 450 / 451 routed to `BUCKET_1` (unverified)
- **Changed (user request, routing entry only):** `_CASTER_DAMAGE_DISPATCH` in `src/swtorsim/combat_math.py` and `src/swtorsim/combat_math_unbucketed.py`: `449` `stat_cbt_tech_damage_dealt_modifier`, `450` `stat_cbt_weapon_damage_dealt_modifier`, `451` `stat_cbt_force_damage_dealt_modifier` from `None` to `BUCKET_1`, each with an UNVERIFIED comment. Placed like Shii-Cho Mastery's `409` (Test 15). Filters unchanged. `debug/generated/combat_math_traced.py` regenerated.
- **Why:** PTS Obliterate's "Shii Cho Mastery" buff (+3% stat 451) stopped every PTS Fury run with `UNPREDICTED DAMAGE MODIFIER`. 449 and 450 have no live or PTS source today. In-game test still open (TODO).
- **DPS (`tools/dps_baseline.py`, same seeds):** the 8 configs that ran before are unchanged. Fury now runs: 636.39, because both Fury rotations (repo and tester's) deadlock on Furious Strike for lack of Rage (repo: 4 of 5 Rage at 12.3 s). Separate issue, in TODO.
- **Tests:** 702 tests, 5 failures, 17 errors, 3 skipped. Compared with the run before this change: the new error `test_high_bugs_batch3 ... test_stem_matching_finds_plus_ability` and the 3 skips (`test_channel_end_once`, "live data missing") come from the re-extraction (live no longer has `sith_inquisitor/skill/hatred/assassinate_plus.json` or the Force Lightning files these tests load), not from this change; identical before and after the routing edit.

## 2026-11-28 — Cast-speed (256) and channel-speed (257) bonuses count as extra Alacrity
- **Changed (user request, frozen formula):** `src/swtorsim/entities.py` `Player.calculate_cast_time` and `Player.calculate_channel_duration`. The stat 256 / 257 bonus was subtracted from the base (`base x (1 + %mods - bonus) / (1 + Alacrity)`); it is now added to the Alacrity stat, the way `calculate_gcd` / `calculate_cooldown` add stat 274 since 2026-11-06: `(base x (1 + %mods) + flat mods) / (1 + Alacrity + bonus)`, rounded to 4 decimals. With `ablIgnoreAlacrity` the bonus is skipped too (before, it still cut the base). `docs/engine_mechanics.md` 6.5 / 6.6 updated.
- **Why:** each burst buff (Polarity Shift / Mental Alacrity 20%, Berserk / Zen 30%, Stim Boost / Pugnacity 10%, Focal Point 1% per stack...) gives the same value to all three speed stats; only 274 had been checked against logs (Berserk: 1.1 s GCD, ~8.7 s Ferocity). Not measured in game yet. Example, 7.23% Alacrity + Polarity Shift, 1.5 s cast: 1.119 s -> 1.179 s (GCD 1.2 s either way); 3 s cast: 2.238 s -> 2.358 s.
- **DPS (`tools/dps_baseline.py --compare`, same seeds):** all 9 runnable PTS configs unchanged (none use a 256 / 257 buff). Live copies (PTS 85 build, comparison only): Arsenal +1.02%, Carnage 0, Marksmanship -7.30%. Scratch PTS runs: Telekinetics (tester's config) +2.26%, Lightning -0.00%. Over 20 seeds (old formula patched back in memory): Marksmanship -2.55%, Telekinetics -1.77%; Arsenal's live copy swings between ~12k and ~25k per seed with either formula (unstable rotation), so its averages say nothing about this change.
- **Tests:** new `tests/test_cast_channel_alacrity_bonus.py` (9). Full suite: 714 tests, 7 failures, 18 errors, 3 skipped, the same failing tests as before the change.

## 2026-11-28 — Rotations split into pre-set and custom; saves never overwrite a pre-set
- **Change:** Rotation Builder Save and the simulator's rotation import now always write to `data/rotations/custom/<class>/<spec>/` (new `run_config.CUSTOM_ROTATIONS_DIR` / `custom_rotation_rel_dir`). Before, they wrote into the shipped folder `data/rotations/<class>/<spec>/`, so saving under a shipped name replaced it. Same in the native server (`rotation_builder.py` `/api/rotation/save`, `web_gui.py` `/api/custom_file/import`), the bridge (`pyodide_bridge.py` `SAVE_ROTATION`) and the browser build (`tools/web/pyodide_client.js`).
- **Catalog:** both rotation scans (`rotation_builder.get_workspace_catalog`, `web_gui.get_simulator_catalog`) use the new `run_config.rotation_catalog_location`: files under `custom/` get `is_custom: true` and their class / spec from the folders after `custom/`. The Rotation Builder's open list and the simulator's rotation list show a "Custom" group first and then "Pre-set".
- **Delete:** only files under a `custom/` folder can be deleted, rotations included (before, any rotation file could be deleted; in the browser build that hid a shipped rotation until reload). `web_gui.py` `/api/custom_file/delete`, `pyodide_client.js` delete route, `simulator_ui.html` `canDeleteSelected`.
- **Browser storage migration:** rotations saved before this change (stored as `data/rotations/<class>/<spec>/...`) move to `data/rotations/custom/...` on load, and saved run configs whose `rotation_path` pointed at one follow it. This reverses the old migration that moved `custom/` rotations out.
- **Moved:** the user rotations `Annihilation_Parse_fixed.json` / `Annihilation_Parse_float.json` are now in `data/rotations/custom/marauder/annihilation/`, and their run configs in `data/run_config/custom/` point there (both load).
- **Tests:** new `tests/test_custom_rotation_split.py` (16, all pass). Full suite: 7 failures, 18 errors, 3 skipped, the same failing tests the previous entry lists (none touch these files). No DPS comparison: no simulation code changed.

## 2026-11-28 - Fix Missing Website Icons (Case Sensitivity & PTS Icons)
- Updated `tools/build_web_release.py` to clean `dist/icons/` before copying (preventing Windows NTFS from preserving mixed-case filenames), copy icons from `tools/web/icons`, `data/extractor/live/icons`, and `data/extractor/pts/icons`, and normalize all output icon filenames to lowercase for case-sensitive web hosts.
- Updated `tools/debugger_ui.html` (`iconUrl`, `ic`, `iconImage`) to fall back to lowercase icon filenames on load error, matching the other web UI pages.
- Added regression checks in `tests/test_debug_web_build.py` and rebuilt `dist/`.

## 2026-11-28 - Suppressive Fire (and Sweeping Gunfire) no longer cancel themselves at channel start
- **Bug:** Suppressive Fire cast every 1.3s and dealt 0 damage. Effect 1's damage (branch 2) and energy spend (branch 5) listen to `on_tick`; its `ability_cancel` (branch 6, `run_if_none_ran: [5]`) listens to `on_apply`. At `on_apply` branch 5 can never be in the "ran" set, so the cancel always fired. Force Lightning / Full Auto were fine because their tick branch also lists `on_apply`.
- **Fix:** `src/swtorsim/abilities.py` new `Effect._gate_branch_ran`, used by the else gate in `execute_triggered_branches`. A gated branch that listens to another trigger counts as "ran" when its own conditions pass (cancel fires only when the spend could not run, i.e. under 5 energy). Gates on the same trigger behave as before. Smuggler Sweeping Gunfire has the same data shape and is covered too (not run).
- **Tooling:** `tools/gen_debug_engine.py` anchor updated; `src/swtorsim/debug/generated/abilities_traced.py` regenerated (`--check` is clean).
- **Tests:** new `tests/test_channel_else_gate_cross_trigger.py` (2). Full suite: 734 tests, 7 failures, 18 errors, 3 skipped, the same count as the previous entry. `tools/dps_baseline.py --compare`: all 7 runnable configs unchanged. Suppressive Fire repro (Crouch + channel, 30s): 0 -> ticking damage every 0.43s.
- **Open:** the first tick lands after one tick interval, not at activation.

## 2026-11-28 - Cast / channel clipping (per-step `clip` policy)
- **Feature:** a rotation step (fixed, optional, priority-block pool entry, weave entry) may carry `"clip": {"channel_min_ticks": N, "cast_min_progress": F, "rules": {...}}`. When the player is mid cast or channel and the policy passes, the step casts with `allow_clip=True` (the existing `Ability.cast` interrupt path). Ticks already dealt stay, the rest are dropped; a cancelled timed cast pays nothing and never lands its effects; no GCD, cooldown or charge refund; clipping itself never moves `next_gcd` (an on-GCD clipper still waits for the GCD). No `clip` field means no change: DPS compare identical on all 7 runnable configs.
- **Timing:** exact, no input delay. `Rotation.next_clip_wake` gives the moment a window opens (channel: `started_at + N x tick_interval`, cast: `start + F x cast time`, floored at `next_gcd` for on-GCD abilities); `schedule_next_decision` and the busy poll in `PlayerReady.resolve` wake then instead of at the next 0.1s poll. Rule-only conditions still poll every 0.1s. Omitted thresholds are 0; `cast_min_progress >= 1` never cancels.
- **Code:** `rotation.py` (`parse_clip_policy`, `clip_allowed`, `clip_wake_time`, step `clip` fields, `allow_clip` passed only when clipping so plain calls are unchanged), `events.py` (wake), `abilities.py` (`started_at` on the channel, cast start/duration on the player), `effects.py` `ActiveChannel.started_at`, `entities.py` attribute init, `rotation_builder.py` `normalize_clip` (kept by all step normalizers). `src/swtorsim/debug/generated/abilities_traced.py` regenerated (`--check` clean).
- **Tests:** new `tests/test_cast_clip.py` (13: policy unit tests, builder normalizers, Seethe channel clipped exactly after tick 4, Kolto Infusion cancelled at 50% with no effects/refund/GCD change, unreachable threshold). Full suite 747 tests: the same 7 failures / 18 errors / 3 skipped as before (pre-existing, PTS data).
- **Builder UI:** `tools/rotation_builder_ui.html` gets a "Clip previous" checkbox with "after tick" and "cast %" inputs on fixed, optional, priority-pool and weave rows, shown only while the "Clipping options" button (right end of the Rotation / Sub 30 helper bar) is on; steps that use clip keep a "clip previous" badge when it is off (`clipHolder, updateClip, clipControlsHtml`); `clip` is kept when a step changes type or a row is split out. Clip `rules` are edited in the JSON only (the checkbox off removes the whole `clip`). Checked in the Browser pane: controls render, edits round-trip into `rotationFileData()`, no script errors.

## 2026-11-29 - "Show Leads" button hides the per-step Lead inputs
- `tools/rotation_builder_ui.html`: new "Show Leads" button next to "Clipping options" at the right end of the Rotation / Sub 30 helper bar. Off (default): the per-step Lead inputs (fixed, optional, priority-pool and weave rows) are hidden and a step with its own lead keeps a `lead 0.3s` badge (click opens the inputs). On: the inputs show as before. The rotation-wide "Default lead" stays in the toolbar. New `toggleTimingOptions`, `leadControlHtml`; saved JSON and engine unchanged. Checked in the Browser pane (5 input rows, 4 badges, no script errors); no test loads the builder page. `dist/` not rebuilt.

## 2026-11-30 - Removed the dead stack-charge bus dispatches
- `src/swtorsim/abilities.py`: removed the three `sim.triggers.dispatch("on_stack_charge_increased" / "on_stack_charge_decreased")` calls (stack gain on refresh in `Effect.execute`; gain and loss in `handle_modify_stack_charge`). `TriggerManager.subscribe` never registers lifecycle triggers, so these dispatches had no listeners. The live data's 314 stack-charge triggers carry no tag or ability-spec filter (only `count` / `actor` ints or `proc_chance_percent`), so all of them are about their own effect, which `Effect.execute_triggered_branches` already runs. Debug engine regenerated (`tools/gen_debug_engine.py`; `--check` up to date). Docs updated: `ARCHITECTURE.md`, `docs/architecture.md`, `docs/engine_mechanics.md` (7.1, 7.4).
- Verification: full suite 747 tests, the same 7 failures / 18 errors / 3 skipped as before the change (pre-existing: invalid PTS run configs, missing `assassinate_plus.json`, run-config stats_override and rule-form tests). DPS compare identical on all 7 runnable PTS configs; Arsenal, Carnage and Marksmanship identical on live scratch copies (Annihilation skipped: rotation file missing).

## 2026-11-30 - Simulator TEST run no longer crashes on clipping steps
- **Bug:** `src/swtorsim/web_gui.py` `_run_single_test_detailed` wraps every `Ability.cast` to log casts. Its `_wrapped_cast(caster, tgt, s)` took no extra arguments, so the first rotation step with a `clip` policy (which calls `cast(..., allow_clip=True)`) raised `TypeError: _wrapped_cast() got an unexpected keyword argument 'allow_clip'` and the TEST run died. Found while replaying a Lightning Sorcerer parse (Halted Offensive clipping Force Barrier).
- **Fix:** the wrapper takes `*args, **kwargs` and passes them to the wrapped cast unchanged. Rotations without `clip` call it exactly as before. The debugger's wrapper (`debug/causes.py`) and the Cast Timeline recorder already passed `allow_clip` through.
- **Tests:** new `tests/test_cast_clip.py :: ClipWebGuiTestRunTests` (Hatred: Seethe clipped by Whirlwind after tick 4 through `_run_single_test_detailed`; both casts logged in order, Cast Timeline marks Seethe clipped with 4 ticks). Both fail with the `TypeError` without the fix. Full suite 749 tests: the same 7 failures / 18 errors / 3 skipped as before (pre-existing). No damage path touched, so no DPS compare.

## 2026-11-30 - Test suite back to 100% (7 failures, 18 errors, 3 skips fixed)
- **Debugger bug (`src/swtorsim/debug/damage_check.py`):** `run_damage_trial` stopped the replay at `anchor + window`, but the tracer rounds event times to 4 decimals, so a hit whose exact time sat just after the rounded anchor (e.g. a DoT tick at 30.14412 s logged as 30.1441) never ran and Damage check reported 0 hits. The replay now runs to `anchor + window + _EPS`, the same far edge `_hits_in_window` already reads. Covered by `tests/test_debug_state_damage.py :: RealFightDamageTests` (`test_damage_trials_replay_the_same_hit`, `test_the_traced_hit_is_reproduced_by_its_replay_seed`), which failed because the first hit after 30 s is now such a tick.
- **Tests that depended on the user's PTS-pointed data (test code only, no data edited):**
  - Marksmanship / Carnage configs: their tacticals (`mark_sharp.dmg_sust_01`, `car_comb.dmg_burst_03`) are no longer in the PTS tactical list, so the configs fail validation on PTS. The mechanics tests load them with `environment="live"` (these tests already read their ability files from live): `test_ability_breakdown_casts`, `test_gui_self_target_cast_log`, `test_high_bugs_batch3`, `test_low_bugs` / `test_medium_bugs_batch5` (`_sim`), `test_precast`, `test_rotation_timeline_window`, `test_share_image`, `test_target_rule`. The dry-run helper in `test_rotation_timeline_window` also points `spec_path` at live, so discipline and ability data match.
  - `test_high_bugs_batch3 :: test_stem_matching_finds_plus_ability`: `assassinate_plus.json` exists only in the PTS data; read from there.
  - `test_miss_log :: FightTests`: uses Carnage (also a dual-wielding Marauder) instead of Annihilation, whose run config points to a rotation file that no longer exists.
  - `test_high_bugs_batch2 :: test_live_config_resolves_live_environment`: all saved configs are PTS now; the test writes a temporary config with a live `spec_path`.
  - `test_run_config_class_spec :: RunConfigStatsOverrideTests`: writes its own build file instead of reading `data/builds` (the tank build was re-statted).
  - `test_rotation_timeline_window :: test_rule_form_script_route`: checks the exported names instead of one exact line (the export gained `prepare`).
  - `test_channel_end_once`: Madness Force Lightning is only in the PTS data now, so the 3 tests read PTS instead of skipping.
- Full suite: 764 tests, all pass, 0 skipped. `dist/` not rebuilt.

## 2026-11-30 - A refreshed DoT keeps its first application's tick rate
- **Evidence (parsed log, Lightning Sorcerer, 2374 Alacrity rating = 8.09%):** Affliction applied without Polarity Shift ticked every ~2.75 s for 16.76 s (predicted 2.775 s / 16.65 s). Applied under Polarity Shift it ticked every ~2.33 s (predicted 2.34 s), and kept ~2.29-2.41 s ticks through five refreshes made after Polarity Shift ended; after the last refresh it ran 6 ticks in 14.15 s (6 x ~2.34 s), not 16.65 s. Each refresh restarted the tick phase (next tick ~2.4 s after the refresh), which the sim already did.
- **Change (`src/swtorsim/entities.py :: Entity.apply_effect`):** when the effect under the same key is still active and ticking, the refresh keeps its `tick_interval`; the tick count still comes from the new application, and duration / `expires_at` become tick count x kept interval from the refresh. Fresh applications (nothing active, or the old one expired) still scale with the current total Alacrity. Passive and non-ticking effects are untouched. The formulas (`calculate_effect_tick`, `calculate_effect_duration`, `scale_time_total`) are unchanged. Unverified case: a DoT applied without a speed buff and refreshed with one keeps the slow rate by the same rule. Docs: `docs/engine_mechanics.md` 7.2 (Refresh). Debug engine `--check` up to date.
- **Tests:** new `tests/test_dot_refresh_tick_rate.py` (refresh without the stat 274 buff keeps the buffed interval and restarts the tick phase; refresh with it keeps the unbuffed interval; the refreshed DoT runs its 6 ticks and is removed on the last; a new application after expiry uses current Alacrity). Full suite 768 tests, all pass. DPS compare: identical on all 7 runnable PTS configs, and on Arsenal, Carnage and Marksmanship live scratch copies (Annihilation skipped: rotation file missing); no saved config refreshes a DoT across a change in stat 274 bonuses.

## 2026-11-30 - Holotraverse is castable (aimed at the enemy)
- **Bug:** a custom Lethality rotation deadlocked at 40.3 s on its fixed Holotraverse step (96% of the fight stalled). Holotraverse has `target_rule` `any`, no damage and no aggressive tag, so `targets_enemy` aimed it at the caster, and its own conditions require a target that is not the caster (negated `is_target_caster` in the top-level AND). It could never cast; as a weave (`data/rotations/operative/lethality/Rotation.json`) it was silently skipped.
- **Change (`src/swtorsim/abilities.py`):** `Ability.targets_enemy` now returns True for `ground` / `any` / no-rule abilities whose condition logic is a top-level AND that requires a negated `is_target_caster` (new `_requires_non_caster_target`); the enemy is the only other target the sim has. `Ability.is_aggressive` is now `target_rule == "attackable"` or the tag/damage heuristic, which gives the same result as before for every ability and keeps Holotraverse from entering combat or breaking stealth. Debug engine regenerated (`tools/gen_debug_engine.py`).
- **Tests:** `tests/test_target_rule.py` new `test_any_rule_excluding_caster_targets_enemy_without_being_aggressive` (live Holotraverse) and `test_negated_is_target_caster_outside_top_level_and_does_not_retarget`. Full suite 770 tests, all pass. DPS compare: identical on 6 of 7 runnable PTS configs; Lethality 53269.32 -> 52800.01 (-0.88%) because its Holotraverse weave now casts (0.3 s GCD each, no damage).

## 2026-11-30 - dps_baseline.py measures the fight up to the kill
- **Bug:** `tools/dps_baseline.py :: _run_config_dps` ran each config with `sim.run_until(duration)` (no target), so the fight never stopped at the dummy's death, and divided the damage by the whole run (`relative_time()`, ~1000 s). Every saved config uses a 10M HP dummy and a 1000 s duration, so most of each run happened after the kill: projectile hits on the dead dummy were dropped while plain hits and DoT ticks kept counting. The numbers were repeatable (fine as a regression check) but were not fight DPS (e.g. Marksmanship on live: ~16.5k reported vs ~45k up to the kill).
- **Fix:** run with `sim.run_timed(duration=duration, target=target)` and divide by `current_time - combat_start_time`, the same as `web_gui.py` / `tester.py`. Baselines saved by the old version are not comparable; save a new one before the next compare. New seed-fixed values: Darkness 18 687, Dirty Fighting 60 220, Fury 636 (unchanged; separate pre-existing problem), Hatred 54 206, Immortal 19 498, Lethality 49 992, Pyrotech 48 439.
- Tool only, no engine change. Full suite 770 tests, all pass.

## 2026-11-30 - The training dummy is immune to crowd control
- **Bug:** effects tagged as crowd control landed on the dummy. Example: Hatred's Death Field applied "Slowed (Force)" (`tag.abl.debuff.snare`, `force_slow_29_2/3`) to the Target Dummy at 1.3 s. The game's training dummy has Grant Immunity for these tags (user-provided list from its buff): banish, knockdown, physics, root, snare, sleep, stun, blind, fear, lift, hindered.
- **Change (`src/swtorsim/entities.py`):** new `DUMMY_IMMUNITY_TAGS`; `Dummy.__init__` seeds `_base_immunities` with it. The existing check in `abilities.py :: Effect.execute` (`Entity.is_immune_to_effect`) rejects the whole effect, as the game does for an immune target. Other entities still start with no base immunities. Docs: `docs/engine_mechanics.md` (the dummy).
- **Tests:** new `tests/test_dummy_cc_immunity.py` (the dummy starts with the 11 tags; a snare effect is rejected and nothing is added to the dummy; DoT / armor-reduced debuffs are not rejected; instances do not share the set; a plain `Entity` has none). Full suite 775 tests, all pass. DPS compare: identical on all 7 runnable PTS configs and on Arsenal, Carnage and Marksmanship live scratch copies (Annihilation skipped: rotation file missing). Hatred debug trace no longer shows "Slowed (Force)".

- **Fix: Min/Max Hit blank (0 / 0) in the Execute Phase (<30% HP) breakdown (TEST run).** `_run_single_test_detailed` in `src/swtorsim/web_gui.py` only tracked min/max hit for the full fight, so the execute rows had none. It now keeps a second min/max table for hits landing at <=30% target HP (same test as `Tracker.log_damage`) and passes it to the execute rows. **Tests:** new `ExecuteMinMaxHitTests` in `tests/test_ability_breakdown_casts.py` (fails without the fix). Full suite passes (skip count unchanged).

## 2026-11-30 - Effect duration / tick talents read stat IDs 65 / 67, not 44 / 45
- **Bug:** `src/swtorsim/entities.py :: Player.calculate_effect_tick` matched tick-interval changes by `"45"` or `STAT_eff_time_tick`. In `src/extractor/mod_stats.py`, `STAT_eff_time_tick` is 67; 45 is `STAT_cbt_healing_received_modifier_fixed`. Changes stored by name (all current data, e.g. Lightning Barrage) already worked; a healing-received change stored by number would have been read as a tick change, and a tick change stored as `"67"` was ignored.
- **Same bug in `Player.calculate_effect_duration`:** it matched `"44"` (`STAT_cbt_healing_received_modifier_percentage`) instead of 65 (`STAT_eff_time_duration`). Both wrong IDs came in with commit `27c9414`; a scan of every ID/name pair in `src/swtorsim` found no other mismatch (`4140` next to mastery 414 in the frozen `combat_math*.py` / `recalculate_stats` is not a known ID; left as is).
- **Change:** the routing entries are now `("67", "STAT_eff_time_tick")` and `("65", "STAT_eff_time_duration")` (docstrings too). Formulas unchanged. Docs: `ARCHITECTURE.md` (Effects), `docs/engine_mechanics.md` 6.6 / 7.
- **Tests:** new `tests/test_effect_time_stat_ids.py` (stat `"67"` and the name halve a 1.0 s tick, stat `"45"` leaves it unchanged; stat `"65"` and the name halve a 10 s duration, stat `"44"` leaves it unchanged). Full suite 782 tests, all pass. DPS compare: identical on all 7 runnable PTS configs and on Arsenal, Carnage and Marksmanship live scratch copies (Annihilation skipped: rotation file missing).
## 2026-12-01 - Channels are timers; the channel's passive effect ticks itself
- **Bug (Force Choke / Force Stasis, damage):** `ChannelTickEvent` ran the `on_tick` branches of every effect of the channelling ability, applied or not, with no conditions or context, at an interval borrowed from the first effect with one. Force Choke (1.5 s channel, no ticking channel effect) borrowed its 2 s DoT's interval, got 1 channel tick and ran the DoT's branches plus an effect only the entry applies: 5 hits / 5 Rage per cast instead of 3 / 3 (Immortal, Fury on PTS). Force Barrier's channel ran Enduring Bastion heal branches that were never applied. Tick counts used the unshortened length with a shortened tick: Lightning Barrage / Psychic Projection / Empowered Scans / Field Medicine gave 4 ticks squeezed into the channel instead of 3.
- **Data:** the ability only gives the length (`ablChannelingTime`). Ticks live on effects. Every channel effect with no duration is passive (`effIsPassive`, Jedipedia "during channel"), no passive one has a duration, and every channel has exactly one passive effect with a tick interval (none for Force Choke / Force Stasis): 47 live, 53 PTS.
- **Change:**
  - `abilities.py :: Ability._start_channel`: the channel is a timer (`ChannelEndEvent` at start + length). The tick-interval guess ("first effect interval, else smallest `on_tick` delay, else min(1 s, duration / 3)") and the tick count are gone. After the entry effects, each attached passive effect with a tick interval gets a `ChannelEffectTick`; its interval (`channel_tick_interval`) = the effect's tick after stat 67 mods / (1 + Alacrity + channel-speed bonus, stat 257), read at cast start with the length; both stay fixed for the whole channel, whatever the channel causes (confirmed in game by the user; Blazing Bolts' first hit adds a Supercharged Velocity stat 257 stack after its length is set). Stat 257 reaching the tick is a new routing, requested by the user: it keeps Penetrating Blasts at 5 ticks under Sniper Volley **[log]**. New `Player.channel_speed_bonus` (same matching as `calculate_channel_duration`, which is unchanged).
  - `events.py`: `ChannelTickEvent` (and its dead `action_data` fallback) replaced by `ChannelEffectTick` (runs only that effect's `on_tick` branches against the channel's target, with owner-effect context, no `is_periodic`; never removes the effect; stops when the effect or the channel is gone) and `ChannelEndEvent` (runs a tick due within 0.0001 s after the end first: the length is rounded to 4 decimals, the tick is not; then ends the channel).
  - `abilities.py :: finish_channel`: the one ending for time up, clip (`Ability.cast`), `ability_cancel` and `Entity.interrupt` (which before ended the channel without removing its effects; nothing calls it today). Order as before: clear the channel, `on_channeling_ended`, remove the passive effects (`on_pre_remove`), next decision when the time ran out.
  - `cleanup_channel_effects` removes the passive (channel-bound) effects, read from the blueprint, instead of "instance duration 0" (same effects).
  - `ActiveChannel` keeps `total_ticks` / `tick_interval` / `current_tick` as a record for clipping and the cast timeline (`ends_at`, `tick_events` added).
- **Docs:** `docs/engine_mechanics.md` 6.6 and 7.6, `ARCHITECTURE.md`. Debug engine regenerated. Only count change outside the talents above: PTS Lightning Torrent / Kinetic Channel (1.5 s, 1.0 s tick) would give 1 tick instead of 2 without their tick talent, but Reverberating Force / Reverberation are granted automatically by their disciplines (0.5 s tick, 3 ticks, unchanged), so no TODO.
- **Tests:** new `tests/test_channel_effect_ticks.py` (9): Force Lightning effect present at all 4 hits and removed at the end; clip, `ability_cancel` during tick 2, and interrupt each remove it and stop ticks (`is_successful` false, rotation resumes after the cancel); a tick 0.000024 s after the rounded end runs before the end; Lightning Barrage 3 ticks in 2.01 s; a 10% stat 257 bonus keeps Penetrating Blasts at 5 ticks; Force Choke 3 hits / 3 Rage; Force Storm's effect sits on the caster and hits the dummy. Full suite 791 tests, all pass.
- **Comparison (every executed action, before vs after, same seeds):** identical on Carnage (live copy), Fury, Hatred, Lethality, Pyrotech. Darkness, Dirty Fighting, Marksmanship (live copy): same actions; tick times move by up to 0.00005 s (no more 4-decimal rounding of the tick), so a few same-moment events swap order; DPS identical. Arsenal (live copy): same damage (10,030,876); 4 extra High Velocity Supercharged Gas triggers (no damage), because a Blazing Bolts tick now lands exactly at the end of the gas's 1 s rate limit (both scale with the same speed bonus) instead of 0.000013 s before it. The data intends one proc per tick (each tick has 2 damage actions; the 1 s limit, like the 1 s tick, shrinks with speed), so the 4 first-tick procs the old 4-decimal rounding blocked were a rounding artifact. Immortal: Force Choke 45 hits / 9 casts -> 30 / 10; DPS 19,498.30 -> 18,875.76 (-3.19%). Annihilation skipped (rotation file missing).
## 2026-12-01 - Trigger rate limits: float noise cannot decide an exact tie
- **Why:** a trigger is allowed again at exactly the end of its rate limit (`current_time < next_allowed_time` blocks). Event times come from different float sums (a channel tick: cast time + tick; the limit: proc time + scaled interval), so two moments that are equal in the game can differ in the last digit, and that digit decided whether the proc fired. Example: Arsenal's High Velocity Supercharged Gas (1 s limit, scaled by Alacrity + stat 274) and Blazing Bolts' 1 s tick (Alacrity + stat 257) are equal while Supercharged Velocity gives both bonuses equally; the data intends one proc per tick (2 damage actions per tick, one blocked).
- **Change (`src/swtorsim/triggers.py`):** new `RATE_LIMIT_TIME_TOLERANCE = 1e-6`; `TriggerManager.dispatch` blocks only when `current_time < next_allowed_time - tolerance`, and `get_remaining_icd` reports 0 within it. Real timings are >= 0.01 s apart. `tools/gen_debug_engine.py` anchor updated, debug engine regenerated. Docs: `docs/engine_mechanics.md` (rate limit).
- **Tests:** `tests/test_trigger_dispatch.py` new `test_rate_limit_ending_a_float_digit_after_the_hit_counts_as_over` (fails without the change) and `test_rate_limit_still_blocks_a_real_early_hit`. Full suite 793 tests, all pass. DPS compare and per-action logs: identical on all 7 runnable PTS configs and the Arsenal, Carnage, Marksmanship live copies (Arsenal keeps 87 gas procs on 122 Blazing Bolts damage moments).
## 2026-12-01 - Channel redesign checked against every channel in the data
- **Method (scratch harness, nothing added to the repo):** every channel ability (49 live, 55 PTS) cast on the old engine (last commit's `abilities.py` / `events.py` / `effects.py` and the old `Entity.interrupt`, everything else current) and on the new one, same seeds. Setups: Alacrity rating 0 / 2374 / 4000; 10% channel-speed bonus (stat 257); each talent that changes the ability's stats; "gates" (every ability / talent the channel's conditions ask for, plus an armour-proficiency stand-in) with and without stat 257. Endings: natural, clipped by an instant cast, `ability_cancel`, `Entity.interrupt` (ended between ticks). 7 channels whose start gate needs gear or stance (dual wielding, cover, Thermal Sensor Override: Suppressive Fire, Blazing Bolts, Sweeping Blasters, Wounding Shot, Penetrating Rounds, Speed Shot, Sweeping Gunfire) were cast with only that start gate skipped. 2,618 runs; every action, effect add / remove, `on_channeling_ended`, leftover effects, resource and damage compared.
- **Result:** 1,912 runs identical or differing only in event times below 0.0001 s (the tick is no longer derived from the 4-decimal channel length). Every other difference is one of:
  - Force Choke / Force Stasis (natural, clip): 5 -> 3 hits and Rage / Focus per cast.
  - Force Barrier (both, with Corrupted Barrier and light armour): 45 -> 13 heals per 8 s channel; the old channel ran the 4 Enduring Bastion heal branches on each of its 8 ticks (32 heals) though those effects are only applied at the channel's end.
  - Lightning Barrage (Force Lightning, Maddening Torrent), Psychic Projection (Telekinetic Throw, Psychokinetic Channel), Empowered Scans, Field Medicine: 4 -> 3 ticks.
  - PTS Lightning Torrent / Kinetic Channel without their auto-granted tick talent: 2 -> 1 tick.
  - `Entity.interrupt` (no caller today): the old one left the channel's passive effects on for good and fired no `on_channeling_ended`; the new one ends it like a clip (45 live / 51 PTS channels affected).
## 2026-12-01 - Force Grip / Stasis Mastery make Force Choke / Force Stasis instants
- **Data:** each talent has a channel-time entry (`STAT_abl_time_channeling`) of type `modStatType_LimitMax` with no value field in the game data; these 4 entries (live + PTS) are the only `LimitMax` uses in all extracted data. The same talents turn off the ability's passive "during channel" effect 1 (negated `has_ability`) and turn on effect 2, a 4 s DoT with 2 s ticks. Read (with the user) as "channel time capped at 0": no longer a channel. The extractor wrote the type name into `value`; the engine read it as 0 and changed nothing.
- **Change:**
  - `src/extractor/talents.py :: _parse_stat_change`: a stat entry with a type but no value now gets `"value": null` (type kept in `enum_type`). Re-extraction needed; README updated.
  - `src/swtorsim/modifiers.py`: `Modifier.mod_type` (new, default None); `from_stat_change` sets it to `modStatType_LimitMax` for those entries, from either form (`value: null` or the old string value).
  - `src/swtorsim/entities.py :: Player.stat_cap(stats, ability)` (new): lowest `LimitMax` cap on the given stats that applies to the ability.
  - `src/swtorsim/abilities.py :: Ability.cast`: a channel whose channel-time cap is 0 is cast as an instant (`CHANNEL_TIME_STATS`); a cap above 0 logs `[WARN]` and leaves the channel. The tracer's cast record uses the resolved activation. Frozen formulas unchanged. Debug engine regenerated. Docs: `docs/engine_mechanics.md` 6.6, `ARCHITECTURE.md`.
- **Tests:** new `tests/test_channel_time_limit.py` (6): extractor writes `null`; both extracted forms give a `LimitMax` cap of 0; plain entries have no `mod_type`; Force Choke with Force Grip and Force Stasis with Stasis Mastery are instants with effect 2 only, 3 hits, 3 Rage / Focus, no `on_channeling_ended`; Force Choke without Force Grip is still a 1.5 s channel. Full suite 799 tests, all pass.
- **Comparison:** DPS and per-action logs identical on all 7 runnable PTS configs and the 3 live copies. Immortal has Force Grip (discipline auto-grant) and Force Choke is now an instant there, but its old 1.39 s channel ended inside the 1.4 s GCD and the rotation uses no off-GCD ability in that window, so nothing it does changes.
## 2026-12-01 - Stat changes that depend on the stack count follow the current stacks
- **Bug:** `effects.py :: _resolve_branch_modifiers` collected an effect's stat changes once, at creation, from every branch whatever its trigger, with `if_stack_charge` checked at the initial stack count (a refresh rebuilds at that count too). Tactical Probe (`heal_sust_01` live and PTS, both factions): -0.25 s on apply, -0.5 s on `on_stack_charge_increased` count 2, -100% count 3 all held from stack 1, so Kolto Injection / Underworld Medicine were instant at 1 stack. Energy Lode (Advanced Prototype, Tactics), Breaching Shadows (Infiltration), Static Charge (Deception): stat 79 bonuses gated by `if_stack_charge` 2 / 3 / 4 never held (Energy Burst / Cell Burst carry the same damage action at every Energy Lode count, so these bonuses are their only stack scaling).
- **Change:**
  - `_resolve_branch_modifiers` (new `max_stacks` argument, returns `modifier_gates`): when a stat-changing branch is triggered only by `on_stack_charge_increased` or tests `if_stack_charge`, the branches are evaluated once per stack level 1..max; trigger count N holds from N stacks (no count: above the initial count), `if_stack_charge` exactly as before. Other effects are unchanged (one pass, no gates). Serialized branches unchanged.
  - `ActiveEffect.modifier_gates` (new), `has_stack_dependent_modifiers` (new); `get_effective_modifiers` returns the changes held at the current stacks, then scales as before.
  - `abilities.py :: _recalculate_for_stack_change` (new): `handle_modify_stack_charge` now recalculates the owner's cached stats when the stacks change and the effect's stat changes depend on them (it never did, also not for stack-scaling effects); `handle_set_effect_stack_charge` uses the same check (was: stack scaling only).
  - Debug engine regenerated. Docs: `docs/engine_mechanics.md` 7.3 / 7.4, `ARCHITECTURE.md`.
- **Result:** Kolto Injection with Tactical Probe: -0.25 s at 1 stack, -0.75 s at 2 (the changes add, as every other stat change does; the data does not say add or replace), instant at 3. Energy Lode +105% / +210% / +315% at 2 / 3 / 4; Breaching Shadows / Static Charge +100% / +200% at 2 / 3.
- **Tests:** new `tests/test_stack_gated_modifiers.py` (6): Tactical Probe per stack; Kolto Injection cast time per stack (instant only at 3); Energy Lode per stack and after a drop to 2; Breaching Shadows and Static Charge; an ungated stack-scaling effect unchanged; stack changes recalculate stats only for stack-dependent effects. Full suite 809 tests, all pass.
- **Comparison:** DPS identical on the 7 runnable PTS configs and the live copies of Arsenal, Carnage, Marksmanship (no config uses these specs). Annihilation's live copy can't run (its rotation file `Annihilation_Rotation_fixed.json` is missing).
- **Not changed:** Tox Screen / Psych Meds (-2 s cooldown on `on_ability_post_activate`) and Static Barrier (healing received on `on_pre_damage_taken`) still hold from creation.
## 2026-12-01 - Within one effect a stat change sets its slot instead of adding
- **Rule (user):** an effect's stat changes (`modify_stat`, `modify_meta_stat`, `apply_conditional_(meta_)stat_mod`) on the same slot do not add; the later one replaces the earlier one. Slot = stat, flat or percent, targets, conditional tag, actor, owner rule, mod type. Different slots and different effects still add.
- **Change:** `effects.py :: _modifier_slot`, `_keep_last_per_slot` (new); `_resolve_branch_modifiers` keeps the last change per slot (branch index, then action order), per stack level for stack-gated effects. Computed once when the effect is built; nothing extra at lookup.
- **Effects that change (live / PTS data), none used by a saved config:** Tactical Probe / Underworld Medpac -0.5 s at 2 stacks (was -0.75 s; instant at 3 either way). Thermal Yield, Energy Yield, Durasteel Armor, Tactical Armor, Power Yield with Combustion Chamber / Power Focus: +2% damage and +40% armor per stack (were doubled). Systems Upgrade with Efficient Systems: probes +10% (was +20%). Guard with the set bonus on a target with a discipline: -50% (was -47%). `unnatural_might` / `force_valor` / `force_might` / `fortification` class-buff effects with 4 identical +5% Mastery actions: 5% (the engine's class buffs come from the `*_passive` blueprints, which have one). Either/or pairs (talent / no talent, faction variants, exact stack counts) never hold together and do not change.
- **Tests:** `tests/test_stack_gated_modifiers.py`: Tactical Probe per stack updated (-0.5 at 2); new `test_a_later_change_on_the_same_slot_sets_it` (later branch sets the slot, percent and other targets are separate slots, Thermal Yield's layout gives 2% x 5 stacks = 10%). Full suite 810 tests, all pass.
- **Comparison:** DPS identical on the 7 runnable PTS configs and the live copies of Arsenal, Carnage, Marksmanship; no effect in those runs holds two changes on one slot (checked every 5 s for 180 s).
## 2026-12-01 - A cast turned instant counts the cast-speed bonus in its GCD
- **Measured (user, raw logs 2026-12-01):** a cast ability whose cast time an effect cuts to 0 gets a shorter GCD than an ordinary instant when a cast-speed bonus is up. Sorcerer at 10.52% Alacrity under Polarity Shift (+0.20 on stats 256 / 257 / 274): Force Speed to the third ability 2.1-2.3 s across Convection bolts (1.0 s each) against 2.5 s for 1.2 s GCDs; Player 8's Halted Offensive and Convection bolt chains match. Mercenary at 9.32% under Supercharged Celerity (+0.10), no Proficient Tracing: Priming Shot to the third Tracer Missile 3.795 s = 1.3 + 1.2 (beaconed Tracer) + 1.3. Without a bonus nothing changes (Sorcerer 10.52%, no Polarity: 1.4 s, 16 runs). Alacrity counted twice is ruled out by those 16 runs. Single gaps mislead: a cast turned instant is logged 0 to 0.2 s after its GCD starts, and an ordinary cast can be logged up to 0.1 s before the previous GCD ends.
- **Rule:** GCD of a cast turned instant = `base / (1 + Alacrity + stat 274 + stat 256)`, rounded up to 0.1 s.
- **Change (stat input routing, user-approved; formula unchanged):**
  - `src/swtorsim/entities.py :: Player.calculate_gcd`: new `converted_cast` argument; when set, stat 256 bonuses that apply to the ability are added next to stat 274.
  - `src/swtorsim/abilities.py :: Ability.cast`: `converted_cast` = activation type `cast` with a base duration above 0 and a scaled cast time of 0; passed to `apply_cooldown_locks` (new `converted_cast` argument).
  - Debug engine regenerated. Docs: `docs/engine_mechanics.md` 6.4.
- **Tests:** `tests/test_cast_channel_alacrity_bonus.py`, new `ConvertedCastGcdTests` (6): 1.0 s vs 1.2 s under a Polarity-style bonus; no bonus, no change; a targeted cast bonus only for its ability; `ablIgnoreAlacrity` still skips it; `Ability.cast` sets 1.0 s for a cast cut to 0 and 1.2 s for a timed cast. Full suite 816 tests, all pass.
- **Comparison:** DPS identical on the 7 runnable PTS configs (none has a cast cut to 0). Live copies: Carnage and Marksmanship identical; Arsenal (Tracer Beacon) seed 42 43,997 -> 42,340 (-3.8%, the rotation timeline shifts and the random draws diverge), over seeds 1-20 the mean kill time drops 249.4 s -> 247.6 s (about +0.7% DPS). Annihilation live copy can't run (rotation file missing).
- **Open:** two single runs fit no extra bonus (Proficient Tracing under Celerity; Chain Lightning under Polarity Shift), see `TODO.md`.## 2026-12-01 - A cast turned instant takes the shorter of two GCDs
- **Why:** Chain Lightning (2.5 s cast, cut to 0 by Lightning Storm) under Polarity Shift measured 1.185 s to Shock (log 08:49:26), where the previous entry's rule gives 1.0 s; Tracer Missile with Proficient Tracing under Supercharged Celerity measured 1.1 s where it gives 1.0 s. Both are the ordinary GCD. Lightning Bolt (1.5 s cast) stays 1.0 s under Polarity (6 more runs in the same log, first bolt to Shock 1.875-2.073 s).
- **Rule (user-approved, fitted to logs):** GCD of a cast turned instant = shorter of the ordinary GCD (`base x mods / (1 + Alacrity + stat 274)`) and `data cast time / (1 + Alacrity + stat 274 + stat 256)`, rounded up to 0.1 s. The data cast time ignores cast-time modifiers (Proficient Tracing's -0.2 s included). Fits every run of the previous entry plus the two above. In practice: a 1.5 s cast with no GCD modifier counts both bonuses; longer casts and Proficient Tracing's Tracer keep the ordinary GCD.
- **Change (stat input routing; formula and rounding unchanged):** `entities.py :: Player.calculate_gcd` argument `converted_cast` -> `converted_cast_time` (the data cast time); `Ability.cast` passes the activation duration through `apply_cooldown_locks(converted_cast_time=...)`. Debug engine regenerated. Docs: `docs/engine_mechanics.md` 6.4.
- **Tests:** `tests/test_cast_channel_alacrity_bonus.py :: ConvertedCastGcdTests` (now 9): adds a 2.5 s cast keeping 1.2 s (direct and through `Ability.cast`) and the Proficient Tracing / Celerity case at 1.1 s. Full suite 819 tests, all pass.
- **Comparison (against the previous entry's code):** DPS identical on the 7 runnable PTS configs and the live copies of Carnage, Marksmanship and Arsenal. Arsenal's config takes Proficient Tracing, so its beaconed Tracer is back to the ordinary GCD and its DPS back to before both entries (seed 42: 43,997).

## 2026-12-03 - Cast-turned-instant GCD uses multiplicative stat 256 scaling with min(ordinary, cast_term)
- **Why (live-log proof, 2026-12-02 to 2026-12-03):** Live tests on Sorcerer (`Mudk'ip`, `3259` rating = `10.52%` Alacrity) and Mercenary (`Swampert`, `2811` rating = `9.32%` and `1401` rating = `5.08%`) ruled out the previous additive `(1 + A + 274 + 256)` denominator and settled `min(ordinary, cast_term)` over the `data_cast_time <= adjusted_base` gate:
  - **Multiplicative `(1 + A + 274) x (1 + 256)` over additive `(1 + A + 274 + 256)`:**
    - `Mudk'ip` (`10.52%`, `combat_2026-12-02_19_33_14_098691.txt`) under Polarity Shift (`+0.20`) + 5 Focal Lightning (`+0.05`, total `+0.25`): `Shock` (`19:38:34.382`) -> `Bolt #1` (`35.574`, `1.192 s`) -> `Bolt #2` (`36.484`, `0.910 s`) -> `Bolt #3` (`37.377`, `0.893 s`); two Convection Bolts = `1.803 s` (`0.9 s` each, matching Player 8's parse `0.871-0.900 s`). Multiplicative gives `1.5 / (1.3552 x 1.25) = 0.8855 -> 0.9 s`; additive `1.5 / 1.6052 = 0.9345 -> 1.0 s` was `0.2 s` too slow.
    - `Swampert` (`9.32%`, no Proficient Tracing) under HVGC (`+0.03`) + Supercharged Celerity (`+0.10`, total `+0.13`), Power Surge: `Rapid Shots` (`0:00.03`) -> `Tracer Missile` (`0:01.31`, `1.28 s`) -> `Rapid Shots` (`0:02.42`, `1.11 s`); `RS -> RS` span = `2.39 s` (`1.3 + 1.1`). Multiplicative gives `1.5 / (1.2232 x 1.13) = 1.0852 -> 1.1 s`; additive gave `1.1085 -> 1.2 s` (`2.5 s` span). Also resolves the earlier `06_56` HVGC-only (`+0.03`) plain-beacon logs that looked like `1.3 s` twice (`1.5 / (1.1232 x 1.03) = 1.2966 -> 1.3 s`, vs additive `1.3007 -> 1.4 s`).
    - Also confirmed `(1 + A) x (1 + 274)` is ruled out by ordinary GCDs (`1.2 s` on `Mudk'ip` `Shock` `1.192 s` and Player 8's `1.20 s` Polarity instants vs `1.086 -> 1.1 s`), and `(1 + A) x (1 + 274 + 256)` is ruled out by `Mudk'ip` `0.9 s` (`0.9048 -> 1.0 s`).
  - **`min(G_ord, G_cast)` over `data_cast_time <= adjusted_base` gate:**
    - `Swampert` with Proficient Tracing (`1.3 s` GCD base, `1.5 s` raw cast) at `5.08%` (`1401` rating) + `+0.23` (HVGC + Celerity + Improved Vents): `Rapid Shots` (`0:48.01`) -> Power Surge `Tracer Missile` (`0:49.22`, `1.21 s`) -> `Priming Shot` (`0:50.22`, `1.00 s`); anchored `RS -> Priming Shot` span = `2.21 s` (`1.2 + 1.0`). `min(...)` predicts `1.5 / (1.2808 x 1.23) = 0.9521 -> 1.0 s` (`2.2 s`); the `<= adjusted_base` gate predicted `1.1 s` (`2.3 s`). At `9.32%` + `+0.13`, `G_ord` (`1.0628`) beats `G_cast` (`1.0852`), giving `1.1 s` (`2.208 s` across 2 Tracers).
  - **All other confirmed cases match:** `Mudk'ip` `0%` + Polarity (`1.0417 -> 1.1 s`), `10.52%` no bonus (`1.3572 -> 1.4 s`), `10.52%` + 5 Focal no Polarity (`3.89 s` across 3 GCDs = `3 x 1.3 s`, `1.2366 -> 1.3 s`), `10.52%` + Polarity (`0.9577 -> 1.0 s`); `Swampert` `5.08%` no Proficient Tracing + `+0.23` (`2.21 s` for `RS -> Tracer`, `0.9521 -> 1.0 s`); long casts `Concussion Missile` (`2.0 s`, `2.59 s` under `+0.13`, `1.17 s` under `+0.23`), `Chain Lightning` (`2.5 s`, `1.2 s`), and `Halted Offensive` (`3.0 s`, `1.2 s`).
- **Change (user-approved):**
  - `src/swtorsim/entities.py :: Player.calculate_gcd`: updated the converted-cast branch to `gcd = min(gcd, converted_cast_time / ((1.0 + total_alacrity) * (1.0 + cast_bonus)))` (guarded by `converted_cast_time > 0.0`, `not ignore_alacrity`, and `1.0 + cast_bonus > 0.0`). Rounding is unchanged.
  - Docs: updated `docs/engine_mechanics.md` 6.4 with the full formula and live-log evidence; removed the resolved open item from `TODO.md`.
- **Tests:** `tests/test_cast_channel_alacrity_bonus.py :: ConvertedCastGcdTests` expanded to 13 tests covering all live-log cases (Mudk'ip `0.9 s` / `1.3 s` / `1.1 s`, Swampert `1.1 s` / `1.0 s`, Concussion Missile `2.0 s`, Proficient Tracing at `9.32% + 0.13 -> 1.1 s` and `5.08% + 0.23 -> 1.0 s`).

## 2026-12-02 - Engine docs brought in line with the code (docs only)
- **Why:** a documentation review found `docs/engine_mechanics.md` still said the rotation never clips (per-step `clip` policy since 2026-11-28), and `docs/architecture.md` / `docs/combat_math.md` carried facts listed as stale in `engine_mechanics.md` section 19 that nobody had fixed.
- `docs/engine_mechanics.md`: section 5.3 describes the clip policy (thresholds, what clipping does, wake timing); 6.1 step 3 and 6.2 step 2 refer to it; header date note updated; off-hand base accuracy corrected 0.67 -> 0.77 (`Player.recalculate_stats` `Off Accuracy`); bucket 1 caster list gains 449, 450, 451 and the "no verified bucket" caster list now matches `_CASTER_DAMAGE_DISPATCH`; section 19 replaced by a short note that the older docs were corrected.
- `docs/architecture.md`: pointer to `engine_mechanics.md`; first `ResourceTick` random in [0, 1) s; next decision time (lead time, cast/channel hand-off, clip wake); `ChannelTickEvent` row replaced by `ChannelEffectTick` and `ChannelEndEvent`; `can_cast` busy check and clipping only with `allow_clip`; instant order (post-activate first) and cast-reduced-to-0 order; effect keys `ability fqn:effect number`; refresh stacking and end time.
- `docs/combat_math.md`: status note; class buffs and hidden bonus (no hidden Alacrity / Endurance); GCD rounded up (`calculate_gcd`); off-hand accuracy base 0.77 + stat 126; off-hand damage scales only the weapon roll by 0.25 + stat 127; bucket table rebuilt from the dispatch tables (buckets 1-6).
- `ARCHITECTURE.md`, `README.md`: link `docs/engine_mechanics.md` as the behavior reference. `docs/developer_guide.md`: event list uses `ChannelEffectTick` / `ChannelEndEvent`.
- No code changed; no tests or DPS compare needed.

## 2026-12-02 - Docs kept in sync: protocol rule, drift test, [choice] reasons, architecture.md review
- **`AGENTS.md` rule 9 (user request):** the protocol now says to update `docs/engine_mechanics.md` whenever engine behavior changes, labelling new rules `[log]` / `[data]` / `[choice]` with the reason for a `[choice]`.
- **New `tests/test_docs_sync.py` (5):** every name in the `ARCHITECTURE.md` routing table exists in the Python code (`src/`, `tools/`, `tests/`); every event class (`...Event` / `...Tick`) named in the behavior docs is a class in `src/swtorsim`; every `file.py :: name` in `docs/engine_mechanics.md` exists in that file; the bucket tables in `engine_mechanics.md` 10.3 and `combat_math.md` 7 match `_CASTER_DAMAGE_DISPATCH` / `_TARGET_DAMAGE_DISPATCH` exactly. Run against the docs as of the last commit it fails 4 of 5 (`ChannelTickEvent`, `load_class_buff_effects`, `build_bundle`, bucket 1 missing 449-451, the old `combat_math.md` table).
- **`ARCHITECTURE.md`:** two names that no longer existed, found by the new test: `load_class_buff_effects` -> `clear_class_buff_cache, CLASS_BUFF_SOURCES`; `build_bundle` -> `build_asset_bundle` (2 places).
- **`docs/engine_mechanics.md`:** each `[choice]` now carries its reason from the CHANGELOG (Holotraverse, opt-in clipping, falling max charges, cast/channel speed bonus, refresh keeps ICDs, `modify_stack_charge` by `ability_spec`, targeting fallback, action conditions never reached) or says "reason not recorded" (charge recharge Alacrity, modifier snapshot, result gate with no earlier damage, `remove_effect` with no owner, weapon / spell attack-type fallbacks).
- **`docs/architecture.md` sections 7-9 checked against the code:** proc dispatch rewritten in the real order (tags and flags, crit, ability spec / damage / spell / weapon-mode filters with their "any" values, else gate, same-activation, ICD, proc chance with stat 228 and no roll at 100, ICD locked before the branch runs); Force pool max 100 by default (not 500/600), pools start full, regen times `(1 + Alacrity stat)`, Heat classes include Commando / Vanguard; browser mode uses `tools/web/sim_worker.js` and `swtorsim_assets.zip` unpacked into `/home/pyodide/SwtorSim` (not `web/worker.js`, `swtorsim_bundle.zip`, `game_data_bundle.zip`, `/app`).
- **Tests:** full suite 828 tests, all pass (823 before, + 5 new). No code changed; no DPS compare needed.

## 2026-12-02 - Charge recharge counts the instant-reduction bonus (stat 274)
- **Measured (user, live log 2026-12-02):** Sorcerer at 2212 Alacrity rating (7.62% at level 80) under Polarity Shift (+0.20 on stat 274; an implant extends its duration, which is why later Saber Strikes still show a 1.2 s GCD). Volt Rush (10 s recharge, 3 charges) cast at 0.02, 1.30, 2.50, 8.22 and 16.11 s. Two full recharges fit in 16.09 s, so one recharge is at most 8.04 s. Old rule (Alacrity stat only): 10 / 1.0762 = 9.3 s, ruled out. Stat 274 counted: 10 / 1.2762 = 7.9 s, each later cast ~0.3 s after its charge came back.
- **Change (user-approved timing formula):** `src/swtorsim/entities.py :: Player.calculate_recharge_time` divides by `1 + Alacrity + instant_reduction_bonus()` (the unconditional stat 274 bonuses) instead of `1 + Alacrity`. `ablIgnoreAlacrity` still skips both; rounding (up to 0.1 s) and the snapshot at recharge start are unchanged.
- **Docs:** `docs/engine_mechanics.md` 6.4 charge rule relabelled `[log]` with the log; 14.2 table rows for charge recharge, and for cast time / channel duration (stale since the 2026-11-28 256 / 257 change), corrected; the open item in section 18 removed.
- **Tests:** new `tests/test_charge_recharge_alacrity.py` (3: 9.3 s without the bonus, 7.9 s with Polarity Shift and within the 8.04 s bound, `ablIgnoreAlacrity` skips the bonus); the bonus test fails on the old code. Full suite 831 tests, all pass. `tools/gen_debug_engine.py --check`: up to date (entities.py is not traced).
- **DPS (`tools/dps_baseline.py --compare`, same seeds):** all 7 runnable PTS configs unchanged (Darkness, Dirty Fighting, Fury, Hatred, Immortal, Lethality, Pyrotech). Live copies of the skipped configs (PTS 85 build, comparison only): Arsenal 0, Carnage 0, Marksmanship 46525.13 -> 46796.91 (+0.58%; Laze Target's 2 charges recharge faster while Sniper Volley's 274 bonus is up); Annihilation still skipped (rotation file missing).
- **Open:** whether a running recharge follows a later Alacrity change (the engine fixes it at start) is not tested.

## 2026-12-03 - Running charge recharge does not follow a later Alacrity change (verified)
- **Measured (user, in game):** Polarity Shift popped while a Volt Rush recharge was running did not shorten that recharge. This matches the engine, which fixes the recharge length when the recharge starts; no code change.
- **Docs:** `docs/engine_mechanics.md` 6.4 now states it with a `[log]` label; the "Open" note of the 2026-12-02 recharge entry is resolved.
- **Also (docs only):** `docs/engine_mechanics.md` 7.3 notes that reading an effect's stat modifiers once at application changes nothing with the current data. All 101 live / 111 PTS conditional stat branches (`on_apply` or untriggered, on effects with a duration or passive) check `has_ability`, `is_discipline`, `is_target_caster`, or `has_effect` on a passive blueprint (tactical, legendary, talent), all fixed for the fight.

## 2026-12-03 - Spell damage keeps the game's spell type
- **Finding (data):** the game's `effParam_SpellType` (`cbtSpellTypeEnum`) is 1 = weapon, 2 = Tech, 3 = Force. Live raw counts: SpellDamage 564 x 2 / 438 x 3 (never 1; every one of the 1002 live / 823 PTS SpellDamage actions has it); IfSpellHit 93 x 2 / 59 x 3; InvokeProjectile mostly 1; the weapon-defense absorbs (Saber Ward, Chaff Flare, Diversion, Ballistic Dampers) carry 1. Tech classes, tech tacticals / legendaries and elemental / energy relics use 2; Force classes, Force tacticals and internal / kinetic relics use 3.
- **Extractor (`src/extractor/abilities.py :: _decode_action`):** SpellDamage now writes the raw spell type and `attack_type` 4 for 2 (Tech), 3 for 3 (Force), instead of a fixed 3 / 3. Needs a re-extraction (live and PTS) to take effect.
- **Engine (`src/swtorsim/abilities.py :: handle_damage_action`):** a spell damage action with spell type 2 is Tech; otherwise the old fqn / tag / power guess still decides, because data from before this change says 3 everywhere. The hit's spell type now matches the resolved attack type (Tech-class hits carry 2 instead of 3), so spell-type-2 proc filters can match. No live or PTS proc on outgoing Tech damage filters on spell type 2 (only defensive / heal triggers), so DPS is unchanged.
- **Tests:** `tests/test_spell_type.py` (6: extractor decode 2 / 3 / missing; engine data 2 beats the shared-power guess, old 3 keeps the guess, Tech-class hit carries 2). All 837 tests pass; debug engine regenerated (`tools/gen_debug_engine.py`).
- **DPS (same seeds):** 7 PTS configs unchanged (Darkness 18687.39, Dirty Fighting 60219.20, Fury 636.39, Hatred 54205.95, Immortal 18875.76, Lethality 49991.79, Pyrotech 48439.10). Live copies of Arsenal 43997.13, Carnage 43795.02, Marksmanship 46796.91, Dirty Fighting 42637.49: unchanged. Annihilation skipped (rotation file missing).
- **Docs:** `docs/engine_mechanics.md` 10.1 spell attack type rule relabelled `[data]` with the fallback. **Open:** re-extract, then drop the guess (TODO).

## 2026-12-03 - Spell damage attack type comes from the data alone
- **Re-extraction (user):** live and PTS parsed data now carry the game's spell type on every spell damage action (live: Tech classes 291 x 2, Force classes 285 x 3, items 28 x 2 / 18 x 3, legacy 9 x 2 / 9 x 3; PTS: 389 / 332 / 28-18 / 9-9). None is missing.
- **Engine (`src/swtorsim/abilities.py :: handle_damage_action`):** dropped the Tech guess (tech tags, Tech-class fqn, Tech Power with no Force Power). Spell damage is Tech when the data says spell type 2 (or attack type 4), else Force. Weapon actions keep their melee / ranged rule.
- **Tests:** `tests/test_spell_type.py` engine tests now check that the data decides (Tech item proc with shared power -> Tech; Force relic with Tech Power only -> Force; spell type 3 on an agent fqn -> Force). All 837 tests pass; debug engine regenerated.
- **DPS (same seeds, new data):** 7 PTS configs unchanged (Darkness 18687.39, Dirty Fighting 60219.20, Fury 636.39, Hatred 54205.95, Immortal 18875.76, Lethality 49991.79, Pyrotech 48439.10). Live copies, original engine vs now: Arsenal 43997.13 -> 44026.82 (+0.07%: its tactical `ars_gun.dmg_sust_01`, 228 hits, was Force under the guess, now Tech); Carnage 43795.02, Marksmanship 46796.91, Dirty Fighting 42637.49 (tactical `vir_dir.dmg_burst_01`, already Tech) unchanged. Annihilation skipped (rotation file missing).
- **Docs:** `docs/engine_mechanics.md` 10.1 spell rule is `[data]` only; TODO item closed.

## 2026-12-03 - Review fixes (entry points, events, docs)
- **CLI environment (`main.py`, `tools/debug_sim.py`, `tools/measure_proc.py`):** with no flag, runs used to force `live`, whatever the run config said. A PTS config therefore ran on live data, giving wrong DPS (-17% / -39% on the configs checked). Now the config's own `"environment"` decides, and the new mutually exclusive `--pts` / `--live` flags force one (`main.py :: cli_environment`).
- **Diminishing-returns runner (`src/diminishing_returns/runner.py`):** DPS is measured from the first hit (`sim.combat_start_time`), not from time 0, which counted pre-combat. Spawned workers now receive the run config's engine settings (stem matching, projectile flight time, combat distance, flashpoint / operation, environment, GCD stall, incoming-attack settings). Before, they ran on module defaults.
- **Cast finish (`events.py :: CastFinishEvent`):** each finish event remembers the cast it belongs to (`active_cast_started_at`). An event of a cancelled cast can no longer complete a later cast of the same ability early. `[choice]`: the sim had no guard; this one matches the game's one-bar-one-finish behavior.
- **Rotation ids missing from the loadout (`setup.py :: missing_rotation_abilities`):** `prepare_simulation` prints `[WARN]` for each one, because such steps were skipped silently (Hatred `BasicMali.json` lists `assassinate`).
- **Resource trace (`events.py :: ResourceGainEvent`):** the trace now records the amount actually gained (capped at max, or at 0 for a Heat vent), not the amount requested. Only the trace changed, not the resource.
- **Weapon ranges (`run_config.py :: parse_hand_range`):** a hand whose `min` is above its `max` raises `ValueError`.
- **Dead code:** removed `PeriodicProcTick` / `schedule_periodic` (unused since periodic procs moved to the data path; it still printed "Temporary Proc test") and its test. Removed the read of the nonexistent `is_offensive` in `PreCombatRunner`; the pre-combat target is unchanged (dummy unless `"target": "self"`). A first attempt that aimed at `targets_enemy` moved Pyrotech -1.29% and was reverted.
- **Comment / generated engine:** corrected the `abilities.py` comment on charge abilities (they only take `modify_recharge_time`); regenerated the traced debug engine.
- **Docs:** ARCHITECTURE.md (removed rows for tools that do not exist; step 7 trigger dispatch corrected), architecture / developer guide (`schedule_periodic` removed), engine_mechanics (missing-id warning, cast-finish ownership, pre-combat target, section 18 Marksmanship note: no deadlock, 20 stalls / 16.9 s on live). TODO: closed finished items; new item lists the review points that need a decision or a log.
- **Tests:** new `tests/test_run_entry_checks.py` (9 tests). All 845 tests pass. DPS compare (same seeds): all 7 PTS configs +0.00%; live-only Annihilation, Arsenal, Carnage, Marksmanship unchanged.

## 2026-12-03 - Pre-combat hits aimed at the player are dropped too
- **Why:** pre-combat dropped only hits aimed at someone other than the caster. A damaging step aimed at the player (`"target": "self"`) hit the player: the hit started the fight clock at 0 s and was counted as damage dealt. Found while explaining the reverted pre-combat target attempt (Pyrotech's Flame Sweep aimed at the player: clock at 0.0 s instead of 10.2 s, DPS 48,439.10 -> 47,813.48).
- **Engine (`events.py :: DamageHit`):** a hit issued while pre-combat owns the player is dropped whoever it is aimed at. A hit whose target is its own source is always dropped (user decision): this also covers a DoT that a self-aimed pre-combat step puts on the player, whose ticks would land after the pull. No saved config has a self-hit (checked on all 7).
- **Check:** Pyrotech with its pre-combat Flame Sweeps forced onto the player now gives the same run as on the dummy (48,439.10, clock at 10.2 s).
- **Tests:** `tests/test_precast.py :: test_precast_aimed_at_self_never_damages_the_player` (Eradicate aimed at self: no Eradicate or Crushed damage, all counted damage on the dummy); it fails on the old rule. All 846 tests pass. DPS compare: 7 configs +0.00%.
- **Docs:** `docs/engine_mechanics.md` 10.4 #1 and section 16.

## 2026-12-03 - Delayed hits of pre-combat casts are dropped after the pull too
- **Why:** pre-combat only dropped hits while the runner was active. Lacerate as the last pre-combat step (Hatred / Darkness) put its self-centered effect on the player, and its 0.25 s `on_timer_expired` branch fired after the rotation took over: 13,012 (Hatred) / 7,610 (Darkness) damage on the dummy and the fight clock started at 0.25 s. With a step after it, the same branch was dropped.
- **Engine (`events.py`):** `DelayedBranchEvent` and `ProjectileImpactEvent` record whether pre-combat was active when they were scheduled; if so, they resolve inside `_pre_combat_origin`, which makes `is_pre_combat_active` true for the caster: hits are dropped and effects aimed at the enemy are not applied. Self-side actions of the branch (cooldowns, self-buffs) still happen.
- **Tests:** `tests/test_precast.py :: test_delayed_branch_of_last_pre_combat_step_lands_nothing_after_the_pull` (fails on the old rule). All 847 tests pass. DPS compare: 7 configs +0.00%.
- **Docs:** `docs/engine_mechanics.md` section 16.

## 2026-12-03 - Shared run-setting defaults (user decision)
- **Why:** when a run config or web request left out a key, the web page and `load_run_config` disagreed (stem matching on vs off, dummy HP 6M vs 10M, armor debuff on vs off).
- **Defaults now everywhere:** stem matching off (planned for removal), dummy HP 10,000,000, training-dummy armor debuff on. Changed in `run_config.py` (dataclass and loader), `web_gui.py` (request defaults), `tools/simulator_ui.html` (initial HP 10M, stem toggle unchecked, a loaded config without the keys keeps the debuff on and stem off), `main.py` / `tools/debug_sim.py` fallbacks. The HP presets list is unchanged.
- **Not changed:** every saved run config sets all three keys, so no run changes; `dist/` still has the old page defaults until it is rebuilt.
- **Misses and `on_damage_dealt`:** confirmed as is (user: a miss deals no damage); removed from the TODO log checks.
- **Tests:** `tests/test_run_entry_checks.py :: RunConfigDefaultsTests`. All 848 tests pass. DPS compare: 7 configs +0.00%.
- **Docs:** `docs/engine_mechanics.md` settings table, `docs/user_guide.md` example.

## 2026-12-03 - Effect placement rule uses the game's trigger name `on_ability_activate`
- **Why:** the rule in `Effect.execute` that puts an effect with no target override on its caster when it reacts to the caster's own actions checked `on_ability_activated`, a name the data never uses (extractor id 39 is `on_ability_activate`). Cast listeners aimed at the dummy would have stayed on the dummy. No effect today: every effect with that trigger (13 live, 15 PTS) is a passive applied on the player, and over full runs of the 7 configs the rule never moved an effect.
- **Engine:** `abilities.py :: Effect.execute` checks `on_ability_activate`; the dead `on_ability_activated` entry is removed from `triggers.py :: _CASTER_MATCH_TRIGGERS`. Debug engine regenerated.
- **Tests:** new `tests/test_effect_placement.py` (cast listener and damage listener aimed at the dummy go on the caster; other triggers stay on the target); the cast-listener test fails on the old name. All 851 tests pass. DPS compare: 7 configs +0.00%.
- **Docs:** `docs/engine_mechanics.md` effect target rule, `docs/architecture.md` caster-match list; TODO item closed.

## 2026-12-03 - Rotation builder preview uses the matching run config's build (user decision)
- **Why:** the preview always loaded the first file in `data/builds` (`L80_14gcd_marauder.json`), so e.g. a Hatred preview ran at a 1.4 s GCD instead of its config's 1.3 s. It also never set weapon damage (weapon ranges live in the run config, not the build), so weapon attacks had a 0-0 weapon range.
- **Change (`rotation_builder.py :: find_preview_run_config`, `run_dry_run_preview`):** the preview takes the build (`stats_path`) and weapon ranges from the run config for the same discipline (class folder + discipline file, so live and PTS match): the config picked in the builder's dropdown when it is for that discipline, else the first matching file in `data/run_config` (top-level before `custom/`). With no matching config it falls back to the first build file and no weapon damage. The result carries `build_path` / `build_source`; the preview summary shows "Build: <file>" (with "(no matching run config)" on the fallback). `tools/rotation_builder_ui.html` sends the picked config as `run_config_path`.
- **Tests:** new `tests/test_builder_preview_build.py` (4 tests). All 855 tests pass. Sim runs are not affected (preview only).
- **Not changed:** the preview still forces stem matching on; `dist/` not rebuilt.

## 2026-12-03 — Standalone Ability Damage Calculator
- Added `src/swtorsim/damage_calc.py`: transport-neutral calculator API (`catalog`, `preset`, `loadout`, `calculate`) reusing the real extracted blueprints, `Player`/`Dummy` stat recalculation, and the traced copy of `combat_math.calculate_hit` (no engine or combat math files modified).
- Added `tools/damage_calc.py` and `tools/damage_calc_ui.html`: standalone local web tool (default port `8772`) with run-config presets, Live/PTS switching, editable stats/gear/tree choices, toggleable class buffs, raid/dummy debuffs, target state tags, spec/gear/relic buffs with stack counts, custom modifiers, and full per-hit min/avg/max non-crit & crit + bucket/source breakdowns.
- Added `tests/test_damage_calc.py` covering backend calculations (buffs, supercrit, Sundered armor reduction, custom modifiers) and the HTTP server endpoints.
- Extended the Ability Damage Calculator (`src/swtorsim/damage_calc.py`, `tools/damage_calc_ui.html`, `tests/test_damage_calc.py`) with single-cast dry-run branch evaluation, condition-only ability triggers (e.g. Deathmark, Leeching Strike DoT counts, Stealth), 1-click Raid Buffs / Adrenals / Guild Perks, Alacrity-scaled cast/channel/GCD timing & DPCT, and an optional "Include Triggered Procs" preview.

## 2026-12-04: Extract `effSlotType` and scope `is_by_tag` replacement by slot type
- **Extractor** (`src/extractor/abilities.py`): emit `slot_type` from raw GOM `effSlotType` (`conSlotEffectPositive`, `conSlotEffectNegative`, `conSlotEffectOther`) on decoded effects. Requires re-extraction of live and PTS data for parsed blueprints to carry `slot_type`.
- **Engine** (`src/swtorsim/abilities.py`, `src/swtorsim/effects.py`, `src/swtorsim/entities.py`): carry `slot_type` onto `Effect` and `ActiveEffect`, and replace the `not existing_eff.is_by_tag` guard in `Entity.apply_effect` with a same-slot check (`incoming_slot == existing_slot`, keeping `is_dummy_debuff` bypass and falling back to `existing_eff.is_by_tag` when `slot_type` is absent). Fixes Virulence/Dirty Fighting full DoTs (`conSlotEffectNegative`) failing to replace their 5 s linger DoTs (`conSlotEffectNegative`), while still protecting 6-charge hidden trackers (`conSlotEffectOther`, e.g. `affliction:6`, `crushing_darkness:4`, `demolish:5`).
- **Debug engine & docs**: regenerated `src/swtorsim/debug/generated/*_traced.py` via `tools/gen_debug_engine.py`; updated `docs/engine_mechanics.md` §7.2.5 and added regression tests in `tests/test_stack_refresh_reset.py`.

## 2026-12-04 - `reset_timer` runs the effect's `on_refresh` branches (audit report entry 3)
- **Why [log]:** in the Vengeance parse (`audit_parses/Parsely - Player 9 - Log View1.htm`) all 18 Ravage first hits give Bleeding (Shatter) 2 instant ticks and Eviscerate / Draining Scream 1 each. All three run `reset_timer` + `damage` on Ravage (Hemophilic Slash); only Shatter's tick branch also triggers `on_refresh`. The engine reset the timer without running `on_refresh`, so it dealt 1 Shatter tick and never renewed the Bloodmaster buff and tracker.
- **Engine:** `abilities.py :: handle_reset_timer` runs the effect's `on_refresh` branches after the reset (same context as a reapply in `Effect.execute`). 12 effects have both a reset and `on_refresh` branches (Vengeance / Vigilance bleeds, Corrosive Dart, Vital Shot, Incendiary Missile / Round, Serrated Shot / Bolt). Debug engine regenerated.
- **Log check:** a Shatter + Ravage + Hemophilic Slash sim gives 2 Shatter ticks at Ravage hit 1 (was 1), the next natural tick one interval later, as in the log.
- **Tests:** `tests/test_simulation_integration.py :: test_12d_reset_timer_runs_on_refresh_branches` (extra tick, Bloodmaster buff and tracker renewed, tracker stays at 1 stack). All 864 tests pass.
- **DPS compare:** 7 PTS configs +0.00% (no Vengeance / Vigilance config). Live fallback: Arsenal and Carnage +0.00%; Marksmanship -2.8% on seed 42, but over 20 seeds 45,555 -> 45,430 (sd ~730), i.e. RNG divergence from the extra branch rolls (Corrosive Dart's on_refresh re-applies Marked, which is already up).
- **Docs:** `docs/engine_mechanics.md` section 7.5; `docs/parsely_audit_report.md` entry 3 marked done.

## 2026-12-04: Apply untargeted ranged/melee accuracy buffs to offhand accuracy rolls
- **Engine** (`src/swtorsim/combat_math.py :: accuracy_roll`): when `hand == "off"`, include the channel-specific accuracy delta (`Ranged Accuracy - Main Accuracy` for ranged attacks, `Melee Accuracy - Main Accuracy` for melee attacks). Previously untargeted `STAT_cbt_ranged_accuracy` (120, e.g. `Illegal Mods` +30%) and `STAT_cbt_melee_accuracy` (114) were skipped via `_SKIP_BASE_STATS` while `Off Accuracy` omitted them, leaving offhand attacks unbuffed. Confirmed in a Level 80 Live Dirty Fighting parse (`258/258` hits, `0.00%` misses inside `Target Acquired` vs `160` misses outside).
- **Debug engine & tests**: regenerated `src/swtorsim/debug/generated/*_traced.py` via `tools/gen_debug_engine.py`; added `tests/test_offhand_accuracy_routing.py`.

## 2026-12-04: `on_timer_expired` branches run when the effect's own timer runs out (audit report entry 4)
- **Why [log]:** every `on_timer_expired` trigger sits on a timed effect whose `delay` equals its duration. The engine queued a `DelayedBranchEvent` at the raw delay on every application, unlinked to the effect, so (1) a refresh inside the window queued a second hit: Ataru Form_2 is called by Massacre (branch 4, every cast) and by the 20% melee proc (branch 3), giving 2 swings on about half the Massacres, while the Carnage parse (`audit_parses/Parsely - Player 10 - Log View.htm`) has exactly one swing after each of its 75 Massacres (123 swings in all, the other 48 from the melee proc); and (2) the delay ignored Alacrity, while the parse has the swing 0.52 s after Massacre at about 14.5% Alacrity and 0.42 s inside Berserk (0.6 s base). Force Lash (Rage parse, 22/22) and Force Flagellation (Fury parse, 20/20) land at about 0.90 s (1.0 s base).
- **Engine:** `abilities.py :: Effect.schedule_timer_branches` no longer queues a `DelayedBranchEvent` for a timed effect; it arms the branches on the new instance (`effects.py :: ActiveEffect.timer_expired`: caster, ability, context, pre-combat flag). `events.py :: run_timer_expired_branches` runs them once from the instance's own `EffectExpire` or last `DotTick`, before `on_pre_remove` [choice]. A refreshed or removed instance never reaches it, so a refresh leaves one run at the new end and an early removal runs nothing; the duration is already Alacrity-scaled. Instant effects keep `DelayedBranchEvent` (none in the current data). Applies to all 50 PTS / 46 live triggers; 10 of them scale with Alacrity (Ataru Form, Force Lash, Force Flagellation, Renewal, Riposte_2 / Retaliation_2). Debug engine regenerated.
- **Tests:** `tests/test_timer_expired_branches.py` (scaled end, ignore-Alacrity raw delay, refresh and double application give one run, ticking effect via its last tick, early removal runs nothing, PTS Carnage one Ataru swing per Massacre at 0.6 / (1 + Alacrity)). 6 of the 7 fail on the old scheduling. All 875 tests pass.
- **DPS compare:** 7 PTS configs +0.00% (Fury's config casts neither Vicious Slash nor Sweeping Slash, 636 DPS both ways). Live fallback: Carnage 43,795 -> 42,164 (-3.72%) at its seed, 10-seed mean -4.26% (all 10 lower); Arsenal and Marksmanship +0.00%.
- **Log check (Carnage, live fallback, seed 18237, 219 s):** before 89 Massacres -> 175 swings (45 doubled, all 0.600 s), Ataru 16.5% of damage; after 89 -> 135 swings (88 one per Massacre, the last at fight end, + 47 from the melee proc; 0.502 s / 0.401 s inside Berserk at the build's 19.5% Alacrity), Ataru 13.4%; parse 75 Massacres -> 123 swings (75 + 48), 12.3%. The remaining gap is the rotation, not Ataru: the sim casts 89 Massacres / 9 Gores against the parse's 75 / 22, because `BasicPriority.json`'s "massacre or gore" block casts Gore only above 8 Rage (cause of the lower Rage not traced). Fixed PTS loadouts at 15.1% Alacrity: Force Lash / Force Flagellation 1.000 s -> 0.869 s (parse ~0.90 s; the ~0.03 s gap is unexplained).
- **Docs:** `docs/engine_mechanics.md` sections 7.1, 7.7, 18 #6; `docs/architecture.md`; `ARCHITECTURE.md`; `TODO.md` (log check done); `docs/parsely_audit_report.md` entry 4 marked done.

## 2026-12-04 - A passive another ability calls runs only when called, not at load (audit report entry 5)
- **Why [log]:** in the Player 11 Arsenal parse (`audit_parses/Parsely - Player 11 - Log View.htm`) High Velocity Supercharged Gas (`5046419069075456`) appears only after the 2 Explosive Ventilation casts (45.824-51.822 s, 155.855-161.940 s), never at the pull. The load pass ran every passive's entry effects, including the passive Explosive Ventilation calls with `execute_ability`, so its 6 s buff started at the sim start (with no pre-combat: 0-4.3 s of the fight, with Supercharged Velocity stacks).
- **Engine:** `config_load.py :: called_ability_fqns` (same scan as the loader's `_referenced_ability_fqns`); `setup.py :: prepare_simulation` Pass 2 skips the entry effects of a called passive. Pass 1 still registers it, so `handle_execute_ability` finds it [data]. Covers 7 passives: the 6 PTS Mercenary / Commando Supercharged payloads (Arsenal and Gunnery list theirs in the discipline, so "dependency-only" was not enough) and The Life Warden's 600 s lockout (live and PTS). None of the 7 has a load effect that keeps listening. Debug engine unaffected (`gen_debug_engine.py --check` OK).
- **Tests:** `tests/test_called_passive_load.py` (Arsenal selected case, Bodyguard dependency case, Life Warden on PTS and live, ordinary passive still applied, helper scope). 4 of the 5 fail without the change. All 880 tests pass.
- **DPS compare:** 7 PTS configs +0.00%. Live fallback (Arsenal, Carnage, Marksmanship) +0.00%; Annihilation skipped (its rotation file is missing). Scratch PTS Arsenal: with its saved pre-combat +0.00% (the stray buff ended before the pull); with no pre-combat, 10-seed means -0.52% and -0.18% (with Explosive Ventilation), per-seed swings of up to 5% both ways being RNG divergence.
- **Log check (scratch PTS Arsenal, Explosive Ventilation on cooldown, no pre-combat, seed 42):** before, 4 windows of the 6 s buff (-1.675 s and after each of 3 casts); after, 3, each ~1.0 s after a cast (the next heat ability ends Explosive Ventilation, whose `on_pre_remove` calls the buff), as in the parse (1.30 s and 0.12 s).
- **Docs:** `docs/engine_mechanics.md` section 4 step 5 and the `execute_ability` row; `ARCHITECTURE.md`; `docs/parsely_audit_report.md` entry 5 marked done.

## 2026-12-04 — Audit Entry 6: `call_effect` Caller-Tag Propagation & Refresh Listener Order (`Flame Dissipation`, `Tactician`)
- **Engine (`src/swtorsim/triggers.py`, `src/swtorsim/abilities.py`, `src/swtorsim/entities.py`)**:
  - Single-hop reactive-proc caller-tag propagation (`[log]` + `[choice]`): `TriggerManager.dispatch` records the proccing effect's own tags as `proc_caller_tags` (`sub["effect_tags"]`, isolated from the snowball `context["effect_tags"]` so untagged `on_effect_received` listeners like `Flame Dissipation_1` cannot leak incoming tags and recurse). `execute_single_action` (`call_effect`) consumes `proc_caller_tags` into one-shot `called_effect_tags` for the immediate `Effect.execute` -> `Entity.apply_effect` / instant-effect `on_effect_applied` & `on_effect_received` dispatch (without mutating `ActiveEffect.tags` or clearing `context["is_proc"]`, which resource telemetry reads), while `Effect.execute_triggered_branches` and `Effect.schedule_timer_branches` strip both keys so lifecycle triggers (`on_apply`, `on_refresh`, `on_pre_remove`, `on_tick`, `on_stack_charge_*`, `on_timer_expired`, `on_travel_complete`) and 2-hop chains (e.g. on-hit relics -> `on_apply` lockout) never double-fire. Confirmed in-game on Pyrotech (`Superheated Flamethrower` Eff 2 -> untagged Eff 5 triggers `Flame Dissipation` on `Searing Wave`) and Medicine Operative (`Tactical Advantage` Eff 2 -> tagged `Tactical Medicine` Eff 3 re-procs `Tactician`'s `Critical Tactics` on `Surgical Probe`, while `Tactical Superiority` does not).
  - `Entity.apply_effect` keeps existing trigger subscriptions in place and preserves `applied_activation` on same-effect refreshes instead of unsubscribing and appending to the back of `_listeners`, matching in-game application-order semantics (confirmed in-game on Pyrotech: `SHF`-older-than-`FD` at 4 stacks bumps `4 -> 5` and consumes; `FD`-older-than-`SHF` consumes `5 -> 0 -> 1` and bumps `4 -> 5` unconsumed).
  - Regenerated traced debug engine copies (`tools/gen_debug_engine.py`).
- **Tests**: Added `tests/test_call_effect_tag_propagation.py` (12 unit + PTS Pyrotech / Plasmatech / Operative Tactician tests, including `on_apply` / `on_pre_remove` lifecycle exclusions, 2-hop proc -> `on_apply` + resource telemetry preservation, and incoming `effect_tags` snowball isolation) and `test_same_effect_refresh_preserves_trigger_subscription_order` in `tests/test_stack_refresh_reset.py`. Full suite: 893/893 passed.
- **DPS compare**: `Darkness`, `Dirty Fighting`, `Fury`, `Hatred`, `Immortal`, `Lethality` all `+0.00%` (`+0.00` DPS); `Pyrotech.json` single-seed (`seed=884243`) `48,439.10 -> 47,644.25` (`-1.64%`, RNG divergence from extra `Flame Dissipation` procs shifting Heat/RNG), 30-seed mean `48,222.84 -> 48,238.24` (`+15.40` DPS / `+0.03%`, `Flame Dissipation` Eff 3 procs `8.00 -> 9.00`).
- **Docs**: Updated `docs/engine_mechanics.md` (§7.1, §7.2, §9) and marked Entry 6 DONE in `docs/parsely_audit_report.md`.

## 2026-12-04 - Run config `combat_distance` reaches the player and dummy on every run path (found while checking audit report entry 7)
- **Bug**: `Entity.__init__` set `combat_distance = 30.0` on the player and the dummy, and only `web_gui.py` and `debug/proc_measure.py` overwrote it. On the CLI paths (`main.py` `Tester`, `tools/dps_baseline.py`, `tools/debug_sim.py`) a run config's `combat_distance` was ignored, so projectile flight time (`enable_projectile_flight_time`) always used 30. `load_run_config` already stored the value as the engine default (`settings.set_default_combat_distance`).
- **Fix**: `src/swtorsim/entities.py` - the player and the dummy take `get_default_combat_distance()` when created. Not part of the traced debug engine, so no regeneration.
- **Tests**: Added `tests/test_combat_distance.py` (entities take the default; a run config's distance reaches `prepare_simulation`; PTS Thundering Blast at distance 12 lands 0.2 s after its cast ends with flight time on). All 3 fail with the old hard-coded 30. Full suite: 896/896 passed.
- **DPS compare**: all 7 PTS configs `+0.00%`; live fallback (scratch copies) `Arsenal`, `Carnage`, `Marksmanship` `+0.00%`. Every saved config uses 30.
- **Docs**: `docs/engine_mechanics.md` section 1 (position) and section 17 (toggle renamed to its run-config key `combat_distance`). Audit report entry 7 closed as not a bug (Force Speed comes 1-3 ms after the cast bar ends; Galvanized buffs Thundering Blast in flight).

## 2026-12-04 - Audit report entry 9 (Ravage tick timing) closed with no change; a possible 0.1 s server tick documented as not modeled
- **Observations (not a confirmed rule)**: Ravage's hits land at 0.1 / 0.3 / 0.7 s at 7-15% Alacrity in game, although its `effIgnoreAlacrity` is false. How the game times them is not known. The logs fit a pattern where the game fires effect ticks, expiries and timer branches on the next 0.1 s server tick, so scaled ticks (about 0.09 / 0.27 / 0.61-0.65 s) would snap up to those values. Seen in: 5 warrior parses (52 Ravage casts); Blade Barrage and Volt Rush in-game checks (Volt Rush 0.50 s at ~7%, 0.40 s at 25%+); DoT gaps alternating on 0.1 s steps while averaging the exact scaled interval (Eviscerate 0.937 s, Interrogation Probe 1.866 s); one shared 0.1 s grid for activations, ticks and Ravage hits in the Vengeance parse. Massacre hits and Ataru Form swings are off the grid.
- **No code or data change** **[choice]**: the sim keeps exact scaled time because being wrong has a negligible impact (tick counts and average timing already match; events land at most 0.1 s early) and the pattern cannot be modeled well (unknown grid anchor, log jitter, and animation-timed hits that don't follow it, with nothing in the data to say which do). No GOM field marks Ravage, so no extractor default or override was added.
- **Docs**: `docs/engine_mechanics.md` §7.5 (new [choice] rule), §7.7 (Force Lash / Force Flagellation 0.90 s observation), §14.2 (rounding column). `docs/parsely_audit_report.md` entry 9 marked NO CHANGE with Resolution and Corrections; entry 4's open "server tick" point cross-referenced as an unconfirmed observation.

## 2026-12-04 - Engine-made Leave Cover ability: Snap Shot can proc again in combat (audit report entry 10)
- **Bug**: Nothing in the sim took a Sniper / Gunslinger out of cover. The game data has no leave-cover ability (Crouch and Take Cover need `is_not_in_cover`; `take_cover_wrapper` is a parameterless client `custom` action; every `break_cover` effect lands on the enemy), so after the first Crouch the player stayed in cover and Snap Shot procced once per fight. The PTS Marksmanship parse (Player 9) leaves cover and re-crouches 18 times (`Event: LeaveCover`, no ability activation) and makes 19 of 32 Snipes instant.
- **Fix** **[choice]**: `src/swtorsim/config_load.py` - `leave_cover_doc` / `engine_made_ability_docs`: a loadout with `abl.state.take_cover` or `abl.state.take_portable_cover` gets an engine-made "Leave Cover" (`swtorsim.state.leave_cover`, rotation id `leave_cover`): instant, off the GCD, no cooldown or cost, needs `is_in_cover`, and dispels the caster's `tag.abl.buff.cover` effects, so the data's own `on_pre_remove` branches run `leave_cover` and the cover dispels. `src/swtorsim/abilities.py` - new `AbilityBlueprint.fires_cast_events` (default true); Leave Cover sets it false, so its cast dispatches no `on_ability_activate` / `on_ability_post_activate` (also guarded in `events.py` cast finish). `src/swtorsim/rotation_builder.py` - `discover_loadout_catalog` lists it from the same definition (Take Cover icon, off-GCD). No extracted data, run config or saved rotation changed. Regenerated the traced debug engine (`abilities_traced.py` source hash only).
- **Tests**: Added `tests/test_leave_cover.py` (only cover loadouts get it; Crouch -> Leave Cover -> Crouch clears `is_in_cover`, removes Crouch and Spotter, and procs Snap Shot again; refused outside cover; no ability-cast events; builder lists it off-GCD). Full suite: 900/900 passed.
- **DPS compare**: all 7 PTS configs `+0.00%`; live fallback (scratch copies) `Arsenal`, `Carnage`, `Marksmanship` `+0.00%` (no saved rotation uses `leave_cover`; `Annihilation` live copy fails before and after: its rotation file is missing). Scratch live Marksmanship with Snap Shot and `leave_cover`, `crouch` before a Snipe vs the saved rotation: Snap Shot Snipes `1 -> 19` of 37 (parse 19 of 32), 10-seed mean DPS `45,029.9 -> 45,049.0` (`+0.04%`, within the spread; seed 42 alone `-1.6%` from roll divergence).
- **Docs**: `docs/engine_mechanics.md` section 4 (setup), 6.2 (cast events), 15 (new Cover and Leave Cover rule), 17. `docs/parsely_audit_report.md` entry 10 marked DONE with Resolution and Corrections.

## 2026-12-04 - Audit report entry 13 (mid-flight Recklessness) closed as not a bug
- **Finding**: In the PTS Lightning parse, Recklessness goes up at 81.133 s after Thundering Blast (81.034) and Halted Offensive (81.037) finish but before they land; both land as crits and each takes a charge (removed at 81.242, no 2 -> 1 row). The sim already resolves projectile damage, crit and on-hit triggers on landing with the caster's current buffs, so with `enable_projectile_flight_time` on it matches (scratch PTS sim: both land at 4.064 / 4.086 with +60% crit and use both charges). With flight time off (default) Thundering Blast lands at its cast end, before Recklessness. Same cause as entries 7 and 16.
- **No code or data change.** Corrections: Halted Offensive does have `invoke_projectile` (travel speed 7.0, PTS and live). Unexplained single case noted in the report: a Thundering Blast crit landing during a Force Barrier channel (5.8 s Recklessness) took no charge.
- **Docs**: `docs/parsely_audit_report.md` entry 13 marked NOT A BUG with Resolution and Corrections.

## 2026-12-04 - Extractor keeps durationed marker effects: Rabid Projection's 15 s buff (audit report entry 12)
- **Bug**: `_should_drop_effect_entirely` (`src/extractor/abilities.py`) dropped any effect whose actions were all dropped types (`PlayAppearance`, `ModifyThreat`, `Immobilize`, `ModifyMovementSpeed`) before decoding, so the existing rule that keeps action-less effects with a duration never ran. PTS Fury `berserk_shiicho_frenzy_buff` (Rabid Projection) lost its 15 s Effect 2 (only action `PlayAppearance`) and Effect 1's `call_effect -> 2`; Raging Burst, Obliterate, Furious Strike and Force Crush check `has_effect` on that ability for their extra-target branches. The Sentinel mirror `zen_shiicho_valorous_buff` lost its Effect 2 the same way.
- **Fix** **[data] [log]**: an effect made only of dropped action types is dropped only when it has no duration; otherwise it is kept with its tags, duration and stacking, without those actions (268 effects on PTS). Snares and roots kept this way carry dummy-immunity tags and never land; the rest are visual markers and player speed buffs. Extractor only (user re-extracted PTS and live); no engine change, no debug-engine regeneration.
- **Tests**: Added `tests/test_extractor_marker_effects.py` (a 15 s `PlayAppearance`-only effect is kept with no branches and its caller's `call_effect` survives; without a duration it and the call are still dropped). Full suite: 902/902 passed.
- **DPS compare**: all 7 PTS configs `+0.00%`; live fallback (scratch copies) `Arsenal`, `Carnage`, `Marksmanship` `+0.00%`. Fury still deadlocks at 12.3 s on Furious Strike (pre-existing, 636 DPS).
- **Log check (PTS Fury, Gooner)**: Rabid Projection 3.626-18.702, 98.815-113.897, 177.364-192.425 (15.06-15.08 s), each at the first Berserk after a Rabid cast. Sim before: Berserk at 2.5 s removes `Rabid_1`, no Rabid Projection. Sim after: Rabid Projection on the player 2.5-17.5 s (15.0 s).
- **Docs**: `docs/engine_mechanics.md` section 3.4. `docs/parsely_audit_report.md` entry 12 marked DONE with Resolution and Corrections.

## 2026-12-05 - Timed casts shorter than the ordinary GCD cap the GCD at `ceil_0.1(scaled_cast_time)` (audit report entry 8)
- **Bug**: `Ability.cast` (`src/swtorsim/abilities.py`) only passed `converted_cast_time` into `Player.calculate_gcd` (`src/swtorsim/entities.py`) when `scaled_cast_time <= 0.0`. A timed cast shortened below the ordinary GCD (e.g. Engineering `Orbital Strike` `2.0 s - 1.0 s` from `Sector Ranger` -> `0.934 s` at `~7.1%` Alacrity, or Saboteur `Bombing Run` + `Spacer`) locked `next_gcd` for the full `1.4 s` instead of `1.0 s`.
- **Fix** **[log]** (approved frozen-math change to `Player.calculate_gcd`): `src/swtorsim/entities.py :: Player.calculate_gcd` accepts optional `scaled_cast_time: float = 0.0` and takes `gcd = min(gcd, scaled_cast_time)` before `ceil_0.1`. `src/swtorsim/abilities.py :: Ability.apply_cooldown_locks` and `Ability.cast` pass `scaled_cast_time` for timed casts (`is_timed_cast`). Regenerated the traced debug engine (`abilities_traced.py`; `--check` up to date).
- **Tests**: Added `ShortTimedCastGcdTests` (3 tests: short scaled cast caps GCD at `ceil_0.1`, long scaled cast keeps ordinary GCD, PTS Engineering `Plasma Probe -> Orbital Strike -> Frag Grenade -> Explosive Probe` with `Sector Ranger` at `7.15%` Alacrity) in `tests/test_cast_channel_alacrity_bonus.py`. Full suite: 905/905 passed.
- **DPS compare**: all 7 PTS configs `+0.00%`; live fallback `Arsenal`, `Carnage`, `Marksmanship` `+0.00%` (none use a timed cast shorter than `G_ord`).
- **Log check (PTS Engineering, Player 9)**: all 6/6 `Orbital Strike` casts activate the next ability in `0.998-1.008 s` (`Spend : energy` at `+0.997-1.008 s`), 2-GCD spans (`Plasma Probe -> Orbital Strike -> Frag Grenade`) `2.467-2.506 s`. Sim before: `Orbital Strike` locked `1.40 s` GCD, 2-GCD span `2.80 s`. Sim after: `Orbital Strike` locks `1.00 s` GCD, `Fragmentation Grenade` at `+1.00 s`, 2-GCD span `2.40 s`.
- **Docs**: `docs/engine_mechanics.md` §6.4 and `docs/parsely_audit_report.md` entry 8 marked DONE with Resolution and Corrections.

## 2026-12-05 - Audit report entry 11 (`Systems Upgrade` + `Efficient Systems`): no change
- **Check:** Confirmed in-game that `Systems Upgrade` + `Efficient Systems` gives the same `+10%` probe damage bonus as `Systems Upgrade` alone, validating that within one effect a later change to the same stat/target/mode overwrites the earlier one (`effects.py :: _keep_last_per_slot`, commit `1f9ff09`).
- **Docs:** Marked entry 11 **NO CHANGE** in `docs/parsely_audit_report.md` (with notes on `force_valor_passive` and `Sequence Break` BR 3) and clarified + recorded the in-game confirmation in `docs/engine_mechanics.md` §7.3.

## 2026-12-05 - Audit report entry 16 (Plasma Probe hit count) closed as not a bug
- **Finding**: In the PTS Engineering parse (Player 9), each Plasma Probe lands its first hit `+0.79`-`+0.91 s` after the cast (projectile flight, `travel_speed` 3.0) and is recast at `+8.2`-`+8.8 s`, which removes it: 9 hits per probe (8 when recast before `+8.31 s`). With `enable_projectile_flight_time` off (default) the sim lands the first hit at the cast, so the 10th hit fits before the recast. Scratch PTS sim, recast every 8.4-8.6 s: flight off 10 hits (`+0.0` to `+8.3 s`); flight on (30 m) 9 hits (`+1.0` to `+8.38 s`), recast removes the probe, as in the log. Same cause as entries 7 and 13.
- **No code or data change.** No saved run config uses Plasma Probe (saved-config DPS unchanged either way).
- **Docs**: `docs/engine_mechanics.md` section 17 (Plasma Probe flight-time note). `docs/parsely_audit_report.md` entry 16 marked NOT A BUG with Resolution and Corrections.

## 2026-12-05 - Passive regen tick spacing scales with Alacrity (audit report entry 15)
- **Bug**: `ResourceTick` (`src/swtorsim/events.py`) fired every 1.0 s and scaled each tick's amount by `(1 + Alacrity)`. In the parses, regen rows come every `base / (1 + Alacrity)` s: Energy `Restore` rows at 0.925 s (Engineering, ~8%), 0.834 s (Marksmanship, ~20%) and 0.887 s (Virulence, ~13%); Heat vent rows at 1.394 s (Pyrotech, ~7%) and 1.330 s (Arsenal, ~13%), i.e. a 1.5 s base. Force regen is not logged.
- **Fix** **[log]** (Force **[choice]**): `ResourcePool.regen_tick_base` (`src/swtorsim/resources.py`; 1.0 s, `HeatPool` 1.5 s). `ResourceTick` ticks `rate x regen_tick_base` and schedules the next tick in `ResourceTick.next_interval` = `regen_tick_base / (1 + Alacrity stat)`, Alacrity read at each tick; `prepare_simulation` (`src/swtorsim/setup.py`) places the first tick at a random time within one interval. The rate per second is unchanged (`rate x (1 + Alacrity)`); only the tick times and sizes change. Not in the traced debug engine (`gen_debug_engine.py --check` up to date).
- **Tests**: Added `tests/test_resource_tick_interval.py` (Energy / Heat / Force spacing and per-tick amount, unchanged rate per second, Alacrity read at each tick, first tick within one interval). Full suite: 917/917 passed (final run).
- **DPS compare** (old tick patched in memory, same working tree; another session's concurrent `entities.py` / `triggers.py` edit is excluded): saved seeds Darkness -1.33%, Hatred +0.34%, Pyrotech -0.83%, Fury -0.01%, Dirty Fighting / Immortal / Lethality +0.00%; live fallback Arsenal +0.23%, Carnage / Marksmanship +0.00%. 10-seed means: Darkness +0.07%, Pyrotech -0.02%, Fury +0.00%, Marksmanship (live) +0.32% (noise); Hatred -0.42%; Arsenal (live) -1.86%: its rotation runs near the Heat cap, and 1.5 s vents leave heat higher between ticks (seed 105: Tracer Missile refused 83 times, more Rapid Shots). Annihilation is skipped everywhere: its config's `Annihilation_Rotation_fixed.json` does not exist.
- **Log check**: Marksmanship (Energy) parse 0.834 s at ~20% (x 1.20 = 1.00 s base); sim before 1.000 s at 16.5%, after 0.858 s (= 1.0 / 1.165). Pyrotech (Heat) parse 1.394 s at ~7% (= 1.49 s base); sim before 1.000 s at 15.9%, after 1.294 s (= 1.5 / 1.159).
- **Docs**: `docs/engine_mechanics.md` sections 4 (first events), 13 and 14.2; `docs/architecture.md`. `docs/parsely_audit_report.md` entry 15 marked DONE with Resolution and Corrections.

## 2026-12-05 - Trigger apply window `interval_72` (audit report entry 14)
- **Bug**: `TriggerManager.subscribe` (`src/swtorsim/triggers.py`) read only `interval_61` (the rate limit). `interval_72`, on 68 PTS / 66 live triggers (stealth and CC breaks, Infiltration Tactics / Duplicity, Execute / Opportune Attack, Cluster Bombs, Volatile Substance / Blood Boiler, Roaming / Wandering Mend, Bleeding / Burning Offense, all 11 on-hit relics), was ignored.
- **Meaning**: a window after the owner effect is applied in which the trigger does nothing, not a second rate limit. Relics carry `interval_61` 20 s / 4.5 s (tooltip cooldown) and `interval_72` 30 s, and every parse shows relic procs about 21 s apart, the first 0.01-0.03 s into combat. Engineering parse: Series of Shots channel ticks 0.06-0.36 s after each Cluster Bombs application never take a charge; its next ticks, ~1.0-1.3 s after, always do.
- **Fix** **[log]**: `subscribe` takes `applied_time` and stores `window_end = applied_time + interval_72`; `dispatch` skips the listener until then (after the else gate, before the same-activation rule and rate limit). `Entity.apply_effect` (`src/swtorsim/entities.py`) passes the current time, or none while `sim.loading` (effects loaded before the fight have no window). Not scaled by Alacrity (in-game relic test at 3.8k Alacrity: first proc after 30 s). A same-effect refresh keeps the original window (Carnage parse: in 6 of 22 cycles Execute is consumed 0.09-0.10 s after an Ataru swing that re-applied it; restarting the window on refresh dropped live Carnage 0.20% over 10 seeds and blocked ~12 consumptions the parse shows). Swapping a relic for a similar one re-applies it and starts a new 30 s window (in-game test). Traced debug engine regenerated.
- **Tests**: Added `tests/test_trigger_apply_window.py` (window blocks then allows, no window at load, no Alacrity scaling, `interval_61` after the window, PTS relic loaded at setup has no window, PTS Cluster Bombs window starts at apply and a refresh keeps it). Full suite: 917/917 passed.
- **DPS compare** (window patched out in memory, same working tree, so another session's concurrent regen-tick change is in both runs): all 7 PTS saved configs and the live fallbacks Arsenal / Carnage / Marksmanship +0.00%. Annihilation is skipped everywhere (missing rotation file).
- **Log check**: Vengeance parse (Player 9) 26 Impales -> 26 Bleeding Offense hits; scratch PTS Vengeance sim before and after 16 Impales -> 16 Bleeding Offense hits, the first at 2.7 s (passive loaded at setup, no window). Carnage parse: 22/22 Execute consumptions, 6 within 0.1 s of a re-applying Ataru swing; live Carnage sim after: 0 consumptions blocked. Engineering: scratch PTS sim identical before and after; its first Series of Shots tick comes 4.37 s after Cluster Bombs lands (scratch rotation), so the window cannot show there. A follow-up check confirmed the parse's charges go on Series of Shots ticks only (`weapon_mode: 3`, ranged weapon hits): in 4 windows Interrogation Probe / Railgun / Plasma Probe / Corrosive Dart tick for ~5 s with a charge left and never take it.
- **Docs**: `docs/engine_mechanics.md` sections 11.2 (6c) and 14.2. `docs/parsely_audit_report.md` entry 14 marked DONE with Resolution and Corrections.

## 2026-12-05 - Cluster Bombs first-charge timing (audit report entry 14, follow-up)
- **Finding**: no engine change. The scratch PTS Engineering sim's first Cluster Bombs charge 4.37 s after the apply (parse ~1.2 s) came from the scratch setup: its priority list cast Interrogation Probe (`cooldown` 0.0 in PTS and live data; the parse casts it once) every GCD, and at `combat_distance` 30 Explosive Probe flies 1.5 s (`travel_speed` 2.0), longer than the 1.4 s GCD, so it sticks after Series of Shots starts and goes off on a tick inside the 0.5 s `interval_72` window.
- **Log check**: Engineering parse (Player 9): the probe sticks 1.20 s after each of 12 casts (about 24 m; Plasma Probe's first hits at +0.79-0.91 s fit 24-27 m), goes off 0-0.2 s later, and Series of Shots starts about 0.2 s after that. Scratch PTS sim with the parse's cast order at `combat_distance` 24: probe sticks at +1.20 s, charges at +1.05 / +1.91 / +2.77 s (parse about +1.2 / +2.1 / +3.0 s), all in one channel.
- **Docs**: `docs/parsely_audit_report.md` entry 14 Corrections (5) replaces the open item.

## 2026-12-05 - `is_channeling` condition kept and evaluated (audit report entry 13, case 3)
- **Finding**: in the Lightning parse, a Thundering Blast crit at about 7.82 s during Recklessness used no charge while Force Barrier was channelled (7.654-8.593 s). The data explains it: both charge-use branches of `abl.sith_inquisitor.recklessness` Effect 1 (`recklessness_36_1.json`, sub-effects 4 and 6) carry `effCondition_IsChanneling`, negated, actor caster. Force Barrier's own data has nothing that blocks procs or charges.
- **Fix** **[data]**: `src/extractor/abilities.py` no longer lists `effCondition_IsChanneling` in `DROPPED_CONDITION_TYPES`; it decodes to `is_channeling`. `src/swtorsim/requirements.py :: evaluate_single_extracted_condition` evaluates it: true while the actor has an active channel (a timed cast bar does not count), optionally of the named ability. All 16 PTS uses are negated with no ability named.
- **Re-extract needed**: the parsed data on disk does not have the condition yet (TODO item added).
- **Tests**: Added `tests/test_is_channeling_condition.py` (channel / cast bar / idle / named ability; extractor keeps the negated caster condition on Recklessness's charge branch). Full suite: 923/923 passed.
- **DPS compare**: all 7 saved PTS configs +0.00% (expected: parsed data unchanged until re-extract).
- **Docs**: `docs/engine_mechanics.md` section 3.2 and condition table; `ARCHITECTURE.md` condition count 37; `docs/parsely_audit_report.md` entry 13 follow-up.

## 2026-12-05 - Re-extract with `is_channeling` kept: DPS compare
- **Data**: the user re-extracted live and PTS. Parsed files with `is_channeling`: 16 PTS, 10 live. TODO re-extract item removed; the stale re-extract note in `docs/engine_mechanics.md` section 3.2 removed.
- **DPS compare** (saved seeds, against the earlier baseline from this day): Darkness 18,437.98 -> 18,789.08 (+1.90%); Dirty Fighting, Fury, Hatred, Immortal, Lethality, Pyrotech +0.00%. Annihilation / Arsenal / Carnage / Marksmanship skipped (invalid run configs, as before).
- **Cause**: with `is_channeling` forced back to always true, Darkness returns exactly 18,437.98, so the whole change comes from this condition. 20 Depredating Volts crits (a channel) no longer use a Recklessness charge, leaving the charges for later direct-damage crits. Total damage +0.07%; the fight ends 9.8 s sooner (543.2 s -> 533.4 s).
- **Tests**: full suite 923/923 passed on the new data.

## 2026-12-05 - `is_discipline` checks the named disciplines (data check of dropped conditions)
- **Finding** (data check of everything the extractor drops or the engine passes unchecked): `effCondition_IsDiscipline` names its disciplines in `effIdLookupListParams.effParam_Disciplines` (59 PTS uses). The extractor did not keep the list and `requirements.py` returned true, so base-class abilities with one branch per discipline ran every branch: Severing Slash / Cleaving Cut (one weapon hit per discipline, 3 instead of 1), Tactical Overdrive / Hot Streak (all three cooldown branches), Overcharge Saber (Hatred stat on every Assassin), Force Speed (Darkness branch for every Assassin), Below the Belt (Saboteur branch for Dirty Fighting). None is in a saved rotation (Toxic Haze, in Lethality, also needs a healer set bonus or legendary).
- **Fix** **[data]**: `src/extractor/abilities.py :: _decode_condition` writes `disciplines` (resolved FQNs). `src/extractor/disciplines.py` writes the discipline's `fqn` into each discipline file. `src/swtorsim/run_config.py :: discipline_fqn_for_spec` reads it (fallback: the path the extractor builds from it, `.../disciplines/<class>/<discipline>.json` -> `dis.<class>.<discipline>`). `src/swtorsim/settings.py` keeps the run's discipline (`set_default_discipline` / `get_default_discipline`, in `snapshot_engine_settings` for worker processes), set by `load_run_config`, the web GUI run paths (incl. its worker `settings_dict`) and the rotation builder preview; `Player.__init__` stores it as `discipline_fqn`. `requirements.py` checks it; non-player actor -> false; no list or unknown discipline -> true **[choice]**.
- **Re-extract needed** (TODO item added).
- **Tests**: Added `tests/test_is_discipline_condition.py` (condition cases, Severing Slash branches each keep one discipline, spec-file FQN and path fallback, setting carried by the snapshot, new Player reads it, `load_run_config` sets it). Full suite: 934/934 passed.
- **DPS compare**: all 7 saved PTS configs +0.00% (parsed data unchanged until re-extract).
- **Other results of the data check (no change)**: `IfCalledByEffect` on a branch sits only in effects reached by a call; `IsAlive` / `IsEnemy` hold on one live dummy (the 2 negated `IsAlive` are Roaming / Wandering Mend); `IfWeaponType` only gates usability inside OR logic; `InRange` gates only melee / Ataru (7 m) checks and range-picked projectiles (flight time only). `effParam_DisableCritRoll` (dropped) sits on two 1-damage marker hits (Madness Force Lightning Eff 6, Balance Telekinetic Throw Eff 6) and Trishin's Retort; not in a saved config.
- **Docs**: `docs/engine_mechanics.md` condition table.

## 2026-12-05 - Re-extract with `is_discipline` lists: DPS compare
- **Data**: the user re-extracted. Parsed files with `disciplines` on `is_discipline`: 41 PTS, 39 live (every file that has the condition). All 48 discipline files per environment carry `fqn`. Severing Slash's three weapon-hit branches name Deception, Hatred and Darkness. TODO re-extract item removed.
- **DPS compare** (saved seeds, against the numbers saved before the change): all 7 PTS configs +0.00% (Darkness 18,789.08, Dirty Fighting 52,340.92, Fury 636.34, Hatred 54,392.78, Immortal 18,875.76, Lethality 51,139.12, Pyrotech 47,249.69), as expected: no saved rotation casts an ability with a per-discipline branch.
- **Live-run check**: Darkness evaluates 2 checks (Darkness listed, player `dis.assassin.darkness`) -> true. Lethality evaluates 52 Toxic Haze checks (Sawbones / Medic listed) -> false, and 6 Stim Boost "not Medic" checks -> true. The discipline reaches the player on the DPS-baseline path.
- **Tests**: full suite 934/934 passed on the new data.

## 2026-12-05 - Heat regen tick base back to 1.0 s (correction to audit entry 15)
- **Finding**: The 1.5 s Heat tick base (commit `0911eb5`) came from Heat `Restore` rows every 1.394 s (Pyrotech) / 1.330 s (Arsenal). A raw Pyrotech combat log with amounts shows every such row is 2.0 heat (1.0 / 0.0 as heat runs out): they are Heat Flow Recycler's 1.5 s tick (Arsenal: Terminal Velocity), not the passive vent, which is not logged. Energy's evidence stands (Operative / Sniper have no always-on periodic energy effect).
- **Fix** **[choice]**: Removed `HeatPool.regen_tick_base = 1.5` (`src/swtorsim/resources.py`); Heat uses the shared 1.0 s base like Energy and Force. Rate per second unchanged.
- **Log check**: the same raw log fits the 5 / 3 / 2 per second brackets (in-combat burst: heat reaches 0 inside the logged 263.9-265.3 s window; a flat 5 per second reaches it ~10 s early). It cannot tell a 1.0 s from a 1.5 s tick: the deciding rows fall after combat ends, where the vent rate is unknown.
- **Tests**: `tests/test_resource_tick_interval.py` (Heat now on the 1.0 s base). Full suite: 934/934 passed.
- **DPS compare**: saved seeds Pyrotech +3.53%, other 6 PTS configs +0.00%; live fallback Arsenal +1.69%. 10-seed means: Pyrotech -0.56%, Arsenal (live) -0.04% (noise).
- **Docs**: `docs/engine_mechanics.md` (resource tick), `docs/architecture.md`, `docs/parsely_audit_report.md` entry 15 correction (5).
## 2026-12-05 - Pyrotech heat gap in Player 12's parse explained (no engine change)
- **Finding**: Replaying the parse's casts dropped 36 casts for heat. Every sim heat cost matches the data (Thermal Yield, Flame Barrage, Vent Heat, Combat Tech, Heat Flow Recycler checked). The gap is the starting state: the parse entered the pull with 5 Flame Dissipation stacks, so its first Searing Wave was free; the replay script built its own rotation without the pre-combat opener. With a 6 Flame Sweep pre-combat opener the replay casts every logged cast (0 heat skips).
- **Searing Wave cost order confirmed**: a raw log (Swampert, 16:56) has Searing Wave at 4 stacks paying 8, so the cost is taken before Searing Wave adds its own Flame Dissipation stack, as the sim does. Flame Dissipation's own stack and its 5-stack check run in the order the effects were applied: Superheated Flamethrower first (first cycle) uses the stacks up at 4 + 1; Flame Dissipation first (later cycles) checks first, as in the parse (4 -> 5 kept; 5 used up, then a new stack at 1). The sim already matches both.
- **No code change.** Pre-pull stacks are already supported through `pre_combat` steps (`data/rotations/powertech/firebug/Rotation.json` opens with 5 Flame Sweeps, entering the pull at 4 stacks).
## 2026-12-05 - TODO cleanup: post-activate order confirmed, Fury deadlock item dropped
- **Confirmed in game (user)**: the instant post-activate-before-entry-effects order (CHANGELOG 2026-11-25) passed its checks; the reorder stays. Open TODO item removed.
- **Dropped by user decision**: the Fury Furious Strike (Rage) deadlock item; the repo `Fury.json` rotation is left as is. No code change.
## 2026-12-06 - Percentage `modify_cooldown` scales off Alacrity-scaled cooldown (`[log]`)
- **Finding**: In a PTS Carnage log (`combat_2026-12-06_02_17_50_040832.txt`), `Devastating Blast` (`12.0 s` base, `~8.6 s` under Berserk) cuts its own cooldown via `Rabid` (`modify_cooldown`, `-0.8`, `is_percentage=true`) and still cannot be recast on the next `1.1 s` GCD. Subtracting `80%` of the base cooldown (`-9.6 s`) would have left `0 s`; subtracting `80%` of the Alacrity-scaled cooldown leaves `~1.7 s`.
- **Fix**: `src/swtorsim/abilities.py :: handle_cooldown_modification` now computes percentage deltas from `caster.calculate_cooldown(abl.cooldown, ability=abl)` instead of raw `abl.cooldown` (flat cuts, `-100%` resets, and `modify_recharge_time` unchanged). Regenerated `src/swtorsim/debug/generated/abilities_traced.py` via `tools/gen_debug_engine.py`.
- **Tests**: Added `tests/test_cooldown_pct_mod.py` (3 tests: scaled-CD percentage cut, `-100%` reset, unscaled flat cut). Full suite: 937/937 passed.
- **DPS compare**: all 7 saved PTS configs +0.00% (Darkness 18,789.08, Dirty Fighting 52,340.92, Fury 636.34, Hatred 54,392.78, Immortal 18,875.76, Lethality 51,139.12, Pyrotech 48,916.96).
- **Docs**: `docs/engine_mechanics.md` (§10 action table, §18 #5), `TODO.md` (removed percentage cooldown cut log check).
## 2026-12-06 - Remove stat `451` (`stat_cbt_force_damage_dealt_modifier`) from `_CASTER_DAMAGE_DISPATCH` (`[log]`)
- **Finding**: In PTS Fury logs (`combat_2026-12-06_02_17_50_040832.txt`, L85, `Force Bonus Damage = 11,189.3`, L80 Ops Dummy `17,225` armor), `Obliterate`'s `Shii Cho Mastery` buff (`+15%` armor pen, `+15%` crit dmg, `+3%` stat `451`) produced `Force Choke` `3,258 -> 3,441` (`1.05617x`) and `Force Crush` `4,582 -> 4,839` (`1.05609x`) / `14,051 -> 14,840` (`1.05615x`), matching `15% -> 30%` armor pen alone (`1.05616x`) to 1 damage. Stat `451` is a 0% no-op on PTS (both direct hits and DoTs).
- **Fix** (explicit user request): Removed `"451"` and `"stat_cbt_force_damage_dealt_modifier"` from `src/swtorsim/combat_math.py :: _CASTER_DAMAGE_DISPATCH` and regenerated `src/swtorsim/debug/generated/combat_math_traced.py`.
- **Tests**: Added `tests/test_stat_451_noop.py` (2 tests). `tests/test_docs_sync.py` (5/5) + full suite: 939/939 passed.
- **DPS compare**: `Fury.json` `636.34 -> 632.34` (`-0.63%`, only spec using `451`); other 6 saved PTS configs `+0.00%`.
- **Docs**: `docs/engine_mechanics.md`, `docs/combat_math.md` (§7 bucket table), `TODO.md`.
## 2026-12-07 - Ability Sheet tool (`tools/ability_sheet.py`)
- **What**: New standalone CLI for cooldowns and charges. Runs `setup.py :: prepare_simulation` for a run config (no combat events) and reports, per active ability, the data cooldown / max charges / recharge time and the values after passives, talents, gear and class buffs with no Alacrity (user request: the Alacrity stat and every instant-reduction bonus, stat 274, count as 0). The numbers come from `Player.calculate_cooldown` and `Player.calculate_recharge_time` run on a read-only view of the player without Alacrity (`_NoAlacrityView`; setup and the player are unchanged) and the max charges `Ability.apply_charge_modifiers` sets (no formula changed or copied). Lists what changes them with the source: stat changes 64 / 422 / 423 held at setup (`modifiers.active`) or in the loadout but not held at setup (`modifiers.not_active_at_setup`: procs, combat buffs, failed branch conditions), untargeted ones once in `global_modifiers`, and in-combat actions (`modify_cooldown`, `cooldown_mod`, `modify_recharge_time`, `grant_charge`, `modify_ability_stack_charge`) matched by `abilities.py :: _find_target_abilities`. `--output <path>` writes JSON; `--pts` / `--live` pick the data.
- **Buffs / debuffs**: `effects` lists every timed effect (duration > 0) of the loadout that the game does not hide. The hidden flag is in both the extracted data (`effInitializer_SetHidden` / `effParam_IsHidden`) and the parsed JSON (`is_hidden`, set by `src/extractor/abilities.py :: _is_effect_hidden`), but `abilities.Effect` drops it, so the tool reads each blueprint's parsed file (`file_path`). `kind` comes from `slot_type` (Positive = buff, Negative = debuff, Other = other). Each shows data vs setup duration (`Player.calculate_effect_duration`, stat 65, no Alacrity) and max / starting stacks (`ActiveEffect.from_effect`, stats 61 / 60), with the stat changes behind them (active / not active at setup; untargeted ones in `global_modifiers`). Checked: Pyrotech Energy Shield 12 -> 15 s (Close and Personal); Boiling Point's +1 Thermal Yield stack listed as not active at setup (30 s buff gained in combat).
- **Proc cooldowns**: `procs` lists every non-lifecycle trigger branch with a cooldown whose own effect or an effect it applies is not hidden (named and `kind`-labelled after the first non-hidden applied effect). Two mechanisms, often both (relics): rate limit = `interval_61` + matching flat stat 229 (as `triggers.py :: TriggerManager.dispatch`; no Alacrity division here); lockout effect = a negated `has_effect` on the caster whose tagged effect the proc applies (`call_effect`, followed through chains in the same ability), duration after stat 65. `effective_cooldown` = the longer. Also: proc chance (data), `interval_72` apply window, `listening_at_setup`, `shares_lockout_with`, `procs_left_out_hidden`. Negated `has_effect` checks on the target or without an applied tagged effect (Creeping Terror / Deathmark re-apply checks) are not lockouts. Checked: Bloodletting 15 s (Bloodletting_3), relics 20 s rate limit + 20 s lockout, Raze 9 s shared by its two branches; no saved config has a stat 229 change (covered by a test with one fed in).
- **Discipline mode** (user request: all classes and specs, tacticals and implants unequipped): `build_spec_sheet` / `--spec class/discipline` / `--all-specs --output-dir <dir>` (one `<class>_<discipline>.json` per discipline, 48 on PTS). No run config: the discipline's `active_abilities` only (user choice: no skill tree choice), plus the Mastery Surge, Power Surge and Critical Surge relics (user choice), no stats, engine settings at the run config defaults (stem matching off, projectile flight off, 30 m, in an operation, discipline FQN set). Checked: 48/48 disciplines on PTS. Mirror pairs do not always match: e.g. Gunslinger's Vital Shot / Shrap Bomb carry 4-5 rate-limited trigger branches where Sniper's Corrosive Dart has 1, and the mirrors' baseline ability lists differ (game data).
- **CSV** (user request): `--csv <path>` (single sheet or `--all-specs`, all disciplines in one file) writes `class, spec, type, name, cooldown, max_charges` with the after-setup values: abilities (cooldown, or recharge time per charge for charge abilities; max charges), procs (effective cooldown), buffs / debuffs (max stacks as max_charges); identical rows once; UTF-8 with BOM. Checked: 48/48 PTS disciplines, 3811 rows.
- **`loaded_as`** (user request; JSON field on abilities, buffs / debuffs and procs, CSV column): why the source ability is in the loadout: `discipline`, `skill tree`, `tactical`, `implant`, `relic`, `engine` (engine-made), or `triggered by <ability>`. `config_load.load_complete_loadout` loads every ability a loaded one triggers by name, whatever that trigger's conditions: e.g. Shock's Lightning-only branch (Convulsing Currents + Crushing Darkness DoT) re-casts Crushing Darkness, so Darkness Assassins and Madness Sorcerers get Crushing Darkness rows. Those rows are kept and labelled, not dropped (some are real, e.g. Personal Heavy Ordnance). Checked: 48/48 PTS disciplines, 3814 rows, no `unknown`.
- **Engine**: unchanged (no DPS compare needed).
- **Tests**: Added `tests/test_ability_sheet.py` (22 tests). Full suite: 961/961 passed.
- **Checked**: runs on all saved configs except `Annihilation.json`, whose `rotation_path` (`data/rotations/marauder/annihilation/Annihilation_Rotation_fixed.json`) does not exist (pre-existing). `Arsenal`, `Carnage`, `Marksmanship` fail validation on PTS and run with `--live`.
- **Docs**: `ARCHITECTURE.md` (tool row).

## 2026-12-08 - Ability Sheet: gear variant rows (`tools/ability_sheet.py`)
- **What** (user request: account for skill tree choices, tacticals and implants, alone and combined, without missing any): discipline mode (`--spec`, `--all-specs`) now adds a CSV row for every setup of skill tree choices, tacticals and implants that gives an ability, proc or buff / debuff a new value. The new `modified_by` column names the setup (e.g. `tactical Two Cloaks + skill tree 51.2 Fade`; a tree choice that loads several blueprints is labelled with their names joined by `&`). Baseline rows keep `modified_by` empty. `--no-gear` gives the old baseline-only output. The JSON sheet gains `gear_variant_rows` and `gear_setups_run`.
- **How** (`build_gear_variants`, `[choice]`: run the engine rather than read the modifiers, so no matching rule can be missed): options = every skill tree choice of the discipline plus every tactical and implant that run config validation allows for the class (`run_config.filter_gear_for_class`). Each option is run through `prepare_simulation` alone, and left out of a setup that holds every option at once. A row is touched by an option when its signature changes; the signature covers the numbers, the held stat changes, and the untargeted ones of the same stats, so a cap or a longer lockout cannot hide a change. Leaving an option out catches one that changes something only another option loads. Then every valid setup of a row's touching options is run: one choice per tree level, one tactical, at most two implants. Options that touch nothing cannot change the row, so every full setup is covered. A setup is listed only when its value differs from the baseline and from every smaller setup inside it. A final baseline rerun checks that no state carries over between setups.
- **Checked**: 48/48 PTS disciplines in about 10 min, no warnings. 6569 rows: 3814 baseline, 2733 one-option rows, 22 combined setups (e.g. Force Cloak 90 s / 2 charges with Two Cloaks + Fade; Grapple / Harpoon with Second Contract + Manhunter; Targeted Outbreak / Heart Beat Acquired with Improved Targeting Package + Focused Integration / Fusion). 10 of the 22 were found only by the leave-one-out pass: the option alone changes nothing because the ability comes from the tree choice (e.g. Augmented Holocomm + the Holotraverse / Trick Move choice). Tacticals of the class's other discipline are included, because the class filter allows them.
- **Speed**: parsed JSON reads and `_referenced_ability_fqns` are cached per file for the run (`_parsed_doc`, `_referenced`); setup output during the variant runs is captured, and its `[WARN]` / `[FAIL]` lines are reported once.
- **Engine**: unchanged.
- **Tests**: `tests/test_ability_sheet.py` `AbilitySheetGearVariantsTest` (5 tests: option list, single and combined Force Cloak rows, implant cooldown change and added buff, setups that add nothing are left out, slot limits of `_valid_subsets`). Full suite: 966/966 passed.
- **Docs**: `ARCHITECTURE.md` (tool row), module docstring.

## 2026-12-08 - Ability Sheet: faster gear variant runs (`tools/ability_sheet.py`)
- **What** (user request: speed it up without changing the output): `--all-specs` runs the disciplines in separate processes (`_spec_job`, `concurrent.futures.ProcessPoolExecutor`). New `--jobs N` sets how many run at once (default: CPU count, at most 16; `1` = in the calling process). Results are written in discipline order, and each discipline sets its own engine settings in its own process, so the output does not depend on `--jobs`. Discipline-mode setups load blueprints with `_load_loadout`: the same steps as `config_load.load_complete_loadout`, but each parsed file is read from disk once per run, and its references are scanned once. The text is parsed again for every setup, because blueprints keep references into the JSON they are built from, so each setup still gets its own objects.
- **Checked**: 48/48 PTS disciplines; the CSV is byte-identical to the one from before this change, both with `--jobs 1` and with 16 processes. Time: 10 min 12 s -> 5 min 20 s (cache only, `--jobs 1`) -> 35 s (16 processes).
- **Engine**: unchanged. Run-config mode still uses `load_complete_loadout`.
- **Tests**: `test_cached_loader_matches_engine_loader` (same blueprints and order as `load_complete_loadout` for Darkness with every option; fresh objects on each call).
- **Docs**: `ARCHITECTURE.md` (tool row), module docstring.

## 2026-12-08 - Ability Sheet: slot columns instead of `modified_by` (`tools/ability_sheet.py`)
- **What** (user request: an output format that follows good practice): the `modified_by` column packed a list into one cell (`+` between options, `&` inside a tree choice). It is replaced by one column per slot, one value per cell: `tactical`, `implant_1`, `implant_2` (sorted by name), and `tree_23`, `tree_27`, `tree_39`, `tree_43`, `tree_51`, `tree_64`, `tree_68`, `tree_73` (the choice's name, e.g. `tree_51` = Fade). An empty cell means nothing equipped there; baseline rows have every slot column empty. A tree choice that also grants an ability is named after its first blueprint (Manhunter + Grapple -> `Manhunter`). `TREE_LEVELS` holds the 8 levels every discipline uses on PTS and live; `gear_options` raises on any other level. Checked: names are unique within each slot for all 48 disciplines on both data sets.
- **Checked**: PTS CSV has the same 6569 rows as before (same values and order; only the columns changed); live 6698 rows; no warnings.
- **Tests**: `AbilitySheetGearVariantsTest` now reads the slot columns; added `test_slot_columns`.
- **Docs**: `ARCHITECTURE.md` (tool row), module docstring.

## 2026-12-08 - Web pages: five UI fixes (`tools/*.html`)
- **What** (user request: the top five of the proposed UI updates):
  1. Debugger: the Details panel now stays in view while the page scrolls. Its column was only as tall as the panel, so `position: sticky` had no room to work; the column now stretches to the row height (`main > .col:last-child { align-self: stretch }`).
  2. Builder: the step-row buttons (Save Template, up, down, Clone, x) no longer cover the ability dropdown. The row wraps, and the dropdown shrinks down to 140 px (`.step-actions`, `flex-wrap`).
  3. Same look on every page. The Debugger and Damage Calculator use the Simulator's colors and get a light/dark button (stored in `swtorsim_theme`, the key the Simulator and Builder already use; open tabs on the same origin follow a change). Env labels are "Live (7.9)" / "PTS (8.0)" everywhere (the Damage Calculator said 80 / 85). Every header starts with the "SwtorSim" badge and the page name. The Builder's link back to the Simulator is now first in its header buttons. The Debugger gets a "Combat Simulator" link: `index.html` in the web build; locally, the `from` address the Simulator passes (http/https only). The Simulator also passes its theme to the local Debugger with `?theme=`.
  4. Simulator header stays still during runs: the status / progress area, Run button, preset select and backend badge have fixed widths; the status text no longer carries the run count (the progress box shows it); Import / Save / Export / Reload / Delete moved into a "Config" menu. The web pool's warm-up text (`tools/web/pyodide_client.js`) is shorter for the same reason.
  5. Builder: Undo / Redo buttons in the toolbar (greyed out when there is nothing to undo or redo). The Save button reads "Save *" while the rotation has unsaved changes. Picking another run config or rotation, importing a file, or closing the page asks first when there are unsaved changes; Cancel keeps the rotation and puts the dropdown back.
- **Checked** in the browser (web build in a scratch folder, plus the local Debugger and Damage Calculator servers): header element positions identical over 240 samples from idle through a batch run to the result; the Config menu closes on an item click, an outside click and Escape; Builder Undo / Redo states, "Save *" after an edit and gone after undo, Cancel and OK on the confirm; no overlapping elements in 14 step headers; Debugger Details stays at the top when scrolled 1500 px; both themes on the Debugger and Damage Calculator, and the Builder tab following a theme change; `?from=javascript:` hides the Debugger link.
- **Not done**: `dist/` was not rebuilt, so the web release does not have these changes yet.
- **Engine**: unchanged.
- **Tests**: new `tests/test_ui_consistency.py` (18 tests: Details column stretch, step-row wrap, theme key / env labels / badge on every page, steady Simulator header, unsaved-work guard and Undo / Redo buttons).
- **Docs**: `ARCHITECTURE.md` (Builder and Debugger rows).

## 2026-12-08 - A self-aimed cast that touches only the caster no longer enters combat or breaks stealth (`src/swtorsim/abilities.py`)
- **What** (user decision on the Annihilation pilot finding): `Ability.is_aggressive` for abilities aimed at the caster or a friend now also needs a branch run by the cast itself (entry effects and the effects they call, cast-time triggers only) that attacks or aims past the caster (`_reaches_past_caster_at_cast`, `_CAST_TIME_TRIGGERS`). `attackable` abilities and the `ground` / `any` / no-rule fallback are unchanged.
- **Why [log]:** Player 13 (Annihilation) casts Deadly Saber at -12.26 s, keeps Force Camouflage until -8.36 s and casts Channel Hatred (`is_not_in_combat`) at -7.66 s; EnterCombat is at 0.0. Deadly Saber is `target_rule: self`, tagged `tag.abl.utility.aggressive_action`; its cast only adds stacks to the caster, its bleed runs from an `on_damage_dealt` branch. The sim put the player in combat, so the replay refused Channel Hatred and the swap back to the fight tactical (Rupture's bleed 3 hits vs 157).
- **Affected:** 52 live / 55 PTS abilities become non-aggressive (heals, dispels, guards, friendly leaps, self buffs, Supercharged Gas / Cell, Deadly Saber, Overload Saber); self-centred AoEs that hit or CC enemies at cast stay aggressive (Sweeping Slash, Intimidating Roar, Threatening Scream).
- **Result:** Player 13 replay (20 seeds) 9.51M vs 10.00M in the log; Rupture's bleed 160.8 hits vs 157; skipped casts down from 99 to 45 (all in some seeds only). The weapon-attack crit gap seen on Player 14 does not repeat here (Vicious Slash 39.4% log, 41.0% sim): likely noise or inputs. Both parses sit about 5% under the log with a rough build and no adrenal.
- **DPS compare** (same seeds): Darkness 18789.08, Dirty Fighting 52340.92, Fury 632.34, Hatred 54392.78, Immortal 18875.76, Lethality 51139.12, Pyrotech 48916.96, all +0.00; live fallback copies Arsenal 43461.96, Carnage 42164.43, Marksmanship 45915.91, unchanged; Annihilation skipped (its run config names a missing rotation file).
- **Tests**: `tests/test_target_rule.py` (+3: Deadly Saber not aggressive, Intimidating Roar / Sweeping Slash still aggressive, a Deadly Saber cast leaves the player out of combat).
- **Docs**: `docs/engine_mechanics.md` (entering combat / aggressive cast).
- **Generated**: `src/swtorsim/debug/generated/abilities_traced.py` rebuilt with `tools/gen_debug_engine.py`.

## 2026-12-09 - Discipline files keep the Energizing Speed passives the Sorcerer / Sage base packages grant (`src/extractor/disciplines.py`)
- **Bug**: `_EXCLUDED_ABILITY_PREFIXES` dropped every `abl.itm.*` package entry. The only such entries in any discipline package (live and PTS) are `abl.itm.setbonus.sow.inq_con.sorc_sage.dmg_burst_02` and `..._4piece` (Energizing Speed) in `apc.sith_inquisitor.sorcerer.base` and `apc.jedi_consular.sage.base`, granted at level 1. So all 6 Sorcerer / Sage discipline files missed them: Force Speed granting 2 Volt Rush / Telekinetic Blitz charges, Energized / Energized Healing capped at 3 stacks instead of being removed at 3, and +10% Volt Rush / Telekinetic Blitz damage and healing.
- **Evidence**: user check in live 2026-12-09, no set bonus worn: Force Speed restored 2 Volt Rush charges.
- **Fix**: `abl.itm.` removed from the exclusion list; proficiency markers (no effects) and `abl.legacy.*` (Heroic Moment) stay excluded. The other 19 excluded entries were checked: none has an effect the sim models.
- **Data**: not regenerated. Re-extract live and PTS to update `data/extractor/*/disciplines/sorcerer|sage/*.json`. No shipped run config uses a Sorcerer or Sage, so the DPS baseline does not move.
- **Engine**: unchanged (baseline entries load like implant FQNs).
- **Tests**: `tests/test_extractor_discipline_packages.py` (new, 2 tests).
- **Docs**: `src/extractor/README.md` (`active_abilities` bullet).

## 2026-12-09 - A charge grant with `reset_current_recharge` restarts the running recharge (`src/swtorsim/abilities.py`)
- **Bug**: `handle_restore_charge` ignored `bools.reset_current_recharge`. The only action with it is Energizing Speed's Force Speed grant (2 Volt Rush / Telekinetic Blitz charges, `abl.itm.setbonus.sow.inq_con.sorc_sage.dmg_burst_02`), so the third charge came back on the original schedule.
- **Evidence**: user check in live 2026-12-09: 0 Volt Rush charges, Force Speed ~5 s into the recharge gives 2 charges, and the third comes back one full recharge after Force Speed.
- **Fix**: after a positive grant with the flag, an ability still below max calls `schedule_recharge` (new length snapshotted now; the old `ChargeRestoreEvent` is no longer `active_charge_event`, so it is ignored). A grant that fills the ability clears the recharge as before. Negative amounts ignore the flag (no data or log for that case).
- **DPS**: no shipped config loads the action (it reaches Sorcerer / Sage only after the discipline re-extract, TODO).
- **Tests**: `tests/test_reset_current_recharge.py` (new, 2 tests). `src/swtorsim/debug/generated/abilities_traced.py` regenerated (hash only).
- **Docs**: `docs/engine_mechanics.md` (Charges rule, action table); `TODO.md` (log-check line removed).

## 2026-12-09 - Web bundle leaves out local-only engine files (`tools/bundle_pyodide_assets.py`)
- **What**: `build_asset_bundle` asks git (`git_ignored_files`, `git check-ignore --stdin -z`) which files under `src/swtorsim` are ignored and leaves them out of `dist/swtorsim_assets.zip`, printing each one. Before, every file in the folder was bundled, including untracked local work. Only `src/swtorsim` is filtered: `data/extractor/` is git-ignored as a whole but must be bundled. Without git the bundle is built unfiltered with a `[WARN]`.
- **Tests**: `tests/test_ui_consistency.py` now covers the five published pages only.
- **Docs**: `ARCHITECTURE.md` (`bundle_pyodide_assets.py` row).

## 2026-12-09 - Frame timing for channels (run config `enable_frame_timing`, off by default)
- **What**: the game's server works in 0.1 s frames. With the switch on, channel tick k lands at `start + ceil(k x interval / 0.1) x 0.1` and the channel's end at `start + ceil(length / 0.1) x 0.1`, counted from the channel's own start (`events.py :: frame_ceil, channel_frame_time`; `abilities.py :: Ability._start_channel`; `ChannelEffectTick.resolve`). Length, tick interval and tick count are unchanged (frozen formulas untouched); only placement moves. A `DotTick` or `EffectExpire` due at the same time as another event now resolves first (`engine.py :: Simulation._queue_order`, `runs_first_at_same_time`). Proc rate limits stay on exact time.
- **Evidence** [log]: 63 live parses, 2,020 channel ticks, 88% within 0.02 s of the rule; a 0.93 s tick logs 1.0 / 0.9 / 0.9 s gaps (nearest-frame rounding would give 0.9 / 1.0 / 0.9). Rate limits on exact time: Arsenal Blazing Bolts 0.9 s gaps 138 Burning procs / 37 blocked, 1.0 s gaps 54 / 0. Same-time order: Hatred Crushed keeps its last tick on an Eradicate re-press (5.98 ticks per cast); Raze procs at least 8.40 s apart. Replaying the 3 Arsenal logs, casts with the logged Blazing Bolts -> Burning pattern go from 33 to 70 of 109.
- **Also**: the clip gate's wake time (`rotation.py :: _clip_timing`) uses the frame the needed tick lands on; the Cast Timeline shows a channel until its frame end. The switch is on the simulator page (Server Frame Timing), in saved run configs, and reaches worker processes (`settings.py :: snapshot_engine_settings`, `web_gui.py`, `diminishing_returns/runner.py`).
- **DPS**: switch off, every baseline config unchanged (`tools/dps_baseline.py --compare`, all +0.00%). Switch on, 15 fixed seeds per config, paired: Dirty Fighting +1.15% +/- 0.34 (Wounding Shots no longer ends 11 ms before its cooldown is ready, which cost a 0.1 s re-poll 18 times per fight); Darkness -0.66% +/- 0.55; Arsenal (live copy, 16.5% Alacrity) +0.73% +/- 0.55, mostly from no longer losing the last tick's Burning proc to the 4-decimal channel length; Arsenal with the logged players' Alacrity -1.82% +/- 0.41 (Arsenal player A / Arsenal player C) and -2.26% +/- 0.49 (Arsenal player B); Marksmanship (live copy) +0.36% +/- 0.24; Fury, Hatred, Immortal, Lethality, Pyrotech, Annihilation, Carnage 0.
- **Tests**: `tests/test_frame_timing.py` (new, 13 tests). `src/swtorsim/debug/generated/abilities_traced.py` regenerated.
- **Docs**: `docs/engine_mechanics.md` (sections 2, 6.6, 7.5, 11.2 step 8, 17); `ARCHITECTURE.md` (engine, events, settings rows); `TODO.md` (server-frame item rewritten as next steps).

## 2026-12-09 - Ability Sheet: ID columns (`tools/ability_sheet.py`)
- **What** (user request: IDs next to the names for the other project): new CSV columns `discipline_fqn` (`dis.<class>.<discipline>`); `fqn` (the ability, or for a buff / debuff / proc the ability that holds its effect); `effect_number` (buffs / debuffs / procs) and `branch` (the trigger's branch, procs). Next to each slot: `tactical_fqn`, `implant_1_fqn`, `implant_2_fqn`, and `tree_<level>_choice` (option number 1-3; `skill_tree[level][choice]` in the discipline file lists its FQNs). Still one value per cell. The JSON sheet has `discipline_fqn` too (both modes).
- **Rows**: rows that matched on name and values but come from different effects were merged before. They now stay apart, each with its own ID: PTS 6569 -> 7606 rows, live 6698 -> 7780. No two rows share an ID key (spec, type, fqn, effect_number, branch, slot IDs). No blank `fqn` / `discipline_fqn`.
- **Checked**: on the old columns, the new CSVs match the previous ones except 6 rows per data set: Sorcerer Energized / Sage Empowered max stacks 3 -> 4 (with Telekinetic Blitz / its mirror), from the re-extracted Sorcerer / Sage discipline files that now keep Energizing Speed (2026-12-09 extractor entry), not from this change. No warnings.
- **Tests**: `test_slot_columns` updated, `test_row_ids` added. Full suite: 1040/1040 passed.
- **Docs**: `ARCHITECTURE.md` (tool row), module docstring.

## 2026-12-09 - Frame timing: channel end exact, tick on a cancel's frame lands
- **What** (user decision after the log replays): with `enable_frame_timing` on, a channel's end is back at its exact time; ticks stay on frames. A last tick whose frame falls after the end lands at the end and runs before the channel closes (`ChannelEndEvent`), so no tick is lost at any Alacrity. A clip / cancel / interrupt at the same time as a due tick (within 0.0001 s) now lets that tick land first (`abilities.py :: finish_channel`, switch on only) [log]: the logs show the last tick, the cancel and the next press on the same millisecond. Later ticks are still dropped. The Cast Timeline's frame-end busy time is removed (`cast_timeline.py`).
- **Why**: replays of 13 logged fights with the end on a frame put presses after channels later than the logs (presses > 0.1 s late, off -> on: Arsenal player B 7 -> 79, Arsenal player C 1 -> 29, Dirty Fighting player B 8 -> 39, the Virulence player 118 -> 154). With the exact end they match the switch-off case exactly. Ticks within 0.02 s of the log, off -> on: Arsenal 8-26% -> 50-79%, Darkness 24% -> 75-83%, Saboteur 23% -> 61%, Madness / Balance 2-4% -> 54-64%, Virulence / Dirty Fighting 27-38% -> 87-100% (the Kinetic Combat player fits neither: config Alacrity off).
- **DPS**: switch off, every baseline config unchanged (`tools/dps_baseline.py --compare`, +0.00%; Arsenal, Carnage, Marksmanship skipped on PTS, missing tactical; covered by the live copies below). Switch on, 15 fixed seeds, paired: Dirty Fighting -0.14% +/- 0.20 (was +1.15% with the frame end); Darkness 0 (was -0.66%); Arsenal live copy -0.20% +/- 0.46 (was +0.73%); Arsenal at the logged players' Alacrity -0.89% +/- 0.49 / -0.91% +/- 0.42 (was -1.82% / -2.26%); Marksmanship live copy -0.01%; others 0.
- **Tests**: `tests/test_frame_timing.py` 13 -> 17 (end exact, every tick lands at 7 Alacrity values, cancel on a tick's frame, cancel before it, cancel at the end). Full suite 1044/1044. `abilities_traced.py` regenerated.
- **Docs**: `docs/engine_mechanics.md` (6.6, 17); `ARCHITECTURE.md` (events row); `TODO.md` (validation results, channel-end item).

## 2026-12-09 - `ability_charges` rotation rule
- **Feature** **[choice]**: new rotation rule `ability_charges` (`{"name": ..., "value": N, "comparison": "gte"}`, default `gte`) true when the named ability holds charges matching the comparison. An ability without charges, or one the caster lacks, holds 0 (same reading as the extracted `has_ability_stack_charge`). Reason: the user asked for a charge-count condition shaped like `ability_cooldown`.
- **Files**: `src/swtorsim/requirements.py` (`check_ability_charges`, registry), `src/swtorsim/rotation_builder.py` (`CONDITION_METADATA`), `tools/rotation_rule_form.js`, `tools/rotation_builder_ui.html`, `tools/share_image.js`, `docs/user_guide.md`, `docs/engine_mechanics.md`. `dist/` not rebuilt.
- **Tests**: `tests/test_rule_comparisons.py :: AbilityChargesTests` (5 tests). Baseline had 1 pre-existing failure, `test_ability_sheet.AbilitySheetGearVariantsTest.test_slot_columns`. No damage math touched, so no DPS compare.

## 2026-12-09 - Frame timing evidence report (`docs/frame_timing_evidence.md`)
- **What** (user request): one file with every argument for and against frame timing, each backed by the logged parses: logger rounding, model comparison per parse, mid-channel gap splits, the Kinetic Combat 0.9 / 1.8 / 2.6 pattern, Burning procs by logged gap (counts, not timestamps), tick 1 never blocked, replays off vs on, misses, Series of Shots, stat mismatches, the channel-end choice, DPS. Players are named by spec and letter only. Corrects two earlier analysis claims: Series of Shots fits (the entry hit had been counted as tick 1), and the first-tick Burning pattern is predicted by the rule. Linked from `docs/engine_mechanics.md` 6.6. Also removed player names from today's CHANGELOG / TODO entries.

## 2026-12-09 - Ability Sheet: `combat_log_id` and its variants file (`tools/ability_sheet.py`)
- **What** (user request: the numeric IDs, for matching the sheet against parses; tool only, not the sim): new CSV / JSON field `combat_log_id`, the number the combat log prints for the row. It is read from the extracted files (`data/extractor/<env>/extracted`); the parsed files and the extractor are unchanged.
  - Ability: the string ID of its default name (`locTextRetrieverMap`, key `15685385242400905286`).
  - Buff / debuff: its `effInitializer_SetName` string ID (`effParam_StringId`), else `effNameStringId`; an effect without a name of its own shows its ability's name and takes the ability's ID.
  - Proc: that of the effect it is named after (new `shown_effect_number` in the JSON proc record).
  - Blank only for the 2 "Unknown Ability" rows (engine-made, no extracted file).
- **Variants** (user choice: default + variants file): an ability with conditional names (`ablNameConditionalIds`: per discipline, in an operation, with a talent) can log under any of their IDs. Which one a log shows does not follow the conditions: Hatred logs Recklessness under the Darkness name's ID, Darkness under the Hatred one or the default, Sorcerers under Assassin ones, and Juggernauts log Enrage under the default. So the default name's ID is `combat_log_id`, and `--csv` also writes `<name>_combat_log_id_variants.csv` (`combat_log_id, name, variant_combat_log_id, condition`; join on `combat_log_id`): 124 rows on PTS, 103 on live. JSON: `combat_log_id_variants` on each record.
- **Checked against 40 live combat logs** (each player's discipline from its DisciplineChanged line, matched to that discipline's rows by name):

  | Rule | Ability activations | Applied effects |
  |---|---|---|
  | ID picked by condition | 97.0% | 97.1% |
  | Default name's ID | 98.0% | 98.0% |
  | Default + variants | 99.6% (4,120 of 1,099,336 miss) | 99.4% (16,261 of 2,690,778 miss) |

  Left: names shared by several blueprints (e.g. Darkness Spike / Overcharge Saber / Severing Slash log IDs of another blueprint with the same name), same-name debuffs from other sources (Slowed (Force)), and class buffs and effects not in the sheet.
- **Tests**: `AbilitySheetCombatLogIdTest` (4 tests: Creeping Terror and Mastery Surge IDs as logged, an effect's own name ID, Recklessness's 3 discipline names as variants, sheet rows and variants file); `test_slot_columns` updated for the new column.
- **Docs**: `ARCHITECTURE.md` (tool row), module docstring.

## 2026-12-09 - Frame timing evidence: follow-up on the points against
- **What** (user request): `docs/frame_timing_evidence.md` 4.1, 4.5, 4.7 and 6 updated. Last-tick position in channels that ran out on their own: on its frame in 171 of 186; after the latest possible exact end in 28 of 42 where that can be told (Marksmanship / Sharpshooter), never before. Replays with each player's Alacrity matched to the log: ticks within 0.02 s off 3.8% / exact end 55.4% / frame end 77.0%. The late presses that argued against a frame end come from the replay not doing the early pull of the last tick; with a 0.15 s pull (scratch patch) presses > 0.1 s late are 159 (exact end) vs 168 (frame end), 105 vs 113 at 0.3 s. Late starts follow a press made just before (median 0.23 s vs 1.40 s). Leftover misses skew late (client logging delay). No engine change: the channel end stays exact until the user decides.

## 2026-12-09 - Frame timing: channel end back on its frame
- **What** (user decision after the follow-up evidence): with `enable_frame_timing` on, a channel ends at `start + ceil(length / 0.1) x 0.1` again (`abilities.py :: Ability._start_channel`); the Cast Timeline shows a channel until that frame (`cast_timeline.py`). Ticks, the same-moment tick on a cancel and same-time order are unchanged. Switch off: unchanged.
- **Why** [log]: `docs/frame_timing_evidence.md` 4.5: the last tick of channels that run out on their own lands on its frame after the latest possible exact end (28 of 42 where that can be told, never before); replays with matched Alacrity fit ticks 77% vs 55%; the late presses that argued for an exact end came from the replay not doing the early pull.
- **DPS**: switch off, every baseline config unchanged (`tools/dps_baseline.py --compare`, +0.00%). Switch on, 15 fixed seeds, paired (same as the first frame-end run): Dirty Fighting +1.15% +/- 0.34; Darkness -0.66% +/- 0.55; Arsenal live copy +0.73% +/- 0.55; Arsenal at the logged players' stats -1.82% / -2.26%; Marksmanship live copy +0.36%; others 0.
- **Tests**: `tests/test_frame_timing.py` 17 -> 18 (ticks and end on frames; cancel on the end frame lands the last tick; cancel at the exact length, before the frame, drops it). Full suite 1054/1054. `abilities_traced.py` regenerated.
- **Docs**: `docs/engine_mechanics.md` (6.6, 17); `ARCHITECTURE.md` (events row); `TODO.md` (early-pull item replaces the channel-end item); `docs/frame_timing_evidence.md` (1, 4.5, 5, 6).

## 2026-12-09 - Frame timing evidence: DPS changes explained, early pull measured
- **What** (user request, "keep looking"): no engine change. `docs/frame_timing_evidence.md` 4.5 c, 4.7, 5, 5.1, 6, 7 updated; `TODO.md` early-pull item updated (the cancelled-channels item merged into it), new item for the rotation stall retry.
- **Dirty Fighting +1.15% was a sim artifact**: `PlayerReady` retries a stalled rotation a flat 0.1 s later instead of when the blocking cooldown ends. With a scratch patch that wakes at the cooldown's ready time, the frames-on change is -2.18% +/- 0.51 (Marksmanship +0.36% -> -0.27%; Darkness, Arsenal, Hatred about unchanged). The loss is Hemorrhaging Blast (-65 hits per fight in rotations, none in replays with logged press times): rotations wait for each channel's frame end, which players skip with the early pull.
- **Darkness -0.66% +/- 0.55**: within noise; the priority rotation's Conspirator's Cloak cycle (10 s rate limit) spreads when GCDs shift, Cloak procs 34.7 -> 27.4 per fight, Maul 33.9 -> 25.5, the freed GCDs go to other abilities.
- **Early pull measured** [log]: a pulled last tick lands one frame before its due frame in 151 of 185 casts, on it in 27, two frames early in 7; lost in 3. The Madness players pull one frame early like the others, so the Madness press lateness left in the replays has another cause (not found).
- **Stall retry checked against the logs** (user request): the Dirty Fighting stalls exist only with the switch off (exact 2.5888 s channel leaves the GCD chain 0.0112 s short of the 7.8 s Wounding Shots cooldown; the retry then costs 0.089 s per cycle); with frames on no config stalls on a cooldown. Logs: GCD-held presses land a median 0.004 s after the GCD (10,749 presses); cooldown-held presses are rare (26 in 63 parses), 24 within 0.05 s. `docs/frame_timing_evidence.md` 5.1 and the `TODO.md` item corrected. No engine change.

## 2026-12-09 - Frame timing on by default
- **What** (user decision): `enable_frame_timing` now defaults to on: `settings.py` (`ENABLE_FRAME_TIMING`, worker snapshots without the key), `run_config.py` (field and loader default), `web_gui.py` (payload / saved-settings defaults), `tools/simulator_ui.html` (checkbox checked, config without the key loads as on). `dist/` not rebuilt (user's release). A run config can still set it to false. The rotation stall retry stays unchanged, kept as a low-priority `TODO.md` note (with frames on no config stalls on a cooldown).
- **Why** [log]: the case is in `docs/frame_timing_case.md` (new); full evidence in `docs/frame_timing_evidence.md`.
- **DPS** (`tools/dps_baseline.py --compare`, each config's own seed): Darkness +1.66%, Dirty Fighting +1.92%, Fury / Hatred / Immortal / Lethality / Pyrotech +0.00%. Configs that fail on PTS, run from live copies, off vs on: Arsenal -2.79%, Carnage +0.00%, Marksmanship +0.23%; Annihilation skipped (rotation file missing). Single seeds; the 15-seed means are in the case file, section 4. Fury's run config deadlocks at 12.3 s on Furious Strike with frames on or off (pre-existing, not investigated).
- **Tests**: `tests/test_frame_timing.py` (on by default, a run config turns it off, worker snapshot default); `tests/test_channel_effect_ticks.py` pinned to frames off (it covers the exact-time rules); `tests/test_rotation_timeline_window.py` expects a channel's busy time to end on its frame. Full suite 1054/1054.
- **Docs**: `docs/engine_mechanics.md` (2, 6.6, run config table: default on; early pull is one frame), `docs/user_guide.md` (run config table row), `docs/frame_timing_evidence.md` (status, section 1), `docs/frame_timing_case.md` (new), `TODO.md` ("Default on or off" item done; Marksmanship replay note kept; stall retry note marked low priority).

## 2026-12-09 - Early pull described as the ability queue
- **What** (user request; docs only, no engine change): the "early pull" is now described as the game's ability queue, not player timing: a press waiting in the queue usually ends the channel one frame before its last tick is due and that tick fires at once. Evidence added (`docs/frame_timing_evidence.md` 4.7): channels that kept all their ticks, by how they ended; in Arsenal, Madness and Virulence the pull is common and otherwise the next press comes within 0.05 s of the last tick in 92 of 119 casts; Darkness / Kinetic Combat never pull (0 of 130) and press later. Open: what decides an early vs an on-time end, and whether some channels do not allow it.
- **Docs**: `docs/frame_timing_evidence.md` (1, 3.5, 4.5 c, 4.7, 5.1, 6, 7, new 8: in-game test plan), `docs/frame_timing_case.md` (4, 5, 6), `docs/engine_mechanics.md` (6.6), `TODO.md` (the item now asks for the in-game test before modelling).

## 2026-12-09 - In-game frame timing test analysed
- **What** (user's test log; docs only): `docs/frame_timing_evidence.md` 8.1 (results), 4.7, `docs/frame_timing_case.md` 5, `docs/engine_mechanics.md` 6.6, `TODO.md`. Depredating Volts left to run out: last tick on the 2.9 s end frame in 10 of 10 (exact end 2.80 s: 0 of 10). A press does not wait for the channel: after the GCD it cuts the channel at once and later ticks are lost; a press near the end fires the last tick one frame early, Depredating Volts included (the Darkness parses' players just pressed late). The queue holds a press only until the GCD ends. Open: how close to the tick a press must be. Unexplained: early ticks a frame late in about half the casts. Affliction: one refresh restarts the tick count.

## 2026-12-09 - Early end of channels (frame timing) [log]

- **Rule:** with `enable_frame_timing` (on by default), a press from one frame before the frame of a channel's last counted tick ends the channel and fires that tick at once (`events.py :: EARLY_END_FRAMES = 1, channel_pull_time`; `abilities.py :: finish_channel(..., pull_last_tick=True)`, passed by `Ability.cast` when a cast clips a channel and by the replay tool's logged cancels; interrupts and `ability_cancel` do not pull). Evidence: 151 of 185 logged pulls are one frame early; the user's in-game test pulled Depredating Volts one frame early (`docs/frame_timing_evidence.md` 4.7, 8.1, 8.2). No new switch: part of frame timing, as the user chose.
- **Rotations:** from that moment any on-GCD step may clip the channel without a `clip` policy (`rotation.py :: early_end_open`), and `Rotation.next_clip_wake` wakes exactly then. Off-GCD abilities do not pull [choice]. An optional step treats the player as ready then (`early_end_reached`): it skips when its rules fail or its ability could not be cast anyway, instead of holding the rotation until the channel's end [choice]; it still waits when its off-GCD ability could be cast after the channel.
- **Replay tool:** `tools/parsely_replay.py` lets a logged press clip at the early-end moment, and a logged cancel is a press (`pull_last_tick=True`).
- **Tests:** `tests/test_frame_timing.py :: EarlyEndTests` (pull time; press at the pull time fires the tick; earlier press loses it; a non-press cancel does not pull; switch off unchanged; a rotation presses at 2.7 s; an optional step that cannot cast moves on; one that can still waits). Full suite: 1062 tests OK. Debug engine regenerated (`abilities_traced.py`).
- **DPS** (`tools/dps_baseline.py`, own seeds): Darkness -1.45%, Dirty Fighting +5.59%, the rest 0.00%; live copies Arsenal -3.50% (was -2.79% vs frames off), Carnage 0, Marksmanship +0.11% (was +0.23%). Early end alone over 15 seeds: Darkness +1.99% +/- 0.62, Dirty Fighting +1.57% +/- 0.45, Arsenal live -0.87% +/- 0.74, Marksmanship live -0.22% +/- 0.20, the rest 0 (evidence 8.2).
- **Docs:** `docs/engine_mechanics.md` 6.6 (early end bullets, "not covered" trimmed), `docs/frame_timing_case.md` (rules table, DPS, limits), `docs/frame_timing_evidence.md` (claim 6, new 8.2), `ARCHITECTURE.md`, `docs/architecture.md`. TODO: early-end item replaced by the frame-count confirmation, the replay late-start note and the Arsenal note.

## 2026-12-09 - Arsenal DPS loss with the early end explained (docs only)

- Pulling Blazing Bolts' last tick puts it 0.7 s after tick 2, inside Burning's rate limit: Burning procs on it in 25 of 112 casts instead of 108 of 117 (-243 DPS); the 0.1 s gained goes to Rapid Shots (+143). The three Arsenal parses show the same block (pulled 0.7 s after a Burning: 0 of 14; run out 0.9 s: 13 of 13). Tracer / Heatseeker crit shifts (about two standard errors) not explained. Evidence 8.2, case doc section 4, TODO (Arsenal item: whether a step may opt out of the pull). No code change.

## 2026-12-09 - Early end checked against the Parsely replays (docs only)

- Replays, early end off -> on (frames on, 3 seeds): channels the log shows pulled match the log in tick count and every tick time 7.1% -> 67.9% (196 casts), ticks within 0.02 s 58.2% -> 80.7%; channel-ability hit error 47 -> 35, Burning 15 -> 6. Run-out channels: some worse (replay starts them late). Evidence 8.2. No code change.

## 2026-12-09 - Replay: early end only where the log shows it; Parsely comparison rechecked

- **Replay tool** (`tools/parsely_replay.py`): a replayed press ends a channel early only when the export has a cancel row of that channel at the press (`TimedAbilityStep.ends_channel`, set by `build_replay` from replayed and tail cancels within 0.05 s before / 0.01 s after). Before, a press logged with the last tick of a channel that ran out ended it early whenever the sim had started that channel late. Engine unchanged.
- **Comparison rechecked** (evidence 8.2): "off" now removes the early end entirely; misses / dodges count as ticks on both sides. Four replay configs corrected (outside the repo, the originals in %TEMP% too): Madness A / B / C wear Gathering Storm + Unmatched Haste, not Gathering Storm + Dynamic Force; Arsenal A picks Supercharged Celerity (row 43, option 2). Result over 13 Parsely exports, early end off -> on: channels ended by a press 14 -> 137 of 200 casts right, 361 -> 496 of 593 ticks; channels that ran out 160 -> 161 of 246, 556 -> 558 of 735. Hand-checked against raw rows.
- **Tests:** `tests/test_timed_replay_steps.py` (a press with `ends_channel` ends Seethe at its early-end moment; one without waits for the end; `build_replay` marks only presses with a cancel row). Full suite: 1065 tests OK.
- **Docs:** evidence 8.2 rewritten, `docs/parsely_replay_workflow.md` (early end in replays), TODO (replay late-start item narrowed).

## 2026-12-09 - Frame evidence 8.1 corrected to level 80

- **Docs only, engine unchanged.** `docs/frame_timing_evidence.md` 8.1 used the Darkness run config's level 85 (Alacrity 7.06% for rating 2154); the test characters are level 80 (7.445%, sim's own formula). At level 80 the engine rule predicts a 2.8 s last tick for Depredating Volts, logged ~2.9 s in 10 of 10: the earlier "10 of 10 on the frame" result was wrong. A start-offset model (channel clock starts 0-0.1 s after the activation) fits 13 of 15 casts vs 1 of 15 for the engine rule; the Depredating Volts pull in test 1 (b) is no longer evidence of a one-frame early end. TODO: frame-phase item added.

- **Delayed-clock model checked against the parses** (evidence 8.1): rejected as a general rule. Each parse shows one tick pattern per channel (e.g. Speed Shot 25 of 25, Cascading Debris 23 of 24, where a varying delay allows at most 50%), as the engine rule predicts. The test's casts all started from idle; no parse cast did. Engine unchanged; TODO item reworded to an in-game idle vs chained test.

## 2026-12-10 - Frame evidence 8.3: how a press starts

- **Docs only, engine unchanged.** `docs/frame_timing_evidence.md` 8.3: a press that waited (GCD, channel end) starts on its 0.1 s step; one that did not starts when it reaches the server, part-way through a step, and everything it times lands up to one step later. Checked on the user's test (held 10 of 10 on the engine's ticks, from idle 0 of 13, the 13 spread as a random start predicts), the 63 parses and 45 raid logs. The early end is the same rule: the pulling press starts between the tick's due time and the step, so in every saved config the next GCD gains no step (Arsenal live copy 3%); the engine's early end overstates its DPS gain (TODO). Whole-step timers end one step later (10 s buffs 10.1 s). TODO: idle-start item replaced; early-end frame-count item answered (a pull moves the tick one step; 7 of 185 parse casts two steps, unexplained) and removed.
- Off-pattern channel casts in the parses accounted for (evidence 8.3): later ones (9 of 9 in Darkness, Engineering, Virulence) fit a press that did not wait; earlier ones had a channel-speed buff up (53 of 59 in Madness, Marksmanship, Arsenal, against 3 of 86 on the usual pattern). Docs only.

## 2026-12-10 - Ability Sheet: `--stat-buffs` table (`tools/ability_sheet.py`)
- **What** (user request, for another project: every class/spec's combat passives and abilities, with stacks, that change character-sheet accuracy, alacrity, crit chance, crit multiplier, shield, absorb, defense or max health; not changes aimed at specific abilities): `--stat-buffs --spec <class/discipline> | --all-specs --csv <path>` writes one row per stat change.
  - Sources: the discipline's baseline abilities and passives, every skill tree choice, the class's tacticals and implants, and the three relics.
  - Reading: from the data, through the engine's parsers (`AbilityBlueprint`, `effects._modifier_from_action`); nothing is run. Only untargeted stat changes (no `targets`) are kept.
  - Stats: `STAT_BUFF_STATS`, 38 stats in the 8 categories (rating and per-attack-type forms; alacrity = rating 255 + cast 256 / channel 257 / cooldown-GCD 274 percentages; max health = 8 and Endurance 5). Names and IDs as `src/extractor/mod_stats.py` lists them.
  - Columns: category, stat, stat_id, value and is_percent as the data stores them, scales_with_stacks / max_stacks / value_at_max_stacks (`stack_charge.scales_with_stack_charge`, as `ActiveEffect.from_effect` reads it), effect, effect_number, combat_log_id, kind (passive / buff / debuff / other), hidden, duration, triggers, has_condition, source, source_fqn, loaded_as, slot / slot_choice / slot_name (`tree_<level>` + option number, `tactical`, `implant`, `relic`).
- **Checked**: 48/48 disciplines on PTS (2730 rows) and live (2888 rows), no blank `combat_log_id` or `loaded_as`. Spot checks on live: Polarity Shift +0.2 on 256 / 257 / 274, Berserk +0.3, Ataru Form +0.03, Assassin's Training +3% Endurance, Advanced Targeting +0.1 ranged / tech surge, Ward of the Continuum +0.01 defense x 10 stacks, Critical Surge +4220 crit rating.
- **Tests**: `AbilitySheetStatBuffsTest` (4 tests).
- **Docs**: `ARCHITECTURE.md` (tool row), module docstring.

## 2026-12-10 - Ability Sheet: `--stat-buffs` as three linked tables (`tools/ability_sheet.py`)
- **What** (user request: too many repeated abilities; a format that handles that): `--stat-buffs --csv <name>.csv` now writes three tables instead of one flat file (`STAT_BUFF_TABLES`, `stat_buff_tables`):
  - `<name>_availability.csv`: which discipline loads which ability, and through what (`loaded_as`, `slot`, `slot_choice`, `slot_name`).
  - `<name>_effects.csv`: each effect once (key `source_fqn` + `effect_number`), with name, `combat_log_id`, kind, passive, hidden, duration, max stacks.
  - `<name>_stat_changes.csv`: each stat change once (joins to effects on `source_fqn` + `effect_number`, to availability on `source_fqn`).
  - A relic, tactical or class buff shared by many disciplines is now one effect row and one row per stat change; only its availability rows repeat. New `branch` column so two identical stat changes in different branches stay apart.
- **Checked**: PTS 808 / 242 / 714 rows (from 2736 flat rows), live 836 / 237 / 698 (from 2894). Effect and stat-change keys are unique, and joining the three tables gives back exactly the flat rows on both data sets.
- **Tests**: `test_linked_tables_rebuild_the_rows`.
- **Docs**: module docstring.

## 2026-12-10 - Early end: next GCD from the channel's normal end; press checked after the last tick

- **Early end GCD** [log] (`abilities.py :: Ability.apply_cooldown_locks`, new `early_end_clock_start`; `finish_channel` records `caster.pulled_channel_end`; `events.py :: channel_normal_end`, split out of `channel_pull_time`; `schedule_recharge` / `consume_charge` take a start time): after an early end, the GCD, cooldown and recharge of what the press starts count from the frame the channel would have ended on. Before, the next GCD always ended a frame sooner than after a channel that ran out; the game does that only when (frame - due time) + (GCD frame - exact GCD) is more than 0.1 s, at no saved config's Alacrity (`docs/frame_timing_evidence.md` 8.3; Parsely replays 75 of 112). Always counting from that frame is a [choice]: the exact GCD is not kept.
- **Press checked after the last tick** [choice] (`Ability.cast`, channels on frames): the tick a press pulls (or a tick due at the same moment) can spend resource the press needed; the press is checked again after it and refused if it can no longer be cast, and the rotation decides again at once. Fixes casts going ahead unpaid (`resource.spend`'s False was ignored): Darkness cast Wither without its 20 Force 4 times per 300 s fight (seed 42).
- **Frame timing off** reproduces the last commit (4adf8f3) exactly: 10 seeds x 10 configs (saved configs and the live copies), all 0.00%.
- **Tests**: `tests/test_frame_timing.py` (`EarlyEndTests`): `test_after_an_early_end_the_gcd_and_cooldown_count_from_the_channels_end`, `test_a_press_before_the_pull_time_counts_from_the_press`, `test_after_an_early_end_a_charge_recharge_counts_from_the_channels_end`, `test_a_press_that_cannot_pay_after_the_pulled_tick_is_refused`, `test_a_press_on_a_ticks_frame_is_checked_after_that_tick`, `test_a_rotation_decides_again_after_a_refused_press`. Debug engine copy regenerated (`tools/gen_debug_engine.py`).
- **DPS** (10 seeds against the engine before this change): Darkness -2.21% +/- 0.64, Dirty Fighting -0.67% +/- 0.26, Arsenal live copy +0.17% +/- 1.16, Marksmanship live copy +0.24% +/- 0.16, the rest 0. `tools/dps_baseline.py` (each config's own seed): Darkness +0.50%, Dirty Fighting -1.50%, the rest 0. The early end alone is now worth Darkness +0.12%, Dirty Fighting +1.03%, Arsenal live copy -0.90%, Marksmanship live copy -0.15%. Against the last commit (frames on, the default): Darkness -0.87% +/- 0.55, Dirty Fighting +2.09% +/- 0.65, Arsenal live copy -0.64% +/- 0.71, Marksmanship live copy +0.35% +/- 0.20, the other six 0.00%.
- **Docs**: `docs/engine_mechanics.md` (early end), `docs/frame_timing_evidence.md` 8.3 (replay check), `docs/frame_timing_case.md`, `ARCHITECTURE.md`, `TODO.md` (free-cast item removed; early-end item now the frame a pull can gain).

## 2026-12-10 - Frame timing changes explained; DPS split by cause; replays on the engine

- **New doc** `docs/frame_timing_changes.md`: every engine change since commit 4adf8f3 (frame timing), in plain words and code, with its evidence for and against, in-game tests for the user's level-80 characters (Lightning Sorcerer at 10.55% Alacrity: Force Lightning's exact end 2.714 s against its frame 2.8 s), the DPS split by cause and the Parsely replays. Linked from `docs/frame_timing_case.md` and `docs/engine_mechanics.md`.
- **DPS against the last commit, 20 seeds** (replaces the 10-seed numbers above): Dirty Fighting +1.79% +/- 0.38 (frames +1.20%, early end +0.59%), Darkness -0.60% +/- 0.33 (Maul -2.9 casts: Conspirator's Cloak procs line up less often), Arsenal live copy -0.64% +/- 0.52 (frames +1.04%, early end -1.65%: Burning blocked on the early tick), Marksmanship live copy +0.16% +/- 0.15. The same-time order changes nothing (turned off: identical, Dirty Fighting and Arsenal).
- **Dirty Fighting's frames cost explained** (evidence 5.1 corrected): about 50 bleed hits per fight land exactly on Hemorrhaging Blast's 10 s debuff end and get no echo; the last commit missed them too (its 0.1 s stall retry pushed them past the end). With the debuff at 10.1 s (as often logged) +1.3% (scratch). `TODO.md` updated (whole-step timers item).
- **Parsely replays on the engine** (13 exports, 3 seeds): ticks within 0.02 s 180 -> 1,044 of about 1,330 (last commit -> now); casts with every tick right 4 of 447 -> 293 of 446; hits off the log 883 -> 828; Arsenal Burning hits 317 / 303 / 316 -> 302 / 288 / 305 (log 303 / 288 / 306). After an early end, the player's next press where the engine puts it: 75 of 112 (the rule before today: 37). Late presses 701 -> 858 (a replay follows the log, so a frame the player gained carries on). Same numbers as the scratch prototype (evidence 8.3).
- **TODO**: new item for an off-GCD press near a channel's end (in-game test C); Arsenal early-end cost updated; in-game test B noted on the early-end item. No engine change.

## 2026-12-10 - Series of Shots is not a projectile (evidence corrected); in-game test E
- **What** (user request): `docs/frame_timing_evidence.md` 2 and 4.2 called Series of Shots a projectile; the game data has no `invoke_projectile` in `abl.agent.series_of_shots` (hits come straight from the channel, no delay field). The 0.04-0.08 s lateness of its logged hits, entry hit included, is now marked unexplained. New in-game test `docs/frame_timing_changes.md` 4.6 (Test E): Series of Shots at 2 m and 30 m, Overload Shot (a projectile in the data, `travel_speed` 7.0) at 2 m and 10 m as the control. No engine change.
- **Same day, follow-up** (user request): raw data check of appearance calls before damage in the same branch. Series of Shots is the only logged channel with a calling-effect-dependent appearance before its hits and the only one logged late; its mirror Speed Shot has none and is on time. Added to evidence 4.2 as a lead. Instants show no such split (most are delayed either way). No engine change.
- **Settled** (user's test, 13:27:18): Series of Shots' late lines are logging only. The Electrified Railgun proc each hit sets off is logged on the frame (+0.002 / 0.995 / 1.890 / 2.793 s), the Series of Shots line about 0.056 s later; Engineering parses: 263 hits, Railgun median 0.056 s earlier, 88% of Railgun lines within 0.02 s of a 0.1 s mark against 11% of Series of Shots lines. Evidence 4.2 and Test E updated. No engine change.
- **Channel-end test** (user's log combat_2026-12-10_13_40_47): Arsenal at 10.5%, 10 Blazing Bolts / Sweeping Blasters casts left to run out; last tick 2.775-2.809 s after the entry hit against 2.715 exact and 2.8 frame, 10 of 10. Evidence 4.5 (a2). No engine change.
- **Pulled ticks fire before their exact time** (user request, parses + user's log): 34 of 186 pinned parse pulls fire 0.02-0.11 s before the earliest possible exact due time (Arsenal 17/56, Sharpshooter 11/12), none after; the user's Arsenal pull at 2.615 s is 0.100 s before its 2.715 s due time. Corrects evidence 8.3 ("only once due") and the case doc; the 8.3 rule for when a pull gains a step needs re-checking. No engine change.
- **Early end window** (user's log combat_2026-12-10_13_40_47, 31 Arsenal casts at 13:52-13:54): pulled ticks fire on a step, 2.68-2.71 s (13) or 2.59-2.63 s (7), kept in all 20; a press at 2.49 s loses it; 7 ran out at 2.8 s. Two steps early works; the engine pulls from one step only. Evidence 8.3 and the changes doc updated. No engine change.
- **What an early end gains** (same log): next press after a run-out channel at 4.2 s; after a one-step early end at 4.1 s in 7 of 12 (else the GCD runs 1.5 s and gives the step back); after a two-step early end at 4.1 s in 3 of 3. Evidence 8.3. No engine change.
- **Early-end gain, second batch** (11 casts): two steps early 6 of 6 at 4.1 s, one step early 8 of 14 gained; candidate rule in evidence 8.3 (pulling press's GCD counts from the later of its arrival and the tick's exact due time). No engine change.
- **Early-end gain, third batch at 8.08%** (13 casts): early ends 4.2 s (as predicted, same as a waited run-out); run-outs 4.3 s in 7 of 8 because the next press came after the end and started mid-step (1 of 8 at 4.2 s, about 12% predicted). All batches fit the evidence 8.3 rule with the GCD including the 3% bonus. No engine change.
- **Early-end gain, parse check**: the evidence 8.3 rule fits 13 of 13 strict parse cases; the engine's clock fits 7 and is a step late in the other 6. No engine change.
- **Cast bar after an early end** (user's Virulence test, 3 casts): a Lethal Shot cast bar that ends Cull runs one step longer (1.5 s vs 1.4 s queued), even when the last tick is lost. Evidence 8.3. No engine change.
- **Cast bar after an early end, second batch** (13 Cull casts): 1.5 s in 8 of 10, 1.4 s in 2; a cast bar started by ending a channel behaves like a press that did not wait. A press can also wait for a channel's natural end (2 casts). Evidence 8.3. No engine change.
- **Cast bars at 8.02%**: cast bars from the press that ends Cull fit a start one step after the press (8 of 10); the one instant early end contradicts the planned early-end rule. Evidence 8.3. No engine change.
- **Instant early ends at 8.02%** (Takedown, 2 casts): both fit the planned early-end rule; the earlier Snap Shot case stays the one exception. Cast bars after an early end: 11 of 13 fit a start one step after the press. Evidence 8.3. No engine change.

## 2026-12-10 - Early end: an instant's GCD counts from the last tick's exact due time

- `abilities.py :: Ability.apply_cooldown_locks`: after an early end, an instant's GCD counts from the later of the press and the pulled last tick's exact due time and ends on the first frame of the channel's grid at or after that time + the unrounded GCD; before, from the channel's normal end frame + the rounded GCD. Cast bars, cooldowns and recharge unchanged (normal end). New `early_end_gcd_start`; `finish_channel` records the exact due time (`events.py :: channel_exact_end`); `caster.pulled_channel_end` is now (press, normal end, exact due).
- `entities.py :: Player.calculate_gcd(unrounded=True)` returns the value before the round-up (formula unchanged; user approved 2026-12-10).
- Evidence: the user's Arsenal casts (8.08%, 10.5%), Takedown early ends at 8.02%, 13 of 13 strict parse cases (evidence 8.3).
- Tests: `tests/test_frame_timing.py :: EarlyEndTests.test_an_early_end_gains_a_frame_when_the_two_gaps_reach_one_frame`, `test_unrounded_gcd_is_the_same_formula_before_the_round_up`; existing early-end tests unchanged in result. Regenerated `src/swtorsim/debug/generated/`.
- DPS: saved PTS configs 0.00% (Darkness, Dirty Fighting, Fury, Hatred, Immortal, Lethality, Pyrotech); live copies, 10 seeds: Arsenal -0.34% +/- 0.45 (noise), Carnage and Marksmanship 0.00%.
- **Cast bars ending a channel, scored** (15 casts at 8.02%): 12 end one step later than a start at the press allows, 3 at press + 1.4; fits a bar starting inside the step after the press. Evidence 8.3. No engine change.
- **Cast bars ending a channel, Arsenal** (raw log `combat_2026-12-10_16_43_48_285279.txt`, 22 Tracer Missiles): with the tick kept the bar ends on the same step from a one- or two-step early press (8 of 9), so its clock runs from the tick's due time; with the tick lost it is 1.2 / 1.3 s about evenly. Rule: the later of the due time and a moment inside the step after the press (Lethal Shot 14 of 15). Also fixed a sentence in evidence 8.3 split by an earlier insert. Engine unchanged.
- **Cast bars ending a channel, Arsenal at 12.32%**: rescored; a cast bar that cuts a channel short starts at a random moment inside the step after the press (press + 1.2 s expected 43%, seen 7 of 19; Lethal Shot expected 11%, seen 2 of 13); queued or waiting cast bars start on the step (Tracer Missile 3 of 3 at the natural end). The tick's due time does not decide it (4 of 5 two-step casts contradict). Replaces the 'later of due time' reading in the line above. Engine unchanged.
- **Cast bars ending a channel, evidence review**: corrected evidence 8.3. All 22 Tracer Missile casts cut the channel (cancel lines), none at a natural end (was: 3); + 1.2 s in 10 of 22 (43% expected). Whether the tick's due time also holds the cast back is not settled: activation-line due times are off by 0.02 s or more, and the 45:36 / 47:29 pair fits both readings (was: shown not to matter).
- **Queued cast bars start on the step, Arsenal** (raw log `combat_2026-12-10_17_19_48_768335.txt`): 5 of 5 queued Tracer Missiles ran 1.2 s at 12.32%; the due-time test has 1 usable cast so far (inconclusive). Evidence 8.3.

## 2026-12-10 - Cast bars end on their frame
- With frame timing on, a cast bar ends on the first 0.1 s frame at or after its exact cast time, counted from its start (`events.py :: cast_finish_time`, used by `abilities.py :: Ability.cast` and `cast_timeline.py`). Cast time, GCD and the clip gate's progress are unchanged.
- Evidence [log]: queued Lethal Shot 1.4 s in 20 of 21 (8.02%), queued Tracer Missile 1.2 s in 5 of 5 (12.32%; raw log `combat_2026-12-10_17_19_48_768335.txt`). Evidence 8.3; changes doc 3.11.
- Tests: `tests/test_frame_timing.py :: CastFrameTests` (4 new); full suite 1082 OK.
- DPS: saved configs 0.00% except Dirty Fighting +0.003%; live copies, 10 seeds: Arsenal -0.29% +/- 0.61 (noise), Marksmanship -0.17% +/- 0.17 (1 seed of 10 changed), Carnage 0.00%.
- Docs: engine_mechanics 6.5 / 6.6 / run-config table, ARCHITECTURE (events.py), frame_timing_changes 3.11, TODO (cast bars that cut a channel short still open).
- TODO: removed 'Cast bars and presses: check whether cast completions land on frames' (they do; done above).

## 2026-12-10 - Frame-timing docs brought up to date

Docs only; the engine is unchanged.
- `docs/frame_timing_case.md`: a plain example of what frames mean; the rule table now has the instant's GCD after an
  early end and cast bars on frames; a seventh line of evidence (the in-game tests); DPS of the last two changes; the
  open items rewritten (the "cast bars not checked" item was stale).
- `docs/frame_timing_changes.md`: summary table has 3.11 and the current 3.7 rule; the Arsenal and Virulence test
  characters in 4.1; test B now says what the engine does today (4.1 s every time at the Lightning Sorcerer's
  Alacrity); new test F for cast bars; DPS of the last two changes in section 5; section 6 replays rerun with the
  current engine (3 seeds: ticks right on ended-early channels 488 of 593, casts with every tick right 294 of 445,
  late presses 804, hits off 820, Burning 304 / 288 / 303 against the log's 303 / 288 / 306); section 7 rewritten from
  `TODO.md`; the reader is named "the test" instead of "your test", so the doc can be shared.
- `docs/frame_timing_evidence.md`: claims 7 and 8 (instant's GCD, cast bars) and their verdicts; section 7 moved
  before section 8 so the sections run in order; 4.7's stale cast-bar line replaced.

## 2026-12-10 - "Step" instead of "frame" in the docs and UI

Wording only; the engine is unchanged. The 0.1 s server step is now called a step in the frame-timing docs,
`docs/engine_mechanics.md`, `TODO.md`, `ARCHITECTURE.md`, `docs/user_guide.md`, `docs/architecture.md` and the web
UI's checkbox ("Server Step Timing (0.1 s)"). Code names, the run config key `enable_frame_timing`, the doc file
names and past CHANGELOG entries keep "frame". The UI help text and the user guide row now also name cast bar ends
and the early end. `TODO.md`'s section is now "0.1 s server steps: open items".

## 2026-12-10 - Fake stealth survives, exact condition tags

**Fake stealth.** Breaking stealth removed every effect with "stealth" anywhere in a tag, so Critical Stims
(Concealment) and Critical Feeling (Scrapper), tagged `tag.abl.agent.fake_stealth`, vanished on the first attack:
only one Backstab got the -66% cooldown, the +15% armor penetration never reached a hit, and the buff's 15 s did
nothing after the first cast. Their data has a fixed 15 s duration and no removal rule, and Backstab / Back Blast test
`fake_stealth` apart from real stealth.
- Fix: `entities.py :: _breaks_with_stealth` (new; `_NON_BREAKING_STEALTH_TAGS`) keeps fake-stealth effects;
  `Player.break_stealth` uses it for both the early return and the removal list. Real Stealth breaks as before.
- Check (scratch Concealment config from the PTS Lethality build, 60 s, Experimental Stim then Backstab only): Critical
  Stims now lasts -0.1 to 14.9 s (was -0.1 to 0.0); Backstabs 7 -> 10 (3.3 s apart while the buff is up); the first
  hit's mitigation ratio 0.7787 -> 0.8175 (armor penetration 0.30 -> 0.45); its base damage 33,865 -> 42,510 because
  Backstab now takes its "stealthed" branch (coefficient 2.83 against 2.26) while the buff is up. Without Stim nothing
  changes (6 Backstabs, 383,403 damage).

**Exact condition tags.** The target-state and DoT conditions matched a word inside a tag. They now match the game's
generic debuff tag exactly (user request; stat routing entries only, no formula changed), in `combat_math.py` and
`combat_math_unbucketed.py` (`_entity_has_any_tag`, `_hit_has_any_tag`, `_BLEED_TAGS`, `_STUN_TAGS`, `_BURN_TAGS`,
`_ACCURACY_REDUCED_TAGS`, `_DOT_TAGS`; `_entity_has_tag` removed):

| Stats | Was | Now |
|---|---|---|
| 221 bleeding | "bleed" | `tag.abl.debuff.bleed` |
| 222 / 223 stunned | "stun" or "incapacitate" | `tag.abl.debuff.stun` |
| 250 on fire | "burn" or "fire" | `tag.abl.debuff.burn` |
| 389 accuracy reduced | "accuracy_reduced" | `tag.abl.debuff.accuracy_reduced`, `..._stacks_by_tag` |
| 457 / 466 / 467 DoT (hit tags) | "dot" or "periodic" | `tag.abl.debuff.damage_over_time` |

- Every real bleed / stun / burn / DoT effect in PTS and live carries the generic tag. Effects that matched before
  and do not now: direct hits (Smuggler `bleed_ability`, Sith Warrior `bleed` on Bleeding Offense / Blood Fury, Jedi
  Knight `burn` on Burning Zen / Burning Offense, Plasma Flare), buffs on the player and helper trackers (Firefall,
  Speed to Burn, Concentrated Fire, Curtain of Fire, the `burnmaster_*` effects, Gather Strength_4, Pooled Hatred_4),
  channel ticks (Suppressive Fire, Sweeping Gunfire), heals over time (`periodic_healing`) and Firestorm's 45 s
  `Impaired (Mental)` debuff, which counted as "on fire" before. New DoT matches: 39 ticking damage effects with the
  generic tag but no "dot" / "periodic" word (Corrosive Dart, Orbital Strike, Vital Shot, ...).
- Users in the data (talent `stat_changes`): 221 Bloodbath, Triumph, Blood Tracker, Relentless Assault / Ordnance;
  223 seven defensive utilities; 250 Burning Storm; 389 Torment, Psychokinesis. 222 and the DoT stats have none.
- Traced debug copy regenerated (`tools/gen_debug_engine.py`).

Tests: `tests/test_condition_tags.py` (6; the data test lists every look-alike tag left out on purpose and fails on a
new one), `tests/test_fake_stealth.py` (6; the three Concealment checks fail with the old stealth rule). Three fixtures in
`tests/test_empirical_parity.py` (tests 7, 12/14, 16) now give their debuffs the real generic tag instead of the bare
words "accuracy_reduced" / "bleed" / "burn"; expected values unchanged. Full suite 1094 OK (1082 before).
DPS: saved configs 0.00% (Darkness, Dirty Fighting, Fury, Hatred, Immortal, Lethality, Pyrotech); live copies
(Arsenal, Carnage, Marksmanship) 0.00%. No shipped config is Concealment or Scrapper.
Docs: engine_mechanics 10.3 (exact tags) and 15 (fake stealth); TODO (stealth open items).

## 2026-12-11 - An instant pressed from Stealth sees its stealth

Backstab, Back Blast, Lethal Strike and Point Blank Shot have a weaker damage branch that runs only when the caster
has no `tag.abl.buff.stealth` (and, for Backstab / Back Blast, no `tag.abl.agent.fake_stealth`) and a stronger one
otherwise. `Ability.cast` broke stealth at the press, before the entry effects, so an opener from Stealth always took
the weaker branch. User, in game: a Backstab pressed from Stealth takes the stealth branch.
- Fix: `abilities.py :: Ability.cast` breaks stealth after the entry effects for an aggressive instant or 0 s cast
  (`defer_stealth_break`, in the `finally`, so it always runs). Channels and cast bars still break it at the press.
  A non-periodic hit that lands inside the cast still breaks stealth when it lands, and Backstab / Lethal Strike
  dispel Stealth in their own stealth branch before their hit. No aggressive ability grants stealth to its caster
  (checked in PTS and live), so the later break cannot remove a stealth the cast itself gave.
- Branches that test the caster's stealth (PTS): Backstab and Back Blast (2.83 against 2.26), Lethal Strike and Point
  Blank Shot (1.574 / 1.22 against 1.31 / 1.02), the Lethal Haze tactical.
- Check: scratch Concealment config (PTS Lethality build), Stealth then Backstab only, 60 s: the opener's base damage
  33,865 -> 42,510; the next Backstabs stay on the 2.26 branch; total 383,403 -> 392,611. With Experimental Stim
  first nothing changes (Critical Stims already gave the stealth branch).
- Traced debug copy regenerated.

Tests: `tests/test_stealth_opener.py` (2; the opener test fails on the old order with 2.26). Full suite 1096 OK.
DPS: Lethality +0.07% (51,139.12 -> 51,175.80: its Lethal Strike opener from Stealth, 17,299 -> 20,851, non-crit);
the other 6 saved configs 0.00%; live copies (Arsenal, Carnage, Marksmanship) 0.00%.
Docs: engine_mechanics 6.1 (steps 8 and 10), architecture.md (cast flow), ARCHITECTURE (Ability.cast); TODO (stealth
open items: (a) done).

## 2026-12-11 - Debugger shows armor penetration

- Character sheet: new Armor penetration row (derived.armor_pen_pct, the stat after gear, talents and passives; 	racer.py).
- Hit detail: new Armor penetration section with the total (capped at 100%), the character stat at the moment of the hit (math.armor_pen_stat, debug audit only) and the bonus from effects (onus_armor_pen) with its sources. The old bonus-only block is replaced by it.
- Logging only: one audit field added in 	ools/gen_debug_engine.py; traced copy regenerated. Combat math untouched, damage unchanged.

Tests: full suite 1096 OK (no new test; checked with debug_api.run_trace on Hatred: sheet 0.0, hits carry the stat). The 	ools/debug_sim.py HTML report does not use the traced engine and is unchanged.


## 2026-12-11 — Engine documentation drift cleanup
- Updated `docs/engine_mechanics.md`: documented `IncomingAttack` and its toggles (`incoming_attack_interval`, `incoming_avoid_chance`, `incoming_shield_chance`) in §§1 & 17, corrected `from_actor` behavior (`from_actor: caster` enforced; `actor_1`/`target` unrestricted) in §§12.1 & 18, refreshed the header date, and removed 4 already-fixed bugs from §18.
- Updated `docs/architecture.md`: added `IncomingAttack` to the Event Catalog and noted `Simulation._queue_order` for same-time tie-breaking with `enable_frame_timing`.
- Updated `docs/developer_guide.md`, `docs/combat_math.md`, and `README.md`: removed stale `tools/catalog_game_data.py` instructions, stripped hardcoded `#L...` line links in favor of file/symbol links, standardized on `.\tools\pyclean.exe`, and updated condition evaluator count (`36` -> `37`).

## 2026-12-11 — `in_range` condition extraction and evaluation

- **Extractor (`src/extractor/abilities.py`):** Removed `effCondition_InRange` from `DROPPED_CONDITION_TYPES` so range conditions are preserved in parsed blueprints with `floats: {min, max}` (decameters) and `ints: {range_check_type}`. Updated `tests/test_extractor_condition_logic.py` for Shoulder Cannon's preserved `in_range` OR gate.
- **Engine (`src/swtorsim/requirements.py`):** Added `in_range` evaluation in `evaluate_single_extracted_condition`, comparing `combat_distance` (context -> target -> caster -> global default) against `[min * 10, max * 10]` m (with `1e-5` m float32 tolerance, open upper bound when `max == 0` and `min > 0`, and `0` m for `range_check_type == 3` ground-placed shields/markers).
- **Docs & Tests:** Added `tests/test_in_range_condition.py` (unit, extractor, and Explosive Round distance-tier projectile speed tests), updated `docs/engine_mechanics.md` (sections 3.2, 12.1, 17) and `ARCHITECTURE.md`, and logged the live/PTS re-extract reminder in `TODO.md`.


## 2026-12-11 - Parsely comparison scripted: report flags, auto-config, batch runner (tools only)

- **What** (user request: make the parse comparison scriptable so an agent only reads what is flagged): three new
  standalone tools; the engine is untouched.
  - `tools/parsely_checks.py`: ranked **Flags** at the top of every `replay_report.md` (also in the JSON as
    `checks`): Alacrity from the period of the player's periodic Restore rows (fitted grid; base intervals from the
    sim's player: 1.0 s Energy regen, passive ticking effects such as Terminal Velocity 1.5 s) vs the config's;
    added lateness of on-GCD presses attributed to the press before, with what the late press waited on and the
    logged player buff that best separates late from on-time presses; hits and ApplyEffect counts log vs sim
    (Poisson z; log counted up to the sim's earliest end when its dummy died first); crit % z; a normal-hit ratio
    out of line with the median of all abilities.
  - `tools/parsely_autoconfig.py`: a run config per parse with each input's source (log / estimated / fitted /
    searched / base config / guessed): tactical, implants, relics from the log (missing ones from the saved config
    of the same discipline); weapons and build from a class table [choice]; Alacrity Rating set by bisection through
    the engine's own stat calculation to the Alacrity the Restore rows give; unobserved skill-tree levels searched by
    short plain replays (fewest skipped casts + seconds of added lateness); Critical Rating / Power from
    `tools/estimate_stats.py` when two or more fixed-damage abilities fit, else fitted on forced replays to a median
    crit gap of 0 and a median normal-hit ratio of 1 (medians, so one ability out of line stays visible).
  - `tools/parsely_batch.py`: auto-config + forced replay (20 seeds) + plain replay (3 seeds) for every parse under
    an import root, then one `summary.md`; `--reuse-configs` reruns only the replays.
- **Replay tool** (`tools/parsely_replay.py`, report only): each timed step records `wait_cause` (GCD, `Channel:` /
  `Cast:` name, or the refusal reason) and `on_gcd`; each seed counts new effect applications by name
  (`effect_applies`); `compare` adds `checks`; `restore_bases`.
- **Tests:** `tests/test_parsely_checks.py` (period fit, lateness attribution and buff split, flags, wait cause on the
  Hatred config, Alacrity Rating round trip through the engine, fit edge warning, summary).
- **Docs:** `docs/parsely_replay_workflow.md` ("Scripted run (start here)"), `ARCHITECTURE.md` (Parsely tools row).

## 2026-12-11 - Abilities check their own max range (min range extracted, not checked)

- **What** (user request): an ability's own max range (`ablMaxRange`, already extracted as `max_range` but never read) now blocks the cast when the target is farther, and the extractor also writes `ablMinRange` as `min_range`. The min range is not checked (user decision: the sim has no movement and a player steps back to cast a gap closer). Both are decameters, like `in_range` condition floats (Backstab 0.4 = 4 m, Corrosive Dart 3.0 = 30 m, Force Charge min 1.0 = 10 m).
- **Extractor** (`src/extractor/abilities.py :: _build_ability_payload`): writes `min_range` when `ablMinRange` is present (15 live abilities: gap closers and pulls such as Force Charge, Force Leap, Jet Charge, Storm, Grapple, Harpoon, Force Pull, Translocate / Transpose 0.5, Guard 0.01). Needs a live and PTS re-extract for the parsed files to carry it; the engine reads it into `AbilityBlueprint.min_range` but does not check it.
- **Engine** (`src/swtorsim/abilities.py`): `AbilityBlueprint.min_range`; `Ability.range_limits_m` (base x 10 m plus active STAT_abl_range_min / STAT_abl_range_max (72 / 71) modifiers that apply to the ability, e.g. Lightning Swarm +0.5 = +5 m on Force attacks; percent ones scale the base first [choice]); `Ability.in_cast_range` (max range only, [choice] min range ignored; only for abilities aimed at the enemy; distance = target `combat_distance`, else caster, else default; 1e-5 m float32 tolerance as in `in_range`; ground abilities taken as placed on the target [choice]). `can_cast` refuses out of range; `check_cast_eligibility` reports "Out of range (...)". Generated `debug/generated/abilities_traced.py` regenerated.
- **DPS** (TEST, saved seeds, 7 PTS configs): unchanged on every config (Darkness 18917.79, Dirty Fighting 55484.71, Fury 632.34, Hatred 54392.78, Immortal 18875.76, Lethality 51175.80, Pyrotech 48916.96). Live copies of the PTS-skipped configs (level 80, PTS build): Arsenal 41930.93, Carnage 42164.43, Marksmanship 46020.48, unchanged. Annihilation cannot run (missing rotation file).
- **Why the min range is ignored:** with it checked (scratch, `min_range` patched in from the raw extracted files) Fury 632.34 -> 0, Immortal 18875.76 -> 0, Carnage (live copy) 42164.43 -> 15.27: their rotations open with Force Charge (min 10 m) at `combat_distance` 4 m and stall on it. With it ignored and `min_range` patched in, all 7 PTS configs are unchanged.
- **Tests:** `tests/test_ability_range.py` (extractor payload, blueprint, max range and tolerance, min range ignored, self rule skipped, caster distance fallback, flat stat-71 modifier on a tag, percent stat-72 modifier, eligibility reason). Full suite passes.
- **Docs:** `docs/engine_mechanics.md` 6.1 (new step 7) and fixed assumptions; `ARCHITECTURE.md` cast checks.

## 2026-12-11 — Honor `is_percent` on Resource Regen Rate Modifiers (`140` / `142`)
- **Fixed** `Player.calculate_resource_regen()` in `src/swtorsim/entities.py` to route `STAT_cbt_force_force_regen_rate` (`140`) and `STAT_cbt_tech_energy_regen_rate` (`142`) to `pct_bonus` when `mod.is_percent` is `True` (and `flat_bonus` when `False`), fixing percentage regen talents/effects such as Tainted Blood (`+30%`), One with the Force (`+30%`), Darkswell / Masked Assault (`+25%`), Charged Reaction / Mental Continuum (`+10%`), and Stealth Dark Embrace (`+25%`) that were previously added as flat fractions (`+0.30` instead of `+30%`).
- **Tests:** Added `test_regen_rate_honors_is_percent_for_force_and_tech` and `test_darkness_tainted_blood_applies_30_percent_force_regen` in `tests/test_resource_tick_interval.py`.
- **Docs:** Documented `is_percent` routing for stats `140` / `142` in `docs/engine_mechanics.md` §13.

## 2026-12-11 - Cross-faction mirroring of run configs and rotations (`dedicatedswtorsextractor`)
- **Added** `data/mirrors.json` (synced from `dedicatedswtorsextractor/data/extracted/spec_abilities_strict_cascade_mirrors.json`: 1,018 bidirectional `abl.*`/`tal.*` pairs).
- **Added** `src/swtorsim/mirror.py` (`MirrorIndex`, `DISCIPLINE_MIRROR_PAIRS`, `mirror_choices`, `build_loadout_mirror_maps`, `mirror_rotation_data`, `mirror_run_config_data`) to mirror `RunConfig` and rotation JSONs across all 24 Republic/Empire discipline pairs without touching any engine files: remaps `class`/`spec`/`spec_path` (preserving `environment`), remaps permuted skill-tree `choices` by FQN, and translates `pre_combat`, `sequence`, `weave`, and rule buff/debuff/proc/ability names via `rotation_builder.discover_loadout_catalog`.
- **Added** `tools/mirror_config.py` CLI (`<config>`, `--all`, `--dry-run`, `--sync`).
- **Tests:** `tests/test_mirror.py` (6 tests covering discipline pair files, path helpers, permuted skill-tree choices, Arsenal->Gunnery config/rotation mirroring, rule/FQN translation and warning reporting, and CLI dry-run).

## 2026-12-11 - Rotation builder preview and debugger use their run config's distance

- **Why** (user request: the range check must apply in the rotation builder and debug mode): both run the real `Ability.can_cast`, so the range check applies (the debugger's generated copy only replaces `Branch.execute` / `Effect.execute_triggered_branches`). But the distance it reads came from the global default, which was wrong in two places:
  - **Rotation builder** (`rotation_builder.py :: run_dry_run_preview`): never set `combat_distance`, so a preview ran at 30 m or whatever the last run in the server process left. A melee rotation at 30 m now casts nothing. It now takes `combat_distance` from the run config it already takes the build and weapons from (`find_preview_run_config`), else the `RunConfig` default 30 m (`_preview_combat_distance`), and returns it as `combat_distance`.
  - **Debugger** (`debug/proc_measure.py :: make_sim_builder`): a saved config's fight took the global default set when the config was loaded; the builder is cached (`debug_api.get_builder`), so a later request could change it. `build_sim` now sets the config's distance on player and target for saved configs too (it already did for the simulator setup).
- **DPS:** not affected (the TEST / CLI paths are unchanged).
- **Tests:** `tests/test_builder_preview_build.py` (`test_preview_uses_the_matching_distance`, `test_preview_distance_without_a_run_config_is_the_default`), `tests/test_ability_range.py` (`DebuggerDistanceTests`); both distance tests fail without the fix. Full suite passes.
- **Docs:** `docs/engine_mechanics.md` (fixed position).

## 2026-12-11 - Rotation builder: Distance field for the preview

- **Why** (user request): a preview for a discipline with no run config (Lightning, ...) ran at the 30 m default, so a melee rotation there cast nothing once abilities check their range.
- **Page** (`tools/rotation_builder_ui.html`, Dry-Run Sim tab): a Distance (m) field next to Run 30s Preview, empty by default ("auto"). Kept in `previewDistance` across re-renders, not saved to the rotation. When filled it is sent as `combat_distance`. The result line shows the distance used, with "(default)" when no run config gave one; its tooltip names the source.
- **Server** (`rotation_builder.py`): `_preview_combat_distance(run_config, requested)` returns `(meters, source)`: the field ("field"), else the matched run config ("run_config"), else 30 m ("default"); blank or non-numeric field values are ignored, negative ones clamp to 0. The preview result adds `combat_distance_source`. The browser build passes the same payload (`pyodide_bridge.py` RUN_ROTATION_PREVIEW), no change there; `dist/` not rebuilt.
- **Checked in the Browser pane** (local builder, Darkness preset): field empty -> 4 m from the run config, 23 casts; 30 typed -> 30 m from the field, 0 casts (melee), value kept after the panel re-renders.
- **Tests:** `tests/test_builder_preview_build.py` (`test_distance_field_overrides_the_run_config`, `test_preview_distance_sources`). Full suite passes.
- **Docs:** `docs/engine_mechanics.md` (fixed position).

## 2026-12-11 - Auto-mirror pipeline (Live/PTS tables, overrides, Rotation Builder button, GitHub Actions)
- **Added** `data/mirror_overrides.json` (5 verified level-27 tier-1 skill tree mod pairs) and environment-aware mirror loading (`mirrors_live.json` / `mirrors_pts.json`, fallback `mirrors.json`) + `"_mirrored_from"` source-tracking marker (Option 1A) in `src/swtorsim/mirror.py`.
- **Updated** `tools/mirror_config.py` with `--sync-live`, `--sync-pts`, `--overrides`, `--check-parity` (single-seed TEST DPS comparison), `--strict`, and skipping `_mirrored_from` files during `--all`.
- **Updated** `src/swtorsim/rotation_builder.py` (`mirror_and_save_rotation`, `POST /api/rotation/mirror`) and `tools/rotation_builder_ui.html` (toolbar **Mirror** button / `mirrorRotationToDisk`).
- **Added** `.github/workflows/auto-mirror.yml` (downloads release bundle from `Rasoubar/dedicatedswtorsextractor`, hydrates temporary `data/extractor/`, runs `mirror_config.py --all --check-parity` + `tests.test_mirror`, and opens/updates an auto-mirror PR) and `dedicatedswtorsextractor/publish_bundle.py` (`--if-changed` `Assets/` fingerprinting, Live/PTS extraction, `swtorsim_data_bundle.zip` packaging, GitHub Release upload, and `repository_dispatch`).
- **Tests:** Expanded `tests/test_mirror.py` (8 tests) covering overrides, Live/PTS mirror path resolution, `_mirrored_from` marking, and `rotation_builder.mirror_and_save_rotation`.

## 2026-12-11 — Per-entry `lead_time` for `weave` ("Use on Cooldown") and loop off-GCD steps

- **Root cause:** `Rotation.get_next_lead_time` only inspected `weave[0]`, and during early evaluation (`current_time < next_gcd`) an uncast `weave[0]` returned `False` without advancing, causing `PlayerReady.resolve` to jump straight to `next_gcd`. As a result, `weave[1:]` and any loop off-GCD sequence steps behind `weave` always fired at `0.0s` before `next_gcd` instead of their configured `lead_time`.
- **Fix:**
  - `src/swtorsim/rotation.py`: Track per-step resolved weave indices (`_weave_done`) and active weave/sequence evaluation state (keeping `CastTimelineRecorder` `weave` vs `rotation` phase tagging intact). `get_next_lead_time` now returns the largest lead time across all unresolved off-GCD weave entries and the current sequence step; `next_early_wake` returns the next distinct lead wake strictly between `current_time` and `next_gcd`; `evaluate` during early wakes tries only unresolved weave entries (and an off-GCD sequence step) whose own lead window has opened, leaving uncast weave entries unresolved until a later wake or `next_gcd`.
  - `src/swtorsim/events.py`: `PlayerReady.resolve` now steps to `rotation.next_early_wake` when an early check returns `False` instead of jumping directly to `next_gcd`.
  - `docs/engine_mechanics.md`: Documented multi-wake lead-time scheduling and `[choice]` rule for `weave` early evaluation.
- **Tests:** Added 5 unit tests in `tests/test_rotation_weave.py` (`RotationWeaveLeadTimeTests`).
- **DPS baseline:** 6/7 configs identical (`+0.00%`); `Pyrotech.json` (only baseline config with a multi-entry `weave`) shifted `48916.96 -> 48463.82` (`-0.93%`) because `personal_heavy_ordnance` and `vent_heat` now fire `0.1s` early as configured.

## 2026-12-11 - Web Simulator Mirror Config button & Rotation Builder toolbar fix
- **Updated** `src/swtorsim/web_gui.py` (`mirror_and_save_run_config`, `POST /api/run_config/mirror`) and `tools/simulator_ui.html` (**Mirror Config** in `Config` menu / `mirrorCurrentRunConfig`): mirrors the full RunConfig (permuted skill-tree `choices`, tactical/implants/relics, and linked rotation) into `data/run_config/custom/` and `data/rotations/custom/<mirror_class>/<mirror_spec>/`, then loads the mirrored config in the UI.
- **Updated** `tools/rotation_builder_ui.html` right-panel Save/Mirror bar so `saveFilename` sits on its own full-width row above a 4-column action grid.
- **Updated** `src/swtorsim/mirror.py :: load_mirror_index` so `mirrors*.json` always wins over `data/mirror_overrides.json` (fallback-only).
- **Tests:** Expanded `tests/test_mirror.py` (9 tests, including `test_web_gui_mirror_and_save_run_config_remaps_tree_and_rotation`).

## 2026-12-11 - Mirrored filenames, name prompt, warning acknowledgement, and load confirmation
- **Added** `mirror_filename()` in `src/swtorsim/mirror.py` (translates class/spec names inside config and rotation filenames, e.g. `Annihilation_Rotation_fixed.json` -> `Watchman_Rotation_fixed.json`, `Dirty Fighting.json` -> `Virulence.json`) and wired it into `mirror_rotation_path()` and `mirror_run_config_data()`.
- **Updated** `mirror_and_save_rotation` (`src/swtorsim/rotation_builder.py`), `mirror_and_save_run_config` (`src/swtorsim/web_gui.py`), `tools/rotation_builder_ui.html`, and `tools/simulator_ui.html`:
  - Prompts for the target filename pre-filled with the mirrored name (Cancel aborts).
  - Shows a blocking warning alert whenever any ability, rule, or skill-tree choice fails to map so it must be acknowledged.
  - Asks "Do you want to load the mirrored rotation/config now?" and switches/loads it automatically on confirmation.
- **Tests:** Expanded `tests/test_mirror.py` (10 tests, including `test_mirror_filename_and_suggest_only`).

## 2026-12-11 - Pyodide static web build support for Mirror / Mirror Config
- **Updated** `tools/bundle_pyodide_assets.py` to bundle `data/mirrors.json`, `data/mirrors_live.json`, `data/mirrors_pts.json`, and `data/mirror_overrides.json` (when present) into `dist/swtorsim_assets.zip`.
- **Updated** `src/swtorsim/pyodide_bridge.py` with `MIRROR_ROTATION` and `MIRROR_RUN_CONFIG` actions (returning mirrored file contents for multi-worker persistence).
- **Updated** `tools/web/pyodide_client.js` to intercept `/api/rotation/mirror` and `/api/run_config/mirror`, persist generated files in `localStorage` (`saveCustomFilesToStorage`), and broadcast them to all workers (`pushFileToWorkers`).
- **Verified:** Rebuilt `dist/` via `tools/build_web_release.py` and expanded `tests/test_mirror.py` (11 tests, including `test_pyodide_bridge_mirror_actions`).

## 2026-12-12 - Clip steps skip the weave wait
- **Fixed** `rotation.py :: Rotation.evaluate`: a step with an open clip window (`_clip_step_open`) is now tried before the loop's unresolved weave entries while a channel or cast is running. Before, an optional weave entry waited out the channel and held the rotation, so a clip step placed after it never clipped (isolated: Sweeping Blasters -> Rapid Shots with `clip: {}` cast at 4.2 s with a weave, 2.9 s without).
- **Docs:** `docs/engine_mechanics.md` section 5.3 (Weave entries bullet).
- **Refactored** `Rotation.evaluate`: the three copies of "evaluate the sequence step, then clear the weave and advance" now share `Rotation._evaluate_sequence_step` (no behavior change: all 20 run configs give the same DPS, same seeds).
- **Tests:** `tests/test_rotation_weave.py :: RotationWeaveClipTests` (3 tests). Full suite: 25 pre-existing failures/errors unchanged. DPS compare: all 20 run configs +0.00%.

## 2026-12-12 - Tests updated for the 2026-12-11 run config changes
- **Cause:** commit `979c2f9` ("Updated run configs") renamed `Dirty Fighting.json` -> `Dirty_Fighting.json`, deleted the L80 builds, dropped `"environment": "pts"` from every run config (they now load on live data) and changed tacticals, implants and rotations. 24 tests broke on that; none was an engine regression.
- **Paths:** `test_fake_stealth`, `test_high_bugs_batch2`, `test_low_bugs`, `test_trigger_stack_multiplier` use `Dirty_Fighting.json`; `test_medium_bugs_batch1` uses `L85_13gcd_yellow.json`.
- **Pinned what each test relies on** instead of the saved config's current choice: PTS data (`test_fake_stealth` Concealment, `test_cast_channel_alacrity_bonus`, `test_precast`, `test_timed_replay_steps`, `test_ability_sheet`, `test_simulation_integration` test 07, `test_miss_log`); the generic damage tactical on Hatred (`test_precast`, `test_timed_replay_steps`: the Hatred tactical changes Leeching Strike's cooldown and Thrash timing); Dynamic Force on Hatred (`test_ability_sheet`, its cooldown modifier under test); the Marksmanship damage-sustain tactical (`test_medium_bugs_batch5` trigger cooldown tests).
- **Fixed** `test_debug_hit_sources :: _plain_run`: it now passes `incoming_avoid_chance` / `incoming_shield_chance` like the debugger does (Darkness gained both; the plain side ran without them, so total damage differed).
- **Open:** `test_ui_consistency` fails since `b2c8406` relabelled the PTS button `8.0` on the simulator and rotation builder pages while the debugger keeps `PTS (8.0)` (user decision). On live data the saved Hatred rotation never casts Phantom Stride (live Bloodletting keeps a 15 s buff, so `caster_does_not_have_buff: Bloodletting` never passes) and the saved Carnage rotation stalls after a few hits.

## 2026-12-12 - Raid states kept on the dummy (`target_states`)
- **Added** run config `target_states` (list, default `[]`): `damage_over_time`, `bleed`, `burn`, `accuracy_reduced` (`run_config.py :: TARGET_STATES`; unknown ids are a config error; stun is left out because the dummy is immune to it). Each puts a permanent tag-only effect on the dummy (`config_load.py :: load_target_state_effects`): no stat changes, ticks or damage, applied by a stand-in `RaidAllySource`, so `from_actor: caster` checks (the player's own DoT) do not see it. Use: Rail Shot / High Impact Bolt need a DoT (or stun, knockdown, Heat Signature, ...) on the target from any applier; in a raid someone's DoT is always up, on a dummy a spec without its own (Bodyguard) can never cast it. Only those two conditions in live data check a target DoT from any applier.
- **Guard:** `Entity.apply_effect` never lets a by-tag effect replace a target-state placeholder (`run_config.py :: is_target_state_effect`); otherwise an own effect sharing the tag would take over its permanence. No live or PTS effect has such `relevant_tags` today.
- **Front ends:** CLI, batch, debugger and diminishing returns get it through `load_from_run_config`; web simulator: *Kept on Target by the Raid* checkboxes (from the catalog's `target_states`), saved with the run config, in the batch pool key and on the Share Image; rotation builder preview: the payload's `target_states`, else the matched run config's (`rotation_builder.py :: _preview_target_states`), returned as `target_states`.
- **Check:** a 60 s Bodyguard rotation (Rail Shot, else Rapid Shots; Arsenal stats) casts Rail Shot 0 times without the option and 5 times with `damage_over_time`. Shieldtech, Arsenal, Advanced Prototype and Pyrotech cast it the same number of times either way (their own DoTs / Heat Signature already satisfy it).
- **Docs:** `docs/engine_mechanics.md` section 1 (Raid states bullet), `docs/user_guide.md` field table, `ARCHITECTURE.md`.
- **Tests:** `tests/test_target_states.py` (9 tests). `tests/test_batch_cancel.py` covers the pool key with a config that has no `target_states`. Full suite: the pre-existing `test_ui_consistency` failure unchanged. DPS compare: all 20 run configs +0.00% (option off by default).

## 2026-12-12 - `from_actor: actor_1` is any applier (documented from data)
- **Finding (no code change):** the raw `effParam_FromActor` is a bare number (`cbtActorEnum`, whose value names are not in `gom.js`); the extractor names 2 `caster` and 3 `target` and prints 1 as `actor_1`. In live data, target-side `has_effect` checks use `actor_1` 376 times and `caster` 336 times. `actor_1` is the value on checks for effects the caster can never apply: target `buff.interrupt_immunity` (Quell, Force Kick, Mind Snap, Disabling Shot, Distraction), `buff.taunt_immunity` (Taunt, Neural Dart, Mind Control), `buff.cover_bonuses` (Grapple, Jet Charge, Holotraverse), `buff.class_tr_bh` (companion buff controllers). "Your own" checks use `caster`: target `debuff.taunt` (Light Forces, Kinetic Cascade, Marked Focus, Dark Forces); target `debuff.sleep` is checked both ways (8 `caster`, 22 `actor_1`). So `actor_1` = any applier, which is what `requirements.py :: _condition_source` already does.
- **Effect on `target_states`:** the conditions they unlock all use `actor_1`: Rail Shot / High Impact Bolt (DoT), Prototype Rail, Bloodlust, Round Two, High Friction Bolts (bleed), Superheated Shot, Burning Focus, Scorching Bolts (burn). The damage-if-target stats have no applier field: 221 bleeding (Relentless Ordnance / Relentless Assault +5% flamethrower-tagged, Blood Tracker / Triumph +3%, Bloodbath Sweeping Slash +25%), 250 on fire (Burning Storm Cyclone Slash +25%). `accuracy_reduced` is read by stat 389 (damage if target accuracy reduced, no applier field): Torment (Darkness) +15% to Lacerate and its mirror Psychokinesis (Telekinetics); no condition reads it.
- **Simulator tooltips:** each *Kept on Target by the Raid* checkbox has a `?` showing the state's game tag (e.g. `tag.abl.debuff.bleed`; `run_config.py :: TARGET_STATES` `tag`, sent in the catalog; `tests/test_target_states.py` checks them).
- **Docs:** `docs/engine_mechanics.md` section 12.1 (`has_effect` row) and section 18; `TODO.md` multiplayer item narrowed to `from_actor: target`.

## 2026-12-12 - Channel stop: a channel step ends its own channel after N ticks / seconds / GCDs
- **Added** a per-step `stop` field (fixed, optional, priority-block option, weave entry): `{"after_ticks": N, "after_seconds": S, "after_gcds": G, "rules": {...}}` (`rotation.py :: parse_stop_policy, channel_stop_time, arm_channel_stop`; `events.py :: ChannelStopEvent`). After the step's cast starts a channel, the stop is scheduled for when every set threshold is reached. `after_gcds: 1` = the channel's own GCD (Alacrity included), so the channel ends the moment the next GCD ability is ready. A stop at or after the channel's own end does nothing. With `rules` the stop waits until they pass (checked every 0.1 s).
- **Behavior:** exact and free (user decision): a tick due at the stop lands first, then the channel ends unsuccessfully through `finish_channel` and the next decision runs at once. Ticks already dealt stay; no GCD, cooldown or charge refund. Not a press, so it never pulls the last tick early. Clip stays as it was; whichever ends the channel first wins.
- **Cast timeline:** a stopped channel's row ends at the stop (`ActiveChannel.stopped_at`, `cast_timeline.py :: _close_pending`), not at the next cast.
- **Builder:** "Stop after [n] [ticks | s | GCDs]" (unit defaults to GCDs) on channel steps (and on any step that already has a `stop`), behind a **Channel stops** toggle in the mode bar like Show Leads and Clipping options (user request); with the toggle off, a step with a stop shows a "stop · after 1 GCD" badge that opens the controls when clicked; step-type conversions and Visual Map moves keep the field; `rotation_builder.py :: normalize_stop` keeps it on save; `mirror.py` mirrors its `rules`. Rules and combined thresholds are edited in Raw JSON (a "+n in JSON" badge shows them).
- **Check:** builder dry run, Hatred, Seethe with `after_ticks: 3` then Whirlwind: Seethe row ends at 3.0 s with 3 of 15 ticks, Whirlwind at 3.0 s.
- **Docs:** `docs/engine_mechanics.md` section 5.3 (Stop policy), `ARCHITECTURE.md`.
- **Tests:** `tests/test_channel_stop.py` (15 tests). Full suite: 1188 tests, only the pre-existing `test_ui_consistency` failure (PTS button label). DPS compare: all 20 run configs +0.00% (no saved rotation uses `stop`).

## 2026-12-12 - Header declutter: settings cog, config actions icon, Run button is the progress bar
- **Settings cog (Simulator and Rotation Builder):** the light / dark theme button and the guided tour ("? Replay guided tour") moved from the header into a cog menu (`<details id="settingsMenu">`). The Live (7.9) / 8.0 game-data switch stays visible in the header (user request, the header felt empty without it). The cog stays open while you switch theme, closes when the tour starts, on a click elsewhere and on Escape. Same element ids, so `setEnvironment`, `applyTheme` and the tour's `buttonId` are unchanged. The Simulator tour step on Live / PTS is unchanged.
- **Run config actions:** the Simulator's "Config" dropdown button is now a small "..." icon next to the Preset Config dropdown (same menu: Import, Save, Mirror, Export, Refresh, Delete). Opening one header menu closes the other.
- **Run button = progress bar (Simulator):** the separate progress box and Cancel button next to the title are gone. During a batch the Run button fills from the left (`--run-pct`) and reads "19 / 50 (38%)"; Cancel is an x joined to its right end (batch only) and shows "Cancelling..." on the button. A TEST run shows "Running...". When done (or cancelled, or on error) it is back to "Run Simulation" (no "Run Again" label, user request). `updateSimProgressUI` now drives the button; the button and x sit in a fixed 200 px slot so the header does not re-wrap during a run.
- **Status pill:** shown only while loading (catalog, preset) or after an error; Ready / Complete / Cancelled are hidden (`visibility: hidden`, the 130 px slot keeps its place). A new run clears an earlier error.
- **Check:** both pages in the Browser pane at 1600 px: header on one row, cog menu fits, Annihilation 50-run batch fills the button with the x, finishes back as "Run Simulation", a cancelled batch too; builder cog keeps open on Theme, closes on tour.
- **Tests:** `tests/test_ui_consistency.py` (`SteadySimulatorHeaderTests`: status-pill slot, Run button progress bar, fixed run slot, settings cog on both pages). Full suite: 1190 tests, 2 failures, both not from this change: the PTS (8.0) builder label test (pre-existing) and `test_builder_preview_build.test_no_run_config_for_the_discipline` (expects no Sorcerer Lightning run config, but `data/run_config/Lightning.json`, mirrored from Telekinetics, now exists). dist/ not rebuilt.

## 2026-12-12 - Simulator: Run button moved to the top of the sidebar
- The Run / progress button (with its Cancel x) left the header and is now the first item of the left sidebar, above "1. Execution Mode & Target", full sidebar width and sticky, so it stays in reach while the settings scroll. Same ids (`runSimBtn`, `cancelSimBtn`, `runControl`), so the run, progress and web-client code is unchanged. The guided tour's sidebar steps now use `:nth-child` 2 / 3 / 5 (one more child above them) and the Run step opens to the right.
- **Check:** Browser pane at 1600 px: button above Execution Mode, pinned while scrolling, fills during a 50-run batch, ends back as "Run Simulation"; tour selectors resolve to sections 1, 2 and 4. **Tests:** `tests/test_ui_consistency.py` (`SteadySimulatorHeaderTests`: Run control sticky and first in the sidebar). dist/ not rebuilt.
- **Look:** the idle button is the same dark bar with an orange outline and orange text as the running one (not a solid orange block), so the orange fill grows inside the same shape; normal height.
- **Moved again (user request):** the Run / progress button is now in the header, left of the "Combat Simulator" title (190 x 28 px, no panel or frame): solid orange when idle; during a batch it turns dark with an orange-to-green fill growing inside it and the Cancel x inside its right end. The tour's sidebar steps are back to `:nth-child` 1 / 2 / 4 and the Run step opens below. `tests/test_ui_consistency.py` checks the button sits in the header before the title. Checked in the Browser pane at 1600 px (idle, mid-batch at 48%, finish). dist/ not rebuilt.
- **Run button, again (user request):** now right of the "Combat Simulator" title, a fully rounded pill (26 px) with no outline; while running, a faint translucent track with the orange-to-green fill and white text. Checked in the Browser pane. dist/ not rebuilt.
- **Original progress bar back (user request, replaces the Run-button-as-bar idea):** header order is now title, Run button, progress bar. The Run button is a static orange pill (it only dims while a run is going, so progress is shown once); the bar is the original look (bordered box, 110 px orange-to-green track, count, now a small x to cancel instead of the separate Cancel button) in a fixed 290 px slot, invisible when idle so nothing shifts. A TEST run shows a sliding track with "Running..." and no x. `updateSimProgressUI(completed, total, visible, indeterminate)` drives the bar; `--run-pct` and the button fill are removed. `tests/test_ui_consistency.py` updated. dist/ not rebuilt.
- **Run button colour (user request):** green (`#16a34a`, hover `#15803d`) instead of orange, so it does not sit orange-on-orange next to the progress bar. dist/ not rebuilt.
- **Run button is Stop, back at the top of the sidebar (user request):** the Run button is again the first item of the left sidebar (above Execution Mode, full width, square corners, pinned while it scrolls); the header keeps the original progress bar (now 270 px, no x). During a BATCH run the button turns neutral and reads "Stop" (click = cancel, `cancelSimulation`), then "Stop - ~13 s left"; while cancelling it reads "Stopping...". The bar shows the count, the button the time left, so nothing is shown twice. A TEST run (not stoppable) only dims the button; the bar says "Running...". `runSimulation` returns at once while a run is going, so Ctrl+Enter cannot start a second run. Run colour is a muted green (`#1f6f43`, none of the six options picked yet).
- **Time-left estimate (`estimateTimeLeft`):** the clock starts only when the first run has finished (completed > 0), i.e. after the cores are warm and the batch is really running; warm-up and start-up are never counted. Speed is measured over the last ~6 s of progress samples, nothing is shown until 10% is done and there are 1.5 s of data, and it reads "~N s" or "~N min". The web build's "Warming x/y" button text is left alone until every core is warm. Check on the native server, Annihilation 50 runs (15.9 s total): first run finished at ~10 s, estimates "~2 s", "~3 s", "~4 s", "~1 s" over the last 5 s (rough, as expected with chunky completions); Stop click ended the run in under 300 ms; TEST run dims the button only. The tour's sidebar steps are back to `:nth-child` 2 / 3 / 5 and the Run step opens to the right. `tests/test_ui_consistency.py` updated. The in-browser (Pyodide) build was not run for this change. dist/ not rebuilt.
- **Steadier time left, and the button stays green (user request):** the estimate jumped (2, 3, 4, 1 s) because results arrive in waves and the speed was measured over a sliding window up to "now". `estimateTimeLeft` now measures the speed from the first finished run to the latest wave, re-estimates only when new results land, smooths the predicted finish time (30% steps) and shows it as a countdown (whole seconds under 30 s, steps of 5 s from 30 s, minutes from 90 s). The Stop state no longer changes the button colour (`.is-stop` removed). Check (native, Annihilation, 150 runs, 33 s): 14, 11, 8, 7, 7, 6, 5, 4, 3 s, one bump to 5 s when results resumed after a 6 s stall, then 4, 3, 2, 1 s; button stayed rgb(31, 111, 67). `tests/test_ui_consistency.py` updated. dist/ not rebuilt.
- **Time left starts at 50% and counts stalls (user request):** measured against the real remaining time (native, Annihilation, 150 runs), the version that started at 30% showed "~4 s" when 18 s were left (the first results arrive in a burst that looks fast) and then counted down to "~1 s" through a 6 s stall. `estimateTimeLeft` now shows nothing until half of the runs are done, uses the average speed from the first finished run up to now (so a stall makes the estimate grow instead of counting down to zero) and smooths the finish time (10% per poll). Check, same setup (28 s total): from 53% the label was within 2 s of the real time left at every second (9/11, 9/10, 8/9, 8/8, 7/7, 7/6, 7/5, 5/4, 4/3, 2/2, 1/1 s shown/real). That run had no long stall; a long stall still makes the label rise or hold. `tests/test_ui_consistency.py` updated. dist/ not rebuilt.
- **Simulator sidebar sections start closed with a summary line (user request):** each of the four sections now shows one line of its current values while closed (mode, runs, time, dummy HP, level, seed; class, spec, rotation, relics, weapon damage; the five main stats; toggles on, distance, GCD stall, incoming attacks). Clicking the line or the header opens the fields in place; the arrow shows the state and the open sections are remembered in the browser. The summaries refresh when you type and every 0.5 s, because presets and builds set values from code. The engine line says "N of 5 toggles on" instead of "defaults", since the page does not know the engine defaults. Tour steps still open their section. Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Time left is redone at every multiple of 8 runs (user request):** the guess now appears once more than 52 runs or more than half of the runs are done, whichever comes first, and is recomputed each time the finished count passes another multiple of 8 (the old 10% smoothing is gone). The label counts down between those points. Check (native, Annihilation, 150 runs, 35 s): first shown at 60 runs done, then within about 4 s of the real time left; near the end it ran 1-2 s early after a burst of results. `tests/test_ui_consistency.py` updated. dist/ not rebuilt.
- **Time left stays measured from the first results (checked, no change):** tried counting from the moment the cores are handed the first runs (a `run_elapsed` field in `/api/progress`) instead of from the first finished run. On a native 150-run Annihilation batch the cores started 7.5 s after the click and the first results came 7.4 s later (worker start-up inside the first wave), so the run-start version over-estimated early (mean error 3.0 s, worst 13.9 s) against 1.4 s mean and 2.9 s worst for the first-results version. The field was removed again; no code change remains.
- **Time left holds during a stall (user request):** while no run has finished for more than 1.5 s the label is held instead of counting down, and the next checkpoint guess includes the stall. Check (native, Annihilation, 150 runs, 36 s): average error 1.6 s, worst 4 s, about the same as without it (1.4 s / 2.8 s), because the one long stall (5 s) came at about 48 runs, before the estimate starts, and the later one (at 96 runs) was short. Kept as a safeguard; `tests/test_ui_consistency.py` updated. Chunk size was not changed: smaller chunks would slow the batch. dist/ not rebuilt.
- **Time left back to the 50% version (user request):** removed the multiple-of-8 rule and the stall guard again. `estimateTimeLeft` is as it was before them: nothing until half of the runs are done, average speed since the first finished run, finish time smoothed (10% per poll). Its measured error (native, Annihilation, 150 runs, 28 s): within 2 s of the real time left from 53% on. The multiple-of-8 version measured 1.4 s average / 2.8 s worst on a 36 s run, the stall guard 1.6 s / 4 s; the runs differ, so they are not strictly comparable. `tests/test_ui_consistency.py` updated. dist/ not rebuilt.
- **Ability table share column (user request):** the share bar is scaled to the biggest ability (the top one fills the bar) instead of to the absolute percent, it is a solid orange instead of the orange-to-purple gradient, the percent beside it is the real share in muted text, the column is titled "Share", and number columns use tabular figures. Display only; no damage numbers change. Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Summary card sizes reverted (user request); tour step 5 fixed:** the bigger Mean DPS card and smaller other cards are undone (back to 1.3fr grid, 25 px / 22 px values). The "Loadout, Rotation & Skill Tree" tour step (5) pointed at sidebar child 2, which is the Execution Mode section, and opened that one; it now points at child 3 (Loadout, Gear & Rotation) and opens it. Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Mean DPS card shows the spread of the batch (user request):** a small histogram of the batch's DPS (`histogram_bins`) sits at the right of the card, bars within one standard deviation of the mean solid, the rest faded, with a dashed line at the mean. Batch runs only (TEST runs draw nothing); hidden below 1400 px width; the card is wider (grid 2.1fr, was 1.3fr) to make room. The baseline change (+DPS, +%, significance mark) was already shown on the card's sub line and is unchanged. Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Summary strip no longer too tall (user report):** with the wider Mean DPS card the other cards' titles wrapped to two lines and made every card taller. Card titles are now one line (cut with an ellipsis if needed), the batch badge has a tighter line height, and the Mean DPS card is 1.5fr (was 2.1fr) with a smaller chart (100 x 46 px) that is hidden when the card is narrower than 340 px (container query, replaces the window-width rule). The strip's height is set by the Pinned Baseline card (its Pin Run button), as before; the badge is not the cause. Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **BATCH pill removed from the Mean DPS card (user request):** the orange "BATCH (50)" / "TEST (1x)" pill in the card title looked out of place. The label already says the mode (Mean DPS for a batch, Total DPS for a single run), so the pill is gone and a batch shows "50 runs" in the card's sub line, before the baseline change. Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Run count at the right of the Mean DPS title; DPS number slightly bigger (user request):** the "50 runs" text moved from the sub line to the right end of the card's title row (plain muted text, empty for a single run), and the DPS value is 28 px (was 25). Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Mean DPS chart fills the card's height (user request):** the histogram is stretched to the full height of the card (it was a fixed 46 px strip at the bottom with empty space above it), 110 px wide, drawn with a stretchable viewBox so the dashed mean line stays 1 px. Test: `tests/test_ui_consistency.py` (unchanged). dist/ not rebuilt.
- **Run count in the card's top right corner (user request):** the "50 runs" text sits at the right edge of the Mean DPS card, above the chart, instead of at the end of the title text column; the chart (110 x 46 px) sits under it; a taller chart made the card taller than its neighbours. Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Run count back in the sub line, other summary cards narrower (user request):** the run count is under the Mean DPS value again (not in the corner), the chart fills the card's height, and the four other cards are narrower (grid 1.9fr 0.85fr 0.85fr 0.85fr 1fr) to give the Mean DPS card more room; the DPS value has a tighter line height so the extra "runs" line does not make the strip taller. Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Faint run info above the small summary cards (user request):** the four secondary cards are smaller and quieter (less padding, 17 px values, 10 px text, a smaller Pin Run button), and the Mean DPS card spans both strip rows, which opens a row above the small cards. It holds one faint line: runs, runtime, seed, class and spec (for example "25 runs \u00b7 runtime 9.9 s \u00b7 seed 42 \u00b7 Marauder \u00b7 Annihilation"). The run count and the TEST class/seed text left the Mean DPS card's sub line, which now only shows the baseline change. The tab row still shows "Completed in N ms". Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **"Completed in N ms" and class/spec removed (user request):** the tab row no longer shows the wall time in milliseconds (the faint line above the small cards has the runtime in seconds), and the faint line no longer repeats the class and spec. It now reads "25 runs \u00b7 runtime 14.1 s \u00b7 seed 42". Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Faint line holds only data not shown elsewhere (user request):** it repeated the run count and seed (both in the sidebar summary). It now reads "runtime 14.1 s \u00b7 median 47,600 \u00b7 p10\u2013p90 46,400\u201348,700" for a batch and only the runtime for a single run. Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Faint line is only the run count and the runtime (user request):** median and p10-p90 are removed again. It reads "25 runs \u00b7 runtime 14.1 s" for a batch and "1 run \u00b7 runtime 2.2 s" for a single run. Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Early-ended channels count as completed (user decision 2026-12-13, option 1):** `abilities.py :: finish_channel` now ends a channel as successful when a press inside the early-end window (one step before the last tick) pulled its last tick, so `is_successful = true` end branches run. Before, rotations always early-ended Maddening Torrent / Force Torrent, so Torrent's Deathmark hit (PTS data: Deathmark's apply trigger needs the `force_lightning_madness` tag, carried only by that end hit) and Corruption's Force refund never ran. Evidence: the Player 23 Madness log (Deathmark up 98%, one Death Field cast, every restart one full channel after a Torrent cast). **[choice]**: no log shows an early-ended Torrent. A press before the window, a cancel that is not a press and an interrupt stay unsuccessful. PTS, 300 s, seed 42: Madness Deathmark uptime 77.3% -> 96.2%, DPS 48,193 -> 49,774; Corruption's Force Torrent end refund now runs on early ends (25 of 26 channels were cut before; DPS not compared). The saved DPS baseline configs run live data, where none of these channels exist: all 59 unchanged. Tests: `tests/test_early_end_success.py`. Regenerated `src/swtorsim/debug/generated/abilities_traced.py`. Docs: `docs/engine_mechanics.md` 6.6.
- **Progress bar and status pill always visible (user request):** the header progress bar no longer hides when idle: it shows an empty track with "Idle", fills while a batch runs (count, as before), and stays after the run as a full bar with the final count ("50 / 50 (100%)"), or where it stopped after a cancel or an error; it does not repeat the words the pill already says. The status pill (Ready, Loading..., Complete, Error) is no longer hidden when ready; it says "Simulating..." during a run and "Cancelled" after a stop. Both keep their fixed size. Tests: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Progress bar appears with the first run (user request):** the header progress bar is hidden (still in the layout, so nothing shifts) until the first run starts, then stays visible with the final count. The status pill stays always visible. Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Small green details and the status pill moved back left (user request):** the "Ready / Simulating... / Complete" pill sits right of the title again, with the progress bar after it. New in `tools/simulator_ui.html`: a dot before "Preset Config" (green = run config loaded, amber = loading, red = load error, grey = none); a green dot on the active game-data version; open sidebar sections get a green left edge and a green arrow; the engine toggles tick in green; the baseline change shows a green up-arrow (better) or red down-arrow (worse), also in the comparison table; the field in use gets a thin green line underneath. Tests: `tests/test_ui_consistency.py` (`GreenDetailsTests`, header slot test). dist/ not rebuilt.
- **Config dot and open-section edge removed (user request):** after trying them, the dot before "Preset Config" and the green edge/arrow on open sidebar sections are gone from `tools/simulator_ui.html`. The other green details stay (game-version dot, green toggle ticks, up/down arrows on the baseline change, green focus line). Test: `tests/test_ui_consistency.py` (`GreenDetailsTests`). dist/ not rebuilt.
- **Sidebar section headers: summary pills, "N edited" chip, problem chip, hairline (user request):** in `tools/simulator_ui.html` the closed-section summary is now one small pill per value (the same values as before); a green "N edited" chip on a header counts the section's fields that differ from how they were when the last preset finished loading (hover lists them; nothing shows before a preset has loaded); an amber chip replaces it when the section has something that stops a run (Loadout: no class, no discipline, no rotation, implants must differ, pick 2 implants), and the missing rotation also shows as an amber pill; each header has a thin orange line that fades out along its bottom. Bright-value emphasis and icons were tried in mockups and not built. Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Dot on the active game-data version removed (user request):** the green dot on Live (7.9) / 8.0 is gone from `tools/simulator_ui.html`. Test: `tests/test_ui_consistency.py` (`GreenDetailsTests`). dist/ not rebuilt.
- **More green on the Simulator (user request):** in `tools/simulator_ui.html` the header hairline now fades from orange through green; the Mean DPS histogram bars are green (the DPS number stays orange); the active Batch/Test button, the quick-pick chip that matches its field (25/50/100.., 1M/2.5M..; checked every 500 ms) and the active Live/8.0 button are green; the active result tab has a green underline (its count badge stays orange); a section with edits since the preset loaded gets green-outlined summary pills. Test: `tests/test_ui_consistency.py` (`MoreGreenTests`). dist/ not rebuilt.
- **Green active controls and green edited-section pills reverted (user request):** the active Batch/Test button, the quick-pick chips and the active Live/8.0 button are back to their earlier colours (orange, with amber for 8.0), and the pills of an edited section are no longer outlined in green. The green hairline, histogram and active-tab underline stay. Test: `tests/test_ui_consistency.py` (`MoreGreenTests`). dist/ not rebuilt.
- **Mean DPS histogram bars fade from orange to transparent (user pick, replaces the green bars):** each bar in `renderKpiDpsChart` is filled with an orange-to-transparent gradient; bars within one standard deviation are full strength, the others fainter. Test: `tests/test_ui_consistency.py` (`MoreGreenTests`). dist/ not rebuilt.
- **Progress bar compact again, like the committed look (user request):** the header progress box is no longer stretched to a fixed 270 px with the count pushed to the far right; it is the track plus the count (fixed 100 px wide, right-aligned), so its size never changes while the count does. Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Progress bar fills its box and sits next to the status pill (user request):** the header box is a fixed 240 px; the orange-to-green track now stretches to fill what the count leaves (the count's width is set from the batch size when a run starts, so the track keeps one length), and the empty fixed-width slot between the status pill and the box is gone: the pill itself has a fixed minimum width (104 px, text centred) so the bar sits right next to it and does not move when the status text changes. Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Warning banner no longer wider than the summary strip (user request):** the Rotation Gaps / Deadlock banner (`#stallAlertBanner` in `tools/simulator_ui.html`) now has 16 px side margins like the summary strip above it, so its edges line up with the cards. Test: `tests/test_ui_consistency.py` (`StallBannerWidthTests`). dist/ not rebuilt.
- **Loadout summary shows the relic names (user request):** the closed "2. Loadout, Gear & Rotation" summary in `tools/simulator_ui.html` now has one pill per relic (for example "Mastery Surge", "Power Surge", cut at the "[Proc] (id)" tail of the option text) in place of "2 relics". Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Run config picker with faction tabs (user request, mockup option 6 with A, B, C, E, G):** the long Preset Config drop-down in `tools/simulator_ui.html` is replaced by a button that opens a panel: Custom / Republic / Empire tabs with counts (C), class groups inside a faction tab that can collapse (E), custom configs also listed under their faction with a "custom" tag (G), a ⇄ button on each row that loads the other faction's twin config when a preset exists for it (B), and the panel opens on the tab of the loaded config with that row highlighted (A). The `<select id="presetConfigSelect">` stays in the page, hidden, as the value holder, so loading, saving, deleting and the tour keep working (the tour step now points at the button). Search, role chips and greyed-out configs were not built. Backend: `src/swtorsim/web_gui.py :: _annotate_run_configs` adds `cls`, `disc_key`, `faction` and `twin_key` to every run config in `get_simulator_catalog` (read from the config's `spec_path` and the mirror table in `mirror.py`; empty when unknown). Tests: `tests/test_catalog_run_config_factions.py`, `tests/test_ui_consistency.py` (`RunConfigPickerTests`). dist/ not rebuilt.
- **Run config picker: search box and green touches (user request):** the panel in `tools/simulator_ui.html` now opens with a search field focused. Typing searches every run config (both factions and the custom ones) on name, class and discipline folder, shows the matches in one list with class and Rep/Emp tags, and hides the tabs while a query is typed. Arrow keys move a highlighted row and Enter loads it; Escape closes the panel. Green touches: the active faction tab's underline and count, the loaded config's left edge, the keyboard-highlighted row, and the twin button on hover. Test: `RunConfigPickerTests` in `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Run config picker: tab underline back to orange (user request):** the active Custom / Republic / Empire tab's underline and count are orange again; the loaded-row edge, keyboard row and twin hover stay green.
- **Run config picker moved into the sidebar (user request, mockup option 1):** the picker and its "..." menu (Import, Save, Mirror, Export, Refresh, Delete) left the header and now sit in a row above the Run button at the top of the sidebar, inside the pinned `.run-control` block, so the order reads config, then Run. The "Preset Config:" label is gone and the picker button is full width. The sidebar clips overflow, so the picker panel and the menu list are `position: fixed` and placed under their button by `placeFloating` in `tools/simulator_ui.html` (they close on window resize). The tour step for the picker now shows its callout to the right. Test: `RunConfigPickerTests` in `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Start card in the empty ability panel (user request, empty-state idea 2):** the one-line "Select a preset..." message in `tools/simulator_ui.html` is replaced by a "Nothing has run yet" card with three steps. Step 1 "Pick a config" turns green when a run config is loaded (and says which), step 2 "Check your setup" turns green when the loadout is complete (the same checks as the amber Loadout chip; with a config loaded and a problem it shows e.g. "Loadout: no rotation" in amber), and step 3 "Run it" is only a hint, since the first result renders into the same container and replaces the card. The steps are updated by `syncSidebarSections`. Test: `RunConfigPickerTests` in `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Start card steps are clickable (user request):** in `tools/simulator_ui.html` each step of the empty ability panel is a button (also Enter / Space). "Pick a config" opens the run config list (tabs, search) right under the card; "Check your setup" opens every sidebar section so the setup is visible (a second click closes them; the open state is saved like any section toggle); "Run it" starts the simulation through the Run button, and does nothing while a run is going. If Run is not possible yet (no class, discipline or rotation), "Run it" opens the list when no config is loaded, or the sections when one is. `toggleSection` now shares `saveOpenSections` with the card. Test: `RunConfigPickerTests` in `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Start card steps are wider (user request):** in `tools/simulator_ui.html` the three start-card steps share the full width of the ability panel (each `flex: 1 1 260px`, no width cap), with larger type (16 px heading, 13 px detail), a 28 px step number and more padding; at 1900 px wide each is about 470 px, at 1280 px about 263 px.
- **Start card steps: back to the compact height (user request):** the three steps keep the full-width layout, but their height, type sizes (13 px heading, 11 px detail), step number (20 px) and padding are the original compact ones again, so they are wider only. At 1900 px wide each is about 470 px wide and the same height as before the widening.
- **Start card: boxes appear under the steps (user request, step 1 style 2 and step 2 style 1):** in `tools/simulator_ui.html` clicking "Pick a config" shows the run configs as boxes in the card: Custom / Republic / Empire tabs, one box per class, then the chosen class's disciplines as boxes (loaded one green, custom ones tagged); choosing a box loads that config and closes the panel. Clicking "Check your setup" shows four read-only boxes, one per sidebar section: Execution, Loadout (class, discipline, rotation, tactical, implants, relics, weapon damage; amber when something stops a run), Stats (build, six ratings and the sheet values: GCD, alacrity, crit chance and multiplier, accuracy, bonus damage) and Engine (each toggle On or Off, combat distance, GCD stall, attack interval). A setup box opens its sidebar section to edit it, and the boxes follow the sidebar while open. The old behaviour of step 1 (opening the list under the card) and step 2 (opening all sections) is replaced; the sidebar picker is unchanged. `loadoutProblem()` is now shared by the amber chip and the card. Test: `RunConfigPickerTests` in `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Start card: own area, 2 rows of 4 classes, options stay open, opened section is obvious (user request):** in `tools/simulator_ui.html` (1) the card now sits in its own `#startArea` in place of the tabs: until the first result the tab bar and every tab are hidden (`.main-panel.is-fresh`), and `renderAllResultPanels` removes the card and shows the tabs; (2) the class boxes use four columns (`.sp-classes`), so the eight classes of a faction are two rows of four; (3) choosing a config no longer closes the config boxes (the loaded box turns green, so you can keep switching); (4) clicking a setup box scrolls its sidebar section under the Run button when the sidebar scrolls, makes the section glow green for about 2 seconds, and marks the box with a green border and "open on the left". Test: `RunConfigPickerTests` in `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Start card: step 2 ticks only after you click it (user request):** in `tools/simulator_ui.html` "Check your setup" no longer turns green just because a config is loaded; it turns green once the setup boxes have been opened (`START_CHECKED`) and the loadout is complete. Before the click it keeps saying "Click to show your setup" (a loadout problem still shows in amber). Test: `RunConfigPickerTests` in `tests/test_ui_consistency.py`.
- **Sidebar sections always start closed; "Nothing has run yet" removed (user request):** in `tools/simulator_ui.html` the four sidebar sections are no longer remembered between visits: the stored `swtorsim_open_sections` value is not read or written any more (older versions' value is removed on load), so they start closed and stay closed when a config is chosen. They open only when you open them, when a setup box on the start card opens one, or when the guided tour does. The "Nothing has run yet" line above the start card steps is gone.
- **Guided tour: the last slides work before the first run and name the cog menu (user request):** in `tools/simulator_ui.html` the three result steps (Results Summary, Cast Timeline, Deep Telemetry) get a "Run Demo Sim (TEST) first" button while nothing has run yet, so skipping the demo on "Run Your First Simulation" no longer leaves them pointing at the hidden tab bar and the disabled Cast Timeline button; after the demo the step is drawn again with its highlight and the button is gone. The demo itself is now one shared function (`runTourDemo`) used by that step too. The last slide's replay hint now says "from the cog menu: Replay guided tour" (the old "? Tutorial in the top bar" button no longer exists). `tools/tutorial_showcase.js` gets a small `rerender()` method to draw the current step again. Test: `tests/test_ui_consistency.py`. dist/ not rebuilt.
- **Projectile flight time is always on and no longer an option (user request):** distance-based projectiles now always land after `distance / (speed x 10)` (`ENABLE_PROJECTILE_FLIGHT_TIME` defaults to True in `src/swtorsim/settings.py`; timed projectiles were already always on). The `enable_projectile_flight_time` field is gone from `RunConfig`, the page payload and the saved-config round trip; `load_run_config` and the page's run path force the developer switch on, and an old `enable_projectile_flight_time` key in a saved config (41 of the 44 saved configs had `false`) is ignored, the config files are untouched. The "Projectile Travel Flight Time" checkbox, its tour text, its share-image row and its place in the engine summary count (now 4 toggles) are removed from `tools/simulator_ui.html` and `tools/share_image.js`. `settings.set_projectile_flight_time` stays only as a developer switch (`tools/ability_sheet.py` still pins it off for the static sheet; two test fixtures whose exact times assume instant landing pin it off after loading). Engine change, no formula touched. DPS before/after (`tools/dps_baseline.py`, same seed 42, the 40 configs in `data/run_config/`): 20 unchanged (melee/instant specs, plus Arsenal and Gunnery which already had it on) and 20 changed; the largest moves are Lightning +11.4%, Telekinetics +6.9%, Pyrotech -4.5%, Plasmatech -4.4%, Dirty Fighting +2.2%, Shield Specialist +2.2%, Focus and Rage -1.9%, Virulence -2.0%, Marksmanship +1.7%, Lethality and Ruffian +1.6%, the rest within 1%. `docs/engine_mechanics.md` (section 17 note `[log]`, `invoke_projectile` row), `docs/user_guide.md` and `docs/architecture.md` updated. Tests: `tests/test_projectile_flight_always_on.py` (new). dist/ not rebuilt.
- **Mastery "ingame" toggle moved and on by default (user request):** in `tools/simulator_ui.html` the checkbox that was under the Mastery field ("In-game value (incl. 5%)") now sits on the Mastery label row, right-aligned above the Power column, as a short "ingame" with a ? tooltip, and is checked by default, so Mastery is typed and shown as on the in-game character sheet (the simulator divides by 1.05, as before). The raw Mastery the engine gets is unchanged (a build's value is shown rounded to the nearest 1.05 times its raw value and converts back exactly), so no DPS change. Test: `MasteryIngameToggleTests` in `tests/test_ui_consistency.py`.
- **Start target at % HP (user request):** new run config field `target_start_hp_pct` (default 100 = full HP; more than 0, at most 100, checked by `validate_run_config`). The dummy keeps `dummy_hp` as max HP and starts the fight at that share of it, rounded down (`setup.py :: apply_target_start_hp`, called by `prepare_simulation`; new `target_start_hp_pct` argument, else read from the run config when one is passed, else 100). With 30 every hit is in the sub-30% phase (the `sub_30` bucket, the execute split and HP-share conditions read `hp_ratio`, unchanged); the fight ends at the kill or at `duration`. The value is carried on every run path: TEST, BATCH and the browser build's slices (`web_gui.py` payload, settings dict, pool key, result `target_start_hp_pct`), `tester.py` / `main.py`, `diminishing_returns/runner.py`, `tools/dps_baseline.py`; the debugger, proc measuring, Parsely replay and mirror checks pass the run config. `Dummy.start_hp` records the starting HP; the rotation builder's damage fallback now uses it instead of max HP. Simulator page: a "Start target at [30] % HP" checkbox under Target Dummy HP (off by default; off sends 100, ticked sends the box, 30 by default), saved and loaded with the run config, shown in the Execution summary and the setup card, and as "Target starts at" in the Share Image settings when below 100. No formula touched. DPS before/after (`tools/dps_baseline.py`, seed 42, the 40 configs in `data/run_config/`): all 40 unchanged. Docs: `docs/engine_mechanics.md` section 1 (`[choice]`), `docs/user_guide.md`, `ARCHITECTURE.md`. Tests: `tests/test_target_start_hp.py` (new). Pre-existing failures, not touched: `test_builder_preview_build.PreviewBuildTests.test_no_run_config_for_the_discipline` and `test_ui_consistency.SharedLookTests` (`rotation_builder_ui.html` lacks "PTS (8.0)"). dist/ not rebuilt.
- **Start target at % HP moved to Engine Mechanics (user request):** in `tools/simulator_ui.html` the "Start target at [30] % HP" checkbox now sits in section 4, *Engine Mechanics & Toggles*, under "In Flashpoint / Operation Instance", instead of under Target Dummy HP in Execution. Its summary moved with it: the Engine pills show "target from N% HP" when on, and the setup card's Engine box has a "Target starts at" row (N% HP or Full HP); the Execution summary and the setup card's Target row no longer mention it. Behaviour, run config field and payload unchanged. `docs/user_guide.md` updated. Test: `tests/test_ui_consistency.py` (same pre-existing `rotation_builder_ui.html` "PTS (8.0)" failure). dist/ not rebuilt.
- **Flat spell damage: channel-end marker hits deal 1, not 0 (user request):** Maddening Torrent's effect 7/6 (and its Sage mirror Telekinetic Throw 8/6) is a SpellDamage with `AmountMin = AmountMax = 1`, coefficient 0, fired by `on_channeling_ended` when the channel ends successfully; the extractor dropped the flat amount and the base damage had no term for it, so the sim logged 0-damage Kinetic hits (144 of 722 Maddening Torrent hits in one debug fight of the user's Madness config). `src/extractor/abilities.py :: _decode_action` now writes `amount_min` / `amount_max` on SpellDamage when non-zero (only those two PTS actions; live has none), and `calculate_base_damage` in `combat_math.py` and `combat_math_unbucketed.py` adds them to the min/max before the roll (frozen formula changed on explicit user request); `src/swtorsim/debug/generated/combat_math_traced.py` regenerated. PTS re-extracted 2026-12-13 (`run_extractor.py --pts`): the two marker actions gained `amount_min` / `amount_max` 1.0; the refreshed Jedipedia tag dictionary (`--force-hash-update`) also turned 14 files' numeric tags into names (Corrosive Grenade, Supercharged Vent / Recharge, Force Barrier dispel tags, Shrap Bomb `bleed_cast`, a Juggernaut set-bonus tag). Result in the user's Madness config (`tools/debug_sim.py`, one 379 s fight, seed 42): base damage of the 144 channel-end hits is now 1, but the hit is Kinetic, so armor takes it to 0.71 and x1.1 to 0.78; the 80 non-crits still floor to 0 and only the 64 crits show 1, and those only because the crit roll is not yet disabled (+64 damage in total, DPS 52759.0 -> 52759.2). Still open: `effParam_DisableCritRoll` (true on these hits) is dropped by the extractor, so they can still crit. DPS before/after (`tools/dps_baseline.py`, seed 42, 40 configs, old data vs the full new extract, and old data plus only the two marker files): all unchanged (the saved Madness config reaches only 162.80 DPS and Balance runs on live). `tests/test_condition_tags.py`: `tag.abl.smuggler.bleed_cast` added to the reviewed bleed look-alikes (Shrap Bomb's hidden cast effect, not a bleed). Docs: `docs/engine_mechanics.md` 10.3 (`[data]`). Tests: `tests/test_flat_spell_damage.py` (new). Pre-existing failures, not touched: `test_builder_preview_build.PreviewBuildTests.test_no_run_config_for_the_discipline`, `test_ui_consistency.SharedLookTests` (`rotation_builder_ui.html`).
- **Flat amount bounds the final hit (user decision):** after the re-extract the channel-end marker hits rolled base 1, but armor (Kinetic) and the x1.1 multiplier left 0.78, so non-crits still showed 0. `calculate_hit` in `combat_math.py` and `combat_math_unbucketed.py` now keeps the final hit at least `amount_min` and at most `amount_max` when the action has them (only the two PTS marker actions, Maddening Torrent 7/6 and Telekinetic Throw 8/6); armor, modifiers and the crit roll run as before, and the crit flag is kept (frozen file changed on explicit user request). An earlier version of this change that skipped armor, modifiers and crit for such hits was replaced by this one. `src/swtorsim/debug/generated/combat_math_traced.py` regenerated. Result in the user's Madness config (`tools/debug_sim.py`, one fight, seed 42): all 144 marker hits deal 1 (80 non-crits raised from 0, 64 crits held at 1), the rest of the fight unchanged, 52759.2 -> 52759.4 DPS. DPS before/after (`tools/dps_baseline.py`, seed 42, 40 configs): all unchanged. Docs: `docs/engine_mechanics.md` 10.3 (`[choice]`). Tests: `tests/test_flat_spell_damage.py` (4 new: raised to the min, capped at the max with the crit flag kept, inside the bounds unchanged, hits without an amount untouched). Pre-existing failures, not touched: `test_builder_preview_build.PreviewBuildTests.test_no_run_config_for_the_discipline`, `test_ui_consistency.SharedLookTests` (`rotation_builder_ui.html`).
- **DisableCritRoll honoured (user request):** `src/extractor/abilities.py :: _decode_action` now writes `disable_crit_roll: true` on SpellDamage and WeaponDamage actions whose `effParam_DisableCritRoll` is set (the param stays in `DROPPED_ACTION_PARAMS` for every other output), and `calculate_hit` in `combat_math.py` and `combat_math_unbucketed.py` then keeps the non-crit damage and reports no crit; the crit roll still runs first, so seeded fights use the same random numbers (frozen file changed on explicit user request). Heals have no crit roll in the engine, so their five flagged actions are not written. `src/swtorsim/debug/generated/combat_math_traced.py` regenerated. Live and PTS re-extracted 2026-12-13 (`run_extractor.py --both`): PTS gained the flag on Trishin's Retort 4/2 (both damage actions), Telekinetic Throw 8/6 and Maddening Torrent 7/6, nothing else changed; live gained it on Trishin's Retort, plus the same tag names the refreshed Jedipedia tag dictionary gave PTS before (Corrosive Grenade, Force Barrier dispel tags, Shrap Bomb `bleed_cast`, a Juggernaut set-bonus tag; values unchanged). Result in the user's Madness config (`tools/debug_sim.py`, one fight, seed 42): all 144 marker hits deal 1 and none crit (crits 987 -> 923), damage and DPS unchanged (52759.4). DPS before/after (`tools/dps_baseline.py`, seed 42, 40 configs): all unchanged; no saved config wears Trishin's Retort. Docs: `docs/engine_mechanics.md` 10.3 (`[data]`). Tests: `tests/test_flat_spell_damage.py` (2 new: the extractor writes the flag only when set on both damage actions; a mocked crit is dropped in both modules). Pre-existing failures, not touched: `test_builder_preview_build.PreviewBuildTests.test_no_run_config_for_the_discipline`, `test_ui_consistency.SharedLookTests` (`rotation_builder_ui.html`).
- **Cast Timeline: an early-ended channel is no longer "cut short" (user request):** a press inside the early-end window (one 0.1 s step before the last tick) ends the channel after firing its last tick, and the engine already counts it as complete (`is_successful = true`), but `src/swtorsim/cast_timeline.py :: _close_pending` marked every channel that stopped before its planned end as cut short, drawing a red notch on channels that lost nothing. `abilities.py :: finish_channel` now sets `channel.early_ended = True` (new `ActiveChannel` field, default False) at an early end, and the recorder leaves such rows unclipped and marks them `early_end: true` (they stop up to one 0.1 s step before `busy`). Clips before the window, stop-policy ends and self-cancels stay cut short. Engine behavior and damage unchanged (flag only). Checked on the user's Dirty Fighting rotation (PTS, 120 s dry run): cut short 22 -> 7; the 15 Wounding Shots (3/3 ticks, ended 0.1 s early) are now complete, the 7 left are Speed Shot stopped by the rotation's `after_ticks: 2`; DPS 53154.6 both ways. `src/swtorsim/debug/generated/` regenerated (`abilities_traced.py` for this change; `combat_math_traced.py` was already stale against the uncommitted `combat_math.py` flat-amount / disable-crit edits). Tests: `tests/test_cast_timeline_early_end.py` (5 new: the flag is set in the window and not before; an early-ended row is not clipped; a cut before the window and a stop-policy end stay clipped); `tests/test_rotation_timeline_window.py :: _check_common` now allows an `early_end` row to end up to 0.1 s short of `busy` (it failed on the Marksmanship dry run, where channels early-end).
- **Flat amount out of the base roll, clamp kept (user request):** `calculate_base_damage` in `combat_math.py` and `combat_math_unbucketed.py` is back to its committed code (no `amount_min` / `amount_max` added to the roll); the clamp in `calculate_hit` (final hit at least `amount_min`, at most `amount_max`) and `disable_crit_roll` stay. The marker hits now roll a base of 0 and the clamp raises them to 1. `src/swtorsim/debug/generated/combat_math_traced.py` regenerated. Live and PTS re-extracted (`run_extractor.py --both`): no file changed (the extractor was not touched). Result in the user's Madness config (`tools/debug_sim.py`, one fight, seed 42): all 144 marker hits deal 1, none crit, base 0; total damage and DPS identical to the previous version (52759.4). DPS before/after (`tools/dps_baseline.py`, seed 42, 40 configs): all unchanged. Docs: `docs/engine_mechanics.md` 10.3. Tests: `tests/test_flat_spell_damage.py` (`test_marker_hit_rolls_one` replaced by `test_base_roll_ignores_the_flat_amount`). Failures not from this change: `test_builder_preview_build.PreviewBuildTests.test_no_run_config_for_the_discipline`, `test_ui_consistency.SharedLookTests` (`rotation_builder_ui.html`), and `test_rotation_timeline_window.DryRunActivationTimingTests.test_sniper_has_casts_and_channels_with_ticks` (GCD 1.5 vs 1.6; that test and `cast_timeline.py` were being edited outside this change at the same time).

## 2026-12-15 — Welcome to 8.0 full-page splash in Combat Simulator UI
- Added a dismissible, full-page cloudy-blue wavy **Welcome to 8.0** splash overlay (`#welcome80Banner`) in `tools/simulator_ui.html` (supporting both Light and Dark themes, smooth fade-out transition, and persisted via `localStorage` key `swtorsim_welcome_80_dismissed`).
- Provides **Switch to 8.0** and **Stay in 7.9** options; clicking **Stay in 7.9** shows the Bind on Legacy Easter egg message and switches the simulator to 8.0 (`setEnvironment('pts')`) anyway.
- Added covering tests in `tests/test_welcome_80_banner.py`.
- Added standalone hard-maintenance page `tools/maintenance_ui.html` (cloudy-blue wavy theme with Light/Dark `swtorsim_theme` support, no countdown, Discord updates link) and `--maintenance` / `build_maintenance_release` in `tools/build_web_release.py` to publish it to all HTML entrypoints in `dist/`.
- Added live-only (default) vs. `--pts` web release modes to `tools/build_web_release.py` and `include_pts` filtering to `tools/bundle_pyodide_assets.py`. Normal builds omit `data/extractor/pts/` and `data/mirrors_pts.json`, inject `window.SWTORSIM_HAS_PTS = false`, hide the PTS switcher in `tools/simulator_ui.html`, and route the Welcome 8.0 splash straight to `live`.
- Replaced the Beta pill and `#betaBanner` warning in `tools/simulator_ui.html` and `tools/rotation_builder_ui.html` with an `8.0` patch pill, and added the `8.0` patch pill plus Discord and GitHub header icon links across `tools/simulator_ui.html`, `tools/rotation_builder_ui.html`, and `tools/debugger_ui.html`.
- Switched header patch indicator to a stacked subtitle (`Patch 8.0`) beneath the page title across `simulator_ui.html`, `rotation_builder_ui.html`, and `debugger_ui.html`, and wired a single patch source of truth: `DEFAULT_GAME_PATCH` / `get_game_patch()` / `stamp_game_patch()` in `src/swtorsim/settings.py`, `--patch` + interactive menu option `[6] Set Patch Number` in `run_extractor.py` and `src/extractor/cli.py` (writing `data/extractor/<env>/patch.json`), and `--patch` override in `tools/build_web_release.py`.
- Migrated 25 shipped run configs in `data/run_config/` from `pts` to `live` for 8.0 launch, and flipped the default environment in `tools/simulator_ui.html` and `tools/rotation_builder_ui.html` to `live` (Level 85).
- Added `src/extractor/weapon_damage.py` (wired into `src/extractor/cli.py` and `tools/bundle_pyodide_assets.py`) to extract item-rating-indexed weapon min/max damage into `data/extractor/<env>/weapon_damage.json`.
- Added weapon-aware mirroring (`CLASS_WEAPONS`, `load_weapon_damage_table`, `mirror_weapon_damage`) in `src/swtorsim/mirror.py` so cross-faction mirrors with different weapons (Mercenary↔Commando, Sniper↔Gunslinger, Operative↔Scoundrel, Powertech↔Vanguard) translate `main_hand` and `off_hand` damage at the matching item rating (setting `{"min": 0, "max": 0}` for non-weapon offhands). Added `tests/test_weapon_damage_mirror.py`.

## Multiple Conditions of the Same Type on One Ability (`"all"`)
- **Engine (`src/swtorsim/requirements.py`, `src/swtorsim/setup.py`)**: Added `"all": [rule_dict, ...]` support to `validate_all` and `validate_pre_combat_rules`, allowing a single rotation step, priority row, weave entry, pre-combat `wait_until`, or `pull_conditions` gate to combine multiple conditions of the same type (e.g. two `ability_cooldown` checks for two different abilities, or two `caster_has_buff` checks with AND semantics).
- **UI & Share Image (`tools/rotation_rule_form.js`, `tools/rotation_builder_ui.html`, `tools/rotation_map_ui.html`, `tools/share_image.js`)**: Added `RuleForm.entries` / `writeEntries` / `setAt` / `deleteAt` helpers and switched rule pills/badges to index-based editing and deletion so adding a second condition of the same type appends it (grouping repeated keys under `"all"` and collapsing back to flat keys when no duplicate remains).
- **Tests (`tests/test_duplicate_rules.py`)**: Added unit tests for `validate_all`, `validate_pre_combat_rules`, rotation normalization, cross-faction mirroring, priority-block evaluation, and UI contracts.

### Galactic Axiom Rotation Showcase Page
- Added static **Galactic Axiom** rotation showcase page (`tools/galactic_axiom_ui.html` -> `dist/galactic_axiom.html`) styled with the Galactic Axiom emblem (`data/galactic_axiom/logo.jpg`) and deep-space / celestial-gold theme synced to `swtorsim_theme`.
- Added `data/galactic_axiom/` (`logo.jpg`, `manifest.json`, `images/`) for curated PNG/WebP/JPG rotation images with a flat manifest schema ready for future Discord bot / GitHub Action automation.
- Implemented 48-discipline Imperial/Republic selector with mirror discipline rotations appended at the end, plus an interactive zoom/pan lightbox with Copy/Download and optional loadout/notes detail drawer.
- Wired `/galactic_axiom[.html]` and `/galactic_axiom/<asset>` routes into `src/swtorsim/web_gui.py` and `src/swtorsim/rotation_builder.py`, packaged the page and assets in `tools/build_web_release.py` (including `MAINTENANCE_ENTRYPOINTS`), and added navigation links in `tools/simulator_ui.html`, `tools/rotation_builder_ui.html`, and `tools/rotation_chart_ui.html`.
- Added `tests/test_galactic_axiom.py`.

## 2026-12-15 - Effects of an ability flagged ablIgnoreAlacrity ignore Alacrity (Supercharged Burn)

- **Why [log]:** Supercharged Burn (Supercharged Gas / Supercharged Cell, effect 4) has `effIgnoreAlacrity` false, read correctly from its `SetIgnoreAlacrity` initializer, while its ability has `ablIgnoreAlacrity` true. In the live parses in `ParsesClaude/` (IO Player 15 and Player 16, Assault Specialist Player 17, ~7% Alacrity: 1.40 s GCD, Incendiary Missile / Round 3.0 s ticks at 2.80 s) the Burn ticks every 1.00 s (no 0.9 s gaps) and lasts a flat 8.0 s (4 s base + 100% from Energizer). Plasma Probe (Engineering, same effect flag and `set_tick_rate` initializer, ability not flagged) ticks 0.9 / 1.0 s (about 0.93 s), so the initializer is not the cause.
- **Engine:** `entities.py :: Entity.apply_effect` - an effect ignores Alacrity (duration and ticks) when its own flag says so or its owning ability has `ablIgnoreAlacrity` (the same ability check the GCD, cast, channel, cooldown and recharge code use). Every path applies an effect with the ability that owns it (`call_effect`, `execute_ability`, trigger listeners, delayed branches, load passes). Frozen formulas untouched.
- **Scope:** all 1847 abilities per environment, 211 flagged: every timed effect they own already ignores Alacrity except the 4 Supercharged Burns (Supercharged Gas, its IO vent variant, Supercharged Cell, its AS recharge variant), live and PTS alike.
- **Tests:** new `tests/test_ability_ignore_alacrity_effects.py` (Supercharged Gas and Cell Burns keep 4.0 s / 1.0 s at 7% Alacrity, refresh keeps 1.0 s ticks, Plasma Probe still scales, flag combinations on a synthetic ability). 4 of the 7 fail on the old code. Full suite: 1291 tests, the same 17 failures and 4 errors as before the change (already failing; not touched).
- **DPS compare (seed 42):** Innovative_Ordnance 52444.75 -> 53813.59 (+2.61%), 22 other configs +0.00% (Medicine skipped: its rotation file is missing). The seed-42 gain is crit luck on the Burn (75 vs 59 crits of ~117 hits; per-hit math identical). 20-seed mean: 53494.5 -> 53128.9 (-0.68%, standard error of the difference about 0.46%, 9 of 20 seeds higher).
- **Open (not changed):** an 8 s Burn hits 9 times in the sim (apply + 8 ticks, the last at expiry); the parses show 8 (apply + 7 ticks, no hit at the removal).
- **Docs:** `docs/engine_mechanics.md` section 7.2 step 1 and the section 14.2 table; stale cooldown sentence in section 6 corrected (`calculate_cooldown` has honored `ablIgnoreAlacrity` since the Thermal Yield fix).

## 2026-12-15 - Chain consecutive effCondition_Else markers in extractor

- **Why [data] [log]:** `_resolve_run_if_none_ran` in `src/extractor/abilities.py` resolved every `effCondition_Else` to `[index - 1]` only, instead of chaining backwards through consecutive `effCondition_Else` sub-effects. That collapsed consecutive `Else` chains (`if` -> `Else` -> `Else` on 8.0 Obliterate / Zealous Leap, and 4-branch `Else` chains on Energy Burst / Cell Burst) into the same `[2]` / `[3]` gates as Creeping Terror / Sever Force (`IfElseBlock(1)` -> `IfElseBlock(1)` -> `Else`). In-game, Obliterate does not double-hit on level-85 Fury Marauder (where Branch 2 runs via `frenzy_shiicho` / Rabid), whereas Creeping Terror does double-hit because Branch 3 is an `IfElseBlock` rather than an `Else`.
- **Fix:** `src/extractor/abilities.py :: _resolve_run_if_none_ran` now walks backwards while the preceding sub-effect also carries `effCondition_Else` (stopping at the chain's starting branch, and never chaining into an `effCondition_IfElseBlock`). Across 8.0 PTS extracted data, this updates 13 effect files (Obliterate, Zealous Leap, Energy Burst, Cell Burst, Deadly Onslaught, Flash Bang, Flash Grenade, Explosive Round, Mortar Volley, Sonic Round, Friendly Grapple, Friendly Harpoon, Heroic Moment) and leaves Creeping Terror and Sever Force unchanged (`[3]` on sub-effect 4). Requires re-extracting `parsed/` to take effect in simulation data.
- **Docs:** `docs/engine_mechanics.md` section 3.3 (`[data] [log]`).
- **Tests:** added `tests/test_extractor_else_gates.py` (10 tests: synthetic single/chained/gapped `Else`, `IfElseBlock`, mixed `IfElseBlock` -> `Else`, plus raw GOM checks on `obliterate_25_1.json`, `energy_burst_48_1.json`, and `creeping_terror_52_1.json`).

## 2026-12-15 - Supercharged Burn: scaled duration, fixed ticks (corrects the earlier entry today)

- **Why [log]:** the earlier entry ("Effects of an ability flagged ablIgnoreAlacrity ignore Alacrity") made the Burn's duration ignore Alacrity too. The logs show the duration does scale: the log removal falls on the next whole 1.0 s tick, which hid it. Two Burns applied under Improved Vents / Cell Capacitor (+10% total Alacrity, ~17%) lasted 7.0 s with 7 hits (apply + 6 ticks), against 8.0 s and 8 hits (apply + 7 ticks) at ~7%. So the duration follows the effect's own flag (`effIgnoreAlacrity` false: scaled) and the tick follows the ability's (`ablIgnoreAlacrity` true: a flat 1.0 s). This also explains the "missing last tick" in that entry's Open note: the Burn has ended before an 8th tick.
- **Engine:** `entities.py :: Entity.apply_effect` - the duration uses only the effect's flag again; the tick interval also ignores Alacrity when the owning ability does. When the two disagree, the tick count is the whole ticks that fit in the scaled duration and the instance is marked `ends_on_timer` (new field, `effects.py`). A refresh in that case sets the end to now + the new scaled duration and recounts the ticks. `events.py :: DotTick` - after the last tick of such an instance, more whole ticks run if a refresh extended the end; otherwise it schedules `EffectExpire` at the end instead of an extra tick. Every other effect keeps the old path. Frozen formulas untouched.
- **Scope:** unchanged from the earlier entry: only the 4 Supercharged Burn effects (Supercharged Gas, its IO vent variant, Supercharged Cell, its AS recharge variant), live and PTS.
- **Tests:** `tests/test_ability_ignore_alacrity_effects.py` rewritten (9 tests): Gas and Cell Burns at 7% (4 s / 1.07, ticks at 1, 2, 3 s), an 8 s Burn at 7% (ticks 1-7 s, none at 8 s), at 17% (ticks 1-6 s), refresh (tick clock restarts, no tick past the new end), Plasma Probe still scaled, and the flag combinations. Full suite: 1293 tests, the same 17 failures and 4 errors as before (already failing; not touched).
- **DPS compare:** Innovative_Ordnance (seed 42) 53813.59 -> 52703.54 (-2.06%) against the earlier version; 22 other configs +0.00%. 20-seed mean: original 53494.5, earlier version 53128.9, now 51802.3 (-3.16% vs original, standard error about 0.42%, 1 of 20 seeds higher). In the trace each 8 s Burn lasts 7.44 s with 8 hits (was 9); the 4 s Explosive Ventilation Burns lose a tick too.
- **Open (not changed):** the Explosive Ventilation Burn (`supercharged_gas_vent`) sits under its own key, so it coexists with the main Burn instead of refreshing it, and Energizer does not stretch it (it targets `abl.bounty_hunter.supercharged_gas` only). The parses cannot check this (those players used plain Vent Heat).
- **Docs:** `docs/engine_mechanics.md` section 7.2 steps 1 and 3 and the section 14.2 table row.

## 2026-12-16 - Listeners subscribed during a dispatch hear that event (Virulence Cull double tick)

- **Why [log]:** `TriggerManager.dispatch` ran only the listeners present when the dispatch started, so an effect a proc applied during an event never heard that event. Virulence + Ultraviolet Blast (`8mdrqrq.txt`, first Cull hit after Weakening Blast at 15:35:32, 15:36:50, 15:37:41): the lingering Corrosive Dart / Grenade deal damage, convert back to the full poison, and each restored poison ticks again on the same Cull hit; the sim skipped that second tick (reported by Len). The same rule matches Tactician's Focus (103 of 103 grants in 7 of the user's logs removed within 3 ms by the granting crit Lethal / Veiled Strike) and Innovative Ordnance's Surging Shots (ParsesClaude IO parses: a fresh stack from a Burning tick set off by Power Shot's hit is removed by that Power Shot, 31 of 37; two fresh stacks removed during one two-hit Power Shot at Player 16 02:11:37.302). A narrower rule (only `is_by_tag` replacements) was prototyped and dropped: it kept those Surging Shots and Tactician's Focus stacks, against the logs.
- **Engine:** `triggers.py :: TriggerManager._dispatch_order` - a dispatch runs the listeners present at its start, then those subscribed during it, in subscription order, until no new ones appear; each listener runs at most once per event. Regenerated `debug/generated/triggers_traced.py`.
- **Scope:** runtime over the saved configs: only Dirty Fighting (restored Vital Shot / Shrap Bomb now tick on Wounding Shots' main-hand hit instead of the off-hand; 0.25 s rate limit keeps one tick per hit, but they now also tick when the off-hand hit misses: about 1.3 more ticks each per fight over 40 seeds) and Innovative Ordnance (Surging Shots, 16 per fight: a fresh stack is now removed by the Power Shot that created it, so it no longer buffs the next Power Shot) reach a late listener. Static scan of live and PTS data: also Virulence / Lethality lingering poisons, the Absorb Shield relic, Tactician's Focus (Flame Engine / Pulse Engine were flagged by the scan but cannot occur: every hit that uses them is excluded from granting them). Virulence has no saved run config or rotation in the repo; with the user's Virulence UV APL config (scratch copy), 40 seeds: 51797 -> 53770 DPS (+1974, +3.81%, standard error 128, every seed higher).
- **DPS compare (seed 42):** Dirty_Fighting 50869.75 -> 50337.99 (-1.05% on this seed; over 120 seeds +232 DPS, +0.46%, standard error 63, from the off-hand-miss ticks), Innovative_Ordnance 52998.79 -> 52987.82 (-0.02%; seeds 1-4 -3 to -9), 21 other configs +0.00% (Medicine skipped: its rotation file is missing).
- **Tests:** new `tests/test_dispatch_late_listeners.py` (Cull on a lingering dart gives lingering hit, conversion, restored hit, each echoed by Weakening Blast; a crit Lethal Strike grants and removes Tactician's Focus in one dispatch; a non-crit grants nothing). The two main tests fail with the old dispatch order.
- **Docs:** `docs/engine_mechanics.md` section 11.2 (`[log]`), `docs/architecture.md` dispatch paragraph, `ARCHITECTURE.md` triggers row.

## 2026-12-16 - Skill-tree choices leave the discipline baseline (Furious Power on every Marauder)

- **Bug:** `extractor/disciplines.py :: _build_discipline_payload` builds `active_abilities` from the class base, style base and discipline packages. The class base packages also list abilities the skill tree offers as choices, so they were always loaded whatever was picked: Furious Power on every Marauder and on Juggernaut Rage / Vengeance, plus Force Clarity, Force Choke, Mad Dash, Intimidating Roar, Awe, Blade Blitz, Force Stasis, Whirlwind, Overload, Force Lift, Force Wave, Flash Bang, Flash Grenade, Advanced Terminator Droid / Suppression Droid, Electro Dart and Cryo Grenade in every class with a skill tree. In game Furious Power is not on the list when not picked (user check in live 2026-12-16).
- **Fix:** new `_drop_skill_tree_abilities` removes every ability in the discipline's skill tree from `active_abilities` (after `_apply_replacements`). Immortal and Guardian Defense keep Furious Power / Force Clarity: their trees do not offer them. Needs a re-extract of live and PTS.
- **Tests:** `tests/test_extractor_discipline_packages.py :: SkillTreeChoiceBaselineTests` (tree choices leave the baseline; abilities outside the tree stay). Full suite: same 21 pre-existing failures as before the change.
- **DPS compare (seed 42, live re-extracted):** all 23 configs unchanged (Medicine skipped: its rotation file is missing). Adding Flash Bang back to Concealment's baseline in a scratch copy gives the same DPS. PTS not re-extracted yet (82 overlaps left).
- **Docs:** `docs/engine_mechanics.md` section 4 step 1 (`[log]`).


## 2026-12-17 - Critical Stims / Critical Feeling give no armor penetration

- **Bug:** a `modify_meta_stat` with no `tags` (and empty `strings.tag`) got an empty target list, which `Player.recalculate_stats` reads as a player-wide stat. Critical Stims (Concealment) and Critical Feeling (Scrapper) gave +15% armor penetration while up. A live log (Parsely, Yebana vs Nefra) shows none: Collateral Strike (fixed-damage kinetic) hit 4,151 with Acid Blade + Tactical Advantage both outside and inside the two stim windows; Acid Blade's own +30% does show (crit 6,359 -> 7,010). Stim-window crits rise only by Experimental Stim's +25% crit damage (7,010 -> 8,048).
- **Data:** of 1,343 `modify_meta_stat` actions (live and PTS alike), 1,341 name abilities (980) or tag groups (361); only these two name nothing. Armor pen with no ability limit uses `modify_stat` (Acid Blade, Target Acquired, Obliterate, Penetrating Death), unchanged.
- **Fix:** `effects.py :: _is_unscoped_meta_stat`; `_resolve_branches_at` skips such actions. The tagged Backstab / Back Blast -66% cooldown in the same effect still applies.
- **Tests:** new `tests/test_unscoped_meta_stat.py` (both buffs, live and PTS: no armor pen, cooldown kept; a tagged meta-stat armor pen is kept). `tests/test_fake_stealth.py :: test_buff_gives_no_armor_penetration` (was `test_armor_penetration_applies_while_the_buff_is_up`, expected +0.15). Full suite: same 38 pre-existing failures/errors as before the change.
- **DPS (seed 42):** Concealment 54,199.51 -> 53,614.47 (-1.08%); every other config unchanged. No Scrapper config, so Critical Feeling is covered by tests only.
- **Docs:** `docs/engine_mechanics.md` section 7.3 and the fake-stealth rule (`[log]`).

## Per-Debuff Selection for Training Dummy Operation Debuffs
- Added `TRAINING_DUMMY_DEBUFFS`, `TRAINING_DUMMY_DEBUFF_IDS`, `RunConfig.training_dummy_debuffs: list[str] | None`, and `resolve_training_dummy_debuffs()` in `src/swtorsim/run_config.py`, preserving full backward compatibility with `training_dummy_armor_debuff: bool`.
- Updated `load_training_dummy_armor_debuffs()` in `src/swtorsim/config_load.py` to accept an optional `enabled_debuffs` filter over the 7 canonical raid debuffs (`sundered`, `beat_down`, `marked`, `vulnerable`, `susceptible`, `assailable`, `overwhelmed`).
- Wired per-debuff selection through `src/swtorsim/web_gui.py` (catalog payload, run execution, worker pool cache key), `src/swtorsim/cli.py` (interactive All / None / Custom prompt), and `src/swtorsim/rotation_builder.py` (dry-run preview).
- Added a nested 2-column checklist of all 7 raid debuffs under a tri-state master toggle in `tools/simulator_ui.html`, plus run config load/export support and partial-selection display in section summaries, the setup overview, and `tools/share_image.js`.
- Verified with `tests/test_dummy_debuff_selection.py` (8/8 passing via `.\tools\pyclean.exe`).

## 2026-12-19 - Targeted bonus-damage stats (25, 26, 129, 130) & Ruthless Demolition tactical
- **Bug:** `abl.itm.tactical.sow.inq_con.sorc_sage.mad_bal.dmg_burst_01` (Ruthless Demolition / Mystic's Ruthless Blade) applies a targeted `modify_meta_stat` of stat `129` (`STAT_cbt_force_damage_bonus`, `stat_mod_type: 2`, `amount: 0.20`) on `demolish` and `vanquish`. `Player.recalculate_stats` skips targeted modifiers, and `combat_math.py :: handle_caster_buffs` had no handler for targeted bonus-damage stats (`25`, `26`, `129`, `130`, `STAT_cbt_damage_bonus`), so the +20% Force bonus damage was silently dropped.
- **Fix:**
  - `src/swtorsim/entities.py :: Player.recalculate_stats`: store each channel's base bonus-damage multiplier (`M/R/F/T_Bonus_Damage_Multiplier`) in `player.stats`.
  - `src/swtorsim/combat_math.py :: handle_modifiers, handle_caster_buffs, _apply_targeted_bonus_damage, calculate_base_damage`: accumulate targeted `25`/`26`/`129`/`130`/`STAT_cbt_damage_bonus` modifiers (honoring `mod.is_percent`) and apply them additively with the channel's base multiplier inside `calculate_base_damage`.
  - Regenerated `src/swtorsim/debug/generated/combat_math_traced.py` via `tools/gen_debug_engine.py`.
- **Tests:** Added `tests/test_ruthless_demolition_tactical.py` (5 tests covering targeted stat `129` on Demolish only, additive stacking with untargeted `F_Bonus_Damage_PCT`, Polarity Shift proc / Force Leech CD reset / instant cast / buff consumption, instant Demolish via Wrath, and Balance Sage mirror).

## 2026-12-19 - Target Ending HP Threshold (`target_end_hp_pct`)
- Added `RunConfig.target_end_hp_pct: float = 0.0` with JSON loading and range/cross-field validation (`0.0 <= target_end_hp_pct < 100.0` and `target_end_hp_pct < target_start_hp_pct`) in `src/swtorsim/run_config.py`.
- Added `Dummy.end_hp` in `src/swtorsim/entities.py`, `apply_target_end_hp()` and `prepare_simulation(..., target_end_hp_pct=...)` in `src/swtorsim/setup.py`, and updated `Simulation.run_timed` / `Simulation.run_until` in `src/swtorsim/engine.py` to stop when `target.hp <= target.end_hp` without firing death/kill triggers when `end_hp > 0`.
- Wired `target_end_hp_pct` through `src/swtorsim/tester.py`, `main.py`, `src/swtorsim/web_gui.py` (payload parsing, single/batch execution, worker pool cache key, metadata), `tools/simulator_ui.html` (Stop target at `% HP` control, range validation, section summaries, setup overview, config load/export), and `tools/share_image.js`.
- **Tests:** Added `tests/test_target_end_hp_pct.py` (11/11 passing via `.\tools\pyclean.exe`).

## 2026-12-20 - Deterministic Stat Estimator (`tools/estimate_stats.py`)
- Added standalone, zero-AI CLI tool `tools/estimate_stats.py` that parses saved Parsely Log View HTML files (`.htm`/`.html`) and raw SWTOR combat logs (`.txt`, including `[=]` self-target shorthand, `DisciplineChanged` class/spec/IR extraction, and `--list-fights`).
- **SwtorSim Engine Integration (`build_engine_context`):** When a discipline is identified, hydrates a `SwtorSim` `Player` + `Dummy` from `data/extractor/live/disciplines/` + observed skill-tree/gear FQNs and queries `combat_math.py` (`handle_modifiers`, `handle_mitigation`) for exact passive crit modifiers, passive Alacrity, blueprint base DoT tick intervals, dual-wield offhand flags, and zero-adrenal Bonus Damage fallback (with `--no-engine` escape hatch).
- **Stage 1 (Direct Log Inversion):** Auto-detects zero-variance abilities; inverts Critical Multiplier (`Crit/Normal` pairs), Critical Rating (`C0` + `Critical Surge` DR-slope inversion, plus passive `+crit damage` overflow guard for `+10%/+15%/+30%`), pre-autocrit crit chance (`Shadowcraft`), Alacrity (GCD mode + periodic DoT tick intervals), Accuracy (`0`-miss floor or empirical miss rate, excluding offhand misses), Force/Tech Bonus Damage (`Attack Adrenal` or engine normal hits), Mastery (`Mastery Surge` supercrit shift), and Power+Force/Tech Power. Infers level and relic proc tier directly from log ratios rather than trusting Parsely's reported Gear Rating.
- **Stage 2 (Exact Leaderboard Stat-Budget Feasibility):** Reuses `tools/build_leaderboard_rules.py` (`stat_budget` / `stat_caps.json`) and an exact Python mirror of `functions/_lib/legality.js :: isStatCombinationFeasible` (`kMst in 0..14` augments, 2 crystals, Versatile/Proficient stim) to compute the coupled `(Mastery, Power, Tertiary)` ceiling for Zeal (`+5%` Alacrity), Fortune (`+5%` Crit Chance), passive `+crit damage` overflow detection, and `Power` vs. `Force-Tech Power` splitting. Also adds single-fight `Power Surge` and `Mastery Surge` Bonus-Damage inversion (strictly single-fight; no cross-fight pooling).
- **Verification:** Verified against `Parsely - Player 3 - Log View.htm` (Level 85 Hatred Assassin) and raw `.txt` log `combat_2026-12-20_02_09_11_206444.txt` (Level 80 Bodyguard Mercenary); added `tests/test_estimate_stats.py` (`11/11` passing via `.\tools\pyclean.exe`).

## 2026-12-20 - Fix AP/Tactics Shoulder Cannon Salvo infinite volley (`on_timer_expired` vs. `effStackLimit`)
- **Cause:** `shoulder_cannon_ap` (1.5 s CD, off-GCD, scales with Alacrity) calls `shoulder_cannon_custom_ap_volley` when `shoulder_cannon_charges > 5`. That volley's Effect 2 (`Shoulder Cannon_2`, 2.0 s, `effIgnoreAlacrity: true`) only dispels `tag.abl.bounty_hunter.shoulder_cannon_charges` on `on_timer_expired`. Commit `ad40f0e` (2026-12-04) moved all lasting-effect `on_timer_expired` branches onto `ActiveEffect.timer_expired` so refreshes cancel earlier runs (verified on `Ataru Form_2`), which caused every recast of `Shoulder Cannon Salvo` inside 2.0 s to refresh `Shoulder Cannon_2` and prevent the dispel from ever firing.
- **Root-cause GOM distinction:** Checking raw extracted GOMs across all 53 `on_timer_expired` effects showed `Ataru Form_2` (and `Roaming Mend` / `Wandering Mend`) set `effStackLimit = 1` (`stack_charge["nr_occurances"] == 1`), whereas `Shoulder Cannon_2` (AP & Tactics) and 25 other secondary-hit/timer effects omit `effStackLimit`.
- **Fix:**
  - `src/swtorsim/abilities.py :: Effect.schedule_timer_branches`: keep `ActiveEffect.timer_expired` (instance-attached, refresh cancels old run) only when `stack_charge["nr_occurances"] == 1`. For effects without `effStackLimit = 1`, schedule an independent `DelayedBranchEvent` at the effect's (Alacrity-scaled) duration so recasts do not cancel the first instance's timer.
  - Regenerated `src/swtorsim/debug/generated/{abilities_traced,triggers_traced,combat_math_traced}.py` via `tools/gen_debug_engine.py`.
- **Verification:** Confirmed via `.\tools\pyclean.exe` that `Shoulder Cannon_2` schedules `DelayedBranchEvent(delay=2.0)` with `timer_expired=None`, while `Ataru Form_2` sets `timer_expired` with no `DelayedBranchEvent`. Ran `unittest discover -s tests -q`: 1094 ran (83 pre-existing/unrelated failures/errors reported, including `test_debug_traced_triggers` and `test_debug_web_build` prior to regenerating traced files).

## 2026-12-21: Drop abilities only the class base package grants
- **Problem:** Arsenal (and every Bounty Hunter discipline) loaded Thermal Sensor Override, which is gone in game. The class base package (`apc.<class>.base`) still lists it, nothing replaces it, and the game data has no flag that hides it (checked: replacement map, all packages, the discipline record, ability fields, effects, text; a value of `ablHasEffectActionName` and the level 42 grant single it out but mean nothing known). Same for Trooper's Reserve Powercell.
- **Rule:** every ability the game still gives is also granted by the combat style package, the discipline package, the utility package or an ability replacement. An `abl.*` ability that only the class base package grants is dropped (talents untouched). User check in live 2026-12-21: every ability this drops is missing in game.
- **Drops (live, 107 entries in 48 disciplines):** Thermal Sensor Override (Mercenary, Powertech), Reserve Powercell (Commando, Specialist), the 8 class buff actives (their `_passive` copies stay; `class_buffs.py` applies those), Sprint (Gunslinger, Scoundrel), Countermeasures (Operative; tree has Quick / Sly / Clever Countermeasures), Evasion and Flash Bang (Sniper), Hydraulic Overrides (Powertech; tree has `hydraulic_overrides_powertech`), Force Slow (Sage, Sorcerer), Awe (Sentinel), Intimidating Roar (Marauder), Dodge (Gunslinger; tree has Dodge stance), Flash Grenade (Gunslinger), Escape and Surrender (Scoundrel; `agent.escape` and the tree's Surrender versions stay), Hold the Line (Specialist; tree has `hold_the_line_vg`), Force Clarity (Guardian Defense), Furious Focus (Juggernaut Immortal).
- **Change:** first a filter after the replacements (`_drop_class_package_only_abilities`); replaced the same day by the root cause, `src/extractor/disciplines.py :: _class_base_entries`: the class base package no longer adds any `abl.*` ability to the baseline, only its talents. Same abilities and skill trees in all 48 live disciplines as the filter (checked on the re-extracted live files); only the order of `active_abilities` differs, which is the load order. `docs/engine_mechanics.md` section on the loadout split, `ARCHITECTURE.md`.
- **Verification:** new `tests/test_extractor_class_package_only.py` (5 tests). Dry run of `_build_discipline_payload` on the raw extract (`data/extractor/extracted`) against the current live discipline files: the rule removes exactly the list above and no skill tree changes; 10 other differences show up with the rule switched off too (the raw extract is older than the live files). Live re-extracted 2026-12-21 18:44 with the filter: all 107 drops gone, full suite 1100 run with the same 81 pre-existing failures as before the change (none new). DPS baseline saved on those files (23 configs, seed 42). Live re-extracted again 18:58 with `_class_base_entries`: all 107 drops still gone, new `active_abilities` order, DPS identical in all 23 configs (+0.00), full suite 1100 run with the same 81 pre-existing failures (none new). PTS not re-extracted yet.

## 2026-12-22 - Combat start follows the game's EnterCombat
- **Rule:** T0 is the first landed damage or the first lasting `conSlotEffectNegative` effect the player puts on the dummy, whichever comes first (was: first damage). `in_combat` / `on_enter_combat` now happen at that moment (was: at the first aggressive press).
- **Evidence:** user's Advanced Prototype opener logs: Rail Shot (EnterCombat at the press, damage 0.56 s later), Thermal Detonator (EnterCombat when the bomb attaches, damage at 3.39 s), Shoulder Cannon (EnterCombat on the hit). Dual Saber Throw on the hit: user, in game.
- **Change:** `src/swtorsim/events.py :: start_combat` is the one place that sets T0 on the simulation and metrics, arms incoming attacks and enters combat; called from `ApplyDamageLand.resolve` and `abilities.py :: Effect.execute` (`Effect._starts_combat`). The press-time block in `Ability.cast` is gone. Debugger copies regenerated.
- **Side effect:** out-of-range pre-pull attacks no longer count as entering combat, so pre-pull steps that need to be out of combat are no longer skipped: Recharge and Reload (Advanced Prototype preset) and Stealth (Deception preset).
- **DPS:** seed 42 baseline: Bodyguard -0.06%, Advanced Prototype +3.40%, Deception +4.84%, the other 20 presets unchanged. Over 12 seeds: Advanced Prototype 51,721 -> 52,332 (+1.2%, standard error about 0.6%), Deception 52,547 -> 52,549 (no change).
- **Tests:** new `tests/test_combat_start.py` (8); `tests/test_party_members_target.py` combat-entry test updated to the new rule.
- **Docs (user decision):** pre-combat attacks reach the dummy and can start the fight; only sphere and cone AoEs find no target. `docs/engine_mechanics.md` sections 7.1, 10.4 and 16, code comments and the rotation builder hint said none of them did. No behavior change; checked with Rail Shot, Thermal Detonator, Dual Saber Throw, Eradicate and Discharge (land) and Flame Sweep and Lacerate (do not).

## 2026-12-22 - Repaired the 81 failing tests
- **Tests only, no engine, data or preset change.** 33 were in tracked files, 48 in untracked ones. None failed because of an engine regression.
- **Pinned presets:** new `tests/fixtures/run_config/` (Hatred, Hatred_Whirlwind, Carnage, Dirty_Fighting on PTS) and `tests/fixtures/rotations/`, so these tests no longer follow edits to `data/run_config`.
- **Game data moved on:** Whirlwind is a skill tree pick; Marksmanship has Double Tap Target instead of Laze Target; Agitating Energies is now the Corrosive Followthrough passive; Two Time Trouble is off the tactical list.
- **Engine moved on:** channel effects are passive and tick themselves, tick interval is stat 67, cast and channel speed bonuses act as extra Alacrity, bucket names, one rule key per condition, `ResourceTick` without an interval, result gates on missed attacks. Damage stats with no verified bucket are now tested to stop the run.
- **Found, not fixed (`TODO.md`):** `is_class` conditions lose their class list in the extractor; an untargeted conditional accuracy bonus would always apply.

## 2026-12-22 - Stat estimator: engine data was silently empty (`tools/estimate_stats.py`)
- **Found with:** a Dirty Fighting dummy log; reported Tech bonus damage was about 11,650, the DoT ticks give 13,037.
- **Blueprints never read:** `build_engine_context` looped over the keys of `AbilityBlueprint.effects` (a dict) and read actions (dicts) with `getattr`. No tick intervals, off-hand abilities or fixed-damage data were found. New `_blueprint_effects` / `_action_get`.
- **Class buffs never applied:** `apply_class_buffs` was called with an argument it does not take; the error was swallowed.
- **Operation Debuffs put on before the pull** were missed; the hits' own debuff state is now read too.
- **Bonus Damage multiplier left out:** the relic-proc and adrenal methods now include it, and it is divided out again for Power + F/T Power. It is measured from Mastery Surge normals (`_measure_bonus_damage_multiplier`), because passive gear bonuses never show in a log. Falls back to the engine value when the measurement is more than 0.02 below or 0.12 above it. New output fields `bonus_damage_multiplier`, `bonus_damage_multiplier_method`.
- **`--help` crashed** on an unescaped `%`.
- **Result on 7 pulls:** 5 give 13,028 to 13,041 (multiplier 1.10 measured), off-hand misses are excluded in all 7.
- **Not fixed:** one pull falls back to 1.05 (debuff not visible in the log), one is still inferred as level 80 (use `--level 85`), passive talents still fail to apply (`Entity.apply_effect` is called with a wrong argument, also swallowed).
- **Tests:** 6 new in `tests/test_estimate_stats.py` (17/17 pass; 5 of the 6 were run against the old tool and fail there). Full suite: 41 failures in 18 other modules, identical with the old estimator loaded.

## 2026-12-22 - DoT ticks, effect expiries and effect timers on 0.1 s steps (`events.py`, `entities.py`, `abilities.py`, `engine.py`, `effects.py`)
- **Found with:** a live Lethality parse (Poison Overload tactical, 12.8% Alacrity). Toxic Haze > Corrosive Dart > Toxic Blast re-applied the Dart after 10 of 11 Toxic Blasts (the 11th had no Haze tick due). The sim lost it: Corrosive Dart_3 (0.1 s, Lethal Proliferation) ended at 2.76 s, before Toxic Blast at 2.8 s consumed the Dart.
- **Change** (behind `enable_frame_timing`): tick k lands at `application + ceil(k x interval / 0.1) x 0.1`, expiries and `on_timer_expired` delays on the first step at or after their exact time. New `ActiveEffect.due_at` / `frame_anchor`; `events.py :: frame_time, frame_effect_end, effect_on_frames`. `reset_timer` and `modify_active_duration` follow. Ataru Form_2 stays at its exact time [log].
- **Same-time order:** an `EffectExpire` due exactly on its step no longer runs ahead of a press on it. DoT ticks and expiries that were rounded up still do.
- **Float noise:** with steps on, `Simulation.schedule_absolute` rounds queue times to 9 decimals (never before the clock). Without it a refresh landing on the step of a DoT's last tick could swallow the tick (Lethality lost about 4 Corrosive Grenade ticks per fight).
- **Tests:** new `tests/test_effect_frame_timing.py` (12). `test_total_alacrity_scaling`, `test_passive_effect_ticks`, `test_dot_refresh_tick_rate` assert exact times and now switch steps off. Full suite: no new failures against the run before the change; about 40 failures were there already.
- **DPS** (16 paired seeds, 300 s, 23 configs): largest changes Pyrotech +0.73% +/- 0.34, Vengeance +0.71% +/- 0.73, Madness -0.50% +/- 0.28; Lethality +0.02% +/- 0.29 (its saved config does not use Poison Overload). Switch off: identical to before in all 23 (2 seeds each). `dist/` was not rebuilt.

## 2026-12-22 - Ataru Form no longer exempt from the 0.1 s steps (`events.py`)
- **Removed (user decision):** `OFF_FRAME_EFFECTS` and `effect_on_frames`. Ataru Form_2 (Carnage and Combat) was named as an exception in the entry above; its 0.6 s timer now rounds up to a step like every other timer.
- **Why:** its evidence, a swing 0.52 s after Massacre, looks like the gap between two damage lines, not press to swing. In 12 Carnage / Combat player logs press to swing is 1.0-1.4 s, mostly animation. The original parse was not found to confirm this.
- **Checked and rejected:** "weapon timers are off the steps". Timer hits of Thrash, Double Strike and Voltaic Slash are on the beat in 149 raw logs (88-94% within 0.02 s).
- **Open:** one Combat log fits an exact Ataru timer about 0.03 s better, if swing animations scale with Alacrity.
- **DPS:** Carnage -0.01% +/- 0.04 (48 paired seeds, 170 s). `dist/` rebuilt.

## 2026-12-22 - Events on one 0.1 s step run in the order they were due (`engine.py`, `events.py`, `abilities.py`)
- **Rule (user's idea, checked against logs):** events that land on the same step resolve by exact due time, before rounding up to the step. At the same moment: ticks, then other events, then expiries and timers (an effect covers the moment it ends), then scheduling order. Replaces "DoT ticks and expiries first" and its exception for an expiry due exactly on its step. Behind `enable_frame_timing`.
- **Code:** `Event.exact_due` and `Event.same_due_rank` (`DotTick`, `ChannelEffectTick`, `EffectExpire`, `DelayedBranchEvent`); `Simulation._queue_order` returns (exact due, rank, counter). `runs_first_at_same_time` and `_SAME_TIME_FIRST_OFFSET` are gone. Debug engine copies regenerated.
- **Found with:** a Virulence dummy test. Cull pressed 9.1 s after Weakening Blast ticks on the 10 s debuff's last step and is echoed (5 of 5 in the log); the sim gave no echo. It now gives 2 (log: 2 or 3).
- **Log check:** 149 raw logs, 227 DoT ticks against effects ending on the same step: tick first in 0 / 8 / 30 / 58 / 86 / 100 / 100% as its due time moves from 80-130 ms after the end to 80-130 ms before it. DoT against DoT 12 of 12 (40 ms or more apart).
- **Choice:** presses count as due on their step; the logs do not settle it (`TODO.md`).
- **DPS** (32 paired seeds, 170 s, mean +/- standard error): Dirty Fighting (test preset, PTS) +1.04% +/- 0.20 (Hemorrhaging Blast 543 -> 563 hits; Quickdraw pressed as Smuggler's Luck ends keeps the buff). Rage +0.37 +/- 0.10, Advanced Prototype +0.32 +/- 0.03, Concealment +0.23 +/- 0.04, Lethality +0.22 +/- 0.02, Medicine +0.08 +/- 0.01. No clear change (within two standard errors) in the other 18 saved presets: Corruption +0.22 +/- 0.19, Arsenal +0.18 +/- 0.21, Fury +0.11 +/- 0.09, Bodyguard +0.09 +/- 0.13, Deception +0.04 +/- 0.16, Lightning +0.02 +/- 0.30, Marksmanship +0.01 +/- 0.01, Virulence, Pyrotech, Immortal and Annihilation 0.00, Darkness -0.02 +/- 0.02, Madness -0.06 +/- 0.31, Carnage -0.08 +/- 0.09, Vengeance -0.11 +/- 0.37, Hatred -0.11 +/- 0.09, Innovative Ordnance -0.22 +/- 0.38, Engineering -0.29 +/- 0.29. Shieldtech not run (no rotation saved).
- **Switch off:** identical to before in all 23 runnable presets (2 seeds each).
- **Tests:** `tests/test_effect_frame_timing.py` 12 -> 16 (due order, tick against effect end, Weakening Blast echo). Full suite: 1,142 tests, 39 failing, the same 39 as before the change. `dist/` rebuilt.

## 2026-12-22 - Level 85 training dummy armor: 17,225 -> 19,054 (`entities.py`, `setup.py`)
- **Finding (`[log]`):** the live Operations Training Dummy (`npc.location.ship.legacy.dummy.training_dummy_50_raid`) is level 85 in the game files. 17,225 was calibrated on the level 80 dummy. The files found so far do not hold the armor value itself.
- **Evidence (live, 2026-12-22, `combat_2026-12-22_15_59_20_908137.txt`):**
  - Hatred, fixed ticks of Creeping Terror (internal, ignores armor) against Discharge and Eradicate, three gear sets: only 19,051 to 19,058 fits all of them.
  - Same ticks with the armor module off and on, no Creeping Terror: 19,021 to 19,106 (with Penetrating Death, 12.5% armor penetration). Fury Force Crush with and without the Shii-Cho Mastery buff: 18,998 to 19,256.
  - The module's -20% armor and armor penetration multiplying with it both hold.
- **Change:** `entities.py :: DUMMY_ARMOR_BY_LEVEL` (85: 19,054, 80: 17,225) and `dummy_base_armor`; `Dummy` takes a `level` (default 80) and `prepare_simulation` passes the fight's level. Only 80 and 85 are measured. No formula changed. `tools/estimate_stats.py` passes its level too.
- **PTS:** a level 85 PTS run now uses 19,054 as well. The 2026-12-06 PTS log still had the level 80 dummy (17,225); not rechecked.
- **DPS** (3 paired seeds, 170 s): every preset drops, -0.67% (Pyrotech) to -2.97% (Immortal); DPS specs -0.7% to -2.7%. Shieldtech has no rotation and was not run.
- **Tests:** new `tests/test_dummy_armor.py` (5). Full suite: 1,147 tests, 39 failing, the same 39 as before the change. `dist/` rebuilt.
- **Open:** Creeping Terror rose 14.4% under Deathmark in the log, not 15%.

## 2026-12-22 - Discord launch blockers: shared-rotation code injection, account mixing, deletion, impersonation
- **Injection:** `tools/rotation_builder_ui.html :: formatRulePillText` printed `target_hp_below_pct` / `target_hp_above_pct` values as HTML, and the server never looked inside a rotation. Both are escaped, as are the ability, event, stall and class names in `tools/simulator_ui.html`.
- **Payload allowlist:** new `functions/_lib/payload_schema.js` rebuilds rotation, run config and stats from known fields; the submitted text is never stored. It reads `sequence` before `steps`, like the engine, so the checked steps are the ones that run. Stored rows are re-checked on read and lose their payload if they fail. Rule names and value types come from `CONDITION_METADATA` through `tools/build_leaderboard_rules.py` (`rotation_rules`).
- **Verified names:** entries use the signed-in Discord display name; a typed `player_name` is ignored. Moderators also get the unique username and ID (`submitter`). Sessions from before this change must sign in again to submit.
- **Account-safe saves:** browser files belong to one Discord ID (`swtor_cloud_owner_id`). Another account's files are set aside (`swtor_custom_files_shelf:<id>`), never uploaded. Saves and deletes carry `user_id` and are refused (409) when another tab changed the account. New menu item "Sign Out & Remove My Files" removes them only after a successful save.
- **Lasting deletion:** deleting leaves an empty `user_files` row with `sync_enabled = 0`, so other devices cannot upload again until "Turn Cloud Sync On". "Delete All My Data" also deletes the user's leaderboard entries.
- **Database:** an existing D1 database needs `cloudflare/migrations/0001_submitter_username.sql` and `0002_sync_enabled.sql` BEFORE this code is deployed.
- **Tests:** `tests/test_cloud_payloads.mjs` (9), `tests/test_cloud_identity.mjs` (5), `tests/test_cloud_accounts.mjs` (13, runs the real `pyodide_client.js` in simulated browsers) and `tests/test_cloud_functions.mjs`; run each with Node 22.5 or newer (`node tests/<file>`). Python suite: 880 tests, the same 22 failures as before the change (most need the untracked `tests/fixtures/`).
- No combat-math change. Web pages in `dist/` rebuilt; the asset bundle is unchanged.

## 2026-12-22 - Leaderboard limits, Galactic Axiom ownership and undo
- **Submission limits:** each account can have 5 entries waiting for review and send 20 a day (moderators included in the daily limit). Both are enforced inside the insert in `functions/api/leaderboard/entries.js`, so simultaneous submissions cannot get around them.
- **Public list:** 100 entries per page (`page`, `has_more`, "Load More" button). `include_payloads` is gone; builds are only served one at a time. Class / discipline filters and "best only" now run on the server, and the spec summary (`best`) covers every entry, not only the loaded page.
- **Axiom ownership:** uploaders can change, delete and restore only images they uploaded. New optional `AXIOM_ADMINS` secret: accounts that manage every image.
- **Axiom undo:** deleting hides an image for 30 days ("Recently Deleted" > "Restore"). Older ones are removed at the next upload or delete. Replacing an entry's image still discards the old image at once.
- **Database:** an existing D1 database also needs `cloudflare/migrations/0003_axiom_deleted_at.sql` BEFORE this code is deployed.
- **Tests:** `tests/test_cloud_limits.mjs` (7) and `tests/test_cloud_axiom.mjs` (6).


## 2026-12-22 - Web simulator: "run.dps is undefined" (requests in one worker got each other's answers)
- **Cause:** `tools/web/sim_worker.js` put the action and payload in shared Python globals and ran them with `runPythonAsync`, which starts later. A second message arriving first replaced them, so both requests ran the second action. A simulation could get, for example, a stat preview's answer, which has no `dps`. That answer was stored in the Run History before it was drawn, so every later run failed too, until a page reload.
- **Fix:** the worker calls `bridge.dispatch(action, payload)` directly and synchronously. `tools/simulator_ui.html :: runSimulation` rejects a result without a numeric `dps` before storing it.
- **Verification:** two requests sent back to back to the live worker both returned the second one's answer; the fixed worker answers each correctly. Tests: `tests/test_web_worker_requests.py` (2). Python suite: 1152 tests, 35 failures, the same 35 without this change.
- No combat-math change. `dist/sim_worker.js` and `dist/index.html` got the same edits; the asset bundle is unchanged.

## 2026-12-23 - Hatred run config: Power relic -> Critical Rating relic (`data/run_config/Hatred.json`)
- **Change:** second `relic_fqns` entry `dps_power` -> `dps_critrating` (1.3 GCD build `L85_13gcd_yellow.json`). Nothing else in the config changed.
- **Why:** paired sims, 72 full fights each, level 85 dummy (19,054 armor), 12-GCD Quick Escalation loop: 1.3 GCD build 55,387 -> 55,926 DPS with the Crit relic; 1.4 GCD build 55,902 -> 55,642. With the best relic each (170 fights) the two builds tie: 55,773 (1.3, Crit) vs 55,799 (1.4, Power).
- **Tests:** the 40 test files that mention Hatred: 33 pass; the other 7 have the same 23 failures with either relic. No engine or combat-math change.

## 2026-12-23 - Optional priority blocks, and a loop of skipped steps no longer hangs
- **New (user request):** a `priority_block` with `"optional": true` is skipped when nothing in its pool can cast, instead of blocking. It still waits while the GCD, a cast or a channel is running, like an `optional` step. Default is off, so existing rotations are unchanged. It does not wait for an ability that is about to come off cooldown. Engine: `rotation.py :: PriorityBlockStep._skip_if_optional`; the waiting rule is shared with `OptionalAbilityStep` (`_must_wait`).
- **Fixed:** a loop in which every step was skipped (already possible with only `optional` steps) repeated forever at the same moment and hung the simulation. A full loop pass without a cast now counts as a rotation stall ("Every loop step was skipped") and is retried 0.1 s later (`Rotation._note_resolved, idle_pass`; `events.py :: PlayerReady`). A skipped step no longer ends a stall; only a cast does.
- **Builder:** "Skip if nothing can cast" on each priority block, with an Optional badge and dashed outline. The linter does not ask an optional block for a filler ability. `normalize_rotation_steps` keeps `true` and warns about any other non-empty value. The Rotation Map and the Share Image mark optional blocks. The debugger records a skipped block as no action, not as a stall.
- **DPS** (same seeds, 23 configs): all identical, +0.00%. Shieldtech has no rotation and was not run.
- **Tests:** new `tests/test_optional_priority_block.py` (19). Full suite: 1,171 tests, 33 failing, the same 33 as before the change. Checked in the builder: checkbox, undo / redo, JSON, preview, map and both image styles. No combat-math change. `dist/` was not rebuilt.

## 2026-12-23 - Rotation Map: optional priority blocks can be read and edited
- **Problem (user report):** the map did not handle optional blocks well. The Optional tag cut off the block's name, the dashed outline looked like the off-GCD one and was not in the legend, and the step menu could not switch a block between optional and mandatory. Its only "Optional" choice turned the block into a single-ability step and dropped the other rows without saying so.
- **Card and legend:** "Skip if nothing can cast" is a line of its own under the block's name, on normal and off-GCD cards. The legend lists it.
- **Step menu:** new "Optional priority block" choice that keeps every row; "Priority block" makes it mandatory again. On a block with several abilities, "Fixed step" and "Optional step" say which one is kept. Works from any step type, as one undo step (`rotation_builder_ui.html :: vizMapApplyCommand` "type", `changeStepType(idx, newType, optional)`).
- **Tests:** `tests/test_optional_priority_block.py` (21, +2). Checked in the browser: on, off, undo, and an optional step turned into an optional block. No engine or combat-math change.
- **Web release:** `dist/` was rebuilt in commit `bad95c1` with the first version of the feature; this map change is not in it yet.

## 2026-12-24 - Rotation Renderer: an icon that fails to download is retried
- **Problem (user report):** Affliction showed the "PRIORITY" fallback badge instead of its icon. The catalog entry and `lifedrain.png` are correct, locally and on the live site. `loadImageCached` cached a failed download, so one network error kept the badge until the page was reloaded. That this is what the reporter hit is inferred, not confirmed.
- **Fix (`tools/rotation_chart_ui.html :: loadImageCached`):** a failed icon is retried twice (after 250 and 750 ms) and failures are no longer cached, so later renders try again (one try each).
- **Tests:** `tests/test_mobile_ui.py` covers the page's layout only; the retry was checked in the browser with simulated failures. No engine or combat-math change. `dist/` was rebuilt (live only).

## 2026-12-24 - A cast bar's cooldown starts when the bar finishes [log]
- **Problem (Discord report, confirmed by the user in game):** the sim let Ambush come back 5 GCDs after the last one at 3 Relentless Ambush stacks. Cooldowns started at the press. That code dates from the first commit, when every cast was instant, and was not moved when cast bars were added; no test or decision was recorded.
- **Evidence:** user's Marksmanship dummy log, 2026-12-24, 20 gaps at 3 stacks (7.0 s cooldown): the shortest is 7.01 s from the finished bar to the next press, 8.61 s from press to press. An Ambush cancelled mid-bar was pressed again 0.9 s later, so a cancelled cast spends no cooldown.
- **Fix:** `src/swtorsim/abilities.py :: Ability.apply_cooldown_locks` no longer sets the cooldown of a timed cast; the new `Ability.start_cooldown` is called by `src/swtorsim/events.py :: CastFinishEvent`, before the entry effects and post-activate [choice]. The GCD still starts at the press. Instants, casts made instant, channels and charge abilities are unchanged. Measured on Ambush only; applied to every timed cast.
- **DPS, 8 paired seeds, up to 300 s:** Marksmanship 52252 -> 47125 (-9.8%), Lightning 53732 -> 51717 (-3.8%), Madness 54033 -> 53507 (-1.0%), Corruption 19071 -> 18996 and Bodyguard 17556 -> 17548 (noise), Engineering and Arsenal identical. The other presets cast no such ability; Shieldtech has no rotation file and was not run.
- **Tests:** `tests/test_cast_cooldown_start.py` (5). Full suite: 1186 tests, no new failures; 39 fail or error, all of which also did before the change. Traced debug engine regenerated. Docs: `docs/engine_mechanics.md` 6.5. `dist/` was rebuilt the same day and includes this fix.

## 2026-12-24 - Marksmanship preset uses the "Baby's First Marksmanship" priority rotation
- **Change (user request):** `data/rotations/sniper/marksmanship/Marksmanship_Rotation.json` is now the guide's priority list (precast Ambush, then Corrosive Dart if absent, Penetrating Blasts, Ambush, Takedown, Followthrough, Snipe, Rifle Shot; Double Tap Target, Sniper Volley and Adrenaline Probe woven in). The old fixed loop was timed for the wrong Ambush cooldown. The guide's Critical Adrenal is left out because run configs cannot equip one. In `data/run_config/Marksmanship.json` the level 23 talent is now Relentless Ambush (was Targeted Ambush); gear, stats and the other talents are unchanged.
- **DPS, 20 seeds, up to 300 s, after the cooldown fix:** 47143 -> 51184 with the rotation, 51918 with Relentless Ambush as well (+10.1%). The guide's own gear and talents reach 52795.
- **Tests:** full suite, no new failures. `test_sniper_has_casts_and_channels_with_ticks`, which failed on the old rotation, passes. The `dist/` build of 15:22 that day predates this change.

## 2026-12-24 - A channel recast into itself runs its full length; switch for the early end [log]
- **Problem (Discord question):** under Polarity Shift the sim recast Maddening Torrent (1.576 s, 1.6 s on steps) every 1.5 s. The early end was applied to every GCD press; its evidence never separated the same ability from another one.
- **Evidence:** 128 raw logs, presses right at a channel's last tick: early end in 35% of 2,837 casts for another ability, 1% of 2,227 for the same channel (`docs/frame_timing_evidence.md` 8.4).
- **Fix:** a recast of the running channel never ends it early, with no switch (`src/swtorsim/rotation.py :: recast_waits_for_end`, used by `early_end_open`, `next_clip_wake` and, so a lower option does not take the press, `_hold_for_recast` in priority blocks). A step's own clip policy is unchanged.
- **Added (user request, 2026-12-25)** run config `enable_channel_early_end` (default `true`) and the simulator page toggle "Early Channel End (0.1 s)": off = no other ability ends a channel early either. It replaces a same-day switch for the same-channel recast that was never committed.
- **DPS of the fix, 24 paired seeds, up to 300 s:** Madness 54249 -> 53213 (-1.90% +/- 0.29). The other 22 presets that can run are identical on 2 seeds; Shieldtech has no rotation file. The Madness opener's wait for Demolish drops from 1.2 s to 0.8 s.
- **DPS of turning the switch off:** Darkness +0.45% +/- 0.13 (96 paired seeds), Corruption -0.50% +/- 0.12 (120). Darkness gains because with the switch on the priority list picks 0.1 s before Depredating Volts ends, when Execution is often 0.1 s from ready: Execution follows Volts 4.2 times a fight with it on, 8.1 with it off. With 12-20 seeds, Marksmanship, Madness, Arsenal, Bodyguard, Engineering, Innovative Ordnance and Virulence change by less than two standard errors; the other 14 are identical on 2 seeds.
- **Tests:** `tests/test_channel_early_end.py` (9). Full suite: no new failures caused by it. Five tests in `test_channel_effect_ticks.py` and `test_channel_time_limit.py` pass only if an earlier test left the range at 4 m; at the default 30 m Shock, Force Choke and Force Stasis are out of range. `dist/` not rebuilt.

## 2026-12-24 - Ravage's hits are direct melee hits, not damage over time [log]
- **Problem (user question):** Ravage never applied Deadly Saber's bleed. Its hits sit on the ticks of an instant ability's effect, and `events.py :: DotTick` marks everything it runs `is_periodic`, so the hits got `weapon_mode` 0 and every melee hit trigger refused them. Mad Dash, Blade Barrage and Blade Blitz had the same fault; a scan of the live data found no others.
- **Evidence:** 157 raw logs with Deadly Saber. Ravage cast with a charge up and none used in the second before: 1 charge used in 2,332 of 2,509 casts, 0 in 175, 2 in 2. Mad Dash: 1 in 53 of 60. Why the others used none was not checked.
- **Fix:** `src/swtorsim/abilities.py :: handle_damage_action` ignores the tick's `is_periodic` for weapon hits (`hand` in the action) unless the effect is tagged as periodic damage. Force / Tech ticks and tagged DoTs are unchanged. No combat-math change.
- **DPS, up to 300 s:** Annihilation 52730 -> 52865 (+0.26%, 8 paired seeds). Carnage, Fury, Rage, Vengeance and Immortal identical on 8 seeds, the other presets on 1; Shieldtech has no rotation file and was not run.
- **Tests:** `tests/test_deadly_saber.py` (3 new). Full suite: 1214 tests, no new failures; 38 fail or error, all of which also did before. Traced debug engine regenerated. Docs: `docs/engine_mechanics.md` 7.5. `dist/` not rebuilt.

## 2026-12-24 - An unlocked ability can be cast 0.2 s later [log]
- **Problem (Discord report on Followthrough after Penetrating Blasts, then the user's tests):** the sim cast an ability at the very moment something unlocked it.
- **Rule:** gaining the buff an ability needs always costs 0.2 s. A cooldown reset costs it only after the GCD and any cast bar have ended. A first version the same day gave no delay to buffs gained by then; the user's openers disproved it.
- **Evidence:** the user's Marksmanship, Annihilation and Virulence dummy logs and older raw logs, e.g. Ambush into Followthrough within 0.05 s in 0 of 2,099 casts with the buff missing, in 71% of 104 with only the cooldown reset. All of it: `docs/unlock_delay_case.md`.
- **Added** `src/swtorsim/unlocks.py` and run config `unlock_delay` (default 0.2 s, 0 = off; simulator page "Unlock Delay"). No ability is named. Hooks: `abilities.py :: handle_cooldown_modification, Ability.can_cast`, `entities.py :: Entity.apply_effect`, `events.py :: CastFinishEvent`, `rotation.py :: OptionalAbilityStep`. Rules: `docs/engine_mechanics.md` 6.7.
- **DPS, 80 paired seeds, up to 300 s:** Marksmanship -0.38% +/- 0.21, Vengeance -0.09% +/- 0.05, Deception +0.10% +/- 0.24. The other 20 presets that can run are identical on 2 seeds; Shieldtech has no rotation file.
- **Audit:** 69 fights, 23 presets: all 454 unlocks that should wait did (`docs/unlock_delay_case.md` 9).
- **Tests:** `tests/test_unlock_delay.py` (18); `tests/test_post_activate_before_instant_hits.py` now skips the wait in its set-up. Full suite: 1232 tests, 32 fail or error, the same 32 as with the committed code. Debug engine regenerated. `dist/` not rebuilt.

## 2026-12-25 - Documentation pilot: plain comments and a findings file (channels, cast bars, unlocks)
- **Why (user request):** the code was getting hard to follow. Comments mixed the rule, the log counts, the exceptions and the history, and the same evidence stood in up to three files.
- **Added** `docs/findings.md` (14 rules, each with its test, result and how sure we are) and `docs/start_here.md` (one ability followed through the engine, plus a word list).
- **Changed:** comments and docstrings for channel, cast bar and unlock timing in `events.py`, `abilities.py`, `rotation.py`, `unlocks.py`, `settings.py` and `entities.py` now say what the code does and why, and point to a finding ID. `docs/engine_mechanics.md` 6.5 to 6.7 keeps every rule in short sentences; its evidence moved to the findings.
- **Corrected:** a comment in `events.py` marked it as measured that cooldowns count from a channel's normal end after an early end. That is an assumption (CHANNEL-4). The evidence for adding a cast-speed bonus to Alacrity is weaker than noted (CAST-3; `TODO.md`).
- **No behavior change:** all 46 engine files are identical to before once comments and docstrings are removed. Traced debug engine regenerated (only its fingerprint changed). `dist/` not rebuilt.
- **Outer folder:** the October copies of `AGENTS.md`, `ENGINE_RULES.md`, `ARCHITECTURE.md` and `TODO.md` next to the repo are now short pointers to the real files.

## 2026-12-25 - Node viewer, raid bosses: every part of an attack has its own row, and enemies from their own lists
- **Problem (user report):** Shadow Mass was hidden inside Lady Dominique's Energized Shot, and 465 of 1,179 attacks said "enemy not known".
- **Rows:** a part of an attack that has its own name, or hits in another way, is its own row ("Part of ..."). The names are the ones combat logs use. No attack is named in the code (`viewer_bosses.py :: attack_parts`). 1,179 rows became 1,388; 286 have their own name.
- **Enemies:** the page read only the attack list of an NPC's class (`npcClassPackage`), not the NPC's own (`npcAbilityPackages`). It now reads both and follows attacks that set off others, if the same enemy casts them (`fired_by`, `casters_of`). Unknown: 465 -> 195 rows.
- **An NPC belongs to the fight of its own folder** before the one its attacks come from, so adds that borrow attacks stay in their fight.
- **Check against 704 raw logs (not used by the page):** of the 596 rows that can be compared by name, 583 name an enemy of the same type as the one seen in the logs. Attacks fired "from the target" were left out because only 1 of 6 matched.
- **Tests:** `tests/test_node_viewer.py` (47).

## 2026-12-25 - Node viewer, raid bosses: no more "Hit strength"; raid modes from the files
- **Removed (user request):** the "Hit strength" column with its explanation and code. It compared attacks by their stored damage share, but stayed far off for a number of attacks even with the bosses' own damage passives counted. Attacks are now sorted by name within their group.
- **Raid modes:** "Not in story mode" replaces "Only in difficulty 2, 4". Which modes a raid has comes first from its achievement texts, since 2026-12-26 from the raid entry. Which enemy is in which mode comes from `spnDifficultyLevelFlags`.
- **Tests:** `tests/test_node_viewer.py` (48).

## 2026-12-25 - Node viewer, raid bosses: damage an enemy does only to itself is no attack
- **Problem (user report):** The Pack Leader listed an unnamed "Passive" of the Stampeding Bull. It is "god" damage the bull does to itself when Red's Acidic Jet hits it.
- **Fix:** an effect of a passive is left out if its damage can only land on its owner, by its targets and triggers (`viewer_bosses.py :: reaches_others`). Passives that another ability sets off stay, since they can sit on a player. 1,388 rows became 1,367.
- **Check:** none of them hits a player in 704 raw logs. Rows without a stored amount are not left out as such: nine of them do hit players there.
- **Tests:** `tests/test_node_viewer.py` (49).

## 2026-12-25 - Node viewer, raid bosses: no test entries of the makers
- **User request:** entries such as "Test 25 Health" (Vunsilla Akossa) are gone.
- **Rule:** an ability no enemy uses is left out if a folder or its name starts with test or debug, or if it is a dev tool (`viewer_bosses.py :: is_leftover`). 1,367 rows became 1,360.
- **Check with 704 raw logs:** the word alone is not enough. Kenox Oro's `freeze_tag_cast_test` hits players (393 times) although `freeze_tag_cast` exists too, and so does the Huntmaster's `flying_fortress_wip` (419). Both stay.
- **Tests:** `tests/test_node_viewer.py` (50).

## 2026-12-25 - Node viewer, raid bosses: compact table and a collapsible boss list
- **Why (user picked these from proposals):** on a 1600 px window only 3 of Darkness's 7 cooldowns and about 8 of Lady Dominique's 29 attacks were visible.
- **Marks instead of text:** a check for the whole hit, else one mark for each effect with its size and kind (`30% DR`), `?` for not known, a dash for nothing. A click opens a small box about that one cooldown against that one attack. A first version opened a row with every cooldown, which was not intuitive (user).
- **Several effects:** Mass Mind Control's 30% damage reduction and its 60% against area attacks are two marks, and the box says what the second needs. The same for every ability with more than one effect.
- **Healing** does not depend on the attack, so it has its own line above the table. A cooldown that only heals has no column.
- **Conditional answers are dashed**, such as Force Cloak, which only resists with Shroud of Madness.
- **Boss list:** an open fight gets the full width, with a boss menu. "All bosses" shows the list again (`&list=1`).
- **Phones:** "How it hits" and the attack's cooldown move into the box, so the marks fit.
- Page only (`tools/node_viewer_ui.html`); rules and data are unchanged.

## 2026-12-25 - Node viewer, raid bosses: a simple view in plain words
- **Added (user request):** a Cards / Table switch (`&view=simple` and `&view=detailed` in the address). Table is the view as before. Cards is the first view for new readers; the page remembers the last choice and the last class.
- **Cards (layout by the user):** a list of raids, each opens its bosses as a dropdown, and the answers for the chosen boss are under it. The class is a dropdown of its own, by faction, then tanks, damage dealers and healers. A first version asked for class, raid and boss in three steps.
- **Answers:** one card for each attack: what stops it, what helps, what does nothing. "What is each ability good for?" turns it around.
- **"What hit me?" search:** finds an attack of any boss by name and points out its card. Reading all fights takes minutes, so a second process does it once in the background, at low priority, and saves the names in `data/extractor/viewer/<env>_attacks.json` (git-ignored; `src/extractor/viewer_attacks.py`, `/api/attacks`). The search works with what is there so far. A new database or a change to the rules starts the list over.
- **Same data:** both views read the same answers (`sayAnswer` and `marksOf`). For all 48 disciplines on two bosses, 19,502 answers, they agree.
- **Corrected in both views:** an effect that ends before the ability does says so, and no longer hides the rest. Saber Ward was a plain check, but avoids everything only for 2 of its 12 seconds (Blade Turning); then it is 50% defense.
- Rules and data are unchanged. Tests: `tests/test_node_viewer.py` (53).

## 2026-12-26 - Node viewer, raid bosses: Colossal Monolith, Xenoanalyst II and The Eyeless
- **Problem (user report):** three single-boss raids were missing. The page only looked in the raid folders; these bosses are stored under events and a daily area.
- **Fix:** the bosses come from the game's own raid list (`phsRaidBossInfoList`). If no raid folder has one, its own NPC folder is used (`viewer_bosses.py :: lair_folder`).
- **Operation names:** a single-boss raid shows its name (`phsRaidNameLocId`), such as "Colossal Monolith (Heart of Ruin)".
- **Raid modes** come from the raid entry (`phsRaidSupportedDifficultiesMask`, `phsRaidNightmareModeDisabled`) instead of achievement texts. The Eternity Vault and Karagga's Palace have master mode switched off there, so their attacks no longer say "Not in master mode".
- **Also fixed:** folders misspelled `difficulity_1` count as a difficulty, so Operator IX's Data Disk is 2 rows, not 8.
- **Check:** the other 1,352 rows are the same as before, apart from the modes. Tests: `tests/test_node_viewer.py` (53).

## 2026-12-26 - Node viewer, raid bosses: Hateful Entity and other bosses stored with the trash; "Lair Bosses"
- **Added (user request for the Hateful Entity), by one rule:** a named NPC of raid boss rank with an attack in a trash folder has a fight too (`viewer_bosses.py :: hidden_folder`, `ViewerData._raid_fights`). That brings the Hateful Entity and Operations Chief (Scum and Villainy), the Dreadful Entity (Terror From Beyond) and the Scyvan Matriarch (Gods from the Machine). 75 fights.
- **Operations Chief is in the game's raid list** and was missing until now. Of the 71 bosses listed there, only the Ancient Pylons have no fight: a puzzle without a boss.
- **The enemies a raid lists always count.** So the Eternity Vault's council fight has its name, "Vault of the Infernal Council".
- **Renamed:** "Single-boss raids" is now "Lair Bosses".
- **Tests:** `tests/test_node_viewer.py` (54).

## 2026-12-26 - Node viewer, raid bosses: only the table, with the boss list always on the left
- **Removed (user request):** the Cards view with its switch and "What is each ability good for?". The table is the only view again. Old links with `&view=`, `&by=` or `&list=` still open the fight.
- **Boss list:** always on the left, narrow, one raid open at a time. It replaces "All bosses" and the boss menu above the table. All of Darkness's 7 cooldowns still fit next to it at 1600 px.
- **Kept from Cards:** the class dropdown by faction, then tanks, DPS and healers, and the "What hit me?" search, which now marks the row in the table. Both are there before a boss is picked too.
- Page only (`tools/node_viewer_ui.html`); rules and data are unchanged.

## 2026-12-26 - Node viewer, raid bosses: cooldowns that make the boss deal less damage
- **Problem (user report):** Deflection (Darkness) did not show its 15% less damage from the boss. It is in the passive Mounting Darkness, as a debuff on enemies within 8 m (`stat_cbt_damage_dealt_scale_channel_force/tech_modifier_percentage`). The page knew no such kind.
- **Fix:** a debuff that lowers the damage an enemy deals counts as protection, for the kinds of attack it names (`viewer_bosses.py :: _protection`, kind `weaken`). It shows as "-15% boss dmg" on Force and tech attacks.
- **Also there now, for tanks only:** Awe and Intimidating Roar (15% melee and ranged, under a condition). The 5% debuffs of normal attacks (Wither, Slow Time and others) were listed for a short time and are out again (see below).
- **Check with 704 raw logs:** these debuffs land on raid bosses (Mounting Darkness 1,293 times). The damage debuffs of stuns and sleeps (Electrocute, Force Stun, Mind Trap, Sleep Dart) never do, and the page does not list them.
- **Tests:** `tests/test_node_viewer.py` (55).

## 2026-12-26 - Node viewer, raid bosses: what starts when an effect ends
- **Problem (user question):** Wither was listed for Darkness, Discharge was not. Its "Unsteady" (5% less melee and ranged accuracy, 45 s) starts when a 0.3 s effect ends, and the page did not follow that.
- **Fix:** what an effect starts when it ends or its time is up counts too (`viewer_bosses.py :: protections`, `_AT_THE_END`). If that is a second or more after you press the ability, the page says "once it ends", and it does not count for how long the ability lasts.
- **Boss immunity:** an effect with a tag from the game's `boss_immunity` (stun, sleep, blind, root, snare...) never lands on a raid boss, nor what follows from it. So Flash Bang's accuracy debuff is not listed.
- **New:** Shield Probe and Defense Screen (15% damage reduction or a heal), Reactive Shield, Energy Shield, Energy Yield and Infused Kolto Packs (heals), Force Barrier (absorb).
- **Left out again (user: "a bit too far")**, by two rules (`viewer_bosses.py :: worth_listing`): debuffs on the boss under 10%, which come with a tank's normal attacks (Discharge, Force Breach, Wither, Slow Time, Crushing Blow, Guardian Slash, Heavy Flamethrower, Pulse Cannon), and abilities you cannot use in combat (`is_not_in_combat`: Stealth).
- **Tests:** `tests/test_node_viewer.py` (57).

## 2026-12-26 - Node viewer, raid bosses: implants and tacticals that protect when you use an ability
- **Problem (user report):** Energy Yield did not show the shield of the Supercommando implant. Gear was not counted.
- **Fix:** what an implant or tactical adds when you use an ability counts like a talent's, as "only with <item>" (`ViewerData._cooldowns`). Not if it is under 10% [choice], such as Hord's Makashi Strike.
- **New:** Supercommando on Energy, Thermal and Power Yield, Infused Kolto Packs, Balmorran Advanced Weaponry and Durasteel Armor. Not Hotswap: its 50% damage reduction goes to the ally you guard (`trigger_target`).
- **"Huge absorb":** Supercommando stores 21 times the standard health, every other shield less than 1. No number is shown: 21 x 19,335 is 407,000, but 603 uses in 40 raw logs absorbed up to 769,000 in 3 s (other shields included) **[log]**.
- **What a passive gives to the target of an ability is not yours:** small extras of heals (Cure, Toxin Scan, Expunge, Bacta Infusion...) are gone from the minor effects of healers.
- **Tests:** `tests/test_node_viewer.py` (60).

## 2026-12-26 - Node viewer, raid bosses: conditions stand out; a switch for gear on DPS specs
- **User request:** most DPS do not wear defensive implants or tacticals. On DPS specs, what only works with one is hidden until "Show what needs an implant or tactical" is ticked (`&gear=1`, `/api/boss?gear=0`). The box only appears on the 10 specs that have such an ability (Supercommando, Specialist Package, A Healing Hand). Tanks and healers see it as before.
- **Details box:** the condition of an effect ("Only with ...") is highlighted.
- A discipline's cooldowns are worked out once and kept, not again for every boss.
- **Tests:** `tests/test_node_viewer.py` (60).

## 2026-12-26 - Cooldown conditions: a ready ability has 0 seconds left
- **Problem:** the remaining cooldown went below 0 once an ability was ready, so `ability_cooldown` with `eq` 0 was almost never true.
- **Fix [choice]:** `requirements.py :: remaining_ability_cooldown` stops at 0, so `eq` 0 means ready. `lt` 0 is now never true and `gte` 0 always is; no saved rotation uses either.
- **Tests:** `tests/test_rule_comparisons.py :: ReadyAbilityCooldownTests`.

## 2026-12-26 - Node viewer, raid bosses: it is clear which effect a condition belongs to, and what the condition is
- **Problem (user report):** in the details box the condition stood between two effects, and often only said "a condition not worked out here".
- **Box:** each effect with a condition has its own dashed frame, with "Only with ..." as its heading. Effects without one say "Always" when the box has both.
- **Conditions in words, by rule** (`_condition_needs`, `_tag_needs`): health limits, distance, stacks, and conditions that ask for a tag. A tag is answered by which player ability, passive or gear gives it (`tag_givers`) **[data]**.
- **Now without any condition:** Awe and Intimidating Roar (they only skip enemies put to sleep, which bosses cannot be), Ballistic Shield and Scrambling Field (you stand in them), Explosive Fuel and Battle Focus beyond Specialist Package.
- **Gone:** Specialist Package's 10% for Shield Tech and Shield Specialist: it asks that you do not have their Ion Gas Cylinder / Ion Cell.
- **Health limits that a talent moves** read "at 35% health or less (60% with Kolto Surge)".
- **Still "under a condition the game files do not explain":** a tag that no player ability gives, or a resource (Saber Reflect's heal and small effects of Force Barrier, Heat Blast, Energy Blast, Innervate, Healing Trance).
- **Tests:** `tests/test_node_viewer.py` (62).

## 2026-12-26 - Node viewer, raid bosses: armor counts, and the page explains itself
- **Problem (user report):** Energy Yield's armor was missing. `STAT_rtg_armor` was not a protection the page knew.
- **Armor, by rule:** more armor on yourself is listed ("40%×5 armor": 40% for each of up to 5 stacks) and works on kinetic, energy and weapon damage only. It adds this to Energy Yield, Thermal Yield, Power Yield, Infused Kolto Packs, Durasteel Armor and Balmorran Advanced Weaponry, and to nothing else.
- **Weapon damage is kinetic or energy [log]:** 58,008 of 58,142 hits by weapon attacks of raid enemies, in 90 logs. The other 134 are all named Hurl. So a protection against both now counts for weapon attacks instead of "not known".
- **Lessons:** the details box says in one line what that kind of protection does, and why it works or not. How an attack hits can be clicked, and a line above the table counts the attacks of each kind (rows, not how often or how hard they hit). Each opens a short explanation.
- **Fix:** a cooldown that only heals against "god" damage now says why the rest of it does nothing.
- **Tests:** `tests/test_node_viewer.py` (63).

## 2026-12-26 - Node viewer, raid bosses: damage reduction and damage taken are two things
- **Problem (user report):** both were shown as "DR". The files keep them apart: `STAT_cbt_damage_reduction_*` and `STAT_cbt_damage_received_modifier_percentage` (also its form for area attacks).
- **Page:** real damage reduction stays "25% DR". The others are now "-40% dmg taken" and "-60% area taken"; "area DR" is gone. The click box explains the difference, and armor as damage reduction against kinetic, energy and weapon damage.
- **Checked in the logs [log]:** same enemy attack on the same player with and without the cooldown, unshielded normal hits, median of the ratios. Damage reduction adds to what you have: Overcharge Saber's 25% leaves 56% of kinetic/energy hits (191 comparisons) and 63% of internal/elemental ones (95), not 75%. Damage taken multiplies what is left, the same for every type: Ballistic Shield and Scrambling Field leave 80%, Invincible 60%, Force Camouflage about 50%.
- **Tests:** `tests/test_node_viewer.py` (63).

## 2026-12-26 - Stat estimator: raid loadout isolation, hidden-gear guards, and variable-ability / timing skill-tree inference
- **Multi-player raid loadout isolation (`tools/estimate_stats.py :: parse_raw_txt_log`, `build_engine_context`):** added `ParsedFight.own_observed_debuffs` (debuffs applied by `src_name == player_name` in raw `.txt` logs) so tactical, implant, and skill-tree ownership never inherits raid teammates' boss debuffs (e.g. `Player 18` no longer inherits `Orkip`'s `Traumatizer` debuff, and `Player 1` gets their true Tier 39 `Primed Rail Shot` instead of `Player 19`'s `Mandalorian Warhead`), while keeping `target_debuffs` / `observed_debuffs` global for boss mitigation and conditionals.
- **Pure-hidden passive gear guard & slot caps (`build_engine_context`):** purely hidden `entry=True` passive blueprints (e.g. `Berserker's Package`, whose internal blueprint `name` is `"Berserk"`) no longer string-match baseline abilities, generic baseline effect names are excluded from gear matching, physical slot limits (`<= 1` tactical, `<= 2` legendary implants) are enforced, and `_fqn_name_in_observed` now follows `_referenced_ability_fqns` transitively (catching `Residual Globules -> Residual Globule`).
- **Pre-pull & cast-consumed proc carryover (`parse_raw_txt_log`, `evaluate_hit_modifiers`):** carries truly permanent buffs (stims, class buffs, stances/cells/forms, `Guard`/`Protected`) across prior `ExitCombat`/`Death` boundaries before `pre_start`, seeds active pre-pull buffs into `observed_buffs` at fight start, carries `AbilityActivate`-consumed procs (`RemoveEffect` within `<= 10ms` of `AbilityActivate`, e.g. `Energize` on `Shock`) onto the hit landing `<= 1.2s` later, and skips re-attaching permanent `_base_player_effect_names` in `evaluate_hit_modifiers` (preventing double-application of stances like `Dark Charge`).
- **Post-Stage-1 skill-tree inference & BD multiplier plausibility (`_infer_invisible_tree_choices`, `_measure_bonus_damage_multiplier`):** added Channel A3 (`variable_ability_crit_damage_residual`, catching `>= +15%` crit-damage passives on variable-damage abilities across both normal crits and autocrit supercrits, e.g. Darkness `T27 Energized Shock` on `Orkip` `2.363x vs 2.357x`), added Channel D (`tick_interval_compression` for `stat 67` `<= -50%` passives like Hatred `T39 Eradication Ray`), and tightened `_measure_bonus_damage_multiplier` ceiling from `engine_mult + 0.12` to `engine_mult + 0.065` (excluding Attack Adrenal hits) so unseen `>= 7%` raid multipliers fall back to `engine_mult`.
- **Tests:** `tests/test_estimate_stats.py` (55/55 passing, including 5 new tests for raid isolation, hidden-gear collisions, pre-pull carryover, `Energize`/`Energized Shock` inference, and transitive sub-ability + tick-compression inference).

## 2026-12-26 - Node viewer, raid bosses: how much smaller a hit gets, to compare DR, damage taken and armor
- **User request:** good information on how effective the three are against each other.
- **Click box:** says how much smaller the hit gets. Damage reduction adds to what you have: amount / (100 - your DR). Damage taken: its own number. Armor: 35% at 5 stacks of a Yield (+200% armor), 40% at 6, measured in the logs **[log]**, only for kinetic and energy hits. It never says how hard a boss hits.
- **"Your DR":** two fields next to the class menu, kept per role in the browser. Empty means typical for the role **[choice]**, in % against kinetic and energy / internal and elemental: tanks 45 / 30, healers 35 / 20, DPS 30 / 20. Rounded from 100 raid logs: how much a cooldown with a known DR made the same attack smaller gives the DR before it (tanks 44 / 32, healers 33 / 18, DPS 28-37 / 16-23). Healers are only Bodyguard and Combat Medic; Juggernaut and Guardian tanks were not measured.
- **Stack limits, by rule:** passives that raise one count (meta stat 61). Thermal Screen: Heat Screen up to 6. A talent is named: Thermal Yield "up to 5 (6 with Boiling Point)", Durasteel Armor with Reactive Plating.
- **Tests:** `tests/test_node_viewer.py` (64).

## 2026-12-26 - Node viewer, raid bosses: averages for defense and shields, amounts for bubbles
- **User request:** the same kind of estimate for shield chance, shield absorption and defense, and for bubbles the amount, on click.
- **Defense and resist:** "On average: with a typical 40% defense, about 83% less damage". A hit is avoided or lands in full, so this is an average. The amount adds to what you have **[log]**: Deflection 44% -> 89% avoided, Explosive Fuel 34% -> 69% (melee, ranged) and 0% -> 38% (Force, tech).
- **Shields (tanks only):** average from shield chance times absorption. **[log]** a shielded hit is about 0.51 of the same attack unshielded, and 0.25 with Recklessness, so absorption adds too.
- **Bubbles:** share of standard health (19,335 at level 80) plus coefficient times bonus healing. **[log]** Static Barrier, Shield Probe and Energy Redoubt all fit the same bonus healing of about 9,700 for DPS. Healers' and the tank's Sonic Barrier are larger in the logs, so the text says talents can raise it. Force Barrier shows its range over the stacks.
- **"Your stats":** a menu with damage reduction, defense, resist, shield and bonus healing, kept per role in the browser; replaces the two "Your DR" fields. Typical values **[choice]**, rounded from raid logs without cooldowns.
- **No number:** a less accurate boss, a boss that deals less damage (its own number says it), heals.
- **Tests:** `tests/test_node_viewer.py` (65).

## 2026-12-26 - Rotation: an unusable optional step no longer delays the off-GCD press behind it
- **User request:** fix this in the simulator for every rotation, not in one rotation file.
- **Problem:** the early press (0.1 s before the GCD ends) only looked at the current step. An optional step in front that uses the GCD (Phantom Stride before Recklessness) hid the off-GCD step behind it. That step was then cast at the GCD end, so its cooldown also started 0.1 s late.
- **Fix (`rotation.py :: Rotation._evaluate_early`):** before the GCD ends, the rotation looks past optional steps and optional blocks that won't be cast when it ends, and casts the first off-GCD ability behind them. A step that will be cast keeps its place. It names no abilities. The steps it looked past are skipped **[choice]**, so an early buff can't unlock a step in front of it. Details: `docs/engine_mechanics.md` 5.1 and 5.2.
- **Check:** a Hatred rotation with that step order, 9 fights at 1.4 s GCD, same seeds: Recklessness presses at the GCD end that Phantom Stride or a running cooldown doesn't explain fell from 48 to 6. One fight each of the standard run configs: only Corruption, Annihilation and Carnage change. Over 8 fights each: +141 +- 220, +80 +- 113 and +43 +- 92 DPS, so no clear change.
- **Tests:** `tests/test_early_press_lookahead.py` (10, new); `tests/test_optional_priority_block.py` (one test expected the old behavior).

## 2026-12-26 - Node viewer, raid bosses: Supercommando is a "huge shield" without a number
- **User report:** it shields a lot more than the 410,000 the click box said.
- **Cause:** the new bubble estimate also ran for it (21.03 x 19,335 = 407,000), although an earlier entry had left the number out for this reason.
- **Fix, by rule:** a shield that stores at least `HUGE` (10) times the standard health gets no size. The mark and the click box say "huge shield" instead of "huge absorb".
- **[log]** 1,072 uses in 73 logs: 83 absorbed more than 407,000, up to 988,861, and none was clearly used up. How the game turns 21.03 into an amount is not known.
- **[data]** The lowest and highest item level of the implant (147 and 190) use the same shield ability, which has no rating or bonus healing part.
- **Tests:** `tests/test_node_viewer.py` (65).

## 2026-12-26 - Node viewer, raid bosses: shield sizes from the healing table, Supercommando has a number again
- **User request:** use the healing table instead of the damage table for shields, and show real numbers again. Replaces the "without a number" part of the "huge shield" entry.
- **Change:** a shield absorbs its share of the standard healing (`cbtStandardHealing`, 77,045 at level 80) plus coefficient times bonus healing. Before, it used the value of the damage table (19,335).
- **Supercommando:** 21.03 x 77,045 = about 1,620,000. **[log]** This fits what the damage table could not: 1,072 uses absorbed up to 988,861 and none was clearly used up. No log confirms the full size.
- **Other shields:** they store 20 times their share as coefficient, so logs cannot tell the two tables apart; the matching bonus healing is 6,800 instead of 9,700. **[log]** Shield Probe 6,775, Energy Redoubt 6,853, Force Armor 6,952. The typical value in "Your stats" is now 6,800 **[choice]**. Their sizes barely change.
- **Not touched:** the simulator's own formulas.
- **Tests:** `tests/test_node_viewer.py` (65).

## 2026-12-26 - Node viewer, raid bosses: the marks show how much a shield absorbs
- **User request:** write the number instead of "huge shield": at most three digits, "k" for thousands and "M" for millions.
- **Marks:** "1.62M absorb", "28.5k absorb". The click box writes them the same way, with "28.5k to 114k" for Force Barrier, by stacks; its mark stays the check because it also avoids the whole hit. "Huge shield" and its limit `HUGE` are gone.
- **Bonus healing:** the sizes use the number in "Your stats"; the table is drawn again when you change it and close the menu.
- **Tests:** `tests/test_node_viewer.py` (65).

## 2026-12-26 - Node viewer, raid bosses: shield sizes for level 85
- **User report:** everything is level 85. The shield sizes used the healing table at level 80, so they were too low.
- **Change:** standard healing 140,160 (level 85) instead of 77,045, and a typical bonus healing of 8,400 instead of 6,800 **[choice]**. Supercommando 1.62M -> 2.95M, Shield Probe 34.9k -> 50.5k, Static Barrier 28.5k -> 41.3k. Replaces the numbers of the two entries above.
- **[log]** Used-up shields since 2026-12-18 fit it: the most common sizes give 8,285 (Static Barrier), 8,370 and 8,620 (Energy Redoubt), 8,375 (Sonic Barrier) and 8,577 (Static Barrier, Lightning) bonus healing. Others give 6,700 to 10,000, so gear, buffs and talents matter.
- **Other typical values rechecked in level 85 logs only, unchanged:** damage reduction kinetic and energy / internal and elemental: tanks 46 / 33, healers 30 / no data, DPS 27-34 / 15-40 (few). Defense: Darkness 44, Shield Tech 28, Immortal 20. Shield chance: 56, 43, 24. Not rechecked: armor of the Yields (35% and 40%), too few uses.
- **Tests:** `tests/test_node_viewer.py` (65).

## 2026-12-26 - Node viewer, raid bosses: preset stats per spec
- **User request:** define presets for the numbers behind the estimates; approved per spec instead of per role.
- **Presets (level 85, no cooldowns; DR k/e, DR i/e, defense, resist, shield chance, absorption, bonus healing):** Darkness 45, 33, 45, 2, 46, 37, 7,500. Shield Tech 48, 22, 30, 0, 49, 31, 7,500. Immortal 45, 30, 20, 2, 46, 34, 7,500. Pyrotech 50, 18, other DPS 28, 18, both 25, 1, 8,400. Healers 32, 17, 20, 1, 8,400. The Republic mirrors have the same.
- **Tank shield numbers:** the ratings of the 318 augment builds in "Gearing-table 8.0" (sheet "Tank", given by the user), through the game's level 85 curves, plus permanent passives **[data]** and the basic 5% shield chance and 20% absorption **[choice]**, which are not checked.
- **The rest [log]:** measured in raid logs, mostly level 85. Immortal's damage reduction and defense rest on too little data; the menu says "preset is a guess".
- **Your own numbers** are kept per spec. Numbers entered per role before still count until the field is changed.

## 2026-12-27 - Healing math (plan 13, phase A), not used by the engine yet
- **User request:** start phase A of `docs/feature_plans/13_healing_output.md`.
- **New:** `src/swtorsim/healing_math.py` (`standard_healing`, `bonus_healing`, `healing_multiplier`, `calculate_heal`, `calculate_absorb`). No existing code calls it, so no result changes. The frozen damage formulas are not touched.
- **[log] User tests, level 85:** bonus healing 4,668, Revivification 1,868 on the companion and 1,886 on the player, crits 3,042 and 3,072, Supercommando 2,947,944: all exact.
- **[log] New rules:** every player receives 1.01 times healing, whoever heals; heals stored as a share of max health never crit (0 of 1,903 Thirst for Rage) and ignore their coefficient.
- **[choice], not checked yet:** several healing done bonuses are added; heal crits follow the damage crit rule; absorbs get no healing bonuses.
- **Docs:** `docs/combat_math.md` section 9, `ARCHITECTURE.md`, plan 13.
- **Tests:** `tests/test_healing_math.py` (18). Full suite: 1,346 run; the same 40 fail as before the change (missing fixtures and run configs), plus three that fail at random, two of them checked in a copy without this file (`test_handle_damage_action_resolves_attack_and_spell_types`, `test_cast_activation_lifecycle_and_deferred_damage`).

## 2026-12-27 - Node viewer, raid bosses: "Your stats" takes gear ratings instead of percentages
- **User request:** type gear numbers (rating totals), not the value after calculation; results like the character sheet, without what builds up in a fight; damage reduction worked out if possible. Replaces the percentages and presets of "preset stats per spec". Only the boss page: the simulator is not touched.
- **Fields:** defense, shield and absorption rating (tanks), mastery, power, force/tech power. The menu shows what they give. Percentages typed in before are not used anymore; ratings are kept per spec.
- **Ratings to percent [data]:** the game's curves at level 85 (`modDerivedStatModifiers`), plus what the spec's passives always add (`viewer_bosses.lasting`), plus 10% defense, 5% shield chance and 20% absorption that every character has **[choice]**: those are not in the client files.
- **Damage reduction [data]:** armor of a full set at item rating 380 (`cbtArmorPerLevel`: light 6,742, medium 9,548, heavy 12,733), the spec's armor bonus and passives. Immortal 44 / 16, Shield Tech 43 / 15, Darkness 33 / 12, Mercenary 27 / 10, Sorcerer 17 / 10 (% kinetic and energy / internal and elemental). Raid logs show more because buffs build up there: Shield Tech 48, Darkness 45, Bodyguard 29-33, Annihilation 27 (sheet 22).
- **Armor of the Yields:** now calculated instead of a fixed number from logs. It gives the same: 35% smaller at 5 stacks, 40% at 6.
- **Bonus healing:** 0.14 x mastery + 0.17 x (power + force/tech power) **[choice]**. **[log]** 8,370 for the DPS and healer preset; shields in level 85 logs gave 8,285-8,620.
- **Grey presets [choice]:** tank ratings from the 318 augment builds in "Gearing-table 8.0"; its missing defense rating is added up from the same item rating 380 pieces (1,065 each, 499 for belt and bracers). Tank implants have a bit less. Mastery and power from the simulator's level 85 builds.
- **Tests:** `tests/test_node_viewer.py` (67).

## 2026-12-27 - Node viewer, raid bosses: estimates count abilities that can always be up
- **User request:** Recklessness should assume that Dark Ward is on.
- **Rule for every spec [choice]:** the estimate of a cooldown counts what other abilities add if they last at least as long as their cooldown, need nothing else, are no minor effect and do not build up in stacks. Right now that is Dark Ward and Kinetic Ward (20s, every 15s). An ability never counts itself.
- **Result:** Recklessness 24% less damage on average instead of 17%, "with a typical 61% shield chance (with Dark Ward up)".

## 2026-12-27 - Heals in the engine (plan 13, phase B)
- **User request:** a healing action, simply another type of action like `DamageHit`.
- **New:** `events.py :: HealHit` and `abilities.py :: handle_heal_action`, for every heal in the game data. Heals over time, stacks, delays and crits work as for damage. `metrics.py :: log_heal` counts heals on the ally and on the player apart; neither is part of the damage.
- **Healing run:** `prepare_simulation(healing_target=True)`, off by default, adds one ally (`entities.py :: Ally`). `friendly` casts and areas that ask for a friend land on it. Not in the run config or the website yet.
- **[choice]:** the ally sits at 50% health, the first heal on it starts the fight, healing triggers fire in the order of the damage ones.
- **Known gap:** Roaming Mend and Kolto Shell heal when their target takes damage, and nothing hits the ally, so they heal 0.
- **DPS:** off, all 23 saved configs identical (`tools/dps_baseline.py`; Shieldtech cannot be loaded, as before). On, no difference beyond noise (seven specs, 12 seeds each).
- **Docs:** `docs/engine_mechanics.md`, `docs/combat_math.md`, `ARCHITECTURE.md`, plan 13. The generated debug engine was rebuilt.
- **Tests:** `tests/test_healing_engine.py` (12). Full suite: 1,358 run; the same 40 fail as before, plus the random `test_handle_damage_action_resolves_attack_and_spell_types`.

## 2026-12-27 - `IsEnemy` kept in the extracted data
- **User request:** use the game's own enemy condition instead of a guard in the engine. Only `IsEnemy`; `IsAlive` stays dropped.
- **Extractor:** `effCondition_IsEnemy` is no longer in `DROPPED_CONDITION_TYPES`. Live data extracted again: 262 ability files change, only by 326 `is_enemy` conditions. The 2026-12-23 game patch changed nothing else in the extracted files. PTS data was not extracted again; without the condition it behaves as before.
- **Engine:** `requirements.py :: is_enemy_of`, condition `is_enemy`. The guard that dropped damage on the ally is gone. A debuff starts the fight only on an enemy (`Effect._starts_combat`).
- **Boss page:** `viewer_bosses.py` understands `is_enemy`. In an area (`_in_area`) the condition picks who is hit, so it is always met there; judging it by where the ability is cast lost the protection of Firestorm, Oil Slick, Heavy Flamethrower and their Republic mirrors. Protections of all 1,774 player abilities are the same as before the extraction.
- **Known problem, not changed:** `is_friend` and `is_party_member` name no actor in the data, the engine then asks about the caster, and so they pass on the dummy.
- **DPS:** all 23 saved configs identical. **Tests:** 1,359 run, the same 40 fail as before.

## 2026-12-27 - Stat estimator: engine-backed cast-token / HitGroup carryover, raw-log stack regex, per-caster raid debuffs, and raid inlier solver
- **Engine-backed cast-token & `HitGroup` proc carryover (`tools/estimate_stats.py :: parse_raw_txt_log`, `parse_parsely_html`, `build_engine_context`, `evaluate_hit_modifiers`):** replaced single-hit `.pop()` with per-cast `active_cast_tokens` (`HitRecord.carried_pbuffs`) following `docs/engine_mechanics.md` §6.2.10, §7.5, and §10.5 — multi-hit casts share activate-consumed and Hit-1-consumed procs across all direct hits of that cast until the next `AbilityActivate`, periodic-only DoT ticks (`_periodic_only_names`) strip carried cast buffs, instant pure `on_ability_post_activate` spenders (`_post_activate_strip_buffs`, e.g. `Tactical Advantage` on `Toxic Haze`) strip before Hit 1 while `0s`-cast buffs (`Convection`, `Zeroing Shots`, `Lethal Takedown`) and `on_damage_dealt` removers (`Energize`, `Pulverize`, `Priming Bolts`) apply across the cast, and hidden `on_ability_post_activate` stat-modifier siblings (`_post_activate_called_siblings`, e.g. `Energize -> Energize_3` `+50%` Shock crit dmg under `Recklessness`) are hydrated automatically when `validate_all` passes.
- **Raw `.txt` brace-ID stack regex & per-caster raid debuffs (`parse_raw_txt_log`, `evaluate_hit_modifiers`):** fixed `m_ch` regex to match `(N charges {id})` (previously every raw `.txt` stack count collapsed to `1`, breaking `Juyo Form`, `Greased Lightning`, `Heatstroke`, `Thermal Yield`, `Bleeding (Deadly Saber)`, and `Hungering Blade`); switched `target_debuffs` to per-source `(src_name, debuff)` tracking so same-spec raid teammates never cross-contaminate or prematurely delete each other's per-caster debuffs (`Deathmark`, `Scorch`, `Bleeding (Deadly Saber)`) or shared raid debuffs (`Vulnerable`, `Assailable`, `Sundered`).
- **Stage 2 raid inlier lock & supercrit/adrenal guards (`solve_builds_with_engine`, `estimate_stats`):** excluded `CRITICAL_ADRENAL_NAMES` from baseline crit/supercrit pairs and raw hits, restricted single-ability autocrit buffs (`Charged Gauntlets`, `Energize`) to their target abilities in `sc_pairs`, bounded `sheet_crit_from_supercrit` to `[min_phys_sc, 0.65]`, added raid inlier acceptance (`>= 40%` and `>= 25` hits within `<= 0.8%`), and promoted `<= 0.5%` IR 380 raw-hit Mastery over sub-floor noisy Mastery Surge slopes.
- **Impact on live 8-man raid (`op_log_recent.txt`):** `Player 20` (`no_ir380_match` -> `IR380 med=0.08%`), `Player 18` (`no_ir380_match` -> `IR380 med=0.10% p90=0.50%`, inferring `Berserker's + Force Training`), `Player 4` (`p90=15.02% -> med=0.01% p90=0.02%`, `Mst=24679`), `Player 21` (`no_ir380_match` -> `CustomIR med=0.01%`), `Player 22` (`no_ir380_match` -> `CustomIR med=0.01%`), `Orkip` Marauder (`p90=50.27% -> med=0.00% p90=0.01%`); `Player 3` dummy baseline (`0.18%`) unchanged.
- **Tests:** `tests/test_estimate_stats.py` (57/57 passing, including `test_engine_cast_token_multihit_and_post_activate_rules` and `test_raw_txt_brace_stack_counts_percaster_raid_tdebuffs_and_inlier_solver`).

## 2026-12-27 - Enemy-only abilities cannot be aimed at yourself
- **User request:** use the game's target rule instead of a guard that drops the damage afterwards.
- **Engine (`abilities.py :: Ability.aimed_at_wrong_target`):** `can_cast` and `check_cast_eligibility` refuse an `attackable` ability aimed at the caster or the ally **[data]**. A pre-combat step like that is skipped with the warning "Can only be aimed at an enemy".
- **The guard (`DamageHit.self_hit_dropped`) is removed (user decision).** It replaces the rule of 2026-12-03 ("Pre-combat hits aimed at the player are dropped too"). PTS data was extracted before `target_rule` existed, so an attack aimed at the player there does hit the player; PTS is not used.
- **Live data does not need the guard:** all 688 active player abilities cast at the dummy and at the caster, with and without the ally, on 8 specs, and as pre-combat steps on Pyrotech and Corruption: no hit on its own source. With the new check switched off the same search finds about 2,000.
- **DPS:** all 23 saved configs identical.
- **Tests:** `test_precast.py :: test_precast_aimed_at_self_never_damages_the_player` expects the refusal; new `test_healing_engine.py :: test_enemy_only_abilities_refuse_the_caster_and_the_ally`.

## 2026-12-27 - Leech heals, and a plan for self-healing
- **User request:** check the logs, add leech heals, and make a plan for healing on the caster.
- **New:** `healing_math.py :: calculate_leech`, called by `events.py :: DamageHit.resolve`. One rule for every hit: damage dealt x (`health_steal_percent` + stat 391) x (1 + stat 392). Counts in a healing run only, like all heals. The damage formulas are not touched.
- **[log]** 115 level 85 logs, about 56,000 leeching hits: the shares match the data and talents, no heal is marked as a crit, the 1% of players does not apply, the heal comes before the damage. Details: `docs/combat_math.md` section 9.
- **[log]** Healing received does not change leech (6,320 heals under Invigorated). A shield on the enemy does: the heal is the share of the damage that got through (idea of the user, confirmed on 785 of 830 smaller heals at once). Not needed on the dummy, which has no shield.
- **Healing run, one 100 s fight, self-healing per second:** Hatred 0 -> 11,838, Madness 0 -> 5,740, Annihilation 5,189 -> 11,733.
- **DPS in a healing run, 30 seeds:** Hatred -0.12% +- 0.56%, Madness -0.31% +- 0.51%, Annihilation +0.44% +- 0.37%.
- **Plan:** `docs/feature_plans/14_self_healing.md`, nothing of it built. Self-healing will always be on (user decision).
- **Tests:** 5 new in `test_healing_math.py :: TestLeech`, 3 in `test_healing_engine.py :: TestLeechHit`. Full suite: 1,369 run, no new failures; 32 fail as before (missing fixtures and run configs). **DPS:** all 23 saved configs that run are identical.

## 2026-12-27 - Self-healing counts in every run, editable max health (plan 14, phases A and B)
- **User decisions:** self-healing is always on, without a switch; max health is a value you can change.
- **Engine:** heals and leech on the player no longer need the ally of a healing run (`abilities.py :: handle_heal_action`, `events.py :: DamageHit.resolve`). Heals before the first hit are not counted, and nothing heals while the character is loaded **[choice]**.
- **Max health:** new run config field `player_max_health`, 700,000 by default **[choice]**; before, a healing run used 282,291. On the page: "Your max health" in the engine settings. Geared raiders in level 85 logs have about 640,000 to 790,000, tanks included **[log]**.
- **[log]** Vital Regulators heals 19,579 at 646,193 max health, the same as the formula gives.
- **Not on the page yet:** the healing numbers (plan 14, phases C and D).
- **DPS, 30 seeds, all 23 saved configs that run:** the same seed can give another fight now. Nothing beyond noise except Carnage: +0.27% +- 0.09% on 100 other seeds, because relics can also trigger on Thirst for Rage's heals **[data]**. Fury on the same 100 seeds: +0.13% +- 0.28%.
- **Self-healing per second:** Annihilation 19,119, Hatred 12,750, Virulence 12,385, Engineering 12,212, Madness 5,272, Carnage 5,242, Fury 4,204, Lethality 3,714, Vengeance 2,477, Deception 2,006, Medicine 1,672, Concealment 1,415, the others 0.

## 2026-12-27 - Fix: abilities aimed at a companion landed on the player
- **User question:** is that much self-healing really only self-heals? Annihilation healed too much: in the logs Berserk heals every 2.3-2.5 s, in the sim every 0.9 s.
- **Cause:** Berserk calls its heal once for the party and once for the companion **[data]**, and a target the engine did not know kept the caster.
- **Fix, by rule:** a branch whose only target is a companion does nothing (`_resolve_target_overrides`), 116 branches in the data. It replaces the check for heals alone. Caster and companion together still reach the caster.
- **Result:** Annihilation's Berserk heals once per bleed, every 1.9 s. All other saved configs have identical DPS.
- **Tests:** 2 in `test_healing_engine.py`; full suite 1,377 run, no new failures (32 as before).

## 2026-12-27 - Self-healing in the results and on the page (plan 14, phases C and D)
- **User request:** build both phases, without hiding anything for specs that do not heal themselves.
- **Results (`web_gui.py`):** `self_hps`, `total_self_healing`, `self_healing_breakdown` (`_format_healing_rows`), in BATCH also `self_hps_std_dev`. `metrics.py :: log_heal` stores the kind of heal (`leech`, `max_health`, `heal`). Never part of the damage.
- **Page:** tile *Self-Healing / s*, tab *Healing*, heals in green in the combat log with their own filter. *Critical Hits* in the log still means damage only.
- **Layout:** windows from 901 to 1500 px wide use two rows of small tiles and the short tab names, because a fifth tile and a sixth tab do not fit there.
- **Checked:** TEST and BATCH on the page, phone size, and a browser build in a temporary folder. `dist/` was not rebuilt.
- **DPS:** all 23 saved configs identical. **Tests:** new `test_healing_results.py` (7); full suite 1,385 run, no new failures (32 as before).

## 2026-12-27 - Friend conditions ask about the target
- **Bug:** `is_friend` and `is_party_member` name no actor in the data **[data]**. The engine then asked about the caster, so they always passed, also on the dummy.
- **Fix (`requirements.py :: evaluate_single_extracted_condition`):** both ask about the target, like `is_enemy`. Caster and ally pass, the dummy does not. This closes the known problem in the `IsEnemy` entry of the same day.
- **Effect:** Aegis Shield no longer gives the dummy 10% damage reduction. Volt Rush no longer marks the dummy for its heal; without a friend it gives "Energized Healing" at once, as the data says.
- **Still open:** an area finds one target only, so Volt Rush heals nobody in a healing run: its projectile searches again and finds the dummy.
- **Checked:** DPS and self-healing identical on all 23 saved configs that run; every heal of Corruption, Bodyguard and Medicine on the ally identical.
- **Tests:** new `test_healing_engine.py :: test_friend_conditions_ask_about_the_target`; full suite 1,386 run, no new failures.

## 2026-12-27 - Absorb bubbles are counted (plan 13, phase C)
- **User decision:** absorbs stay separate from heals, no combined total.
- **Engine:** the live effect holds the size of its bubble (`effects.py :: ActiveEffect.absorb_pool`, user decision). When it goes up, `entities.py :: Entity.apply_effect` adds the full size to the totals, on the player in every run and on the ally in a healing run. Simulated incoming attacks deal no damage, so nothing drains it. Size: `healing_math.py :: calculate_absorb`.
- **Totals (`metrics.py`):** `total_absorb`, `total_self_absorb` and their breakdowns, with how many bubbles were replaced while still up. Not on the page yet (phase D).
- **Rules:** bubbles that share a tag replace each other **[data]**; bubbles before the fight are not counted **[choice]**; absorbs without a pool (Saber Ward, Ballistic Dampers, decoys) are not counted.
- **Not known:** the size of the relic "Absorb Shield" (stored as a rating share); it counts 0.
- **Checked:** Supercommando 2,947,944 per use, as in the user's tooltip. Static Barrier 31,292 at 4,668 bonus healing by the formula, not compared with a tooltip.
- **DPS and self-healing:** identical on all 23 saved configs that run. Heals on the ally identical.
- **Tests:** 8 new in `test_healing_engine.py :: TestAbsorbBubbles`; full suite 1,394 run, no new failures.

## 2026-12-27 - Simulator page: sortable run history, two dead controls fixed
- **User request:** the column headers of the run history looked clickable and did nothing; make them sort.
- **Run History & Compare tab (`tools/simulator_ui.html`):** both tables sort by every column. First click: numbers high to low, text A to Z; second click: the other way; an arrow marks the column. Runs without an execute phase always come last in that column. The start order is as before (newest run, highest active DPS).
- **Fix:** the phone menu that sorts the ability breakdown and the "Reproduce / Inspect seed" buttons called functions that do not exist (`renderBreakdownTable`, `triggerSimulation`). They now call `renderAbilityBreakdown` and `runSimulation`.
- **Fix:** result tables wider than their card now scroll sideways. On narrow windows the right columns were cut off, in the run history the View and Pin buttons.
- **Checked on the page:** every header both ways with four runs, View and Pin after sorting, the phone menu, a seed button. `dist/` was not rebuilt.

## 2026-12-27 - Absorbs in the results and on the page (plan 13, phase D)
- **User decision:** the ally of a healing run waits for multi-target (`docs/feature_plans/10_multi_target.md` section 5.1), because an area reaches one target only. Its engine part stays, off by default. Only the absorbs on the player are shown now.
- **Results (`web_gui.py`):** `self_aps`, `total_self_absorb`, `self_absorb_breakdown` (`_format_absorb_rows`), in TEST and BATCH. Never part of healing or damage.
- **Page:** second table *Absorbs* in the *Healing* tab, a line per bubble in the combat log with its own filter. No tile, because the number is the most the bubbles could absorb.
- **Checked:** TEST and BATCH with Immortal on the page, and phone size. The browser build was not rebuilt or run.
- **DPS and self-healing:** identical on all 23 saved configs that run. **Tests:** 4 new in `test_healing_results.py`; full suite 1,398 run, no new failures.

## 2026-12-27 - Healer heals compared with logs (plan 13, phase E)
- **Compared:** every heal of Corruption and Bodyguard in 21 level 85 logs, Medicine in level 80 logs because no level 85 log has one. Numbers: `docs/combat_math.md` section 9.
- **[log] Settled:** bonuses to healing done add up. They were already built that way as a **[choice]**.
- **[log] Corrected (`healing_math.py :: healing_multiplier`):** the 1% that every player receives adds to other bonuses to healing received (with Invigorated 1.04, was 1.0403). Reductions stay their own factor.
- **Not explained:** about a quarter of the Bodyguard ticks are a few percent off, and a few rolled heals fall outside their range.
- **DPS:** and self-healing identical on all 23 saved configs that run. **Tests:** 2 new in `test_healing_math.py`; full suite 1,400 run, no new failures.

## 2026-12-28 - Node viewer, raid bosses: estimates say where their numbers come from
- **Wording:** "The hit gets about 37% smaller, assuming 33% DR (from stats)" instead of "With a typical 33% DR, ...". The DR is worked out from armor and passives, not measured. Same for defense, resist, shields and bubbles; with your own ratings typed in: "with 42% defense (from your stats)". Armor cooldowns now name the DR they assume too.
- **Help text:** it still said level 80 and raid logs; now level 85 and the stats. No number changed.

## 2026-12-28 - Node viewer on the website, and links between it and the simulator
- **User request:** connect the node viewer and the simulator in the UI, and have the viewer on the website with everything except raw fields and nodes outside the player abilities, talents and gear effects.
- **Website version (`src/extractor/viewer_export.py`):** the viewer's own answers, written as gzipped JSON (about 7 MB, 191 files): 48 classes with their class map and interactions, 2,461 nodes, 75 raid fights with every class. `tools/node_viewer_ui.html` is the same page: when the build sets `NODE_VIEWER_FILES` it puts the answers together from the files instead of asking the server.
- **Differs from the desktop:** no Raw fields tab; search covers the 2,461 nodes; names of other nodes (NPC abilities, for example) are plain text; a node opened under a class that does not load it says that its interactions were not worked out.
- **Build:** `tools/build_web_release.py :: write_node_viewer` writes `node_viewer.html` and `node_viewer/`. The files are kept in `data/extractor/viewer/live_web/` and only written again (a few minutes) after `--refresh` or a change to the viewer's code. Without a viewer database the files of the last release are kept.
- **Simulator to viewer:** "Node Viewer" in the settings menu, and a small arrow at every name in the damage, healing, absorb and buff tables, at the tactical, implants and relics, and at the picked option of each skill tree level. On a computer the simulator starts the viewer when needed (`web_gui.py :: ensure_node_viewer_running`). Results now carry `discipline_fqn` and `node_fqns` (`node_links`).
- **Viewer to simulator:** "Simulator" in the header opens the simulator with the class shown (`?spec=dis.assassin.hatred`): its pre-set run config, or just the discipline if it has none.
- **Icons:** one that fails to load is tried again three times before it stays blank.
- **DPS:** no engine change. `dist/` was not rebuilt.
- **Tests:** new `tests/test_node_viewer_export.py` (12).

## 2026-12-28 - Node viewer: what a talent switches on, arrows in the diagram, abilities without class filter
- **User request:** see in the diagram that an effect can come from several places; show talents like Leeching Hunger, whose page was empty; open an ability without class filters. Everything comes from the game files, without written conclusions on the page.
- **Diagram:** an effect is drawn once. Every other place that applies it now has a dashed arrow to its box, and the box says how many there are. Clicking a box lights up every way to it, not only the one it is drawn on. Repeats of effects without a name, which were left out, are named too.
- **"In other abilities" (`viewer_effects.py :: switched_places`):** many talents hold nothing themselves; the ability they change asks whether you have them. That ability is compared with and without the talent, and the page shows the parts that differ. 493 of 2,252 entries have such a part. For a passive that is always on, asking for its buff counts as asking for the passive.
- **Talents nobody can have any more:** a skill talent or ability that no discipline lists (Hand of Darkness) now counts as never there, so what needs it is left out for a class. The class maps lose 854 links; the answers for raid bosses are unchanged (22,078 compared).
- **"Show without class filter"** at the top right of an ability (`&all=1`): every part, for all classes. A tag opens to the abilities that go by it, for the styles that can have the entry.
- **"No effect"** is only said there, and only if an effect reaches nothing in every discipline that can have it: Vitiate's Malice (Death Field, Death Brand) names Force Lightning, which Madness replaces by Maddening Torrent; the same for Warden's Vigor in Balance. The reason opens with a click (`ViewerData._reaches_nothing`). A bonus is taken to work only on what goes by the FQN or tag it names **[choice]**. Not said when something of the class checks for the effect, or when something goes by the name that no class lists.
- **Wording:** "unless the target doesn't have ..." is "if the target has ...".
- **Open:** 25 entries without an effect of their own stay unexplained; for some of them nothing in the files refers to them.
- **Website:** `viewer_export.py` also writes the answers without a class. About 8.4 MB; writing them takes 3.5 minutes. Who mentions whom is read once (`ViewerData._read_names`) instead of searching all stored texts for every entry; the files are the same as with the search. Every page of every class and all entries without a class were drawn from these files without an error. `dist/` was not rebuilt.
- **Tests:** new `tests/test_node_viewer_switches.py` (10).

## 2026-12-29 - Node viewer: pick talents above a diagram
- **User request:** diagrams like Creeping Terror's got too complex. Tried in a separate copy first; one small diagram per effect was rejected, and so was starting with a filter.
- **Talent buttons:** the Diagram tab opens with everything drawn ("All shown"). "None picked" or a talent draws the ability with exactly the picked talents, at most one per level; the others count as not picked. Each button says how many boxes it would add or remove. Only talents of the class's tree that change something in the ability get a button (`ViewerData._choices`); without any the row says so. Creeping Terror for Madness: 21 boxes, 11 with none picked. Abilities without such talents (Mark of Power) stay as large as they were.
- **Diagrams only draw the node's own effects.** What a talent does in other abilities stays in "What it does" and "Interactions"; Leeching Hunger's diagram is empty. The tab is there for every decoded node, also when there is nothing to draw.
- **Wording:** a repeated effect in "What it does" said "same as above" even when it is explained further down; it now says "same as below" there.
- **Answers:** `node` has `choices`; new `/api/picked` (`ViewerData.picked`) gives what differs for a set of talents. Website: new files `picks/<discipline>` hold every possible set (0.3 MB in all). The other files are the same as before, apart from `choices`.
- **Checked** from the website files: 12,354 pages of all 48 classes and all 822 sets of talents were drawn without an error, and no diagram still asks about a talent that was decided. `dist/` was not rebuilt.
- **Tests:** 3 new in `tests/test_node_viewer_switches.py` and `tests/test_node_viewer_export.py`.

## 2026-12-29 - Node viewer: a class no longer sees effects only other classes apply
- **Bug (user):** Thrashing Terror for Hatred also drew the Republic half, whose damage needs your `force_suppression` and `sever_force_damage` on the target. The class filter settled "do you have this ability", but not "has it an effect from you".
- **Rule (`viewer_effects.py :: settle`, `ViewerData._foreign_tags`):** a condition on an effect *from you* is never met when all its tags are carried only by effects of other disciplines. Left open: effects from anyone (a group member may apply them), tags no effect carries (light armor proficiency), and tags that something outside the disciplines carries. Without a class nothing changes.
- **Dead ends (`for_discipline`):** an effect that is over at once and has no part left to run does nothing, and neither does a trigger that only applies such effects or effects the discipline can't have. Both are left out, unless an "otherwise" depends on them (Tempest of Rho for Madness still named Disturbance and Telekinetic Throw).
- **Effect:** 40 entries lose parts their discipline can't use. The class maps lose 36 links that only led to such parts, in 10 disciplines, and gain none; the 22,078 raid boss answers compared are the same as before.
- **"In other abilities":** a part of an effect that never happens for the discipline no longer counts as a difference (Heads Up in Hightail It without Stay Low). 886 of 892 stay the same; the others only lose such parts.
- **Tests:** 7 new in `tests/test_node_viewer_switches.py`. `dist/` was not rebuilt.

## 2026-12-29 - Simulator: "File explorer" and "Defensives guide" in the settings menu, website rebuilt
- **Settings menu (cog):** the "Node Viewer" button is now called "File explorer", and the new "Defensives guide" opens the viewer's raid boss page. Both open for the discipline selected in the simulator, on a computer and on the website (`openNodeViewer(params)`).
- **`dist/` rebuilt** (Live only, patch 8.0): first release with the node viewer, together with all simulator changes since 2026-12-25. Checked in website mode on a local server: a Hatred run, both buttons, the class map, a diagram and the raid boss page.

## 2026-12-29 - Node viewer: passives, tacticals and set bonuses name the abilities they change
- **Bug (user):** Reckless Slaughter's Interactions did not contain Recklessness, which holds its whole effect. Abilities often ask for the *effect* of a passive that is always on, not for the passive.
- **`always_on`:** a passive whose stack data has no maximum above 1 is still always on.
- **`effects_on_yourself`:** in an ability used on yourself, and in the buffs only it starts, "target" is you.
- **`switched_places`:** an effect that runs either way but under another condition ("old set bonus or new implant", Nimble Master) counts as a difference.
- **Interactions and class map:** both sides name each other now ("switches on part of it"); Leeching Strike lists Leeching Hunger too (`ViewerData._switched_by`). A check for the effect of one exact ability is listed as "checks for".
- **Effect:** 63 more entries on class pages say what they do in other abilities. The class maps gain 907 connections. No page lost a link, and no other answer changed.
- **Wording (user):** the triggers of one effect are joined by "and" instead of "or" (Thrashing Terror), because each of them starts it by itself. Abilities inside one trigger, and conditions, keep "or".
- **Tests:** 5 new in `tests/test_node_viewer_switches.py`. `dist/` rebuilt.

## 2026-12-29 - Node viewer: who has an effect
- **Bug (user):** Second Wind Package said "just before you die". Its hidden mark sits on the enemy you hit, so that enemy dies. The page went by the debuff label alone.
- **Rule (`viewer_effects.py :: effect_holders`):** every effect is followed from where it starts (a passive: you; an ability: whom it is used on) through each effect that applies another, with "to caster" and new targets taken into account. Triggers say "you", "the target" or "whoever has it" (an area, a group, or several ways). Guard, Kolto Shell and raid buffs no longer say "you" for someone else.
- **Labels:** a debuff is on the enemy. A buff that is started at the enemy you hit is left open ("whoever has it"): most are yours (Power Burst), some wait on the enemy for its death (Winnow), and the files don't tell them apart **[choice]**; its bonuses keep "to you".
- "If the target has ..." now also reads "if you have ..." for passives and for buffs that your own effects start.
- **Heals** say how much of the maximum health they restore.
- **Open:** changes of movement speed are in the files (`effAction_ModifyMovementSpeed`) but the extractor leaves them out.
- **Compared** on all 5,299 class pages: no link was lost, and the abilities a bonus reaches are the same. `dist/` rebuilt.
- **Tests:** 2 new in `tests/test_node_viewer_switches.py`.

## 2026-12-29 - Stat estimator: rule out what was never logged, then brute-force the rest
- **Idea (user):** go through every skill-tree tier, the tactical and the implants. Logged = known. Not logged = remove the options that would have been logged. Then brute-force what is left. One fight only.
- **Elimination (`eliminate_unlogged_options`):** an option goes when its effect must show in the log, had at least 3 chances and never did. Conditions, second targets, unusual triggers: the option stays.
- **Brute force (`search_hidden_setup`):** tiers, tactical and hidden implants together, scored on the average hit, crit size and crit rate of all abilities, weapon hits included. Before, talents were tried one at a time after the stats, and tacticals never.
- **No guessing:** a slot is filled only when one option is left and the fight fits the model well; otherwise the report lists what is ruled out and what is still possible. Hidden implants are still decided by the build solver.
- **Checked on 154 real player fights:** the known talent was never thrown out in 64 tests. Of 64 talents planted into real hits, 12 were found and 1 was wrongly dropped. The search named 12 talents no earlier check had found, no tactical, and removed options in 105 more slots. The hit test could be used in 48 of 146 fights. One result changed its stats (Virulence, Crit Rating 3160 -> 3343, true value unknown). Median time per player 2.1 -> 3.9 s.
- **Found on the way:** each setup has to be scored on the same hits. A first version dropped hits above a crit-chance cutoff per setup, which made Hungering Force win on players who wore Maliciousness.
- **Tests:** 8 new in `tests/test_estimate_stats.py` (`HiddenSetupSearchTests`). No combat-math change. Guides updated.

## 2026-12-29 - Node viewer: phone layout
- **Reported (user):** on a phone, tapping an ability opened it below the list, out of sight; the diagram, Interactions, class map and boss table were cut off at the side.
- **Up to 820 px wide, one screen at a time** (`tools/node_viewer_ui.html :: screenOf, chrome`): class, list, ability. Back returns to the same place in the list (`history.state.n`); tabs do not count as steps. One header row with back, search and a menu. `&map=1` is the class map, which has its own screen there.
- **Diagram** goes downwards instead of sideways, **Interactions** are two lists with the full tables folded under them, each **boss attack** is a card with every cooldown, and the controls above fold into one row.
- **Class map:** a list with the number of connections, most connected first, and an overview of the whole class on one screen (`mapView :: connections, overview`) with one icon per row and per column. The mark nearest to the finger is picked, and the bar under it names the pair and opens it.
- What shows on hover with a mouse opens with a tap.
- Wider screens keep their layout, and no answer changed. Not yet tried on a real phone.
- **Tests:** `test_page_and_exporter_agree_on_the_file_size` also checks that styles and script switch at the same width. Checked by hand at 375 and 812 px on both the local viewer and the website version. In `dist/` only the node viewer was rebuilt.

## 2026-12-29 - Stat estimator: relic procs above 100% crit chance, buffs the game data does not know
- **Found on (user):** a Hatred raid fight that gave two different Bonus Damage values, 11379 and 15132.
- **Relic procs:** on hits at about 100% crit chance (Escalating Terror, Befall), Mastery Surge also raises crit damage. The tool read all of it as Bonus Damage, about 8% too low. It now uses pairs safely below 100%, or takes the crit part out.
- **Unknown buffs (`measure_unknown_buffs`):** a boss buff (Anomalous Entropy, +13% per stack) was read as gear. Any buff the engine does not know is now measured with / without inside the fight and taken out. Class buffs are checked against the game files: Kolto Shell cannot raise damage, Bloodthirst cannot lower it. If only the untouched hits match legal gear, nothing is taken out.
- **Result:** Bonus Damage of that fight 12727, of another fight one evening earlier 12771; both now match legal IR 380 builds.
- **Checked on 67 player results:** buffs taken out in 17, the hits never fit noticeably worse, legal builds 16 -> 18. A made-up buff without effect was blamed in 7 of 390 tries. A planted +12% buff was found in 184 of 390, 171 of them within 1%.
- **Limits:** buffs that are on all fight long cannot be measured. Buffs on the boss itself are not looked at.
- **Tests:** 6 new in `tests/test_estimate_stats.py` (`UnknownBuffAndSupercritProcTests`). No combat-math change. Guides updated.

## 2026-12-29 - Stat estimator: crit buffs only where they apply, one odd crit no longer sets the crit rating
- **Found on (user):** two Hatred fights of one evening in the same gear gave different guild perks, and a third gave half the Crit Rating.
- **Crit buffs:** the sheet crit chance was read from Recklessness on DoTs, which it does not affect, instead of Escalating Terror. A buff is now only read from abilities it affects; if there are none, the next buff is tried. All effects of the same name are looked at (Berserk has five).
- **Odd crits:** when one normal hit and one or two crits decide the Crit Rating, they are checked against the crits of all other buff states. The ability's own crits come first, because other abilities may carry hidden crit damage.
- **Guild perk:** a +5% crit chance measured on crits above 100% now wins over the Alacrity perk guessed from the stat budget, unless the budget is exceeded by more than normal Alacrity noise (300 rating).
- **Result:** all three fights now give Crit Rating 3045-3054, the +5% crit perk and the same implants.
- **Checked on 70 other player results:** three more wrong Crit Ratings now match the same player's other fights (845 -> 6080, 1451 -> 6082, 7809 -> 1642); none that agreed before was lost.
- **Tests:** 5 new in `tests/test_estimate_stats.py`. `test_generalized_crit_buff_supercrit_inversion_recklessness` assumed that Recklessness affects Lightning Charge, which the game files and logs contradict; it now uses Force Storm. No combat-math change. Guides updated.

## 2026-12-29 - Node viewer, raid bosses on a phone: one compact row per attack
- **Reported (user):** too long on a phone. The attack cards of the phone layout above were about 300 px high; Styrak's 28 attacks took 12 screens, now about 3.
- **Rows** (`tools/node_viewer_ui.html :: bossView`): name and how it hits on one line, under it one mark per cooldown with a small word for its kind. The cooldown icons stay at the top while scrolling, one above each column. A tap on an icon or a mark explains it. Cooldowns that do nothing still show a dash.
- **One bar that stays:** class, "What hit me?" and "Options" (your stats, minor effects, legend, how to read this). The boss's name is in the header.
- **Heals** are one line with only the sizes (`healChips`); a tap says the rest. "Used by" is left out when it only repeats the boss's name; a tap on how the attack hits still says it.
- **Many cooldowns:** counted over all fights and specs, a page has at most 8 columns, 10 with minor effects (Juggernaut and Guardian tanks). Above 10 the marks would split into two lines, each with its icon; no spec gets there now.
- Wider screens keep the table, and no answer changed. Not yet tried on a real phone.
- **Tests:** no new ones. Full suite: the same failures as before the change, none in the node viewer. A one-off script opened 182 boss pages of the website version at 375 px: nothing is cut off. In `dist/` only `node_viewer.html` was rebuilt.

## 2026-12-29 - Stat estimator: Mastery from the crit chance first, from the relic second
- **Found on (user):** Mastery differed by up to 830 between three fights in the same gear. The tool preferred the shift that Mastery Surge gives on crits above 100% crit chance.
- **Why it was the wrong order:** 1000 Mastery is 0.30% crit chance, but changes the relic's crit gain by only 0.08%. Damage rounding alone moves that reading by several hundred Mastery, the one from the crit chance by about 50-110.
- **Now:** the crit chance comes first. Its weakness is a crit buff the tool does not know, so the relic reading takes over, with a warning, when the first is impossible or more than 2000 away from it.
- **Result:** the three fights give 24506, 24504 and 24580.
- **Checked on 70 player results:** Mastery changed in 9, and wherever the same player had another fight in the same gear the values moved together (one evening 21686 / 23255 / 25097 -> 23235 / 23255 / 23305). The fallback was used twice.
- **Tests:** 2 new in `tests/test_estimate_stats.py`. No combat-math change. Guides updated.

## 2026-12-29 - Node viewer: two abilities compared, where one switches on part of the other
- **Bug (user):** Electrify with Lacerate said "The viewer did not answer (can't access property "duration", e is undefined)". A "switches on part of it" link names no part of the first ability (its `place` is a filler), but the page looked for one. It hit all 2,300 pairs with such a link, in every discipline, since those links were added ("passives, tacticals and set bonuses name the abilities they change").
- **Fix (`tools/node_viewer_ui.html :: oneWay, switchParts`):** these pairs now show the ability with and without the talent, the same as "In other abilities" on the talent's own page.
- **Checked:** all 36,185 pairs of the website's files open without an error, and each of the 2,300 says what differs.
- **Tests:** 1 new in `tests/test_node_viewer_switches.py`. In `dist/` only `node_viewer.html` was rebuilt.

## 2026-12-29 - Simulator page: optional boss HP range
- A **Range** switch next to Target Dummy HP (off by default) runs the normal batch at every HP value from / to / step and can compare up to four rotations of the discipline with the same setup and seeds. Asked for because two Carnage rotations swap places between 7M and 7.5M.
- Results are in their own **HP Range** tab: a DPS line per rotation, and a table with the 95% error, fight length, best rotation, lead and the average over the range. A lead smaller than the noise reads "Too close to call". A stopped run keeps its finished batches; the average uses only HP values that every rotation finished.
- Page only: it calls `/api/simulate` once per batch. No engine or combat-math change; a single-HP run, the run history and saved run configs are unaffected (the range is not saved in run configs).
- **Tests:** new `tests/test_hp_range.py` (11). Full suite: the same 33 failures as before the change. In the browser, the 7M value of a range equals a normal 7M batch; also run on the website build (12 cores, two rotations). `dist/` rebuilt.

## 2026-12-29 - Simulator page: HP range is a mode button
- The small **Range** switch was hard to find. **HP RANGE** is now a third mode next to TEST and BATCH, still optional, with a line of help, clearer field names, and a set-up button in the empty HP Range tab. Loading a run config sets the mode saved in it, so it leaves the range.
- **Tests:** `tests/test_hp_range.py` updated. No engine or combat-math change. `dist/` rebuilt.

## 2026-12-29 - Simulator page: Compare rotations in every mode, and why one wins
- **Compare rotations** is now a switch of its own that works in TEST, BATCH and HP RANGE; before, only the range could compare. Up to four rotations of the discipline run with the same setup and seeds. The HP RANGE button no longer says "(Compare)".
- **Why one wins:** a table of DPS and casts per minute (hits per minute for DoTs and procs) per ability against the selected rotation, biggest difference first. In a range it is the average over the HP values that every rotation finished.
- **Fight count:** Compare and HP RANGE start at 20 fights per batch instead of 50 and keep their own count. Run configs load and save only the count of a normal batch.
- The HP Range tab is now **Rotations & HP Range**. Running one seed from the stall warning, or the tour's demo, switches Compare off.
- Page only: no engine or combat-math change; results still do not enter the run history.
- **Tests:** `tests/test_hp_range.py` 11 -> 17. Full suite: the same 33 failures as before. In the browser, a compared rotation equals a normal batch with the same number of fights.

## 2026-12-30 - Rotation blocks, part 1: engine and file format
- **Asked for (users):** repeat some casts after Rabid until Berserk is used, and let the opener go on in the middle of the loop. One feature covers both.
- **Blocks** (`rotation.py :: Rotation.build_blocks`): steps outside the loop with an entry marker, a leave rule and a marker where the rotation goes on. New condition "ability used since the block started / since the entry was last passed". `opener_return` sets the loop step the opener goes on with. Format in the user guide.
- **Step numbers stay:** block steps come behind the main steps, markers are not steps. Early off-GCD presses look across the edges of a block; looking ahead never decides a jump.
- **Safety:** a block is left after a pass without a cast and after 20 passes (reported as `stalls.block_limits`); blocks that lead to each other can't hang the simulation.
- Loading, saving, preview and mirroring know blocks, on the server and in the website's Python. The pages follow in part 2.
- **Nothing else changed:** 68 full TEST results (34 rotation files, two seeds) are identical before and after. No combat-math change.
- **Tests:** new `tests/test_rotation_blocks.py` (29), with a Carnage fight in the real engine.

## 2026-12-30 - Stat estimator: a page to drop a log on
- **New (user):** `stat_estimator.bat` / `tools/estimator_page.py` opens a local page. Drop a combat log or a saved Parsely page, see every fight, tick the ones to estimate, choose the player. Results stay side by side, also across files.
- **Marks:** each value is normal, rough (orange) or not usable (red), with the reason. Rules: too few hits, a single pair of hits, no normal hit to compare crits with, Mastery Surge as the only source without legal gear to confirm it, Bonus Damage that differs from the gear that fits the hits, two Mastery readings that disagree, values no gear reaches. All wrong readings of 19 checked fights of 27 December are marked, the consistent ones are not.
- **Fights** with too few hits stay in the list, greyed. Level 80 is preselected for logs from before 2026-12-18, by the date in the file name.
- **Privacy:** the server answers only to this computer and its own page. The file goes to a temporary folder and is deleted when the next one is opened or the page is stopped.
- **Tests:** 10 new in `tests/test_estimator_page.py`. The estimator itself is unchanged.

## 2026-12-30 - Rotation blocks, part 2: Rotation Builder, Visual Map, timeline, share image
- **Rotation Builder:** "+ Extra Block" (name, what ends it, its own steps, entry and come-back markers) and "+ Opener Enters Here". The editor keeps blocks behind the main steps in the same list, so every step edit, drag, undo and rule works inside a block; `joinBlocks` / `splitBlocks` convert to the file format. New steps from the toolbar go to the end of the loop, not into the last block.
- **Linter:** names blocks without steps or entry, blocks that wait for an ability nothing in them casts, and markers in a place where they do nothing.
- **Visual Map:** a lane per block; markers can be dragged, rules edited, blocks added and deleted.
- **Cast Timeline:** a row for the time spent in blocks. A block no longer looks like a new pass of the loop.
- **Share image, debugger:** blocks are listed with a sentence on when they start, end and where the rotation goes on.
- **Simulator page:** a warning when a block was left after 20 passes.
- **Tests:** 8 more in `tests/test_rotation_blocks.py`, among them that the pages and the engine number the steps alike. No combat-math change. `dist/` not rebuilt.

## 2026-12-30 - Node viewer, raid bosses: a fight plan for every boss
- **"Fight plan" tab** next to "Defensive cooldowns", for all 75 fights in every mode: the phases of each enemy, what starts them, and its attacks per phase in the order it prefers them, with cast time and cooldown. Game files only, no logs. Rules in `extractor/viewer_fights.py`, grown out of the Styrak trial (`fight-plan-preview`, unchanged).
- **What starts a phase** is found backwards from every place that sets it (`set_attack_wave` in abilities, `Set Attack Wave` in scripts) to the nearest cause: a health limit, a death, the start of the fight or an attack. 246 of 322 boss phases in the lowest mode have one; the page says so for the others.
- **Scripts belong to enemies** through `npcHydraScript`, spawn points and encounters, else by name (`inst_bestia`). A script can change another enemy: its target is the hash of that enemy's or spawn point's name. "Object self" is the owner only.
- **Not verified in fights.** "Again after" is the stored cooldown, a minimum.
- **Speed:** a plan takes 5 to 15 seconds once, then it is kept in `data/extractor/viewer/<env>_plans` (git-ignored). The background reader fills it after a game update.
- **Tests:** 7 new in `tests/test_node_viewer_fights.py`.

## 2026-12-30 - Stat estimator: Alacrity from steady ticks, Force Training found
- **Found on (user):** ten dummy fights with 15.50% Alacrity on the character sheet read 15.66-16.82%, and Force Training was never found.
- **Alacrity:** the first tick after each DoT cast is logged 0.1-0.2 s late, so the gap behind it is too short. That gap is left out and the rest averaged. The GCD tier is a lower limit now (1.3 s needs 15.38%).
- **Force Training (+3% Bonus Damage, nothing else):** the build search explained it with 1400 more Mastery than it had measured. Builds now have to match the measured crit chance when they fit the hits about as well, and use the stim the log names.
- **Two misreadings fixed on the way:** an old relic tier is no longer assumed from a ratio it does not explain (Bonus Damage 8074 in one fight), and a legal Mastery is not dropped for a relic reading that no full gear can have (24480, was 18267).
- **Result:** Alacrity 15.38-15.63%, Force Training and Berserker's in all ten fights.
- **Tests:** 4 new in `tests/test_estimate_stats.py` (`AlacrityFromTicksTests`). No combat-math change. Guides updated.

## 2026-12-30 - Stat estimator: no more impossible Power from a wrong Mastery
- **Found on (user):** a Pyrotech raid fight showed 25357 Power, struck out on the page. Bonus Damage (12860) was right, but Mastery came only from the relic shift (18576), and Power takes up all of its error.
- **Rule:** Power beyond any legal gear proves the relic Mastery wrong. Mastery and Power then come from the legal IR 380 build with the measured Bonus Damage (26231 and 18607), marked as rough because full 380 gear is assumed.
- **Checked against the player's character sheet:** Crit Rating and Power fit, Mastery was 1570 too high; see the next entry.
- **Page:** gear counts as confirmed only when the typical hit misses it by at most 1%; here a build "matched" with 4%.
- **Tests:** 2 new. No combat-math change. Guides updated.

## 2026-12-30 - Stat estimator: Operations Mastery guild perk
- **Found by (user):** the 8% Mastery missing between a raid fight and the character sheet are a guild perk.
- **[data]** `abl.gld.perk.operations_increase_stats_1..3` and the flashpoint versions: +4 / 6 / 8% Mastery, hidden, not in Master Mode, separate from the +5% crit (Fortune) and +5% Alacrity (Zeal) set bonuses. It adds to the 5% class buff: measured 1.1299 and 1.1305, expected 1.13.
- **Rule:** Mastery Surge against Power Surge or an attack adrenal gives the factor on Mastery. Both have to agree, or the base has to be one of full gear, because a weaker power relic looks the same.
- **Result against the sheet:** Mastery 24593 (24658), Power 18498 (18498), Crit Rating 6346 (6347), Alacrity 7.78% (7.99%). The page shows the sheet value and names the value in the fight.
- **Also:** a Mastery more than 1000 above the legal maximum is no longer accepted from the relic shift (was 2500).
- **Checked on 70 results:** only the same player, in another fight, gets the perk.
- **Tests:** 6 new. No combat-math change. Guides updated.

## 2026-12-30 - Stat estimator: wipes are separate fights, relics that overlap no longer inflate Power
- **Found on (user):** Power far too high for other players in a progression log.
- **Wipes:** dying logs no ExitCombat, so 12 pulls were one fight of 89 minutes, breaks and gear changes included (2.6 hours in another log). A new EnterCombat after 20 s without damage starts a new fight; the old one ends with its last damage. A revive in the middle does not split it. All four places that split logs share `fight_segments` now. **Fight numbers in logs with wipes change.**
- **Overlapping relics:** Power Surge measured while Mastery Surge was up (or the other way round) looks weaker, which read as 10% more Bonus Damage and 6000 more Power. Pairs without another proc are used, or its share is calculated out.
- **Weak evidence:** two pairs that agree beat one pair with more hits. Proc gains above 20% are ignored (one read 999%). A legal build that fits the hits within 0.5% overrules a deviating Bonus Damage.
- **Result:** a Marauder's Power is 18537-18919 in twelve pulls (was 18600 or 24000), the user's 17846-18498 (was 0-21441).
- **Page:** impossible values show as a red "?", with the number only in the reason. Bonus Damage from a relic is rough unless legal gear confirms it: a weaker relic than item rating 380 reads too high, and that cannot be seen without an adrenal.
- **Checked:** both known character sheets still fit. No combat-math change. Guides updated.
- **Tests:** 8 new.

## 2026-12-30 - Node viewer, raid bosses: whole attacks on one page, a shorter fight plan
- **Asked for (user):** the pages of the new operation were hard to read, most of all the abilities. Fixed rules on the game files only, no text written per boss.
- **"The whole attack"** (`extractor/viewer_story.py`, `/api/story`): an attack opened from a boss page is followed through every ability it sets off, ground areas included, and drawn left to right in one mode. An effect gets a box if the game shows it to players (it has a description and no `effIsHidden`) or if it has its own name and works over time. Other effects are steps on the way.
- **Nothing is dropped silently:** checks that say nothing new are under "Fine print", timers, script events and markers without a name under "Behind the scenes", as is every check or result there is no phrase for. The old views stay as "This part" and "Diagram of this part".
- **Merged:** fallback lists that do the same ("not its main target if possible"), if/else with one result, "(Light)" and "(Dark)" twins.
- **Fight plan:** a card per phase, one that has everything of others only names them; moves without damage share a line. Twins are one row there and in "Defensive cooldowns".
- **Bug fixed:** `create_area_effect` was not followed, so 26 attacks (Split Forces, Sweeping Slash) said "no damage stored". 5 more phases have a cause (251 of 322), among them all three of Kenox Oro: "when it gets Radiant Presence". No attack or phase lost what it had.
- **Not checked in fights,** except the Damage Mark below.
- **Checked:** all 1527 attacks of the 75 fights. **Tests:** 9 new in `tests/test_node_viewer_story.py`, one of them that every number and title on a page is stored in the files.

## 2026-12-30 - Node viewer, raid bosses: cooldowns that pass an attack on to someone else
- **Found with (user):** Force Shroud against Kenox Oro's Damage Mark showed a plain check, but outside story mode the mark goes to another player.
- **Rule** (`viewer_story.py :: handed_on`): an effect of the attack reacts to its holder getting, or having, an effect of a player and gives itself, or the effect it came from, to another target. Any cooldown whose effect carries that tag gets "passes on" in the cooldown table; a click says to whom and in which modes.
- **Result:** of 75 fights only this mark, for Force Shroud, Resilience, Force Barrier and Force Cloak with Shroud of Madness.
- **Bug fixed:** attack pages left out steps where an effect gives itself to someone else.
- **Phones:** long node paths no longer make ability pages wider than the screen.
- **Checked against logs:** one veteran pull (2026-12-22) shows the mark moving in the instant Force Shroud was used; two in story mode show it staying. That a ring carrier passes on the whole ring is only in the files.
- **Tests:** 2 new. `dist/` not rebuilt.

## 2026-12-30 - Website: fight plans and attack pages of raid bosses
- **Asked for (user):** the boss fights and their abilities on the website too.
- **Files** (`viewer_export.py :: stories_file`): `plans/<n>` and new `stories/<n>`, the attack page of everything the fight plan and the cooldown table link to, in every mode, each different page once. The "passes on" marks come with `fights/<n>`.
- **Page:** the abilities of a boss open there as the one page that follows the attack. Other views of them (raw fields, "This part") stay on your own computer.
- **Stamp:** the website's files are also renewed when the rules for plans or attack pages change.
- **`dist/`:** only `node_viewer.html` and `node_viewer/` were rebuilt, with `write_node_viewer`. The other pages are still those of the last release.
- **Tests:** 1 new in `tests/test_node_viewer_export.py`.

## 2026-12-28 - Linux support
- **Python 3.14+ on Linux** (Windows stays 3.13+): 3.13 starts batch workers with `fork` there, so all 16 web GUI workers held the server's port, and Python warned of possible deadlocks. With 3.14 none do. `main.py` warns on older versions.
- **Line endings:** saved run configs, stats and rotations, the generated debug engine and the generated docs use CRLF on Windows and LF on Linux (rule 6). They were always CRLF. The browser build's own rotation save (`pyodide_bridge.py`) is unchanged.
- **Game folder:** `extractor/find_game.py :: find_game` is the one place that knows where SWTOR is installed; `run_extractor.py` and `tools/extract_icons.py` use it. On Linux it searches every Steam library (distro package, Flatpak, Snap, other drives) and Wine's default prefix. On Windows `run_extractor.py` now also finds Steam libraries on `D:` and `E:` and `C:\Games`, as the icon tool did.
- **Removed `pyclean.exe`:** Commands now use the `.venv` Python; on Windows set `PYTHONUTF8=1` (`AGENTS.md` rule 4).
- **Removed `extract_data.bat`:** `run_extractor.py` has the same menu, works on both systems and also extracts the icons.
- **Browser build:** Pyodide 0.27.2 (Python 3.12) -> 314.0.8 (Python 3.14). It only runs in module workers, so `sim_worker.js` is one now. Same DPS as native and as 0.27.2 on 4 configs in Node and 2 in Firefox.
- **Chart catalog (`tools/build_chart_catalog.py`):** reads files in sorted order. Before, the disk's order decided which icon a name shared by several abilities got in `icon_index`, so Linux and Windows builds differed. 67 of those fallback icons change once; each discipline's own icons do not.
- **PDF export (`tools/export_checklist_pdf.py`):** finds Chrome, Chromium or Edge on PATH; no longer loads a script from `polyfill.io`. The domain is a malware risk and ES6 is supported on all major browsers.
- **Check:** no combat change. DPS is identical on the 23 saved run configs that load (`Shieldtech.json` has no `rotation_path`), and a 40-run BATCH report is identical. Full suite on Linux with live data only: the same 79 failures as before the change.

## 2026-12-31 - Node viewer: ranges and other checks in plain words
- **Found by (user):** Rabid Healing said "in range, max 1, min 0, range check type 1". Ranges are stored in tens of metres: "if the target is within 10m".
- **Also worded:** chances, "the Force attack hits", exact stacks, position, revive, mount and a few rare ones. Stored values stay under "Effects in detail".
- **Who gets it:** a step for group members, the operations group, a companion or whoever set it off says so. Rabid Healing's second heal is for the companions of the group members, not a repeat.
- **Attack pages of bosses:** a check on stacks without a comparison means exactly that many, as in the engine; it said "at least".
- `dist/` not rebuilt.

## 2026-12-31 - Node viewer: one line for one bonus, better stat names
- **Asked for (user)** after a scan of 635 class pages. "Effects in detail" keeps every stored line.
- **Split bonuses:** the files keep some stats once for each damage type or kind of attack. The same amount is one line: "+20% damage reduction (all types)", "+50% melee and ranged defense". The same bonus for different abilities is one line too, unless an ability would get it twice (`node_viewer_ui.html :: addLine`, `viewer_effects.py :: one_kind`).
- **Names:** "elemental damage reduction", "maximum range", "cast time", "shield chance" (glance in the files), "to everyone who gets this buff" (`viewer_effects.py :: readable`). "Marks as neutralized" is only in the details.
- **Repeats:** "deals melee weapon damage, 2 hits", "restores 1 action point (2 times)". The 5% Mastery of the class buffs is stored four times and shown once; the tooltip says so.
- **Bug fixed:** a step that restores several resources called all of them energy. A Breath of Fresh Air restores energy and Force.
- **Tests:** 1 new, 2 with the new wording. `dist/` not rebuilt.

## 2026-12-31 - Node viewer: numbers in descriptions, fewer internal names
- **Asked for (user)** after a second scan of 635 class pages.
- **Descriptions:** "[value 1]" stood where the game fills in a number (868 abilities). `ablDescriptionTokens` names the effect behind each one (`viewer_effects.py :: description_numbers`). Durations are filled in. Damage, healing and shields depend on the player's stats: no number, the stored parts are in the tooltip. A duration the files do not store shows as "?".
- **Tags:** more than three `tag.abl.debuff.*` in one check are "a debuff (9 kinds)", a click lists them. "Hindered" and "scripted hindered" are one. The unlocked class buffs are named after their two classes.
- **Hidden timers:** one that only makes something happen when it is over is "0.25s later"; one that does something meanwhile is "For 5s"; the rest are a hidden counter or a hidden marker.
- **Tests:** 1 new. `dist/` not rebuilt.

## 2026-12-31 - Node viewer: the right description for the class
- **Found:** 349 abilities store several descriptions, and the page showed the longest: Deception's text for Severing Slash on Hatred, Republic names on a Marauder.
- **Rule** (`viewer_effects.py :: text_condition`, `viewer_data.py :: _versions`): `ablDescriptionConditionalIds` gives each version a `cnd.*` node with the exact discipline, class, talent or ability. The version that holds for the class is on top, else the normal text (`2806211896052149513`). One that depends on a choice or the fight follows with its condition; the rest are under "Other versions".
- **Checked:** in all 48 disciplines never more than one version holds at once.
- **Tests:** 1 new. `dist/` not rebuilt; the class part of it needs `fits` in the exported files (`viewer_export.py`).

## 2026-12-31 - Node viewer: Interactions wording, cost and target
- **Interactions:** "resets the cooldown of" is "resets its cooldown", step names lose their number ("applies Hotswap", was "Hotswap_2"), class buffs are named, and "switches on part of it" names the effects where all of them have a name (`viewer_data.py :: _part_names`). Repeated reasons and the tags beside them stay: the user likes them.
- **Facts:** the cost names its resource (`ablForceCost`, `ablEnergyCost`, `ablActionPointCost`), the target is in words.
- `dist/` not rebuilt.

## 2026-12-31 - Node viewer: Interactions diagram in groups
- **Asked for (user)** from a mockup. The diagram was wider than the window and had a line for every box.
- **Groups** (`node_viewer_ui.html :: webView, KIND_GROUPS`) by the stored kind of the link: changes it, reacts to it, checks for it, removes it, boosts its damage type. One line per group. An ability is in the first group that fits, with all its reasons. The middle stays in view while scrolling. Phones: one column.
- **Unchanged:** the list below the diagram; a box still opens the page of both abilities.
- **Checked:** 492 diagrams of five disciplines at three widths: all fit, no box missing. `dist/` not rebuilt.

## 2026-12-31 - Node viewer: tag pages
- **Asked for (user).** Tags could be seen but not clicked or searched.
- **Tag page** (`node_viewer_ui.html :: tagView`, `viewer_tags.py`, `/api/tag`): who has a tag (the ability itself or which of its effects) and who uses it, by kind: changes, reacts to, checks for, removes, leaves out. For the class shown or for every class.
- **Uses:** besides the links between abilities also conditions before an ability starts, `requires_tag`, `conditional_tag`, a stack limit's `relevant_tags` and a trigger's `excluded_tags`. A test checks that no tag stored in an ability, talent or gear effect is missed.
- **Tag list** (`tagList`, `/api/tags`): "Tags" next to "Class map", "All tags" on the start page. Search finds tags too.
- **Links:** every tag shown in full or as a plain word opens its page, also in the Interactions list, whose text is unchanged. A tag shown as an ability's name still opens the ability.
- **Limit:** only abilities, talents and gear effects of players. Those of enemies are not in it.
- **Website:** `viewer_export.py` writes `tags` and `tags/<discipline>`. `dist/` not rebuilt.
- **Tests:** 5 new, routes extended.

## 2027-01-01 - Effects without a stack limit run side by side, hits use only their own tags, passives with a duration end
- **Asked for (user),** after the logs confirmed all three. Evidence and rules: `docs/engine_mechanics.md` 7.2 (steps 2 and 3) and 8.1.
- **Side by side** (`effects.py :: runs_side_by_side`, `abilities.py :: Effect.execute`, `entities.py :: Entity.apply_effect`): a timed effect without `effStackLimit` no longer refreshes its running instance; each application is its own instance (`<id>#2`, `#3`, ...) with its own timer, `on_apply`, `on_pre_remove` and triggers **[log]**. Finishes the 2026-12-20 fix, which did this for `on_timer_expired` only. Permanent effects keep refreshing. Uptime shows all copies as one row; rotation rules find copies by canonical id.
- **Own tags only** (`abilities.py :: execute_triggered_branches, schedule_timer_branches`, `triggers.py :: dispatch`): the tags of the effect that started an effect, or of the hit that set off a proc, are no longer added to its damage, heals and called effects **[log]**. They had been since `72f8272` (2026-10-24), without a recorded reason. The one-step proc announcement of 2026-12-04 is unchanged.
- **Passive with a duration** (`entities.py`, `effects.py`): "passive" no longer overrides the duration **[log]**. Affects Contracted Defense_3 and Frontline Soldier_3 (12 s), nothing else in live data.
- **DPS, 200 fights per engine in 5 batches, independent seeds:** Advanced Prototype -307 +-129 (Retractable Blade -234 +-7), Carnage -43 +-25 (Ravage -76, Ataru Form -82), Madness +97 +-73, Vengeance -27 +-107, Virulence +171 +-107, Lethality +48 +-65, Shieldtech with its saved rotation -18 +-29 (Shocked -23 +-1). `dps_baseline --compare`: the other 17 presets identical. Carnage leaves out one fight in which its rotation got stuck, see below.
- **Checked:** 526 random fights over all 48 disciplines without a crash or a pile-up of copies. The C# copies in `fast-*` match in 312 of 312 fights after the same change in Annihilation and Virulence.
- **Not checked:** several enemies. Residual Globules run side by side by the same rule, no usable log.
- **Found, not changed:** the saved Carnage rotation can run out of Rage and then press nothing for the rest of the fight (1 of 400 fights, seed 200097, old and new engine alike).
- **Open:** Critical Tactics from Surgical Probe (`TODO.md`).
- **Tests:** new `tests/test_effect_instances_and_tags.py` (14; 8 fail on the old engine, the others guard what must not change). `test_dot_refresh_tick_rate.py` and `test_all_three_modifiers.py`: their made-up DoTs got the stack limit 1 every real DoT has. Full suite: 1,597 tests, the same 39 failures as before; `test_cast_activation_lifecycle_and_deferred_damage` also fails now and then on both engines (a random miss). Traced debug copies regenerated. `dist/` not rebuilt.

## 2027-01-01 - A by-tag replacement counts on from the old stacks (Voltage, Dark Protection)
- **Bug (reported by a player):** Voltaic Slash after Lacerate started Voltage again at 1 stack instead of keeping it. Same the other way round.
- **Cause:** the two Voltages are different effects that replace each other by tag, and `entities.py :: Entity.apply_effect` started the new one at its initial stacks.
- **Rule [log]:** the new effect gets the old stacks + 1, up to its maximum, if both can hold several. One that starts full stays full. Duration is its own. It also covers Dark Protection (Stealth, Harnessed Darkness) and the Republic mirrors of both; no other pair of player abilities in the live data can switch this way in one fight.
- **Evidence:** the log prints "1 charges" on a switch, but the next application logs "2 charges" in 0 of 400 Voltage switches (417 of 504 after a fresh Voltaic Slash one) and in 0 of 1,119 switches from Stealth's Dark Protection (14,099 of 15,102 after a fresh one). Reaping Strike crits of one player with the tactical: 0.79 at 1 Voltage, 1.00 at 2, 0.97 after a switch from 1 (7 hits).
- **DPS:** saved Deception preset 51,937 +-24 -> 52,479 +-25 (+1.0%, 1,500 fights each): its opener goes Lacerate, Lacerate, Voltaic Slash and then stayed at 1 stack for 14 s. `dps_baseline --compare` (one fight per preset, seed 42): Deception 51,876 -> 51,765 (luck of one fight), the other 22 identical.
- **Website:** `dist/` rebuilt, with this and the entry above. Files that are not in git (local test rotations, a test build, `workshop.py`) were left out of the asset zip; `tools/build_web_release.py` alone would have packed them.
- **Not done:** the C# copy `fast-deception` still has the old rule.
- **Tests:** 3 new in `tests/test_stack_refresh_reset.py`. Full suite: the same 38 failures before and after.

## 2026-12-23 - Security audit, fixes 1 to 4: desktop servers, shared files, cloud sync, leaderboard checks
- **Desktop servers:** any website open in a browser on the same PC could send requests to the simulator, Rotation Builder and Debugger servers (overwrite presets, write JSON files outside the project, make Windows contact another machine through a network path). `src/swtorsim/local_server.py :: LocalRequestHandler` refuses requests from other sites, frames and host names; `src/swtorsim/data_access.py :: confine_to_data` keeps file access inside `data/` while a request is handled. The command line and the hosted build are unchanged. Opening the app by the PC's name instead of `127.0.0.1` / `localhost` no longer works.
- **Shared files:** clip, stop and lead values (Rotation Builder), a step's type (Cast Timeline), the skill-tree level (Rotation Chart) and the rotation's file name (simulator history) were put into the page as HTML. They are shown as text, and imported or pasted rotations go through the same checks as loaded ones (`rotation_builder.py :: loaded_rotation`, `checked_rotation_file`). Charts are rebuilt from known fields (`cleanSpec`).
- **Cloud sync:** the page remembers a hash of every file it last had in common with the cloud (`swtor_cloud_synced`) and the files deleted since. A file changed on one side takes that side; changed on both, both are kept (`<name>_cloud.json`) and the user is told. The server only accepts a save based on the version it has (`functions/api/cloud/files.js`), so an old tab can no longer overwrite newer edits.
- **Leaderboard:** `functions/_lib/legality.js` requires DPS x time to match the dummy's health (0.99 x to 1.01 x + 300,000 for the last hits), the settings of the shipped presets (`tools/build_leaderboard_rules.py :: REQUIRED_SETTINGS`), and a spec file, class, skill tree and abilities that belong to the discipline. The rules are keyed by discipline name; Medicine, Pyrotech, Kinetic Combat and Combat used to have no skill-tree check or the wrong one. The simulator page lists everything that keeps a run off the leaderboard at once.
- **Bug, submitted runs:** the page sent weapon damage as 0, a patch label that was always 8.0, and the skill tree and rotation as they were at submission instead of during the run. Every setting is stored now, with the seed: "Load & Verify" gives exactly the submitted DPS (checked in a browser with 1,000 Hatred fights on 12 and on 4 cores). A made-up DPS with a matching time still passes, so moderators have to re-run an entry.
- **Tests:** `tests/test_local_server_guard.py` (7), `tests/test_rotation_parse.py` (4), `tests/test_shared_files.mjs` (10, hostile text in every field), `tests/test_cloud_sync.mjs` (20, incl. random work on three devices: `node tests/test_cloud_sync.mjs <seed> <runs>`), `tests/test_cloud_leaderboard.mjs` (8, every shipped setup through the page's own submit code). Full Python suite: no new failures.
- No combat-math change and no database change. `abilities_traced.py` only got a new source checksum. `dist/` rebuilt.

## 2026-12-23 - Security audit, fixes 5 to 8: file names, opened leaderboard builds, imports, silent save failures
- **File names (5):** one name with a character the cloud refuses, such as `MyRotation (1).json`, stopped all syncing. `tools/web/pyodide_client.js :: cleanFileName` removes such characters on import and save; files already stored are renamed on load (`loadCustomFilesFromStorage`), run configs that use them follow, and the user is told once. The server's rule is unchanged. Letters of other alphabets are lost.
- **"Load & Verify" (6):** opened leaderboard builds (`lb_...`) stay in the browser and only the last five are kept (`openedBuildPaths`). Files that one of the user's own run configs needs are kept and uploaded. Saving under such a name makes an own file, `leaderboard_...`.
- **Imports (7):** importing never replaces a different file of the same name without asking: `/api/custom_file/import` answers 409 and the page offers to keep both or replace (`tools/save_file.js`; desktop servers: `data_access.py :: place_file`). The Rotation Builder asks when an imported rotation is saved.
- **Silent failures (8):** a notice says when the browser's storage is full (with a download of what is not stored, and a prompt before the tab closes) and when the Discord sign-in expired (`updateNotice`). While storage is full, deletions are stored, so they make room.
- **Tests:** `tests/test_file_names.mjs` (11), three more in `tests/test_local_server_guard.py`. Checked in a real browser with fake accounts. Full Python suite: no new failures.
- No combat-math change and no database change. `dist/` rebuilt.

## 2026-12-23 - Privacy page (security audit, 9)
- **Page:** `tools/privacy.html`, served as `privacy.html`: what the Discord sign-in returns, what the server and the browser store, who sees it, outside services (Cloudflare, Discord, jsDelivr), retention and deletion. Written from the code; contact is the Discord server the site already links.
- **Links:** next to the sign-in button and in the account menu (`tools/web/pyodide_client.js :: privacyLink`), and at the bottom of the leaderboard and Galactic Axiom pages. The desktop app has no sign-in and does not show it.
- **Tests:** two in `tests/test_cloud_sync_assets.py`: cookie names and lifetimes, sign-in scope, the 30-day image restore and the delete buttons must match the code, and every page with a sign-in links the page. Checked in a real browser with fake accounts.
- No combat-math change and no database change. `dist/` rebuilt.

## 2027-01-02 - Presets for everyone: Axiom members change them on the site
- **Role:** whoever has the Axiom role on the Discord server can upload Galactic Axiom images, change presets and review leaderboard entries (the last on purpose, user's decision). `functions/_lib/roles.js :: resolveRoles` asks Discord through a bot (`DISCORD_BOT_TOKEN`, `DISCORD_GUILD_ID`, `DISCORD_AXIOM_ROLE_ID`) and remembers the answer for 5 minutes. If Discord cannot be asked, nobody gets in through the role. `AXIOM_UPLOADERS` still works as a list. The sign-in still asks for `identify` only.
- **Presets:** `functions/api/presets.js` and the table `shared_presets` (migration 0004). A preset is a run config with its own rotation and stats, rebuilt from the leaderboard's allowlist (`functions/_lib/shared_presets.js`). Every save is a new version, the last 30 are kept; of two saves of the same version the second is refused. Members can restore versions and go back to the built-in preset; only `AXIOM_ADMINS` delete presets that members added. Changed stats get their own file, because the built-in builds are shared by many presets.
- **Site:** `tools/web/pyodide_client.js :: loadSharedPresets` gives the files to the workers before the page starts (it waits at most 5 s), and `sim_worker.js` keeps the bundled file, so that it can come back. Members find "Presets for Everyone" in the account menu (`openPresetManager`). The desktop app and the repo do not get online changes. `tools/build_shipped_presets.py` (part of the web build) lists the built-in presets, so members see when a newer built-in version is hidden by theirs.
- **Privacy page:** the shared presets were added. The role check is not mentioned, because the owner uses the lists and leaves the bot off. "Delete All My Data" takes the name and ID off saved presets.
- **Tests:** `tests/test_cloud_presets.mjs` (18, incl. every shipped preset keeps its meaning), one more in `tests/test_cloud_sync_assets.py`. Checked in a real browser with a stand-in for Discord: the shared preset gives the DPS of the setup it was made from, and "Use built-in" the old DPS.
- No combat-math change. `dist/` rebuilt; its asset bundle no longer has six local test files that an earlier build had packed.
- `test_website.bat` starts a local test copy of the whole website with a made-up Discord sign-in (`tools/test_website.mjs`; `tests/cloud_harness.mjs :: makeEnv` can now keep its database in a file).

## 2027-01-02 - Merged master into the Discord branch
- **Extra blocks and optional priority blocks** also work where the Discord code checks rotations: `rotation_builder.py :: loaded_rotation, checked_rotation_file`, `functions/_lib/payload_schema.js` (shared presets, leaderboard) and the ability check in `legality.js`.
- **New run settings:** the cloud checks know `enable_channel_early_end`, `unlock_delay` and `player_max_health`. Leaderboard runs must have the first two at the preset values (on, 0.2 s).
- **Casts before the pull** count as casts again (the "was used" rule of blocks and the damage per cast need them); only APM leaves them out (`metrics.py :: pre_combat_casts`).
- **DPS:** the same as master in all 23 presets that run (seed 42). No combat-math change. `dist/` rebuilt.
- **Tests:** two more in `tests/test_cloud_payloads.mjs`, one each in `tests/test_rotation_parse.py` and `tests/test_ability_breakdown_casts.py`.

## 2027-01-02 - Presets page instead of the "Presets for Everyone" window
- **Page (user's choice of four ideas):** `tools/presets_ui.html`, `presets.html` on the site, linked from the settings and account menus. Everyone sees all presets by class, with DPS and the date of the last change, and can open one in the simulator. A discipline can have several presets.
- **Changing (Axiom members):** pick a saved setup of the same discipline, see what differs (rotation, gear, skill tree, stats, weapons, fight settings) and the DPS of both versions in the same fight, then replace the preset or add another one. History, restore and "Use built-in" are in the same place.
- **DPS:** 100 fights. Members' presets keep theirs in `data/preset_info/<name>.json` among the preset's files, so no database change. Built-in ones come from the new `tools/measure_presets.py`; after an engine change run it with `--all`.
- **Server:** `GET /api/presets?list=1` replaces `?manage=1`; names of members stay visible to members only.
- **Tests:** new `tests/test_presets_page.mjs` (8); `tests/test_cloud_presets.mjs` 18 -> 21. No combat-math change.

## 2027-01-02 - Presets must be possible in the game
- **Before:** the preset server only checked names and number formats; 99,999 Mastery, five relics or another class's tactical were accepted.
- **Now:** presets go through the leaderboard's rules for stats, weapons, tactical, implants, relics, skill tree and abilities (`functions/_lib/legality.js :: setupViolations`, shared with `validateLeaderboardLegality`). Fight settings stay free, because the tank presets use their own. All built-in presets pass.
- **Page:** problems show before the measuring (`PUT` with `check`). A stored preset that a patch has made impossible is marked for members, and such a version cannot be restored.
- **Tests:** two more in `tests/test_cloud_presets.mjs` (23).

## 2027-01-02 - Flags "preset", "cloud" and "local" instead of "custom"
- **Meaning:** preset = comes with SwtorSim for everyone (built-in or published by Axiom members); cloud = the user's own, and its latest version is in their account; local = the user's own, only on this device. The desktop version has no account, so its own files are local.
- **Where:** run config picker and start cards; the dropdowns for run configs, builds and rotations (simulator and Rotation Builder) use the same three as headings. They change by themselves when a file is uploaded or the user signs in or out.
- **Code:** `tools/save_file.js :: fileFlags, groupByFlag`; `tools/web/pyodide_client.js :: SwtorFiles.cloudPaths`.
- **Tests:** one more in `tests/test_cloud_sync.mjs` (21).

## 2027-01-02 - Players' saved setups do not follow online presets
- **Problem:** a replaced preset overwrote the built-in rotation file, so every saved setup that used that rotation changed with it. A setup based on an added preset would have lost its rotation when the preset was deleted.
- **Fix:** an online preset always has files of its own (`functions/_lib/shared_presets.js`, `<name>_Preset.json`); saving or importing a setup that uses them copies them to the user's files (`tools/web/pyodide_client.js :: withOwnFiles`). Presets published before this keep the old path until they are published again.
- **Tests:** one more in `tests/test_cloud_presets.mjs` (24).

## 2027-01-02 - One standard fight for presets
- **Why:** members could publish a preset with an easier fight or extra buffs, and its DPS in the list could not be compared.
- **Rule:** a published preset gets the fight settings of its discipline's built-in preset, or of the twin on the other faction (`tools/build_shipped_presets.py :: build_standard_fights`, `functions/_lib/shared_presets.js :: standardFight`). So damage dealers all have the 10M dummy, healers the 6M one, tanks the 6M one that attacks. Changing a built-in preset changes the standard.
- **Free:** Combat Distance, 0 to 35 m, because it belongs to the rotation.
- **Page:** the editor says which settings were replaced and measures both versions in the standard fight, once each. A preset saved with another fight is marked.
- **Fixed (user's decision):** the Immortal and Shieldtech presets had avoid and shield chances of 0.4 and 0.5; the engine reads percent, so they are 40 and 50 now. Immortal DPS: 19,184 -> 23,385 (100 fights).
- **Tests:** two more in `tests/test_cloud_presets.mjs` (26), one in `tests/test_presets_page.mjs` (9).
