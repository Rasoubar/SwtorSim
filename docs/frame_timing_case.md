# The case for step timing (on by default)

Status: 2026-12-10. Run config `enable_frame_timing` is **on by default** (decided by the user, 2026-12-09). This file is the short
case for it. The full evidence for and against, with every number's source, is `docs/frame_timing_evidence.md`;
the rules as the engine runs them are in `docs/engine_mechanics.md` sections 2 and 6.6. Change by change since the
last commit, with tests to do in game and the DPS split by cause: `docs/frame_timing_changes.md`. Logged players
are named by spec and a letter only.

## 1. What changes

The game's server works in 0.1 s steps, called steps. Anything timed happens on the first step at or after the
moment it is due. Example: at 10.5% Alacrity a channel ticks every 0.905 s by the exact numbers, so the last commit's
sim ticked it at 0.905 / 1.810 / 2.715 s. The game ticks it at 1.0 / 1.9 / 2.8 s, and so does the sim now.

The code, the run config switch (`enable_frame_timing`) and these file names still say "frame" for a step.

With the switch on (now the default):

| Rule | Label | Where |
|---|---|---|
| Channel tick k lands at `start + ceil(k x interval / 0.1) x 0.1`, counted from that channel's own start | [log] | `events.py :: channel_frame_time` |
| The channel ends on its step, `start + ceil(length / 0.1) x 0.1`; a tick on that step runs before the end | [log] | `abilities.py :: Ability._start_channel`, `ChannelEndEvent` |
| A clip / cancel / interrupt on the very step a tick is due lets that tick land first; later ticks are dropped | [log] | `abilities.py :: finish_channel` |
| Early end: a press from one step before a channel's last tick's step ends it and fires that tick at once; rotations press then | [log] | `events.py :: channel_pull_time`, `finish_channel`, `rotation.py :: early_end_open` |
| After an early end, an instant's GCD counts from the later of the press and the last tick's exact due time, and ends on the first step at or after that time plus the exact (unrounded) GCD | [log] | `abilities.py :: early_end_gcd_start`, `Ability.apply_cooldown_locks` |
| A cast bar ends on the first step at or after its exact cast time, counted from its start | [log] | `events.py :: cast_finish_time` |
| Proc rate limits stay on exact time, never rounded | [log] | section 11.2, step 8 |
| Events on one step resolve in the order they were exactly due; at the same moment ticks go first and effect ends last. Presses count as due on the step [choice] | [log] | `engine.py :: Simulation._queue_order` |

Nothing else moves: channel length, tick interval, tick count, cast time and GCD come from the same frozen formulas
(the GCD formula only also hands out its value before its round-up). Only where ticks, ends and GCD ends land changes. The switch can still turn all of it off.

## 2. Why it is right

Six lines of evidence from 63 live combat logs, each one enough to doubt exact timing on its own, and in-game tests
at known Alacrity (7):

1. **The rounding belongs to each channel, not to the log.** Absolute log times are spread evenly over the
   0.1 s, so the log writer does not round. Measured from each cast's start, 90% of ticks (1,133 of 1,253) sit
   within 20 ms of a 0.1 s mark. (evidence 3.1)
2. **It beats every alternative in every parse.** Steps from the start beat exact timing, accumulated rounding
   and a global grid in all 15 parses. Given the same freedoms: 72 / 88 / 91% of ticks within 0.02 s, against
   40 / 55 / 77% for exact timing and 60 / 72 / 89% for rounding to the nearest step. Nearest-step also
   predicts the wrong gap order (0.9 / 1.0 / 0.9 instead of the logged 1.0 / 0.9 / 0.9). (evidence 3.2)
3. **The logs show gaps exact timing cannot produce.** A 0.367 s Marksmanship tick shows up as 0.30 s and 0.40 s
   gaps (93 and 121), with fewer than 8 per bin at 0.33-0.38 s; Kinetic Combat ticks at 0.9 / 1.8 / 2.6 s in 29 of
   47 casts. Even spacing cannot split one interval into two gap values, and jitter would smear, not split.
   (evidence 3.3, 3.4)
4. **Damage counts agree, not only timestamps.** Burning procs from Blazing Bolts under a rate limit equal to
   the tick interval. With even spacing it would never be blocked mid-channel; in the logs it is blocked on
   100% of 0.7 s gaps, 79% of 0.8 s and 33% of 0.9 s, and never on tick 1 (110 of 110), exactly as the rule
   predicts. These are damage lines, reliable even where log times are not. (evidence 3.5, 3.6)
5. **The channel's end is on a step too.** In channels that run out on their own, the last tick lands after
   the latest possible exact end in 28 of 42 casts where that can be told, always on its step, never before.
   Replays with each player's Alacrity matched to the log: 77% of ticks within 0.02 s with the end on a step,
   55% with an exact end, 4% without steps. (evidence 4.5)
6. **Same-moment events.** The last tick, the cancel and the next press share the same millisecond in the logs
   (Dirty Fighting, Virulence); Crushed keeps its last tick when Eradicate is pressed on that step (5.98 ticks
   per cast), and Raze procs are never closer than 8.40 s, exactly its lockout. (evidence 3.8)
7. **In-game tests at known Alacrity** (2026-12-09 and 12-10; Darkness, Arsenal and Virulence characters). Held
   channels tick at 1.0 / 1.9 / 2.8 s in 10 of 10. Queued cast bars end on their step in 25 of 26 (Lethal Shot 20
   of 21, Tracer Missile 5 of 5). After an early end, the next instant's GCD fits the due-time rule in about 40
   Arsenal casts at two Alacrity values and in 2 of 3 Virulence casts. (evidence 8.1, 8.3)

## 3. What it fixes in the sim

