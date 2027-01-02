# Step timing for channels: evidence for and against

Status: 2026-12-10. Covers the run config switch `enable_frame_timing` (on by default since 2026-12-09;
the short case for it: `docs/frame_timing_case.md`). Rules and code live in
`docs/engine_mechanics.md` (sections 2, 6.6, 11.2 step 8, 17); history in `CHANGELOG.md` (2026-12-09 and 2026-12-10 entries).
Logged players are named by spec and a letter only.

## 1. What the change claims

With the switch on:

1. **Channel ticks on steps [log].** Tick k of a channel lands at `start + ceil(k x interval / 0.1) x 0.1`,
   counted from that channel's own start. Length, interval and tick count come from the same (frozen) formulas;
   only the placement moves.
2. **Channel end on its step [log].** The channel ends at `start + ceil(length / 0.1) x 0.1`; a tick on that
   step runs before the channel closes, so no counted tick is lost. (An exact end was tried first; 4.5 shows why
   it was dropped.)
3. **Same-moment tick on a clip / cancel / interrupt lands [log].** A tick due at the same time as the cancel
   (within 0.0001 s) lands first. Every later tick is dropped, as without steps.
4. **Proc rate limits stay on exact time [log].** `(interval_61 + stat 229) / (1 + Alacrity)`, never rounded.
5. **Same-time order [log].** Events on one step resolve in the order they were exactly due (since 2026-12-22; before, DoT
   ticks and effect expiries always went first). Counts: `engine_mechanics.md` section 2.
6. **Early end [log]** (added 2026-12-09, 8.2). A press from one step before a channel's last tick's step ends
   the channel and fires that tick at once (the "early pull", 4.7, 8.1); rotations press at that moment.

7. **The GCD after an early end [log]** (added 2026-12-10, 8.3). An instant's GCD counts from the later of the press
   and the last tick's exact due time, and ends on the first step at or after that time plus the exact GCD.
8. **Cast bars end on their step [log]** (added 2026-12-10, 8.3). A cast bar ends on the first step at or after its
   exact cast time, counted from its start.

What it does **not** claim: DoT ticks on steps (added 2026-12-22, `docs/engine_mechanics.md` 7.5), the late start of a cast bar that cuts a channel short, an early end
of two steps (all open in `TODO.md`).

## 2. Data

- 63 live combat logs (Parsely exports), the same set as the ParsesClaude comparison. The channel analysis uses
  the 17 parses whose player casts a ticking channel often:

  | Spec | Parses | Channel | Logged tick interval (median) |
  |---|---|---|---|
  | Arsenal | A, B, C | Blazing Bolts | 0.88-0.91 s |
  | Darkness | A, B | Depredating Volts | 0.90 s |
  | Kinetic Combat | 1 | Cascading Debris | 0.85 s |
  | Saboteur | 1 | Speed Shot | 0.90 s |
  | Engineering | A, B | Series of Shots | 0.90 s (hits logged late, 4.2) |
  | Balance | 1 | Telekinetic Throw | 0.60 s |
  | Madness | A, B | Force Lightning | 0.60 s |
  | Sharpshooter | A, B | Penetrating Rounds | 0.37 s |
  | Marksmanship | 1 | Penetrating Blasts | 0.37 s |
  | Dirty Fighting | A, B | Wounding Shots | 0.90 s |
  | Virulence | 1 | Cull | 0.90 s |

- "Full channel" below means a cast with no cancel / interrupt line before its last tick.
- Log times are written by the client. They carry tens of ms of jitter, and some first hits after an
  activation log up to 0.2 s late. Every argument below states whether it depends on timestamps or only on
  counts.
- "Within 0.02 s" is the hit criterion everywhere: a logged tick counts as matched when it is within 0.02 s of
  the model's time.

## 3. Arguments for

### 3.1 The rounding is the server's, not the log writer's (timestamps)

If the log writer rounded times, every time would sit on a 0.1 s mark of the log clock. It does not:

| Times (ms within each 0.1 s, 10 ms bins: 0-9 ms, 10-19 ms, ...) | Counts |
|---|---|
| Player presses, absolute | 382 310 326 347 387 458 406 389 408 444 |
| Channel ticks, absolute | 133 107 97 99 131 136 130 165 146 109 |
| Channel ticks, measured from their cast's start | **304** 49 15 14 30 10 19 32 **155 625** |

Absolute times are spread evenly. Measured from each cast's start, 1,133 of 1,253 ticks (90%) sit within 20 ms
of a 0.1 s mark. The grid belongs to each channel's start, which is what the rule says.

### 3.2 The rule beats every alternative, in every parse (timestamps)

Share of ticks within 0.02 s, best tick interval per parse, entry hit excluded:

| Parse | Casts | Exact `k x dt` | **Steps from start** | Each tick = previous + `ceil(dt)` | Fixed 0.1 s grid of the log clock |
|---|---|---|---|---|---|
| Arsenal A | 10 | 30.0% | **46.7%** | 26.7% | 26.7% |
| Arsenal C | 22 | 43.9% | **48.5%** | 43.9% | 6.1% |
| Darkness A | 42 | 34.1% | **76.2%** | 32.5% | 38.9% |
| Darkness B | 41 | 39.0% | **85.4%** | 30.1% | 47.2% |
| Kinetic Combat | 47 | 51.1% | **66.0%** | 51.1% | 29.8% |
| Saboteur | 32 | 39.6% | **84.4%** | 28.1% | 29.2% |
| Balance | 16 | 37.5% | **75.0%** | 22.9% | 14.6% |
| Madness A | 19 | 35.1% | **80.7%** | 28.1% | 66.7% |
| Madness B | 20 | 30.0% | **71.7%** | 25.0% | 31.7% |
| Sharpshooter A | 33 | 44.2% | **66.1%** | 43.6% | 22.4% |
| Sharpshooter B | 19 | 43.2% | **65.3%** | 41.1% | 34.7% |
| Marksmanship | 30 | 44.0% | **62.7%** | 43.3% | 14.0% |
| Dirty Fighting A | 8 | 50.0% | **87.5%** | 29.2% | 50.0% |
| Dirty Fighting B | 15 | 40.0% | **100.0%** | 33.3% | 53.3% |
| Virulence | 5 | 40.0% | **86.7%** | 33.3% | 46.7% |

(Arsenal B has fewer than 5 full channels and is left out of this table.)

The same comparison with each model given the same extra freedom, all 1,116 ticks of these parses:

| Model | One interval per parse | Own interval per cast | ... and a start up to one step late |
|---|---|---|---|
| Exact | 39.6% | 54.9% | 77.2% |
| Nearest step (`round`) | 59.8% | 72.4% | 88.9% |
| **Steps, rounded up** | **72.2%** | **88.4%** | **90.9%** |

Rounding up wins at every level. Rounding to the nearest step is the closest rival, and it predicts the wrong
gap order: at a 0.93 s interval it gives 0.9 / 1.0 / 0.9 s, the logs show 1.0 / 0.9 / 0.9 s.

### 3.3 Mid-channel gaps come in whole steps (timestamps, first tick excluded)

Gaps between consecutive ticks after the first (so a late-logged first hit cannot cause them), all parses, counts
per 10 ms (only values with 8 or more):

`0.29: 16, 0.30: 93, 0.31: 22, 0.39: 21, 0.40: 121, 0.41: 43, 0.50: 8, 0.60: 51, 0.61: 22, 0.80: 22, 0.81: 12,
0.89: 45, 0.90: 212, 0.91: 87, 0.92: 17`

The Sharpshooter / Marksmanship tick interval is about 0.367 s. Exact timing puts every one of those gaps at
0.37 s. The logs show 0.30 s and 0.40 s gaps (93 + 121) and fewer than 8 in any bin from 0.33 to 0.38 s. Only
rounding to steps splits one interval into two gap values. Jitter or client lag would smear gaps, not split them.

### 3.4 A pattern that exact timing cannot produce at all (Kinetic Combat)

29 of 47 full Cascading Debris casts tick at **0.9 / 1.8 / 2.6 s** (for example `0.895 1.791 2.615`,
`0.894 1.808 2.610`). Gaps 0.9 / 0.9 / 0.8 cannot come from evenly spaced ticks. Under the rule, they come from
any interval in 0.851-0.867 s. Five more casts show 0.9 / 1.8 / 2.7 s, the same rule at 0.867-0.9 s (a buff
missing). The best exact fit (0.86 s) misses each tick by 0.035-0.07 s, always on the same side.

