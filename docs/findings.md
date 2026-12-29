# Findings: how we know what the game does

One entry for each game rule the engine relies on: the rule, how it was tested, what we saw, and how sure we are.
Code comments and `engine_mechanics.md` point here by ID (for example `CHANNEL-3`), so the evidence is told in one place.

New here? Read [`start_here.md`](start_here.md) first. It explains the words used below.

**How sure we are**

| Word | Meaning | Label in `engine_mechanics.md` |
|---|---|---|
| **Measured** | Seen in combat logs or tested in game | `[log]` |
| **Game data** | Read directly from the extracted game files | `[data]` |
| **Assumed** | Our own decision; no log or test shows it | `[choice]` |

**Status:** this is a pilot. It covers the timing of channels, cast bars and unlocks. Other rules still have their
evidence in `engine_mechanics.md`.

| ID | Rule in one line | How sure |
|---|---|---|
| [STEP-1](#step-1-the-server-acts-every-01-s) | The server acts every 0.1 s | Measured |
| [CHANNEL-1](#channel-1-a-tick-lands-on-the-next-step) | A tick lands on the next step | Measured |
| [CHANNEL-2](#channel-2-a-channel-ends-on-a-step) | A channel ends on a step | Measured |
| [CHANNEL-3](#channel-3-a-press-just-before-the-last-tick-keeps-that-tick) | A press just before the last tick keeps that tick | Measured |
| [CHANNEL-4](#channel-4-what-the-next-timers-count-from-after-an-early-end) | What the next timers count from after an early end | GCD measured, cooldowns assumed |
| [CHANNEL-5](#channel-5-recasting-the-same-channel-does-not-end-it-early) | Recasting the same channel does not end it early | Measured |
| [CHANNEL-6](#channel-6-a-channel-ended-early-counts-as-completed) | A channel ended early counts as completed | Assumed |
| [CHANNEL-7](#channel-7-a-tick-due-at-the-same-moment-as-a-cancel-still-lands) | A tick due at the same moment as a cancel still lands | Measured |
| [CHANNEL-8](#channel-8-channel-speed-is-fixed-at-the-start-and-also-speeds-up-the-ticks) | Channel speed is fixed at the start and also speeds up the ticks | Measured, except how the bonus adds up |
| [CAST-1](#cast-1-a-cooldown-starts-when-the-cast-bar-finishes) | A cooldown starts when the cast bar finishes | Measured on one ability |
| [CAST-2](#cast-2-a-cast-bar-ends-on-a-step) | A cast bar ends on a step | Measured |
| [CAST-3](#cast-3-a-cast-speed-bonus-counts-as-extra-alacrity) | A cast-speed bonus counts as extra Alacrity | Unclear, needs a retest |
| [UNLOCK-1](#unlock-1-gaining-a-needed-buff-costs-02-s) | Gaining a needed buff costs 0.2 s | Measured |
| [UNLOCK-2](#unlock-2-a-cooldown-reset-costs-02-s-only-when-it-comes-late) | A cooldown reset costs 0.2 s only when it comes late | Measured |

---

## Steps

### STEP-1: The server acts every 0.1 s

**Rule.** The game's server works in steps of 0.1 s. Something due between two steps happens on the next one.

**How we tested it.** 17 training-dummy logs from different specs, looking at when channel ticks were written.

**What we saw.** Counted from the start of their own channel, 1,133 of 1,253 ticks (90%) sat within 0.02 s of a 0.1 s mark.
Counted on the log's own clock, the same ticks were spread evenly. So the rounding is done by the game, not by the log.

**What the sim leaves out.**
- A press made while you are idle starts partway through a step, so its timers can end one step later. In the user's
  Darkness test, Depredating Volts ticked at 1.0 / 1.9 / 2.8 s in 10 of 10 casts pressed during the GCD, and in 0 of 13
  pressed from idle. A rotation always has the next press waiting, so the sim only models that kind.
- We count steps from each channel's, cast's or effect's own start, because the logs don't show when the server's steps fall.
  That is assumed.

**Evidence:** `frame_timing_evidence.md` 3.1 and 8.3. **Code:** `events.py :: SERVER_FRAME, frame_ceil`.

---

## Channels

### CHANNEL-1: A tick lands on the next step

**Rule.** A tick happens on the first step at or after its exact time. At a 0.93 s interval the ticks come at 1.0, 1.9 and
2.8 s, so the gaps are 1.0, 0.9 and 0.9 s. The number of ticks and the length of the channel don't change.

**How we tested it.** We compared three explanations on 1,116 ticks from 15 logs. The table shows how many ticks each one
places within 0.02 s of the log.

| Explanation | One speed per log | Own speed per cast |
|---|---|---|
| Ticks land at their exact time | 39.6% | 54.9% |
| Ticks land on the nearest step | 59.8% | 72.4% |
| **Ticks land on the next step** | **72.2%** | **88.4%** |

**What else points the same way.**
- Cascading Debris ticked at 0.9 / 1.8 / 2.6 s in 29 of 47 casts. Evenly spaced ticks can't do that.
- Burning can only trigger once per tick interval. In three Arsenal logs it failed on 36 of 109 ticks that came 0.9 s after
  the one before. With evenly spaced ticks it would never fail. This doesn't depend on the log's clock at all.

**What doesn't fit.** About one tick in ten. Most are off by exactly one step, because Alacrity changed or the cast started a
step late.

**Evidence:** `frame_timing_evidence.md` 3.2 to 3.6 and 4.1. **Code:** `events.py :: channel_frame_time, ChannelEffectTick`.

### CHANNEL-2: A channel ends on a step

**Rule.** The channel itself also ends on the next step, so its last tick is never cut off.

**How we tested it.** 186 channels in the logs that ran out by themselves, and 10 casts by the user at 10.5% Alacrity
(Blazing Bolts and Sweeping Blasters).

**What we saw.**
- The last tick sat on a step in 171 of 186.
- In 42 of them the log can tell a step from the exact end. The tick came clearly after the exact end in 28 and clearly
  before it in none.
- In the user's test the exact end was 2.715 s. All 10 last ticks came at 2.775 to 2.809 s, which is the 2.8 s step.
- In 308 full channels, no press ever came before the last tick.

**What we ruled out.** Ending the channel at its exact time. We tried that first. It matched 55% of ticks when we replayed
logged fights, against 77% for this rule.

**Evidence:** `frame_timing_evidence.md` 4.5. **Code:** `events.py :: ChannelEndEvent`, `abilities.py :: Ability._start_channel`.

### CHANNEL-3: A press just before the last tick keeps that tick

**Rule.** Press your next ability up to 0.1 s (one step) before a channel's last tick, and the game ends the channel at
once but still gives you the tick. Press much earlier and you lose it. We call this the **early end**.

**How we tested it.** 12 logs, plus the user's own tests on 2026-12-09 and 2026-12-10.

**What we saw in the logs.** 188 channels ended by a press near the last tick:

| Last tick | Casts |
|---|---|
| Came one step early | 151 |
| Came on its own step | 27 |
| Came two steps early | 7 |
| Was lost | 3 |

**What the sim assumes.**
- **It only uses one step.** Two steps early is unreliable: it kept the tick in 7 of 7 casts in one Arsenal test, but lost
  it in two Cull casts and one later Arsenal cast. One step is the common case, and a rotation presses at exactly
  that moment.
- **It does this every time it can.** Logged players do it in 35% of such presses (CHANNEL-5). The run config
  `enable_channel_early_end` turns it off.
- **Off-GCD abilities can't do it.** No log shows one doing it.
- **The press is checked again after the tick,** because the tick can use up the resource the press needed.

**Evidence:** `frame_timing_evidence.md` 4.7, 8.1, 8.2 and 8.3. **Code:** `events.py :: EARLY_END_FRAMES, channel_pull_time`,
`abilities.py :: finish_channel`, `rotation.py :: early_end_open`.

### CHANNEL-4: What the next timers count from after an early end

**Rule.** Ending a channel early gains you little or nothing on the next press, because the new timers don't start at the press:

| Timer | Counts from | How sure |
|---|---|---|
| GCD of an instant | the press, or the exact time the last tick was due if that is later | Measured |
| GCD of an ability with a cast bar | the moment the channel would have ended | Measured, roughly |
| Cooldowns and recharges | the moment the channel would have ended | **Assumed** |

**How we tested it.** The user's Arsenal tests at two Alacrity values, two Takedown casts, and 13 usable casts from other logs.

**What we saw.**
- *Instants:* the rule fits 13 of 13 logged casts. Counting from the channel's normal end fits only 7.
  One cast speaks against it: a Lethal Shot made instant by Snap Shot.
- *Cast bars:* a bar that ends a channel mostly takes one step longer than a queued one (12 of 15 Lethal Shots, 12 of 22
  Tracer Missiles). The sim starts the bar at the press, so the bar itself can end a step too soon. This is open in `TODO.md`.
- *Cooldowns:* no log shows it either way.

**Correction, 2026-12-25.** A comment in `events.py` used to mark the cooldown part as measured. It never was.

**Evidence:** `frame_timing_evidence.md` 8.3. **Code:** `abilities.py :: Ability.apply_cooldown_locks, early_end_clock_start,
early_end_gcd_start`.

### CHANNEL-5: Recasting the same channel does not end it early

**Rule.** The early end only works with a different ability. Casting the same channel again waits for its full length.

**How we tested it.** 128 raw logs with Force Lightning, Maddening Torrent and Telekinetic Throw, looking at presses made right at
the last tick.

| Next press | Ended the channel early |
|---|---|
| Another ability | 1,004 of 2,837 (35%) |
| The same channel | 19 of 2,227 (1%) |

**What we don't know.** Why the game treats them differently. Penetrating Blasts is left out: recast into itself, it always
comes about 0.4 s late, so it can't show this.

**Correction.** The first count gave 47% instead of 35%. It mistook the next cast's first hit for the old channel's last tick.

**Evidence:** `frame_timing_evidence.md` 8.4. **Code:** `rotation.py :: recast_waits_for_end`.
**Tests:** `test_channel_early_end.py`.

### CHANNEL-6: A channel ended early counts as completed

**Rule.** After an early end, effects that need a completed channel still happen, such as Maddening Torrent's Deathmark and
Force Torrent's Force. A channel cut short before that moment does not count.

**How sure. Assumed.** No log shows it either way. The user chose it on 2026-12-13, because the press and the last tick fall on the
same server step, so the channel ran its full length.

**What would settle it.** A log where Maddening Torrent or Force Torrent is ended early by another ability.

**Code:** `abilities.py :: finish_channel`. **Tests:** none. The CHANGELOG names `test_early_end_success.py`, but that file is not in
the repo and never was in git.

### CHANNEL-7: A tick due at the same moment as a cancel still lands

**Rule.** If a channel is cut on the very step a tick is due, the tick lands first. All later ticks are lost.

**What we saw.** The last tick, the cancel line and the next press share the same millisecond in the logs (Wounding Shots,
Cull). These are the 27 casts "on its own step" in CHANNEL-3.

**Evidence:** `frame_timing_evidence.md` 4.7. **Code:** `abilities.py :: finish_channel`.

### CHANNEL-8: Channel speed is fixed at the start and also speeds up the ticks

**Rule.** A channel's length and tick speed are set when it starts and don't change while it runs. A buff that shortens the
channel speeds up its ticks as well, so you don't lose any.

**What we saw.**
- Penetrating Blasts keeps its 5 ticks under Sniper Volley's 10% speed bonus.
- Blazing Bolts' first hit gives a speed buff. The user confirmed in game that it doesn't change the channel that gave it.

**Not settled: how the bonus adds up.** The sim adds it to Alacrity: Force Lightning under Polarity Shift takes
3.0 / (1 + 0.1052 + 0.20) = 2.30 s. The older notes call this confirmed over multiplying, which gives 2.26 s. But both end on
the 2.3 s step, and all three ticks land on the same steps too, so that test can't tell them apart. See CAST-3.

**Code:** `abilities.py :: Ability._start_channel, channel_tick_interval`, `entities.py :: Player.calculate_channel_duration`.
**Tests:** `test_channel_effect_ticks.py`, `test_cast_channel_alacrity_bonus.py`.

---

## Cast bars

### CAST-1: A cooldown starts when the cast bar finishes

**Rule.** The cooldown of an ability with a cast bar starts when the bar finishes, not when you press the key. A cancelled cast
costs no cooldown.

**Why we looked.** A player pointed out that the sim used Ambush sooner than the game allows. The sim had started every
cooldown at the press since its first version, from when all casts were instant. Nobody had ever decided or tested that.

**How we tested it.** The user's Marksmanship dummy log of 2026-12-24, with Ambush at a 7.0 s cooldown (20 gaps).

**What we saw.** The shortest gap was 7.01 s from the end of the bar, and 8.61 s from the press. A cancelled Ambush was pressed
again 0.9 s later.

**How sure.** Measured on Ambush only, and used for every cast bar. Assumed: channels start their cooldown at the press, and
abilities with charges spend the charge at the press.

**Effect.** Marksmanship lost 9.8% DPS and Lightning 3.8%, so older numbers for those specs are too high.

**Evidence:** `CHANGELOG.md`, 2026-12-24. **Code:** `events.py :: CastFinishEvent`, `abilities.py :: Ability.start_cooldown`.
**Tests:** `test_cast_cooldown_start.py`.

### CAST-2: A cast bar ends on a step

**Rule.** A cast bar ends on the first step at or after its exact cast time.

**What we saw.** Casts that were queued behind another ability, in the user's tests:

| Cast | Exact time | Took |
|---|---|---|
| Lethal Shot | 1.3886 s | 1.4 s in 20 of 21 |
| Tracer Missile | 1.1574 s | 1.2 s in 5 of 5 |

**Evidence:** `frame_timing_evidence.md` 8.3. **Code:** `events.py :: cast_finish_time`.

### CAST-3: A cast-speed bonus counts as extra Alacrity

**Rule the sim uses.** A cast-speed bonus such as Polarity Shift's 20% is added to Alacrity:
`cast time / (1 + Alacrity + bonus)`. The other candidate multiplies them: `cast time / ((1 + Alacrity) x (1 + bonus))`.

**How it was tested.** In game on 2026-12-06: Chain Lightning (2.5 s) at 10.52% Alacrity. The notes only say `2.415 - 2.045 = 0.370 s`.
We read that as the cast without and with Polarity Shift; the log itself is not named.

**How sure. Unclear.** The older notes say 0.370 s fits adding (0.361 s expected) better than multiplying (0.393 s). Recalculated
on 2026-12-25, the expected values come out differently, and the result no longer favours adding:

| | Adding | Multiplying | Logged |
|---|---|---|---|
| Expected difference in the notes | 0.361 s | 0.393 s | 0.370 s |
| Recalculated from exact cast times | 0.347 s | 0.377 s | 0.370 s |
| Recalculated with bars ending on steps (CAST-2) | 0.3 s | 0.4 s | 0.370 s |

The shorter time by itself does lean towards adding: 2.045 s is closer to a 2.0 s step than to 1.9 s. So the rule may well be right; the
test just doesn't prove it. The formula is frozen (`AGENTS.md` rule 1), so nothing was changed.

**What would settle it.** The two rules put a queued Chain Lightning under Polarity Shift on different steps: 2.0 s for adding,
1.9 s for multiplying. Ten queued casts at 10.52% Alacrity would show which.

**Code:** `entities.py :: Player.calculate_cast_time`. **Tests:** `test_cast_channel_alacrity_bonus.py` (they check the formula
as written, not the game).

---

## Unlocks

The full story, with all tables and open questions, is in [`unlock_delay_case.md`](unlock_delay_case.md).

### UNLOCK-1: Gaining a needed buff costs 0.2 s

**Rule.** If an ability needs a buff, you can cast it about 0.2 s after you gain the buff, not at once. This also holds when
the buff arrives during the GCD or just as a cast bar ends.

**How we tested it.** The user's dummy tests, 62 older logs from many players, and one more player's log that was only checked after
the rule was written.

**What we saw.**

| Case | Cast within 0.05 s |
|---|---|
| Ambush, then Followthrough, buff was missing (older logs) | 0% of 2,099 |
| Same, but only the cooldown was reset (UNLOCK-2) | 71% of 104 |
| All delayed cases of the extra player | 0 of 147 |

In the user's 25 rounds of Followthrough after Penetrating Blasts, 17 came 0.15 to 0.25 s after the last hit and none came sooner.

**Why it happens.** The user pressed Followthrough once, halfway through a Snipe. With the buff already up, it went off as the
Snipe ended. With the buff missing, nothing happened, although that same Snipe then gave the buff. So the game throws the press
away while the buff is missing. The 0.2 s is probably the trip to the server and back, which is a guess.

**What we ruled out.**
- *The log is just late.* Corrosive Dart's extra tick shows when the hit really lands, and it agrees with the delay.
- *A fixed list of abilities.* The same rule explains Followthrough, Takedown, Assassinate, Hew and Dual Saber Throw.
- *A delay after every unlock.* Wrong for cooldown resets, see UNLOCK-2.

**How sure.** Measured, but every controlled test was at 30 ms ping. 0.1 s also happens, so 0.2 s is the most common delay and not a
hard limit.

**Not covered (assumed to have no delay).** Off-GCD abilities, gaining resource or charges, and the target's health dropping.

**Code:** `unlocks.py`, run config `unlock_delay`. **Tests:** `test_unlock_delay.py`.

### UNLOCK-2: A cooldown reset costs 0.2 s only when it comes late

**Rule.** While the GCD or a cast bar is running, the game holds your press and uses it the moment that ends. If a proc resets the
cooldown before then, you lose nothing. If the reset comes after that, you wait 0.2 s. A channel does not hold a press, so a
reset on its last tick is always late. A cooldown that simply runs out has no delay.

**What we saw.**

| Case | Result |
|---|---|
| Reset as a cast bar ends: Ambush, then Followthrough with the buff already up | 71% of 104 within 0.05 s |
| Same: two Snipes, then Followthrough | 66% of 937 within 0.05 s |
| Reset while free to act: Dual Saber Throw after a Pulverize proc | 0.100, 0.195, 0.196 and 0.200 s |

**How sure.** Measured on several classes. That a press on cooldown is really held was seen in one single-press test, and fits
Chain Lightning, which went off within 0.05 s in 36 of 60 casts after Lightning Storm reset it.

**Code:** `unlocks.py :: held_press_time, is_late, note_cooldown_reset`. **Tests:** `test_unlock_delay.py`.