- **The Arsenal Burning overestimate**, which started the investigation. Replayed fights, Burning hits vs log:
  Arsenal A 317 -> 301 (log 303), B 303 -> 289 (288), C 316 -> 300 (306). Without steps the sim procs Burning
  on every tick; the game blocks about one in four.
- **Tick timing in replays**: ticks within 0.02 s of the log go from 2-38% to 50-100% in 12 replayed fights (the
  thirteenth, Kinetic Combat, cannot match either way: the replay's Alacrity is off). (evidence 3.7)
- **Channels now line up with GCDs and cooldowns.** The sim's GCDs and cooldowns come out in whole 0.1 s steps;
  an exact channel length does not. Without steps, Dirty Fighting's Wounding Shots chain ends 0.011 s before
  the 7.8 s cooldown, the rotation stalls about 20 times per 5 minutes and loses 0.09 s each time to its 0.1 s
  retry. With the channel ending on its step, no config stalls on a cooldown. (evidence 5.1)

## 4. What it changes in DPS

Steps on vs off, 15 fixed seeds per config, paired:

| Config | Change | Why |
|---|---|---|
| Arsenal at the logged players' stats | -1.82% / -2.26% | Burning blocked as in the logs |
| Arsenal (live copy, 16.5% Alacrity) | +0.73% +/- 0.55 | not broken down |
| Dirty Fighting | +1.15% +/- 0.34 | the switch-off run loses 0.09 s per Wounding Shots cycle to stalls (section 3); without that loss steps cost 2.18%: about 50 bleed hits per fight land exactly on Hemorrhaging Blast's 10 s end and get no echo (evidence 5.1) |
| Marksmanship (live copy) | +0.36% +/- 0.24 | not broken down; -0.27% with the stall retry woken at the cooldown's end |
| Darkness | -0.66% +/- 0.55 | noise: a priority-list cycle shifts (evidence 5.1) |
| Fury, Hatred, Immortal, Lethality, Pyrotech, Carnage (live copy) | 0 | unchanged |

The default switch itself, at each config's own seed: Darkness +1.66%, Dirty Fighting +1.92%, Arsenal live copy
-2.79%, Marksmanship live copy +0.23%, the rest 0.00% (single seeds; the table above is the reliable measure). Fury's run config deadlocks at 12.3 s on Furious
Strike with steps on or off, so its DPS says nothing either way.

The table above was measured before the early end. The early end alone (steps on, `EARLY_END_FRAMES` 0 vs 1,
15 seeds): Darkness +1.99% +/- 0.62, Dirty Fighting +1.57% +/- 0.45, Arsenal live copy -0.87% +/- 0.74 (the pulled
Blazing Bolts tick falls inside Burning's rate limit, as in the parses), Marksmanship live copy -0.22% +/- 0.20, the rest 0 (evidence 8.2).
With the next GCD counted from the channel's normal end (2026-12-10, 10 seeds): Darkness +0.12% +/- 0.41, Dirty Fighting
+1.03% +/- 0.50, Arsenal live copy -0.90% +/- 0.43, Marksmanship live copy -0.15% +/- 0.15.

Two later changes (2026-12-10, 10 seeds, each against the engine just before it), both within noise:
- An instant's GCD from the tick's due time: saved configs 0.00%, Arsenal live copy -0.34% +/- 0.45, Carnage and
  Marksmanship live copies 0.00%.
- Cast bars on steps: saved configs 0.00% (Dirty Fighting +0.003%), Arsenal live copy -0.29% +/- 0.61, Marksmanship
  live copy -0.17% +/- 0.17, Carnage live copy 0.00%.

The split of the whole work by change: `docs/frame_timing_changes.md` section 5.

## 5. What it does not cover yet

Known limits, none of which argues for exact timing (all in `TODO.md`, "0.1 s server steps: open items"):

- **Early end, what is left.** The engine pulls the last tick one step early and gives an instant the step it can
  gain (section 1). Open: in game a press two steps early also keeps the tick (7 of 7), while the engine pulls from
  one step only; cooldowns and charge recharge still count from the channel's normal end (no evidence either way);
  one Virulence cast (Lethal Shot made instant by Snap Shot) did not gain the step the rule gives it (evidence 8.3).
- **DoT and buff ticks on steps.** The logs fit the same rule (203 of 252 DoT chains); not implemented.
- **A cast bar that cuts a channel short.** In the logs it mostly starts inside the step after the press, probably
  the player's latency; the sim starts it at the press, so its hit lands up to 0.1 s early (evidence 8.3). Queued cast
  bars are covered (section 1).
- **Arsenal stats.** At the logged players' stats the sim's tick (stat 257) and Burning limit differ; in the logs
  they match. A stat-routing question, not part of the rule.
- **Misses.** About 9% of ticks miss the predicted step. In the logs, casts off a player's usual pattern are later
  after a press that did not wait, or earlier under a channel-speed buff (evidence 8.3). Exact timing misses far
  more under the same freedoms.

## 6. Related decisions

- **Exact channel end: rejected.** Tried first; the replays' late presses that favoured it came from the replay
  not doing the queued early end (evidence 4.5 c).
- **Cancel rule: same moment only.** Only a tick due within 0.0001 s of the cancel lands; anything later is
  dropped, so a cancel never adds ticks.
- **Rate limits on exact time.** The uneven gaps only block procs because the limit is not rounded; rounding
  both would erase the Burning evidence (evidence 4.6).
- **Stall retry: kept as a note, engine unchanged.** The rotation retries a stalled step 0.1 s later instead of
  when the cooldown ends. The logs say the game fires a waiting press at once (median 0.004 s after the GCD), but
  with steps on no config stalls on a cooldown, so the fix only matters with the switch off (`TODO.md`).