### 3.5 Burning procs depend on the gap (counts, not timestamps)

This is the argument that does not rest on log times. Blazing Bolts and Tracer Missile hits proc Burning
(Priming Shot) under a rate limit equal to the Blazing Bolts tick interval. A procced Burning is a damage line,
so the counts are reliable even when the times are not.

- If ticks were evenly spaced, every gap would equal the limit, and Burning would proc on every tick.
- The logs show Burning blocked on some ticks, and the block rate tracks the logged gap. Ticks after the first,
  where the previous tick procced and no Tracer Missile hit came in between:

  | Logged gap | Arsenal A proc / blocked | Arsenal B | Arsenal C | Total | Blocked |
  |---|---|---|---|---|---|
  | 0.7 s | 0 / 4 | 0 / 10 | - | 0 / 14 | 100% |
  | 0.8 s | 1 / 13 | 5 / 12 | 3 / 9 | 9 / 34 | 79% |
  | 0.9 s | 23 / 14 | 19 / 10 | 31 / 12 | 73 / 36 | 33% |

- If logged gaps were noise around one real gap, the block rate could not depend on them. So the server's gaps
  are uneven, and they are uneven in the way the rule predicts.
- The 0.7 / 0.8 s rows alone do not decide: exact timing plus the queued early end of a channel (4.7)
  also gives short, blocked gaps. The 0.9 s row decides: with exact timing a mid-channel gap equals the limit and
  never blocks, yet 36 of 109 were blocked.
- The 33% at 0.9 s also fits: a 0.9 s mid-channel gap happens both for players running a tick above 0.9 s
  (ticks 1.0 -> 1.9, limit ~0.93 s: blocked) and at or below 0.9 s (limit <= 0.9 s: passes). The three players'
  logged intervals are 0.88-0.91 s, and Alacrity buffs come and go.

### 3.6 Tick 1 never blocked: a prediction that held (counts)

The rule puts tick 1 at `ceil(interval)`, never earlier than one interval after the entry hit. With the limit
equal to the interval, tick 1 can never be blocked, whatever its logged gap. Logs: **110 of 110** first ticks
procced Burning, at logged gaps of 0.8 / 0.9 / 1.0 / 1.1 s, while later 0.9 s gaps were blocked a third of the
time (3.5). The entry hit does start the limit: in the 3 casts where a Tracer Missile hit came 0.1-0.3 s before
it, the entry hit shows no Burning. Exact timing also never blocks tick 1, so this point confirms the rule rather
than ruling out exact timing on its own.

### 3.7 Replays of the logged fights (sim vs log, damage)

Each logged fight was replayed in the sim (`tools/parsely_replay.py`, presses at their logged times), 5 seeds,
switch off vs on, with the channel end exact.

Ticks matched within 0.02 s:

| Parse | Off | On |
|---|---|---|
| Arsenal A / B / C | 20.0 / 8.3 / 25.8% | 60.0 / 50.0 / 78.8% |
| Darkness A / B | 24.3 / 24.4% | 75.2 / 82.8% |
| Saboteur | 23.4% | 61.2% |
| Balance | 4.2% | 58.3% |
| Madness A / B | 3.8 / 1.9% | 64.2 / 53.7% |
| Dirty Fighting A / B | 37.5 / 33.3% | 87.5 / 100.0% |
| Virulence | 26.7% | 86.7% |
| Kinetic Combat | 3.7% | 2.0% (see 4.3) |

Burning (Priming Shot) hits, sim vs log (this is the overestimate that started the investigation):

| Parse | Log | Switch off | Switch on |
|---|---|---|---|
| Arsenal A | 303 | 317 (+4.6%) | 301 (-0.7%) |
| Arsenal B | 288 | 303 (+5.2%) | 289 (+0.3%) |
| Arsenal C | 306 | 316 (+3.3%) | 300 (-2.0%) |

Sum of |sim - log| hits over all abilities, off -> on: Arsenal 38 -> 25, 21 -> 10, 20 -> 13; Darkness 15 -> 14,
23 -> 23; Madness B 42 -> 36; Dirty Fighting B 127 -> 123; Madness A, Saboteur, Kinetic Combat unchanged.
Worse: Balance 104 -> 111, Dirty Fighting A 161 -> 163, Virulence 87 -> 92 (see 4.4).

Presses after channels: identical to the switch-off case in every parse (the channel end is unchanged).

### 3.8 Same-time order (counts)

In the Hatred logs, Crushed keeps its last tick when Eradicate is pressed again on that step (5.98 ticks per
cast). The shortest gap between Raze procs is 8.40 s, exactly where its lockout ends. Both need the DoT tick or
expiry to resolve before the press at the same time.

## 4. Arguments against, and limits

### 4.1 Misses remain, and they are whole steps

Errors of the rule (log minus model, one interval per parse), 10 ms bins: 827 ticks within 0.02 s, 145 at
exactly -0.10 s, 40 at +0.09 / +0.10 s, about 100 elsewhere. Misses are a step off, not scattered:

- Alacrity changes between casts. Example (Marksmanship, fitted 0.367 s): `0.39 0.70 1.09 1.40 1.80` is a
  cast at about 0.35 s with every tick one step earlier. With its own interval per cast the rule matches 88.4%.
- Some casts start one step late. Example: `0.50 0.80 1.09 1.50 1.80`. Allowing that, 90.9%.
  These are rare (11 of 271 cleanly fitted casts) and follow another press made just before: median 0.23 s
  after the previous press (7 of 11 under 1 s, often an off-GCD ability such as Burst Volley or Crouch), against
  a median of 1.40 s for on-time casts. Two actions close together seem to push the channel's start one step
  later. The sim does not model this.
- Left over (9%, by spec: Marksmanship 30 ticks, Darkness 26, Madness 18, Saboteur 15, Arsenal 8, Virulence 5),
  65 casts: 33 have a single tick off, 19 two, 13 three or more.
  - About 20 ticks miss the 0.02 s tolerance by 0.01 s, and some casts sit off by the same amount on every tick
    (`0.978 1.874 2.783`: -0.022 / -0.026 / -0.017 s), so their clock is offset, likely a press logged late.
  - Most of the rest are late, not early (+0.04 to +0.28 s against -0.05 to -0.22 s, about 2 to 1), the
    signature of client-side logging delay. Example: `0.992 1.891 2.86`, the last tick 0.06 s after its step.
  - A few casts are off by two steps on every tick (`1.031 1.93 2.825`): a start two steps late.
  - Off ticks share their 10 ms with a burst of other log lines a bit more often than matched ticks (34% vs 22%),
    a weak sign of delayed batches. Not proven.

Counter-point: exact timing with the same freedoms still matches far less (54.9% / 77.2%), and its misses are
not shifts of a whole step.

### 4.2 Series of Shots cannot decide

Series of Shots hits land 0.04-0.08 s after their step, by a varying amount, the entry hit included. Example
(Engineering A): `entry 0.063 | 1.047 1.932 2.842`. Corrected 2026-12-10: an earlier version called it a
projectile. The game data says it is not one: `abl.agent.series_of_shots` has no `invoke_projectile` action; its
hits come straight from the channel (entry, ticks 1-2, final hit on tick 3), with no delay field. The cause of the
lateness is unknown (log delay for this ability, or a delay the data does not show). With a delay fitted per
parse:

| Parse | Steps | Exact |
|---|---|---|
| Engineering A | 88% | 82% |
| Engineering B | 73% | 70% |

The rule fits, but the delay's spread (about +/-0.03 s) is as large as the difference between the models.
In-game test: `docs/frame_timing_changes.md` 4.6 (Test E).
A lead in the raw data (`data/extractor/live/extracted`, where the extractor drops `effAction_PlayAppearance`): in
Series of Shots the branch that deals the entry hit and ticks 1-2 (and the final hit's effect) plays an appearance
with `effParam_DependentOnCallingEffect` true before its `WeaponDamage`. Its mirror Speed Shot has no appearance
before its damage, and its hits are on time (entry hit median +0.001 s against +0.061 s, 99 against 198 logged
ticks). No other logged channel has a dependent appearance before its damage; Force Choke and Force Stasis have a
non-dependent one and are on time.
**Settled 2026-12-10 [log]: only the log line is late, not the hit.** Each Series of Shots hit procs Electrified
Railgun (Engineering), and the Railgun line is logged on the step: in the user's test (press 13:27:18.137) the
Railgun lines sit at +0.002 / 0.995 / 1.890 / 2.793 s, the Series of Shots lines 0.054-0.065 s later. In the
Engineering parses (66 casts, 263 hits with a Railgun line just before): the Railgun line comes a median 0.056 s
(0.043-0.069) before the Series of Shots line; 88% of Railgun lines are within 0.02 s of a 0.1 s mark counted
from the press, against 11% of Series of Shots lines. So Series of Shots' damage lands on the step like every
other channel's, and its own damage line waits for the appearance. Not the appearance alone, though: Sweeping Blasters has the
same layout (a calling-effect-dependent appearance before its damage) and its lines are on time in the user's log
(13:42:53, +0.001 / 1.006 / 1.908 / 2.807 s). Taking the Railgun times, Series of Shots fits
the rule as well as the other channels; the sim needs no change. Test E is no longer needed.
The dummy's health confirms it: the training dummy's own heal lines restore damage already taken, and they include
Series of Shots hits whose lines come later. 13:27:18.138 heals 8,016 (the entry hit, logged 18.204); 19.131 heals
14,216 = 2,078 + 7,980 + 4,155 (Railgun, tick 1 logged 19.189, Railgun logged 19.132); 20.930 heals 18,504 = 3,355 +
7,841 + 7,311 (Railgun, tick 2, final hit logged 20.986). So each hit was applied by the time of its Railgun line.
An earlier pass reported that this ability "fits no model"; that was a script error (it counted the entry hit
as tick 1).

### 4.3 The sim's stats do not match the logged players

The replay configs use generic or estimated gear. Sim tick intervals vs logs:

- Darkness, Dirty Fighting, Virulence: sim 0.929 s, logs 0.90 s.
- Madness, Balance: sim 0.6225 s, logs 0.60 s.
- Kinetic Combat: sim 0.929 s, log 0.85 s. Neither setting can match its ticks (3.7% -> 2.0%); this replay says
  nothing about the rule.
- Arsenal at the logged players' stats: the sim gives Blazing Bolts a 0.929 s tick but Burning a 0.912 s limit.
  The channel uses the channel-speed bonus (stat 257), the limit the instant-reduction bonus, and they differ
  there; in the logs they match. This is a stat-routing question for the user (`TODO.md`), not part of the rule.

So replay tick matches understate the rule, and replay hit counts mix the rule with gear differences.

### 4.4 Replay hit counts are mixed outside Arsenal

Balance, Dirty Fighting A and Virulence get slightly further from the log (3.7). Those fights' differences are
dominated by gear and rotation (Dirty Fighting A is off by 161 hits with the switch off), so these numbers cannot
confirm or refute the rule; they show it is not the main error in those replays.

### 4.5 The channel end: why it is on a step

The end was first kept exact (a [choice]), because replays with a step end made presses late. Three follow-up
tests reversed that; the code now ends channels on their step.

**(a) Where the last tick lands (logs only, no sim stats).** Channels that ran out on their own (no cancel line,
next press at least 0.05 s after the last tick), 186 casts. Ticks 1 to n-1 bound each cast's tick interval; that
bounds the exact end (`n x interval`) and the last tick's step.

- The last tick sits on a 0.1 s step in 171 of 186.
- Where step and exact end can be told apart (mostly Marksmanship / Sharpshooter, where 5 ticks pin the
  interval to about 0.01 s), the last tick lands **after the latest possible exact end** in 28 of 42 casts, every
  time on its step. It never lands before the earliest possible exact end. Example: interval 0.367-0.375 s,
  exact end 1.833-1.875 s, last tick logged at 1.897 s (step 1.9), next press at 1.998 s.
- The exact-end code clamps that last tick to the exact end, up to 0.1 s earlier than the game. Either the channel
  ends on the step, or its last tick still fires after the end. With the second, a queued press could come
  before the last tick; across 308 full channels, no press ever does.

**(a2) The user's test, 2026-12-10 [log].** Arsenal at 10.5% Alacrity in combat (7.50% sheet + 3% High Velocity
Gas Cylinder): Blazing Bolts and Sweeping Blasters, 3.0 s, 1.0 s ticks, exact end 2.715 s, step end 2.8 s. In 10
casts left to run out (6 Blazing Bolts, 4 Sweeping Blasters, no cancel line), measured from the entry hit, the last
tick lands at 2.775-2.809 s: 0.06-0.09 s after the exact end, within 0.025 s of the step, in 10 of 10. Tick 1
lands at 0.973-1.006 s (exact 0.905). In the one cast with a press waiting, the press came 0.001 s after the last
tick, at 2.808 s. The four casts pressed from idle at 13:44 sit about 0.02 s before their steps on every tick.

**(b) Replays with each player's Alacrity matched to the log.** Each replay's Alacrity rating was set so the
sim's usual tick interval falls inside the log's (11 replays recalibrated; Arsenal C's own rating already fit).
Ticks within 0.02 s, all 12 replays, 5 seeds: off 3.8%, exact end 55.4%, **step end 77.0%**. Casts with every
tick matched, step end vs exact end: Darkness 65-69% vs 0%, Dirty Fighting / Virulence 60-100% vs 0%, Madness
44-63% vs 0%, Arsenal C 95.5% vs 36.4%.

**(c) What made presses late in the step-end replays.** Most channels are ended by the ability queue: a press
waiting in the queue ends the channel shortly before its last tick and that tick fires at once (the queued early
end, or "early pull", 4.7). The replay did not do that, so a press had to wait for the sim's end. With matched Alacrity alone, the step end still made
presses late (more than 0.1 s late: Arsenal B 8 -> 79, Dirty Fighting B 4 -> 39, Virulence 37 -> 154). Adding the
pull to the replay (scratch patch, same for every version; modelled as a time window before the end) removes
almost all of it:

| Pull window | Presses > 0.1 s late: exact end | step end |
|---|---|---|
| none | 320 | 648 |
| 0.15 s | 159 | 168 |
| 0.2 s | 124 | 156 |
| 0.3 s | 105 | 113 |

With a 0.15 s window, Arsenal B, Dirty Fighting B and Virulence show no difference between the two ends. What
remains is mostly Madness; the gap shrinks as the window widens, but the Madness players' queued ends are one step
early like the others (4.7), so a longer pull is not the cause. The
earlier replay result against the step end came from the missing pull, not from the end rule.

**Remaining doubt.** The queued early end is not in the engine. It is not universal (the Darkness and Kinetic
Combat players never show it, 4.7), and what decides between an early and an on-time end for a queued press is not known yet. Burning hits in the matched replays: Arsenal B 286
(exact) / 287 (step) vs 288 logged; Arsenal C 299 / 304 vs 306; Arsenal A 284 / 283 vs 303 (Arsenal A's stats
still disagree with the log, 4.3).

### 4.6 The rate-limit rule and the step rule lean on the same data

3.5 shows the server's gaps are uneven, which needs both rules: ticks on steps and the limit on exact time. If
the limit were also rounded to steps, steps would produce no blocking at all. The blocking seen in the logs is
what shows the limit is not rounded, so these two rules are tested together, not separately.

### 4.7 Not modeled, and could move numbers

- **Queued early end of a channel ("early pull").** A press made near the end of a channel ends it, usually one
  step before its last tick is due, and that tick fires at once, on the same millisecond as the cancel line and
  the next press (Virulence Cull `1.0 / 0.9 / 0.8` in 26 of 30 casts). The press is often one held in the ability
  queue, but the queue only holds it until the GCD ends: a press earlier in the channel cuts it at once and the
  later ticks are lost (the user's test, 8.1). In the parses the pull lands one step early, almost never losing
  the tick. Needed to replay channel ends (4.5 c) and to price step ends in rotations (5.1). Measured in
  the logs: casts whose last tick shares its millisecond with a cancel line, with the last tick's earliest possible
  due step bounded by ticks 1 to n-1 (12 parses):

  | Last tick logged ... before its earliest due step | Casts |
  |---|---|
  | under 0.05 s (cancel on the due step: the same-moment rule) | 27 |
  | 0.05 to 0.15 s (one step early) | 151 |
  | 0.15 s or more (two steps early) | 7 |
  | ended before the last tick, tick lost | 3 (all Arsenal A) |

  So a pulled tick lands on a step too, almost always exactly one step early; every parse with more than one pulled cast has
  a median of 0.08-0.10 s. That fits the 0.15 s window of 4.5 c. It does not explain the Madness lateness left there: the Madness
  players also pull one step early (14 of 15 casts per player), so that lateness has another cause, not found.

  Channels that kept all their ticks, by how they ended (16 parses with 8 or more): in Arsenal, Madness and
  Virulence the pull is common (14-31 per parse), and when it does not happen the next press still comes within
  0.05 s of the last tick in 92 of 119 casts (the queue firing on time). Both happen for the same player and
  ability. The Darkness and Kinetic Combat players never pull (0 of 130 Depredating Volts / Cascading Debris casts)
  and press later (the user's test shows Depredating Volts can pull, 8.1, so this is how those players press): two of them mostly 0.25-0.5 s after the last tick, the third mostly 0.05-0.15 s, only 6 casts
  within 0.05 s. Engineering (Series of Shots) pulls once in 33. Open: whether some channels do not let the queue end them early, and what
  decides an early vs an on-time end for a queued press (the logs cannot pin the timing finely enough; an in-game
  test can).
- **DoT and buff ticks on steps.** The logs fit the same rule (203 of 252 DoT chains), not yet implemented.
- **Cast bars.** Queued cast bars end on their step, modelled since 2026-12-10 (8.3). A cast bar that cuts a channel
  short starts later than the press in the logs, likely the player's latency; the sim starts it at the press.

### 4.8 Sample size

Three Arsenal logs carry the proc evidence (3.5, 3.6). Some parses have few full channels (Virulence 5, Dirty
Fighting A 8, Arsenal A 10). The rule wins in every parse, but per-parse percentages for small parses are rough.

## 5. Effect on DPS

Switch off: every baseline run config unchanged (`tools/dps_baseline.py --compare`).

Switch on (ticks and end on steps), 15 fixed seeds per config, paired. "Engine now" is the code as it is;
"exact retry" adds a scratch patch to the rotation's stall retry (5.1):

| Config | Engine now | Exact retry |
|---|---|---|
| Dirty Fighting | +1.15% +/- 0.34 | -2.18% +/- 0.51 |
| Darkness | -0.66% +/- 0.55 | -0.66% +/- 0.55 |
| Arsenal (live copy, 16.5% Alacrity) | +0.73% +/- 0.55 | +0.72% +/- 0.54 |
| Arsenal at Arsenal A's stats | -1.82% +/- 0.41 | -1.54% +/- 0.36 |
| Arsenal at Arsenal B's stats | -2.26% +/- 0.49 | -2.26% +/- 0.49 |
| Marksmanship (live copy) | +0.36% +/- 0.24 | -0.27% +/- 0.08 |
| Hatred | 0 | 0 |
| Fury, Immortal, Lethality, Pyrotech, Annihilation, Carnage | 0 | not rerun |

With the end exact instead (engine now): Dirty Fighting -0.14%, Darkness 0, Arsenal live -0.20%, Arsenal A / B
-0.89% / -0.91%.

### 5.1 Why Dirty Fighting and Darkness move

**The Dirty Fighting gain is a sim artifact, on the switch-off side.** When the next rotation step is on cooldown
and the GCD is free, the rotation retries a flat 0.1 s later (`PlayerReady`, section 6 of `docs/engine_mechanics.md`),
not when the cooldown ends. In this config the sim's GCD is 1.3 s and Wounding Shots' cooldown 7.8 s (both whole
0.1 s steps), but with the switch off the channel lasts its exact 2.5888 s. The four GCDs after it end at 7.7888 s,
0.0112 s before the cooldown, and the retry casts at 7.8888 s: 0.089 s lost per Wounding Shots cycle, about 20
times per 5 minutes (1.2% of the fight stalled, 3 seeds). With the switch on the channel ends on its step (2.6 s),
the chain ends at exactly 7.8 s and the rotation never stalls (0 stalls in every config checked). So the +1.15%
measured how much the switch-off run loses to the retry, not a gain from steps. With the retry waking at the
cooldown's ready time (scratch patch), switch-off DPS rises from 53,473 to 55,302 and steps on cost 2.18%.
Marksmanship flips the same way (+0.36% to -0.27%). The retry is listed in `TODO.md`, not changed.

What the logs say about the retry: a press held by the GCD lands a median 0.004 s after the GCD ends (10,749 presses,
37% within 0.02 s), so the game fires a queued press at once, not on a later 0.1 s check. Presses held by a cooldown
alone are rare (26 in 63 parses; every base cooldown is a whole number of GCDs, so the two usually end together); 24
of them land within 0.05 s of the cooldown's end from the data, 2 at 0.05-0.1 s.

**Dirty Fighting's loss is Hemorrhaging Blast, at its debuff's 10 s end** (corrected 2026-12-10). Per ability
(exact retry, DPS over sim time): Hemorrhaging Blast -995 of -1,502, with 625.9 hits instead of 690.6 per fight;
nothing else moves more than -143. The 10 s debuff echoes bleed damage, and the rotation fits two Wounding Shots
into it. With steps on, the second one's first tick lands exactly 10.0 s after Hemorrhaging Blast, the moment the
debuff ends, with the bleed hits that land with it: about 50 hits per fight (20 seeds), none echoed. Without steps
and with the exact retry they land 0.011 s earlier, inside the debuff; the 0.1 s retry pushes them past its end.
The early end does not change it (modelled since 2026-12-09: 625 -> 620 echo hits), nor does the same-time order
(3.8; turned off, identical). With the debuff at 10.1 s (scratch), steps-on Dirty Fighting gains +1.3%. In the logs
the debuff lasts 10.0 or 10.1 s (33 of 35 applications within 0.03 s of one of the two), and in the Virulence
replays the sim undercounts these echoes with steps on or off (1,008 and 1,009 against 1,104 logged). Open in
`TODO.md` (timers of a whole number of steps end one step later).

**The Darkness change is a rotation cycle, within noise.** Maul is only used under Conspirator's Cloak, which
Thrash and Execution proc with a 10 s rate limit (exact time). With the switch off the priority rotation locks
into a cycle: most gaps between Cloak procs are 12-14 s (24.5 of 38 per fight). Steps shift GCDs by up to
0.1 s after each Depredating Volts, the cycle spreads (10-16 s), more Thrash / Execution casts fall inside the
limit, and Cloak procs drop from 34.7 to 27.4 per fight (Maul 33.9 to 25.5 casts). The freed GCDs go to Depredating
Volts, Execution and Shock, so the total moves -0.66% +/- 0.55, not clearly different from zero. This is the
priority list's sensitivity to small timing shifts, not a damage effect of steps.

## 6. Verdict

- **Channel ticks on steps counted from each channel's start:** strongly supported. It beats exact timing in every
  parse, explains gap splits that exact timing cannot produce (3.3, 3.4), and is backed by proc counts that do not
  rely on timestamps (3.5, 3.6). No test found against it; its misses are shifts of one whole step from Alacrity changes
  and late starts.
- **Limit on exact time:** supported, but only together with the step rule (4.6).
- **Channel end on its step:** supported (4.5): the last tick lands
  on its step after the exact end in every Marksmanship / Sharpshooter cast where that can be told, and matched
  replays fit ticks better (77% vs 55%) with presses nearly unchanged once the queued early end is replayed.
- **Same-moment tick on a cancel:** supported by same-millisecond log lines; a narrow rule (one moment, 0.0001 s).
- **Damage:** fixes most of the Arsenal Burning overestimate in replays (3.7); other specs move little. The
  Dirty Fighting and Darkness changes in rotations come from the sim's stall retry, the missing queued early end and a
  priority cycle, not from the step rule itself (5.1).

- **Early end (last tick one step early):** supported by 151 of 185 parse pulls and the in-game tests (4.7, 8.1,
  8.3).
- **An instant's GCD from the tick's due time after an early end:** supported by the Arsenal tests at two Alacrity
  values and 13 of 13 strict parse cases; one Virulence cast against (8.3).
- **Cast bars end on their step:** queued cast bars end on it in 25 of 26 casts on two characters (8.3). A cast bar
  that cuts a channel short starts later than the press, likely the player's latency; not modelled.

Open questions are in `TODO.md` ("0.1 s server steps: open items").

## 7. How the numbers were made

Scratch scripts (not in the repo), run on the cached parses:

| Section | What it does |
|---|---|
| 3.1, 3.2, 3.3 | Logger rounding, model comparison per parse, mid-channel gap histogram |
| 3.2 (second table), 4.1, 4.2 | Same freedoms for each model, miss profile, Series of Shots with a fitted delay |
| 3.4 | Cascading Debris patterns |
| 3.5, 3.6 | Burning proc / blocked by logged gap and tick number |
| 3.7, 4.5 | Replays with `tools/parsely_replay.py`, switch off vs on, 5 seeds |
| 4.5 (a) | Last-tick position of channels that ran out on their own, bounded by the earlier ticks |
| 4.5 (b, c) | Alacrity rating matched per replay; off / exact end / step end; queued early end as a 0.15 / 0.2 / 0.3 s window |
| 4.1 | Late starts vs the previous press; leftover ticks by size, sign and log-line bursts |
| 5 | Fixed-seed DPS, switch off vs on, 15 seeds; again with the stall retry woken at the cooldown's ready time |
| 5.1 | Per-ability DPS and hits, Cloak procs and gaps, Hemorrhaging Blast debuff length in the logs |
| 4.7 | Pulled last ticks: logged time vs earliest due step, per parse; channel ends by kind and next-press delay |
| 8.1-8.3 | The in-game test logs: per cast, ticks, cancel lines, cast ends and next presses, scored against each rule at the character's Alacrity |

## 8. In-game tests that would settle the open points

Planned with the user (2026-12-09). Each test is on a training dummy with combat logging on, Alacrity read from the
character sheet and kept steady (no adrenals, Polarity Shift, raid Alacrity buffs or Alacrity procs). Groups of
casts are separated by a 10 s pause so they can be told apart in the log.

1. **Queued early end vs press timing** (decides how to model the "early pull", 4.7). One channel that shows the
   pull in the logs (Force Lightning, Blazing Bolts, Cull / Wounding Shots) and one that never does (Depredating
   Volts or Cascading Debris). Per channel, 10 casts per group; in each cast press one GCD ability once (no
   spamming) at: (a) about 0.5 s before the channel ends, (b) about 0.2 s before, (c) as close to the end as
   possible, (d) about 0.3 s after the end, (e) spam it from the middle of the channel. Read per group: last tick
   one step early, on time, or lost; next press relative to the last tick.
2. **Tick spacing at a known Alacrity** (re-tests the core rule with the sim at the exact stats, 4.3). 20 casts of
   one channel, each left to run out, nothing pressed until about a second after the last tick.
3. **Same-time order** (3.8, optional). Hatred: press Eradicate again on the step Crushed's last tick is due;
   count Crushed ticks per cast.

### 8.1 Results: the user's test log (2026-12-09)

One log, training dummy. Corruption Sorcerer (Alacrity rating 2212): 5 Force Lightning casts followed by Shock.
Darkness Assassin (2154): 5 Depredating Volts casts followed by Shock, then 10 left to run out. Lightning
Sorcerer (3274): Affliction only. The log records when an ability went off, not when the key was pressed; the
casts follow the order of test 1, one per group (a) to (e). Times are from each cast's activation.

**Test 2, Depredating Volts left to run out (10 casts).** Corrected 2026-12-09: the first version used the Darkness
run config's level 85 (Alacrity 7.06%). The test characters are level 80. At level 80 the sim gives rating 2154
Alacrity 7.445%: a 0.931 s tick and a 2.792 s channel. With steps counted from the activation (the engine rule) that
predicts ticks at 1.0 / 1.9 / 2.8 s; exact timing predicts 0.93 / 1.86 / 2.79 s.

| Tick | Logged (10 casts) | Step rule, counted from the activation | Exact |
|---|---|---|---|
| last | 2.873-2.903 (median 2.899) | 2.8: 0 of 10 | 2.79: 0 of 10 |
| 2nd | 1.89-1.90 in 3, 1.99-2.00 in 7 | 1.9: 3 of 10 | 1.86: 0 of 10 |
| 1st | 0.99-1.01 in 5, 1.08-1.10 in 5 | 1.0: 5 of 10 | 0.93: 0 of 10 |

Neither rule fits. Every tick still sits on a 0.1 s mark from the activation (within about 0.01 s, one last tick
logged late at 2.975), so ticks and the end are on steps (4.1, 4.5), but the engine's step count does not match.
Patterns of the 12 Depredating Volts casts that ran out: 1.0 / 1.9 / 2.9 in 4, 1.1 / 2.0 / 2.9 in 5, 1.0 / 2.0 / 2.9
in 2, 1.0 / 1.9 / 3.0 in 1 (the late-logged one).

**A model that fits: the channel's clock starts part of a step after the activation.** Tick k at
`ceil((d + k x interval) / 0.1) x 0.1` from the activation, with one unknown d between 0 and 0.1 s per cast and the
sim's level-80 Alacrity. As d runs from 0 to 0.1 s it gives exactly four patterns: 1.0 / 1.9 / 2.8 (d under 0.008),
1.0 / 1.9 / 2.9, 1.0 / 2.0 / 2.9 and 1.1 / 2.0 / 2.9: the three logged ones and one that needs a very small d.
Casts it fits (each tick within 0.012 s, a cast with a cancel line may lose one step on its last tick, one small
timestamp shift per cast allowed): Depredating Volts 13 of 15, Force Lightning 4 of 5. The engine rule (d = 0) under
the same test: Depredating Volts 1 of 15, Force Lightning 3 of 5. The two misses are a cancelled cast with a first
tick at 0.79 s and the late-logged last tick. What d is in the game (a server step grid the activation is not
aligned with, or a delay before the clock starts) is not known; it is the step-phase question in 4.5. With d spread
over the step, ticks and ends land about 0.05 s later on average than the engine rule.

**Checked against the parses: the delayed clock does not hold there.** 3-tick channels that ran out, every tick within 0.02 s of a 0.1 s mark: each parse shows one main pattern (Darkness A 28 of 34, Darkness B 32 of 34, Cascading Debris 23 of 24, Speed Shot 25 of 25, Wounding Shots 7 of 7 and 15 of 15, Madness 75-82%). If d varied over the step from cast to cast, the best possible share for a 0.1 s mark pattern needs the interval to sit exactly on a step (0.900 s, Alacrity 11.1%, for 1.0 / 1.9 / 2.8) in every one of those parses, and Cascading Debris' 0.9 / 1.8 / 2.6 could reach at most 50% (observed 96%). The engine rule gives one pattern per Alacrity, which is what the parses show. The parses have no channel started from idle (every cast follows another press within 3 s); every cast in the user's test 2 did. The test's casts all started from idle; 8.3 explains their patterns (a press that did not wait starts part-way through a step).

**Test 1, a press during the channel.**

| Group | Force Lightning (Corruption) | Depredating Volts (Darkness) |
|---|---|---|
| (a) ~0.5 s early | channel cut at 2.38 s with Shock, last tick lost | cut at 2.40 s with Shock, last tick lost |
| (b) ~0.2 s early | last tick 2.904 on its step, Shock 0.001 s later, no cancel line | last tick **2.808, one step before its 2.9 s step**, with the cancel line and Shock |
| (c) at the end | last tick 2.803 on its step, with the cancel line and Shock | last tick 2.975 (its 2.9 s step, logged late), Shock 0.001 s later |
| (d) ~0.3 s late | Shock 0.31 s after the last tick | Shock 0.10 s after the last tick |
| (e) spam from mid-channel | channel cut at 1.435 s (the GCD's end), 2 ticks lost; Shock 0.20 s later | cut at 1.405 s, 2 ticks lost; Shock 0.20 s later |

What this shows:
- **A press does not wait for the channel.** Once the GCD is over, a press (or one held in the queue during the
  GCD) ends the channel at once, and every tick not yet due is lost (a, e). The queue only holds a press until the
  GCD ends.
- **The early pull is real and Depredating Volts allows it** (b): the last tick fired at 2.808 s with the cancel
  line and the press. With the engine rule at level 80 that is the end step (2.8 s), not one step early; the
  start-offset model above fits it as a pull from 2.9 s (d 0.070-0.099). One cast; it does not settle the pull. The Darkness parses never show it because those players pressed after the end, not because the channel
  forbids it (4.7).
- **Where the cut-off lies** between "pulled" (at most about 0.1-0.2 s before the tick, 4.7) and "lost" (0.4-0.5 s
  before) is not pinned down: the log has no key-press times. Many presses spread around the last 0.5 s would
  find it from the cut times alone.
- **Alacrity:** the Corruption Sorcerer at level 80 has 7.62% (rating 2212). Force Lightning casts 3 and 4 fit the
  engine rule (ticks 1.0 / 1.9 / 2.8); casts 1 and 2 tick a step later from tick 2 on (2.0 / 2.9). The start-offset
  model above fits cast 1 and not cast 2 (0.977 / 1.978 / 2.904).

**Affliction (Lightning).** Ticks land within 0.05 s of a 0.1 s mark counted from the application in all 26 (21 within
0.03 s),
but the gaps mix 2.7 and 2.8 s in a way no single interval fits from the application. One refresh (recast while
ticking) restarts the count: the old chain's next ticks would have been about 50.2 / 53.0 s, the new ones are
52.14 / 54.94 s. Not enough for the DoT rule.

### 8.2 The early end in the engine (2026-12-09)

Implemented with one step (`events.py :: EARLY_END_FRAMES`), as the user chose: only the earliest press that
keeps the tick matters for the sim, since a rotation presses at exactly that moment.

**DPS, early end off vs on** (steps on, `EARLY_END_FRAMES` 0 vs 1, 15 fixed seeds per config, paired; 0 steps
is the old behaviour, a press on the tick's own step):

| Config | Change | Seeds lower |
|---|---|---|
| Darkness | +1.99% +/- 0.62 | 4 / 15 |
| Dirty Fighting | +1.57% +/- 0.45 | 2 / 15 |
| Arsenal (live copy) | -0.87% +/- 0.74 | 10 / 15 |
| Marksmanship (live copy) | -0.22% +/- 0.20 | 4 / 15 |
| Fury, Hatred, Immortal, Lethality, Pyrotech, Carnage (live copy), Annihilation customs | 0 | 0 / 15 |

The Marksmanship loss is about one standard error and not broken down.

**Why Arsenal loses.** Per ability (live copy, 15 seeds, early end off -> on): Burning (Priming Shot) -243 DPS
(232.5 -> 224.3 hits), Rapid Shots +143 (8.3 -> 10.4 casts), Tracer Missile -364 and Heatseeker Missiles +246
(crit rate 41.4 -> 38.4% and 36.2 -> 41.1%: about two standard errors, not explained). The pulled last tick of
Blazing Bolts comes 0.7 s after tick 2 instead of 0.8 s, inside Burning's rate limit, so Burning procs on it in
25 of 112 casts instead of 108 of 117. The 0.1 s gained per cast goes to Rapid Shots, the filler, worth less than
the lost Burning. The three Arsenal parses show the same block: after a tick 2 that procced Burning, a pulled
last tick 0.7 s later never procs it (0 of 14), 0.8 s later in 7 of 29; a last tick that runs out 0.9 s later
procs it in 13 of 13. The logged players pull anyway (87 of 123 Blazing Bolts casts with all three ticks). So the
loss is the game's, not the model's: in the sim's rotation, pulling Blazing Bolts costs DPS. At each config's own seed
(`tools/dps_baseline.py`): Darkness -1.45% (a priority-cycle shift; the 15-seed mean is +1.99%), Dirty Fighting
+5.59%, Arsenal live copy -0.71% more (-2.79% -> -3.50% vs steps off), Marksmanship live copy -0.12%, the rest
0.00%.

**Replays, early end off vs on** (steps on, 3 seeds, 13 Parsely exports; the 3.7 scorer, checked again
2026-12-09). "Off" removes the early end entirely; misses and dodges count as ticks on both sides (Parsely's
`0 -miss` / `0 -dodge` rows, the sim's failed accuracy rolls); hit counts leave them out on both sides. A cast is
right when its tick count and every tick time (within 0.02 s of the activation) match the export.

| Channels in the export | Casts | Right, off | Right, on | Ticks right, off | Ticks right, on |
|---|---|---|---|---|---|
| Ended by a press (cancel row) | 200 | 14 | 137 | 361 of 593 | 496 |
| Ran to the end (no cancel row) | 246 | 160 | 161 | 556 of 735 | 558 |

Per export, casts ended by a press that match (off -> on): Arsenal A / B / C 3 / 7 / 0 -> 11 / 22 / 10 (of 28 / 31
/ 14); Madness A / B / C 1 / 1 / 0 -> 10 / 11 / 9 (of 19 / 17 / 15); Virulence A / B / C 0 / 0 / 1 -> 23 / 17 / 23
(of 26 / 19 / 30); Engineering 1 -> 1 (of 1). No export matches fewer channels that ran out with the early end on.
Checked by hand against the raw rows: Virulence B's Wounding Shots at 38.07 s (press and cancel at +2.723, last
tick with them; sim 2.72 with the early end, 2.8 without) and two channels that ran out (Virulence A at 220.91 s,
Madness C at 205.01 s), which the sim matches either way.

Two fixes were needed before these numbers held. (1) The replay ended channels early that the export shows
running out: a press logged with the last tick fell one step early on the sim's clock whenever the sim had
started that channel late. A replayed press now ends a channel early only when the export has a cancel row at it
(`tools/parsely_replay.py :: TimedAbilityStep.ends_channel`). (2) Four replay configs were wrong (scratch configs,
not in the repo), which made the sim start channels late: Madness A / B / C wear Gathering Storm and Unmatched
Haste, not Gathering Storm and Dynamic Force (Polarity Shift / Mental Alacrity last 15.1 s in every use, and
Unmatched Haste's data adds 5 s; Gathering Storm's Galvanized shows about 20 times per fight; replayed with Dynamic
Force instead of Gathering Storm the timing is identical and Recklessness is never refused, so nothing needs Dynamic
Force), and Arsenal A picks Supercharged Celerity (utility row 43, option 2; used at the pull, Chaff Flare never). Late presses then fall from 13 / 35 / 27% to 2 /
11 / 4% in Madness A / B / C. Still late: Arsenal A's Blazing Bolts runs a step longer than the export's (the
Arsenal channel-speed routing open in `TODO.md`); Virulence A / C cooldowns end about 0.1 s after the export's.

### 8.3 How a press starts: held or not (2026-12-10)

**The rule [log].** The server works in 0.1 s steps and the log stamps every event with the step it happened in. A
press that has to wait (for the GCD, or for a channel close to its end) starts on the step where the wait ends. A
press that does not have to wait starts the moment it reaches the server, part-way through a step. Every timer the
ability starts (its channel ticks, its GCD, its effects) counts from that real start and is handled on the first
step after it runs out. So a press that did not wait has everything it times land up to one step later, by an amount
that changes from press to press. The engine's step rule (4.5) is this rule for a press that waited; a rotation
always queues, so the engine models only those, except at the early end (below).

**The user's test, Darkness at Alacrity 7.445% (rating 2154, level 80).** Exact tick 0.9307 s, exact GCD 1.3961 s.

| | Held (pressed during the previous GCD) | Not held (pressed from idle) |
|---|---|---|
| Depredating Volts ticks at 1.0 / 1.9 / 2.8 | 10 of 10 | 0 of 13 |
| GCD of the press | 1.40 s every time | first press after each channel: 1.48-1.55 s in 8 of 8 |

With the start at a random point in the step, the three ticks fall in four patterns. The 13 casts from idle:

| Pattern | Chance | Expected of 13 | Logged |
|---|---|---|---|
| 1.0 / 1.9 / 2.8 | 8% | 1 | 0 |
| 1.0 / 1.9 / 2.9 | 31% | 4 | 5 |
| 1.0 / 2.0 / 2.9 | 31% | 4 | 3 |
| 1.1 / 2.0 / 2.9 | 31% | 4 | 5 |

The GCD is 0.0039 s short of 1.4 s, so it runs to 1.5 s whenever the start is more than 0.0039 s into the step:
96% of presses that did not wait.

**Parses (63, training dummy).** Next GCD one step long after a press from idle (no press in the 3 s before): 90 of
103. After a press queued behind a GCD: 815 of 6,933 (12%; a press arriving just after the GCD ended is stamped on
the same step but did not wait). Nearly every parse channel starts from the queue, which is why each player shows one
tick pattern (8.1).

**Raid logs (45 logs from the user's log folder, 2026-11-15 to 2026-12-10, every group member).** Next GCD one step
long: held 26% (73,756 presses), from idle 47% (15,099), pressed 0.25-3 s after the GCD ended 48% (25,110). Noisier
(movement, mixed Alacrity), same direction.

**The early end is the same rule.** A press that reaches the server after the last tick was due, but before the step
that would fire it, has nothing to wait for: the server fires the overdue tick, ends the channel (cancel line) and
starts the new ability at once, all stamped on the step the press arrived in, one step before the tick's own step.
The new ability starts between the tick's due time and that next step, so its GCD ends a step earlier than after a
run-out channel only when (step - due time of the last tick) + (GCD step - exact GCD) is more than 0.1 s.

| Parses | Pulls | Press after next one step earlier than after a run-out channel | Pulling press's GCD one step long |
|---|---|---|---|
| Madness (3 players) | 27 | 1 | 25 of 27 |
| Virulence (3 players) | 58 | 22 | 36 of 59 |

At Madness Alacrity (about 7-9%) the two gaps add up to less than 0.1 s, so a pull cannot gain. At about 10.6%
(Virulence) the rule gives 36% gained and 64% long GCDs. Raid logs, mixed Alacrity: 238 of 360 pulls gained a step.
**Corrected 2026-12-10 [log]: a press does not have to wait for the tick's due time.** In the parses, 186 pulled
casts whose earlier ticks pin the interval (Series of Shots left out, its lines are logged late): the pulled last tick
fires more than 0.02 s before the *earliest possible* exact due time in 34 (Arsenal 17 of 56, Sharpshooter 11 of 12,
Madness 3 of 30, Dirty Fighting 2 of 43, Marksmanship 1 of 3, Virulence 0 of 25, Balance 0 of 15), by 0.02-0.11 s;
152 lie inside the exact-time range, none after it. The user's test (Arsenal, 10.5%, exact due 2.715 s) has a pull at
2.615 s, 0.100 s before it. So the paragraph above ("after the last tick was due") holds only for some pulls, and the
"gains a step" rule built on it needs re-checking. A press much earlier still cuts the channel and loses the tick (the
user's test: 2.38 s, 0.33 s before due; test 1 (a), (e)). A pull moves the tick one step: 151 of 185 such parse casts
(4.7). Of the rest, 27 land on the step the engine predicts,
which would fit a channel that itself started part-way through a step (not checked); 7 land two steps early (not
explained); 3 lose the tick.
**Two steps early works too [log]** (user's test 13:52-13:54, Arsenal 10.5%, normal end 2.8 s, exact due 2.715 s,
Rapid Shots pressed at varying times, 31 casts): the pulled tick fires on a step, at 2.68-2.71 s (13 casts) or 2.59-2.63
s (7 casts), and is kept in all 20; a press at 2.49 s loses it (1); 7 ran out at 2.8 s with the press right after.
So a press handled on either of the two steps before the normal end keeps the tick, one handled three steps before
loses it. The engine pulls from one step only (`EARLY_END_FRAMES` = 1). Not explained: 4 casts with a middle tick one
step off (tick 1 at 0.903, tick 2 at 1.786 / 1.812 / 1.997).
**What the next press gains [log]** (same casts; the press after Rapid Shots held in its GCD, 26 of 31): after a run-out
channel the next press comes at 4.2 s (5 of 6; 1 at 4.3). After a one-step early end, at 4.1 s in 7 of 12 (Rapid Shots'
GCD 1.4 s) and 4.2 s in 5 (GCD 1.5 s, the step given back). After a two-step early end, at 4.1 s in 3 of 3 (GCD 1.5 s):
one step gained, not two. So the early end gains the next press one step about half the time at this Alacrity, and
never two. Neither the engine (never gains, `early_end_clock_start`) nor the rule above (about 32% here) fits yet.
Second batch (14:01-14:04, second Rapid Shots spammed, 11 casts): two steps early 3 of 3 at 4.1 s (6 of 6 in all);
one step early 1 of 2 gained (8 of 14 in all); ran out 4.2 s (4.3 s when the first press came late); a Sweeping
Blasters press at 2.582 s lost the tick and the next press came at 4.0 s. A candidate that fits all of it: the pulling
press's GCD counts from the later of its arrival and the last tick's exact due time (2.715 s). Two steps early then
always ends at 4.1 s; one step early at 4.1 s only when the press arrived by 2.7425 s (about 42% if arrivals are
spread over the step; 8 of 14 seen); a lost tick has no due time to wait for, so 4.0 s. Not in the engine; more casts
would test the 42%.
Third batch at 5.08% sheet (8.08% in combat; exact end 2.776 s, step 2.8 s; GCD 1.388 s -> 1.4 s; 13 casts, 14:11-14:12):
the rule predicts an early end gains nothing over a run-out whose next press waited (both 4.2 s). Early ends: 4.2 s in 2
of 2 (one odd-tick cast 4.3 s). Run-outs: 4.3 s in 7 of 8 and 4.2 s in 1: the first Rapid Shots came after the end, so
it did not wait and started part-way through its step; its GCD reaches 4.2 s only if it started in the first 0.012 s of
the step (about 12%; 1 of 8 seen). Two presses whose first came a step late (2.90 s): 4.4 s. All three batches fit
the rule with the GCD sped up by High Velocity Gas Cylinder's 3% as the engine has it (stat 274); without that 3% the
10.5% batch's two-step early ends would give 4.2 s, not the 4.1 s seen 6 of 6. In practice a press cannot wait for a
channel's end without ending it early, so a player who lets a channel run out usually starts the next GCD late.
Parse check [log] (63 Parsely exports; early ends whose pulling press and the press after it are both instant GCD
abilities, ticks and presses on steps, the second press held): 13 casts (Dirty Fighting 6, Virulence 5, Sharpshooter
2). With each cast's tick interval bounded by its own ticks, the rule fits 13 of 13; the engine's clock (from the normal
end) fits 7, and the other 6 came a step earlier than it allows (e.g. Vital Shot at 2.7 s, Shrap Bomb at 4.1 s). No
press came earlier than the rule allows. A looser pass that let the second press be any ability gave 26 of 32; the 6
misses were all presses 1.0-1.6 s earlier than any GCD allows (off-GCD abilities). The parses bound Alacrity only by
the ticks, so the rule's prediction there is a range of steps, not one step.
Cast bar after an early end [log] (user's test, raw log `combat_2026-12-10_14_33_26_205353.txt`, Virulence Sniper,
Cull ended by Lethal Shot, a 1.5 s cast; Alacrity not yet known): the Lethal Shot cast bar ran 1.495 / 1.491 / 1.506 s
in all 3 casts where it ended the channel (two with the last tick lost at 2.59 s, one pulled), against 1.394-1.409 s for
the 6 Lethal Shots queued behind a previous cast. Two Lethal Shots started 0.1 s after the previous cast ended (not
queued) also ran 1.495-1.500 s. One instant Lethal Shot (Snap Shot) that ended a channel kept the 1.4 s GCD. So a cast
bar started by the press that ends a channel runs one step longer, even when the tick is lost, unlike an instant's GCD
(the Arsenal lost-tick case gave 4.0 s). Fits "the cast bar starts on the step after the press". Three casts only.
Second batch (14:38-14:40, same log; 13 Cull casts in all): cast bars started by the press that ends Cull ran 1.5 s in
8 of 10 and 1.4 s in 2 (one with the tick kept, one with it lost); queued Lethal Shots 1.4 s in 20 of 21; Lethal Shots
started 0.1-0.3 s after the previous cast ended 1.5 s in 3 of 3. So the press that ends a channel starts its cast bar
like a press that did not wait (part-way through a step), mostly one step longer; "always one step" does not hold. One
Cull ran out with the next Lethal Shot 0.002 s after its last tick and no cancel line (38:55; also Arsenal 13:42:53):
a press can wait for a channel's natural end, which corrects the note above. At the character's 8.02% Alacrity (2384
rating, no Virulence speed passive in the data): Cull's last tick due 2.777 s (step 2.8), exact cast and GCD 1.3886 s.
Queued cast bars: step + 1.3886 -> 1.4 s, as seen. Cast bars from the press that ends Cull end one step later than a
start at the press allows in 8 of 10, including all lost-tick casts (press on the 2.6 step, end on 4.1 where a start
at the press gives at most 4.0); they fit a cast bar that starts on the step after the press. The one instant that
ended Cull (Snap Shot Lethal Shot, 35:11: pulled on the 2.7 step, next cast on 4.1) contradicts the early-end rule
above (later of press and due time gives 4.2) and fits a GCD counted from the press. One cast: more instant early ends
at this Alacrity are needed before the planned change.
Third batch (14:43-14:44): two Takedown early ends (pulled on the 2.7 step, and on 2.8 in a cast whose ticks ran a
step late) put the next cast on 4.2 and 4.3: the early-end rule (later of press and due time) fits both, a GCD from the
press fits neither. A Takedown after Cull ran out (press waiting, 2.797) gave 4.2. Three more cast bars fit a start one
step after the press (11 of 13 in all). Instants now 2 for the rule, 1 against (the Snap Shot cast, a cast made instant).
Cast bars, all 15 Lethal Shot casts after Cull scored on each cast's own step grid (exact cast 1.3886 s, slack to the
1.4 s step 0.0114 s): the bar ends one step later than a start at the press allows in 12 of 15 (pulled, tick lost, and
one run-out); the other 3 end where a start at the press puts them. A start at the later of the press and the tick's due
time fits 6. Fits a bar whose clock starts at some point inside the step after the press: it ends on press + 1.4 only
when that point is within the 0.0114 s slack, else press + 1.5 (expected about 11%, seen 3 of 15). The engine starts the
bar at the press and ends it at the exact cast time (not on a step); its GCD counts from the channel's normal end, so
the next cast after a pulled channel lands where the logs put it (4 of 5).
Cast bar after an early end, Arsenal [log] (user's test, raw log `combat_2026-12-10_16_43_48_285279.txt`, Blazing
Bolts ended by Tracer Missile, 22 casts, every one with a Blazing Bolts cancel line; Proficient Tracing makes it a 1.3 s
cast and GCD; 9.32% + 3% = 12.32%: tick interval 0.8903 s, exact cast 1.1574 s, 0.0426 s short of its 1.2 s step).
Times on each cast's own step grid (tick 1 = 0). Tick lost (13): press + 1.2 s in 7, + 1.3 s in 6. Tick kept, press on
1.7 (4): + 1.2 s in 3, + 1.3 s in 1. Tick kept, press on 1.6 (5): + 1.3 s in 5. All 22: + 1.2 s in 10 (45%). A cast
clock that starts at some moment inside the step after the press gives + 1.2 s when that moment falls in the first
0.0426 s: 43% expected. The same reading for Lethal Shot (0.0114 s): 11% expected, 2 of 13 early ends seen; queued
Lethal Shots and the one press that waited for Cull's natural end (38:55, no cancel line) started on the step.
Not settled: whether the tick's due time also holds the cast's clock back (the later of the due time and that moment,
as for instants). The 5 presses on 1.6 all ending on 2.9 fit it if their due times were at most 1.7426 s, and fit the
plain reading 43% of the time each (6% for all five). The due times can't be read precisely enough to decide: they come
from the activation lines, which are off by 0.02 s or more (3 casts whose lines put the due time before 1.7 s still have
cancel lines at 1.7, so their channels had not ended). Two casts with the same activation-line due time (45:36, 47:29)
pressed one and two steps early ended a step apart; both readings allow that.
Queued Tracer Missile [log] (user's test 1, raw log `combat_2026-12-10_17_19_48_768335.txt`, 12.32%): 5 Tracer
Missiles queued behind Rapid Shots ran 1.205-1.214 s, all on the 1.2 s step (step + 1.1574 s), as queued Lethal Shots
(25 of 26 queued cast bars in all start on the step). Test 2 (does the due time hold the cast back) has one usable cast
so far: Blazing Bolts started 0.09 s after Rapid Shots' GCD (not queued), pulled on the 2.6 step, Tracer Missile 1.2
s; both readings allow it. Two more presses, on the 2.4 and 2.5 steps (0.27 / 0.17 s before the 2.671 s due time),
lost the tick.

**What it means for the engine's early end (8.2).** The engine starts the pulling press on the step, so its GCD
always ends a step earlier. With the sim's own numbers:

| Config | Last tick due before its step | GCD short of its step | Pull gains a step |
|---|---|---|---|
| Darkness | 0.033 s | 0.017 s | never |
| Dirty Fighting | 0.011 s | 0.006 s | never |
| Marksmanship (live copy) | 0.019 s | 0.013 s | never |
| Arsenal (live copy) | 0.090 s | 0.013 s | 3% |

The early end's DPS gains in 8.2 (Darkness +1.99%, Dirty Fighting +1.57%) come from a step the game does not give;
only the last tick (and the new ability's first hits) moving one step earlier is real. Since 2026-12-10 the engine counts the next GCD, cooldown and recharge from the
channel's normal end (`abilities.py :: early_end_clock_start`), which removes that step: the early end alone is then
worth Darkness +0.12%, Dirty Fighting +1.03%, Arsenal live copy -0.90%, Marksmanship live copy -0.15% (10 seeds).

**Checked against the Parsely replays (2026-12-10).** With the rule in a scratch copy of the engine, in early ends
where the sim's own press was on time, the player's next press came where the rule puts it (no step gained) in 75
of 112: Madness 22 of 24, Virulence 30 of 47, Arsenal 22 of 40, Engineering 1 of 1. From the sim's own numbers the
gain rule predicts 0% for Madness (logged 0-17%) and 26-44% for Arsenal (logged 38-53%). For Virulence it predicts
0% (logged 31-40%): its replay configs have 7.64% Alacrity, and the logged rate fits about 10.6%, at which the ticks
(1.0 / 1.9 / 2.8) and the GCD (1.4 s) look the same. Other replay measures barely move (ticks within 0.02 s 1,054 ->
1,044 of 1,329; hits off Parsely 814 -> 828); presses the sim made late rise 456 -> 858, because a replay follows the
log's press times and a step the player did gain carries on until the player pauses.

**Timers of a whole number of steps end one step later.** Effects with a fixed whole-second duration applied on the
same millisecond as the activation (raid logs): Predation 10 s lasts 10.1 s, Transcendence 10.1, Overcharge Saber
15.1, Saber Ward 12.1, Phantom Stride 3.1, the 2 s immobilize of Creeping Terror and Force Charge 2.1; the step after
in nearly every case, held or not. Tanks near 0 Alacrity mostly show GCD chains of 1.6 s and Depredating Volts ticks
at 1.1 / 2.1 / 3.1 (mixed with 1.0 / 2.0 / 3.0). So even a held press starts a hair after its step (under 0.004 s:
the user's 1.3961 s GCD still ends at 1.4). The engine puts such a timer on the step itself; it matters only for
whole-step values (fixed durations, 0 Alacrity).

**Casts off a player's usual tick pattern (parses).** Channels that ran out, every tick within 0.02 s of a 0.1 s
mark; per player and channel the most common pattern is the waited start. In Darkness, Engineering and Virulence every
other cast is later (9 of 9), the only way a start part-way through a step can move it. In Madness, Marksmanship and
Arsenal the other casts are mostly earlier or mixed, and a channel-speed buff was up at the cast (Polarity Shift,
Sniper Volley or its mirror Burst Volley, Supercharged Velocity; each changes
`STAT_cbt_spell_channeling_reduction_percentage` in the parsed data): 53 of the 59 other casts, against 3 of the 86
on the usual pattern.

**Log timestamps.** Events land on 0.1 s steps with about +-15 ms of scatter, and the phase drifts within a fight;
these checks use tolerances of 0.02-0.035 s.

### 8.4 Recasting the same channel (2026-12-24)

4.7 counted early ends without separating the next press by ability. Checked on 128 of the user's raw logs (every group
member): Force Lightning, Maddening Torrent and Telekinetic Throw casts with all 4 hits where the next GCD press
came right at the last tick. "Early" = a cancel line within 0.006 s of the last tick; "no cancel" = none, and the
press within 0.05 s of the last tick.

| Next press | Early | No cancel | Early share |
|---|---|---|---|
| Another ability | 1,004 | 1,833 | 35% |
| The same channel | 19 | 2,208 | 1% |

Recounted the same day: the first count (47% against 1%) took the next cast's own first hit for the old channel's last
tick when a channel was recast into itself. Only hits written before the next press count now. Penetrating Blasts is
left out: recast into itself it comes about 0.4 s after its last tick, so it says nothing about this rule.

Without Polarity Shift, Torrent into Torrent (2 players, 3 logs, 1.4 s GCD, so a 1.87 s channel that ends on the 1.9 s
step) came at about 1.8 s in 5 of 271 casts; the most common short gap is 1.9 s. Why the same ability does not end its
channel is not known. The players' exact Alacrity is not known.

### 8.5 Unlock delay (2026-12-24)

An ability unlocked by a buff goes off about 0.2 s after the buff is gained; one whose cooldown is reset goes off at once if the
GCD or a cast bar was still running, else about 0.2 s later. Tests, counts, the check against logging delay and the open points:
`docs/unlock_delay_case.md`.
